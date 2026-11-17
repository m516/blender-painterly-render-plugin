"""`tools/release.py`: versions, tags, wheel checks, the source tarball and the checksums (T8.1).

The tool is imported by file path, as `tests/core/test_symbol_audit_parsers.py` imports
`tools/symbol_audit.py`: `tools/` is not a package. Nothing here runs Blender, so the tests are
fast; `tests/blender_it/test_release_package.py` runs the real package step. git is required.

Every comparison is exact: a byte differs or it does not.
"""

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE_TOOL = REPO_ROOT / "tools" / "release.py"

# The platform tag sets of the three release wheels (PEP 425, PEP 600): the manylinux x86_64 tag
# set that auditwheel writes on the manylinux_2_28 image, macOS arm64 at deployment target 11.0, and
# win_amd64 (pyproject.toml, [tool.cibuildwheel]).
LINUX_TAGS = "manylinux_2_27_x86_64.manylinux_2_28_x86_64"
MACOS_TAGS = "macosx_11_0_arm64"
WINDOWS_TAGS = "win_amd64"
STANDARD_TAG_SETS = (LINUX_TAGS, MACOS_TAGS, WINDOWS_TAGS)


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a tool by file path; `tools/` is not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = _load_by_path("release", RELEASE_TOOL)

VERSION = release.release_version(REPO_ROOT)
EXTENSION_ID = release.read_manifest(REPO_ROOT)["id"]
PYPROJECT = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
EMBREE_COMMIT = release.embree_commit(REPO_ROOT)
PYTHON_TAG = PYPROJECT["tool"]["scikit-build"]["wheel"]["py-api"]


def standard_wheel_name(version: str, platform_tags: str) -> str:
    """The wheel file name of one platform tag set, PEP 427."""
    return f"painterly_core-{version}-{PYTHON_TAG}-abi3-{platform_tags}.whl"


def write_synthetic_wheel(directory: Path, name: str) -> Path:
    """Write a synthetic wheel named ``name`` into ``directory`` and return its path.

    Blender's build never opens a wheel, so a zip with the one ``WHEEL`` member is packed exactly
    like a real wheel.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"painterly_core-{VERSION}.dist-info/WHEEL", "Wheel-Version: 1.0\n")
    return path


def standard_wheels(directory: Path, version: str = VERSION) -> list[Path]:
    """The three standard synthetic wheels, in `release.RELEASE_PLATFORMS` order."""
    return [
        write_synthetic_wheel(directory, standard_wheel_name(version, tags))
        for tags in STANDARD_TAG_SETS
    ]


def test_source_versions_names_the_three_sources_and_they_agree() -> None:
    versions = release.source_versions(REPO_ROOT)
    assert tuple(versions) == release.VERSION_SOURCES
    assert set(versions.values()) == {VERSION}


def _write_version_sources(root: Path, *, manifest: str, pyproject: str, cmake: str) -> None:
    """Write the three version sources under ``root``."""
    addon = root / "src" / "blender" / "addon"
    addon.mkdir(parents=True, exist_ok=True)
    (addon / "blender_manifest.toml").write_text(manifest, encoding="utf-8")
    (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    (root / "CMakeLists.txt").write_text(cmake, encoding="utf-8")


def test_release_version_names_every_source_when_they_disagree(tmp_path: Path) -> None:
    _write_version_sources(
        tmp_path,
        manifest='id = "painterly"\nversion = "0.1.0"\n',
        pyproject='[project]\nname = "painterly-core"\nversion = "0.1.1"\n',
        cmake="project(painterly VERSION 0.1.0 LANGUAGES C CXX)\n",
    )
    with pytest.raises(release.ReleaseError) as raised:
        release.release_version(tmp_path)
    message = str(raised.value)
    for name in release.VERSION_SOURCES:
        assert name in message
    assert "0.1.0" in message
    assert "0.1.1" in message


@pytest.mark.parametrize(
    ("cmake", "manifest", "pyproject", "expected"),
    [
        # No VERSION at all.
        (
            "project(painterly LANGUAGES C CXX)\n",
            'version = "0.1.0"\n',
            '[project]\nversion = "0.1.0"\n',
            "CMakeLists.txt",
        ),
        # A four-component version is no `project(painterly VERSION X.Y.Z` line.
        (
            "project(painterly VERSION 0.1.0.1)\n",
            'version = "0.1.0"\n',
            '[project]\nversion = "0.1.0"\n',
            "CMakeLists.txt",
        ),
        # The manifest has no version key.
        (
            "project(painterly VERSION 0.1.0)\n",
            'id = "painterly"\n',
            '[project]\nversion = "0.1.0"\n',
            "blender_manifest.toml",
        ),
        # pyproject is not valid TOML.
        (
            "project(painterly VERSION 0.1.0)\n",
            'version = "0.1.0"\n',
            "[project\n",
            "pyproject.toml",
        ),
    ],
    ids=["cmake-no-version", "cmake-four-components", "manifest-no-version", "pyproject-bad-toml"],
)
def test_release_version_names_the_offending_file(
    tmp_path: Path, cmake: str, manifest: str, pyproject: str, expected: str
) -> None:
    _write_version_sources(tmp_path, manifest=manifest, pyproject=pyproject, cmake=cmake)
    with pytest.raises(release.ReleaseError) as raised:
        release.release_version(tmp_path)
    assert expected in str(raised.value)


@pytest.mark.parametrize(("tag", "expected"), [("v0.1.0", "release")])
def test_classify_tag_reads_a_release_tag(tag: str, expected: str) -> None:
    assert release.classify_tag(tag, "0.1.0") == expected


@pytest.mark.parametrize("tag", ["v0.1.0-dryrun.1", "v0.1.0-dryrun.12"])
def test_classify_tag_reads_a_dry_run_tag(tag: str) -> None:
    assert release.classify_tag(tag, "0.1.0") == "dry-run"


@pytest.mark.parametrize(
    "tag",
    [
        "v0.2.0",
        "v0.2.0-dryrun.1",
        "v0.1.0-rc.1",
        "v0.1",
        "0.1.0",
        "v0.1.0-dryrun.",
        "v0.1.0-dryrun.1x",
        "v0.1.0-dryrun",
        "refs/tags/v0.1.0",
    ],
)
def test_classify_tag_refuses_another_tag(tag: str) -> None:
    with pytest.raises(release.ReleaseError):
        release.classify_tag(tag, "0.1.0")


def _run_release(*args: str) -> subprocess.CompletedProcess[str]:
    """Run `tools/release.py` under `-I` from the repository root."""
    return subprocess.run(
        [sys.executable, "-I", str(RELEASE_TOOL), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def test_plan_reads_a_release_tag() -> None:
    proc = _run_release("plan", "--tag", f"v{VERSION}")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == f"mode=release\nversion={VERSION}\n"


@pytest.mark.parametrize("args", [("--tag", f"v{VERSION}-dryrun.3"), ("--dispatch",)])
def test_plan_reads_a_dry_run(args: tuple[str, ...]) -> None:
    proc = _run_release("plan", *args)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == f"mode=dry-run\nversion={VERSION}\n"


def test_plan_fails_without_output_for_another_tag() -> None:
    proc = _run_release("plan", "--tag", f"v{VERSION}-rc.1")
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert f"v{VERSION}-rc.1" in proc.stderr


def test_zip_name_prints_the_zip_of_a_platform() -> None:
    proc = _run_release("zip-name", "--platform", "windows-x64")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == f"{EXTENSION_ID}-{VERSION}-windows_x64.zip\n"


def test_asset_names_are_the_five_painterly_assets() -> None:
    assert release.asset_names("painterly", "0.1.0") == [
        "SHA256SUMS",
        "painterly-0.1.0-linux_x64.zip",
        "painterly-0.1.0-macos_arm64.zip",
        "painterly-0.1.0-source.tar.gz",
        "painterly-0.1.0-windows_x64.zip",
    ]


def test_release_asset_names_are_sorted_and_number_six() -> None:
    commit = "a" * 40
    assert release.release_asset_names("painterly", "0.1.0", commit) == [
        "SHA256SUMS",
        f"embree-{commit}-source.tar.gz",
        "painterly-0.1.0-linux_x64.zip",
        "painterly-0.1.0-macos_arm64.zip",
        "painterly-0.1.0-source.tar.gz",
        "painterly-0.1.0-windows_x64.zip",
    ]


def test_check_wheels_maps_each_platform_to_its_wheel(tmp_path: Path) -> None:
    wheels = standard_wheels(tmp_path)
    assert release.check_wheels(tmp_path, REPO_ROOT) == {
        platform: wheel for platform, wheel in zip(release.RELEASE_PLATFORMS, wheels, strict=True)
    }


def _bumped(version: str) -> str:
    """``version`` with its last component incremented by one."""
    *head, last = version.split(".")
    return ".".join([*head, str(int(last) + 1)])


@pytest.mark.parametrize(
    "damage",
    [
        "macos-missing",
        "extra-manylinux",
        "unrepaired-linux",
        "bumped-version",
        "cp313-wheel",
        "foreign-distribution",
        "extra-file",
    ],
)
def test_check_wheels_refuses_another_wheel_set(tmp_path: Path, damage: str) -> None:
    wheels = standard_wheels(tmp_path)
    linux, macos, windows = wheels
    if damage == "macos-missing":
        macos.unlink()
    elif damage == "extra-manylinux":
        write_synthetic_wheel(tmp_path, standard_wheel_name(VERSION, "manylinux_2_28_x86_64"))
    elif damage == "unrepaired-linux":
        linux.unlink()
        write_synthetic_wheel(tmp_path, standard_wheel_name(VERSION, "linux_x86_64"))
    elif damage == "bumped-version":
        macos.unlink()
        write_synthetic_wheel(tmp_path, standard_wheel_name(_bumped(VERSION), MACOS_TAGS))
    elif damage == "cp313-wheel":
        windows.unlink()
        write_synthetic_wheel(tmp_path, f"painterly_core-{VERSION}-cp313-cp313-win_amd64.whl")
    elif damage == "foreign-distribution":
        windows.unlink()
        write_synthetic_wheel(tmp_path, f"other_pkg-{VERSION}-{PYTHON_TAG}-abi3-win_amd64.whl")
    else:
        (tmp_path / "notes.txt").write_text("not a wheel\n", encoding="utf-8")
    with pytest.raises(release.ReleaseError):
        release.check_wheels(tmp_path, REPO_ROOT)


@pytest.fixture(scope="module")
def source_tarball(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`git archive` of HEAD, written once for the tarball tests."""
    out_dir = tmp_path_factory.mktemp("tarball")
    return release.write_source_tarball(REPO_ROOT, out_dir)


def test_source_tarball_is_the_tracked_tree(source_tarball: Path) -> None:
    assert source_tarball.name == release.source_tarball_name(EXTENSION_ID, VERSION)
    release.verify_source_tarball(source_tarball, REPO_ROOT)
    with tarfile.open(source_tarball, "r:gz") as archive:
        regular = [member for member in archive.getmembers() if member.isreg()]
    assert len(regular) == len(release.git_tree(REPO_ROOT))


def _rebuild(
    source: Path,
    target: Path,
    *,
    append: bytes | None = None,
    drop: str | None = None,
    extra: bool = False,
    comment: str | None = None,
) -> None:
    """Copy ``source`` to ``target`` with one tampering applied.

    ``tarfile`` writes the global pax headers when the archive is opened, so the ``comment``
    variant sets them in the ``pax_headers`` argument, before any member is added.
    """
    prefix = f"{EXTENSION_ID}-{VERSION}/"
    with tarfile.open(source, "r:gz") as tin:
        pax = dict(tin.pax_headers)
    if comment is not None:
        pax["comment"] = comment
    with (
        tarfile.open(source, "r:gz") as tin,
        tarfile.open(target, "w:gz", format=tarfile.PAX_FORMAT, pax_headers=pax) as tout,
    ):
        for member in tin.getmembers():
            if member.name == f"{prefix}LICENSE" and drop is not None:
                continue
            if not member.isreg():
                tout.addfile(member)
                continue
            data = tin.extractfile(member)
            assert data is not None
            contents = data.read()
            if member.name == f"{prefix}LICENSE" and append is not None:
                contents += append
            info = tarfile.TarInfo(member.name)
            info.mode = member.mode
            info.mtime = member.mtime
            info.size = len(contents)
            tout.addfile(info, io.BytesIO(contents))
        if extra:
            contents = b"not a tracked file\n"
            info = tarfile.TarInfo(f"{prefix}EXTRA")
            info.mode = 0o644
            info.size = len(contents)
            tout.addfile(info, io.BytesIO(contents))


def test_verify_source_tarball_refuses_a_changed_file(source_tarball: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "changed.tar.gz"
    _rebuild(source_tarball, tampered, append=b"\n")
    with pytest.raises(release.ReleaseError, match="LICENSE"):
        release.verify_source_tarball(tampered, REPO_ROOT)


def test_verify_source_tarball_refuses_a_missing_file(source_tarball: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "dropped.tar.gz"
    _rebuild(source_tarball, tampered, drop="LICENSE")
    with pytest.raises(release.ReleaseError, match="LICENSE"):
        release.verify_source_tarball(tampered, REPO_ROOT)


def test_verify_source_tarball_refuses_an_extra_file(source_tarball: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "extra.tar.gz"
    _rebuild(source_tarball, tampered, extra=True)
    with pytest.raises(release.ReleaseError, match="EXTRA"):
        release.verify_source_tarball(tampered, REPO_ROOT)


def test_verify_source_tarball_refuses_another_commit(source_tarball: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "other-commit.tar.gz"
    _rebuild(source_tarball, tampered, comment="0" * 40)
    head = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    with pytest.raises(release.ReleaseError) as raised:
        release.verify_source_tarball(tampered, REPO_ROOT)
    assert head in str(raised.value)


def test_git_tree_refuses_a_non_sha1_repository(tmp_path: Path) -> None:
    subprocess.run(
        ["git", "init", "--object-format=sha256", str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    with pytest.raises(release.ReleaseError) as raised:
        release.git_tree(tmp_path)
    message = str(raised.value)
    assert "sha256" in message
    assert str(tmp_path) in message


def test_write_sha256sums_hashes_every_other_file(tmp_path: Path) -> None:
    (tmp_path / "b.zip").write_bytes(b"b")
    (tmp_path / "a.tar.gz").write_bytes(b"a")
    path = release.write_sha256sums(tmp_path)
    expected = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in [("a.tar.gz", b"a"), ("b.zip", b"b")]
    )
    assert path.read_bytes() == expected.encode("utf-8")
    # SHA256SUMS never hashes itself, so a second run gives the same bytes.
    assert release.write_sha256sums(tmp_path).read_bytes() == expected.encode("utf-8")


def test_write_notes_lists_every_hashed_file(tmp_path: Path) -> None:
    (tmp_path / "b.zip").write_bytes(b"b")
    (tmp_path / "a.tar.gz").write_bytes(b"a")
    release.write_sha256sums(tmp_path)
    notes = tmp_path / "notes.md"
    release.write_notes(notes, tmp_path, REPO_ROOT, EMBREE_COMMIT)
    text = notes.read_text(encoding="utf-8")
    assert release.embree_source_tarball_name(EMBREE_COMMIT) in text
    rows = [
        f"| `{name}` | {(tmp_path / name).stat().st_size} | `{hashlib.sha256(data).hexdigest()}` |"
        for name, data in [("a.tar.gz", b"a"), ("b.zip", b"b")]
    ]
    positions = [text.index(row) for row in rows]
    assert positions == sorted(positions)
    head = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert head in text


# --- Embree is pinned by commit and shipped as source
# (REL.1 LICENCES-1, LICENCES-2, WORKFLOWS-1) ---

WORKFLOWS = (
    ".github/workflows/ci.yml",
    ".github/workflows/wheels.yml",
    ".github/workflows/release.yml",
)


def test_the_pin_is_a_full_commit_in_the_cmake_module() -> None:
    assert len(EMBREE_COMMIT) == 40
    text = (REPO_ROOT / "cmake" / "painterly_embree.cmake").read_text(encoding="utf-8")
    assert f"GIT_TAG {EMBREE_COMMIT}" in text
    assert "GIT_TAG v4.4.1" not in text


# A workflow's Embree clone: `git clone ... RenderKit/embree.git <dir>`, then the checkout of that
# directory: `git -C <dir> checkout --detach <40 hex>`.
EMBREE_CLONE = re.compile(r"git clone\b[^\n]*?RenderKit/embree\.git\s+(\S+)")
EMBREE_CHECKOUT = re.compile(r"git -C\s+(\S+)\s+checkout --detach\s+([0-9a-f]{40})\b")


def _embree_clones_and_checkouts(text: str) -> tuple[list[str], list[tuple[str, str]]]:
    return EMBREE_CLONE.findall(text), EMBREE_CHECKOUT.findall(text)


@pytest.mark.parametrize("rel", WORKFLOWS)
def test_every_embree_clone_checks_out_the_pinned_commit(rel: str) -> None:
    """Mutant: a wrong checkout sha. Each workflow clones Embree once and checks out the pin."""
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    assert "--branch v4.4.1" not in text, rel
    clones, checkouts = _embree_clones_and_checkouts(text)
    assert len(clones) == 1, (rel, clones)
    assert checkouts == [(clones[0], EMBREE_COMMIT)], rel


def test_the_release_package_reads_the_directory_the_workflow_clones() -> None:
    """release.yml hands the clone to `release.py package --embree-src`."""
    text = (REPO_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    clones, _ = _embree_clones_and_checkouts(text)
    assert f"--embree-src {clones[0]} " in text


@pytest.mark.parametrize("rel", (".github/workflows/ci.yml", ".github/workflows/wheels.yml"))
def test_the_embree_cache_key_names_the_pinned_commit(rel: str) -> None:
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    keys = re.findall(r"^\s*key: (embree-src-\S+)$", text, re.MULTILINE)
    assert keys == [f"embree-src-{EMBREE_COMMIT}"], rel


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


def _fake_repo(path: Path, files: dict[str, bytes]) -> str:
    """A git repository at ``path`` with one commit of ``files``; returns the commit id."""
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for name, data in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if name.endswith(".sh") else 0o644)
    _git(path, "add", "-A")
    _git(
        path,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-q",
        "-m",
        "fake Embree",
    )
    return _git(path, "rev-parse", "HEAD").strip()


FAKE_EMBREE_FILES = {
    "LICENSE.txt": b"Apache License\n",
    "common/a.h": b"int a;\n",
    "kernels/b.cpp": b"int b;\n",
    "tool.sh": b"#!/bin/sh\n",
}


@pytest.fixture
def fake_embree(tmp_path: Path) -> tuple[Path, str, Path]:
    """A fake Embree clone, and the source tarball written from its commit."""
    repo = tmp_path / "embree"
    commit = _fake_repo(repo, FAKE_EMBREE_FILES)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    return repo, commit, release.write_embree_source_tarball(repo, commit, out_dir)


def _rewrite_embree(
    source: Path,
    target: Path,
    commit: str,
    *,
    change: dict[str, bytes] | None = None,
    drop: str | None = None,
    comment: str | None = None,
) -> None:
    """Copy the Embree tarball ``source`` to ``target`` with one tampering applied."""
    prefix = f"embree-{commit}/"
    with tarfile.open(source, "r:gz") as tin:
        pax = dict(tin.pax_headers)
        members = [(m, tin.extractfile(m).read() if m.isreg() else None) for m in tin.getmembers()]
    if comment is not None:
        pax["comment"] = comment
    with tarfile.open(target, "w:gz", format=tarfile.PAX_FORMAT, pax_headers=pax) as tout:
        for member, data in members:
            if member.isreg():
                name = member.name[len(prefix) :]
                if drop is not None and name == drop:
                    continue
                if change is not None and name in change:
                    data = change[name]
                info = tarfile.TarInfo(member.name)
                info.mode = member.mode
                info.size = len(data)
                tout.addfile(info, io.BytesIO(data))
            else:
                tout.addfile(member)


def test_embree_source_tarball_is_the_pinned_tree(fake_embree: tuple[Path, str, Path]) -> None:
    repo, commit, tarball = fake_embree
    assert tarball.name == release.embree_source_tarball_name(commit)
    release.verify_embree_source_tarball(tarball, repo, commit)
    with tarfile.open(tarball, "r:gz") as archive:
        regular = [member for member in archive.getmembers() if member.isreg()]
    assert len(regular) == len(FAKE_EMBREE_FILES)


def test_embree_source_tarball_keeps_each_blob_byte_for_byte(
    fake_embree: tuple[Path, str, Path],
) -> None:
    repo, commit, tarball = fake_embree
    with tarfile.open(tarball, "r:gz") as archive:
        for name, data in FAKE_EMBREE_FILES.items():
            extracted = archive.extractfile(f"embree-{commit}/{name}")
            assert extracted is not None and extracted.read() == data
        assert archive.getmember(f"embree-{commit}/tool.sh").mode & 0o100


def test_verify_embree_refuses_a_tampered_file(
    fake_embree: tuple[Path, str, Path], tmp_path: Path
) -> None:
    repo, commit, tarball = fake_embree
    tampered = tmp_path / "tampered.tar.gz"
    _rewrite_embree(tarball, tampered, commit, change={"common/a.h": b"int a = 1;\n"})
    with pytest.raises(release.ReleaseError, match="common/a.h"):
        release.verify_embree_source_tarball(tampered, repo, commit)


def test_verify_embree_refuses_a_missing_file(
    fake_embree: tuple[Path, str, Path], tmp_path: Path
) -> None:
    repo, commit, tarball = fake_embree
    tampered = tmp_path / "dropped.tar.gz"
    _rewrite_embree(tarball, tampered, commit, drop="kernels/b.cpp")
    with pytest.raises(release.ReleaseError, match="kernels/b.cpp"):
        release.verify_embree_source_tarball(tampered, repo, commit)


def test_verify_embree_refuses_another_commit(
    fake_embree: tuple[Path, str, Path], tmp_path: Path
) -> None:
    repo, commit, tarball = fake_embree
    tampered = tmp_path / "other.tar.gz"
    _rewrite_embree(tarball, tampered, commit, comment="0" * 40)
    with pytest.raises(release.ReleaseError, match="archived from commit"):
        release.verify_embree_source_tarball(tampered, repo, commit)


def test_write_embree_refuses_a_commit_the_repository_lacks(
    fake_embree: tuple[Path, str, Path], tmp_path: Path
) -> None:
    repo, _, _ = fake_embree
    with pytest.raises(release.ReleaseError):
        release.write_embree_source_tarball(repo, "0" * 40, tmp_path)


@pytest.mark.slow
def test_embree_source_tarball_of_the_pinned_clone(tmp_path: Path) -> None:
    """The real Embree commit, from the clone that ``PAINTERLY_EMBREE_SRC`` names.

    The clone defaults to ``.cache/src/embree``, where CI and ``make.sh`` put it, as blender-it's
    release test does. A clone without the pinned commit fails the test; it does not skip.
    """
    clone = Path(os.environ.get("PAINTERLY_EMBREE_SRC") or REPO_ROOT / ".cache" / "src" / "embree")
    found = subprocess.run(
        ["git", "-C", str(clone), "cat-file", "-e", f"{EMBREE_COMMIT}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if found.returncode != 0:
        pytest.fail(
            f"no Embree clone holds {EMBREE_COMMIT} under {clone}; set PAINTERLY_EMBREE_SRC"
        )
    tarball = release.write_embree_source_tarball(clone, EMBREE_COMMIT, tmp_path)
    release.verify_embree_source_tarball(tarball, clone, EMBREE_COMMIT)


# --- The dirty-tree refusal (REL.1 WORKFLOWS-2, narrowed by M8-FIX-REL1b) ---


def test_check_clean_tree_passes_a_clean_repository(tmp_path: Path) -> None:
    repo = tmp_path / "clean"
    _fake_repo(repo, {"a.txt": b"a\n", "src/blender/addon/__init__.py": b"x\n"})
    assert release.check_clean_tree(repo) == []


def test_check_clean_tree_refuses_a_modified_tracked_file(tmp_path: Path) -> None:
    repo = tmp_path / "dirty"
    _fake_repo(repo, {"a.txt": b"a\n"})
    (repo / "a.txt").write_bytes(b"changed\n")
    with pytest.raises(release.ReleaseError, match="dirty"):
        release.check_clean_tree(repo)


# One untracked path per STAGED_PATHS entry, written out so that dropping an entry fails a test:
# a directory entry gets a file inside it, a file entry is the file itself.
UNTRACKED_STAGED_PATHS: dict[str, str] = {
    "src": "src/blender/addon/new.py",
    "cmake": "cmake/new.cmake",
    "third_party": "third_party/cycles/new.h",
    "tools": "tools/new.py",
    "LICENSES": "LICENSES/new.txt",
    "CMakeLists.txt": "CMakeLists.txt",
    "pyproject.toml": "pyproject.toml",
    "LICENSE": "LICENSE",
    "THIRD_PARTY_NOTICES.md": "THIRD_PARTY_NOTICES.md",
}


def test_staged_paths_are_the_paths_the_release_reads() -> None:
    """The wheel build runs tools/gen_svm_switch.py and tools/gen_fragment_units.py, so tools/
    is read (src/cycles/CMakeLists.txt)."""
    assert set(release.STAGED_PATHS) == set(UNTRACKED_STAGED_PATHS)
    assert len(release.STAGED_PATHS) == len(UNTRACKED_STAGED_PATHS)


@pytest.mark.parametrize("path", sorted(UNTRACKED_STAGED_PATHS.values()))
def test_check_clean_tree_refuses_an_untracked_file_under_a_staged_path(
    tmp_path: Path, path: str
) -> None:
    repo = tmp_path / "dirty"
    _fake_repo(repo, {"a.txt": b"a\n"})
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"new\n")
    with pytest.raises(release.ReleaseError, match="dirty") as raised:
        release.check_clean_tree(repo)
    assert f"?? {path}" in str(raised.value)


def test_check_clean_tree_allows_an_untracked_file_under_tests_and_names_it(tmp_path: Path) -> None:
    repo = tmp_path / "benchmark"
    _fake_repo(repo, {"a.txt": b"a\n"})
    (repo / "tests").mkdir()
    (repo / "tests" / "bench.blend").write_bytes(b"blend\n")
    assert release.check_clean_tree(repo) == ["tests/bench.blend"]


def test_write_notes_names_the_untracked_files(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_bytes(b"a")
    release.write_sha256sums(tmp_path)
    notes = tmp_path / "notes.md"
    untracked = ["tests/bench.blend", "x y.txt"]
    release.write_notes(notes, tmp_path, REPO_ROOT, EMBREE_COMMIT, untracked)
    text = notes.read_text(encoding="utf-8")
    assert (
        " Untracked files outside the paths the release reads, in no asset: "
        "`tests/bench.blend`, `x y.txt`.\n"
    ) in text


def test_write_notes_without_untracked_files_has_no_untracked_line(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_bytes(b"a")
    release.write_sha256sums(tmp_path)
    notes = tmp_path / "notes.md"
    release.write_notes(notes, tmp_path, REPO_ROOT, EMBREE_COMMIT)
    assert "Untracked" not in notes.read_text(encoding="utf-8")


def test_package_refuses_a_dirty_tree_before_it_writes_anything(tmp_path: Path) -> None:
    repo = tmp_path / "dirty"
    _fake_repo(repo, {"a.txt": b"a\n"})
    (repo / "a.txt").write_bytes(b"changed\n")
    out_dir = tmp_path / "release"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(RELEASE_TOOL),
            "package",
            "--blender",
            str(tmp_path / "no-blender"),
            "--wheel-dir",
            str(tmp_path / "wheels"),
            "--embree-src",
            str(tmp_path / "embree"),
            "--out-dir",
            str(out_dir),
            "--notes",
            str(tmp_path / "notes.md"),
            "--work-dir",
            str(tmp_path / "work"),
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert proc.stderr.startswith("release: "), proc.stderr
    assert "the working tree is dirty" in proc.stderr
    assert not out_dir.exists()


# --- The demo asset library in every zip (V1X-EXACT-12) ---
# No Blender runs here: `subprocess.run` is replaced by a fake that succeeds, and that writes the
# two demo files when make_demo_assets.py is "run". tests/blender_it/test_release_package.py runs
# the real Blender.

DEMO_ASSET_BYTES = {
    "painterly_demo_scenes.blend": b"demo scenes\n",
    "blender_assets.cats.txt": b"catalog\n",
}


def _demo_assets(directory: Path) -> Path:
    """A directory holding the two demo asset files, as make_demo_assets.py writes them."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in DEMO_ASSET_BYTES.items():
        (directory / name).write_bytes(data)
    return directory


def _native_wheels(directory: Path) -> dict[str, Path]:
    """The three standard wheels, each with a ``_painterly`` module at its top level (CMake's
    install), keyed by platform. ``_native_module`` extracts that module."""
    directory.mkdir(parents=True, exist_ok=True)
    wheels: dict[str, Path] = {}
    for platform, tags in zip(release.RELEASE_PLATFORMS, STANDARD_TAG_SETS, strict=True):
        path = directory / standard_wheel_name(VERSION, tags)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"painterly_core-{VERSION}.dist-info/WHEEL", "Wheel-Version: 1.0\n")
            archive.writestr("_painterly.abi3.so", b"native module\n")
        wheels[platform] = path
    return wheels


def _extension_zip(
    path: Path,
    platform: str,
    wheels: dict[str, Path],
    assets: dict[str, bytes] | None,
    build_id: str | None = None,
) -> Path:
    """An extension zip that passes every check of ``verify_extension_zip`` except the ones on
    the demo library: ``assets`` names the files to put under ``assets/``, or none when ``None``.

    The manifest is the source manifest with the wheel and platform keys, plus the generated
    table of Blender's ``--split-platforms`` build, exactly as ``build_extension`` writes it.
    ``build_id.py`` is the build's stamp of this platform's wheel, unless ``build_id`` gives the
    file's text instead.
    """
    build_id_source = REPO_ROOT / release.ADDON_DIR / release.build_extension.BUILD_ID_MODULE
    if build_id is None:
        wheel_version = release.build_extension.parse_wheel_filename(wheels[platform].name).version
        build_id = release.build_extension.stamp_build_id_text(
            build_id_source, build_id_source.read_text(encoding="utf-8"), wheel_version
        )
    with tempfile.TemporaryDirectory() as scratch:
        manifest = Path(scratch) / release.MANIFEST_NAME
        shutil.copyfile(REPO_ROOT / release.ADDON_DIR / release.MANIFEST_NAME, manifest)
        release.build_extension._write_manifest_platforms(
            manifest,
            list(release.RELEASE_PLATFORMS),
            [wheels[p].name for p in release.RELEASE_PLATFORMS],
        )
        text = manifest.read_text(encoding="utf-8") + (
            "\n[build.generated]\n"
            f"platforms = [{json.dumps(platform)}]\n"
            f"wheels = [{json.dumps('./' + release.WHEELS_DIR + '/' + wheels[platform].name)}]\n"
        )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(release.MANIFEST_NAME, text)
        wheel = wheels[platform]
        archive.writestr(f"{release.WHEELS_DIR}/{wheel.name}", wheel.read_bytes())
        for name in release.LICENCE_FILES:
            archive.writestr(name, (REPO_ROOT / name).read_bytes())
        for licence in sorted((REPO_ROOT / release.LICENCE_DIR).iterdir()):
            if licence.is_file():
                archive.writestr(f"{release.LICENCE_DIR}/{licence.name}", licence.read_bytes())
        addon_init = REPO_ROOT / release.ADDON_DIR / "__init__.py"
        archive.writestr("__init__.py", addon_init.read_bytes())
        archive.writestr(release.build_extension.BUILD_ID_MODULE, build_id)
        for name, data in (assets or {}).items():
            archive.writestr(f"assets/{name}", data)
    return path


@pytest.fixture
def fake_blender(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every run of a command whose program ends in ``blender`` succeeds, without Blender.

    The make_demo_assets.py run writes the two demo files into its output directory (its last
    argument), and checks that the native module of the linux-x64 wheel is where the build
    directory (the argument after ``--``) says. Returns the argument lists of those runs.
    """
    calls: list[list[str]] = []
    real_run = subprocess.run

    def run(argv, *args, **kwargs):
        if not str(argv[0]).endswith("blender"):
            return real_run(argv, *args, **kwargs)
        calls.append([str(arg) for arg in argv])
        if str(release.MAKE_DEMO_ASSETS) in calls[-1]:
            build_dir = Path(argv[argv.index("--") + 1])
            assert (build_dir / "src" / "blender" / "_painterly.abi3.so").is_file()
            _demo_assets(Path(argv[-1]))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_native_module_refuses_a_wheel_without_the_module(tmp_path: Path) -> None:
    wheel = tmp_path / "painterly_core-0.0.1-cp312-abi3-win_amd64.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("painterly_core/__init__.py", "")
    with pytest.raises(release.ReleaseError, match="not one _painterly"):
        release._native_module(wheel, tmp_path / "build")


def test_verify_extension_zip_accepts_a_zip_with_the_demo_library(
    tmp_path: Path, fake_blender: list[list[str]]
) -> None:
    wheels = _native_wheels(tmp_path / "wheelhouse")
    zip_path = _extension_zip(tmp_path / "ext.zip", "linux-x64", wheels, assets=DEMO_ASSET_BYTES)
    release.verify_extension_zip(
        zip_path,
        "linux-x64",
        wheels,
        REPO_ROOT,
        tmp_path / "blender",
        _demo_assets(tmp_path / "demo"),
    )
    assert fake_blender[-1][1:] == ["--command", "extension", "validate", str(zip_path)]


@pytest.mark.parametrize(
    "build_id",
    [
        # The build id of another version: a zip whose build_id.py is not its own wheel's.
        'BUILD_ID: str | None = "0.0.0.dev0"\n',
        # The source placeholder, which the build never ships.
        "BUILD_ID: str | None = None\n",
    ],
    ids=["other-version", "placeholder"],
)
def test_verify_extension_zip_refuses_a_build_id_not_of_its_wheel(
    tmp_path: Path, fake_blender: list[list[str]], build_id: str
) -> None:
    wheels = _native_wheels(tmp_path / "wheelhouse")
    zip_path = _extension_zip(
        tmp_path / "ext.zip", "linux-x64", wheels, assets=DEMO_ASSET_BYTES, build_id=build_id
    )
    with pytest.raises(release.ReleaseError, match="build_id.py is not the build id of"):
        release.verify_extension_zip(
            zip_path,
            "linux-x64",
            wheels,
            REPO_ROOT,
            tmp_path / "blender",
            _demo_assets(tmp_path / "demo"),
        )


def test_build_id_check_accepts_the_stamp_of_the_zips_wheel(tmp_path: Path) -> None:
    """The stamp of the wheel's version passes; the unstamped source text is refused."""
    wheels = _native_wheels(tmp_path / "wheelhouse")
    source = REPO_ROOT / release.ADDON_DIR / release.build_extension.BUILD_ID_MODULE
    text = source.read_text(encoding="utf-8")
    stamped = release.build_extension.stamp_build_id_text(source, text, VERSION)
    wheel = wheels["windows-x64"]
    release._check_build_id(tmp_path / "ext.zip", stamped.encode("utf-8"), source, wheel)
    with pytest.raises(release.ReleaseError, match="is not the build id of"):
        release._check_build_id(tmp_path / "ext.zip", text.encode("utf-8"), source, wheel)


@pytest.mark.parametrize("name", sorted(DEMO_ASSET_BYTES))
def test_verify_extension_zip_refuses_a_zip_without_a_demo_asset(
    tmp_path: Path, fake_blender: list[list[str]], name: str
) -> None:
    wheels = _native_wheels(tmp_path / "wheelhouse")
    kept = {key: data for key, data in DEMO_ASSET_BYTES.items() if key != name}
    zip_path = _extension_zip(tmp_path / "ext.zip", "linux-x64", wheels, assets=kept)
    with pytest.raises(release.ReleaseError, match=f"no assets/{re.escape(name)}"):
        release.verify_extension_zip(
            zip_path,
            "linux-x64",
            wheels,
            REPO_ROOT,
            tmp_path / "blender",
            _demo_assets(tmp_path / "demo"),
        )


def test_verify_extension_zip_refuses_a_changed_demo_asset(
    tmp_path: Path, fake_blender: list[list[str]]
) -> None:
    wheels = _native_wheels(tmp_path / "wheelhouse")
    changed = {**DEMO_ASSET_BYTES, "blender_assets.cats.txt": b"changed\n"}
    zip_path = _extension_zip(tmp_path / "ext.zip", "linux-x64", wheels, assets=changed)
    with pytest.raises(release.ReleaseError, match="assets/blender_assets.cats.txt differs"):
        release.verify_extension_zip(
            zip_path,
            "linux-x64",
            wheels,
            REPO_ROOT,
            tmp_path / "blender",
            _demo_assets(tmp_path / "demo"),
        )


def test_package_ships_the_demo_library_in_every_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_blender: list[list[str]]
) -> None:
    """`package` builds the library with the given Blender, and each of the three zips lists the
    two demo files under assets/. The other steps are stubbed: they need git and an Embree clone.
    """
    blender = tmp_path / "blender"
    blender.write_bytes(b"blender\n")
    wheelhouse = tmp_path / "wheelhouse"
    wheels = _native_wheels(wheelhouse)
    out_dir = tmp_path / "release"
    work_dir = tmp_path / "work"

    def fake_build_extension(blender_arg, wheel_list, staging_dir, output_dir, **kwargs):
        # The zips are built before the library exists, so they carry none.
        assert kwargs["assets_dir"] is None
        assert blender_arg == blender
        output_dir.mkdir(parents=True, exist_ok=True)
        zips = []
        for platform in release.RELEASE_PLATFORMS:
            name = release.build_extension.extension_zip_name(EXTENSION_ID, VERSION, platform)
            zips.append(_extension_zip(output_dir / name, platform, wheels, assets=None))
        return zips

    def fake_source_tarball(root, out):
        path = out / release.source_tarball_name(EXTENSION_ID, VERSION)
        path.write_bytes(b"source\n")
        return path

    def fake_embree_tarball(embree_repo, commit, out):
        path = out / release.embree_source_tarball_name(commit)
        path.write_bytes(b"embree\n")
        return path

    monkeypatch.setattr(release, "check_clean_tree", lambda root: [])
    monkeypatch.setattr(release.build_extension, "build_extension", fake_build_extension)
    monkeypatch.setattr(release, "write_source_tarball", fake_source_tarball)
    monkeypatch.setattr(release, "verify_source_tarball", lambda tarball, root: None)
    monkeypatch.setattr(release, "write_embree_source_tarball", fake_embree_tarball)
    monkeypatch.setattr(release, "verify_embree_source_tarball", lambda *args: None)

    paths = release.package(
        REPO_ROOT,
        blender,
        wheelhouse,
        out_dir,
        tmp_path / "notes.md",
        work_dir,
        tmp_path / "embree",
    )
    assert paths == [
        out_dir / name for name in release.release_asset_names(EXTENSION_ID, VERSION, EMBREE_COMMIT)
    ]

    # The library is built once, by the given Blender: the linux-x64 zip is installed into an
    # isolated profile, then make_demo_assets.py runs in background mode.
    linux_zip = out_dir / release.build_extension.extension_zip_name(
        EXTENSION_ID, VERSION, "linux-x64"
    )
    install, make = fake_blender[0], fake_blender[1]
    assert install == [
        str(blender),
        "--command",
        "extension",
        "install-file",
        "-r",
        "user_default",
        "-e",
        str(linux_zip),
    ]
    assert make[:2] == [str(blender), "-b"]
    assert make[make.index("--python") + 1] == str(release.MAKE_DEMO_ASSETS)
    assert make[-2:] == [str(work_dir / "demo-build"), str(work_dir / "demo-assets")]
    assert sum(1 for call in fake_blender if str(release.MAKE_DEMO_ASSETS) in call) == 1
    assert all(call[0] == str(blender) for call in fake_blender)

    for platform in release.RELEASE_PLATFORMS:
        name = release.build_extension.extension_zip_name(EXTENSION_ID, VERSION, platform)
        with zipfile.ZipFile(out_dir / name) as archive:
            assets = sorted(n for n in archive.namelist() if n.startswith("assets/"))
            assert assets == [f"assets/{name}" for name in sorted(DEMO_ASSET_BYTES)], name
            for asset, data in DEMO_ASSET_BYTES.items():
                assert archive.read(f"assets/{asset}") == data, name


def test_build_demo_assets_refuses_a_run_that_writes_no_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def run(argv, *args, **kwargs):
        calls.append([str(arg) for arg in argv])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    wheels = _native_wheels(tmp_path / "wheelhouse")
    zip_path = _extension_zip(tmp_path / "ext.zip", "linux-x64", wheels, assets=None)
    with pytest.raises(release.ReleaseError, match=r"holds \[\], not"):
        release.build_demo_assets(
            tmp_path / "blender", zip_path, wheels["linux-x64"], tmp_path / "work"
        )
    assert len(calls) == 2


# --- The licence notices of what ships (REL.1 LICENCES-3, -4, -6, -8) ---

NOTICES = REPO_ROOT / "THIRD_PARTY_NOTICES.md"
# The GCC Runtime Library Exception, version 3.1, as shipped by the GCC installation (libgcc's
# COPYING.RUNTIME). The digest is of that text; an edit to
# LICENSES/GCC-exception-3.1.txt changes it.
GCC_EXCEPTION = REPO_ROOT / "LICENSES" / "GCC-exception-3.1.txt"
GCC_EXCEPTION_SHA256 = "9d6b43ce4d8de0c878bf16b54d8e7a10d9bd42b75178153e3af6a815bdc90f74"
# The smallpaint kernel citations: a kernel file that cites this upstream file
# carries smallpaint's code.
SMALLPAINT_CITATION = "smallpaint_painterly.cpp"


def _notice_row(prefix: str) -> str:
    rows = [
        line for line in NOTICES.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)
    ]
    assert len(rows) == 1, f"expected one notices row starting {prefix!r}, found {len(rows)}"
    return rows[0]


def test_the_gcc_runtime_exception_text_is_shipped() -> None:
    assert GCC_EXCEPTION.is_file()
    assert hashlib.sha256(GCC_EXCEPTION.read_bytes()).hexdigest() == GCC_EXCEPTION_SHA256
    row = _notice_row("| libstdc++ and libgcc")
    assert "GCC-exception-3.1" in row and "LICENSES/GCC-exception-3.1.txt" in row


def test_the_smallpaint_row_names_every_file_that_cites_smallpaint() -> None:
    """Every source of the shipped module under src/painterly that cites smallpaint is named.

    The scan covers kernel, util and host files alike: a kernel header includes util headers
    (math_double3.h, types_double3.h), and the host copies smallpaint's constants.
    """
    painterly = REPO_ROOT / "src" / "painterly"
    cited = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in painterly.rglob("*")
        if path.suffix in (".h", ".cpp") and SMALLPAINT_CITATION in path.read_text(encoding="utf-8")
    )
    assert "src/painterly/util/math_double3.h" in cited, cited
    row = _notice_row("| smallpaint |")
    missing = [path for path in cited if path not in row]
    assert not missing, "the smallpaint notices row does not name: " + ", ".join(missing)


def test_the_release_workflows_write_fetch_logs_only_under_the_ignored_cache() -> None:
    """Mutant: `tee fetch.log` in the repository root. `release.py package` refuses untracked files.

    Each fetch_blender log path must sit under .cache/ (git-ignored), and the sed that reads the
    path line must read the same file.
    """
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".cache/" in gitignore
    for rel in (".github/workflows/release.yml", ".github/workflows/wheels.yml"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        logs = re.findall(r"fetch_blender\.py[^\n]*\| tee (\S+)", text)
        assert logs, rel
        for log in logs:
            assert log == ".cache/fetch.log", (rel, log)
            assert f'executable: //p" {log}' in text, rel


def test_the_cycles_row_names_the_modified_colorspace_shim() -> None:
    assert "util/colorspace.h" in _notice_row("| Cycles |")


def test_the_embree_row_names_the_pinned_commit() -> None:
    assert EMBREE_COMMIT in _notice_row("| Embree 4.4.1 |")
