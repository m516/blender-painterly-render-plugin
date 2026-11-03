"""The golden rule's fast tests: the decision, and the committed lever set that fixes its band (B9).

Pure numpy and the committed JSON, with no ``bpy`` and no Blender, so ``make check`` runs them. The
slow test that renders both engines is ``test_golden.py``.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as test_extension_it.py does, without the package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rule = _load_by_path("golden_rule", REPO_ROOT / "tests" / "blender_it" / "golden_rule.py")
BAND = rule.BAND


def _ramp(size: int = 4) -> np.ndarray:
    """A small (size, size, 4) float32 ramp in Cycles' space, alpha 1, with distinct values."""
    x = np.arange(size, dtype=np.float32)
    cycles = np.ones((size, size, rule.RGBA_CHANNELS), dtype=np.float32)
    cycles[..., 0] = x[None, :] / np.float32(size)
    cycles[..., 1] = x[:, None] / np.float32(size)
    cycles[..., 2] = np.float32(0.5)
    return cycles


def test_scene_linear_is_the_film_map_on_hand_written_values() -> None:
    """scene_linear is film.py:111's map (L / 255 * 1 / 1), pinned to values written by hand.

    Every expected value is an exact dyadic rational, so the float64 division and the one float32
    cast are exact: 255 gives 1.0, 127.5 gives 0.5, 63.75 gives 0.25, 0 gives 0. Alpha passes
    through unchanged (0.25 stays 0.25).
    """
    cycles = np.array([[[255.0, 127.5, 0.0, 0.25], [63.75, 255.0, 255.0, 0.25]]], dtype=np.float32)
    expected = np.array([[[1.0, 0.5, 0.0, 0.25], [0.25, 1.0, 1.0, 0.25]]], dtype=np.float32)
    mapped = rule.scene_linear(cycles)
    assert mapped.dtype == np.float32
    assert np.array_equal(mapped, expected)


def test_a_matching_render_meets_the_rule() -> None:
    """Painterly's output equal to the film map of Cycles' values meets the rule exactly."""
    cycles = _ramp()
    painterly = rule.scene_linear(cycles)
    assert rule.max_abs_difference(painterly, cycles) == 0.0
    assert rule.meets_rule(painterly, cycles) is True


def test_a_difference_of_exactly_the_band_meets_the_rule() -> None:
    """One pixel exactly BAND off meets the rule: the decision is <=, pinned here.

    Cycles' zeros map to zeros, so the painterly pixel's difference is BAND itself. 2.0**-30 is a
    float32 value and 0.0 + BAND is exact, so the difference is exactly BAND.
    """
    cycles = np.ones((4, 4, rule.RGBA_CHANNELS), dtype=np.float32)
    cycles[..., :3] = 0.0
    painterly = rule.scene_linear(cycles)
    painterly[0, 0, 0] = np.float32(BAND)
    assert rule.max_abs_difference(painterly, cycles) == BAND
    assert rule.meets_rule(painterly, cycles) is True


def test_a_difference_above_the_band_fails_the_rule() -> None:
    """Twice BAND is outside the rule."""
    cycles = np.ones((4, 4, rule.RGBA_CHANNELS), dtype=np.float32)
    cycles[..., :3] = 0.0
    painterly = rule.scene_linear(cycles)
    painterly[0, 0, 0] = np.float32(2 * BAND)
    assert rule.max_abs_difference(painterly, cycles) == 2 * BAND
    assert rule.meets_rule(painterly, cycles) is False


def test_a_constant_stand_in_fails_the_rule() -> None:
    """A constant grey against the ramp is far outside the band."""
    cycles = _ramp()
    painterly = rule.scene_linear(np.full_like(cycles, 0.5))
    assert rule.meets_rule(painterly, cycles) is False


def test_the_committed_lever_set_agrees_with_the_rule() -> None:
    """The committed measurement and the code cannot drift apart.

    The band in the JSON equals BAND exactly. Every lever is within the band, and every non-lever
    and stand-in is strictly above it, so the rule passes the levers and rejects the rest.
    """
    path = next((REPO_ROOT / "experiments").glob("*-golden/lever_set.json"))
    lever_set = json.loads(path.read_text(encoding="utf-8"))
    assert lever_set["rule"]["band"] == BAND
    for entry in lever_set["levers"].values():
        assert entry["max_abs_difference"] <= BAND
    for entry in lever_set["not_levers"].values():
        assert entry["max_abs_difference"] > BAND
    for entry in lever_set["stand_ins"].values():
        assert entry["max_abs_difference"] > BAND
