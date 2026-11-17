# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render one golden scene with Cycles and with Painterly, inside Blender (B9).

Run as a subprocess, with the ``--`` argument rule of ``run_reference.py``::

    <blender> -b --factory-startup --python-exit-code 1 --python render_golden.py -- \\
        <scene> <out_dir>

Steps:

1. Build the scene from ``golden_scenes.GOLDEN_SCENES[<scene>]`` and save it as
   ``<out_dir>/<scene>.blend``.
2. Render it with Cycles and read the float32 Render Result back (``cycles.npy``), then write
   ``golden.json`` with the Cycles-side facts. This happens before any extension code, so a host
   without the installed extension still records the Cycles half.
3. Enable the installed extension, re-open the saved ``.blend``, set Painterly's integrator sockets
   to ``PAINTERLY_KNOBS`` and render it (``painterly.npy``). The two engines therefore see the same
   file and differ only in the engine and in the knobs.

``golden_scenes.py`` is loaded by path, because ``--python`` puts neither this directory nor the
working directory on ``sys.path``. ``run_reference.py`` is the model for the read-back and for
``enable_extension``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import addon_utils
import bpy
import numpy as np

# The extension's module name once `extension install-file -r user_default` installed it
# (run_reference.py:EXTENSION_MODULE).
EXTENSION_MODULE = "bl_ext.user_default.painterly"

# The engine id of the add-on (src/blender/addon/__init__.py, PainterlyRender.bl_idname).
ENGINE_ID = "PAINTERLY"
CYCLES_ENGINE_ID = "CYCLES"

# The Render Result's channels: R, G, B and A (film.py:RGBA_CHANNELS).
RGBA_CHANNELS = 4

# The Painterly integrator sockets of BRIEF.md:242-244, with the golden values. Each is a socket of
# src/painterly/scene/integrator.cpp:41-85, so none is new (BRIEF.md:75-77).
PAINTERLY_KNOBS: dict[str, object] = {
    "chain": "row",
    "passes": 1,
    "max_depth": 1,
    "emission_gain": 1.0,
    "jitter": 0.0,
    "output_mode": "scene_linear",
    "exposure": 1.0,
    "seed": 0,
    "diffuse_gain": 1.0,
    "two_sided": True,
    "continue_after_emitter": True,
    "ray_epsilon": 1e-4,
    "ghost_lights": True,
    "emission_scale": 1.0,
    "spiral_frame": "camera",
    "spiral_rotation": (0.0, 0.0, 0.0),
    "u2_mode": "same",
    "k0_phase_lock_bits": 0,
    "lane_length": 16,
    "seed_per_frame": False,
    "alpha": 0.0,
}


def _load_golden_scenes() -> ModuleType:
    """Import ``golden_scenes.py`` from this directory by path."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def registered_engine_ids() -> set[str]:
    """The ``bl_idname`` of every registered ``bpy.types.RenderEngine`` subclass.

    Blender 5.2.2's own ``HydraRenderEngine`` declares no ``bl_idname``, so the attribute is read
    with ``getattr`` (run_reference.py:registered_engine_ids).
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


def render_pixels(out_dir: Path, label: str, scene, size: int) -> np.ndarray:
    """Render ``scene`` and return the Render Result as (H, W, 4) float32, bottom row first.

    The result is saved as a float32 OpenEXR and read back with ``bpy.data.images.load``, which
    is run_reference.py:render_pixels' save-then-reload read-back and is exact.

    Args:
        out_dir: the directory the EXR is written into.
        label: the file-name stem of the EXR, so the two engines do not overwrite each other.
        scene: the scene to render (the one of the current session).
        size: the expected side of the square image, in pixels.
    """
    bpy.ops.render.render(write_still=True)
    exr_path = out_dir / f"{label}-render-result.exr"
    bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
    image = bpy.data.images.load(str(exr_path))
    try:
        if tuple(image.size) != (size, size):
            raise RuntimeError(f"the render is {tuple(image.size)}, not {size}x{size}")
        if image.channels != RGBA_CHANNELS:
            raise RuntimeError(f"the render has {image.channels} channels, not {RGBA_CHANNELS}")
        pixels = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return pixels.reshape(image.size[1], image.size[0], image.channels)
    finally:
        bpy.data.images.remove(image)


# The images bpy makes for the session itself, which are not the scene's (the render result and
# the viewer).
SESSION_IMAGES = ("Render Result", "Viewer Node")


def image_snapshot() -> dict[str, dict[str, object]]:
    """Every image of the session that the scene owns: its colour space, its type and its pixels.

    The pixels are read with ``foreach_get`` as the float32 values Blender holds (a byte image's
    value is its byte over 255). The test compares the snapshot taken before the save with the one
    taken after the reopen, so a reopen that changes an image's values fails before any render
    is compared (N10 rulings, after the second run).
    """
    snapshot: dict[str, dict[str, object]] = {}
    for image in bpy.data.images:
        if image.name in SESSION_IMAGES:
            continue
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)
        snapshot[image.name] = {
            "colorspace": image.colorspace_settings.name,
            "is_float": bool(image.is_float),
            "size": [int(image.size[0]), int(image.size[1])],
            "pixels": [float(p) for p in pixels],
        }
    return snapshot


def cycles_facts(scene, golden, name: str) -> dict[str, object]:
    """The Cycles-side facts the rule's derivation names (card step 3).

    ``name`` is the golden scene's registry name (the ``GOLDEN_SCENES`` key), recorded as ``scene``.
    ``cycles_filter_width_hard_min`` is the property's own hard minimum, so the test can check that
    the stored width is the smallest one Blender allows.
    """
    cycles = scene.cycles
    hard_min = type(cycles).bl_rna.properties["filter_width"].hard_min
    return {
        "scene": name,
        "size": golden.SIZE,
        "passes": golden.PASSES,
        "exposure": golden.EXPOSURE,
        "cycles_engine": CYCLES_ENGINE_ID,
        "cycles_samples": cycles.samples,
        "cycles_filter_type": cycles.pixel_filter_type,
        "cycles_filter_width": float(cycles.filter_width),
        "cycles_filter_width_hard_min": float(hard_min),
        "cycles_view_transform": scene.view_settings.view_transform,
        # The file's working colour space (Blender 5's per-file setting, V1X-COLOUR).
        "working_space": bpy.data.colorspace.working_space,
        "ortho_scale": scene.camera.data.ortho_scale,
    }


def painterly_configure(scene) -> None:
    """Set the scene's Painterly sockets to ``PAINTERLY_KNOBS``, with the engine and the reference
    scene off (the golden scene is a Blender scene, not SPEC §9)."""
    scene.render.engine = ENGINE_ID
    settings = scene.painterly
    settings.reference_scene = False
    # Experiment 012's band is in smallpaint units (SPEC §6), so the golden scenes keep them.
    settings.units = "smallpaint"
    for name, value in PAINTERLY_KNOBS.items():
        setattr(settings, name, value)


def main(argv: list[str]) -> int:
    """Render the scene named ``argv[0]`` into the directory ``argv[1]``."""
    if len(argv) != 2:
        raise SystemExit("render_golden.py: expected two arguments, the scene name and out_dir")
    name, out = argv
    out_dir = Path(out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    golden = _load_golden_scenes()
    if name not in golden.GOLDEN_SCENES:
        raise SystemExit(f"render_golden.py: no golden scene {name!r}")
    scene = golden.GOLDEN_SCENES[name]()
    blend_path = out_dir / f"{name}.blend"
    snapshot_before = image_snapshot()
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    # The still goes next to the other outputs, not into Blender's default directory.
    scene.render.filepath = str(out_dir / f"{name}-still")

    cycles = render_pixels(out_dir, "cycles", scene, golden.SIZE)
    np.save(out_dir / "cycles.npy", cycles)
    meta = cycles_facts(scene, golden, name)
    meta["alpha_values"] = sorted({float(a) for a in cycles[..., 3].ravel()})
    meta["images_before_save"] = snapshot_before
    (out_dir / "golden.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    # The extension's check comes after the Cycles half is on disk (acceptance 7).
    enable_extension()
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    enable_extension()
    scene = bpy.context.scene
    meta["images_after_reopen"] = image_snapshot()
    meta["working_space_after_reopen"] = bpy.data.colorspace.working_space
    painterly_configure(scene)
    scene.render.filepath = str(out_dir / f"{name}-painterly-still")
    painterly = render_pixels(out_dir, "painterly", scene, golden.SIZE)
    np.save(out_dir / "painterly.npy", painterly)

    meta["painterly_engine"] = ENGINE_ID
    meta["painterly_knobs"] = PAINTERLY_KNOBS
    (out_dir / "golden.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    # `--python file -- a b`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
