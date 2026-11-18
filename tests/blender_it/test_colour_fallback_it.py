"""Blender's colour-management fallback mode renders the demo scenes (V1X-OCIO-FALLBACK).

Blender 5.2.2 reads its OpenColorIO configuration from ``datafiles/colormanagement/config.ocio``. A
build whose OpenColorIO cannot read that file (Micah's Fedora package: "config.ocio is version
2.5 ... not able to load that config version") runs in colour-management fallback mode: the
configuration
has one colour space, "raw", and sRGB and Non-Color are missing. The demo scene "Painterly Textures"
then failed with ``sync.image: colour space 'Non-Color' is not in Blender's configuration``.

Blender finds that file through ``BLENDER_SYSTEM_DATAFILES``, so these tests make it unreadable in a
copy of the datafiles folder (the other folders are linked), which gives the same fallback mode. The
environment also names a missing file in ``OCIO``, as the bug report's "missing config" does: with
both, ``GetCurrentConfig()`` raises an OCIO error, which the sync must survive (NoConfiguration in
image.py). An ``OCIO`` that names a missing file alone does not reach fallback on this build:
Blender then reads its own file.

The tests check that:

- "Painterly Textures" renders in fallback mode with no error, and no warning (its one image is
  Non-Color, a data space, which needs no configuration);
- an sRGB image in the same scene, which the fallback configuration lacks, renders with one warning
  naming the image, its colour space and the fallback mode.

They skip exactly as ``test_demo_assets_it.py`` does: no ``$BLENDER``, no zip, no library file.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = Path(__file__).resolve().parent
APPEND_SCRIPT = TESTS_DIR / "append_demo_scene.py"
LIBRARY_BLEND = REPO_ROOT / "build" / "assets" / "painterly_demo_scenes.blend"
SCENE = "Painterly Textures"
# The image of the scene's normal-map node: Non-Color in the library.
NORMAL_IMAGE = "showcase-normal"
# The file a missing configuration would name; Blender reads it as absent and keeps its fallback.
MISSING_OCIO = "/nonexistent-painterly/missing.ocio"
# The fallback configuration's file, unreadable: a scalar at the top, which yaml-cpp rejects.
UNREADABLE_CONFIG = "this is not an OCIO configuration\n"
FALLBACK_LINE = "Using fallback mode for management"
ERROR_LINE = "sync.image: colour space"
# A failure inside the add-on: Blender reports it and the render still exits 0 and saves a frame.
PYTHON_ERROR = ("Python script error", "Traceback")


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by path, as test_demo_assets_it.py does for the exact-reference tests."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


exact = _load_by_path("test_exact_reference_blend", TESTS_DIR / "test_exact_reference_blend.py")

# A driver run before the render: sets one image's colour space and saves the file (run in a normal
# Blender, so the file holds the setting and the render decides the fallback).
SET_COLOURSPACE_SCRIPT = """
import sys
import bpy

name, colourspace, out = sys.argv[sys.argv.index("--") + 1 :]
bpy.data.images[name].colorspace_settings.name = colourspace
bpy.ops.wm.save_as_mainfile(filepath=out, check_existing=False)
"""


@pytest.fixture(scope="module")
def blender_env(tmp_path_factory) -> dict[str, str]:
    """The environment of every Blender run here, with the extension installed in its profile."""
    blender = exact._blender()
    zip_path = exact._zip()
    if not LIBRARY_BLEND.is_file():
        pytest.skip(f"no {LIBRARY_BLEND.relative_to(REPO_ROOT)}; run `make demo-assets`")
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(tmp_path_factory.mktemp("blender-user"))
    exact._run(
        [
            str(blender),
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "-e",
            str(zip_path),
        ],
        env,
        "extension install-file",
    )
    return env


@pytest.fixture(scope="module")
def fallback_datafiles(tmp_path_factory) -> Path:
    """A datafiles folder whose colour configuration Blender cannot read (fallback mode).

    Every folder of Blender's own datafiles is linked, except ``colormanagement``, which holds only
    the unreadable ``config.ocio``.
    """
    source = Path(exact._blender()).parent / "5.2" / "datafiles"
    if not source.is_dir():
        pytest.skip(f"no Blender datafiles at {source}")
    root = tmp_path_factory.mktemp("fallback-datafiles")
    for folder in source.iterdir():
        if folder.name != "colormanagement":
            (root / folder.name).symlink_to(folder, target_is_directory=True)
    colour = root / "colormanagement"
    colour.mkdir()
    (colour / "config.ocio").write_text(UNREADABLE_CONFIG, encoding="utf-8")
    return root


def _fallback_env(env: dict[str, str], datafiles: Path) -> dict[str, str]:
    """``env`` with the unreadable colour configuration and a missing OCIO file (fallback mode)."""
    fallback = dict(env)
    fallback["BLENDER_SYSTEM_DATAFILES"] = str(datafiles)
    fallback["OCIO"] = MISSING_OCIO
    return fallback


def _render(blend: Path, env: dict[str, str], out_dir: Path) -> tuple[int, str]:
    """Render frame 1 of ``blend`` with Blender; returns the exit status and the whole output."""
    proc = subprocess.run(
        [
            str(exact._blender()),
            "-b",
            str(blend),
            "-o",
            str(out_dir / "frame_"),
            "-f",
            "1",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout + proc.stderr


def _append_scene(blender_env: dict[str, str], tmp_path: Path) -> Path:
    """Append "Painterly Textures" into a new file, as a user drags the asset in."""
    blend = tmp_path / "textures.blend"
    exact._run(
        [
            str(exact._blender()),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(APPEND_SCRIPT),
            "--",
            str(LIBRARY_BLEND),
            SCENE,
            str(blend),
        ],
        blender_env,
        "append_demo_scene.py",
    )
    return blend


@pytest.mark.slow
def test_the_textures_scene_renders_in_fallback_mode_without_error(
    blender_env, fallback_datafiles, tmp_path
) -> None:
    """The bug: "Painterly Textures" failed in fallback mode. Now it renders, with no warning."""
    blend = _append_scene(blender_env, tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    status, output = _render(blend, _fallback_env(blender_env, fallback_datafiles), out_dir)

    assert FALLBACK_LINE in output, "the configuration was not unreadable: no fallback mode"
    assert ERROR_LINE not in output, output
    assert not any(text in output for text in PYTHON_ERROR), output
    assert status == 0, output
    assert list(out_dir.glob("frame_*")), f"no frame was rendered:\n{output}"
    # Its one image is Non-Color (is_data): no configuration is consulted, so nothing to warn about.
    assert "Painterly: the image" not in output, output


@pytest.mark.slow
def test_an_srgb_image_in_fallback_mode_warns_once_and_renders(
    blender_env, fallback_datafiles, tmp_path
) -> None:
    """An sRGB image is read as scene linear in fallback mode, with one warning for the image."""
    library_scene = _append_scene(blender_env, tmp_path)
    srgb_blend = tmp_path / "textures_srgb.blend"
    driver = tmp_path / "set_colourspace.py"
    driver.write_text(SET_COLOURSPACE_SCRIPT, encoding="utf-8")
    exact._run(
        [
            str(exact._blender()),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            str(library_scene),
            "--python",
            str(driver),
            "--",
            NORMAL_IMAGE,
            "sRGB",
            str(srgb_blend),
        ],
        blender_env,
        "set_colourspace.py",
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    status, output = _render(srgb_blend, _fallback_env(blender_env, fallback_datafiles), out_dir)

    assert FALLBACK_LINE in output, "the configuration was not unreadable: no fallback mode"
    assert ERROR_LINE not in output, output
    assert not any(text in output for text in PYTHON_ERROR), output
    assert status == 0, output
    assert list(out_dir.glob("frame_*")), f"no frame was rendered:\n{output}"
    message = (
        f"Painterly: the image '{NORMAL_IMAGE}' has the colour space 'sRGB', which Blender's "
        "colour configuration does not have: colour management is in fallback mode"
    )
    assert output.count(message) == 1, output
