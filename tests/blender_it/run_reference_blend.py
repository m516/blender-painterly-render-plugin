# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the generated reference ``.blend`` through the installed extension (T5.4).

Run by ``tests/blender_it/test_reference_blend.py`` as::

    <blender> -b --factory-startup --python-exit-code 1 --python run_reference_blend.py -- \
        <blend> <out_dir> render --chain row --passes 32 --seeds 1000 1001 ...
    <blender> -b --factory-startup --python-exit-code 1 --python run_reference_blend.py -- \
        <blend> <out_dir> object-id

Steps:

1. Enable the extension ``bl_ext.user_default.painterly`` and check that ``PAINTERLY`` is the
   ``bl_idname`` of a registered ``bpy.types.RenderEngine``. ``--factory-startup`` does not read the
   user preferences in which ``extension install-file -e`` enabled the extension (T4.4).
2. Open the ``.blend`` with ``bpy.ops.wm.open_mainfile``.
3. ``render`` mode: for each seed, set the chain, the passes, the seed and the ``scene_linear``
   output mode at exposure 1, render, and write the Render Result as a float32 OpenEXR. The pixels
   (bottom-up float32, (H, W, 4)) and the metadata go to ``<out_dir>/seed-<seed>/``.
4. ``object-id`` mode: build the core scene of the Blender scene with ``sync.build_scene`` at 64 px,
   read its primary-hit ``object_id``, and write ``<out_dir>/object_id.npy`` and
   ``<out_dir>/stats.json`` (the ``SyncStats`` of the sync, with ``object_ids`` keyed by object
   name).

The EXR is read back with ``bpy.data.images.load``, because Blender's ``Render Result`` exposes no
pixel buffer to Python (as in ``run_reference.py``).
"""

import argparse
import importlib
import json
import sys
from pathlib import Path

import addon_utils
import bpy
import numpy as np

# The extension's module name once `extension install-file -r user_default` installed it.
EXTENSION_MODULE = "bl_ext.user_default.painterly"

# The engine id of the add-on (src/blender/addon/__init__.py, PainterlyRender.bl_idname).
ENGINE_ID = "PAINTERLY"

# Blender 5.2's float32 OpenEXR colour depth; "32" is float32, "16" half.
EXR_COLOR_DEPTH = "32"

# The output of the render mode: the unit of the Blender values is scene_linear at exposure 1, so
# the pixels are the radiance sums divided by 255 and by the passes (SPEC §8).
OUTPUT_MODE = "scene_linear"
EXPOSURE = 1.0

# The object-id mode's image side in pixels: the card's primary-hit check is at 64 px.
OBJECT_ID_SIZE = 64


def registered_engine_ids() -> set[str]:
    """The ``bl_idname`` of every registered ``bpy.types.RenderEngine`` subclass.

    ``getattr`` is used because Blender's own ``HydraRenderEngine`` declares no ``bl_idname``.
    """
    ids = set()
    for cls in bpy.types.RenderEngine.__subclasses__():
        bl_idname = getattr(cls, "bl_idname", None)
        if bl_idname is not None:
            ids.add(bl_idname)
    return ids


def enable_extension() -> None:
    """Enable the installed extension, then check that its engine is registered.

    Raises:
        RuntimeError: if the extension does not load, or ``PAINTERLY`` is not a registered engine.
    """
    module = addon_utils.enable(EXTENSION_MODULE, default_set=True)
    if module is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION_MODULE!r}) returned None")
    ids = registered_engine_ids()
    if ENGINE_ID not in ids:
        raise RuntimeError(
            f"the extension loaded, but {ENGINE_ID} is not a registered RenderEngine; the "
            f"registered ids are {sorted(ids)}"
        )


def configure_output(scene) -> None:
    """Set the float32 OpenEXR output, which makes the read-back exact."""
    render = scene.render
    render.image_settings.file_format = "OPEN_EXR"
    render.image_settings.color_depth = EXR_COLOR_DEPTH
    render.image_settings.color_mode = "RGBA"


def render_pixels(out_dir: Path, scene, size: int) -> np.ndarray:
    """Render, save a float32 EXR, and return the pixels as (H, W, 4) float32, bottom row first.

    Raises:
        RuntimeError: if the render is not ``size`` × ``size``.
    """
    bpy.ops.render.render()
    exr_path = out_dir / "render-result.exr"
    bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
    image = bpy.data.images.load(str(exr_path))
    try:
        if tuple(image.size) != (size, size):
            raise RuntimeError(f"the render is {tuple(image.size)}, not {size}x{size}")
        pixels = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return pixels.reshape(image.size[1], image.size[0], image.channels)
    finally:
        bpy.data.images.remove(image)


def render_mode(args, out_dir: Path, scene) -> None:
    """Render each seed of ``args.seeds`` with the chain and passes of ``args``."""
    settings = scene.painterly
    if settings.reference_scene:
        raise RuntimeError("the reference-scene switch is on; the Blender scene must be rendered")
    size = scene.render.resolution_x
    if scene.render.resolution_y != size or scene.render.resolution_percentage != 100:
        raise RuntimeError("the reference .blend must render square at 100 %")
    # The T5.4 parity is in smallpaint units (SPEC §6): the .blend's lights are smallpaint's
    # emission.
    settings.units = "smallpaint"
    settings.output_mode = OUTPUT_MODE
    settings.exposure = EXPOSURE
    settings.chain = args.chain
    settings.passes = args.passes
    configure_output(scene)

    for seed in args.seeds:
        settings.seed = seed
        seed_dir = out_dir / f"seed-{seed}"
        seed_dir.mkdir(parents=True, exist_ok=True)
        pixels = render_pixels(seed_dir, scene, size)
        np.save(seed_dir / "blender.npy", pixels)
        meta = {
            "engine": scene.render.engine,
            "extension": EXTENSION_MODULE,
            "size": size,
            "passes": settings.passes,
            "chain": settings.chain,
            "seed": settings.seed,
            "output_mode": settings.output_mode,
            "exposure": settings.exposure,
            # The value the render passes to the core: the user's jitter, which is the socket.
            "jitter": settings.jitter,
            "shape": list(pixels.shape),
            "dtype": str(pixels.dtype),
        }
        (seed_dir / "blender.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"run_reference_blend: rendered seed {seed} into {seed_dir}")


def object_id_mode(args, out_dir: Path, scene) -> None:
    """The primary-hit object ids of the Blender scene at 64 px, and the sync's stats.

    Raises:
        RuntimeError: if the core render does not finish.
    """
    import _painterly

    sync = importlib.import_module(EXTENSION_MODULE + ".sync")
    geometry = importlib.import_module(EXTENSION_MODULE + ".sync.geometry")

    stats = geometry.SyncStats()
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    core = sync.build_scene(depsgraph, scene.painterly, OBJECT_ID_SIZE, OBJECT_ID_SIZE, stats=stats)
    session = _painterly.Session(core, 1)
    session.start(1, 1)
    if not session.wait():
        raise RuntimeError("the core's primary-hit render did not finish")
    object_id = session.object_id()

    np.save(out_dir / "object_id.npy", object_id)
    summary = {
        "object_ids": stats.object_ids,
        "objects": stats.objects,
        "meshes": stats.meshes,
        "triangles": stats.triangles,
    }
    (out_dir / "stats.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"run_reference_blend: object ids of {len(stats.object_ids)} objects in {out_dir}")


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    """The command line after ``--``: the blend, the output directory and the mode."""
    parser = argparse.ArgumentParser(prog="run_reference_blend.py")
    parser.add_argument("blend", type=Path, help="the reference .blend to open")
    parser.add_argument("out_dir", type=Path, help="the directory that receives the outputs")
    modes = parser.add_subparsers(dest="mode", required=True)

    render = modes.add_parser("render", help="render the seeds through the installed extension")
    render.add_argument("--chain", required=True, help="the chain knob, e.g. row")
    render.add_argument("--passes", type=int, required=True, help="the passes of each render")
    render.add_argument("--seeds", type=int, nargs="+", required=True, help="one render per seed")

    modes.add_parser("object-id", help="the primary-hit object ids at 64 px")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Enable the extension, open the file, and run the mode of ``argv``."""
    args = parse_arguments(argv)
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    enable_extension()
    bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()))
    enable_extension()
    scene = bpy.context.scene
    if scene.render.engine != ENGINE_ID:
        raise RuntimeError(f"the scene renders with {scene.render.engine!r}, not {ENGINE_ID!r}")

    if args.mode == "render":
        render_mode(args, out_dir, scene)
    else:
        object_id_mode(args, out_dir, scene)
    return 0


if __name__ == "__main__":
    # `--python file -- a b c`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
