# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Blender-scene sync: Blender's ``depsgraph`` → the core ``Scene`` (M5).

Mirrors Cycles' ``intern/cycles/blender/sync.py``: one function builds a core scene from the
evaluated Blender scene, and the render loop of :mod:`session` calls it once per frame. The
reference scene does not need it — :mod:`sync.reference` builds that one — so this is the
Blender-scene path only.

T5.1 builds the core scene and syncs its camera (:mod:`sync.camera`); T5.2 adds the geometry
(:mod:`sync.geometry`); T5.3 adds the lights, the world and the materials.
"""

from __future__ import annotations

import _painterly

from .camera import sync_camera
from .geometry import SyncStats, sync_geometry

# Blender's default material grey: the material the provisional mapper gives every material until
# T5.3's MaterialTable reads the node tree. It is Blender's own ``Material.diffuse_color`` default
# (0.8, 0.8, 0.8, 1.0), and T5.3 uses the same grey for a material it cannot read.
DEFAULT_GREY = (0.8, 0.8, 0.8)


def build_scene(depsgraph, settings, width: int, height: int, stats: SyncStats | None = None):
    """Build the core ``Scene`` of the Blender scene that ``depsgraph`` holds.

    Args:
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        settings: ``scene.painterly``, the add-on's render settings.
        width: the image width in pixels.
        height: the image height in pixels.
        stats: where :func:`sync_geometry` records the object ids and counts. A caller that needs
            them (T5.4) passes its own :class:`SyncStats`; ``None`` (the render loop's case) uses
            a fresh one that is dropped when the function returns.

    Returns:
        A ``_painterly.Scene`` with the frame's camera and geometry.

    Raises:
        NotImplementedError: for a camera type the core has no equivalent for.
        ValueError: if the scene has no camera, ``spiral_frame`` is ``"object"`` with no spiral
            object set, or two instances share an object key.
    """
    if stats is None:
        stats = SyncStats()

    scene_core = _painterly.Scene()
    sync_camera(scene_core, depsgraph, settings, width, height)
    sync_geometry(scene_core, depsgraph, provisional_material_index_of(scene_core), stats)
    return scene_core


def provisional_material_index_of(scene_core):
    """The pre-T5.3 material mapper: every material becomes one grey diffuse material.

    T5.3 replaces this with ``MaterialTable.material_index_of``. Until then every material maps to
    the same core material, so a scene renders as flat Blender grey.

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
