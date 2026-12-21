"""Exercise release selection against real commits for two independent projects."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from project_releases import bump, plan


class ReleaseSelectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Release tests")
        self.flow = {
            "id": "flow",
            "name": "Flow",
            "path": "Fluid mechanics/Flow",
            "kind": "source",
            "inputs": ["*.py", "requirements.txt"],
            "version_file": "VERSION",
        }
        self.tutor = {
            "id": "tutor",
            "name": "Tutor",
            "path": "Tutor",
            "kind": "wheel",
            "inputs": ["core/**", "pyproject.toml", "tools/*.py"],
            "exclude_inputs": ["tools/check.py"],
            "version_file": "pyproject.toml",
        }
        self.write(
            ".github/teaching-projects.json", json.dumps({"projects": [self.flow, self.tutor]})
        )
        self.write("Fluid mechanics/Flow/VERSION", "0.1.0\n")
        self.write("Fluid mechanics/Flow/main.py", "old = 1\n")
        self.write("Tutor/core/nested/model.py", "old = 1\n")
        self.write("Tutor/pyproject.toml", '# Example\n[project]\nversion = "0.2.0" # release\n')
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, *args]).decode().strip()

    def write(self, name, data):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8")

    def commit(self):
        self.git("add", ".")
        self.git("-c", "commit.gpgSign=false", "commit", "-qm", "test change")
        return self.git("rev-parse", "HEAD")

    def planned(self):
        return [p["tag"] for p in plan(self.root, self.base, self.commit())]

    def test_notes_tests_workflows_and_version_file_alone(self):
        for file in [
            "README.md",
            "Tutor/notes.md",
            "Tutor/tools/check.py",
            "Fluid mechanics/Flow/tests/test_foo.py",
            ".github/workflows/check.yml",
        ]:
            self.write(file, "updated")
        bump(self.root, "tutor", "patch")
        self.assertEqual(self.planned(), [])

    def test_independent_release_after_nested_software_deletion(self):
        (self.root / "Tutor/core/nested/model.py").unlink()
        bump(self.root, "tutor", "minor")
        self.assertEqual(self.planned(), ["tutor-v0.3.0"])
        self.assertIn(
            'version = "0.3.0" # release', (self.root / "Tutor/pyproject.toml").read_text()
        )

    def test_both_projects_in_one_push(self):
        self.write("Fluid mechanics/Flow/main.py", "changed = True")
        self.write(
            "Tutor/pyproject.toml", '[project]\nversion="1.0.0"\ndependencies=["some-package"]'
        )
        bump(self.root, "flow", "patch")
        self.assertEqual(self.planned(), ["flow-v0.1.1", "tutor-v1.0.0"])

    def test_required_version_increase(self):
        self.write("Tutor/core/nested/new.py", "example = 2")
        with self.assertRaisesRegex(ValueError, "Increase pyproject.toml from 0.2.0"):
            self.planned()
        self.write("Tutor/pyproject.toml", '[project]\nversion="0.01.0"')
        with self.assertRaisesRegex(ValueError, "MAJOR.MINOR.PATCH"):
            self.planned()

    def test_register_existing_project_without_release(self):
        self.write("New project/app.py", "example = 1")
        self.base = self.commit()
        extra = dict(self.flow, id="third", name="Third", path="New project")
        self.write(
            ".github/teaching-projects.json",
            json.dumps({"projects": [self.flow, self.tutor, extra]}),
        )
        self.write("New project/VERSION", "0.1.0\n")
        self.assertEqual(self.planned(), [])
        self.base = self.git("rev-parse", "HEAD")
        self.write("New project/app.py", "example = 2")
        bump(self.root, "third", "major")
        self.assertEqual(self.planned(), ["third-v1.0.0"])

    def test_cannot_remove_or_lower_version_of_existing_software(self):
        self.write("Fluid mechanics/Flow/VERSION", "0.0.1")
        with self.assertRaisesRegex(ValueError, "cannot go backwards"):
            self.planned()
        (self.root / "Fluid mechanics/Flow/VERSION").unlink()
        with self.assertRaisesRegex(ValueError, "is missing VERSION"):
            self.planned()

    def test_registered_but_absent_project_is_skipped(self):
        extra = dict(self.tutor, id="future-tutor", name="Future tutor", path="Upcoming/Tutor")
        self.write(
            ".github/teaching-projects.json",
            json.dumps({"projects": [self.flow, self.tutor, extra]}),
        )
        self.assertEqual(self.planned(), [])

    def test_initial_push(self):
        self.assertEqual(
            [p["tag"] for p in plan(self.root, "0" * 40, self.base)],
            ["flow-v0.1.0", "tutor-v0.2.0"],
        )


if __name__ == "__main__":
    unittest.main()
