# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's evaluated geometry → the core meshes and objects (T5.2).

Mirrors Cycles' ``intern/cycles/blender/object.cpp`` and ``mesh.cpp``: every instance that
``Depsgraph.object_instances`` yields becomes one core object, and the mesh data behind it is
exported once and shared by all the objects that reference it.

- An **object** is an instance: a real object, or a duplicate that a collection, particle or
  geometry-nodes instancer made of one. :func:`object_key` names it the way Cycles' ``ObjectKey``
  does (``blender/id_map.h``): by the object itself, or by parent, object and persistent id.
- A **mesh** is exported once per :func:`_mesh_key`: its original datablock, the scene material of
  each of its slots, and, for an object with a modifier stack, the object itself. A linked
  duplicate costs one ``to_mesh`` and one ``add_mesh``, and several ``add_object`` calls.
- The arrays go through ``foreach_get`` into preallocated numpy arrays of the exact dtype the
  binding accepts (``_painterly.pyi``). A dtype that differs even in signedness takes Blender's
  slow per-element path instead of the memcpy one, which is the difference the plan's
  1M-triangle target measures.

The object-id counter is ``len(stats.object_ids)``: it starts at 0 for an empty
:class:`SyncStats`, and T5.3's lights continue it, so a geometry id never repeats a light's.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from .material import WarnOnce

if TYPE_CHECKING:
    from _painterly import Scene

# How many floats one point of the core's float32 geometry arrays takes (``_painterly.pyi``:
# ``vertices`` is (V, 3) and ``corner_normals`` (T, 3, 3)).
POINT_FLOATS = 3

# How many corners one core triangle has (``_painterly.pyi``: ``triangles`` is (T, 3)).
TRIANGLE_CORNERS = 3

# Blender's ``Object.type`` for the one geometry type whose evaluated data is a mesh already
# (``DNA_object_types.h``). Every other type goes through ``Object.to_mesh``.
TYPE_MESH = "MESH"

# The ``Object.type`` values :func:`sync_geometry` exports: the types whose evaluated data
# ``Object.to_mesh`` turns into a triangulatable mesh (Cycles' ``object_can_have_geometry`` lists
# the same ones). A light, camera, empty, armature, lattice or speaker has no render geometry of
# its own, and T5.3 syncs lights, so these are skipped silently.
GEOMETRY_TYPES = frozenset({TYPE_MESH, "CURVE", "SURFACE", "META", "FONT"})

# The ``Object.type`` values that are geometry in Cycles but that the core cannot hold: hair
# (``CURVES``), point clouds and volumes. Blender 5.2's ``to_mesh`` refuses them, and the core has
# triangle meshes only, so they are skipped, with one warning per type naming one object (A6). The
# value is the name the warning gives the type.
UNSUPPORTED_TYPES = {"CURVES": "hair", "POINTCLOUD": "point cloud", "VOLUME": "volume"}

# Blender also yields the mesh a non-mesh object generates (a curve's bevel, a text's glyphs) as
# a second, ``is_instance`` entry of that same object. Its ``visible_get`` is false — Blender
# draws it as part of the object, not on its own — so the visibility test drops it and the object
# is exported once, from ``to_mesh``, as Cycles does.


ObjectKey = str | tuple[str, str, tuple[int, ...]]
"""The key of one synced instance.

A real object is its name. An instanced duplicate shares its object name with every other
duplicate of the same datablock, so it is ``(parent name, object name, persistent id)``, which is
Cycles' ``ObjectKey``. A ``str`` never equals a ``tuple``, so the two kinds cannot collide.
"""


@dataclass
class SyncStats:
    """What one sync put into the core scene, and how long it took.

    Attributes:
        objects: the number of core objects added (the instances the sync kept).
        meshes: the number of ``add_mesh`` calls, which deduplication reduces to the number of
            distinct evaluated meshes.
        triangles: the total number of triangles those meshes hold, counted once per mesh.
        seconds: the wall time of the :func:`sync_geometry` calls that filled this object,
            accumulated, in seconds.
        object_ids: the core ``object_id`` of every synced instance, by :data:`ObjectKey`. T5.3's
            lights continue the counter this dict's length gives.
        warnings: one entry per node-graph fallback to the constant mapping (BRIEF.md:230-232).
    """

    objects: int = 0
    meshes: int = 0
    triangles: int = 0
    seconds: float = 0.0
    object_ids: dict[ObjectKey, int] = field(default_factory=dict)
    # one entry per fallback (BRIEF.md:230-232)
    warnings: list[str] = field(default_factory=list)


def object_key(inst) -> ObjectKey:
    """The :data:`ObjectKey` of one ``Depsgraph.object_instances`` entry.

    Args:
        inst: a ``bpy.types.DepsgraphObjectInstance``. Its ``persistent_id`` is read here, inside
            the iteration it belongs to.

    Returns:
        ``inst.object.name`` for a real object, else
        ``(inst.parent.name, inst.object.name, tuple(inst.persistent_id))``.

    Raises:
        ValueError: if the entry is an instance but has no parent, which is not a state Blender
            produces and would make the key ambiguous.
    """
    if not inst.is_instance:
        return inst.object.name
    if inst.parent is None:
        raise ValueError(
            f"Painterly: the instance {inst.object.name!r} has no parent object; "
            "an instance is keyed by its parent, its object and its persistent id"
        )
    return (inst.parent.name, inst.object.name, tuple(inst.persistent_id))


def _visible(inst, depsgraph) -> bool:
    """Whether the object of one instance is visible for the render.

    ``Object.visible_get`` reads the *evaluated* view layer's settings when it is given one, and
    the entry's own object is evaluated already: with ``depsgraph.view_layer_eval`` it reports
    ``hide_viewport`` and a viewport ``hide_set``, the visibility the render uses. Without a view
    layer it would test the window's viewport instead, which is not what a render means.

    ``hide_render`` is checked separately, because ``visible_get`` does not report it. An instance
    is also hidden when its parent — the instancer — is, as Cycles' ``object_ray_visibility``
    combines the two (``blender/object.cpp``); the render depsgraph drops such an instance itself,
    but a viewport depsgraph does not, and the sync must behave the same in both.

    Args:
        inst: one ``Depsgraph.object_instances`` entry.
        depsgraph: the depsgraph the entry came from, for its evaluated view layer.

    Returns:
        True if the instance is rendered.
    """
    if inst.object.hide_render:
        return False
    if inst.parent is not None and inst.parent.hide_render:
        return False
    return inst.object.visible_get(view_layer=depsgraph.view_layer_eval)


def _foreach_get(collection, attribute: str, array: np.ndarray) -> None:
    """Read one attribute of ``collection`` into ``array`` with Blender's ``foreach_get``.

    Every geometry read of :func:`_mesh_arrays` goes through this one function, so a test can
    check the dtype each attribute is read with (the fast path needs the exact dtype).

    Args:
        collection: a Blender collection of the mesh, e.g. ``mesh.vertices``.
        attribute: the property name to read, e.g. ``"co"``.
        array: the preallocated numpy array to fill; its dtype is the one Blender is asked for.
    """
    collection.foreach_get(attribute, array)


def _mesh_arrays(mesh) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The four geometry arrays of ``mesh``, in the core's exact dtypes.

    Every ``foreach_get`` writes straight into a preallocated array of the dtype the core takes
    (``_painterly.pyi``), with no intermediate array and no cast copy: ``co`` float32;
    ``loop_triangles``' ``vertices`` and ``loops`` uint32; its ``material_index`` int32 (a signed
    property, so int32 is its fast path); ``corner_normals``' ``vector`` float32.

    Args:
        mesh: an evaluated ``Mesh``.

    Returns:
        ``(vertices, triangles, triangle_material_index, corner_normals)``: the (V, 3) float32
        vertex coordinates, the (T, 3) uint32 vertex indices, the (T,) int32 per-triangle
        material slot indices (the mesh's own slots, not the scene's), and the (T, 3, 3) float32
        corner normals gathered through the triangles' loops.
    """
    mesh.calc_loop_triangles()
    vertices = np.empty(len(mesh.vertices) * POINT_FLOATS, dtype=np.float32)
    _foreach_get(mesh.vertices, "co", vertices)

    triangles = mesh.loop_triangles
    triangle_count = len(triangles)
    loop_indices = np.empty(triangle_count * TRIANGLE_CORNERS, dtype=np.uint32)
    _foreach_get(triangles, "loops", loop_indices)
    vertex_indices = np.empty(triangle_count * TRIANGLE_CORNERS, dtype=np.uint32)
    _foreach_get(triangles, "vertices", vertex_indices)
    material_index = np.empty(triangle_count, dtype=np.int32)
    _foreach_get(triangles, "material_index", material_index)

    corner_normals = np.empty(len(mesh.corner_normals) * POINT_FLOATS, dtype=np.float32)
    _foreach_get(mesh.corner_normals, "vector", corner_normals)

    # ``np.take`` along the row axis is the gather: the same array as the equivalent fancy index,
    # through numpy's contiguous-axis path rather than a per-index gather.
    per_loop_normals = corner_normals.reshape(-1, POINT_FLOATS)
    gathered = np.take(per_loop_normals, loop_indices, axis=0)
    return (
        vertices.reshape(-1, POINT_FLOATS),
        vertex_indices.reshape(-1, TRIANGLE_CORNERS),
        material_index,
        gathered.reshape(-1, TRIANGLE_CORNERS, POINT_FLOATS),
    )


def _slot_scene_indices(obj, material_index_of) -> np.ndarray:
    """The scene material index of each material slot of ``obj``, in slot order.

    A slot's material is the object's own when the slot's link is ``OBJECT`` and the data block's
    otherwise, which ``obj.material_slots`` resolves. An object with no slots uses its data block's
    material list, and a data block with no materials has one empty slot, which is passed on as
    ``None``: T5.3's ``MaterialTable`` maps that to Blender's default grey.

    Each slot is mapped once, so a caching mapper (T5.3's ``MaterialTable``) is asked once per slot.

    Args:
        obj: the evaluated object the mesh is exported for.
        material_index_of: ``material -> scene material index``.

    Returns:
        The (S,) int32 scene material indices, one per slot, where S is at least 1.
    """
    materials = [slot.material for slot in obj.material_slots]
    if not materials:
        materials = list(getattr(obj.original.data, "materials", ())) or [None]
    indices = np.zeros(len(materials), dtype=np.int32)
    for slot, material in enumerate(materials):
        indices[slot] = material_index_of(material)
    return indices


def _mesh_key(obj, key: ObjectKey, scene_indices: np.ndarray) -> tuple:
    """The deduplication key of the core mesh that ``obj`` exports to.

    Two instances share a core mesh when their keys are equal, which is when they would export the
    same arrays:

    - the original data block (``obj.original.data``), which is the same object for every linked
      duplicate. It is the block itself, not its name, so it is never confused with another block
      of the same name in a linked library, and it lives for the whole sync, so it is never
      confused with a freed temporary. Blender's ``to_mesh`` result is a new wrapper each time, so
      its ``id()`` would not identify the mesh;
    - the scene material index of each slot (:func:`_slot_scene_indices`), because the triangles'
      materials are mapped through them: an object that links a different material at object level
      maps different materials and gets its own mesh (Cycles re-syncs a mesh whose used shaders
      differ, ``blender/geometry.cpp``);
    - the object's :data:`ObjectKey`, but only when the object has a modifier stack. A stack can
      change the evaluated geometry away from its data block's, so such an object is its own key.

    Args:
        obj: the evaluated object of the instance.
        key: the instance's :data:`ObjectKey`, from :func:`object_key`.
        scene_indices: the object's slot indices from :func:`_slot_scene_indices`.

    Returns:
        A hashable tuple.
    """
    return (
        obj.original.data,
        tuple(int(index) for index in scene_indices),
        key if obj.modifiers else None,
    )


def _triangle_materials(scene_indices: np.ndarray, slot_material_index: np.ndarray) -> np.ndarray:
    """The per-triangle scene material indices of one mesh.

    Blender stores a face's material as a slot index, and the slots belong to the object (a link
    to ``DATA`` means the mesh's own slot list). Cycles clamps a slot index into the shaders the
    object uses (``blender/mesh.cpp``, ``clamp_material_index``); the core has no such clamp, so
    the whole slot list is mapped.

    Args:
        scene_indices: the (S,) int32 scene material index of each slot, from
            :func:`_slot_scene_indices`.
        slot_material_index: the (T,) int32 slot indices of the triangles.

    Returns:
        The (T,) int32 scene material indices.
    """
    # A slot index outside the slot list cannot occur for an evaluated mesh, but the lookup array
    # must not be indexed out of bounds if it does: clamp it the way Cycles does.
    return scene_indices[np.clip(slot_material_index, 0, len(scene_indices) - 1)]


def sync_geometry(scene_core: Scene, depsgraph, material_index_of, stats: SyncStats) -> None:
    """Add the depsgraph's meshes and objects to ``scene_core``, and fill ``stats``.

    The instances are visited in ``depsgraph.object_instances`` order, which is the order of the
    object ids. Each instance's ``matrix_world`` is copied while the entry is valid; the entry is
    only valid during the iteration. A hair, point-cloud or volume object is skipped, and each such
    type is reported once through a :class:`WarnOnce`, naming one visible object of that type.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        material_index_of: ``material -> scene material index``, called once per material slot of
            each instance. :func:`sync.build_scene` passes ``MaterialTable.material_index_of``
            (T5.3), which caches, so a material is mapped to one index.
        stats: the :class:`SyncStats` to fill. Its ``object_ids`` give the object-id counter, so
            a caller that syncs several things into one scene passes the same object.

    Returns:
        None. The counts and the wall time are added to ``stats``.
    """
    start = time.perf_counter()

    # Core mesh id by :func:`_mesh_key`. A key is looked up before ``to_mesh`` is called, so each
    # distinct mesh is evaluated once, however many instances share it.
    mesh_ids: dict[tuple, int] = {}
    unsupported: dict[str, str] = {}
    objects = 0
    meshes = 0
    triangles = 0

    for inst in depsgraph.object_instances:
        obj = inst.object
        if obj.type not in GEOMETRY_TYPES:
            if obj.type in UNSUPPORTED_TYPES and _visible(inst, depsgraph):
                unsupported.setdefault(obj.type, obj.name)
            continue
        if not _visible(inst, depsgraph):
            continue
        # Only valid inside the iteration, so it is copied before anything else happens. Blender
        # hands matrices out in Fortran order (mathutils is column-major), and ``add_object``
        # takes a C-contiguous row-major array (``_painterly.pyi``).
        matrix_world = np.ascontiguousarray(inst.matrix_world, dtype=np.float32)
        key = object_key(inst)
        if key in stats.object_ids:
            raise ValueError(f"Painterly: the object key {key!r} was synced twice")

        scene_indices = _slot_scene_indices(obj, material_index_of)
        mesh_key = _mesh_key(obj, key, scene_indices)
        mesh_id = mesh_ids.get(mesh_key)
        if mesh_id is None:
            # A mesh object's evaluated mesh is its own; every other type's is a temporary
            # ``to_mesh`` result, released again once it is exported.
            owned_mesh = obj.type != TYPE_MESH
            mesh = obj.to_mesh() if owned_mesh else obj.data
            try:
                if mesh is None:
                    continue
                vertices, triangle_indices, slot_material_index, corner_normals = _mesh_arrays(mesh)
                triangle_materials = _triangle_materials(scene_indices, slot_material_index)
                mesh_id = scene_core.add_mesh(
                    vertices, triangle_indices, triangle_materials, corner_normals
                )
                mesh_ids[mesh_key] = mesh_id
                meshes += 1
                triangles += len(triangle_materials)
            finally:
                if owned_mesh:
                    obj.to_mesh_clear()

        object_id = len(stats.object_ids)
        scene_core.add_object(mesh_id, matrix_world, object_id=object_id)
        stats.object_ids[key] = object_id
        objects += 1

    warn = WarnOnce()
    for object_type, name in unsupported.items():
        warn(
            f"Painterly: the {UNSUPPORTED_TYPES[object_type]} object {name!r} is not synced; "
            "the core has triangle meshes only, so every object of this type is skipped"
        )

    stats.objects += objects
    stats.meshes += meshes
    stats.triangles += triangles
    stats.seconds += time.perf_counter() - start
