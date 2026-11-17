# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Painterly renders of experiment 020 through the installed extension (run.sh step 3).

    BLENDER_USER_RESOURCES=<profile> blender -b --factory-startup --disable-autoexec
    --python-exit-code 1 \
        --python render_painterly.py -- <scenes_dir> <out_dir> [scene ...]

For every scene, ghost switch (exp_config.GHOST_FLAGS), bounce mode (exp_config.PAINTERLY_BOUNCES)
and seed,
writes <out_dir>/painterly/<scene>/<bounce>-ghost-<on|off>-seed-<k>.npy (the Combined pass, float32,
bottom-row-first, as render_cycles.py) and a .json.
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import addon_utils
import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

EXTENSION = "bl_ext.user_default.painterly"


def enable_extension() -> None:
    if addon_utils.enable(EXTENSION, default_set=True) is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")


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
    enable_extension()
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"), load_ui=False)
        enable_extension()
        scene = bpy.context.scene
        scene.render.engine = "PAINTERLY"
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "32"
        scene.render.image_settings.color_mode = "RGBA"
        settings = scene.painterly
        settings.output_mode = cfg.PAINTERLY_OUTPUT_MODE
        settings.exposure = cfg.PAINTERLY_EXPOSURE
        settings.chain = cfg.PAINTERLY_CHAIN
        settings.passes = cfg.PAINTERLY_PASSES
        scene_dir = out_dir / "painterly" / name
        scene_dir.mkdir(parents=True, exist_ok=True)
        for ghost, bounce, seed in itertools.product(
            cfg.GHOST_FLAGS, cfg.PAINTERLY_BOUNCES, cfg.SEEDS
        ):
            settings.ghost_lights = ghost
            settings.bounce = bounce
            settings.seed = seed
            label = f"{bounce}-ghost-{'on' if ghost else 'off'}-seed-{seed}"
            bpy.ops.render.render()
            pixels = read_render_result(scene_dir / f"{label}.exr", scene)
            np.save(scene_dir / f"{label}.npy", pixels)
            meta = {
                "engine": "PAINTERLY",
                "scene": name,
                "bounce": settings.bounce,
                "seed": int(settings.seed),
                "passes": int(settings.passes),
                "chain": settings.chain,
                "output_mode": settings.output_mode,
                "exposure": float(settings.exposure),
                "units": settings.units,
                "ghost_lights": bool(settings.ghost_lights),
                "emission_gain": float(settings.emission_gain),
                "emission_scale": float(settings.emission_scale),
                "diffuse_gain": float(settings.diffuse_gain),
                "alpha": float(settings.alpha),
                "max_depth": int(settings.max_depth),
                "shape": list(pixels.shape),
            }
            (scene_dir / f"{label}.json").write_text(
                json.dumps(meta, indent=2) + "\n", encoding="utf-8"
            )
            print(f"render_painterly: {name} {label}")


main()
