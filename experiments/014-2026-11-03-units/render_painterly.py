# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render every scene of experiment 014 through the installed Painterly extension (run.sh step 3).

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python
    render_painterly.py -- \
        <scenes_dir> <out_dir>

For each scene it writes <out_dir>/<scene>/object_id.npy and names.json (the primary-hit object ids
at the
experiment's resolution, from the core, and the object name of each id), then for each ghost-light
setting
and seed <out_dir>/<scene>/ghost-<on|off>/painterly-seed-<j>.npy, the Combined pass as float32
bottom-row-first.
Knobs are the pre-registered ones (exp_config.py); every other knob keeps its default. The EXR is
read back
with bpy.data.images.load, because Render Result exposes no pixel buffer (as run_reference_blend.py
does).
"""

from __future__ import annotations

import importlib
import json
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
SCENES = ("s1", *(f"s2_r{r:g}_p{p:g}" for r in cfg.POINT_RADII for p in cfg.POINT_POWERS), "s3")


def enable_extension() -> None:
    module = addon_utils.enable(EXTENSION, default_set=True)
    if module is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")


def read_render_result(scratch: Path, scene) -> np.ndarray:
    exr = scratch / "render-result.exr"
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


def write_object_ids(scene, scene_dir: Path) -> None:
    """Primary-hit object ids at the experiment's resolution, from the core (as
    run_reference_blend.py).
    """
    import _painterly

    sync = importlib.import_module(EXTENSION + ".sync")
    geometry = importlib.import_module(EXTENSION + ".sync.geometry")
    stats = geometry.SyncStats()
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    core = sync.build_scene(depsgraph, scene.painterly, cfg.RESOLUTION, cfg.RESOLUTION, stats=stats)
    session = _painterly.Session(core, 1)
    session.start(1, 1)
    if not session.wait():
        raise RuntimeError("the core's primary-hit render did not finish")
    np.save(scene_dir / "object_id.npy", session.object_id())
    (scene_dir / "names.json").write_text(
        json.dumps({str(v): k for k, v in stats.object_ids.items()}, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    scenes_dir, out_dir = Path(argv[0]), Path(argv[1])
    enable_extension()
    timings: dict[str, float] = {}
    for name in SCENES:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"), load_ui=False)
        enable_extension()
        scene = bpy.context.scene
        scene.render.engine = ENGINE
        scene.render.resolution_x = cfg.RESOLUTION
        scene.render.resolution_y = cfg.RESOLUTION
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "32"
        scene.render.image_settings.color_mode = "RGBA"
        settings = scene.painterly
        settings.output_mode = cfg.OUTPUT_MODE
        settings.exposure = cfg.EXPOSURE
        settings.chain = cfg.PAINTERLY_CHAIN
        settings.passes = cfg.PAINTERLY_PASSES
        scene_dir = out_dir / name
        scene_dir.mkdir(parents=True, exist_ok=True)
        ghost_flags = cfg.S2_GHOST_FLAGS if name.startswith("s2_") else (True,)
        write_object_ids(scene, scene_dir)
        for ghost in ghost_flags:
            settings.ghost_lights = ghost
            label = "on" if ghost else "off"
            ghost_dir = scene_dir / f"ghost-{label}"
            ghost_dir.mkdir(parents=True, exist_ok=True)
            for seed in cfg.PAINTERLY_SEEDS:
                settings.seed = seed
                start = time.perf_counter()
                bpy.ops.render.render()
                pixels = read_render_result(ghost_dir, scene)
                timings[f"{name}/ghost-{label}/seed-{seed}"] = time.perf_counter() - start
                np.save(ghost_dir / f"painterly-seed-{seed}.npy", pixels)
                meta = {
                    "engine": scene.render.engine,
                    "scene": name,
                    "ghost_lights": bool(settings.ghost_lights),
                    "seed": int(settings.seed),
                    "passes": int(settings.passes),
                    "chain": settings.chain,
                    "output_mode": settings.output_mode,
                    "exposure": float(settings.exposure),
                    "emission_gain": float(settings.emission_gain),
                    "emission_scale": float(settings.emission_scale),
                    "diffuse_gain": float(settings.diffuse_gain),
                    "max_depth": int(settings.max_depth),
                    "shape": list(pixels.shape),
                }
                (ghost_dir / f"painterly-seed-{seed}.json").write_text(
                    json.dumps(meta, indent=2) + "\n", encoding="utf-8"
                )
                key = f"{name}/ghost-{label}/seed-{seed}"
                print(f"render_painterly: {name} ghost {label} seed {seed}: {timings[key]:.1f} s")
    (out_dir / "painterly_timings.json").write_text(
        json.dumps(timings, indent=2) + "\n", encoding="utf-8"
    )


main()
