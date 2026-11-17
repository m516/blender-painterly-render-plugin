"""The build handshake of ``register()``: a native module that does not match the add-on gets a
notice.

The add-on's build id (``painterly.build_id.BUILD_ID``, the bundled wheel's version in a packaged
add-on, ``None`` in a source tree) must equal the version the native module reports through
``_painterly.version_info()["version"]``. A mismatch registers only the Render-properties notice of
``painterly.build_check``: no render engine, no properties, no operators. The notice's text names
both
builds and gives the exact fix.

The fakes are a patched ``version_info`` and a patched ``BUILD_ID``, never the real module.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType

import _painterly
import bpy
import pytest

from painterly import build_check, build_id, engine

PACKAGE_DIR = Path(build_check.__file__).resolve().parent
MANIFEST_VERSION = engine.manifest_version()
FAKE_STALE_VERSION = "0.0.0"
NOTICE_CLASS = "PAINTERLY_PT_stale_native"

# A child process registers the add-on with a patched native version, as a fresh Blender does, and
# prints what got registered. The child has its own interpreter, so the session's registration stays
# untouched and `register()` runs exactly once.
CHILD_SCRIPT = """
import importlib.util
import sys

module_dir, addon_dir, found, stamp = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
sys.path.insert(0, module_dir)

import _painterly

_painterly.version_info = lambda: {"version": None if found == "NONE" else found}

spec = importlib.util.spec_from_file_location(
    "painterly", addon_dir + "/__init__.py", submodule_search_locations=[addon_dir]
)
module = importlib.util.module_from_spec(spec)
sys.modules["painterly"] = module
spec.loader.exec_module(module)
if stamp != "NONE":
    module.build_id.BUILD_ID = stamp
module.register()

import bpy

# The engine is registered when a scene can select it (as tests/blender/test_registration.py
# checks).
try:
    bpy.context.scene.render.engine = "PAINTERLY"
    engine_ok = True
except TypeError:
    engine_ok = False
print("ENGINE", engine_ok)
print("NOTICE", hasattr(bpy.types, "__NOTICE__"))
print("PROPERTIES", hasattr(bpy.types.Scene, "painterly"))
""".replace("__NOTICE__", NOTICE_CLASS)


def _child(addon_dir: Path, found: str, stamp: str) -> dict[str, str]:
    """Run the child; return its ``KEY value`` lines, failing with its output on any error."""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            CHILD_SCRIPT,
            str(Path(_painterly.__file__).parent),
            str(addon_dir),
            found,
            stamp,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    lines = dict(line.split(" ", 1) for line in result.stdout.splitlines() if " " in line)
    return lines


def test_matching_builds_register_the_engine(addon: ModuleType) -> None:
    """A native module that reports the add-on's expected version registers normally."""
    lines = _child(PACKAGE_DIR, MANIFEST_VERSION, "NONE")
    assert lines["ENGINE"] == "True"
    assert lines["NOTICE"] == "False"
    assert lines["PROPERTIES"] == "True"


def test_matching_stamped_builds_register_the_engine(addon: ModuleType) -> None:
    """With a packaged add-on's stamp, the native module must report that same build id."""
    stamp = "1.0.0.dev7+gabc123abc123.d0123abc"
    lines = _child(PACKAGE_DIR, stamp, stamp)
    assert lines["ENGINE"] == "True"
    assert lines["NOTICE"] == "False"


@pytest.mark.parametrize("found", [FAKE_STALE_VERSION, "NONE"], ids=["other-version", "no-version"])
def test_a_mismatch_registers_only_the_notice(addon: ModuleType, found: str) -> None:
    """A stale native module: the notice is registered and the engine and properties are not."""
    lines = _child(PACKAGE_DIR, found, "NONE")
    assert lines["ENGINE"] == "False"
    assert lines["NOTICE"] == "True"
    assert lines["PROPERTIES"] == "False"


def test_a_mismatch_against_a_stamp_is_a_mismatch(addon: ModuleType) -> None:
    """A packaged add-on expects its stamp: a native module of the manifest's version is stale."""
    lines = _child(PACKAGE_DIR, MANIFEST_VERSION, "1.0.0.dev7+gabc123abc123.d0123abc")
    assert lines["NOTICE"] == "True"
    assert lines["ENGINE"] == "False"


def test_native_mismatch_compares_the_reported_version(
    addon: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``native_mismatch()`` returns ``(found, expected)`` and ``None`` only when they agree."""
    monkeypatch.setattr(build_id, "BUILD_ID", "1.0.0.dev9+gfeedfeedfeed")
    monkeypatch.setattr(_painterly, "version_info", lambda: {"version": "1.0.0.dev9+gfeedfeedfeed"})
    assert engine.native_mismatch() is None

    monkeypatch.setattr(_painterly, "version_info", lambda: {"version": "1.0.0.dev2+gdeadbeefdead"})
    assert engine.native_mismatch() == ("1.0.0.dev2+gdeadbeefdead", "1.0.0.dev9+gfeedfeedfeed")


def test_native_mismatch_without_a_stamp_uses_the_manifest(
    addon: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a source tree (no stamp) the expected version is the manifest's."""
    monkeypatch.setattr(build_id, "BUILD_ID", None)
    monkeypatch.setattr(_painterly, "version_info", lambda: {"version": MANIFEST_VERSION})
    assert engine.native_mismatch() is None


def test_the_notice_names_both_builds_and_the_fix() -> None:
    """The notice's lines say what is stale, both builds, and the three fix steps."""
    lines = build_check.stale_lines("0.0.0", "1.0.0.dev9+gfeedfeedfeed", "/x/site-packages")
    text = "\n".join(lines)
    assert "0.0.0" in text and "1.0.0.dev9+gfeedfeedfeed" in text
    assert "/x/site-packages/_painterly.abi3.so" in text
    assert "painterly_core-*.dist-info" in text
    assert "Quit Blender" in text and "reinstall the Painterly zip" in text
    no_version = "\n".join(build_check.stale_lines(None, "1.0.0", "/x"))
    assert "no build id" in no_version


def test_the_notice_class_is_a_render_panel() -> None:
    """The notice sits in Render properties, the place Micah sees it first."""
    assert issubclass(build_check.PAINTERLY_PT_stale_native, bpy.types.Panel)
    assert build_check.PAINTERLY_PT_stale_native.bl_context == "render"
