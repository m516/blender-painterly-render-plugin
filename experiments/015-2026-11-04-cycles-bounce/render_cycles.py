# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render one .blend with Cycles, one render per seed.

This is the README Method's "Cycles" and "Masks" step. Run it as:

    blender -b --factory-startup --disable-autoexec --python render_cycles.py -- \\
        --blend <file.blend> --out-dir <dir> --seeds 1,2,... --samples N \\
        --filter-width W --max-bounces B [--clamp C] [--filter-type T]

For each seed writes <dir>/seed-NN.exr (the Render Result, float32 RGBA, as Blender saves it) and
<dir>/seed-NN.npy (the same pixels, float32 (H, W, 4), in Blender's bottom-row-first order), plus
seed-NN.json with the settings read back from the scene. A render whose .npy exists is skipped, so
a run can resume. The .blend is opened read-only and never saved. Defaults are the Method's values.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--samples", type=int, default=cfg.CYCLES_SAMPLES)
    parser.add_argument("--filter-width", type=float, default=cfg.CYCLES_FILTER_WIDTH)
    parser.add_argument("--max-bounces", type=int, default=cfg.CYCLES_MAX_BOUNCES)
    parser.add_argument("--clamp", type=float, default=cfg.CYCLES_CLAMP)
    parser.add_argument("--filter-type", type=str, default=cfg.CYCLES_FILTER_TYPE)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def configure(scene, args: argparse.Namespace) -> None:
    scene.render.engine = "CYCLES"
    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    c = scene.cycles
    c.device = "CPU"
    c.samples = args.samples
    c.use_adaptive_sampling = False
    c.use_denoising = False
    c.use_animated_seed = False
    c.pixel_filter_type = args.filter_type
    c.filter_width = args.filter_width
    c.max_bounces = args.max_bounces
    c.diffuse_bounces = args.max_bounces
    c.glossy_bounces = args.max_bounces
    c.transmission_bounces = args.max_bounces
    c.volume_bounces = args.max_bounces
    c.transparent_max_bounces = args.max_bounces
    c.sample_clamp_direct = args.clamp
    c.sample_clamp_indirect = args.clamp


def settings_of(scene) -> dict:
    c = scene.cycles
    return {
        "engine": scene.render.engine,
        "device": c.device,
        "samples": int(c.samples),
        "seed": int(c.seed),
        "use_adaptive_sampling": bool(c.use_adaptive_sampling),
        "use_denoising": bool(c.use_denoising),
        "pixel_filter_type": c.pixel_filter_type,
        "filter_width": float(c.filter_width),
        "max_bounces": int(c.max_bounces),
        "diffuse_bounces": int(c.diffuse_bounces),
        "glossy_bounces": int(c.glossy_bounces),
        "transmission_bounces": int(c.transmission_bounces),
        "volume_bounces": int(c.volume_bounces),
        "transparent_max_bounces": int(c.transparent_max_bounces),
        "sample_clamp_direct": float(c.sample_clamp_direct),
        "sample_clamp_indirect": float(c.sample_clamp_indirect),
        "view_transform": scene.view_settings.view_transform,
        "look": scene.view_settings.look,
        "exposure": float(scene.view_settings.exposure),
        "gamma": float(scene.view_settings.gamma),
        "film_transparent": bool(scene.render.film_transparent),
        "world": None if scene.world is None else scene.world.name,
        "shape": [cfg.RESOLUTION, cfg.RESOLUTION],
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
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    configure(scene, args)
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        scene.cycles.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        pixels = read_render_result(stem.with_suffix(".exr"), scene)
        np.save(stem.with_suffix(".npy"), pixels)
        meta = settings_of(scene)
        meta.update({"blend": str(args.blend.name), "render_seconds": elapsed})
        stem.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"render_cycles: {args.blend.name} seed {seed}: {elapsed:.1f} s", flush=True)


main()
