"""The golden tests of node batch 15 (N15): Geometry and Environment Texture, in both engines.

Each test renders one scene of ``golden_batch_15_scenes.py``, registered in
``golden_scenes.GOLDEN_SCENES`` under its name, with B9's ``render_golden.py``, and decides it with
B9's ``golden_rule``. It skips exactly as ``test_golden.py`` does (``BLENDER`` unset, or no zip from
``make extension``). Nothing here is a tolerance: the band is ``golden_rule.BAND``.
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
# [0, DOMAIN_MAX]. DOMAIN_MAX = 127/128 = 0.9921875 is the stricter of B9's two bounds (see
# test_golden_batch_10.py). It is a dyadic rational, so exact in float32.
DOMAIN_MAX = 0.9921875
# The environment image's name in the snapshot (golden_batch_15_scenes.ENV_IMAGE).
ENV_IMAGE = "golden_environment"
# The constants of golden_batch_15_scenes.py that give each committed scene's radiance bound. That
# module needs bpy, so the bounds are derived here from the same values (as test_golden_batch_10.py
# does); each is a dyadic rational, so exact in float64.
UNIT_FACTOR = 0.25
POSITION_FACTOR = 0.125
SIGNED_OFFSET = 0.5
# The sphere's radius and the plane's largest location coordinate, in world units (the sphere
# bound |p_i| <= 0.7 + 1.5 = 2.2 of golden_batch_15_scenes.py).
SPHERE_RADIUS = 1.5
LOCATION_MAX_ABS = 0.7
POSITION_BOUND = LOCATION_MAX_ABS + SPHERE_RADIUS
# The environment image's largest texel (golden_batch_15_scenes.ENV_MAX).
ENV_MAX = 0.5


def radiance_bound(scene: str) -> float:
    """The largest radiance of a committed scene, derived from the constants above.

    Position: POSITION_BOUND * POSITION_FACTOR + SIGNED_OFFSET. A unit vector (Incoming):
    UNIT_FACTOR + SIGNED_OFFSET. An environment texel: ENV_MAX.
    """
    unit_bound = UNIT_FACTOR + SIGNED_OFFSET
    bounds = {
        "geometry_position": POSITION_BOUND * POSITION_FACTOR + SIGNED_OFFSET,
        "geometry_incoming": unit_bound,
        "environment_texture_equirectangular": ENV_MAX,
        "environment_texture_mirror_ball": ENV_MAX,
    }
    return bounds[scene]


# The environment scenes, whose image must survive the reopen; the geometry scenes have no image.
ENVIRONMENT_SCENES = frozenset(
    {"environment_texture_equirectangular", "environment_texture_mirror_ball"}
)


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


def _check_reopen(golden: dict, scene: str) -> None:
    """The images after the reopen are the images before the save, bit for bit (N10 rulings).

    The geometry scenes own no image; the environment scenes own exactly one, ENV_IMAGE.
    """
    before = golden["images_before_save"]
    after = golden["images_after_reopen"]
    expected = [ENV_IMAGE] if scene in ENVIRONMENT_SCENES else []
    assert sorted(before) == sorted(after) == expected, (
        f"{scene!r}: images before {sorted(before)}, after {sorted(after)}"
    )
    for name in expected:
        assert before[name]["colorspace"] == after[name]["colorspace"], name
        assert after[name]["is_float"] is True, name
        set_values = np.array(before[name]["pixels"], dtype=np.float32)
        reopened = np.array(after[name]["pixels"], dtype=np.float32)
        assert np.array_equal(set_values.view(np.uint32), reopened.view(np.uint32)), (
            f"{name}: the reopened pixels differ from the pixels set"
        )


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
        [
            str(blender),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(RENDER_GOLDEN),
            "--",
            scene,
            str(out_dir),
        ],
        env,
        "render_golden.py",
    )

    golden = json.loads((out_dir / "golden.json").read_text(encoding="utf-8"))
    cycles = np.load(out_dir / "cycles.npy")
    painterly = np.load(out_dir / "painterly.npy")

    size = golden["size"]
    assert size == _golden_size()
    assert golden["scene"] == scene

    # The premises of the scene: the two engines, and the smallest filter width.
    assert golden["cycles_engine"] == "CYCLES"
    assert golden["painterly_engine"] == "PAINTERLY"
    assert golden["cycles_filter_width"] == golden["cycles_filter_width_hard_min"]
    # An opaque surface that covers the image: alpha is 1 everywhere, and both sides are RGBA
    # float32.
    assert golden["alpha_values"] == [1.0]
    assert cycles.shape == (size, size, rule.RGBA_CHANNELS)
    assert painterly.shape == (size, size, rule.RGBA_CHANNELS)
    assert cycles.dtype == np.float32
    assert painterly.dtype == np.float32

    # Non-degeneracy: Cycles' render varies in every colour channel.
    distinct = [int(np.unique(cycles[..., channel]).size) for channel in range(COLOUR_CHANNELS)]
    for channel, count in enumerate(distinct):
        assert count > 1, f"{scene!r}: Cycles' render is constant in colour channel {channel}"

    _check_reopen(golden, scene)

    # The domain: the scene's bound, derived in golden_batch_15_scenes, is inside [0, DOMAIN_MAX],
    # and Cycles' radiance stays inside it too.
    radiance_max = float(cycles[..., :COLOUR_CHANNELS].max())
    radiance_min = float(cycles[..., :COLOUR_CHANNELS].min())
    bound = radiance_bound(scene)
    assert bound <= DOMAIN_MAX, f"{scene!r}: its derived bound {bound!r} is outside DOMAIN_MAX"
    assert radiance_min >= 0.0 and radiance_max <= DOMAIN_MAX, (
        f"{scene!r}: Cycles' radiance is [{radiance_min!r}, {radiance_max!r}], outside the domain"
    )

    difference = rule.max_abs_difference(painterly, cycles)
    print(
        f"GOLDEN {scene} max|P-C|={difference!r} band={rule.BAND!r} "
        f"ratio={difference / rule.BAND!r} cycles_max={radiance_max!r} "
        f"cycles_min={radiance_min!r} distinct={distinct} bound={bound!r}"
    )
    assert rule.meets_rule(painterly, cycles), (
        f"the golden scene {scene!r} fails X-golden's rule: max |P - C| = {difference!r} > "
        f"BAND = {rule.BAND!r}"
    )


# The committed Geometry scenes. Normal and Tangent are gap scenes (not committed; see the module
# docstring of golden_batch_15_scenes.py and the commit's "Golden gaps" table); Parametric is export
# only (N15 ruling 3).
GEOMETRY_SCENES = [
    "geometry_position",
    "geometry_incoming",
]
ENVIRONMENT_NAMES = [
    "environment_texture_equirectangular",
    "environment_texture_mirror_ball",
]


@pytest.mark.slow
@pytest.mark.parametrize("scene", GEOMETRY_SCENES)
def test_the_geometry_node_matches_cycles(tmp_path: Path, scene: str) -> None:
    """Each committed Geometry output, on a smooth-shaded sphere, meets the rule (N15 rulings)."""
    _render_and_decide(tmp_path, scene)


@pytest.mark.slow
@pytest.mark.parametrize("scene", ENVIRONMENT_NAMES)
def test_the_environment_texture_node_matches_cycles(tmp_path: Path, scene: str) -> None:
    """Each Environment Texture projection (UV-free, Generated into Vector) meets the rule."""
    _render_and_decide(tmp_path, scene)
