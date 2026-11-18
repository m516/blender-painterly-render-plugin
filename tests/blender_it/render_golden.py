# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render one golden scene with Cycles and with Painterly, inside Blender (B9).

Run as a subprocess, with the ``--`` argument rule of ``run_reference.py``, and with Blender's log
at info level (``CYCLES_LOG_ARGS``), so that Cycles prints the kernel it ran::

    <blender> -b --factory-startup --log "*" --log-level info --python-exit-code 1 \\
        --python render_golden.py -- <scene> <out_dir>

Steps:

1. Build the scene from ``golden_scenes.GOLDEN_SCENES[<scene>]`` and save it as
   ``<out_dir>/<scene>.blend``.
2. Render it with Cycles' SSE4.2 kernel (``render_cycles_sse42``, below) and read the float32
   Render Result back (``cycles.npy``), then write ``golden.json`` with the Cycles-side facts. This
   happens before any extension code, so a host without the installed extension still records the
   Cycles half.
3. Enable the installed extension, re-open the saved ``.blend``, set Painterly's integrator sockets
   to ``PAINTERLY_KNOBS`` and render it (``painterly.npy``). The two engines therefore see the same
   file and differ only in the engine and in the knobs.

**The reference kernel** (experiment 016, ``experiments/016-2026-11-04-svm-flags/README.md``,
Conclusion). Blender ships two Cycles CPU kernels, AVX2 and SSE4.2 (named ``default``,
``intern/cycles/device/cpu/kernel_function.h:54-65``), and picks AVX2 on a CPU that has it. The two
differ on Noise by 9.44 band units on a constant input; Painterly's build equals the SSE4.2 kernel
bit for bit on experiment 016's constant-input scenes. By that experiment's pre-stated decision,
golden references are rendered with the SSE4.2 kernel: ``scene.cycles.debug_use_cpu_avx2 = False``.
Cycles fixes its kernels once per process, in a function-local static
(``intern/cycles/device/device.cpp:518``), at the first CPU device; the Cycles add-on makes that
device (``engine.create``) before it syncs the debug flags (``engine.reset``), and syncs them only
with the Cycles-debug and developer-UI preferences on (Blender's ``addons_core/cycles/engine.py``,
``reset``). ``use_sse42_kernel`` therefore sets both preferences and the flag and calls
``_cycles.debug_flags_update`` itself, as experiment 016's ``render_matrix.py`` did; it must run
before the process's first Cycles render. Every CPU device logs ``Using <uarch> CPU kernels.``
(``intern/cycles/device/cpu/device_impl.cpp:51-52``) at info level, so ``render_cycles_sse42``
captures the render's output and fails unless that line reads ``Using default CPU kernels.``

``golden_scenes.py`` is loaded by path, because ``--python`` puts neither this directory nor the
working directory on ``sys.path``. ``run_reference.py`` is the model for the read-back and for
``enable_extension``.
"""

from __future__ import annotations

import importlib.util
import json
import os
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
# The exact pixel centre as a raster offset (experiment 019's C_centre, camera.h:466-467).
CENTRE_JITTER = (-0.5, -0.5)

# CYCLES_LOG_ARGS (the log arguments every caller passes to Blender before ``--python``) lives in
# golden_rule.py, with render_command, so that the pytest side and this script share one definition.
# The log line of Cycles' SSE4.2 CPU kernel, whose uarch name is "default"
# (intern/cycles/device/cpu/kernel_function.h:54-65, device_impl.cpp:51-52).
SSE42_KERNEL_LINE = "Using default CPU kernels."
# The ending of every kernel line, whatever the kernel.
KERNEL_LINE_SUFFIX = " CPU kernels."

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


def renders_saved_file(name: str) -> bool:
    """True when both engines render the saved ``.blend`` (the file's state), not the built scene.

    A float image that is not in scene linear is converted when Blender reads it back: the packed
    float is read from the saved file, and Blender converts it to scene linear on load (measured on
    Blender 5.2.2: 0.25 tagged sRGB reads 0.0509 after the reopen and 0.25 before the save).
    Painterly always renders the reopened file, so the float colour scenes render the file for
    Cycles too; otherwise the two engines would read different states of the same image. Byte scenes
    are bit-identical across the reopen (test_golden_colour.py), so they keep the built scene.
    """
    path = Path(__file__).resolve().with_name("golden_colour_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_colour_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return name in module.FLOAT_COLOUR_SCENES


def _load_golden_rule() -> ModuleType:
    """Import ``golden_rule.py`` from this directory by path (its CYCLES_LOG_ARGS)."""
    path = Path(__file__).resolve().with_name("golden_rule.py")
    spec = importlib.util.spec_from_file_location("golden_rule", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


golden_rule = _load_golden_rule()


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


def use_sse42_kernel(scene) -> None:
    """Make Cycles use its SSE4.2 CPU kernel in this process (experiment 016's decision).

    Sets the Cycles-debug and developer-UI preferences (so the Cycles add-on keeps syncing the
    scene's debug flags) and ``scene.cycles.debug_use_cpu_avx2 = False``, then applies the flags
    with ``_cycles.debug_flags_update``. Call it before the process's first Cycles render: Cycles
    fixes its kernels at the first CPU device (module docstring).
    """
    import _cycles

    prefs = bpy.context.preferences
    prefs.experimental.use_cycles_debug = True
    prefs.view.show_developer_ui = True
    scene.cycles.debug_use_cpu_avx2 = False
    _cycles.debug_flags_update(scene.as_pointer())


def require_sse42_kernel(log: str) -> None:
    """Fail unless ``log`` has Cycles' SSE4.2 kernel line and no other kernel line.

    Raises:
        RuntimeError: if no kernel line was printed (Blender started without
            ``golden_rule.CYCLES_LOG_ARGS``),
            or a kernel line names another kernel.
    """
    lines = [line for line in log.splitlines() if line.rstrip().endswith(KERNEL_LINE_SUFFIX)]
    if not lines:
        raise RuntimeError(
            f"Cycles printed no {KERNEL_LINE_SUFFIX.strip()!r} line, so the reference kernel is "
            f"unverified; start Blender with {' '.join(golden_rule.CYCLES_LOG_ARGS)} "
            "before --python"
        )
    others = [line for line in lines if not line.rstrip().endswith(SSE42_KERNEL_LINE)]
    if others:
        raise RuntimeError(
            f"the Cycles reference did not run the SSE4.2 kernel ({SSE42_KERNEL_LINE!r}): {others}"
        )


def render_cycles_sse42(out_dir: Path, label: str, scene, size: int) -> np.ndarray:
    """``render_pixels`` with Cycles' SSE4.2 kernel, checked from Cycles' own log.

    Sets the kernel (``use_sse42_kernel``), renders with this process's standard output and error
    redirected to ``<out_dir>/<label>-cycles.log`` (Blender's log writes to the file descriptors,
    not through Python), echoes that log back to standard error, and checks it with
    ``require_sse42_kernel``.
    """
    use_sse42_kernel(scene)
    log_path = out_dir / f"{label}-cycles.log"
    sys.stdout.flush()
    sys.stderr.flush()
    saved = {fd: os.dup(fd) for fd in (1, 2)}
    try:
        with log_path.open("wb") as log_file:
            for fd in saved:
                os.dup2(log_file.fileno(), fd)
            try:
                pixels = render_pixels(out_dir, label, scene, size)
            finally:
                sys.stdout.flush()
                sys.stderr.flush()
                for fd, copy in saved.items():
                    os.dup2(copy, fd)
    finally:
        for copy in saved.values():
            os.close(copy)
    log = log_path.read_text(encoding="utf-8", errors="replace")
    sys.stderr.write(log)
    sys.stderr.flush()
    require_sse42_kernel(log)
    return pixels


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


def use_centred_sampling(scene) -> None:
    """Make Cycles sample the exact pixel centre (experiment 019's C_centre; the golden default).

    Sets ``scene.cycles.use_pixel_jitter`` and the custom property ``override_pixel_jitter_sample``
    to ``CENTRE_JITTER``. Cycles then samples at ``(x, y) - pixel_jitter``
    (``intern/cycles/kernel/camera/camera.h:466-467``), so the filter type no longer reaches the
    sample (experiments/019-2026-11-17-centred-references-baked/README.md, Conclusion).
    """
    scene.cycles.use_pixel_jitter = True
    scene["override_pixel_jitter_sample"] = CENTRE_JITTER


# The scenes whose paths need more bounces than PAINTERLY_KNOBS allows (V1X-LIGHTPATH): each entry
# replaces those keys for that scene only. The glossy scene is camera -> mirror -> World, and a
# path records its World hit only while depth < max_depth (kernel/integrator/path.h), so the
# World is reached at depth 1 only with max_depth 2; at 1 the reference's band is missed by black.
# The Metallic BSDF scenes of batch 23 (V1X-N23) are camera -> reflection -> World too, with the
# card's bounce = cycles (the Cycles-consistent lobes; spec §4).
METALLIC_KNOBS: dict[str, object] = {"max_depth": 2, "bounce": "cycles"}
SCENE_KNOB_OVERRIDES: dict[str, dict[str, object]] = {
    "light_path_glossy": {"max_depth": 2},
    "metallic_f82_ggx": METALLIC_KNOBS,
    "metallic_f82_beckmann": METALLIC_KNOBS,
    "metallic_f82_multi_ggx": METALLIC_KNOBS,
    "metallic_physical_gold": METALLIC_KNOBS,
    # Batch 33 (V1X-NODES, Ray Portal BSDF). In bounce = smallpaint a restart is a vertex and counts
    # against max_depth, so the wall behind the portal needs a second bounce; in bounce = cycles the
    # restart is a transparent vertex, and max_depth 1 reaches the wall.
    "ray_portal": {"max_depth": 2},
    "ray_portal_cycles": {"bounce": "cycles"},
}


def painterly_knobs(name: str) -> dict[str, object]:
    """``PAINTERLY_KNOBS`` with the scene ``name``'s overrides (``SCENE_KNOB_OVERRIDES``)."""
    return {**PAINTERLY_KNOBS, **SCENE_KNOB_OVERRIDES.get(name, {})}


def painterly_configure(scene, knobs: dict[str, object] = PAINTERLY_KNOBS) -> None:
    """Set the scene's Painterly sockets to ``knobs`` (default ``PAINTERLY_KNOBS``), with the engine
    and the reference scene off (the golden scene is a Blender scene, not SPEC §9)."""
    scene.render.engine = ENGINE_ID
    settings = scene.painterly
    settings.reference_scene = False
    # Experiment 012's band is in smallpaint units (SPEC §6), so the golden scenes keep them.
    settings.units = "smallpaint"
    for name, value in knobs.items():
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
    cycles_state = None
    if renders_saved_file(name):
        # The file's state for Cycles too (renders_saved_file); Painterly's reopen is the same.
        bpy.ops.wm.open_mainfile(filepath=str(blend_path))
        scene = bpy.context.scene
        cycles_state = image_snapshot()
    # The still goes next to the other outputs, not into Blender's default directory.
    scene.render.filepath = str(out_dir / f"{name}-still")

    # Experiment 019's centred sampling: the reference samples the exact pixel centre. It is set
    # after the save, so the saved .blend (which Painterly reopens) keeps the scene as built.
    use_centred_sampling(scene)
    cycles = render_cycles_sse42(out_dir, "cycles", scene, golden.SIZE)
    np.save(out_dir / "cycles.npy", cycles)
    meta = cycles_facts(scene, golden, name)
    meta["cycles_debug_use_cpu_avx2"] = bool(scene.cycles.debug_use_cpu_avx2)
    meta["cycles_use_pixel_jitter"] = bool(scene.cycles.use_pixel_jitter)
    meta["cycles_override_pixel_jitter_sample"] = list(scene["override_pixel_jitter_sample"])
    meta["alpha_values"] = sorted({float(a) for a in cycles[..., 3].ravel()})
    meta["images_before_save"] = snapshot_before
    if cycles_state is not None:
        meta["images_cycles_state"] = cycles_state
    (out_dir / "golden.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    # The extension's check comes after the Cycles half is on disk (acceptance 7).
    enable_extension()
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    enable_extension()
    scene = bpy.context.scene
    meta["images_after_reopen"] = image_snapshot()
    meta["working_space_after_reopen"] = bpy.data.colorspace.working_space
    knobs = painterly_knobs(name)
    painterly_configure(scene, knobs)
    scene.render.filepath = str(out_dir / f"{name}-painterly-still")
    painterly = render_pixels(out_dir, "painterly", scene, golden.SIZE)
    np.save(out_dir / "painterly.npy", painterly)

    meta["painterly_engine"] = ENGINE_ID
    meta["painterly_knobs"] = knobs
    (out_dir / "golden.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    # `--python file -- a b`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
