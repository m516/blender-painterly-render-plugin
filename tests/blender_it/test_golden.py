"""The golden test: one node golden scene, rendered by Cycles and by Painterly, meets the rule (B9).

``make blender-it`` builds the extension zip and then runs this test. The test installs the zip into
an isolated Blender profile, runs ``render_golden.py`` on ``texcoord_generated`` (Cycles first, then
Painterly through the installed extension), and decides the scene with ``golden_rule``::

    max |P - C| <= BAND   over every pixel and colour channel

It is slow (it renders twice inside Blender), and it skips exactly as ``test_extension_it.py`` does:
when ``BLENDER`` is unset or names no file, or when ``build/extension/zip_path.txt`` names no zip.
Nothing here is a tolerance: ``BAND`` is the committed measurement in ``golden_rule.py``.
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

# The golden scene this test renders. Its image side comes from golden.json, which render_golden.py
# writes from golden_scenes.SIZE, and is cross-checked against the committed measurement's size_px.
SCENE = "texcoord_generated"
# The colour channels R, G and B; alpha is checked separately (golden_rule.RGBA_CHANNELS).
COLOUR_CHANNELS = 3


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as test_extension_it.py does, without the package."""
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


@pytest.mark.slow
def test_texcoord_generated_meets_the_rule(tmp_path: Path) -> None:
    """Install the zip, render the golden scene in both engines, and decide it with the rule."""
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
            SCENE,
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

    # The image side is the one golden.json records. The committed measurement describes the same
    # scene, so its size_px must agree with it.
    size = golden["size"]
    lever_set_path = next((REPO_ROOT / "experiments").glob("*-golden/lever_set.json"))
    lever_set = json.loads(lever_set_path.read_text(encoding="utf-8"))
    assert size == lever_set["scene"]["size_px"]

    # The premises of the scene: its two engines, and the smallest filter width. A Blender that
    # widened the minimum fails here, instead of silently widening the filter.
    assert golden["cycles_engine"] == "CYCLES"
    assert golden["painterly_engine"] == "PAINTERLY"
    assert golden["cycles_filter_width"] == golden["cycles_filter_width_hard_min"]
    # An opaque plane that covers the image: alpha is 1 everywhere, and both sides are RGBA float32.
    assert golden["alpha_values"] == [1.0]
    assert cycles.shape == (size, size, rule.RGBA_CHANNELS)
    assert painterly.shape == (size, size, rule.RGBA_CHANNELS)
    assert cycles.dtype == np.float32
    assert painterly.dtype == np.float32

    # Non-degeneracy: Cycles' render varies in every colour channel, so a constant pair (say, zeros
    # against zeros) cannot pass the rule. The experiment's reference_render measures 146, 113 and 2
    # distinct values; the test requires more than one in each channel.
    for channel in range(COLOUR_CHANNELS):
        distinct = np.unique(cycles[..., channel]).size
        assert distinct > 1, f"Cycles' render is constant in colour channel {channel}"

    # The decision: P against Cycles' C, mapped by the rule, with the band of the committed JSON.
    difference = rule.max_abs_difference(painterly, cycles)
    assert rule.meets_rule(painterly, cycles), (
        f"the golden scene {SCENE!r} fails X-golden's rule: max |P - C| = {difference!r} > "
        f"BAND = {rule.BAND!r}"
    )
