# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render every scene of experiment 014 with Cycles, one float32 array per seed (run.sh step 2).

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python render_cycles.py
    -- \
        <scenes_dir> <out_dir>

Writes <out_dir>/<scene>/cycles-seed-<k>.npy, an (H, W, 4) float32 array in Blender's
bottom-row-first order,
and cycles-seed-<k>.json with the settings actually used.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

SCENES = ("s1", *(f"s2_r{r:g}_p{p:g}" for r in cfg.POINT_RADII for p in cfg.POINT_POWERS), "s3")


def read_render_result(out_path: Path, scene) -> np.ndarray:
    """Save the Render Result as float32 EXR and read its pixels back (as run_reference_blend.py
    does).
    """
    exr = out_path.with_suffix(".exr")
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
    timings: dict[str, float] = {}
    for name in SCENES:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"), load_ui=False)
        scene = bpy.context.scene
        assert scene.render.engine == "CYCLES", scene.render.engine
        scene_dir = out_dir / name
        scene_dir.mkdir(parents=True, exist_ok=True)
        for seed in cfg.CYCLES_SEEDS:
            scene.cycles.seed = seed
            start = time.perf_counter()
            bpy.ops.render.render()
            pixels = read_render_result(scene_dir / f"cycles-seed-{seed}", scene)
            timings[f"{name}/seed-{seed}"] = time.perf_counter() - start
            np.save(scene_dir / f"cycles-seed-{seed}.npy", pixels)
            meta = {
                "engine": "CYCLES",
                "scene": name,
                "seed": seed,
                "samples": scene.cycles.samples,
                "pixel_filter_type": scene.cycles.pixel_filter_type,
                "filter_width": scene.cycles.filter_width,
                "view_transform": scene.view_settings.view_transform,
                "look": scene.view_settings.look,
                "exposure": scene.view_settings.exposure,
                "film_exposure": scene.cycles.film_exposure,
                "max_bounces": scene.cycles.max_bounces,
                "diffuse_bounces": scene.cycles.diffuse_bounces,
                "shape": list(pixels.shape),
            }
            (scene_dir / f"cycles-seed-{seed}.json").write_text(
                json.dumps(meta, indent=2) + "\n", encoding="utf-8"
            )
            print(f"render_cycles: {name} seed {seed}: {timings[f'{name}/seed-{seed}']:.1f} s")
    (out_dir / "cycles_timings.json").write_text(
        json.dumps(timings, indent=2) + "\n", encoding="utf-8"
    )


main()
