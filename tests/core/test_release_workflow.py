"""`.github/workflows/release.yml`, `wheels.yml` and `static.yml`: the release's jobs (T8.1, T8.2).

PyYAML (YAML 1.1) loads a workflow's `on:` key as the boolean `True`, so the triggers are read as
`wf[True]`, never `wf["on"]`.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"
RELEASE_WORKFLOW = WORKFLOW_DIR / "release.yml"
WHEELS_WORKFLOW = WORKFLOW_DIR / "wheels.yml"
STATIC_WORKFLOW = WORKFLOW_DIR / "static.yml"
RELEASE_TOOL = REPO_ROOT / "tools" / "release.py"

# The seven jobs of the release workflow, in the order they run.
RELEASE_JOBS = ["plan", "wheels", "package", "install", "publish", "pages-check", "pages"]
# The Pages actions static.yml pins; the release pins none of its own (T8.2).
PAGES_ACTIONS = (
    "actions/configure-pages@v5",
    "actions/upload-pages-artifact@v3",
    "actions/deploy-pages@v5",
)


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a tool by file path; `tools/` is not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = _load_by_path("release", RELEASE_TOOL)
release_workflow = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
wheels_workflow = yaml.safe_load(WHEELS_WORKFLOW.read_text(encoding="utf-8"))
static_workflow = yaml.safe_load(STATIC_WORKFLOW.read_text(encoding="utf-8"))
jobs = release_workflow["jobs"]


def test_release_triggers_on_a_tag_and_on_dispatch() -> None:
    assert release_workflow[True] == {"push": {"tags": ["v*"]}, "workflow_dispatch": None}
    assert release_workflow["permissions"] == {"contents": "read"}


def test_release_has_the_seven_jobs() -> None:
    assert list(jobs) == RELEASE_JOBS


def test_wheels_job_calls_the_reusable_workflow() -> None:
    assert jobs["wheels"]["uses"] == "./.github/workflows/wheels.yml"
    assert jobs["wheels"]["needs"] == "plan"


def test_each_job_needs_the_previous_ones() -> None:
    assert jobs["package"]["needs"] == ["plan", "wheels"]
    assert jobs["install"]["needs"] == "package"
    assert jobs["publish"]["needs"] == ["plan", "package", "install"]


def test_only_a_release_tag_publishes() -> None:
    assert jobs["publish"]["if"] == "needs.plan.outputs.mode == 'release'"
    assert jobs["publish"]["permissions"] == {"contents": "write"}
    writers = [
        name
        for name, job in jobs.items()
        if (job.get("permissions") or {}).get("contents") == "write"
    ]
    assert writers == ["publish"]


def test_exactly_one_step_creates_the_release() -> None:
    found = [
        (name, step)
        for name, job in jobs.items()
        # The wheels job is a reusable-workflow call, so it has no steps of its own.
        for step in job.get("steps", [])
        if "gh release" in (step.get("run") or "")
    ]
    assert len(found) == 1
    name, step = found[0]
    assert name == "publish"
    assert "gh release create" in step["run"]
    assert "--verify-tag" in step["run"]
    assert "dist/release/*" in step["run"]


def test_package_builds_the_assets_and_install_renders_through_them() -> None:
    package_runs = [step.get("run") or "" for step in jobs["package"].get("steps", [])]
    assert any("tools/release.py package" in run for run in package_runs)
    install_runs = [step.get("run") or "" for step in jobs["install"].get("steps", [])]
    assert any("tests/blender_it/run_reference.py" in run for run in install_runs)


def test_install_legs_are_the_install_platforms() -> None:
    legs = {entry["platform"] for entry in jobs["install"]["strategy"]["matrix"]["include"]}
    assert legs == set(release.INSTALL_PLATFORMS)
    assert set(release.INSTALL_PLATFORMS) <= set(release.RELEASE_PLATFORMS)


def test_both_workflows_fetch_the_same_blender() -> None:
    assert release_workflow["env"]["BLENDER_VERSION"] == wheels_workflow["env"]["BLENDER_VERSION"]


def test_wheels_is_reusable_and_has_no_tag_trigger() -> None:
    # Comparing the key set also proves that `push` is gone: release.yml calls this workflow on
    # every tag, so a tag builds the wheels once, inside the Release run.
    assert set(wheels_workflow[True]) == {"workflow_call", "workflow_dispatch", "pull_request"}


def _steps(job: dict) -> list[dict]:
    """The steps of a job; a reusable-workflow call has none."""
    return job.get("steps", [])


def _uses(job: dict) -> list[str]:
    """The `uses` values of a job's steps, in order, skipping steps without one."""
    return [step["uses"] for step in _steps(job) if "uses" in step]


def _run_step(job: dict, *texts: str) -> int:
    """The index of the one step whose `run` contains every text of `texts`."""
    found = [
        index
        for index, step in enumerate(_steps(job))
        if all(text in (step.get("run") or "") for text in texts)
    ]
    assert len(found) == 1, f"{texts}: {found}"
    return found[0]


def test_release_package_builds_index() -> None:
    package = _steps(jobs["package"])
    generate = [
        index
        for index, step in enumerate(package)
        if all(
            text in (step.get("run") or "")
            for text in (
                "tools/repo_index.py generate",
                "--assets-dir dist/release",
                '--repository "$GITHUB_REPOSITORY"',
                "--out-dir dist/site",
            )
        )
    ]
    assert len(generate) == 1
    assert generate[0] > _run_step(jobs["package"], "tools/release.py package")
    uploads = [
        step
        for step in package
        if step.get("uses") == "actions/upload-artifact@v4"
        and step.get("with")
        == {
            "name": "site",
            "path": "dist/site/",
            "if-no-files-found": "error",
        }
    ]
    assert len(uploads) == 1


def test_release_publish_carries_the_index() -> None:
    publish = _steps(jobs["publish"])
    downloads = [
        step
        for step in publish
        if step.get("uses") == "actions/download-artifact@v4"
        and step.get("with") == {"name": "site", "path": "dist/site"}
    ]
    assert len(downloads) == 1
    create = [step for step in publish if "gh release create" in (step.get("run") or "")]
    assert len(create) == 1
    # A YAML block scalar ends with a newline, which the run's last line does not have.
    assert (
        create[0]["run"]
        .removesuffix("\n")
        .endswith("dist/release-notes.md dist/release/* dist/site/index.json")
    )


def test_release_pages_check_job() -> None:
    pages_check = jobs["pages-check"]
    assert pages_check["needs"] == ["plan", "package", "publish"]
    assert pages_check["if"] == "needs.plan.outputs.mode == 'release'"
    assert _uses(pages_check) == [
        "actions/checkout@v4",
        "actions/setup-python@v5",
        "actions/download-artifact@v4",
    ]
    downloads = [
        step for step in _steps(pages_check) if step.get("uses") == "actions/download-artifact@v4"
    ]
    assert [step["with"] for step in downloads] == [{"name": "site", "path": "site"}]
    latest = _run_step(pages_check, "releases/latest", 'test "$latest" = "v$VERSION"')
    download = _steps(pages_check).index(downloads[0])
    check_urls = _run_step(pages_check, "tools/repo_index.py check-urls --index site/index.json")
    assert latest < download < check_urls


def test_release_pages_job() -> None:
    pages = jobs["pages"]
    assert pages["needs"] == ["plan", "package", "publish", "pages-check"]
    assert pages["if"] == "needs.plan.outputs.mode == 'release'"
    assert pages["permissions"] == {
        "contents": "read",
        "pages": "write",
        "id-token": "write",
    }
    assert pages["uses"] == "./.github/workflows/static.yml"
    for key in ("steps", "environment", "concurrency"):
        assert key not in pages
    # The deployment is static.yml's: the release holds no Pages permission and no deploy step.
    for name, job in jobs.items():
        permissions = job.get("permissions") or {}
        if name != "pages":
            assert "pages" not in permissions
            assert "id-token" not in permissions
    assert not [
        step
        for job in jobs.values()
        for step in _steps(job)
        if step.get("uses") == "actions/deploy-pages@v5"
    ]


def test_static_workflow_is_the_only_publisher() -> None:
    assert set(static_workflow[True]) == {"push", "workflow_dispatch", "workflow_call"}
    deploy = static_workflow["jobs"]["deploy"]
    assert _uses(deploy) == [
        "actions/checkout@v4",
        "actions/configure-pages@v5",
        "actions/upload-pages-artifact@v3",
        "actions/deploy-pages@v5",
    ]
    fetches = _run_step(deploy, "gh release download", "index.json")
    assert "gh release view" in _steps(deploy)[fetches]["run"]
    # The release pins no Pages action of its own, and the two reusable workflows it calls are
    # wheels.yml (T8.1) and static.yml.
    release_uses = [step["uses"] for job in jobs.values() for step in _steps(job) if "uses" in step]
    assert not [uses for uses in release_uses if uses in PAGES_ACTIONS]
    assert [job["uses"] for job in jobs.values() if job.get("uses", "").startswith("./")] == [
        "./.github/workflows/wheels.yml",
        "./.github/workflows/static.yml",
    ]
