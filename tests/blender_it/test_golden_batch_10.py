"""The golden test of node batch 10 (N10): the Image Texture scene, rendered by both engines.

The test renders the scene of ``golden_batch_10_scenes.py``, registered in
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
# Blender's log at info level, so render_golden.py can check from Cycles' log that the reference ran
# Cycles' SSE4.2 kernel (render_golden.CYCLES_LOG_ARGS; experiment 016).
CYCLES_LOG_ARGS = ("--log", "*", "--log-level", "info")
# `make extension` writes the zip path here (tools/build_extension.py).
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"
# The colour channels R, G and B; alpha is checked separately (golden_rule.RGBA_CHANNELS).
COLOUR_CHANNELS = 3
# The domain of B9's band (B9 rulings, "The band's domain"): Cycles' radiance stays in
# [0, DOMAIN_MAX]. DOMAIN_MAX = 127/128 = 0.9921875 is the stricter of B9's two bounds (B9's own
# scene may reach 0.9921875596046448, the float32 maximum). It is a dyadic rational, so exact in
# float32. Experiment 012's reference ramp reaches 0.0038909316, which is 0.9921875 / 255: the
# ramp's maximum output is the bound divided by the byte maximum below.
DOMAIN_MAX = 0.9921875
# The byte maximum: a byte b is b / BYTE_MAX (util/color.h:19-21, byte_to_float's b * (1 / 255);
# util/color.h:10-16, float_to_byte's 255 * val). A definition, not a tuned value.
BYTE_MAX = 255
# The sRGB transfer function, the decode of a scene_linear_srgb texel (util/color.h:63-68, the
# scalar color_srgb_to_linear). The linear segment's limit, its divisor, the offset of the power
# segment, its divisor and its exponent are the sRGB definition's constants (IEC 61966-2-1).
SRGB_LINEAR_LIMIT = 0.04045
SRGB_LINEAR_DIVISOR = 12.92
SRGB_OFFSET = 0.055
SRGB_GAMMA_DIVISOR = 1.055
SRGB_EXPONENT = 2.4
# The two images of golden_batch_10_scenes.py, by their names (the snapshot's keys).
FLOAT_IMAGE = "golden_float"
BYTE_IMAGE = "golden_byte"
# The image side and the float grid of the float image: texel (row, column) is (column + 1) / 8 in
# every colour channel (golden_batch_10_scenes.FLOAT_VALUE_STEP = 1/8, a dyadic rational).
IMAGE_SIZE = 4
RGBA_CHANNELS = 4
FLOAT_STEP = 0.125
# The byte image's bytes: R = 32 * (column + 1), G = 32 * (row + 1), B = 32 * (4 - column),
# alpha 255 (golden_batch_10_scenes.byte_texel, BYTE_STEP = 32); 255 is BYTE_MAX below.
BYTE_STEP = 32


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


def _expected_snapshot_arrays() -> dict[str, np.ndarray]:
    """The pixels each image was set to: float32 RGBA of shape (row, column, 4), bottom row first.

    The float image is the grid of FLOAT_STEP; the byte image is its bytes over 255 (Blender's byte
    value of a pixel is round(255 * p), and bytes over 255 are the float32 values set).
    """
    floats = np.zeros((IMAGE_SIZE, IMAGE_SIZE, RGBA_CHANNELS), dtype=np.float32)
    byte_values = np.zeros((IMAGE_SIZE, IMAGE_SIZE, RGBA_CHANNELS), dtype=np.float32)
    for row in range(IMAGE_SIZE):
        for column in range(IMAGE_SIZE):
            floats[row, column, :3] = (column + 1) * FLOAT_STEP
            floats[row, column, 3] = 1.0
            red = (column + 1) * BYTE_STEP
            green = (row + 1) * BYTE_STEP
            blue = (IMAGE_SIZE - column) * BYTE_STEP
            # Blender's byte-to-float of a byte is byte * (1/255) in float32 (measured: the value
            # read back is this product, not the float32 quotient).
            scale = np.float32(1) / np.float32(BYTE_MAX)
            byte_values[row, column] = (
                np.array([red, green, blue, BYTE_MAX], dtype=np.float32) * scale
            )
    return {FLOAT_IMAGE: floats, BYTE_IMAGE: byte_values}


def _check_reopen(golden: dict, scene: str) -> None:
    """The images after the reopen are the images set before the save, bit for bit, and are the set
    values. A reopen that converts an image fails here, before any render is compared (N10 rulings,
    after the second run)."""
    before = golden["images_before_save"]
    after = golden["images_after_reopen"]
    name = FLOAT_IMAGE if scene == "image_texture_float" else BYTE_IMAGE
    reference = _expected_snapshot_arrays()[name]
    assert list(before) == list(after) == [name], (
        f"images before {sorted(before)}, after {sorted(after)}"
    )
    assert before[name]["colorspace"] == after[name]["colorspace"], name
    assert before[name]["is_float"] == after[name]["is_float"], name
    assert after[name]["size"] == [IMAGE_SIZE, IMAGE_SIZE], name
    set_values = np.array(before[name]["pixels"], dtype=np.float32).reshape(reference.shape)
    reopened = np.array(after[name]["pixels"], dtype=np.float32).reshape(reference.shape)
    assert np.array_equal(set_values.view(np.uint32), reopened.view(np.uint32)), (
        f"{name}: the reopened pixels differ from the pixels set"
    )
    assert np.array_equal(set_values.view(np.uint32), reference.view(np.uint32)), (
        f"{name}: the pixels set differ from the values the test expects"
    )


def _srgb_to_linear(value: float) -> float:
    """The sRGB transfer function (util/color.h:63-68), in float64: the bound of a byte texel."""
    if value <= SRGB_LINEAR_LIMIT:
        return value / SRGB_LINEAR_DIVISOR
    return ((value + SRGB_OFFSET) / SRGB_GAMMA_DIVISOR) ** SRGB_EXPONENT


def _radiance_bound(scene: str) -> float:
    """The largest radiance a texel of ``scene``'s image can give, derived from its values.

    An Image Texture's Linear interpolation is a convex combination of texels, so Cycles' radiance
    is at most the largest decoded texel: the float image's largest texel is 4 * FLOAT_STEP (exact),
    the byte image's is the sRGB decode of its largest byte over BYTE_MAX.
    """
    if scene == "image_texture_float":
        return IMAGE_SIZE * FLOAT_STEP
    largest_byte = IMAGE_SIZE * BYTE_STEP
    return _srgb_to_linear(largest_byte / BYTE_MAX)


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
            *CYCLES_LOG_ARGS,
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
    # The reference ran with Cycles' SSE4.2 kernel (experiment 016's decision; render_golden.py
    # also checked Cycles' log line).
    assert golden["cycles_debug_use_cpu_avx2"] is False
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

    # Non-degeneracy: Cycles' render varies in every colour channel, so a constant pair cannot pass
    # (N1's rule, test_golden_batch_01.py).
    for channel in range(COLOUR_CHANNELS):
        distinct = np.unique(cycles[..., channel]).size
        assert distinct > 1, f"{scene!r}: Cycles' render is constant in colour channel {channel}"

    # The reopen: the images survive the save and the reopen unchanged (before the rule).
    _check_reopen(golden, scene)

    # The domain: the band decides only a scene whose Cycles radiance stays in [0, DOMAIN_MAX], and
    # the scene's own bound (its largest texel, derived above) is inside it.
    radiance_max = float(cycles[..., :COLOUR_CHANNELS].max())
    # The bound is derived from the image's values in float64. Cycles' byte decode is float32 (a few
    # ulps above it, measured), so the bound is checked against the domain, not against the render.
    bound = _radiance_bound(scene)
    assert bound <= DOMAIN_MAX, f"{scene!r}: its derived bound {bound!r} is outside DOMAIN_MAX"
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
@pytest.mark.parametrize("scene", ["image_texture_float", "image_texture_byte"])
def test_the_image_texture_node_matches_cycles(tmp_path: Path, scene: str) -> None:
    """Each Image Texture golden scene (UV into a packed image) meets the rule (N10 rulings)."""
    _render_and_decide(tmp_path, scene)
