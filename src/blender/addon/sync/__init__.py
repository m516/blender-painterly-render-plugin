# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Blender-scene sync: Blender's ``depsgraph`` → the core ``Scene`` (M5).

Mirrors Cycles' ``intern/cycles/blender/sync.py``: one function builds a core scene from the
evaluated Blender scene, and the render loop of :mod:`session` calls it once per frame. The
reference scene does not need it — :mod:`sync.reference` builds that one — so this is the
Blender-scene path only.

T5.1 builds the core scene and syncs its camera (:mod:`sync.camera`); T5.2 adds the geometry
(:mod:`sync.geometry`); T5.3 adds the lights (:mod:`sync.light`), the world (:mod:`sync.world`) and
the materials (:mod:`sync.material`).
"""

from __future__ import annotations

from dataclasses import dataclass

import _painterly
import numpy as np

from .camera import sync_camera
from .colour import colour_rows
from .geometry import GEOMETRY_TYPES, ObjectKey, SyncStats, _visible, object_key, sync_geometry
from .image import colour_config, end_sync
from .light import TYPE_LIGHT, sync_lights
from .material import DEFAULT_GREY, MaterialTable
from .world import sync_world


def build_scene(depsgraph, settings, width: int, height: int, stats: SyncStats | None = None):
    """Build the core ``Scene`` of the Blender scene that ``depsgraph`` holds.

    Args:
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        settings: ``scene.painterly``, the add-on's render settings.
        width: the image width in pixels.
        height: the image height in pixels.
        stats: where :func:`sync_geometry` and :func:`sync_lights` record the object ids and
            counts. A caller that needs them (T5.4) passes its own :class:`SyncStats`; ``None``
            (the render loop's case) uses a fresh one that is dropped when the function returns.

    Returns:
        A ``_painterly.Scene`` with the frame's camera and geometry.

    Raises:
        NotImplementedError: for a camera type the core has no equivalent for.
        ValueError: if the scene has no camera, ``spiral_frame`` is ``"object"`` with no spiral
            object set, or two instances share an object key.
    """
    scene_core = _painterly.Scene()
    try:
        sync_camera(scene_core, depsgraph, settings, width, height)
        sync_content(scene_core, depsgraph, settings, stats)
    finally:
        # A sync that stops early never reaches sync_world's end (ADDON-3), so the colour-space
        # cache is closed here too. Ending it twice is harmless.
        end_sync()
    return scene_core


def scene_time(scene) -> tuple[float, float]:
    """The scene's current time as ``(seconds, frame)``, for ``Scene.set_time`` (Scene Time).

    The frame is the subframe-aware frame, ``frame_current + frame_subframe``, which is what
    Cycles' ``BKE_scene_frame_get`` returns (``blender/sync.cpp:598-604``). The seconds are
    Blender's ``FRA2TIME`` of that frame: ``(frs_sec_base * frame) / frs_sec``, with ``frs_sec``
    the render frame rate ``fps`` and ``frs_sec_base`` its ``fps_base`` (``render.fps`` and
    ``render.fps_base``). That is ``frame / (fps / fps_base)``, the form of the binding proposal
    (docs/proposals/binding-revision-3-scene-time.md). The product is taken in Blender's operand
    order. The macro itself is in Blender's source (``source/blender``), which the vendored tree
    does not carry, so this is the definition the proposal states and Cycles relies on.

    Args:
        scene: a ``bpy.types.Scene``.

    Returns:
        ``(seconds, frame)``, both floats.
    """
    render = scene.render
    frame = float(scene.frame_current) + float(scene.frame_subframe)
    seconds = (float(render.fps_base) * frame) / float(render.fps)
    return seconds, frame


def sync_content(scene_core, depsgraph, settings, stats: SyncStats | None = None) -> None:
    """Add everything but the camera to ``scene_core``: geometry, materials, lights and world.

    :func:`build_scene` calls it after the scene camera; the viewport (V1X-VIEWPORT) calls it on
    its persistent scene after ``clear()`` and sets the view's camera itself.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        depsgraph: Blender's evaluated dependency graph.
        settings: ``scene.painterly``, the add-on's render settings.
        stats: as for :func:`build_scene`.

    Raises:
        ValueError: if two instances share an object key.
    """
    if stats is None:
        stats = SyncStats()

    # V1X-COLOUR-ROWS: the working space's colour rows, every sync (clear() resets them, and the
    # viewport clears its scene before it calls this). Without PyOpenColorIO (painterly's project
    # venv, which has bpy but no OCIO module) the scene keeps the textbook rows, as a Cycles build
    # without OCIO does (util/colorspace.cpp:739).
    try:
        config = colour_config()
    except RuntimeError:
        config = None
    if config is not None:
        xyz_to_rgb, rec709_to_rgb = colour_rows(config)
        scene_core.set_colour_rows(xyz_to_rgb, rec709_to_rgb)

    # V1X-NODES batch 32: the scene's time for Scene Time, every sync (Cycles' sync_scene_attributes
    # runs on every sync too). The viewport also sets it on a frame change (viewport.py).
    scene_core.set_time(*scene_time(depsgraph.scene))

    materials = MaterialTable(scene_core, stats=stats)
    sync_geometry(scene_core, depsgraph, materials.material_index_of, stats)
    sync_lights(scene_core, depsgraph, settings, stats)
    # One images dict per sync (N10 rulings): a shared image is added once, by either caller.
    sync_world(
        scene_core,
        depsgraph.scene,
        depsgraph.view_layer.world_override,
        stats=stats,
        images=materials.images,
    )


@dataclass
class SyncedInstance:
    """One instance of the depsgraph, as a sync put it into the core scene (V1X-VIEWPORTEDITS).

    Attributes:
        kind: ``"geometry"`` for a mesh object, ``"light"`` for a point, spot, area or sun light.
        name: the object's name.
        matrix: the instance's world matrix, a float64 4x4 copy taken during the iteration.
        index: the core object index of a geometry instance (what ``add_object`` returned), or
            ``None`` for a light, and for a geometry instance the sync skipped (no mesh data).
    """

    kind: str
    name: str
    matrix: np.ndarray
    index: int | None


def synced_instances(depsgraph, indices: dict[ObjectKey, int] | None = None) -> dict:
    """The visible geometry and light instances of ``depsgraph``, by :data:`ObjectKey`.

    The same filter as :func:`sync_geometry` and :func:`sync_lights` applies: a geometry object of
    :data:`GEOMETRY_TYPES` and a light, each visible for the render. Another object type, a hidden
    instance or a camera is not listed, and a change to it cannot change the core scene's content
    (the viewport re-syncs the view's camera on its own).

    Args:
        depsgraph: the evaluated dependency graph the scene was (or is being) synced from.
        indices: the core object index of each geometry instance, from the sync's
            :attr:`SyncStats.object_indices`. ``None`` leaves every index ``None``, which is what a
            snapshot of the current state needs: the indices are the ones recorded at the sync.

    Returns:
        A dict from :data:`ObjectKey` to :class:`SyncedInstance`.

    Raises:
        ValueError: as :func:`sync.geometry.object_key` does, for an instance with no parent.
    """
    records: dict = {}
    for inst in depsgraph.object_instances:
        obj = inst.object
        if obj.type in GEOMETRY_TYPES:
            kind = "geometry"
        elif obj.type == TYPE_LIGHT:
            kind = "light"
        else:
            continue
        if not _visible(inst, depsgraph):
            continue
        key = object_key(inst)
        index = indices.get(key) if (indices is not None and kind == "geometry") else None
        records[key] = SyncedInstance(
            kind, obj.name, np.array(inst.matrix_world, dtype=np.float64), index
        )
    return records


def provisional_material_index_of(scene_core):
    """The T5.2 provisional material mapper: every material becomes one grey diffuse material.

    A helper kept only for the T5.2 geometry tests (``tests/blender/test_sync_geometry.py``), which
    pin its behaviour. :func:`build_scene` does not use it; T5.3's :class:`MaterialTable` replaced
    it.

    Args:
        scene_core: the ``_painterly.Scene`` the materials are added to.

    Returns:
        A function ``material -> int`` that returns the index of one grey diffuse material, adding
        it on the first call.
    """
    material: int | None = None

    def material_index_of(_material) -> int:
        nonlocal material
        if material is None:
            material = scene_core.add_material(lobes=[("diffuse", DEFAULT_GREY, 0.0)])
        return material

    return material_index_of
