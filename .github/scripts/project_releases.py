"""Select independently versioned teaching software from two Git revisions."""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath

REGISTRY = ".github/teaching-projects.json"
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args])


def stable_version(value):
    if not isinstance(value, str) or not SEMVER.fullmatch(value):
        raise ValueError(f"Expected a stable MAJOR.MINOR.PATCH version, got {value!r}.")
    return tuple(map(int, value.split(".")))


def relative_path(value):
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError(f"Expected a relative project path, got {value!r}.")
    return value


def load_projects(root, rev=None):
    data = git(root, "show", f"{rev}:{REGISTRY}") if rev else (root / REGISTRY).read_bytes()
    projects = json.loads(data)["projects"]
    ids = set()
    for project in projects:
        key = project["id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or key in ids:
            raise ValueError(f"Invalid or duplicate project ID: {key!r}.")
        ids.add(key)
        if project["kind"] not in {"source", "wheel"} or not project["inputs"]:
            raise ValueError(f"Check the package kind and software inputs for {key}.")
        for value in (
            project["path"],
            project["version_file"],
            *project["inputs"],
            *project.get("exclude_inputs", []),
        ):
            relative_path(value)
        if "wheel_check" in project:
            relative_path(project["wheel_check"])
    return projects


def input_pathspecs(project):
    prefix = project["path"]
    return [f":(top,glob){prefix}/{pattern}" for pattern in project["inputs"]] + [
        f":(top,glob,exclude){prefix}/{pattern}" for pattern in project.get("exclude_inputs", [])
    ]


def file_at(root, rev, path):
    if not git(root, "ls-tree", "-z", rev, "--", f":(literal){path}"):
        return None
    return git(root, "show", f"{rev}:{path}").decode("utf-8")


def version_data(root, project, rev):
    name = project["version_file"]
    data = file_at(root, rev, f"{project['path']}/{name}")
    if data is None:
        return None, None
    if name == "pyproject.toml":
        metadata = tomllib.loads(data)
        value = metadata["project"].pop("version")
        if not metadata["project"]:
            del metadata["project"]
        metadata = metadata or None
    else:
        metadata, value = None, data.strip()
    stable_version(value)
    return value, metadata


def project_version(root, project, rev="HEAD"):
    value, _ = version_data(root, project, rev)
    if value is None:
        raise ValueError(f"{project['name']} is missing {project['version_file']} at {rev}.")
    return value


def software_changed(root, project, base, head):
    # Compare the package metadata separately. Changing only the version is not
    # a software change, but changes to dependencies or entry points are.
    version_path = f"{project['path']}/{project['version_file']}"
    paths = [*input_pathspecs(project), f":(top,literal,exclude){version_path}"]
    result = subprocess.run(
        ["git", "-C", root, "diff", "--quiet", "--no-ext-diff", base, head, "--", *paths],
        check=False,
    )
    if result.returncode not in (0, 1):
        result.check_returncode()
    if result.returncode == 1:
        return True
    if project["version_file"] == "pyproject.toml":
        return version_data(root, project, base)[1] != version_data(root, project, head)[1]
    return False


def revision(root, value):
    return (
        git(root, "rev-parse", "--verify", "--end-of-options", f"{value}^{{commit}}")
        .decode()
        .strip()
    )


def plan(root, base, head):
    head = revision(root, head)
    if not base or re.fullmatch(r"0+", base):
        # A first push can have an all-zero "before" value.
        base = (
            subprocess.check_output(
                ["git", "-C", root, "hash-object", "-w", "-t", "tree", "--stdin"], input=b""
            )
            .decode()
            .strip()
        )
    else:
        base = revision(root, base)
    releases = []
    for project in load_projects(root, head):
        if not git(root, "ls-tree", "-z", head, "--", f":(literal){project['path']}"):
            continue  # A project that is absent at this revision has nothing to publish.
        old, _ = version_data(root, project, base)
        new = project_version(root, project, head)
        if old is not None and stable_version(new) < stable_version(old):
            raise ValueError(f"{project['name']} cannot go backwards from {old} to {new}.")
        if not software_changed(root, project, base, head):
            continue
        if old == new:
            raise ValueError(
                f"{project['name']} software changed. Increase {project['version_file']} "
                f"from {old} in the same change (patch, minor or major)."
            )
        releases.append(
            {key: project[key] for key in ("id", "name", "path", "kind")}
            | {"version": new, "tag": f"{project['id']}-v{new}"}
        )
    return releases


def bump(root, key, part):
    projects = {project["id"]: project for project in load_projects(root)}
    if key not in projects:
        raise ValueError(f"Choose a registered project: {', '.join(projects)}.")
    project = projects[key]
    path = root / project["path"] / project["version_file"]
    text = path.read_bytes().decode("utf-8")
    old = (
        tomllib.loads(text)["project"]["version"] if path.name == "pyproject.toml" else text.strip()
    )
    numbers = list(stable_version(old))
    index = ("major", "minor", "patch").index(part)
    numbers[index] += 1
    numbers[index + 1 :] = [0] * (2 - index)
    new = ".".join(map(str, numbers))
    if path.name == "pyproject.toml":
        # Change the one version in [project], preserving comments and other tables.
        section = re.search(r"(?ms)^\[project\][^\n]*\n(.*?)(?=^\[|\Z)", text)
        line = re.compile(
            r"""(?m)^([ \t]*version[ \t]*=[ \t]*["'])""" + re.escape(old) + r"""(["'])"""
        )
        if section is None or len(line.findall(section.group(1))) != 1:
            raise ValueError(f"Could not update [project].version in {path}. Edit it directly.")
        body = line.sub(lambda match: match[1] + new + match[2], section.group(1))
        text = text[: section.start(1)] + body + text[section.end(1) :]
    else:
        text = text.replace(old, new, 1)
    path.write_bytes(text.encode("utf-8"))
    return f"{project['name']}: {old} -> {new}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("plan", help="List software releases for a comparison.")
    check.add_argument("--base", required=True)
    check.add_argument("--head", default="HEAD")
    change = commands.add_parser("bump", help="Update one project's working version file.")
    change.add_argument("project", help="The ID in teaching-projects.json.")
    change.add_argument("part", choices=("patch", "minor", "major"))
    args = parser.parse_args()
    root = Path(os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel")).strip())
    if args.command == "bump":
        print(bump(root, args.project, args.part))
    else:
        print(json.dumps(plan(root, args.base, args.head), separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
