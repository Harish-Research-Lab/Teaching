"""Exercise publication and retries without connecting to GitHub."""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from publish_release import publish


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.download = self.directory / "sample-1.2.3.zip"
        self.download.write_bytes(b"tested build")
        self.head = "a" * 40
        self.project = {
            "id": "sample",
            "name": "Sample",
            "kind": "source",
            "version": "1.2.3",
            "tag": "sample-v1.2.3",
        }
        self.ref = None
        self.release = None
        self.assets = []
        self.mutations = []
        self.api = Mock()
        self.api.find_release.side_effect = lambda tag: self.release
        self.api.request.side_effect = self.request

    def request(self, path, method="GET", fields=None, **kwargs):
        if method != "GET":
            self.mutations.append((method, path))
        if path == "git/ref/tags/sample-v1.2.3":
            return self.ref
        if path == "git/refs" and method == "POST":
            self.ref = {"object": {"type": "commit", "sha": fields["sha"]}}
        elif path == "releases" and method == "POST":
            self.release = {"id": 7, **fields}
            return self.release
        elif path == "releases/7/assets?per_page=100" and method == "GET":
            return list(self.assets)
        elif path == "releases/assets/3" and method == "DELETE":
            self.assets.clear()
        elif path == "releases/7/assets?name=sample-1.2.3.zip" and method == "POST":
            asset = {
                "id": 3,
                "name": self.download.name,
                "state": "uploaded",
                "size": len(kwargs["asset"]),
            }
            asset["digest"] = "sha256:" + hashlib.sha256(kwargs["asset"]).hexdigest()
            self.assets.append(asset)
            return asset
        elif path == "releases/7" and method == "PATCH":
            self.release.update(fields)
        else:
            self.fail(f"Unexpected call: {method} {path}")

    def run_publish(self):
        publish(self.api, self.project, self.head, self.directory, "Project changes.")

    def test_first_publish_and_repeat(self):
        self.run_publish()
        self.assertFalse(self.release["draft"])
        self.assertEqual(self.release["target_commitish"], self.head)
        self.assertEqual(self.release["body"], "Project changes.")
        self.assertEqual(self.release["name"], "Sample 1.2.3")
        self.assertEqual(len(self.assets), 1)
        self.mutations.clear()
        self.run_publish()
        self.assertEqual(self.mutations, [])

    def test_tag_on_another_commit_is_never_replaced(self):
        self.ref = {"object": {"type": "commit", "sha": "b" * 40}}
        with self.assertRaisesRegex(ValueError, "different commit"):
            self.run_publish()
        self.assertEqual(self.mutations, [])

    def test_failed_upload_can_be_retried(self):
        self.run_publish()
        self.release["draft"] = True
        self.assets[0].update(size=0, state="starter")
        self.mutations.clear()
        self.run_publish()
        self.assertEqual(self.mutations[0], ("DELETE", "releases/assets/3"))
        self.assertFalse(self.release["draft"])
        self.assertEqual(self.assets[0]["size"], self.download.stat().st_size)

    def test_wrong_published_bytes_are_never_replaced(self):
        self.run_publish()
        self.assets[0]["digest"] = "sha256:" + ("b" * 64)
        self.mutations.clear()
        with self.assertRaisesRegex(ValueError, "differs"):
            self.run_publish()
        self.assertEqual(self.mutations, [])

    def test_extra_files_block_publication(self):
        (self.directory / "extra.dmg").touch()
        with self.assertRaisesRegex(ValueError, "only"):
            self.run_publish()
        self.api.request.assert_not_called()
