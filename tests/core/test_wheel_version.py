"""The painterly-core wheel's version rule (tools/wheel_version.py) and the add-on's build stamp.

Two source states must give two wheel filenames, so that Blender unpacks the new wheel instead of
keeping the old one of the same name (wheel_manager.py, apply_action). A release build keeps the
plain
version. The build-id override (``PAINTERLY_BUILD_ID_SUFFIX``) adds a suffix to the development
version and never to the release one. The stamp test checks that the staged add-on carries the
version of the wheel it bundles.

Each git test builds its own throwaway repository in ``tmp_path``; the tests do not touch this one.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE = "1.0.0"


def _load_by_path(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


wheel_version = _load_by_path("wheel_version", REPO_ROOT / "tools" / "wheel_version.py")
build_extension = _load_by_path("build_extension", REPO_ROOT / "tools" / "build_extension.py")


@pytest.fixture(autouse=True)
def _no_build_suffix_from_the_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """A suffix exported in the shell must not change the tests' expected versions."""
    monkeypatch.delenv(wheel_version.SUFFIX_ENV, raising=False)


GIT_ENV = {
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        env={**os.environ, **GIT_ENV},
    )


def _make_repo(root: Path) -> Path:
    """A repository with one input file, committed."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "module.cpp").write_text("int a = 1;\n", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


def test_release_mode_is_the_plain_version(tmp_path: Path) -> None:
    """The release rule ignores the source state: the release version, always."""
    repo = _make_repo(tmp_path / "repo")
    assert wheel_version.wheel_version(BASE, "release", repo) == BASE
    (repo / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    assert wheel_version.wheel_version(BASE, "release", repo) == BASE


def test_the_default_mode_is_release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset, the variable selects the release rule, so a release never gets a development name."""
    monkeypatch.delenv(wheel_version.MODE_ENV, raising=False)
    repo = _make_repo(tmp_path / "repo")
    assert wheel_version.wheel_version(BASE, root=repo) == BASE


def test_an_unknown_mode_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PAINTERLY_WHEEL_VERSION"):
        wheel_version.wheel_version(BASE, "nightly", tmp_path)


def test_two_commits_give_two_development_versions(tmp_path: Path) -> None:
    """A new commit changes the sha, so the wheel's filename changes."""
    repo = _make_repo(tmp_path / "repo")
    first = wheel_version.wheel_version(BASE, "dev", repo)
    (repo / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "second")
    second = wheel_version.wheel_version(BASE, "dev", repo)
    assert first != second
    assert wheel_version.DEV_VERSION.match(first) and wheel_version.DEV_VERSION.match(second)
    assert first.startswith(f"{BASE}.dev1+g") and second.startswith(f"{BASE}.dev2+g")


def test_two_edits_of_one_commit_give_two_development_versions(tmp_path: Path) -> None:
    """Uncommitted edits add a digest of the input files, so two dirty states never share a name."""
    repo = _make_repo(tmp_path / "repo")
    clean = wheel_version.wheel_version(BASE, "dev", repo)
    (repo / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    dirty_a = wheel_version.wheel_version(BASE, "dev", repo)
    (repo / "src" / "module.cpp").write_text("int a = 3;\n", encoding="utf-8")
    dirty_b = wheel_version.wheel_version(BASE, "dev", repo)
    assert len({clean, dirty_a, dirty_b}) == 3
    label = {name: name.split("+", 1)[1] for name in (clean, dirty_a, dirty_b)}
    assert label[clean].count(".") == 0
    assert label[dirty_a].count(".") == 1 and label[dirty_b].count(".") == 1


def test_the_same_source_state_gives_the_same_version(tmp_path: Path) -> None:
    """The rule is a function of the source state: the same state always names the same wheel."""
    repo = _make_repo(tmp_path / "repo")
    (repo / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    assert wheel_version.wheel_version(BASE, "dev", repo) == wheel_version.wheel_version(
        BASE, "dev", repo
    )


def test_a_deleted_input_changes_the_digest(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    (repo / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    edited = wheel_version.wheel_version(BASE, "dev", repo)
    (repo / "src" / "module.cpp").unlink()
    deleted = wheel_version.wheel_version(BASE, "dev", repo)
    assert edited != deleted


def test_a_tree_without_git_gets_a_digest_version(tmp_path: Path) -> None:
    """An archive build has no git history: the digest still tells two states apart."""
    root = tmp_path / "archive"
    (root / "src").mkdir(parents=True)
    (root / "src" / "module.cpp").write_text("int a = 1;\n", encoding="utf-8")
    first = wheel_version.wheel_version(BASE, "dev", root)
    (root / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    second = wheel_version.wheel_version(BASE, "dev", root)
    assert first.startswith(f"{BASE}.dev0+nogit.d") and first != second


def test_a_tree_nested_in_another_repository_gets_no_git_version(tmp_path: Path) -> None:
    """A copy inside a git repository (a TMPDIR under a checkout) is not a checkout of its own.

    git answers for the enclosing repository, so the copy must count as having no git: the
    digest version, not the enclosing repository's commit count and sha. The enclosing repository
    ignores the copy, which a naive ``git ls-files`` would turn into an empty input list.
    """
    outer = _make_repo(tmp_path / "outer")
    (outer / ".gitignore").write_text("nested/\n", encoding="utf-8")
    _git(outer, "add", "-A")
    _git(outer, "commit", "-q", "-m", "ignore the nested copy")
    root = outer / "nested"
    (root / "src").mkdir(parents=True)
    (root / "src" / "module.cpp").write_text("int a = 1;\n", encoding="utf-8")
    first = wheel_version.wheel_version(BASE, "dev", root)
    (root / "src" / "module.cpp").write_text("int a = 2;\n", encoding="utf-8")
    second = wheel_version.wheel_version(BASE, "dev", root)
    assert first.startswith(f"{BASE}.dev0+nogit.d") and second.startswith(f"{BASE}.dev0+nogit.d")
    assert first != second
    assert wheel_version._is_checkout(outer) and not wheel_version._is_checkout(root)


def test_the_build_suffix_changes_the_dev_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The override appends its suffix to the local label: one source state, two names."""
    repo = _make_repo(tmp_path / "repo")
    plain = wheel_version.wheel_version(BASE, "dev", repo)
    monkeypatch.setenv(wheel_version.SUFFIX_ENV, "b")
    suffixed = wheel_version.wheel_version(BASE, "dev", repo)
    assert suffixed == f"{plain}.b"
    assert wheel_version.DEV_VERSION.match(suffixed)
    assert suffixed.split("+", 1)[0] == plain.split("+", 1)[0]


def test_the_build_suffix_applies_without_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "archive"
    (root / "src").mkdir(parents=True)
    (root / "src" / "module.cpp").write_text("int a = 1;\n", encoding="utf-8")
    monkeypatch.setenv(wheel_version.SUFFIX_ENV, "x9")
    version = wheel_version.wheel_version(BASE, "dev", root)
    assert version.startswith(f"{BASE}.dev0+nogit.d") and version.endswith(".x9")


def test_release_mode_ignores_the_build_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release build keeps the plain version even when the override is set."""
    repo = _make_repo(tmp_path / "repo")
    monkeypatch.setenv(wheel_version.SUFFIX_ENV, "b")
    assert wheel_version.wheel_version(BASE, "release", repo) == BASE
    monkeypatch.setenv(wheel_version.MODE_ENV, "release")
    assert wheel_version.wheel_version(BASE, root=repo) == BASE


def test_an_empty_build_suffix_is_no_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    plain = wheel_version.wheel_version(BASE, "dev", repo)
    monkeypatch.setenv(wheel_version.SUFFIX_ENV, "")
    assert wheel_version.wheel_version(BASE, "dev", repo) == plain


@pytest.mark.parametrize("bad", ["B", "b-1", "b.c", "b+c", " b"])
def test_a_malformed_build_suffix_is_refused(
    bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The suffix must be a valid local version segment: lowercase letters and digits."""
    repo = _make_repo(tmp_path / "repo")
    monkeypatch.setenv(wheel_version.SUFFIX_ENV, bad)
    with pytest.raises(ValueError, match="PAINTERLY_BUILD_ID_SUFFIX"):
        wheel_version.wheel_version(BASE, "dev", repo)


def test_dynamic_metadata_returns_the_version_field(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scikit-build-core hook returns ``{"version": ...}`` and needs ``base``."""
    monkeypatch.setenv(wheel_version.MODE_ENV, "release")
    assert wheel_version.dynamic_metadata({"base": BASE}, {}) == {"version": BASE}
    with pytest.raises(RuntimeError, match="base"):
        wheel_version.dynamic_metadata({}, {})


def test_the_stage_stamps_the_bundled_wheels_version(tmp_path: Path) -> None:
    """The staged BUILD_ID is the bundled wheel's version, which the native module reports too."""
    addon = tmp_path / "addon"
    addon.mkdir()
    (addon / "build_id.py").write_text("BUILD_ID: str | None = None\n", encoding="utf-8")
    (addon / "blender_manifest.toml").write_text(
        'schema_version = "1.0.0"\nid = "painterly"\nversion = "1.0.0"\n'
        "\n[build]\npaths_exclude_pattern = []\n",
        encoding="utf-8",
    )
    root = tmp_path / "root"
    (root / "LICENSES").mkdir(parents=True)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        (root / name).write_text("text\n", encoding="utf-8")
    (root / "LICENSES" / "Apache-2.0.txt").write_text("text\n", encoding="utf-8")

    version = "1.0.0.dev3+gabcdef123456.d0a1b2c3d"
    wheel = tmp_path / f"painterly_core-{version}-cp312-abi3-linux_x86_64.whl"
    wheel.write_bytes(b"")
    staging = tmp_path / "staging"
    build_extension.stage_extension([wheel], staging, addon_dir=addon, root=root, assets_dir=None)
    stamped = (staging / "build_id.py").read_text(encoding="utf-8")
    assert f'BUILD_ID: str | None = "{version}"' in stamped
    assert "= None" not in stamped


def test_wheels_of_two_builds_are_not_staged_together(tmp_path: Path) -> None:
    """One zip is one build: two wheels with different versions cannot share a stamp."""
    addon = tmp_path / "addon"
    addon.mkdir()
    (addon / "build_id.py").write_text("BUILD_ID: str | None = None\n", encoding="utf-8")
    first = tmp_path / "painterly_core-1.0.0.dev3+gaaaaaaaaaaaa-cp312-abi3-linux_x86_64.whl"
    second = tmp_path / "painterly_core-1.0.0.dev4+gbbbbbbbbbbbb-cp312-abi3-linux_x86_64.whl"
    first.write_bytes(b"")
    second.write_bytes(b"")
    with pytest.raises(build_extension.BuildError, match="not one build"):
        build_extension._stamp_build_id(addon / "build_id.py", [first, second])
