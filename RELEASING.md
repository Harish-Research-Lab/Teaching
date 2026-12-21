# Releasing a teaching project

Teaching releases projects independently. A commit on a development branch can be tested without publishing anything. When an update reaches `main`, GitHub checks which projects have changed and builds a download for each affected project.

| Project | Version file | Public download |
| --- | --- | --- |
| Flow Visualizer | `Fluids Mechanics/flowVisualizer/VERSION` | A source ZIP containing the app, its requirements and licence information. |
| Structures 2 Tutor | `Solids and Structures/Structures2Tutor/pyproject.toml` | A Python wheel for the lecturer application. Staff distribute student installers through the private course channel. |

## Make a software change

1. Edit the project on a branch. Choose **patch** for a backwards-compatible fix, **minor** for a backwards-compatible feature, or **major** for a breaking change. The following example updates only Flow Visualizer’s version from 0.1.0 to 0.1.1. Run it from Teaching with Python 3.11 or later.

   ```sh
   python3 .github/scripts/project_releases.py bump flow-visualizer patch
   ```

2. Commit the version file with the software change. Use `structures2tutor` for tutor changes. If you edit both projects, choose a version for each. Several commits merged together can form one project release.
3. Open a pull request. The checks report which projects will be released and flag a missing version increase. After the changes reach `main` and the project’s checks pass, GitHub publishes its download under a tag such as `flow-visualizer-v0.1.1`. The tag points to the tested commit.

Project notes, tests and repository housekeeping do not trigger a release on their own. Changing a version number alone does not publish a download either. The registry lists which files affect each project’s software.

## Register another project

Add one entry to the [project registry](.github/teaching-projects.json), using a unique ID and a repository-relative directory. Set `kind` to `source` for a ZIP or `wheel` for a Python package. Specify the software files in `inputs`, with paths relative to the project. For example, `*.py` covers Python files at the top of the project, and `src/**` includes files below `src`. Use `exclude_inputs` for exceptions.

Give the project a version file (`VERSION` or `[project].version` in `pyproject.toml`), a README, a requirements file and tests discoverable with `python -m unittest discover -s tests`. Include dependency files and build scripts that affect what users receive in `inputs`. The source ZIP also carries the README, version and licence. A new entry for existing software starts tracking it without publishing an old version. Introducing new software and its registry entry together counts as its first release.

## Preview or retry

To preview the releases for your committed branch, compare it with the lab’s current main branch:

```sh
python3 .github/scripts/project_releases.py plan --base upstream/main --head HEAD
```

Use `origin/main` if your clone names the lab repository `origin`. An empty list means there is nothing to release. If a publish job is interrupted, rerun the failed workflow. For a repaired version bump after a direct push, run **Teaching project checks and releases** manually on `main`, using the full commit IDs immediately before and after the complete update. Use the named project download on the Releases page. GitHub’s standard source archives contain the entire Teaching repository.
