# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render one .blend through the installed Painterly prototype, one render per seed.

This is the README Method's "Painterly" step. Run it as:

    PAINTERLY_PROTO=... PAINTERLY_PROTO_U1=... BLENDER_USER_RESOURCES=<profile> \\
    blender -b --factory-startup --disable-autoexec --python render_painterly.py -- \\
        --blend <rebuilt.blend> --out-dir <dir> --seeds 1,2,... --passes N \\
        [--threads T] [--chain row]

The variant is chosen by the environment (exp_config.VARIANTS). The prototype reads it once per
process, so one process renders one variant. For each seed this writes <dir>/seed-NN.exr (float32
Combined pass, as Blender saves it), <dir>/seed-NN.npy (float32 (H, W, 4), bottom-row-first) and
seed-NN.json with the settings and the environment. A render whose .npy exists is skipped. The
.blend is opened read-only and never saved.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import addon_utils
import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

EXTENSION = "bl_ext.user_default.painterly"
ENGINE = "PAINTERLY"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--passes", type=int, required=True)
    parser.add_argument("--threads", type=int, default=cfg.PAINTERLY_THREADS)
    parser.add_argument("--chain", type=str, default=cfg.PAINTERLY_CHAIN)
    parser.add_argument("--bounce", type=str, default="cycles")
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def enable_extension() -> None:
    module = addon_utils.enable(EXTENSION, default_set=True)
    if module is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")


def configure(scene, args: argparse.Namespace) -> None:
    scene.render.engine = ENGINE
    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    s = scene.painterly
    s.units = cfg.PAINTERLY_UNITS
    s.chain = args.chain
    s.bounce = args.bounce
    s.passes = args.passes
    s.max_depth = int(os.environ.get("PP_MAXDEPTH", cfg.PAINTERLY_MAX_DEPTH))
    s.spiral_frame = cfg.PAINTERLY_SPIRAL_FRAME
    s.seed_per_frame = False
    s.threads = args.threads


def settings_of(scene) -> dict:
    s = scene.painterly
    return {
        "engine": scene.render.engine,
        "units": s.units,
        "chain": s.chain,
        "passes": int(s.passes),
        "seed": int(s.seed),
        "seed_per_frame": bool(s.seed_per_frame),
        "max_depth": int(s.max_depth),
        "spiral_frame": s.spiral_frame,
        "threads": int(s.threads),
        "emission_gain": float(s.emission_gain),
        "view_transform": scene.view_settings.view_transform,
        "shape": [cfg.RESOLUTION, cfg.RESOLUTION],
        "environment": {
            name: os.environ.get(name) for name in os.environ if name.startswith("PP_")
        },
    }


def read_render_result(exr_path: Path, scene) -> np.ndarray:
    """Save the Render Result as float32 EXR (kept under out/) and read its pixels back."""
    bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
    image = bpy.data.images.load(str(exr_path))
    try:
        if tuple(image.size) != (cfg.RESOLUTION, cfg.RESOLUTION):
            raise RuntimeError(f"render is {tuple(image.size)}, not {cfg.RESOLUTION} square")
        flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
        image.pixels.foreach_get(flat)
        return flat.reshape(image.size[1], image.size[0], image.channels)
    finally:
        bpy.data.images.remove(image)


def main() -> None:
    args = parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    enable_extension()
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    enable_extension()
    scene = bpy.context.scene
    configure(scene, args)
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        scene.painterly.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        pixels = read_render_result(stem.with_suffix(".exr"), scene)
        np.save(stem.with_suffix(".npy"), pixels)
        meta = settings_of(scene)
        meta.update({"blend": args.blend.name, "render_seconds": elapsed})
        stem.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"render_painterly: {args.out_dir.name} seed {seed}: {elapsed:.1f} s", flush=True)


main()
