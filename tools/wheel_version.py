# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The version of the painterly-core wheel, computed at build time (scikit-build-core dynamic
metadata).

Why it exists: every build of the wheel used to be ``painterly_core-1.0.0-cp312-abi3-*.whl``.
Blender
unpacks an extension's wheels into one shared ``extensions/.local/lib/python3.13/site-packages``,
keyed
by the ``*.dist-info`` folder, and it skips a wheel whose folder is already present
(``_bpy_internal/extensions/wheel_manager.py``, ``apply_action``, the install loop). A reinstall of
a
new zip therefore kept the old ``_painterly.abi3.so``. A distinct version per build makes the wheel,
and so its dist-info folder, a new name, which Blender unpacks and which replaces the old one.

Rule, with ``base`` the release version (the ``base`` of the ``wheel_version`` entry of
``[[tool.dynamic-metadata]]`` in ``pyproject.toml``) and the mode from the environment variable
``PAINTERLY_WHEEL_VERSION``:

- ``release`` (the default, and what the release workflow gets): ``base``, for example ``1.0.0``.
- ``dev``: ``{base}.dev{N}+g{sha}``, where ``N`` is the number of commits reachable from HEAD and
  ``sha`` the 12-digit HEAD commit. When an input is changed or new (``git status`` over the inputs
  below), the local label gains ``.d{digest}``: the first 8 hex digits of a SHA-256 over the path
  and
  bytes of every input file, so two different working trees never share a version. Without git,
  ``{base}.dev0+nogit.d{digest}``. When the environment variable ``PAINTERLY_BUILD_ID_SUFFIX`` is
  set (lowercase letters and digits only, for example ``b``), the label gains ``.{suffix}`` at its
  end: a build-time override that gives one source state a second name, with no edit to any
  source file. It is read in ``dev`` mode only; ``release`` ignores it.

``tools/build_extension.py`` sets ``dev`` for the extension's wheel, so the extension's wheel is
never
named like a release. Two source states give two versions (a new commit changes ``sha``; an edit
changes ``digest``). The version is also the build id: the native module reports it through
``_painterly.version_info()["version"]`` (``PAINTERLY_VERSION``; CMake reads
``SKBUILD_PROJECT_VERSION_FULL``) and the add-on carries it as ``build_id.BUILD_ID``.
``register()`` compares the two.

Standard library only: scikit-build-core loads this file as its dynamic-metadata provider (module
``wheel_version``, path ``tools``, in ``pyproject.toml``).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
# The environment variable that selects the rule, and its two values.
MODE_ENV = "PAINTERLY_WHEEL_VERSION"
RELEASE = "release"
DEV = "dev"
MODES: tuple[str, ...] = (RELEASE, DEV)
# The build-time override of a development build's local label (dev mode only). Lowercase letters
# and digits, so the label stays a valid PEP 440 local version segment.
SUFFIX_ENV = "PAINTERLY_BUILD_ID_SUFFIX"
SUFFIX_PATTERN = re.compile(r"[0-9a-z]+")
# What a development build depends on: the wheel's C++ and CMake sources, the vendored Cycles, the
# build metadata and this rule. Anything else (docs, tests, the add-on's Python) cannot change the
# native module, and the add-on's stamp is the same version as the wheel that carries it.
INPUTS: tuple[str, ...] = (
    "src",
    "cmake",
    "third_party",
    "CMakeLists.txt",
    "pyproject.toml",
    "tools/wheel_version.py",
)
DIGEST_LENGTH = 8
SHA_LENGTH = 12
# The shape the rule produces, for tests and for tools that read a version back.
DEV_VERSION = re.compile(r"^(?P<base>\d+\.\d+\.\d+)\.dev(?P<count>\d+)\+(?P<label>[0-9a-z.]+)$")


def _git(root: Path, *args: str) -> str | None:
    """The stdout of ``git <args>`` in ``root``, or None when git cannot answer."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _is_checkout(root: Path) -> bool:
    """True when ``root`` is the top level of a git working tree (a checkout or a worktree).

    A copy of the tree nested inside another repository is not a checkout: git would answer for
    the enclosing repository, so its top level is not ``root``, and the copy counts as having no
    git.
    """
    top = _git(root, "rev-parse", "--show-toplevel")
    if top is None or not top.strip():
        return False
    return Path(top.strip()).resolve() == root.resolve()


def _input_files(root: Path) -> list[str]:
    """Every input file, as paths relative to ``root``, sorted; tracked and untracked, not ignored.

    A deleted tracked file stays listed, so that its deletion changes the digest. Without a
    checkout of its own (see ``_is_checkout``), the files are found on disk.
    """
    if _is_checkout(root):
        listed = _git(root, "ls-files", "-co", "--exclude-standard", "-z", "--", *INPUTS)
        if listed is not None:
            return sorted({name for name in listed.split("\0") if name})
    found: list[str] = []
    for entry in INPUTS:
        path = root / entry
        if path.is_file():
            found.append(entry)
        elif path.is_dir():
            found.extend(
                str(child.relative_to(root)) for child in path.rglob("*") if child.is_file()
            )
    return sorted(found)


def _digest(root: Path, files: list[str]) -> str:
    """The first ``DIGEST_LENGTH`` hex digits of SHA-256 over every file's path and bytes."""
    hasher = hashlib.sha256()
    for name in files:
        hasher.update(name.encode("utf-8") + b"\0")
        path = root / name
        if path.is_file():
            hasher.update(path.read_bytes())
        else:
            hasher.update(b"<deleted>")
        hasher.update(b"\0")
    return hasher.hexdigest()[:DIGEST_LENGTH]


def build_suffix(environ: Mapping[str, str] | None = None) -> str:
    """The ``PAINTERLY_BUILD_ID_SUFFIX`` override, or ``""`` when it is unset or empty.

    Raises:
        ValueError: if the variable is set to anything but lowercase letters and digits.
    """
    env = os.environ if environ is None else environ
    suffix = env.get(SUFFIX_ENV, "")
    if suffix and not SUFFIX_PATTERN.fullmatch(suffix):
        raise ValueError(f"{SUFFIX_ENV} must be lowercase letters and digits, not {suffix!r}")
    return suffix


def dev_version(base: str, root: Path = REPO_ROOT, suffix: str = "") -> str:
    """The development version of ``base`` for the source state of ``root`` (the rule above).

    ``suffix`` is appended to the local label as ``.{suffix}`` when it is not empty.
    """
    extra = f".{suffix}" if suffix else ""
    checkout = _is_checkout(root)
    head_count = _git(root, "rev-list", "--count", "HEAD") if checkout else None
    head_sha = _git(root, "rev-parse", f"--short={SHA_LENGTH}", "HEAD") if checkout else None
    files = _input_files(root)
    if head_count is None or head_sha is None:
        return f"{base}.dev0+nogit.d{_digest(root, files)}{extra}"
    label = f"g{head_sha.strip()}"
    dirty = _git(root, "status", "--porcelain", "--", *INPUTS)
    if dirty is None or dirty.strip():
        label += f".d{_digest(root, files)}"
    return f"{base}.dev{int(head_count.strip())}+{label}{extra}"


def wheel_version(base: str, mode: str | None = None, root: Path = REPO_ROOT) -> str:
    """The version of the wheel for ``mode`` (``release`` or ``dev``; ``None`` reads the
    environment).

    The build suffix (``PAINTERLY_BUILD_ID_SUFFIX``) is read in ``dev`` mode only.

    Raises:
        ValueError: if the mode is neither ``release`` nor ``dev``, or the suffix is malformed.
    """
    chosen = os.environ.get(MODE_ENV, RELEASE) if mode is None else mode
    if chosen == RELEASE:
        return base
    if chosen == DEV:
        return dev_version(base, root, build_suffix())
    raise ValueError(f"{MODE_ENV} must be one of {MODES}, not {chosen!r}")


def dynamic_metadata(settings: Mapping[str, Any], project: Mapping[str, Any]) -> dict[str, str]:
    """scikit-build-core's dynamic-metadata hook: the ``version`` of ``[project]``.

    ``settings`` is the ``[[tool.dynamic-metadata]]`` entry without its ``provider`` key; it must
    set ``base``, the release version.
    """
    del project  # the version depends on the source tree and the mode, not on other fields
    base = settings.get("base")
    if not isinstance(base, str) or not base:
        raise RuntimeError("[[tool.dynamic-metadata]] for wheel_version needs base = 'X.Y.Z'")
    return {"version": wheel_version(base)}
