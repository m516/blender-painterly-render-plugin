"""The golden tests of V1X-COLOUR-ROWS: a colour-to-float link under each working space (R6).

Each scene of ``golden_colour_scenes.COLOUR_TO_FLOAT_SCENES`` is an sRGB byte image whose Color
drives the Emission's Strength, so Cycles converts the colour to a float with the working space's
``rgb_to_y`` (kernel/svm/convert.h:37). It is rendered with B9's ``render_golden.py`` and decided
with B9's ``golden_rule``, as ``test_golden_colour.py`` decides the colour scenes. Nothing here is a
tolerance. It skips exactly as ``test_golden.py`` does (``BLENDER`` unset, or no zip from
``make extension``).
"""

from __future__ import annotations

import importlib.util
import json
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
colour_test = _load_by_path("test_golden_colour", HERE / "test_golden_colour.py")
batch_10 = colour_test.batch_10

# The colour channels R, G and B; alpha is checked separately (golden_rule.RGBA_CHANNELS).
COLOUR_CHANNELS = 3


@pytest.mark.slow
@pytest.mark.parametrize("scene", sorted(colour.COLOUR_TO_FLOAT_SCENES))
def test_the_colour_to_float_scene_matches_cycles(tmp_path: Path, scene: str) -> None:
    """An sRGB Image Color into Emission Strength, under its working space, meets the rule."""
    working_space = colour.COLOUR_TO_FLOAT_SCENES[scene]
    out_dir = colour_test._render(tmp_path, scene)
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

    # The float is the image's grey, so the three colour channels are equal in Cycles' render.
    for channel in range(COLOUR_CHANNELS):
        assert np.unique(cycles[..., channel]).size > 1, (scene, channel)

    colour_test._check_reopen(golden, colour.COLOUR_TO_FLOAT_IMAGE_SPACE, working_space)

    assert float(cycles[..., :COLOUR_CHANNELS].min()) >= 0.0, scene
    radiance_max = float(cycles[..., :COLOUR_CHANNELS].max())
    assert radiance_max <= batch_10.DOMAIN_MAX, (scene, radiance_max)

    difference = rule.max_abs_difference(painterly, cycles)
    assert rule.meets_rule(painterly, cycles), (
        f"the colour-to-float scene {scene!r} (under {working_space!r}) fails X-golden's rule: "
        f"max |P - C| = {difference!r} > BAND = {rule.BAND!r}"
    )
