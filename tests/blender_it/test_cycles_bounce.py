# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the Cycles-consistent bounce (V1X-BOUNCE, SPEC §4, ``bounce = cycles``).

The scene and the decision are those of experiment 015
(``experiments/015-2026-11-04-cycles-bounce``): its Cornell box rebuilt by its ``make_scene.py``,
its eight keys and eroded masks, and its Cycles settings (``exp_config``), except the pixel
footprint, which is the matched one of SPEC §7 (experiment 021; see below). The test renders the
core with ``bounce = cycles`` (no prototype environment variable) and compares its ensemble of
per-key means with an ensemble of Cycles renders by
``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01, Holm-corrected over the keys.

Two claims are tested, and both can fail:

- no key is rejected for ``bounce = cycles`` (the mode is Cycles-consistent on this scene);
- at least one key is rejected for ``bounce = smallpaint`` (the test has the power to see the
  bias that the knob exists to remove, so a pass for ``cycles`` is not a pass of a test that
  cannot fail).

The ensembles are ``ENSEMBLE_SIZE`` renders on each side (seeds 1 to 8), as the card asks. The
minimum attainable p-value of that size is the power guard of ``compare_ensembles``: the call
checks it itself, so an underpowered design raises instead of passing.

It is slow (several renders of 500 x 500 at 256 passes, and Cycles at 512 samples), so it is
marked ``slow``. It skips exactly as the golden tests do (``BLENDER`` unset, or no zip from
``make extension``). Run it alone with ``pytest -m slow tests/blender_it/test_cycles_bounce.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = REPO_ROOT / "experiments" / "015-2026-11-04-cycles-bounce"
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"

# The extension's module name once `extension install-file -r user_default` installed it.
EXTENSION_MODULE = "bl_ext.user_default.painterly"
ENGINE_ID = "PAINTERLY"
# The Painterly integrator's enum socket that selects the bounce (SPEC §8, the "bounce" knob).
BOUNCE_CYCLES = "cycles"
BOUNCE_SMALLPAINT = "smallpaint"
# The family-wise level of the decision (experiment 015 Method: alpha = 0.01, Holm over the keys).
ALPHA = 0.01
# Renders per ensemble, on each side. The card's n = m = 8 (seeds 1 to 8 of each renderer).
ENSEMBLE_SIZE = 8
# The seed of the mask render (experiment 015's exp_config.MASK_SEED; one render is enough).
MASK_LABEL_SEED = 1
# Painterly's exposure and output are the experiment's (cfg.PAINTERLY_*). The four
# integrator knobs the experiment does not set keep their defaults.

# The embedded Blender script that renders Painterly with the knobs of experiment 015 (its
# render_painterly.py), plus the bounce knob and the jitter (the matched footprint), which that
# script does not set. It is written into
# the test's tmp directory and run by the same Blender as the experiment's scripts.
PAINTERLY_RENDER_SCRIPT = '''\
"""Render one .blend through the installed Painterly extension, one render per seed (embedded)."""

import argparse
import sys
import time
from pathlib import Path

import addon_utils
import bpy
import numpy as np

EXTENSION = "bl_ext.user_default.painterly"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--passes", type=int, required=True)
    parser.add_argument("--threads", type=int, required=True)
    parser.add_argument("--chain", type=str, required=True)
    parser.add_argument("--max-depth", type=int, required=True)
    parser.add_argument("--spiral-frame", type=str, required=True)
    parser.add_argument("--units", type=str, required=True)
    parser.add_argument("--bounce", type=str, required=True)
    parser.add_argument("--jitter", type=float, required=True)
    parser.add_argument("--resolution", type=int, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def main():
    args = parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    module = addon_utils.enable(EXTENSION, default_set=True)
    if module is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    scene.render.engine = "PAINTERLY"
    scene.render.resolution_x = args.resolution
    scene.render.resolution_y = args.resolution
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    s = scene.painterly
    s.units = args.units
    s.chain = args.chain
    s.passes = args.passes
    s.max_depth = args.max_depth
    s.spiral_frame = args.spiral_frame
    s.seed_per_frame = False
    s.threads = args.threads
    s.bounce = args.bounce
    s.jitter = args.jitter
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        s.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        exr_path = stem.with_suffix(".exr")
        bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
        image = bpy.data.images.load(str(exr_path))
        try:
            if tuple(image.size) != (args.resolution, args.resolution):
                raise RuntimeError(f"render is {tuple(image.size)}, not square {args.resolution}")
            flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
            image.pixels.foreach_get(flat)
            pixels = flat.reshape(image.size[1], image.size[0], image.channels)
        finally:
            bpy.data.images.remove(image)
        np.save(stem.with_suffix(".npy"), pixels)
        print(f"render_painterly_bounce: {args.bounce} seed {seed}: {elapsed:.1f} s", flush=True)


main()
'''


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as the golden tests do."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The experiment's pre-registered constants (resolution, Cycles, the masks, the keys, Painterly).
cfg = _load_by_path("exp_config", EXPERIMENT / "exp_config.py")
# The matched pixel footprint of every statistical comparison (SPEC §7, experiment 021), as in
# test_cycles_select.py: Painterly's jitter is 0.5/F (the whole pixel), and Cycles' pixel filter is
# a box of width 1 px. render_cycles.py takes the filter as arguments, so the test passes these to
# the experiment's script; the experiment's own defaults (Gaussian 1.5) are not changed, and the
# mask render keeps them.
PAINTERLY_JITTER = 0.5 / cfg.RESOLUTION
CYCLES_FILTER_TYPE = "BOX"
CYCLES_FILTER_WIDTH = 1.0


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
        pytest.skip(f"{ZIP_PATH_FILE.name} names {zip_path}, which does not exist")
    return zip_path


def _run(cmd: list[str], env: dict[str, str], what: str) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
        )
    return proc


def _erode(mask):
    """One iteration of binary erosion with the 4-neighbour cross (experiment 015's erode)."""
    import jax.numpy as jnp

    p = jnp.pad(mask, 1, constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _masks(labels_dir: Path) -> dict:
    """The eroded mask of each label of experiment 015 (its build_masks, without the counts)."""
    import jax.numpy as jnp

    labels = np.round(np.load(labels_dir / f"seed-{MASK_LABEL_SEED:02d}.npy")[..., 0])
    lab = jnp.asarray(labels.astype(np.int64))
    masks = {}
    for name, value in cfg.LABELS.items():
        eroded = lab == value
        for _ in range(cfg.MASK_ERODE_ITERATIONS):
            eroded = _erode(eroded)
        masks[name] = eroded
    return masks


def _keys_of(directory: Path, masks: dict) -> list[dict[str, float]]:
    """The eight keys of every render in ``directory`` (experiment 015's key_values)."""
    import jax.numpy as jnp

    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = jnp.asarray(np.load(path)[..., :3], dtype=jnp.float64)
        values = {}
        for key, (label, channel) in cfg.KEYS.items():
            mask = masks[label]
            values[key] = float(jnp.sum(rgb[..., channel] * mask) / jnp.sum(mask))
        keys.append(values)
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _seeds(count: int) -> str:
    return ",".join(str(seed) for seed in range(1, count + 1))


@pytest.mark.slow
def test_cycles_bounce_matches_cycles_and_smallpaint_does_not(tmp_path: Path) -> None:
    """``bounce = cycles`` is Cycles-consistent on the eight keys; ``smallpaint`` is rejected."""
    blender = _require_blender()
    zip_path = _require_zip()
    env = dict(os.environ)
    # One isolated Blender profile for this test, so the install touches no user directory.
    user_resources = tmp_path / "blender-user"
    user_resources.mkdir()
    env["BLENDER_USER_RESOURCES"] = str(user_resources)
    base = [
        str(blender),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
    ]

    _run(
        base
        + [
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

    # The scene of experiment 015: its make_scene.py rebuilds the rendered and the label files.
    scenes = tmp_path / "scenes"
    _run(
        base
        + [
            "--python",
            str(EXPERIMENT / "make_scene.py"),
            "--",
            str(EXPERIMENT / "scene.json"),
            str(scenes),
        ],
        env,
        "make_scene.py",
    )
    rebuilt = scenes / "rebuilt.blend"
    labels_blend = scenes / "labels.blend"

    # The masks: one render of the label scene, one sample, no bounces (experiment 015's Masks).
    labels_dir = tmp_path / "labels"
    _run(
        base
        + [
            "--python",
            str(EXPERIMENT / "render_cycles.py"),
            "--",
            "--blend",
            str(labels_blend),
            "--out-dir",
            str(labels_dir),
            "--seeds",
            str(MASK_LABEL_SEED),
            "--samples",
            str(cfg.MASK_SAMPLES),
            "--filter-width",
            str(cfg.MASK_FILTER_WIDTH),
            "--max-bounces",
            str(cfg.MASK_MAX_BOUNCES),
        ],
        env,
        "label render",
    )
    masks = _masks(labels_dir)

    # The Cycles ensemble: the experiment's settings (cfg.CYCLES_*), one seed per render.
    cycles_dir = tmp_path / "cycles"
    started = time.perf_counter()
    _run(
        base
        + [
            "--python",
            str(EXPERIMENT / "render_cycles.py"),
            "--",
            "--blend",
            str(rebuilt),
            "--out-dir",
            str(cycles_dir),
            "--seeds",
            _seeds(ENSEMBLE_SIZE),
            "--filter-width",
            str(CYCLES_FILTER_WIDTH),
            "--filter-type",
            CYCLES_FILTER_TYPE,
        ],
        env,
        "Cycles renders",
    )
    cycles_seconds = time.perf_counter() - started
    cycles_keys = _keys_of(cycles_dir, masks)

    # The two Painterly ensembles: bounce = cycles (the knob under test), and bounce = smallpaint
    # (the power check). Both at the experiment's passes, threads and chain.
    painterly_keys: dict[str, list[dict[str, float]]] = {}
    painterly_seconds: dict[str, float] = {}
    script = tmp_path / "render_painterly_bounce.py"
    script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    for bounce in (BOUNCE_CYCLES, BOUNCE_SMALLPAINT):
        out_dir = tmp_path / f"painterly-{bounce}"
        started = time.perf_counter()
        _run(
            base
            + [
                "--python",
                str(script),
                "--",
                "--blend",
                str(rebuilt),
                "--out-dir",
                str(out_dir),
                "--seeds",
                _seeds(ENSEMBLE_SIZE),
                "--passes",
                str(cfg.PASSES_MAIN),
                "--threads",
                str(cfg.PAINTERLY_THREADS),
                "--chain",
                cfg.PAINTERLY_CHAIN,
                "--max-depth",
                str(cfg.PAINTERLY_MAX_DEPTH),
                "--spiral-frame",
                cfg.PAINTERLY_SPIRAL_FRAME,
                "--units",
                cfg.PAINTERLY_UNITS,
                "--bounce",
                bounce,
                "--jitter",
                repr(PAINTERLY_JITTER),
                "--resolution",
                str(cfg.RESOLUTION),
            ],
            env,
            f"Painterly renders ({bounce})",
        )
        painterly_seconds[bounce] = time.perf_counter() - started
        painterly_keys[bounce] = _keys_of(out_dir, masks)

    # The decisions: compare_ensembles at alpha 0.01, Holm over the eight keys (experiment 015).
    keys = list(cfg.KEYS)
    cycles_bounce = ensemble.compare_ensembles(
        painterly_keys[BOUNCE_CYCLES], cycles_keys, keys, alpha=ALPHA
    )
    smallpaint = ensemble.compare_ensembles(
        painterly_keys[BOUNCE_SMALLPAINT], cycles_keys, keys, alpha=ALPHA
    )
    report = {
        "cycles_seconds": round(cycles_seconds, 1),
        "painterly_seconds": {k: round(v, 1) for k, v in painterly_seconds.items()},
        "min_attainable_p": cycles_bounce.min_attainable_p,
        "pvalues": {
            "cycles": cycles_bounce.pvalues,
            "smallpaint": smallpaint.pvalues,
        },
        "rejected": {
            "cycles": cycles_bounce.rejected,
            "smallpaint": smallpaint.rejected,
        },
    }
    print("test_cycles_bounce:", json.dumps(report, indent=2, sort_keys=True))

    rejected_cycles = [key for key, hit in cycles_bounce.rejected.items() if hit]
    assert not rejected_cycles, (
        f"bounce = cycles differs from Cycles on {rejected_cycles}: {report}"
    )
    rejected_smallpaint = [key for key, hit in smallpaint.rejected.items() if hit]
    assert rejected_smallpaint, f"bounce = smallpaint is not rejected on any key: {report}"
