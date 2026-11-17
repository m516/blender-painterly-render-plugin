"""The golden test of V1X-COLOUR: an Image Texture per colour space and working space.

Each scene of ``golden_colour_scenes.COLOUR_SCENES`` is rendered by both engines with B9's
``render_golden.py`` and decided by B9's ``golden_rule``, as ``test_golden_batch_10.py`` decides
N10's byte scene. Nothing here is a tolerance: the band is ``golden_rule.BAND``. It skips exactly
as ``test_golden.py`` does (``BLENDER`` unset, or no zip from ``make extension``).
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as test_golden.py does, without the package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
rule = _load_by_path("golden_rule", HERE / "golden_rule.py")
colour = _load_by_path("golden_colour_scenes", HERE / "golden_colour_scenes.py")
batch_10 = _load_by_path("test_golden_batch_10", HERE / "test_golden_batch_10.py")

# The colour channels R, G and B; alpha is checked separately (golden_rule.RGBA_CHANNELS).
COLOUR_CHANNELS = 3
# The byte image of every colour scene (golden_colour_scenes.IMAGE_NAME).
BYTE_IMAGE = colour.IMAGE_NAME
# A colour scene's image has RGBA texels (golden_colour_scenes.make_image sets alpha 255).
RGBA_CHANNELS = 4


def _expected_pixels() -> np.ndarray:
    """The colour image's values as Blender holds them: byte * (1 / 255) in float32 (the product,
    not the quotient: test_golden_batch_10._expected_snapshot_arrays measured it), bottom row
    first, shape (row, column, 4)."""
    size = colour.IMAGE_SIZE
    scale = np.float32(1) / np.float32(colour.BYTE_MAX)
    values = np.zeros((size, size, RGBA_CHANNELS), dtype=np.float32)
    for row in range(size):
        for column in range(size):
            red, green, blue = colour.byte_texel(row, column)
            values[row, column] = (
                np.array([red, green, blue, colour.BYTE_MAX], dtype=np.float32) * scale
            )
    return values


def _render(tmp_path: Path, scene: str) -> Path:
    """Install the zip into an isolated profile and render ``scene`` in both engines.

    The steps of ``test_golden_batch_10._render_and_decide``, with its helpers; returns the
    directory holding ``golden.json``, ``cycles.npy`` and ``painterly.npy``.
    """
    blender = batch_10._require_blender()
    zip_path = batch_10._require_zip()
    user_resources = tmp_path / "blender-user"
    user_resources.mkdir()
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(user_resources)
    batch_10._run(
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
    out_dir = tmp_path / "golden"
    batch_10._run(
        [
            str(blender),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(batch_10.RENDER_GOLDEN),
            "--",
            scene,
            str(out_dir),
        ],
        env,
        "render_golden.py",
    )
    return out_dir


def _check_reopen(golden: dict, colorspace: str, working_space: str) -> None:
    """The image and the working space survive the save and the reopen unchanged.

    The bytes are ``golden_colour_scenes.byte_texel``'s; the image's colour space is the scene's,
    before and after; the working space after the reopen is the scene's, so Painterly renders the
    file Cycles rendered.
    """
    before = golden["images_before_save"]
    after = golden["images_after_reopen"]
    assert list(before) == list(after) == [BYTE_IMAGE], (sorted(before), sorted(after))
    assert before[BYTE_IMAGE]["colorspace"] == after[BYTE_IMAGE]["colorspace"] == colorspace
    assert before[BYTE_IMAGE]["is_float"] is False
    assert after[BYTE_IMAGE]["is_float"] is False
    reference = _expected_pixels()
    set_values = np.array(before[BYTE_IMAGE]["pixels"], dtype=np.float32).reshape(reference.shape)
    reopened = np.array(after[BYTE_IMAGE]["pixels"], dtype=np.float32).reshape(reference.shape)
    assert np.array_equal(set_values.view(np.uint32), reopened.view(np.uint32))
    assert np.array_equal(set_values.view(np.uint32), reference.view(np.uint32))
    assert golden["working_space"] == working_space
    assert golden["working_space_after_reopen"] == working_space


@pytest.mark.slow
@pytest.mark.parametrize("scene", sorted(colour.COLOUR_SCENES))
def test_the_image_colour_space_matches_cycles(tmp_path: Path, scene: str) -> None:
    """Each colour scene (a byte image in one colour space, one working space) meets the rule."""
    colorspace, working_space = colour.COLOUR_SCENES[scene]
    out_dir = _render(tmp_path, scene)
    golden = json.loads((out_dir / "golden.json").read_text(encoding="utf-8"))
    cycles = np.load(out_dir / "cycles.npy")
    painterly = np.load(out_dir / "painterly.npy")

    size = golden["size"]
    assert golden["cycles_engine"] == "CYCLES"
    assert golden["painterly_engine"] == "PAINTERLY"
    assert golden["cycles_filter_width"] == golden["cycles_filter_width_hard_min"]
    assert golden["alpha_values"] == [1.0]
    assert cycles.shape == painterly.shape == (size, size, rule.RGBA_CHANNELS)
    assert cycles.dtype == painterly.dtype == np.float32

    # Non-degeneracy: Cycles' render varies in every colour channel (N1's rule).
    for channel in range(COLOUR_CHANNELS):
        assert np.unique(cycles[..., channel]).size > 1, (scene, channel)

    _check_reopen(golden, colorspace, working_space)

    # The domain: the band decides only a scene whose Cycles radiance stays in [0, DOMAIN_MAX].
    # A converted colour space has no closed-form bound here, so the render itself is checked.
    assert float(cycles[..., :COLOUR_CHANNELS].min()) >= 0.0, scene
    radiance_max = float(cycles[..., :COLOUR_CHANNELS].max())
    assert radiance_max <= batch_10.DOMAIN_MAX, (scene, radiance_max)

    difference = rule.max_abs_difference(painterly, cycles)
    assert rule.meets_rule(painterly, cycles), (
        f"the colour scene {scene!r} ({colorspace!r} under {working_space!r}) fails X-golden's "
        f"rule: max |P - C| = {difference!r} > BAND = {rule.BAND!r}"
    )
