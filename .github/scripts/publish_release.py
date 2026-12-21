"""Publish one checked asset from a successful main-branch build."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


class GitHub:
    def __init__(self, repository, token):
        self.repository = repository
        self.token = token

    def request(self, path, *, method="GET", fields=None, asset=None, missing_ok=False):
        origin = "https://uploads.github.com" if asset is not None else "https://api.github.com"
        url = f"{origin}/repos/{self.repository}/{path}"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}
        body = None
        if asset is not None:
            headers["Content-Type"] = "application/octet-stream"
            body = asset
        elif fields is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(fields).encode()
        try:
            with urlopen(Request(url, data=body, headers=headers, method=method), timeout=120) as r:
                return json.loads(r.read() or b"null")
        except HTTPError as error:
            if missing_ok and error.code == 404:
                return None
            raise

    def find_release(self, tag):
        release = self.request(f"releases/tags/{tag}", missing_ok=True)
        if release:
            return release
        # Drafts may only be visible through the authenticated list endpoint.
        page = 1
        while True:
            batch = self.request(f"releases?per_page=100&page={page}")
            for draft in batch:
                if draft["tag_name"] == tag:
                    return draft
            if len(batch) < 100:
                return None
            page += 1


def release_notes(project, repo, base, head):
    revision_range = head if base == "0" * 40 else f"{base}..{head}"
    log = subprocess.check_output(
        ["git", "log", "--no-merges", "--format=- %s (%h)", revision_range, "--", project["path"]],
        text=True,
    ).strip()
    source = f"https://github.com/{repo}/tree/{head}/{quote(project['path'])}"
    return (log + "\n\n" if log else "") + f"[Browse {project['name']} at this version]({source})."


def publish(api, project, head, directory, notes):
    tag = project["tag"]
    identifier = project["id"]
    version = project["version"]
    if tag != f"{identifier}-v{version}" or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", identifier):
        raise ValueError("Invalid project release tag.")
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", version):
        raise ValueError("Expected a stable major.minor.patch version.")
    if not re.fullmatch("[0-9a-f]{40}", head):
        raise ValueError("Expected the full commit SHA.")
    if project["kind"] == "wheel":
        filename = f"{identifier.replace('-', '_')}-{version}-py3-none-any.whl"
    elif project["kind"] == "source":
        filename = f"{identifier}-{version}.zip"
    else:
        raise ValueError("Unsupported release asset type.")
    asset = directory / filename
    if set(directory.iterdir()) != {asset} or not asset.is_file() or asset.is_symlink():
        raise ValueError(f"The checked download must contain only {filename}.")
    if asset.stat().st_size == 0:
        raise ValueError(f"Empty release file: {filename}")

    release = api.find_release(tag)
    ref = api.request(f"git/ref/tags/{tag}", missing_ok=True)
    if ref:
        obj = ref["object"]
        while obj["type"] == "tag":
            obj = api.request(f"git/tags/{obj['sha']}")["object"]
        if obj["type"] != "commit" or obj["sha"] != head:
            raise ValueError(f"Tag {tag} already refers to a different commit.")
    else:
        if release and (not release["draft"] or release["target_commitish"] != head):
            raise ValueError(f"Release {tag} has no matching commit tag.")
        api.request("git/refs", method="POST", fields={"ref": f"refs/tags/{tag}", "sha": head})
    if release is None:
        release = api.request(
            "releases",
            method="POST",
            fields={
                "tag_name": tag,
                "target_commitish": head,
                "name": f"{project['name']} {version}",
                "body": notes,
                "draft": True,
            },
        )
    release_url = f"releases/{release['id']}"
    assets = api.request(f"{release_url}/assets?per_page=100")
    if any(a["name"] != filename for a in assets) or len(assets) > 1:
        raise ValueError(f"Unexpected files on release {tag}; review them before retrying.")
    content = asset.read_bytes()
    digest = "sha256:" + hashlib.sha256(content).hexdigest()
    if assets and assets[0]["state"] == "uploaded" and assets[0]["size"] > 0:
        if assets[0]["size"] != len(content) or assets[0].get("digest") != digest:
            raise ValueError(f"Existing asset for {tag} differs from the checked build.")
        if not release["draft"]:
            print(f"{tag} is already published at {head}.")
            return
    else:
        if assets:
            # A failed upload can leave a zero-byte 'starter' asset.
            if not release["draft"]:
                raise ValueError(f"Review the incomplete published asset on {tag}.")
            api.request(f"releases/assets/{assets[0]['id']}", method="DELETE")
        uploaded = api.request(
            f"{release_url}/assets?name={quote(filename)}", method="POST", asset=content
        )
        if (
            uploaded["state"] != "uploaded"
            or uploaded["size"] != len(content)
            or uploaded.get("digest") != digest
        ):
            raise RuntimeError("GitHub did not confirm the complete asset.")
    if release["draft"]:
        api.request(release_url, method="PATCH", fields={"draft": False, "make_latest": "false"})
    print(f"Published {tag} at {head}.")


if __name__ == "__main__":
    meta = json.loads(os.environ["PROJECT"])
    revision = os.environ["RELEASE_SHA"]
    repo = os.environ["GITHUB_REPOSITORY"]
    body = release_notes(meta, repo, os.environ["BASE_SHA"], revision)
    publish(GitHub(repo, os.environ["GH_TOKEN"]), meta, revision, Path(sys.argv[1]), body)
