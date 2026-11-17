# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the UI-built exact reference ``.blend`` through the installed extension (V1X-EXACT-08).

Run by ``tests/blender_it/test_exact_reference_blend.py`` as::

    <blender> -b --factory-startup --python-exit-code 1 --python run_exact_reference.py -- \
        <blend> <out_dir> render [--size N] [--passes N] [--seeds S ...]
    <blender> -b --factory-startup --python-exit-code 1 --python run_exact_reference.py -- \
        <blend> <out_dir> core [--size N] [--passes N]

The file is rendered with the settings it carries, which the Smallpaint Reference preset sets
(chain smallpaint_gui, 50 passes, seed 0, 400 x 400). The only overrides are the ones the command
line names: ``--size`` and ``--passes`` for the fast variant, and ``--seeds`` for the ensemble.
Nothing else is set here.

``render`` mode writes, for each seed, ``<out_dir>/seed-<seed>/blender.npy`` (the Combined pixels,
float32, bottom row first, Blender's order) and ``blender.json`` (the metadata the test checks). The
seed is the preset's when ``--seeds`` is not given. The pixels come back as a float32 OpenEXR, which
round-trips exactly.

``core`` mode builds the core scene of the same file at the same size with ``sync.build_scene``, and
renders it through ``_painterly.Session``. It writes ``k_consumed.npy`` (the K counter),
``object_id.npy``
(the core's primary-hit ids) and ``stats.json`` (the sync's ``object_ids`` by object name), so the
test
can compare the K counter and the object ids with the oracle's.
"""

import argparse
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
# Blender 5.2's float32 OpenEXR colour depth; "32" is float32.
EXR_COLOR_DEPTH = "32"


def registered_engine_ids() -> set[str]:
    """The ``bl_idname`` of every registered ``bpy.types.RenderEngine`` subclass."""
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


def apply_overrides(scene, size: int | None, passes: int | None) -> None:
    """Set the image side and the passes, when the command line names them; nothing else changes."""
    if size is not None:
        scene.render.resolution_x = size
        scene.render.resolution_y = size
    if passes is not None:
        scene.painterly.passes = passes


def render_pixels(out_dir: Path, scene, size: int) -> np.ndarray:
    """Render, save a float32 EXR, and return the pixels as (H, W, 4) float32, bottom row first.

    Raises:
        RuntimeError: if the render is not ``size`` by ``size``.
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
    """Render the file once per seed of ``args.seeds`` (the preset's seed when none is given)."""
    settings = scene.painterly
    if settings.reference_scene:
        raise RuntimeError("the reference-scene switch is on; the Blender scene must be rendered")
    apply_overrides(scene, args.size, args.passes)
    size = scene.render.resolution_x
    if scene.render.resolution_y != size or scene.render.resolution_percentage != 100:
        raise RuntimeError("the reference file must render square at 100 %")
    configure_output(scene)

    seeds = args.seeds if args.seeds else [settings.seed]
    for seed in seeds:
        if args.seeds:
            settings.seed = seed
        seed_dir = out_dir / f"seed-{settings.seed}"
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
            "units": settings.units,
            "output_mode": settings.output_mode,
            "exposure": settings.exposure,
            "diffuse_gain": settings.diffuse_gain,
            "spiral_frame": settings.spiral_frame,
            # The value the render passes to the core: the user's jitter, which is the socket.
            "jitter": settings.jitter,
            "shape": list(pixels.shape),
            "dtype": str(pixels.dtype),
        }
        (seed_dir / "blender.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"run_exact_reference: rendered seed {settings.seed} into {seed_dir}")


def core_mode(args, out_dir: Path, scene) -> None:
    """The core's K counter and primary-hit object ids for the same file at the same size.

    Raises:
        RuntimeError: if the core render does not finish.
    """
    import importlib

    import _painterly

    apply_overrides(scene, args.size, args.passes)
    size = scene.render.resolution_x
    passes = scene.painterly.passes
    sync = importlib.import_module(EXTENSION_MODULE + ".sync")
    geometry = importlib.import_module(EXTENSION_MODULE + ".sync.geometry")

    stats = geometry.SyncStats()
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    core = sync.build_scene(depsgraph, scene.painterly, size, size, stats=stats)
    # The engine sets the integrator sockets after the sync (session.py, _set_integrator), so the
    # core this mode renders has the same knobs as the Blender render.
    session_module = importlib.import_module(EXTENSION_MODULE + ".session")
    session_module._set_integrator(core, scene.painterly, scene, reference_mode=False)
    session = _painterly.Session(core, 1)
    session.start(passes, 1)
    if not session.wait():
        raise RuntimeError("the core's render did not finish")
    np.save(out_dir / "combined.npy", session.combined())
    np.save(out_dir / "k_consumed.npy", session.k_consumed())
    np.save(out_dir / "object_id.npy", session.object_id())
    summary = {
        "size": size,
        "passes": passes,
        "object_ids": stats.object_ids,
        "objects": stats.objects,
        "triangles": stats.triangles,
    }
    (out_dir / "stats.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"run_exact_reference: core K counter and object ids in {out_dir}")


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    """The command line after ``--``: the blend, the output directory and the mode."""
    parser = argparse.ArgumentParser(prog="run_exact_reference.py")
    parser.add_argument("blend", type=Path, help="the exact reference .blend to open")
    parser.add_argument("out_dir", type=Path, help="the directory that receives the outputs")
    modes = parser.add_subparsers(dest="mode", required=True)

    render = modes.add_parser("render", help="render the file through the installed extension")
    render.add_argument("--size", type=int, default=None, help="override the image side (px)")
    render.add_argument("--passes", type=int, default=None, help="override the passes")
    render.add_argument("--seeds", type=int, nargs="+", default=None, help="one render per seed")

    core = modes.add_parser("core", help="the core's K counter and object ids of the file")
    core.add_argument("--size", type=int, default=None, help="override the image side (px)")
    core.add_argument("--passes", type=int, default=None, help="override the passes")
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
        core_mode(args, out_dir, scene)
    return 0


if __name__ == "__main__":
    # `--python file -- a b c`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
