# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cycles renders of experiment 020 (run.sh step 2).

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python render_cycles.py
    -- \
        <scenes_dir> <out_dir> [scene ...]

Writes <out_dir>/cycles/<scene>-seed-<k>.npy, an (H, W, 4) float32 array in Blender's
bottom-row-first order,
read back from the float32 EXR of the Render Result, and a .json with the settings used.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402


def read_render_result(exr: Path, scene) -> np.ndarray:
    bpy.data.images["Render Result"].save_render(str(exr), scene=scene)
    image = bpy.data.images.load(str(exr))
    try:
        if tuple(image.size) != (cfg.RESOLUTION, cfg.RESOLUTION):
            raise RuntimeError(f"render is {tuple(image.size)}, not {cfg.RESOLUTION} square")
        flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
        image.pixels.foreach_get(flat)
        return flat.reshape(image.size[1], image.size[0], image.channels)
    finally:
        bpy.data.images.remove(image)
        exr.unlink()


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    scenes_dir, out_dir = Path(argv[0]), Path(argv[1])
    names = argv[2:] or cfg.scene_names()
    cycles_dir = out_dir / "cycles"
    cycles_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"), load_ui=False)
        scene = bpy.context.scene
        scene.render.engine = "CYCLES"
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "32"
        scene.render.image_settings.color_mode = "RGBA"
        scene.cycles.device = "CPU"
        scene.cycles.samples = cfg.CYCLES_SAMPLES
        scene.cycles.use_denoising = False
        scene.cycles.pixel_filter_type = cfg.CYCLES_FILTER
        scene.cycles.filter_width = cfg.CYCLES_FILTER_WIDTH
        scene.cycles.sample_clamp_direct = 0.0
        scene.cycles.sample_clamp_indirect = 0.0
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
        for seed in cfg.SEEDS:
            scene.cycles.seed = seed
            bpy.ops.render.render()
            pixels = read_render_result(cycles_dir / f"{name}-seed-{seed}.exr", scene)
            np.save(cycles_dir / f"{name}-seed-{seed}.npy", pixels)
            meta = {
                "engine": "CYCLES",
                "scene": name,
                "seed": seed,
                "samples": scene.cycles.samples,
                "pixel_filter_type": scene.cycles.pixel_filter_type,
                "filter_width": scene.cycles.filter_width,
                "clamp_direct": scene.cycles.sample_clamp_direct,
                "clamp_indirect": scene.cycles.sample_clamp_indirect,
                "view_transform": scene.view_settings.view_transform,
                "exposure": scene.view_settings.exposure,
                "shape": list(pixels.shape),
            }
            (cycles_dir / f"{name}-seed-{seed}.json").write_text(
                json.dumps(meta, indent=2) + "\n", encoding="utf-8"
            )
            print(f"render_cycles: {name} seed {seed}")


main()
