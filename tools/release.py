#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and verify the assets of a Painterly release, and decide what a tag means (card T8.1).

Usage::

    release.py plan (--tag TAG | --dispatch)
    release.py zip-name --platform {linux-x64,macos-arm64,windows-x64}
    release.py package --blender PATH --wheel-dir DIR --embree-src DIR
            [--out-dir dist/release] [--notes dist/release-notes.md] [--work-dir build/release]

The six assets of a release, written into ``--out-dir``:

- ``painterly-<version>-linux_x64.zip``, ``-macos_arm64.zip``, ``-windows_x64.zip``: one extension
  zip per platform, each with exactly that platform's wheel and the demo asset library under
  ``assets/``, built by Blender with ``--split-platforms`` (``tools/build_extension.py``); the
  library is built once by ``tools/make_demo_assets.py`` in Blender (``build_demo_assets``) and
  appended to every zip;
- ``painterly-<version>-source.tar.gz``: ``git archive`` of the tagged commit, prefix
  ``painterly-<version>/``, so it holds every tracked file byte for byte;
- ``embree-<commit>-source.tar.gz``: the tree of the Embree commit that
  ``cmake/painterly_embree.cmake`` pins (REL.1 LICENCES-1), prefix ``embree-<commit>/``, read
  from ``--embree-src`` blob by blob, so every member is the exact blob the commit holds; the
  module links this Embree statically;
- ``SHA256SUMS``: ``<64 lowercase hex>  <name>\\n`` per asset above, sorted by name.

``package`` refuses a dirty working tree: a tracked change (``git status --porcelain
--untracked-files=no`` non-empty), or an untracked file under ``STAGED_PATHS``, the paths the
release reads. The zips are staged from the working tree, so a release is built only from a tree
whose content under those paths is the committed one. An untracked file elsewhere is read by no
asset; the release notes name it.

Every check in this module is an exact equality, never a tolerance: a byte differs or it does not.
Standard library only, because the release workflow runs this tool under ``actions/setup-python``
without the project venv.

``plan`` prints exactly ``mode=<release|dry-run>\\nversion=<X.Y.Z>\\n``, the format of
``$GITHUB_OUTPUT``, and nothing when it fails (``release: <reason>`` on stderr, exit 1), so a
failing run leaves ``$GITHUB_OUTPUT`` untouched.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# The three version sources, in the order the error messages list them.
VERSION_SOURCES: tuple[str, ...] = (
    "src/blender/addon/blender_manifest.toml",
    "pyproject.toml",
    "CMakeLists.txt",
)
RELEASE_PLATFORMS: tuple[str, ...] = (
    "linux-x64",
    "macos-arm64",
    "windows-x64",
)
INSTALL_PLATFORMS: tuple[str, ...] = (
    "linux-x64",
    "windows-x64",
)
CHECKSUMS_NAME = "SHA256SUMS"
MANIFEST_NAME = "blender_manifest.toml"
ADDON_DIR = Path("src") / "blender" / "addon"
LICENCE_FILES: tuple[str, ...] = ("LICENSE", "THIRD_PARTY_NOTICES.md")
LICENCE_DIR = "LICENSES"
# The source tarball's prefix is `<id>-<version>/`; the extension id comes from the manifest.
SOURCE_TARBALL_SUFFIX = "-source.tar.gz"
# Embree's pin: the one `GIT_TAG <40 hex>` line of cmake/painterly_embree.cmake names the commit
# (REL.1 LICENCES-2).
EMBREE_PIN_FILE = Path("cmake") / "painterly_embree.cmake"
EMBREE_PIN = re.compile(r"^\s*GIT_TAG\s+([0-9a-f]{40})\s*$", re.MULTILINE)
# The member paths of the Embree tarball carry `embree-<commit>/`.
EMBREE_PREFIX = "embree"
# The mode git gives a symbolic link (git-ls-tree(1)).
SYMLINK_MODE = "120000"
# The gzip header's mtime: a fixed 0 makes the tarball's bytes a function of its content.
GZIP_MTIME_S = 0
WHEELS_DIR = "wheels"
# The demo asset library (V1X-EXACT-10, EXACT-12): make_demo_assets.py writes these two files, and
# every zip carries them under assets/, the folder src/blender/addon/assets.py registers.
DEMO_ASSET_NAMES: tuple[str, ...] = ("painterly_demo_scenes.blend", "blender_assets.cats.txt")
MAKE_DEMO_ASSETS = Path(__file__).resolve().parent / "make_demo_assets.py"
# Under work_dir: the isolated Blender profile of the demo build, the CMake-style build directory
# its add-on loads _painterly from, and the output directory of make_demo_assets.py.
DEMO_PROFILE_DIR = "demo-blender-user"
DEMO_BUILD_DIR = "demo-build"
DEMO_OUT_DIR = "demo-assets"

# The tag forms of a release and of a dry run (this card). [0-9], not \d: \d also matches non-ASCII
# digits.
RELEASE_TAG = re.compile(r"v(?P<version>[0-9]+\.[0-9]+\.[0-9]+)")
DRY_RUN_TAG = re.compile(r"v(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-dryrun\.[0-9]+")
# CMakeLists.txt's project() line; its VERSION becomes _painterly.version_info()["version"]
# (src/blender/CMakeLists.txt). The lookahead ends the match after X.Y.Z: a four-component
# VERSION is no match, so it raises instead of reading 0.1.0 out of 0.1.0.1, which
# PAINTERLY_VERSION would then carry and engine.init() would refuse (T4.1).
CMAKE_PROJECT_VERSION = re.compile(
    r"^project\(painterly VERSION ([0-9]+\.[0-9]+\.[0-9]+)(?=[\s)])", re.MULTILINE
)
# scikit-build-core's wheel.py-api = "cpXY" builds a stable-ABI wheel, whose ABI tag is abi3
# (PEP 384, PEP 425).
STABLE_ABI_TAG = "abi3"
# PEP 427's wheel-name normalization: runs of "-", "_" and "." become "_", and the name is
# lowercased.
WHEEL_NAME_SEPARATORS = re.compile(r"[-_.]+")
# A release ships only auditwheel-repaired manylinux wheels; the glibc baseline that T2.9 enforces.
UNREPAIRED_LINUX_TAG_PREFIX = "linux_"
# git-archive's pax global header that records the id of the archived commit (git-archive(1)).
PAX_COMMENT = "comment"
# The top-level paths a release reads (REL.1 WORKFLOWS-2, narrowed by M8-FIX-REL1b).
# build_extension.py stages src/blender/addon/ and the licence files (LICENSE,
# THIRD_PARTY_NOTICES.md, LICENSES/). The wheel build (pyproject.toml, CMakeLists.txt) reads src/,
# cmake/ and third_party/, and runs tools/gen_svm_switch.py and tools/gen_fragment_units.py
# (src/cycles/CMakeLists.txt). An untracked file under one of them could change an asset, so
# check_clean_tree refuses it. Untracked files elsewhere are read by no asset and are named in the
# release notes instead.
STAGED_PATHS: tuple[str, ...] = (
    "src",
    "cmake",
    "third_party",
    "tools",
    "LICENSES",
    "CMakeLists.txt",
    "pyproject.toml",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
)


class ReleaseError(Exception):
    """A precondition or a verification failed; the message names what and where."""


def _load_build_extension() -> object:
    """Import ``tools/build_extension.py`` by path.

    Under ``python -I`` (and under ``-P``) the script's directory is not on ``sys.path``, so the
    sibling tool is loaded by file path, as the tests load these tools.
    """
    path = Path(__file__).resolve().parent / "build_extension.py"
    spec = importlib.util.spec_from_file_location("build_extension", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build_extension = _load_build_extension()


def _read_toml(path: Path) -> dict:
    """``tomllib`` of ``path``, with a parse failure named as a ``ReleaseError``."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ReleaseError(f"{path}: invalid TOML: {error}") from error


def _pyproject_version(path: Path, pyproject: dict) -> str:
    """The release version pyproject declares.

    A static ``[project] version`` is the release version. The wheel's version is dynamic
    (tools/wheel_version.py: development builds get their own), and then the release version is the
    ``base`` of the ``wheel_version`` entry of ``[[tool.dynamic-metadata]]``.

    Raises:
        ReleaseError: if neither is declared.
    """
    project = pyproject.get("project")
    if not isinstance(project, dict):
        raise ReleaseError(f"{path}: no [project] table")
    if "version" in project.get("dynamic", []):
        entries = pyproject.get("tool", {}).get("dynamic-metadata", [])
        bases = [
            entry["base"]
            for entry in entries
            if isinstance(entry, dict)
            and isinstance(entry.get("provider"), dict)
            and entry["provider"].get("module") == "wheel_version"
            and isinstance(entry.get("base"), str)
        ]
        if len(bases) != 1 or not bases[0]:
            raise ReleaseError(
                f"{path}: [project] version is dynamic, but no [[tool.dynamic-metadata]] entry "
                "for module wheel_version has base = 'X.Y.Z'"
            )
        return bases[0]
    if "version" not in project:
        raise ReleaseError(f"{path}: no '[project] version' key")
    return str(project["version"])


def source_versions(root: Path) -> dict[str, str]:
    """The version each of the three ``VERSION_SOURCES`` states, keyed in that order.

    Args:
        root: the repository root.

    Returns:
        The manifest's ``version``, pyproject's release version and the first
        ``project(painterly VERSION X.Y.Z`` line of ``CMakeLists.txt``.

    Raises:
        ReleaseError: if a file is missing, its TOML is invalid, a key is absent, or
            ``CMakeLists.txt`` has no such line.
    """
    versions: dict[str, str] = {}

    manifest_path = root / VERSION_SOURCES[0]
    manifest = _read_toml(manifest_path)
    if "version" not in manifest:
        raise ReleaseError(f"{manifest_path}: no top-level 'version' key")
    versions[VERSION_SOURCES[0]] = str(manifest["version"])

    pyproject_path = root / VERSION_SOURCES[1]
    versions[VERSION_SOURCES[1]] = _pyproject_version(pyproject_path, _read_toml(pyproject_path))

    cmake_path = root / VERSION_SOURCES[2]
    cmake_text = cmake_path.read_text(encoding="utf-8")
    match = CMAKE_PROJECT_VERSION.search(cmake_text)
    if match is None:
        raise ReleaseError(f"{cmake_path}: no 'project(painterly VERSION X.Y.Z' line")
    versions[VERSION_SOURCES[2]] = match.group(1)
    return versions


def release_version(root: Path) -> str:
    """The one version all three sources share.

    Raises:
        ReleaseError: if they disagree, naming every source with its version.
    """
    versions = source_versions(root)
    distinct = set(versions.values())
    if len(distinct) != 1:
        listed = ", ".join(f"{source} {versions[source]}" for source in VERSION_SOURCES)
        raise ReleaseError(f"version sources disagree: {listed}")
    return versions[VERSION_SOURCES[0]]


def read_manifest(root: Path) -> dict:
    """``tomllib`` of the add-on's ``blender_manifest.toml``."""
    return _read_toml(root / ADDON_DIR / MANIFEST_NAME)


def classify_tag(tag: str, version: str) -> str:
    """``"release"`` for ``v<version>``, ``"dry-run"`` for ``v<version>-dryrun.<n>``.

    Args:
        tag: the pushed tag, without ``refs/tags/``.
        version: the value ``release_version`` returns.

    Raises:
        ReleaseError: if the tag matches neither form, or matches one but names another version.
    """
    for pattern, mode in ((RELEASE_TAG, "release"), (DRY_RUN_TAG, "dry-run")):
        match = pattern.fullmatch(tag)
        if match is None:
            continue
        found = match.group("version")
        if found != version:
            raise ReleaseError(
                f"tag {tag} names version {found}, but the version sources say {version}"
            )
        return mode
    raise ReleaseError(
        f"tag {tag} is neither v{version} (release) nor v{version}-dryrun.<n> (dry run)"
    )


def source_tarball_name(extension_id: str, version: str) -> str:
    """``<id>-<version>-source.tar.gz``, the name of the source asset."""
    return f"{extension_id}-{version}{SOURCE_TARBALL_SUFFIX}"


def embree_source_tarball_name(commit: str) -> str:
    """``embree-<commit>-source.tar.gz``, the name of the Embree source asset."""
    return f"{EMBREE_PREFIX}-{commit}{SOURCE_TARBALL_SUFFIX}"


def embree_commit(root: Path) -> str:
    """The Embree commit ``cmake/painterly_embree.cmake`` pins (its ``GIT_TAG`` line).

    Raises:
        ReleaseError: if the file has no such line, or more than one.
    """
    path = root / EMBREE_PIN_FILE
    commits = EMBREE_PIN.findall(path.read_text(encoding="utf-8"))
    if len(commits) != 1:
        raise ReleaseError(
            f"{path}: expected one 'GIT_TAG <40 hex commit>' line, found {len(commits)}"
        )
    return commits[0]


def asset_names(extension_id: str, version: str) -> list[str]:
    """The five Painterly asset names, sorted: the three zips, the Painterly source and SHA256SUMS.

    The Embree source asset is named by ``embree_source_tarball_name``; ``release_asset_names``
    gives all six.
    """
    zips = [
        build_extension.extension_zip_name(extension_id, version, platform)
        for platform in RELEASE_PLATFORMS
    ]
    return sorted([*zips, source_tarball_name(extension_id, version), CHECKSUMS_NAME])


def release_asset_names(extension_id: str, version: str, commit: str) -> list[str]:
    """The six asset names of a release, sorted; ``commit`` is the pinned Embree commit."""
    return sorted([*asset_names(extension_id, version), embree_source_tarball_name(commit)])


def _pyproject_wheel_settings(root: Path) -> tuple[str, str]:
    """``[tool.scikit-build] wheel.py-api`` and the wheel-name form of ``[project] name``."""
    path = root / VERSION_SOURCES[1]
    pyproject = _read_toml(path)
    project = pyproject.get("project")
    if not isinstance(project, dict) or "name" not in project:
        raise ReleaseError(f"{path}: no '[project] name' key")
    distribution = WHEEL_NAME_SEPARATORS.sub("_", str(project["name"])).lower()
    scikit_build = pyproject.get("tool", {}).get("scikit-build", {})
    wheel = scikit_build.get("wheel", {})
    if "py-api" not in wheel:
        raise ReleaseError(f"{path}: no '[tool.scikit-build] wheel.py-api' key")
    return distribution, str(wheel["py-api"])


def check_wheels(wheel_dir: Path, root: Path) -> dict[str, Path]:
    """Check the wheel directory of a release and map each platform to its wheel.

    Args:
        wheel_dir: the directory the workflow downloaded the three wheels into.
        root: the repository root, for the version and pyproject's wheel settings.

    Returns:
        ``{platform: wheel}`` in ``RELEASE_PLATFORMS`` order.

    Raises:
        ReleaseError: for a file that is not a wheel, a wheel name this release cannot ship, or a
            platform set other than the three release platforms.
    """
    version = release_version(root)
    distribution, python_tag = _pyproject_wheel_settings(root)
    by_platform: dict[str, Path] = {}
    platforms: list[str] = []
    for entry in sorted(wheel_dir.iterdir()):
        if not entry.is_file() or not entry.name.endswith(".whl"):
            raise ReleaseError(f"{entry}: not a wheel: the wheel directory holds only .whl files")
        try:
            parsed = build_extension.parse_wheel_filename(entry.name)
            platform = build_extension.blender_platform_from_wheel(entry)
        except ValueError as error:
            raise ReleaseError(str(error)) from error
        if parsed.distribution != distribution:
            raise ReleaseError(
                f"{entry.name}: the distribution is {parsed.distribution}, not {distribution}"
            )
        if parsed.version != version:
            raise ReleaseError(f"{entry.name}: the version is {parsed.version}, not {version}")
        if parsed.build is not None:
            raise ReleaseError(f"{entry.name}: a build tag ({parsed.build}) is not expected")
        if parsed.python != python_tag:
            raise ReleaseError(f"{entry.name}: the python tag is {parsed.python}, not {python_tag}")
        if parsed.abi != STABLE_ABI_TAG:
            raise ReleaseError(f"{entry.name}: the abi tag is {parsed.abi}, not {STABLE_ABI_TAG}")
        unrepaired = [
            element
            for element in parsed.platform.split(".")
            if element.startswith(UNREPAIRED_LINUX_TAG_PREFIX)
        ]
        if unrepaired:
            raise ReleaseError(
                f"{entry.name}: {unrepaired[0]} is not a manylinux tag: a release ships only "
                "auditwheel-repaired wheels"
            )
        platforms.append(platform)
        by_platform[platform] = entry

    duplicates = sorted({platform for platform in platforms if platforms.count(platform) > 1})
    missing = sorted(set(RELEASE_PLATFORMS) - set(platforms))
    extra = sorted(set(platforms) - set(RELEASE_PLATFORMS))
    if duplicates or missing or extra:
        raise ReleaseError(
            f"{wheel_dir}: the wheel platforms are not exactly {list(RELEASE_PLATFORMS)} "
            f"(duplicates {duplicates}, missing {missing}, extra {extra})"
        )
    return {platform: by_platform[platform] for platform in RELEASE_PLATFORMS}


def _git(root: Path, *args: str) -> str:
    """Run git in ``root`` and return its stdout, or raise ``ReleaseError`` with its stderr."""
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise ReleaseError(f"git -C {root} {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def git_tree(root: Path, rev: str = "HEAD") -> dict[str, tuple[str, str]]:
    """The tracked tree of ``rev``: path -> (mode, blob id).

    Raises:
        ReleaseError: if the repository's object format is not ``sha1`` (the format
            ``git_blob_id`` defines), or a tree entry is not a blob (a submodule, which
            ``git archive`` omits).
    """
    object_format = _git(root, "rev-parse", "--show-object-format").strip()
    if object_format != "sha1":
        raise ReleaseError(
            f"{root}: the repository's object format is {object_format}, not sha1: "
            "git_blob_id defines sha1"
        )
    tree: dict[str, tuple[str, str]] = {}
    for record in _git(root, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode, kind, oid = meta.split(" ")
        if kind != "blob":
            raise ReleaseError(
                f"{root}: {path} of {rev} is a {kind}, not a blob: git archive omits a submodule"
            )
        tree[path] = (mode, oid)
    return tree


def git_blob_id(data: bytes) -> str:
    """Git's object id of a blob holding ``data``.

    This is git's own definition (git-hash-object(1), object format sha1: ``blob <len>\\0`` then the
    bytes), not a checksum this tool chose.
    """
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _git_bytes(root: Path, *args: str) -> bytes:
    """Run git in ``root`` and return its raw stdout, or raise ``ReleaseError`` with its stderr."""
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if proc.returncode != 0:
        raise ReleaseError(
            f"git -C {root} {' '.join(args)} failed: "
            f"{proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return proc.stdout


def check_clean_tree(root: Path) -> list[str]:
    """Refuse a working tree with a tracked change, or an untracked file under ``STAGED_PATHS``.

    A tracked change is any modified, added or deleted file (``git status --porcelain
    --untracked-files=no``). An untracked file is refused only under ``STAGED_PATHS``, the paths
    the release reads; any other untracked file is returned, so the notes can name it.

    Returns:
        The untracked files outside ``STAGED_PATHS``, sorted, as repository-relative paths.

    Raises:
        ReleaseError: naming the changed paths, if the tree is dirty.
    """
    changed = _git(root, "status", "--porcelain", "--untracked-files=no")
    if changed:
        raise ReleaseError(
            f"{root}: the working tree is dirty; a release is built from a clean tree "
            f"(git status --porcelain --untracked-files=no):\n{changed.rstrip()}"
        )
    # -z: NUL-separated entries with no quoting, so any file name is read as written.
    listed = _git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    untracked = sorted(entry[3:] for entry in listed.split("\0") if entry.startswith("?? "))
    staged = [path for path in untracked if path.split("/", 1)[0] in STAGED_PATHS]
    if staged:
        raise ReleaseError(
            f"{root}: the working tree is dirty; untracked files under the paths the release "
            "reads would be swept into an asset:\n" + "\n".join(f"?? {path}" for path in staged)
        )
    return untracked


def _head_commit(root: Path) -> str:
    """The full id of ``HEAD``."""
    return _git(root, "rev-parse", "HEAD").strip()


def write_source_tarball(root: Path, out_dir: Path) -> Path:
    """Write ``git archive`` of ``HEAD`` into ``out_dir`` and return its path.

    ``-o`` is an absolute path: ``git -C <root>`` would resolve a relative one against ``root``.
    """
    extension_id = str(read_manifest(root)["id"])
    version = release_version(root)
    tarball = (out_dir / source_tarball_name(extension_id, version)).resolve()
    _git(
        root,
        "archive",
        "--format=tar.gz",
        f"--prefix={extension_id}-{version}/",
        "-o",
        str(tarball),
        "HEAD",
    )
    return tarball


def _verify_tracked_tree(tarball: Path, repo: Path, rev: str, prefix: str) -> None:
    """Check that ``tarball`` holds exactly the tracked tree of ``rev`` under ``prefix``.

    The checks, in order, each raising on its first failure:

    1. its pax global ``comment`` header is the full id of ``rev`` (git-archive(1), "ATTRIBUTES");
    2. every member is the prefix directory or is named ``<prefix><path>``;
    3. every regular file's git blob id equals its recorded blob id, a symlink is ``120000`` with
       its target's blob id, and any other member type is refused;
    4. that mapping equals ``git_tree(repo, rev)``.
    """
    commit = _git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()
    found: dict[str, tuple[str, str]] = {}
    with tarfile.open(tarball, "r:gz") as archive:
        comment = archive.pax_headers.get(PAX_COMMENT)
        if comment != commit:
            raise ReleaseError(
                f"{tarball.name}: archived from commit {comment}, not from {rev} {commit}"
            )
        for member in archive.getmembers():
            # The member paths carry the archive prefix; tarfile names a directory member without
            # its trailing "/", so the prefix directory itself is the one member that lacks it.
            if member.name == prefix.rstrip("/"):
                continue
            if not member.name.startswith(prefix):
                raise ReleaseError(f"{tarball.name}: {member.name} is outside {prefix}")
            path = member.name[len(prefix) :]
            if member.isdir():
                continue
            if member.isreg():
                data = archive.extractfile(member)
                assert data is not None
                contents = data.read()
                mode = "100755" if member.mode & 0o100 else "100644"
                found[path] = (mode, git_blob_id(contents))
            elif member.issym():
                found[path] = (SYMLINK_MODE, git_blob_id(member.linkname.encode()))
            else:
                raise ReleaseError(f"{tarball.name}: {member.name} is not a file or a symlink")

    tree = git_tree(repo, commit)
    missing = sorted(set(tree) - set(found))
    extra = sorted(set(found) - set(tree))
    changed = sorted(path for path in set(tree) & set(found) if tree[path] != found[path])
    if missing or extra or changed:
        raise ReleaseError(
            f"{tarball.name}: not the tracked tree of {rev} {commit} (missing {missing}, "
            f"extra {extra}, changed {changed})"
        )
    return found


def verify_source_tarball(tarball: Path, root: Path) -> None:
    """Check that ``tarball`` is exactly the tracked tree of ``HEAD``, with the licences.

    The tree checks are those of ``_verify_tracked_tree``; then it holds ``LICENSE``,
    ``THIRD_PARTY_NOTICES.md``, one path under ``LICENSES/`` and one under ``third_party/``.
    """
    extension_id = str(read_manifest(root)["id"])
    version = release_version(root)
    found = _verify_tracked_tree(tarball, root, "HEAD", f"{extension_id}-{version}/")
    for name in (*LICENCE_FILES, f"{LICENCE_DIR}/", "third_party/"):
        if name.endswith("/"):
            if not any(path.startswith(name) for path in found):
                raise ReleaseError(f"{tarball.name}: no path under {name}")
        elif name not in found:
            raise ReleaseError(f"{tarball.name}: no {name}")


def write_embree_source_tarball(embree_repo: Path, commit: str, out_dir: Path) -> Path:
    """Write the tree of ``commit`` in ``embree_repo`` into ``out_dir`` and return its path.

    Each member is the blob's own bytes (``git cat-file blob``), not ``git archive``'s export: its
    ``.gitattributes`` may convert line endings on export (Embree's ``*.rc`` file carries
    ``eol=CRLF``),
    which would make the archive differ from the commit. The gzip header has a fixed mtime, so the
    tarball is reproducible.

    Raises:
        ReleaseError: if ``commit`` is not a commit of the repository, or its tree holds a
            submodule.
    """
    tree = git_tree(embree_repo, commit)
    prefix = f"{EMBREE_PREFIX}-{commit}/"
    tarball = (out_dir / embree_source_tarball_name(commit)).resolve()
    with (
        open(tarball, "wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=GZIP_MTIME_S) as gz,
        tarfile.open(
            fileobj=gz,
            mode="w",
            format=tarfile.PAX_FORMAT,
            pax_headers={PAX_COMMENT: commit},
        ) as archive,
    ):
        for path, (mode, oid) in sorted(tree.items()):
            blob = _git_bytes(embree_repo, "cat-file", "blob", oid)
            info = tarfile.TarInfo(prefix + path)
            info.mtime = GZIP_MTIME_S
            if mode == SYMLINK_MODE:
                info.type = tarfile.SYMTYPE
                info.linkname = blob.decode("utf-8")
                archive.addfile(info)
            else:
                info.mode = 0o755 if mode == "100755" else 0o644
                info.size = len(blob)
                archive.addfile(info, io.BytesIO(blob))
    return tarball


def verify_embree_source_tarball(tarball: Path, embree_repo: Path, commit: str) -> None:
    """Check that ``tarball`` is exactly the tracked tree of Embree's ``commit`` (LICENCES-1).

    The tree checks are those of ``_verify_tracked_tree``, with the prefix ``embree-<commit>/``. A
    tampered Embree tarball therefore fails here before it is released.
    """
    _verify_tracked_tree(tarball, embree_repo, commit, f"{EMBREE_PREFIX}-{commit}/")


def _zip_member_names(archive: zipfile.ZipFile) -> list[str]:
    """The archive's member names that are files."""
    return [name for name in archive.namelist() if not name.endswith("/")]


def _native_module(wheel: Path, dest: Path) -> None:
    """Extract the ``_painterly`` module of ``wheel`` into ``dest``.

    ``make_demo_assets.py`` loads the add-on from the source tree with the native module of the
    CMake build directory it is given (``register_add_on``). A release has no such directory, so
    the module comes from the linux-x64 wheel, the file the zip ships (CMake installs the module at
    the wheel's top level, src/blender/CMakeLists.txt).

    Raises:
        ReleaseError: if the wheel holds no ``_painterly`` module, or more than one.
    """
    with zipfile.ZipFile(wheel) as archive:
        modules = [
            name for name in archive.namelist() if "/" not in name and name.startswith("_painterly")
        ]
        if len(modules) != 1:
            raise ReleaseError(
                f"{wheel.name} holds the native modules {modules}, not one _painterly"
            )
        dest.mkdir(parents=True, exist_ok=True)
        (dest / modules[0]).write_bytes(archive.read(modules[0]))


def _run_blender(argv: list[str], env: dict[str, str], what: str) -> None:
    """Run one Blender command; a non-zero status raises with its output."""
    proc = subprocess.run(argv, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ReleaseError(
            f"{what} exited with status {proc.returncode}\n{proc.stdout}\n{proc.stderr}"
        )


def build_demo_assets(blender: Path, linux_zip: Path, linux_wheel: Path, work_dir: Path) -> Path:
    """Build the demo asset library with ``blender``; return the directory of its two files.

    The linux-x64 zip is installed into a fresh Blender profile, as ``tests/blender_it`` installs
    it, and ``tools/make_demo_assets.py`` then runs in background mode (``blender -b``) with that
    wheel's native module. The profile and the outputs live under ``work_dir``, which is replaced.

    Raises:
        ReleaseError: if a Blender command fails, or the output is not exactly the two files.
    """
    for stale in (DEMO_PROFILE_DIR, DEMO_BUILD_DIR, DEMO_OUT_DIR):
        if (work_dir / stale).exists():
            shutil.rmtree(work_dir / stale)
    profile = work_dir / DEMO_PROFILE_DIR
    env = {**os.environ, "BLENDER_USER_RESOURCES": str(profile)}
    _run_blender(
        [
            str(blender),
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "-e",
            str(linux_zip),
        ],
        env,
        "`blender --command extension install-file`",
    )
    build_dir = work_dir / DEMO_BUILD_DIR
    _native_module(linux_wheel, build_dir / "src" / "blender")
    out_dir = work_dir / DEMO_OUT_DIR
    _run_blender(
        [
            str(blender),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(MAKE_DEMO_ASSETS),
            "--",
            str(build_dir),
            str(out_dir),
        ],
        env,
        "tools/make_demo_assets.py",
    )
    names = sorted(entry.name for entry in out_dir.iterdir()) if out_dir.is_dir() else []
    if names != sorted(DEMO_ASSET_NAMES):
        raise ReleaseError(f"{out_dir} holds {names}, not {sorted(DEMO_ASSET_NAMES)}")
    return out_dir


def add_demo_assets(zip_path: Path, assets_dir: Path) -> None:
    """Append the two demo asset files to one extension zip, under ``assets/``."""
    with zipfile.ZipFile(zip_path, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in DEMO_ASSET_NAMES:
            archive.write(assets_dir / name, arcname=f"{build_extension.ASSETS_DIR_NAME}/{name}")


def _check_build_id(zip_path: Path, packaged: bytes, source_file: Path, wheel: Path) -> None:
    """Check the zip's ``build_id.py`` against the build of ``wheel``, the wheel in the same zip.

    The build writes the staged copy with ``BUILD_ID`` set to the wheel's version
    (``build_extension.stamp_build_id_text``), so the packaged bytes must equal that text of the
    source file for this wheel's version, and no other.

    Raises:
        ReleaseError: if the packaged file is not the build id of ``wheel``.
    """
    version = build_extension.parse_wheel_filename(wheel.name).version
    expected = build_extension.stamp_build_id_text(
        source_file, source_file.read_text(encoding="utf-8"), version
    ).encode("utf-8")
    if packaged != expected:
        raise ReleaseError(
            f"{zip_path.name}: {build_extension.BUILD_ID_MODULE} is not the build id of "
            f"{wheel.name} (BUILD_ID {version!r}): it differs from the build of {source_file}"
        )


def verify_extension_zip(
    zip_path: Path,
    platform: str,
    wheels: dict[str, Path],
    root: Path,
    blender: Path,
    assets_dir: Path,
) -> None:
    """Check one extension zip byte for byte against its wheel set, the add-on and the library.

    The checks, each raising on its first failure:

    1. every CRC matches (``testzip`` is ``None``);
    2. the packaged manifest is the staged one plus Blender's generated table;
    3. ``wheels/`` holds exactly this platform's wheel, byte-equal to the file;
    4. ``LICENSE``, ``THIRD_PARTY_NOTICES.md`` and every file of ``LICENSES/`` are present, each
       byte-equal to the repository's copy;
    4b. ``assets/`` holds both demo asset files, each byte-equal to its copy in ``assets_dir``;
    5. every other member is an add-on file with equal bytes, and ``__init__.py`` is there (a
       subset check: ``paths_exclude_pattern`` may leave add-on files out, never add foreign ones).
       ``build_id.py`` is generated, not copied: its bytes are the build's stamp of the wheel in
       this zip (``_check_build_id``);
    6. ``blender --command extension validate`` exits 0. A zip without its wheel validates, which
       is why checks 3 to 5 exist.
    """
    source = read_manifest(root)
    addon_dir = root / ADDON_DIR
    licence_members = list(LICENCE_FILES)
    licence_members += [
        f"{LICENCE_DIR}/{entry.name}"
        for entry in sorted((root / LICENCE_DIR).iterdir())
        if entry.is_file()
    ]
    with zipfile.ZipFile(zip_path) as archive:
        broken = archive.testzip()
        if broken is not None:
            raise ReleaseError(f"{zip_path.name}: member {broken} fails its CRC")
        names = _zip_member_names(archive)

        if MANIFEST_NAME not in names:
            raise ReleaseError(f"{zip_path.name}: no {MANIFEST_NAME}")
        manifest = tomllib.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
        expected_keys = set(source) | {"platforms", "wheels", "build"}
        if set(manifest) != expected_keys:
            raise ReleaseError(
                f"{zip_path.name}: {MANIFEST_NAME} has the keys {sorted(manifest)}, not "
                f"{sorted(expected_keys)}"
            )
        for key in set(source) - {"build"}:
            if manifest[key] != source[key]:
                raise ReleaseError(
                    f"{zip_path.name}: {MANIFEST_NAME} key {key} is {manifest[key]!r}, not "
                    f"{source[key]!r}"
                )
        if manifest["platforms"] != list(RELEASE_PLATFORMS):
            raise ReleaseError(
                f"{zip_path.name}: platforms is {manifest['platforms']!r}, not "
                f"{list(RELEASE_PLATFORMS)!r}"
            )
        wheel_members = [f"./{WHEELS_DIR}/{wheels[p].name}" for p in RELEASE_PLATFORMS]
        if manifest["wheels"] != wheel_members:
            raise ReleaseError(
                f"{zip_path.name}: wheels is {manifest['wheels']!r}, not {wheel_members!r}"
            )
        generated = {
            "platforms": [platform],
            "wheels": [f"./{WHEELS_DIR}/{wheels[platform].name}"],
        }
        expected_build = {**source.get("build", {}), "generated": generated}
        if manifest["build"] != expected_build:
            raise ReleaseError(
                f"{zip_path.name}: build is {manifest['build']!r}, not {expected_build!r}"
            )

        wheel_member = f"{WHEELS_DIR}/{wheels[platform].name}"
        packaged_wheels = [name for name in names if name.startswith(f"{WHEELS_DIR}/")]
        if packaged_wheels != [wheel_member]:
            raise ReleaseError(
                f"{zip_path.name}: the wheels are {packaged_wheels}, not [{wheel_member!r}]"
            )
        if archive.read(wheel_member) != wheels[platform].read_bytes():
            raise ReleaseError(f"{zip_path.name}: {wheel_member} differs from {wheels[platform]}")

        for member in licence_members:
            if member not in names:
                raise ReleaseError(f"{zip_path.name}: no {member}")
            if archive.read(member) != (root / member).read_bytes():
                raise ReleaseError(f"{zip_path.name}: {member} differs from {root / member}")

        asset_members = [f"{build_extension.ASSETS_DIR_NAME}/{name}" for name in DEMO_ASSET_NAMES]
        for name, member in zip(DEMO_ASSET_NAMES, asset_members, strict=True):
            if member not in names:
                raise ReleaseError(f"{zip_path.name}: no {member}")
            if archive.read(member) != (assets_dir / name).read_bytes():
                raise ReleaseError(f"{zip_path.name}: {member} differs from {assets_dir / name}")

        for member in names:
            if member in licence_members or member in (MANIFEST_NAME, wheel_member):
                continue
            if member in asset_members:
                continue
            source_file = addon_dir / member
            if not source_file.is_file():
                raise ReleaseError(f"{zip_path.name}: {member} is not an add-on file")
            if member == build_extension.BUILD_ID_MODULE:
                # Generated, not copied: the build stamps the bundled wheel's version into it.
                _check_build_id(zip_path, archive.read(member), source_file, wheels[platform])
                continue
            if archive.read(member) != source_file.read_bytes():
                raise ReleaseError(f"{zip_path.name}: {member} differs from {source_file}")
        if "__init__.py" not in names:
            raise ReleaseError(f"{zip_path.name}: no __init__.py")

    proc = subprocess.run(
        [str(blender), "--command", "extension", "validate", str(zip_path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise ReleaseError(
            f"{zip_path.name}: `blender --command extension validate` exited with status "
            f"{proc.returncode}\n{proc.stdout}\n{proc.stderr}"
        )


def write_sha256sums(out_dir: Path) -> Path:
    """Write ``SHA256SUMS`` over every regular file of ``out_dir`` except itself; return its path.

    The format is ``sha256sum -c``'s: ``<64 lowercase hex>``, two spaces, the file's name.
    """
    path = out_dir / CHECKSUMS_NAME
    lines = []
    for entry in sorted(out_dir.iterdir(), key=lambda item: item.name):
        if entry.name == CHECKSUMS_NAME or not entry.is_file():
            continue
        digest = hashlib.sha256(entry.read_bytes()).hexdigest()
        lines.append(f"{digest}  {entry.name}\n")
    path.write_bytes("".join(lines).encode("utf-8"))
    return path


def write_notes(
    notes: Path, out_dir: Path, root: Path, commit_embree: str, untracked: Sequence[str] = ()
) -> None:
    """Write the release notes, with one row per ``SHA256SUMS`` line.

    The rows are read back from ``SHA256SUMS`` in its order, so the notes and the checksums cannot
    disagree. ``<licence>`` is the manifest's ``license`` list with each ``SPDX:`` prefix removed.
    The notes say what each source asset holds (REL.1 LICENCES-1). ``untracked`` are the untracked
    files outside ``STAGED_PATHS`` that the build did not read; the build line names them.
    """
    manifest = read_manifest(root)
    version = release_version(root)
    extension_id = str(manifest["id"])
    commit = _head_commit(root)
    licences = ", ".join(str(item).removeprefix("SPDX:") for item in manifest["license"])
    rows = []
    for line in (out_dir / CHECKSUMS_NAME).read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        rows.append(f"| `{name}` | {(out_dir / name).stat().st_size} | `{digest}` |")
    source = source_tarball_name(extension_id, version)
    embree_source = embree_source_tarball_name(commit_embree)
    build_line = (
        f"Painterly {version} for Blender {manifest['blender_version_min']} or later, built from "
        f"commit {commit}."
    )
    if untracked:
        build_line += (
            " Untracked files outside the paths the release reads, in no asset: "
            + ", ".join(f"`{path}`" for path in untracked)
            + "."
        )
    text = (
        f"{build_line}\n"
        "\n"
        "Download the zip for your platform and install it with **Install from Disk** in Blender's "
        "Get Extensions preferences.\n"
        "\n"
        "| Asset | Bytes | SHA-256 |\n"
        "|---|---|---|\n" + "".join(f"{row}\n" for row in rows) + "\n"
        f"`{source}` is the source of Painterly: the exact tracked tree of commit {commit},\n"
        "including "
        "`third_party/` and `LICENSES/`. Painterly is licensed "
        f"{licences}. `THIRD_PARTY_NOTICES.md` lists the licences of the code it includes.\n"
        "\n"
        f"`{embree_source}` is the source of Embree {commit_embree} (tag v4.4.1): the exact tree "
        "of that "
        "commit, which the\n"
        "module links statically. It is the commit `cmake/painterly_embree.cmake` pins. The build "
        "fetches nanobind at the\n"
        "version pinned in `pyproject.toml`. The GCC runtime that the Linux module links "
        "(libstdc++, "
        "libgcc) comes from\n"
        "the toolchain under the GCC Runtime Library Exception 3.1 "
        "(`LICENSES/GCC-exception-3.1.txt`); "
        "its source is not in\n"
        "either archive.\n"
    )
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text(text, encoding="utf-8")


def package(
    root: Path,
    blender: Path,
    wheel_dir: Path,
    out_dir: Path,
    notes: Path,
    work_dir: Path,
    embree_repo: Path,
) -> list[Path]:
    """Build and verify the six release assets into ``out_dir``; return their paths.

    Args:
        root: the repository root; its working tree must be clean.
        blender: the Blender executable that builds and validates the zips.
        wheel_dir: the three wheels, one per ``RELEASE_PLATFORMS`` platform.
        out_dir: the directory the assets are written into; it must not exist yet.
        notes: where the release notes are written.
        work_dir: where the extension is staged, under ``<work_dir>/extension/<id>``.
        embree_repo: a clone of Embree that holds the commit ``cmake/painterly_embree.cmake`` pins.

    Raises:
        ReleaseError: if the tree is dirty, a check fails, or ``out_dir`` already exists.
    """
    untracked = check_clean_tree(root)
    version = release_version(root)
    extension_id = str(read_manifest(root)["id"])
    commit = embree_commit(root)
    wheels = check_wheels(wheel_dir, root)
    if not blender.is_file():
        raise ReleaseError(f"{blender} does not exist")
    if out_dir.exists():
        raise ReleaseError(
            f"{out_dir} exists; remove it first: a release never mixes the assets of two runs"
        )
    out_dir.mkdir(parents=True)

    staging_dir = work_dir / "extension" / extension_id
    # The zips are built without the demo library: the library is built by a Blender that reads the
    # linux-x64 zip, so it is appended to every zip once that zip exists (add_demo_assets).
    zips = build_extension.build_extension(
        blender,
        [wheels[platform] for platform in RELEASE_PLATFORMS],
        staging_dir,
        out_dir,
        addon_dir=root / ADDON_DIR,
        root=root,
        assets_dir=None,
    )
    expected_zips = [
        out_dir / build_extension.extension_zip_name(extension_id, version, platform)
        for platform in RELEASE_PLATFORMS
    ]
    if zips != expected_zips:
        raise ReleaseError(
            f"the extension zips are {[str(zip_path) for zip_path in zips]}, not "
            f"{[str(zip_path) for zip_path in expected_zips]}"
        )

    linux_zip = dict(zip(RELEASE_PLATFORMS, zips, strict=True))["linux-x64"]
    assets_dir = build_demo_assets(blender, linux_zip, wheels["linux-x64"], work_dir)
    for zip_path in zips:
        add_demo_assets(zip_path, assets_dir)

    member_sets = []
    for platform, zip_path in zip(RELEASE_PLATFORMS, zips, strict=True):
        verify_extension_zip(zip_path, platform, wheels, root, blender, assets_dir)
        with zipfile.ZipFile(zip_path) as archive:
            member_sets.append(
                {
                    name
                    for name in _zip_member_names(archive)
                    if not name.startswith(f"{WHEELS_DIR}/")
                }
            )
    if any(members != member_sets[0] for members in member_sets[1:]):
        raise ReleaseError(f"the zips of {list(RELEASE_PLATFORMS)} do not hold the same members")

    tarball = write_source_tarball(root, out_dir)
    verify_source_tarball(tarball, root)
    embree_tarball = write_embree_source_tarball(embree_repo, commit, out_dir)
    verify_embree_source_tarball(embree_tarball, embree_repo, commit)
    write_sha256sums(out_dir)

    names = sorted(entry.name for entry in out_dir.iterdir())
    expected_names = release_asset_names(extension_id, version, commit)
    if names != expected_names:
        raise ReleaseError(f"{out_dir} holds {names}, not {expected_names}")
    write_notes(notes, out_dir, root, commit, untracked)
    return [out_dir / name for name in expected_names]


def _plan(args: argparse.Namespace) -> int:
    """Print the two ``$GITHUB_OUTPUT`` lines of ``plan``, or nothing at all."""
    root = Path.cwd()
    version = release_version(root)
    mode = "dry-run" if args.dispatch else classify_tag(args.tag, version)
    sys.stdout.write(f"mode={mode}\nversion={version}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan", help="classify the run and print $GITHUB_OUTPUT lines")
    source = plan.add_mutually_exclusive_group(required=True)
    source.add_argument("--tag", help="the pushed tag, e.g. v0.1.0 or v0.1.0-dryrun.1")
    source.add_argument("--dispatch", action="store_true", help="a workflow_dispatch run")

    zip_name = commands.add_parser("zip-name", help="print the extension zip name of a platform")
    zip_name.add_argument("--platform", required=True, choices=RELEASE_PLATFORMS)

    package_parser = commands.add_parser("package", help="build and verify the release assets")
    package_parser.add_argument("--blender", required=True, type=Path)
    package_parser.add_argument("--wheel-dir", required=True, type=Path)
    package_parser.add_argument(
        "--embree-src",
        type=Path,
        default=Path(".cache") / "src" / "embree",
        help="a clone of Embree holding the commit cmake/painterly_embree.cmake pins "
        "(default: .cache/src/embree, where CI clones it)",
    )
    package_parser.add_argument("--out-dir", type=Path, default=Path("dist") / "release")
    package_parser.add_argument("--notes", type=Path, default=Path("dist") / "release-notes.md")
    package_parser.add_argument("--work-dir", type=Path, default=Path("build") / "release")

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            return _plan(args)
        if args.command == "zip-name":
            root = Path.cwd()
            manifest = read_manifest(root)
            print(
                build_extension.extension_zip_name(
                    str(manifest["id"]), release_version(root), args.platform
                )
            )
            return 0
        out_dir: Path = args.out_dir
        if args.work_dir.resolve() == (Path.cwd() / "build").resolve():
            raise ReleaseError(
                f"--work-dir {args.work_dir} would stage into build/extension/painterly, the "
                "directory `make extension` stages into; use the default build/release"
            )
        paths = package(
            Path.cwd(),
            args.blender,
            args.wheel_dir,
            out_dir,
            args.notes,
            args.work_dir,
            args.embree_src,
        )
    except ReleaseError as error:
        print(f"release: {error}", file=sys.stderr)
        return 1
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
