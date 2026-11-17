"""The synthetic release wheel that the blender-it release tests share (T8.1, T8.2).

``tools/release.py package`` installs the linux-x64 zip's wheel into a fresh Blender profile to
smoke-test it, and the demo library's build imports the wheel's native module (``_native_module``).
So the linux-x64 synthetic wheel carries the built ``_painterly`` module, and every synthetic wheel
carries a ``dist-info`` with a ``RECORD``, which Blender needs before it extracts a wheel
(``wheel_manager.py``). The other platforms' wheels carry only ``WHEEL`` and ``RECORD``.

``test_release_package.py`` and ``test_repo_index_client.py`` load this module by path, as they load
``tools/``, because ``tests/blender_it`` is not a package.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def require_native_module() -> Path:
    """The built ``_painterly`` module of ``PAINTERLY_BUILD_DIR`` (the Makefile exports it).

    The demo library is built by Blender from the linux-x64 wheel's native module
    (``tools/release.py`` ``_native_module``), so the synthetic linux-x64 wheel carries the real
    one. The test fails, not skips, when the module is missing: ``make build`` provides it.
    """
    build = Path(os.environ.get("PAINTERLY_BUILD_DIR") or REPO_ROOT / "build" / "dev")
    modules = [p for p in (build / "src" / "blender").glob("_painterly*") if p.is_file()]
    if not modules:
        pytest.fail(f"no _painterly module under {build}; run `make build`")
    return modules[0]


def write_synthetic_wheel(path: Path, version: str, *, native: bool) -> Path:
    """Write the synthetic wheel ``path`` at ``version`` and return it.

    Blender's build never opens a wheel's code, so a zip with the ``WHEEL`` and ``RECORD`` members
    is packed like a real wheel. ``native`` adds the built ``_painterly`` module, which the
    linux-x64 wheel carries (see the module docstring). The caller names the file, so the tags
    stay its own.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    info = f"painterly_core-{version}.dist-info"
    members = {f"{info}/WHEEL": b"Wheel-Version: 1.0\n"}
    if native:
        module = require_native_module()
        members[module.name] = module.read_bytes()
    members[f"{info}/RECORD"] = b"".join(f"{member},,\n".encode() for member in members) + (
        f"{info}/RECORD,,\n".encode()
    )
    with zipfile.ZipFile(path, "w") as archive:
        for member, data in members.items():
            archive.writestr(member, data)
    return path
