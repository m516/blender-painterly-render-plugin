"""The golden tests of node batch 20 (V1X-N20): Attribute and UV Map, in Cycles and Painterly.

Each test renders one of the four scenes of ``golden_batch_20_scenes.py``, registered in
``golden_scenes.GOLDEN_SCENES`` under its name, with B9's ``render_golden.py``, and decides
it with B9's ``golden_rule``. It skips exactly as ``test_golden.py`` does (``BLENDER`` unset, or no
zip from ``make extension``). Nothing here is a tolerance: the band is ``golden_rule.BAND``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDER_GOLDEN = Path(__file__).with_name("render_golden.py")
# `make extension` writes the zip path here (tools/build_extension.py).
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"
# The colour channels R, G and B; alpha is checked separately (golden_rule.RGBA_CHANNELS).
COLOUR_CHANNELS = 3
# The domain of B9's band (B9 rulings, "The band's domain"): Cycles' radiance stays in
# [0, DOMAIN_MAX]. DOMAIN_MAX = 127/128 = 0.9921875 is the ramp's maximum output times 255
# (experiment 012's reference ramp reaches 0.9921875 / 255), a dyadic rational, so exact in float32.
DOMAIN_MAX = 0.9921875


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as test_golden.py does, without the package."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rule = _load_by_path("golden_rule", Path(__file__).with_name("golden_rule.py"))


def _require_blender() -> Path:
    """The Blender executable, or skip when it is not there."""
    if not os.environ.get("BLENDER"):
        pytest.skip(
            "BLENDER is unset; `make blender` fetches Blender 5.2.2 and the Makefile exports it"
        )
    blender = Path(os.environ["BLENDER"])
    if not blender.is_file():
        pytest.skip(f"no Blender executable at {blender}; run `make blender`")
    return blender


def _require_zip() -> Path:
    """The zip that ``make extension`` built, or skip when there is none."""
    if not ZIP_PATH_FILE.is_file():
        pytest.skip(
            f"no {ZIP_PATH_FILE.relative_to(REPO_ROOT)}; run `make blender-it`, which builds the "
            "extension (when no painterly-core wheel can be built, it writes no zip and this "
            "test skips)"
        )
    zip_path = Path(ZIP_PATH_FILE.read_text(encoding="utf-8").strip())
    if not zip_path.is_file():
        pytest.skip(
            f"{ZIP_PATH_FILE.name} names {zip_path}, which does not exist; rerun `make extension`"
        )
    return zip_path


def _run(cmd: list[str], env: dict[str, str], what: str) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc


def _golden_size() -> int:
    """The image side the committed measurement records (experiments/012's lever_set.json)."""
    lever_set_path = next((REPO_ROOT / "experiments").glob("*-golden/lever_set.json"))
    lever_set = json.loads(lever_set_path.read_text(encoding="utf-8"))
    return int(lever_set["scene"]["size_px"])


def _render_and_decide(tmp_path: Path, scene: str) -> None:
    """Install the zip, render ``scene`` in both engines, and assert the rule (B9 test_golden)."""
    blender = _require_blender()
    zip_path = _require_zip()

    # One isolated Blender profile for this test, so the install touches no user directory.
    user_resources = tmp_path / "blender-user"
    user_resources.mkdir()
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(user_resources)

    _run(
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
    _run(
        rule.render_command(blender, RENDER_GOLDEN, scene, str(out_dir)),
        env,
        "render_golden.py",
    )

    golden = json.loads((out_dir / "golden.json").read_text(encoding="utf-8"))
    cycles = np.load(out_dir / "cycles.npy")
    painterly = np.load(out_dir / "painterly.npy")

    # The image side is the one golden.json records, and the committed measurement agrees.
    size = golden["size"]
    assert size == _golden_size()

    # The premises of the scene: the two engines, and the smallest filter width.
    assert golden["cycles_engine"] == "CYCLES"
    assert golden["painterly_engine"] == "PAINTERLY"
    assert golden["cycles_filter_width"] == golden["cycles_filter_width_hard_min"]
    # An opaque plane that covers the image: alpha is 1 everywhere, and both sides are RGBA float32.
    assert golden["alpha_values"] == [1.0]
    assert cycles.shape == (size, size, rule.RGBA_CHANNELS)
    assert painterly.shape == (size, size, rule.RGBA_CHANNELS)
    assert cycles.dtype == np.float32
    assert painterly.dtype == np.float32

    # Non-degeneracy: Cycles' render is not constant, so a constant pair cannot pass
    # (N1's rule, test_golden_batch_01.py).
    # Over the whole colour image, not per channel: centred references can make a channel constant
    # (texcoord_generated's blue is 0.5 everywhere).
    distinct = np.unique(cycles[..., :COLOUR_CHANNELS]).size
    assert distinct > 1, f"{scene!r}: Cycles' render is constant in colour image"

    # The domain: the band decides only a scene whose Cycles radiance stays in [0, DOMAIN_MAX].
    radiance_max = float(cycles[..., :COLOUR_CHANNELS].max())
    assert radiance_max <= DOMAIN_MAX, (
        f"{scene!r}: Cycles' radiance reaches {radiance_max!r} > DOMAIN_MAX = {DOMAIN_MAX!r}; "
        "the scene is outside the band's domain (B9 rulings, 'The band's domain')"
    )

    # The decision: P against Cycles' C, mapped by the rule, with the band of the committed JSON.
    difference = rule.max_abs_difference(painterly, cycles)
    assert rule.meets_rule(painterly, cycles), (
        f"the golden scene {scene!r} fails X-golden's rule: max |P - C| = {difference!r} > "
        f"BAND = {rule.BAND!r}"
    )


@pytest.mark.slow
def test_the_uv_map_node_matches_cycles(tmp_path: Path) -> None:
    """uv_map_scene: the UV Map node's active render map, through the Mapping, meets the rule."""
    _render_and_decide(tmp_path, "uv_map")


@pytest.mark.slow
def test_the_attribute_node_uv_matches_cycles(tmp_path: Path) -> None:
    """attribute_uv_scene: the Attribute node of "uv" (Vector) meets the rule."""
    _render_and_decide(tmp_path, "attribute_uv")


@pytest.mark.slow
def test_the_attribute_node_generated_matches_cycles(tmp_path: Path) -> None:
    """attribute_generated_scene: the Attribute node of "generated" (Color) meets the rule."""
    _render_and_decide(tmp_path, "attribute_generated")


@pytest.mark.slow
def test_the_attribute_node_fac_matches_cycles(tmp_path: Path) -> None:
    """attribute_fac_scene: the Attribute node of "uv" (Fac) meets the rule."""
    _render_and_decide(tmp_path, "attribute_fac")


@pytest.mark.slow
def test_the_uv_map_node_named_matches_cycles(tmp_path: Path) -> None:
    """uv_map_named_scene: the UV Map node naming the first (non-render) map meets the rule."""
    _render_and_decide(tmp_path, "uv_map_named")


@pytest.mark.slow
def test_the_attribute_node_named_uv_matches_cycles(tmp_path: Path) -> None:
    """attribute_named_uv_scene: a GEOMETRY Attribute naming the first map meets the rule."""
    _render_and_decide(tmp_path, "attribute_named_uv")


@pytest.mark.slow
def test_the_uv_map_node_render_named_matches_cycles(tmp_path: Path) -> None:
    """uv_map_render_named_scene: the UV Map node naming the render map (second) meets the rule."""
    _render_and_decide(tmp_path, "uv_map_render_named")


@pytest.mark.slow
def test_the_attribute_node_render_named_matches_cycles(tmp_path: Path) -> None:
    """attribute_render_named_scene: a GEOMETRY Attribute naming the render map meets the rule."""
    _render_and_decide(tmp_path, "attribute_render_named")


@pytest.mark.slow
def test_the_vertex_color_node_matches_cycles(tmp_path: Path) -> None:
    """vertex_color_scene: the Color Attribute node of the default layer meets the rule."""
    _render_and_decide(tmp_path, "vertex_color")


@pytest.mark.slow
def test_the_vertex_color_node_named_matches_cycles(tmp_path: Path) -> None:
    """vertex_color_named_scene: the Color Attribute node of a named layer meets the rule."""
    _render_and_decide(tmp_path, "vertex_color_named")


@pytest.mark.slow
def test_the_point_float_attribute_matches_cycles(tmp_path: Path) -> None:
    """attribute_point_float_scene: a point float attribute's Fac into Emission meets the rule."""
    _render_and_decide(tmp_path, "attribute_point_float")
