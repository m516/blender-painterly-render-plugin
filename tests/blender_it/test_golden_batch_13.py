"""The golden tests of node batch 13 (V1X-N13): White Noise and Voronoi.

Each test renders one of the seven committed scenes of ``golden_batch_13_scenes.py``, registered in
``golden_scenes.GOLDEN_SCENES`` under its scene name, with B9's ``render_golden.py``, and decides it
with B9's ``golden_rule``. The Noise scenes and the scaled Voronoi Distance miss the band, so they
have no golden test; they are recorded in the commit's "Golden gaps" table (Opus ruling 2, EXP-016).
It skips exactly as ``test_golden.py`` does (``BLENDER`` unset, or no zip
from ``make extension``). Nothing here is a tolerance: the band is ``golden_rule.BAND``.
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
# [0, DOMAIN_MAX]. DOMAIN_MAX = 127/128 = 0.9921875 is a dyadic rational, so exact in float32.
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
def test_the_white_noise_node_matches_cycles(tmp_path: Path) -> None:
    """The White Noise Texture at its default (3D) meets the rule."""
    _render_and_decide(tmp_path, "white_noise")


@pytest.mark.slow
def test_the_white_noise_4d_dimensions_match_cycles(tmp_path: Path) -> None:
    """The White Noise Texture in 4D (W at its default 0) meets the rule."""
    _render_and_decide(tmp_path, "white_noise_4d")


@pytest.mark.slow
def test_the_voronoi_node_matches_cycles(tmp_path: Path) -> None:
    """The Voronoi Texture at its defaults (F1, Euclidean, not normalised) meets the rule."""
    _render_and_decide(tmp_path, "voronoi")


@pytest.mark.slow
def test_the_manhattan_voronoi_matches_cycles(tmp_path: Path) -> None:
    """The Voronoi Texture with the Manhattan metric meets the rule."""
    _render_and_decide(tmp_path, "voronoi_manhattan")


@pytest.mark.slow
def test_the_smooth_f1_voronoi_matches_cycles(tmp_path: Path) -> None:
    """The Voronoi Texture's Smooth F1 feature meets the rule."""
    _render_and_decide(tmp_path, "voronoi_smooth_f1")


@pytest.mark.slow
def test_the_voronoi_1d_dimensions_match_cycles(tmp_path: Path) -> None:
    """The Voronoi Texture in 1D, fed from Generated's x through W, meets the rule."""
    _render_and_decide(tmp_path, "voronoi_1d")


@pytest.mark.slow
def test_the_normalized_voronoi_matches_cycles(tmp_path: Path) -> None:
    """The Voronoi Texture with normalize on meets the rule."""
    _render_and_decide(tmp_path, "voronoi_normalized")
