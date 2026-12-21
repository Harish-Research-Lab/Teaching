"""Build the public download for one project from the files committed at HEAD."""

import argparse
import os
import posixpath
import runpy
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from project_releases import input_pathspecs, load_projects, project_version


def check_public_name(name: str) -> None:
    path = PurePosixPath(name)
    private_dirs = {"course_bundle", ".release_cache", "release_assets", "installer_output"}
    private_suffixes = {".pdf", ".sqlite", ".sqlite3", ".gguf", ".dmg", ".pkg", ".exe", ".msi"}
    if private_dirs.intersection(path.parts) or path.suffix.lower() in private_suffixes:
        raise ValueError(f"Local course or installer file in release selection: {name}")


def export_project(root: Path, project_path: str, work: Path) -> Path:
    source = work / "source"
    source.mkdir()
    # Build from Git objects. Ignored downloads and uncommitted files must never reach packaging.
    with tempfile.TemporaryFile() as archive:
        subprocess.run(
            ["git", "archive", "--format=tar", f"HEAD:{project_path}"],
            cwd=root,
            stdout=archive,
            check=True,
        )
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tar:
            for entry in tar.getmembers():
                if not (entry.isdir() or entry.isfile()):
                    raise ValueError(f"Unsupported release file type: {entry.name}")
            tar.extractall(source, filter="data")
    return source


def source_zip(root: Path, project: dict, source: Path, version: str, work: Path) -> Path:
    folder = f"{project['id']}-{version}"
    output = work / f"{folder}.zip"
    paths = {source / "README.md", source / project["version_file"]}
    # Ask Git for the committed files selected by the same path rules as the release planner.
    empty_tree = (
        subprocess.check_output(
            ["git", "hash-object", "-t", "tree", "--stdin"], cwd=root, input=b""
        )
        .decode()
        .strip()
    )
    selected = subprocess.check_output(
        [
            "git",
            "diff",
            "--name-only",
            "--no-renames",
            "-z",
            empty_tree,
            "HEAD",
            "--",
            *input_pathspecs(project),
        ],
        cwd=root,
    )
    for item in selected.split(b"\0"):
        if item:
            paths.add(source / Path(os.fsdecode(item)).relative_to(project["path"]))
    for pattern in ("LICENSE*", "LICENCE*", "NOTICE*", "THIRD_PARTY*"):
        paths.update(path for path in source.glob(pattern) if path.is_file())
    files = {}
    for path in sorted(paths):
        name = path.relative_to(source).as_posix()
        check_public_name(name)
        files[name] = path.read_bytes()

    lab_licence = subprocess.check_output(["git", "show", "HEAD:LICENSE"], cwd=root)
    label = "LICENSE" if files.get("LICENSE", lab_licence) == lab_licence else "TEACHING-LICENSE"
    files[label] = lab_licence
    link = posixpath.relpath("LICENSE", project["path"])
    files["README.md"] = files["README.md"].replace(f"]({link})".encode(), f"]({label})".encode())
    with ZipFile(output, "w") as archive:
        for name, contents in sorted(files.items()):
            # Use a fixed timestamp and retain the executable bit for project launchers.
            info = ZipInfo(f"{folder}/{name}")
            info.external_attr = (0o100755 if os.access(source / name, os.X_OK) else 0o100644) << 16
            archive.writestr(info, contents, compress_type=ZIP_DEFLATED)
    return output


def python_wheel(root: Path, project: dict, source: Path, version: str, work: Path) -> Path:
    epoch = subprocess.check_output(["git", "show", "-s", "--format=%ct", "HEAD"], cwd=root)
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(work), "."],
        cwd=source,
        env={**os.environ, "SOURCE_DATE_EPOCH": epoch.decode().strip()},
        check=True,
    )
    (wheel,) = work.glob("*.whl")
    if wheel.name.split("-")[1] != version:
        raise ValueError(
            f"Wheel version does not match the project version {version}: {wheel.name}"
        )
    with ZipFile(wheel) as archive:
        for name in archive.namelist():
            check_public_name(name)
    if verifier := project.get("wheel_check"):
        runpy.run_path(str(source / verifier))["inspect_wheel"](wheel)
    return wheel


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    projects = {project["id"]: project for project in load_projects(root, "HEAD")}
    if args.project not in projects:
        parser.error(f"Unknown project: {args.project}")
    project = projects[args.project]
    version = project_version(root, project)
    build = {"source": source_zip, "wheel": python_wheel}[project["kind"]]
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output) as directory:
        work = Path(directory).resolve()
        source = export_project(root, project["path"], work)
        asset = build(root, project, source, version, work)
        asset.replace(args.output / asset.name)
        print(args.output / asset.name)


if __name__ == "__main__":
    main()
