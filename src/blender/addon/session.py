# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The render loop: session ↔ RenderResult (T4.3).

Mirrors Cycles' ``intern/cycles/blender/sync.py`` render entry point: one call builds the core
scene, sets the integrator knobs, starts a :class:`_painterly.Session`, and polls it while
writing the accumulated film into Blender's ``Combined`` render pass. ``engine.render`` forwards
here, so this module is the only place that knows the RenderEngine callbacks.

The loop never copies a pixel list: it maps the session's radiance sums with :mod:`film` and
writes the float32 array with ``rect.foreach_set``, which is Blender's memcpy path.

Reference mode renders SPEC §9 (:mod:`sync.reference`) instead of the Blender scene, which the
Blender-scene sync (:mod:`sync`) builds from M5 on.
"""

from __future__ import annotations

import _painterly
import numpy as np

from . import film, passes, properties, sync
from .sync import reference
from .sync.geometry import SyncStats

# The poll timeout of the render loop, in seconds. It is the UI's responsiveness: Blender can only
# notice a cancel request (``engine.test_break()``) and redraw the Render Result between two
# waits, so a longer timeout would make an Esc take that long to react. It costs nothing when the
# render is fast: ``wait`` returns as soon as the session leaves the rendering state.
POLL_SECONDS = 0.1

# The layer and pass names Blender gives the engine's one result. ``begin_result`` with the view
# layer's name creates a layer of that name, and every render engine has the Combined pass.
COMBINED_PASS = passes.COMBINED_PASS


def resolution(scene) -> tuple[int, int]:
    """The image size of ``scene`` in pixels.

    Args:
        scene: the Blender scene being rendered.

    Returns:
        ``(width, height)`` in pixels, from ``resolution_x``/``resolution_y`` times
        ``resolution_percentage`` over 100. The division is Blender's own: ``BKE_render_resolution``
        divides integers, so 7 px at 50 % is 3 px, not 4. ``engine.resolution_x``/``_y`` report the
        same values.
    """
    render = scene.render
    return (
        render.resolution_x * render.resolution_percentage // 100,
        render.resolution_y * render.resolution_percentage // 100,
    )


# V1X-LIGHTPATHS: the Light Paths knobs that bounce = cycles reads from scene.cycles, with Cycles'
# own defaults (scene/integrator.cpp:119-121; properties.py blur_glossy 1.0, both caustics true).
LIGHT_PATH_DEFAULTS: dict[str, object] = {
    "filter_glossy": 1.0,
    "caustics_reflective": True,
    "caustics_refractive": True,
}


def light_path_knobs(settings, scene) -> dict[str, object]:
    """The Filter Glossy and Caustics knobs of the core, from Cycles' Light Paths settings.

    The three values are Cycles' own (``scene.cycles.blur_glossy``, ``caustics_reflective``,
    ``caustics_refractive``), so a scene set up for Cycles renders the same here (SPEC §6).
    They apply only in ``bounce = cycles``: smallpaint mode and reference mode pass the defaults
    whatever the scene says, so that the smallpaint look is unchanged. A scene without a Cycles
    add-on, or one that lacks an attribute, gets the default of that attribute.

    Args:
        settings: ``scene.painterly``, the add-on's render settings.
        scene: the Blender scene, whose ``cycles`` property group holds the three values.

    Returns:
        ``filter_glossy``, ``caustics_reflective`` and ``caustics_refractive``.
    """
    if settings.bounce != "cycles" or settings.reference_scene:
        return dict(LIGHT_PATH_DEFAULTS)
    cycles = getattr(scene, "cycles", None)
    return {
        "filter_glossy": float(getattr(cycles, "blur_glossy", 1.0)),
        "caustics_reflective": bool(getattr(cycles, "caustics_reflective", True)),
        "caustics_refractive": bool(getattr(cycles, "caustics_refractive", True)),
    }


def integrator_knobs(settings, scene) -> dict[str, object]:
    """The integrator knobs of ``settings``, by socket name.

    Args:
        settings: ``scene.painterly``, the add-on's render settings.
        scene: the Blender scene, for its frame number when ``seed_per_frame`` is on.

    Returns:
        One entry per ``PainterlyIntegrator`` socket, read from the generated property of that
        name. A vector socket becomes a tuple, because ``set_integrator`` takes a 3-sequence and a
        ``FloatVectorProperty`` is not one (T3.15). SPEC §8: with ``seed_per_frame`` on, the
        add-on adds the frame number to ``seed``; the socket ``seed_per_frame`` itself is only a
        record of that choice, the core does not add anything.
    """
    knobs: dict[str, object] = {}
    for socket in _painterly.integrator_sockets():
        value = getattr(settings, socket["name"])
        knobs[socket["name"]] = tuple(value) if socket["type"] == "vector" else value
    if settings.seed_per_frame:
        knobs["seed"] = int(settings.seed) + int(scene.frame_current)
    knobs.update(light_path_knobs(settings, scene))
    return knobs


def _set_integrator(core_scene, settings, scene, *, reference_mode: bool) -> None:
    """Set every integrator socket of ``core_scene`` from ``settings``.

    The user's values go first; in reference mode :func:`sync.reference.apply_reference_knobs`
    overwrites the smallpaint-unit ones afterwards, so a reference render is the reference look
    whatever the user set. Every other knob keeps the user's value (SPEC §9).
    """
    knobs = integrator_knobs(settings, scene)
    if reference_mode:
        knobs.update(reference.apply_reference_knobs())
    core_scene.set_integrator(**knobs)


def _map_radiance(settings, sums, passes_done: int) -> np.ndarray:
    """SPEC §8's film mapping of radiance sums, the one the Combined pass uses.

    In ``blender`` units the output mode does not apply: the film writes ``L / emission_gain ·
    exposure`` (SPEC §8). The reference scene is always in smallpaint units (SPEC §9), so the
    emission gain read here is the one the core rendered with. The F12 loop, its data passes
    (V1X-PASSES) and the viewport (V1X-VIEWPORT, through :func:`film_rgba`) share this mapping.

    Args:
        settings: ``scene.painterly``, for the units, the output mode, the emission gain and the
            exposure.
        sums: (H, W, 3) radiance sums over ``passes_done`` passes.
        passes_done: the number of passes ``sums`` covers, at least 1.

    Returns:
        The (H, W, 4) float32 RGBA pixels in the core's row order.
    """
    if properties.effective_units(settings) == properties.UNITS_BLENDER:
        return film.blender_linear(sums, passes_done, settings.emission_gain, settings.exposure)
    if settings.output_mode == "scene_linear":
        return film.scene_linear(sums, passes_done, settings.exposure)
    return film.display_referred(sums, passes_done)


def film_rgba(settings, sums, passes_done: int) -> np.ndarray:
    """Map the radiance sums to the Combined pass's pixels, in Blender's row order.

    The viewport's image (V1X-VIEWPORT): :func:`_map_radiance` in Blender's row order, as
    :func:`_set_pass` writes the Combined pass of the F12 loop.

    Args:
        settings: ``scene.painterly`` (see :func:`_map_radiance`).
        sums: the (H, W, 3) float64 radiance sums of ``Session.combined()``.
        passes_done: the number of passes ``sums`` covers, at least 1.

    Returns:
        A C-contiguous (H, W, 4) float32 scene-linear image, bottom row first (Blender's order).
    """
    return np.ascontiguousarray(
        film.to_blender_rows(_map_radiance(settings, sums, passes_done)), np.float32
    )


def film_error(settings) -> str | None:
    """The reason the film has no image to write, or ``None``.

    SPEC §8: blender units write ``L / emission_gain · exposure``, so a gain that is not positive
    has no image (SPEC §6, §8).
    """
    if (
        properties.effective_units(settings) == properties.UNITS_BLENDER
        and settings.emission_gain <= 0.0
    ):
        return (
            f"Painterly: blender units divide by the emission gain, which must be above 0, not "
            f"{settings.emission_gain:g}; set the emission gain or use smallpaint units"
        )
    return None


def _set_pass(result, name: str, pixels: np.ndarray) -> None:
    """Write (H, W, C) ``pixels`` in the core's row order into the render pass ``name``."""
    rect = result.layers[0].passes[name].rect
    rect.foreach_set(np.ascontiguousarray(film.to_blender_rows(pixels), np.float32).ravel())


def _write_result(engine, result, settings, sums, passes_done: int) -> None:
    """Map ``sums`` to the Combined pass and hand the result to Blender.

    Args:
        engine: the ``bpy.types.RenderEngine`` instance.
        result: the render result of ``engine.begin_result``.
        settings: ``scene.painterly`` (see :func:`_map_radiance`).
        sums: the (H, W, 3) float64 radiance sums of ``Session.combined()``.
        passes_done: the number of passes ``sums`` covers, at least 1.
    """
    _set_pass(result, COMBINED_PASS, _map_radiance(settings, sums, passes_done))
    engine.update_result(result)


def data_pass_pixels(data_pass, core_session, settings, stats: SyncStats) -> np.ndarray:
    """The (H, W, C) float32 pixels of one data pass, in the core's row order (V1X-PASSES).

    Args:
        data_pass: a :class:`passes.DataPass` the session computed.
        core_session: the finished ``_painterly.Session``.
        settings: ``scene.painterly``, for the Emission pass's film mapping.
        stats: the sync's :class:`SyncStats`, for the ``pass_index`` maps.

    Returns:
        Depth with Cycles' miss value; Position, Normal and Diffuse Color as the core gives them;
        Emission through the Combined pass's film mapping of one pass, without alpha; the two
        index passes mapped to Blender's ``pass_index``.
    """
    if data_pass.core_name is None:
        return film.index_pass(core_session.object_id(), stats.object_pass_indices)
    values = core_session.data_pass(data_pass.core_name)
    if data_pass.core_name == "depth":
        return film.depth_pass(values)
    if data_pass.core_name == "material_index":
        return film.index_pass(values, stats.material_pass_indices)
    if data_pass.core_name == "emission":
        return _map_radiance(settings, values, 1)[..., :3]
    return np.asarray(values, dtype=np.float32)


def render(engine, depsgraph) -> None:
    """Render one frame into a Render Result.

    Args:
        engine: the ``bpy.types.RenderEngine`` instance that asked for the render.
        depsgraph: Blender's dependency graph of the frame being rendered.
    """
    scene = depsgraph.scene
    settings = scene.painterly
    width, height = resolution(scene)

    # The render reports a film with no image and renders nothing (SPEC §6, §8).
    error = film_error(settings)
    if error is not None:
        engine.report({"ERROR"}, error)
        return

    # The data passes of the view layer (V1X-PASSES); the sync records their pass_index maps.
    # The reference scene has no Blender objects, so its maps stay empty and its indices are 0.
    data_passes = passes.enabled_data_passes(depsgraph.view_layer)
    stats = SyncStats()

    # The core scene: SPEC §9 in reference mode, the Blender scene otherwise (M5).
    if settings.reference_scene:
        if width != height:
            # SPEC §7: the smallpaint camera's GUI quirk (w scales the row term) is harmless only
            # for a square image, and build_smallpaint_scene takes one size.
            engine.report(
                {"ERROR"},
                f"Painterly: the reference scene needs a square image, but the render is "
                f"{width}x{height} px: set Resolution X and Y to the same value in Output "
                "Properties, or pick another preset",
            )
            return
        core_scene = _painterly.Scene()
        reference.build_smallpaint_scene(core_scene, size=width)
    else:
        try:
            core_scene = sync.build_scene(depsgraph, settings, width, height, stats)
        except (NotImplementedError, ValueError) as exc:
            # The sync's messages already start with "Painterly:".
            engine.report({"ERROR"}, str(exc))
            return

    _set_integrator(core_scene, settings, scene, reference_mode=settings.reference_scene)

    total = settings.passes
    session = _painterly.Session(core_scene, settings.threads)
    # The engine keeps the session too, so that `engine.free()` drops it and its destructor
    # cancels the render even if this function is left early (T3.14). The local name keeps it
    # alive for the loop below, which is what "keep a reference to it" means here: a dropped
    # Session is destroyed, which cancels its render.
    engine.session = session
    requests = passes.core_requests(data_passes)
    if requests:
        session.start(total, settings.batch, data_passes=requests)
    else:
        session.start(total, settings.batch)

    result = engine.begin_result(0, 0, width, height, layer=depsgraph.view_layer.name)

    # The passes already in the Combined pass. The first write of a poll covers a strictly larger
    # number, and `passes_done` only grows.
    written = 0
    error = ""
    while True:
        finished = session.wait(POLL_SECONDS)
        if engine.test_break():
            session.cancel()

        progress = session.progress()
        if progress["state"] == "error":
            error = progress["error"]
            break

        if progress["passes_done"] > written:
            # T3.14 publishes passes_done together with the buffers, so equal reads mean the sums
            # cover exactly p0 passes. A batch that finished between the reads makes them differ;
            # that write is skipped and the next poll retries.
            p0 = session.progress()["passes_done"]
            sums = session.combined()
            p1 = session.progress()["passes_done"]
            if p0 == p1:
                _write_result(engine, result, settings, sums, p0)
                written = p0
                engine.update_progress(p0 / total)
                engine.update_stats("", f"Pass {p0}/{total}")

        if finished:
            break

    if error:
        engine.report({"ERROR"}, f"Painterly: {error}")
        engine.end_result(result)
        return

    # The final write. It is the same pixels the last increase wrote when the loop reached the end
    # of the render, and it is the write that catches a batch the loop skipped; after the session
    # stops, its buffers never change again, so the sums and the pass count agree. A render that
    # finished no pass at all (a cancel during the first batch) has no mean radiance to map, so
    # the pass keeps the zeros Blender gave it.
    final = session.progress()["passes_done"]
    if final >= 1:
        # The data passes are computed before the first sample pass and published with it, so
        # they are complete whenever a pass is.
        for data_pass in data_passes:
            _set_pass(result, data_pass.name, data_pass_pixels(data_pass, session, settings, stats))
        _write_result(engine, result, settings, session.combined(), final)
    engine.end_result(result)
