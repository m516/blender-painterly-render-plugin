"""The golden tests of node batch 18 (V1X-N18): Fresnel, Layer Weight, Object Info, Camera Data.

Each test renders one of the seven scenes of ``golden_batch_18_scenes.py``, registered in
``golden_scenes.GOLDEN_SCENES`` under its node's name, with B9's ``render_golden.py``, and decides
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
def test_the_fresnel_node_matches_cycles(tmp_path: Path) -> None:
    """Fresnel's Fac on the perspective plane (fresnel_scene) meets the rule."""
    _render_and_decide(tmp_path, "fresnel")


@pytest.mark.slow
def test_the_layer_weight_fresnel_output_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Fresnel output on the perspective plane meets the rule."""
    _render_and_decide(tmp_path, "layer_weight_fresnel")


@pytest.mark.slow
def test_the_layer_weight_facing_output_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Facing on the perspective plane (powf branch, Blend 0.3) meets the rule."""
    _render_and_decide(tmp_path, "layer_weight_facing")


@pytest.mark.slow
def test_the_object_info_location_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Location, through a Mapping's Location input, meets the rule."""
    _render_and_decide(tmp_path, "object_info_location")


@pytest.mark.slow
def test_the_camera_data_view_distance_matches_cycles(tmp_path: Path) -> None:
    """Camera Data's View Distance, scaled by 1/8, meets the rule."""
    _render_and_decide(tmp_path, "camera_view_distance")


@pytest.mark.slow
def test_the_camera_data_view_vector_matches_cycles(tmp_path: Path) -> None:
    """Camera Data's View Vector through a Mapping (view_vector_scene) meets the rule."""
    _render_and_decide(tmp_path, "view_vector")


@pytest.mark.slow
def test_the_camera_data_view_z_depth_matches_cycles(tmp_path: Path) -> None:
    """Camera Data's View Z Depth on the tilted plane (view_z_depth_scene) meets the rule."""
    _render_and_decide(tmp_path, "view_z_depth")


@pytest.mark.slow
def test_the_smooth_sphere_fresnel_matches_cycles(tmp_path: Path) -> None:
    """Fresnel's Fac on the smooth sphere (N varies over the frame, R4 packing) meets the rule."""
    _render_and_decide(tmp_path, "smooth_sphere_fresnel")


@pytest.mark.slow
def test_the_smooth_sphere_layer_weight_fresnel_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Fresnel output on the smooth sphere meets the rule."""
    _render_and_decide(tmp_path, "smooth_sphere_layer_weight_fresnel")


@pytest.mark.slow
def test_the_smooth_sphere_layer_weight_facing_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Facing on the smooth sphere (powf branch, Blend 0.3) meets the rule."""
    _render_and_decide(tmp_path, "smooth_sphere_layer_weight_facing")


@pytest.mark.slow
def test_the_layer_weight_fresnel_back_face_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Fresnel seen from the back of the plane meets the rule."""
    _render_and_decide(tmp_path, "layer_weight_fresnel_back_face")


@pytest.mark.slow
def test_the_layer_weight_facing_back_face_matches_cycles(tmp_path: Path) -> None:
    """Layer Weight's Facing seen from the back of the plane meets the rule."""
    _render_and_decide(tmp_path, "layer_weight_facing_back_face")


@pytest.mark.slow
def test_the_object_info_color_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Color plus the varying term (R10, V1X-OBJINFO) meets the rule."""
    _render_and_decide(tmp_path, "object_info_color")


@pytest.mark.slow
def test_the_object_info_alpha_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Alpha as an Emission Strength (R10) meets the rule."""
    _render_and_decide(tmp_path, "object_info_alpha")


@pytest.mark.slow
def test_the_object_info_index_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Object Index (the object's pass_index, R10) meets the rule."""
    _render_and_decide(tmp_path, "object_info_index")


@pytest.mark.slow
def test_the_object_info_material_index_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Material Index (the material's pass_index, R10) meets the rule."""
    _render_and_decide(tmp_path, "object_info_material_index")


@pytest.mark.slow
def test_the_object_info_random_matches_cycles(tmp_path: Path) -> None:
    """Object Info's Random (Cycles' hash of the object's name, R10) meets the rule."""
    _render_and_decide(tmp_path, "object_info_random")
