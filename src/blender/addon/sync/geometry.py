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

import math
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from .decimal import decimal_value, decimal_vector
from .material import WarnOnce

if TYPE_CHECKING:
    from _painterly import Scene

# How many floats one point of the core's float32 geometry arrays takes (``_painterly.pyi``:
# ``vertices`` is (V, 3) and ``corner_normals`` (T, 3, 3)).
POINT_FLOATS = 3

# How many corners one core triangle has (``_painterly.pyi``: ``triangles`` is (T, 3)).
TRIANGLE_CORNERS = 3
# The two vertices of an edge (MeshEdge.vertices).
EDGE_VERTS = 2

# How many floats one texture coordinate takes (``_painterly.pyi``: ``corner_uvs`` is (T, 3, 2)).
UV_FLOATS = 2

# Cycles maps the texture-space box onto [0, 1]^3 (``intern/cycles/blender/util.h:532-555``): per
# axis ``size = 0.5 / texspace_size``, and ``loc = texspace_location * size - 0.5``. The 0.5 is that
# mapping's definition (half a unit of the unit cube), not a tuned value. It is float32, the type
# Cycles computes the Generated coordinates in.
TEXSPACE_HALF = np.float32(0.5)

# Blender's ``Mesh.normals_domain`` of a mesh whose faces are all flat (``'FACE'``). Cycles makes
# every triangle of such a mesh flat when the mesh has no per-face smooth attribute
# (``intern/cycles/blender/mesh.cpp:742-752``).
NORMALS_DOMAIN_FACE = "FACE"

# Blender's ``Object.type`` for the one geometry type whose evaluated data is a mesh already
# (``DNA_object_types.h``). Every other type goes through ``Object.to_mesh``.
TYPE_MESH = "MESH"

# The ``Object.type`` values :func:`sync_geometry` exports: the types whose evaluated data
# ``Object.to_mesh`` turns into a triangulatable mesh (Cycles' ``object_can_have_geometry`` lists
# the same ones). A light, camera, empty, armature, lattice or speaker has no render geometry of
# its own, and T5.3 syncs lights, so these are skipped silently.
GEOMETRY_TYPES = frozenset({TYPE_MESH, "CURVE", "SURFACE", "META", "FONT"})

# The value of ``painterly.shape`` (``properties.py``, V1X-EXACT-02) that makes a mesh object an
# analytic sphere (SPEC §5): no triangles, the centre at the object's location, the radius of
# ``painterly.sphere_radius``. The string is the property's identifier; this module does not import
# ``properties``, which needs ``bpy``.
SHAPE_SPHERE = "SPHERE"
# The value that makes a mesh object an analytic plane ``n.p + d = 0`` (SPEC §5, V1X-EXACT-03).
SHAPE_PLANE = "PLANE"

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
        object_indices: the core object index of every synced geometry instance, by
            :data:`ObjectKey`: the index ``add_object`` returned, which ``set_object_transform``
            and ``remove_object`` take (V1X-VIEWPORTEDITS). Lights are not listed.
        warnings: one entry per node-graph fallback to the constant mapping (BRIEF.md:230-232).
        object_pass_indices: the Blender ``Object.pass_index`` of every synced geometry object, by
            core ``object_id``, for the Object Index pass (V1X-PASSES; Cycles'
            ``blender/object.cpp:332``). Lights have no entry: Cycles writes no data pass on a
            light.
        material_pass_indices: the Blender ``Material.pass_index`` of every core material the
            :class:`~sync.material.MaterialTable` added for a material datablock, by core material
            index, for the Material Index pass (Cycles' ``blender/shader.cpp:1694``).
    """

    objects: int = 0
    meshes: int = 0
    triangles: int = 0
    seconds: float = 0.0
    object_ids: dict[ObjectKey, int] = field(default_factory=dict)
    object_indices: dict[ObjectKey, int] = field(default_factory=dict)
    # one entry per fallback (BRIEF.md:230-232)
    warnings: list[str] = field(default_factory=list)
    object_pass_indices: dict[int, int] = field(default_factory=dict)
    material_pass_indices: dict[int, int] = field(default_factory=dict)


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


# Cycles' object Random ID (R10, V1X-OBJINFO), ported from the vendored util/hash.h. Python ints
# are unbounded, so each step is reduced to 32 bits, as uint arithmetic wraps.
_UINT32_MASK = 0xFFFFFFFF
# util/hash.h:131, hash_uint2's seed: 0xdeadbeef + (2 << 2) + 13.
_HASH_SEED_2 = (0xDEADBEEF + (2 << 2) + 13) & _UINT32_MASK


def _rot(x: int, k: int) -> int:
    """``rot(x, k)`` of util/hash.h:82: a 32-bit rotate left."""
    return ((x << k) | (x >> (32 - k))) & _UINT32_MASK


def _final(a: int, b: int, c: int) -> tuple[int, int, int]:
    """The ``final(a, b, c)`` macro of util/hash.h:107-124, one step at a time."""
    c ^= b
    c = (c - _rot(b, 14)) & _UINT32_MASK
    a ^= c
    a = (a - _rot(c, 11)) & _UINT32_MASK
    b ^= a
    b = (b - _rot(a, 25)) & _UINT32_MASK
    c ^= b
    c = (c - _rot(b, 16)) & _UINT32_MASK
    a ^= c
    a = (a - _rot(c, 4)) & _UINT32_MASK
    b ^= a
    b = (b - _rot(a, 14)) & _UINT32_MASK
    c ^= b
    c = (c - _rot(b, 24)) & _UINT32_MASK
    return a, b, c


def cycles_hash_uint2(kx: int, ky: int) -> int:
    """Cycles' ``hash_uint2(kx, ky)`` (util/hash.h:139-150) for two 32-bit unsigned values."""
    a = b = c = _HASH_SEED_2
    b = (b + ky) & _UINT32_MASK
    a = (a + kx) & _UINT32_MASK
    _, _, c = _final(a, b, c)
    return c


def cycles_hash_string(name: str) -> int:
    """Cycles' ``hash_string(str)`` (util/hash.h:637-647) of a name's UTF-8 bytes.

    The C loop reads a ``char``, which is signed on the platforms Blender builds for, so a byte
    of 0x80 and above enters the hash as the negative value it has as a char.
    """
    i = 0
    for byte in name.encode("utf-8"):
        c = byte - 256 if byte >= 0x80 else byte
        i = (i * 37 + c) & _UINT32_MASK
    return i


# The seed of Cycles' hash_uint (util/hash.h:131): 0xdeadbeef + (1 << 2) + 13.
_HASH_SEED_1 = (0xDEADBEEF + (1 << 2) + 13) & _UINT32_MASK
# FLT_EPSILON, the tolerance of the duplicate test of Cycles' attr_create_pointiness (mesh.cpp).
_FLT_EPSILON = float(np.finfo(np.float32).eps)


def cycles_hash_uint(k: int) -> int:
    """Cycles' ``hash_uint(kx)`` (util/hash.h:126-137) of one 32-bit unsigned value."""
    a = b = c = _HASH_SEED_1
    a = (a + k) & _UINT32_MASK
    _, _, c = _final(a, b, c)
    return c


def cycles_hash_uint_to_float(k: int) -> np.float32:
    """Cycles' ``hash_uint_to_float(kx)`` (util/hash.h:192-195): ``uint_to_float_incl`` of the hash.

    The conversion is float32 arithmetic, as in the C code:
    ``(float)n * (1.0f / (float)0xFFFFFFFF)`` (util/hash.h:25-28).
    """
    scale = np.float32(1.0) / np.float32(_UINT32_MASK)
    return np.float32(cycles_hash_uint(k)) * scale


def _disjoint_set_roots(vertex_count: int, edges: np.ndarray) -> list[int]:
    """The root of each vertex after Cycles' DisjointSet joins the edges (util/disjoint_set.h).

    The joins are ``join(edge[0], edge[1])`` in the order of ``edges``, with union by rank and path
    compression, exactly as ``DisjointSet`` does, so the root of an island is the one Cycles hashes.

    Args:
        vertex_count: the number of vertices.
        edges: the (E, 2) vertex pairs of the mesh's edges, in Blender's order.

    Returns:
        The root of each vertex, a list of ``vertex_count`` ints.
    """
    parents = list(range(vertex_count))
    ranks = [0] * vertex_count

    def find(x: int) -> int:
        root = x
        while parents[root] != root:
            root = parents[root]
        while parents[x] != root:
            parent = parents[x]
            parents[x] = root
            x = parent
        return root

    for x, y in edges.tolist():
        x_root = find(x)
        y_root = find(y)
        if x_root == y_root:
            continue
        if ranks[x_root] < ranks[y_root]:
            x_root, y_root = y_root, x_root
        parents[y_root] = x_root
        if ranks[x_root] == ranks[y_root]:
            ranks[x_root] += 1
    return [find(v) for v in range(vertex_count)]


def random_per_island_values(
    triangles: np.ndarray, vertex_count: int, edges: np.ndarray
) -> np.ndarray:
    """The Random Per Island value of each triangle (mesh.cpp:573-600, the non-subdivided branch).

    Each triangle takes ``hash_uint_to_float`` of the root of its first vertex's island, where the
    islands are the connected components of ``edges`` (:func:`_disjoint_set_roots`). Triangles of
    one island share one value, and the value is a face attribute, so it is not interpolated.

    Args:
        triangles: the (T, 3) vertex indices of the mesh's triangles.
        vertex_count: the number of vertices.
        edges: the (E, 2) vertex pairs of the mesh's edges, in Blender's order.

    Returns:
        A (T,) float32 array.
    """
    roots = _disjoint_set_roots(vertex_count, edges)
    values = np.empty(len(triangles), dtype=np.float32)
    for index, corners in enumerate(triangles.tolist()):
        values[index] = cycles_hash_uint_to_float(roots[corners[0]])
    return values


def pointiness_values(
    positions: np.ndarray, vertex_normals: np.ndarray, edges: np.ndarray
) -> np.ndarray:
    """The Pointiness value of each vertex: Cycles' ``attr_create_pointiness`` (mesh.cpp:413-531).

    The port keeps Cycles' steps: vertices at the same position are welded to the first of them
    (the sort by coordinate sum and the FLT_EPSILON test), each welded vertex's normal is the
    normalized sum of its group's normals, and each original vertex's raw value is the angle, over
    pi, between its normal and the mean of its unit one-ring edge directions (the edges are the
    mesh's, each once). The raw values are then averaged over the one ring and its neighbours,
    ``data[v] = (raw[v] + sum of neighbours' raw) / (valence + 1)``, and each welded vertex copies
    its original's value.

    Args:
        positions: the (V, 3) vertex coordinates.
        vertex_normals: the (V, 3) vertex normals (Blender's ``vertex_normals``).
        edges: the (E, 2) vertex pairs of the mesh's edges, in Blender's order.

    Returns:
        A (V,) float32 array.
    """
    count = len(positions)
    pos = [tuple(np.float32(c) for c in row) for row in positions.tolist()]
    if count == 0:
        return np.zeros(0, dtype=np.float32)

    def coordinate_sum(v: int) -> np.float32:
        x, y, z = pos[v]
        return np.float32(np.float32(x + y) + z)

    # STEP 1: the welded original of each vertex. The sort is by coordinate sum; among equal
    # positions the higher index comes first (VertexAverageComparator).
    sums = [coordinate_sum(v) for v in range(count)]
    order = sorted(range(count), key=lambda v: (sums[v], -v))
    orig = list(range(count))
    tolerance = np.float32(3.0 * _FLT_EPSILON)
    for position, vert in enumerate(order):
        for other in order[position + 1 :]:
            if np.float32(sums[other] - sums[vert]) > tolerance:
                break
            delta = [np.float32(a - b) for a, b in zip(pos[other], pos[vert], strict=True)]
            length_sq = np.float32(
                np.float32(np.float32(delta[0] * delta[0]) + delta[1] * delta[1])
                + delta[2] * delta[2]
            )
            if length_sq < _FLT_EPSILON:
                orig[vert] = other
                break
    for vert in range(count):
        head = orig[vert]
        while head != orig[head]:
            head = orig[head]
        orig[vert] = head

    # STEP 2: the normal of each welded group, normalized, flushed to every duplicate.
    group_normal = [np.zeros(3, dtype=np.float32) for _ in range(count)]
    for vert in range(count):
        group_normal[orig[vert]] += np.asarray(vertex_normals[vert], dtype=np.float32)
    normal = [np.zeros(3, dtype=np.float32) for _ in range(count)]
    for vert in range(count):
        normal[vert] = _safe_normalize(group_normal[orig[vert]])

    # STEP 3: the raw value from the one ring, over the mesh's edges, each once (EdgeMap).
    edge_accum = [np.zeros(3, dtype=np.float32) for _ in range(count)]
    counter = [0] * count
    visited: set[tuple[int, int]] = set()
    for a, b in edges.tolist():
        v0, v1 = orig[a], orig[b]
        key = (min(v0, v1), max(v0, v1))
        if key in visited:
            continue
        visited.add(key)
        co0 = np.asarray(pos[v0], dtype=np.float32)
        co1 = np.asarray(pos[v1], dtype=np.float32)
        edge = _safe_normalize(co1 - co0)
        edge_accum[v0] += edge
        edge_accum[v1] += -edge
        counter[v0] += 1
        counter[v1] += 1
    raw = np.zeros(count, dtype=np.float32)
    for vert in range(count):
        if orig[vert] != vert or counter[vert] == 0:
            continue
        mean_edge = edge_accum[vert] / np.float32(counter[vert])
        cosine = float(np.clip(np.dot(normal[vert], mean_edge), -1.0, 1.0))
        raw[vert] = np.float32(np.arccos(cosine) / np.pi)

    # STEP 3 (blur): each one-ring neighbour's raw value, averaged over the valence plus one.
    data = raw.copy()
    counter = [0] * count
    visited = set()
    for a, b in edges.tolist():
        v0, v1 = orig[a], orig[b]
        key = (min(v0, v1), max(v0, v1))
        if key in visited:
            continue
        visited.add(key)
        data[v0] += raw[v1]
        data[v1] += raw[v0]
        counter[v0] += 1
        counter[v1] += 1
    for vert in range(count):
        data[vert] = np.float32(data[vert] / np.float32(counter[vert] + 1))

    # STEP 4: every welded vertex takes its original's value.
    return np.array([data[orig[vert]] for vert in range(count)], dtype=np.float32)


def _safe_normalize(vector: np.ndarray) -> np.ndarray:
    """Cycles' ``safe_normalize`` (util/math_float3.h:536-540): a zero vector stays zero."""
    length = np.float32(np.sqrt(np.float32(np.dot(vector, vector))))
    if length == 0.0:
        return vector.astype(np.float32)
    return (vector * (np.float32(1.0) / length)).astype(np.float32)


def object_random_id(inst, obj) -> int:
    """The Random ID that Cycles gives an object (scene/object.cpp, blender/object.cpp:337-350).

    An instance takes its duplicator's Random ID (``DepsgraphObjectInstance.random_id``, which is
    ``DupliObject::random_id``). A real object takes ``hash_uint2(hash_string(name), 0)``, where
    the name is the object's name without its ID prefix.

    Args:
        inst: the ``bpy.types.DepsgraphObjectInstance`` the object is synced from.
        obj: its ``bpy.types.Object``.

    Returns:
        An unsigned 32-bit int.
    """
    if inst.is_instance:
        return int(inst.random_id)
    return cycles_hash_uint2(cycles_hash_string(obj.name), 0)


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


def _texture_space(mesh) -> tuple[np.ndarray, np.ndarray]:
    """The texture-space ``loc`` and ``size`` of ``mesh``, as Cycles derives them.

    Cycles' ``intern/cycles/blender/util.h:532-555`` reads the mesh's ``texspace_location`` and
    ``texspace_size`` (the box's centre and half-size), then:

    - ``size = 0.5 / texspace_size`` per axis, where the axis is non-zero; a zero axis keeps 0;
    - ``loc = texspace_location * size - 0.5``, componentwise.

    Every operation is float32, in the order written, as Cycles' float3 arithmetic does it.

    Args:
        mesh: an evaluated ``Mesh``, whose texture space is its own (not its ``texture_mesh``).

    Returns:
        ``(loc, size)``: two (3,) float32 arrays.
    """
    location = np.array(mesh.texspace_location, dtype=np.float32)
    texspace = np.array(mesh.texspace_size, dtype=np.float32)
    size = texspace.copy()
    nonzero = texspace != 0
    size[nonzero] = TEXSPACE_HALF / texspace[nonzero]
    loc = location * size - TEXSPACE_HALF
    return loc, size


def _generated(vertices: np.ndarray, mesh) -> np.ndarray:
    """Blender's Generated coordinate of every vertex, in object space, as Cycles computes it.

    Cycles (``intern/cycles/blender/mesh.cpp:682-708``) gives each vertex
    ``generated = co * size - loc``, where ``co`` is the vertex position and ``size``, ``loc`` are
    :func:`_texture_space`. Derivation, with the box's centre ``c`` and half-size ``h``:

    - ``size = 0.5 / h`` and ``loc = c * size - 0.5``, so
      ``generated = co * (0.5 / h) - (c * (0.5 / h) - 0.5)``, which is ``(co - c) / (2h) + 0.5``
      in exact arithmetic: the box's low face maps to 0 and its high face to 1, and an
      axis of zero size stays at 0 in ``size`` and ``loc``.
    - The ORCO branch of ``mesh.cpp:693-696`` would take ``co = c + orco * h`` from the ORCO
      layer of ``vert_data``. Python exposes no such layer, so the vertex position is always
      ``co``; a mesh that has an ORCO layer in Cycles is therefore not matched here.

    The arithmetic is float32 in Cycles' order (``co * size``, then ``- loc``), so each step rounds
    once as Cycles' does; numpy's float32 operations are IEEE single precision with no fused
    multiply-add.

    Args:
        vertices: the (V, 3) float32 object-space vertex positions of ``mesh``.
        mesh: the evaluated ``Mesh`` the positions belong to.

    Returns:
        The (V, 3) float32 Generated coordinates, one per vertex.
    """
    loc, size = _texture_space(mesh)
    return vertices * size - loc


def _corner_uvs(mesh, loop_indices: np.ndarray) -> np.ndarray | None:
    """The active render UV map of ``mesh``, one pair per corner of each loop triangle.

    Cycles takes the render UV map (``default_uv_map_name``, ``mesh.cpp:288-300``), which Blender
    marks with ``active_render``, not the one that is active for editing. The per-loop UVs are
    gathered through the loop triangles' loop indices, so the corners are in the triangles' order.

    Args:
        mesh: an evaluated ``Mesh`` with its loop triangles calculated.
        loop_indices: the (T * 3,) uint32 loop index of every triangle corner, from
            :func:`_mesh_arrays`.

    Returns:
        The (T, 3, 2) float32 corner UVs, or ``None`` when the mesh has no UV map.
    """
    layer = mesh.uv_layers.active_render
    if layer is None:
        return None
    uv = np.empty(len(layer.data) * UV_FLOATS, dtype=np.float32)
    _foreach_get(layer.data, "uv", uv)
    per_loop = uv.reshape(-1, UV_FLOATS)
    gathered = np.take(per_loop, loop_indices, axis=0)
    return gathered.reshape(-1, TRIANGLE_CORNERS, UV_FLOATS)


# The Blender node types whose geometry the core must carry as named attributes (MESHATTR; Cycles'
# Mesh::need_attribute, blender/mesh.cpp:90-318). ``ShaderNodeVertexColor`` reads a colour layer by
# name; the other three read a UV map, and the two tangent nodes also need its tangents.
ATTRIBUTE_NODE = "ShaderNodeAttribute"
GEOMETRY_NODE = "ShaderNodeNewGeometry"
GROUP_NODE = "ShaderNodeGroup"
POINTINESS_OUTPUT = "Pointiness"
RANDOM_PER_ISLAND_OUTPUT = "Random Per Island"
UV_MAP_NODE = "ShaderNodeUVMap"
VERTEX_COLOR_NODE = "ShaderNodeVertexColor"
NORMAL_MAP_NODE = "ShaderNodeNormalMap"
TANGENT_NODE = "ShaderNodeTangent"

# Blender's attribute domain names (``Attribute.domain``) and the core's domain names
# (``_painterly.pyi``: ``AttributeDomain``).
BLENDER_DOMAINS = {"POINT": "vertex", "FACE": "face", "CORNER": "corner"}

# The Blender attribute types the export reads, with the property that holds their values and how
# many components each has. ``BYTE_COLOR`` is read through its sRGB values, because Python exposes
# no bytes; they are converted back to bytes exactly (see :func:`_byte_values`).
ATTRIBUTE_VALUES = {
    "FLOAT": ("value", 1),
    "FLOAT_VECTOR": ("vector", 3),
    "FLOAT_COLOR": ("color", 4),
    "BYTE_COLOR": ("color_srgb", 4),
}

# The std names of the core's default attributes (``_painterly.pyi``: ``AttributeStd``).
STD_UV_TANGENT = "uv_tangent"
STD_UV_TANGENT_SIGN = "uv_tangent_sign"
STD_VERTEX_COLOR = "vertex_color"
STD_POINTINESS = "pointiness"
STD_RANDOM_PER_ISLAND = "random_per_island"
# The names of the two computed attributes in the core. A name is unique per mesh; a leading \x01
# keeps it apart from any attribute the artist names (as ATTRIBUTE_TYPE_PREFIXES does). The std id
# is what the Geometry node reads.
POINTINESS_NAME = "\x01pointiness"
RANDOM_PER_ISLAND_NAME = "\x01random_per_island"

# A byte colour's 8-bit range: a byte ``b`` is read as ``b / 255`` (the sRGB value Blender reports).
BYTE_MAX = 255

# The components of a tangent (3) and of its sign (1).
TANGENT_FLOATS = 3
SIGN_FLOATS = 1


@dataclass
class AttributeRequests:
    """What the materials of one mesh read from its geometry, by name.

    Attributes:
        uv_maps: the UV map names that a UV Map, Normal Map or Tangent node reads. ``""`` is the
            render map, which the core takes as ``corner_uvs``.
        tangent_maps: the UV map names whose tangents a tangent-space Normal Map or a UV-map
            Tangent node reads (``""`` is the render map).
        generic: the names of the geometry Attribute nodes (``attribute_type`` GEOMETRY).
        colour_layers: the colour layer names of the Vertex Color nodes (``""`` is the default).
        pointiness: a Geometry node's Pointiness output is linked (the std ``pointiness`` vertex
            attribute, :func:`pointiness_values`).
        random_per_island: a Geometry node's Random Per Island output is linked (the std
            ``random_per_island`` face attribute, :func:`random_per_island_values`).
    """

    uv_maps: set[str] = field(default_factory=set)
    tangent_maps: set[str] = field(default_factory=set)
    generic: set[str] = field(default_factory=set)
    colour_layers: set[str] = field(default_factory=set)
    pointiness: bool = False
    random_per_island: bool = False


def requested_attributes(materials) -> AttributeRequests:
    """The geometry names the node trees of ``materials`` read (Cycles' ``need_attribute``).

    Only the top level of each node tree is read: a node group's inner nodes are not, so a
    geometry name read only inside a group is not exported (documented in the V1X-MESHATTR card).

    Args:
        materials: the Blender materials of one mesh's slots; ``None`` (an empty slot) is skipped,
            and so is a material with no node tree.

    Returns:
        The :class:`AttributeRequests` of the materials.
    """
    requests = AttributeRequests()
    for material in materials:
        tree = getattr(material, "node_tree", None) if material is not None else None
        if tree is None:
            continue
        for node in tree.nodes:
            kind = node.bl_idname
            if kind == ATTRIBUTE_NODE and node.attribute_type == "GEOMETRY":
                requests.generic.add(str(node.attribute_name))
            elif kind == UV_MAP_NODE:
                requests.uv_maps.add(str(node.uv_map))
            elif kind == VERTEX_COLOR_NODE:
                requests.colour_layers.add(str(node.layer_name))
            elif (kind == NORMAL_MAP_NODE and node.space == "TANGENT") or (
                kind == TANGENT_NODE and node.direction_type == "UV_MAP"
            ):
                requests.uv_maps.add(str(node.uv_map))
                requests.tangent_maps.add(str(node.uv_map))
        _request_geometry_outputs(tree, requests)
    return requests


def _request_geometry_outputs(tree, requests: AttributeRequests) -> None:
    """Set ``pointiness`` and ``random_per_island`` when a Geometry node's output is linked.

    Unlike the other requests, these look inside node groups too: the export flattens a group
    (``flatten.py``), so a Geometry node inside one feeds the shader like a top-level one. Each
    group tree is visited once (a group used twice, or a cycle, is not read twice).

    Args:
        tree: a node tree of a material.
        requests: the requests of the mesh, updated in place.
    """
    pending = [tree]
    visited: set[int] = set()
    while pending:
        current = pending.pop()
        pointer = current.as_pointer()
        if pointer in visited:
            continue
        visited.add(pointer)
        for node in current.nodes:
            if node.bl_idname == GEOMETRY_NODE:
                requests.pointiness |= bool(node.outputs[POINTINESS_OUTPUT].is_linked)
                requests.random_per_island |= bool(node.outputs[RANDOM_PER_ISLAND_OUTPUT].is_linked)
            elif node.bl_idname == GROUP_NODE and getattr(node, "node_tree", None) is not None:
                pending.append(node.node_tree)


def _byte_values(srgb: np.ndarray) -> np.ndarray:
    """The uint8 bytes of sRGB values in [0, 1], the inverse of Blender's ``byte / 255``.

    Blender reports a byte colour as ``byte / 255`` in float32, so rounding ``value * 255`` gives
    back the exact byte: the error of the division is far below 0.5.

    Args:
        srgb: a float32 array of byte values divided by :data:`BYTE_MAX`.

    Returns:
        The uint8 array of the same shape.
    """
    return np.rint(srgb * np.float32(BYTE_MAX)).astype(np.uint8)


def _gather(values: np.ndarray, indices: np.ndarray) -> np.ndarray:
    """Rows of ``values`` (an (N, k) array) at ``indices``, through numpy's row gather."""
    return np.take(values, indices, axis=0)


def _generic_entry(
    attribute, loop_indices: np.ndarray, triangles, name: str, standard: str
) -> tuple | None:
    """One named mesh attribute of Blender's ``attribute``, in the core's entry layout.

    The values are gathered to the core's element: a point attribute stays per vertex, a face
    attribute is gathered per triangle through its polygon, and a corner attribute per triangle
    corner through the loop indices. A type or domain the core does not take (an int, a bool, a
    2-component float, an edge attribute) is ``None``, and is not exported.

    Args:
        attribute: the Blender ``Attribute`` (``mesh.attributes[name]``).
        loop_indices: the (T * 3,) uint32 loop index of every triangle corner.
        triangles: ``mesh.loop_triangles``, for the polygon of each triangle.
        name: the name the core stores the attribute under.
        standard: the std name (``""`` for a named attribute).

    Returns:
        ``(name, domain, standard, data)``, or ``None``.
    """
    if attribute.data_type not in ATTRIBUTE_VALUES or attribute.domain not in BLENDER_DOMAINS:
        return None
    prop, components = ATTRIBUTE_VALUES[attribute.data_type]
    domain = BLENDER_DOMAINS[attribute.domain]
    is_byte = attribute.data_type == "BYTE_COLOR"
    if is_byte and domain != "corner":
        return None
    count = len(attribute.data)
    raw = np.empty(count * components, dtype=np.float32)
    _foreach_get(attribute.data, prop, raw)
    per_element = raw.reshape(count, components)
    if domain == "vertex":
        values = per_element
    elif domain == "face":
        polygons = np.empty(len(triangles), dtype=np.int32)
        _foreach_get(triangles, "polygon_index", polygons)
        values = _gather(per_element, polygons)
    else:
        values = _gather(per_element, loop_indices).reshape(-1, TRIANGLE_CORNERS, components)
    data = _byte_values(values) if is_byte else np.ascontiguousarray(values, dtype=np.float32)
    return (name, domain, standard, data)


def _tangent_entries(mesh, layer, loop_indices, render: bool) -> list[tuple]:
    """The tangent and tangent sign of the UV map ``layer``, per triangle corner.

    Cycles takes the tangents from MikkTSpace (``blender/mesh.cpp:666-690``), which Blender's
    ``Mesh.calc_tangents`` runs for the UV map. The per-loop tangent and sign are then gathered
    through the triangles' loop indices, as the corner normals are. The render map's tangents are
    the standard ``uv_tangent`` entries; any other map's are named ``<map>.tangent`` and
    ``<map>.tangent_sign``, which the Normal Map and Tangent nodes look up by name.

    Args:
        mesh: the evaluated ``Mesh``.
        layer: the UV layer (``mesh.uv_layers``) whose tangents are computed.
        loop_indices: the (T * 3,) uint32 loop index of every triangle corner.
        render: whether ``layer`` is the active render map.

    Returns:
        Two entries, the tangent (corner, 3 components) and the sign (corner, 1 component).
    """
    loops = len(mesh.loops)
    mesh.calc_tangents(uvmap=layer.name)
    try:
        tangent = np.empty(loops * TANGENT_FLOATS, dtype=np.float32)
        _foreach_get(mesh.loops, "tangent", tangent)
        sign = np.empty(loops, dtype=np.float32)
        _foreach_get(mesh.loops, "bitangent_sign", sign)
    finally:
        mesh.free_tangents()
    corners = len(loop_indices) // TRIANGLE_CORNERS
    tangent_corners = _gather(tangent.reshape(loops, TANGENT_FLOATS), loop_indices)
    sign_corners = _gather(sign.reshape(loops, SIGN_FLOATS), loop_indices)
    # The name is the one the Normal Map and Tangent nodes look up (``<map>.tangent``), also for
    # the render map; the std is set for the render map, so the default lookups read the same data.
    return [
        (
            f"{layer.name}.tangent",
            "corner",
            STD_UV_TANGENT if render else "",
            tangent_corners.reshape(corners, TRIANGLE_CORNERS, TANGENT_FLOATS).copy(),
        ),
        (
            f"{layer.name}.tangent_sign",
            "corner",
            STD_UV_TANGENT_SIGN if render else "",
            sign_corners.reshape(corners, TRIANGLE_CORNERS, SIGN_FLOATS).copy(),
        ),
    ]


def _attribute_entries(mesh, requests: AttributeRequests, loop_indices, triangles) -> list[tuple]:
    """The named and std attributes of ``mesh`` that ``requests`` read (MESHATTR).

    The render UV map is ``corner_uvs`` (the request ``""``, the default). A request that names the
    render map is exported as a named entry, as any other UV map is, because Cycles stores the
    render map under its own name too (mesh.cpp, attr_create_uv_map: ``attributes.add(uv_std,
    uv_name)`` when active_render); ``corner_uvs`` stays as it is. Each name is exported once, and a
    name already taken (by an earlier request of the same mesh) is skipped, because the core refuses
    duplicate names.

    Args:
        mesh: the evaluated ``Mesh`` with its loop triangles calculated.
        requests: the mesh's :class:`AttributeRequests`.
        loop_indices: the (T * 3,) uint32 loop index of every triangle corner.
        triangles: ``mesh.loop_triangles``.

    Returns:
        The ``(name, domain, std, data)`` entries for ``add_mesh``.
    """
    render = mesh.uv_layers.active_render
    render_name = render.name if render is not None else None
    entries: list[tuple] = []
    taken: set[str] = set()

    def add(entry: tuple) -> None:
        if entry[0] not in taken:
            taken.add(entry[0])
            entries.append(entry)

    # A geometry Attribute node naming a UV layer reads that map, as a UV Map node does: Cycles
    # exports a UV map whenever any shader asks for an attribute of its name (mesh.cpp,
    # attr_create_uv_map: need_attribute). The FLOAT2 layer is not a generic attribute type.
    uv_names = set(requests.uv_maps)
    uv_names.update(name for name in requests.generic if mesh.uv_layers.get(name) is not None)
    for name in sorted(uv_names):
        # "" is the default: the render map, which is corner_uvs and needs no named entry. A name
        # that names the render map is exported as a named entry too, as Cycles does.
        if name == "":
            continue
        layer = mesh.uv_layers.get(name)
        if layer is None:
            continue
        uv = np.empty(len(layer.data) * UV_FLOATS, dtype=np.float32)
        _foreach_get(layer.data, "uv", uv)
        corners = _gather(uv.reshape(-1, UV_FLOATS), loop_indices)
        add((layer.name, "corner", "", corners.reshape(-1, TRIANGLE_CORNERS, UV_FLOATS).copy()))

    for name in sorted(requests.tangent_maps):
        layer = render if name == "" else mesh.uv_layers.get(name)
        if layer is None:
            continue
        for entry in _tangent_entries(mesh, layer, loop_indices, layer.name == render_name):
            add(entry)

    active_colour = mesh.color_attributes.active_color
    active_colour_name = active_colour.name if active_colour is not None else None
    for name in sorted(requests.colour_layers):
        colour = active_colour if name == "" else mesh.color_attributes.get(name)
        if colour is None:
            continue
        # The default colour attribute is the std vertex_color (corner domain only, as the core
        # takes it); any other colour layer is a named attribute.
        is_default = colour.name == active_colour_name
        entry = _generic_entry(
            colour, loop_indices, triangles, colour.name, STD_VERTEX_COLOR if is_default else ""
        )
        if entry is not None and entry[2] == STD_VERTEX_COLOR and entry[1] != "corner":
            entry = (entry[0], entry[1], "", entry[3])
        if entry is not None:
            add(entry)

    for name in sorted(requests.generic):
        attribute = mesh.attributes.get(name)
        if attribute is None:
            continue
        entry = _generic_entry(attribute, loop_indices, triangles, name, "")
        if entry is not None:
            add(entry)

    if requests.pointiness:
        add(_pointiness_entry(mesh))
    if requests.random_per_island:
        add(_random_per_island_entry(mesh, triangles))
    return entries


def _pointiness_entry(mesh) -> tuple:
    """The std ``pointiness`` vertex attribute of ``mesh`` (:func:`pointiness_values`).

    Args:
        mesh: the evaluated ``Mesh``.

    Returns:
        ``(POINTINESS_NAME, "vertex", STD_POINTINESS, data)`` with data of shape (V, 1), float32.
    """
    count = len(mesh.vertices)
    positions = np.empty(count * POINT_FLOATS, dtype=np.float32)
    _foreach_get(mesh.vertices, "co", positions)
    normals = np.empty(len(mesh.vertex_normals) * POINT_FLOATS, dtype=np.float32)
    _foreach_get(mesh.vertex_normals, "vector", normals)
    edges = np.empty(len(mesh.edges) * EDGE_VERTS, dtype=np.int32)
    _foreach_get(mesh.edges, "vertices", edges)
    values = pointiness_values(
        positions.reshape(count, POINT_FLOATS),
        normals.reshape(count, POINT_FLOATS),
        edges.reshape(-1, EDGE_VERTS),
    )
    return (POINTINESS_NAME, "vertex", STD_POINTINESS, values.reshape(count, SIGN_FLOATS))


def _random_per_island_entry(mesh, triangles) -> tuple:
    """The std ``random_per_island`` face attribute of ``mesh`` (:func:`random_per_island_values`).

    Args:
        mesh: the evaluated ``Mesh``.
        triangles: ``mesh.loop_triangles``, whose ``vertices`` give each triangle's corners.

    Returns:
        ``(RANDOM_PER_ISLAND_NAME, "face", STD_RANDOM_PER_ISLAND, data)`` with data of shape (T, 1),
        float32.
    """
    count = len(triangles)
    corners = np.empty(count * TRIANGLE_CORNERS, dtype=np.int32)
    _foreach_get(triangles, "vertices", corners)
    edges = np.empty(len(mesh.edges) * EDGE_VERTS, dtype=np.int32)
    _foreach_get(mesh.edges, "vertices", edges)
    values = random_per_island_values(
        corners.reshape(count, TRIANGLE_CORNERS), len(mesh.vertices), edges.reshape(-1, EDGE_VERTS)
    )
    return (
        RANDOM_PER_ISLAND_NAME,
        "face",
        STD_RANDOM_PER_ISLAND,
        values.reshape(count, SIGN_FLOATS),
    )


def _smooth_triangles(mesh, triangles) -> np.ndarray:
    """The per-triangle smooth flag of ``mesh``'s loop triangles, as Cycles reads it.

    ``LoopTriangle.use_smooth`` is Blender's own per-triangle smooth flag (the ``sharp_face``
    attribute of the triangle's face, inverted; an absent attribute means smooth). A mesh whose
    normals domain is ``'FACE'`` is all flat, as Cycles' ``Mesh::smooth`` is when the mesh has no
    ``sharp_face`` attribute (``intern/cycles/blender/mesh.cpp:742-752``).

    Args:
        mesh: an evaluated ``Mesh`` with its loop triangles calculated.
        triangles: ``mesh.loop_triangles``.

    Returns:
        The (T,) bool array, True for a smooth triangle, in the triangles' order.
    """
    smooth = np.empty(len(triangles), dtype=np.bool_)
    _foreach_get(triangles, "use_smooth", smooth)
    if mesh.normals_domain == NORMALS_DOMAIN_FACE:
        smooth[:] = False
    return smooth


def _mesh_arrays(mesh, requests: AttributeRequests | None = None) -> tuple[Any, ...]:
    """The geometry arrays of ``mesh``, in the core's exact dtypes.

    Every ``foreach_get`` writes straight into a preallocated array of the dtype the core takes
    (``_painterly.pyi``), with no intermediate array and no cast copy: ``co`` float32;
    ``loop_triangles``' ``vertices`` and ``loops`` uint32; its ``material_index`` int32 (a signed
    property, so int32 is its fast path); its ``use_smooth`` bool (:func:`_smooth_triangles`);
    ``corner_normals``' ``vector`` float32; the render UV map's ``uv`` float32.

    Args:
        mesh: an evaluated ``Mesh``.

    Returns:
        ``(vertices, triangles, triangle_material_index, corner_normals, corner_uvs, generated,
        attributes)``: the (V, 3) float32 vertex coordinates, the (T, 3) uint32 vertex indices, the
        (T,) int32 per-triangle material slot indices (the mesh's own slots, not the scene's), the
        (T, 3, 3) float32 corner normals gathered through the triangles' loops, the (T, 3, 2)
        float32 corner UVs of the active render UV map (``None`` without a UV map), the (V, 3)
        float32 Generated coordinates (:func:`_generated`), the named attributes of
        ``requests`` (:func:`_attribute_entries`; empty when ``requests`` is ``None``), and the (T,)
        bool smooth flag of each triangle (:func:`_smooth_triangles`).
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
    smooth = _smooth_triangles(mesh, triangles)

    corner_normals = np.empty(len(mesh.corner_normals) * POINT_FLOATS, dtype=np.float32)
    _foreach_get(mesh.corner_normals, "vector", corner_normals)

    # ``np.take`` along the row axis is the gather: the same array as the equivalent fancy index,
    # through numpy's contiguous-axis path rather than a per-index gather.
    per_loop_normals = corner_normals.reshape(-1, POINT_FLOATS)
    gathered = np.take(per_loop_normals, loop_indices, axis=0)
    vertices = vertices.reshape(-1, POINT_FLOATS)
    attributes = (
        _attribute_entries(mesh, requests, loop_indices, triangles) if requests is not None else []
    )
    return (
        vertices,
        vertex_indices.reshape(-1, TRIANGLE_CORNERS),
        material_index,
        gathered.reshape(-1, TRIANGLE_CORNERS, POINT_FLOATS),
        _corner_uvs(mesh, loop_indices),
        _generated(vertices, mesh),
        attributes,
        smooth,
    )


def _slot_materials(obj) -> list:
    """The Blender material of each slot of ``obj``, in slot order (the data block's when none).

    Mirrors :func:`_slot_scene_indices`, which maps the same materials to scene indices.
    """
    materials = [slot.material for slot in obj.material_slots]
    if not materials:
        materials = list(getattr(obj.original.data, "materials", ())) or [None]
    return materials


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


def _is_sphere(obj) -> bool:
    """Whether a geometry object is an analytic sphere (``painterly.shape`` is ``SPHERE``).

    The setting is read from the original datablock, which is where the artist's value is stored.

    Args:
        obj: the evaluated ``Object`` of the instance.

    Returns:
        True for a mesh object whose ``painterly.shape`` is :data:`SHAPE_SPHERE`.
    """
    return obj.type == TYPE_MESH and obj.original.painterly.shape == SHAPE_SPHERE


def _is_plane(obj) -> bool:
    """Whether a geometry object is an analytic plane (``painterly.shape`` is ``PLANE``).

    Args:
        obj: the evaluated ``Object`` of the instance.

    Returns:
        True for a mesh object whose ``painterly.shape`` is :data:`SHAPE_PLANE`.
    """
    return obj.type == TYPE_MESH and obj.original.painterly.shape == SHAPE_PLANE


def add_plane(
    scene_core: Scene,
    normal: tuple[float, float, float],
    offset: float,
    material: int,
    object_id: int,
) -> None:
    """Add one analytic plane ``n.p + d = 0`` to the core, with its normal already unit.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        normal: the unit normal, as :func:`plane_coefficients` returns it.
        offset: ``d`` for that unit normal.
        material: the scene material index.
        object_id: the core object id of the plane.
    """
    scene_core.add_plane(normal, offset, material, object_id=object_id)


def plane_coefficients(normal, offset, name: str) -> tuple[tuple[float, float, float], float]:
    """The unit normal and ``d`` of the plane ``n.p + d = 0`` that the artist typed (SPEC §5, §6).

    ``normal`` is read with :func:`decimal_vector` and ``offset`` with :func:`decimal_value`. A
    normal whose length is exactly 1.0 in double is passed as it is. Otherwise it is divided by its
    length, and ``d`` is divided by the same length, so the plane is the same set of points: scaling
    ``n`` and ``d`` together by ``1/|n|`` leaves ``n.p + d = 0`` unchanged.

    Args:
        normal: the object's ``painterly.plane_normal``, three float32 values.
        offset: the object's ``painterly.plane_offset``, one float32 value.
        name: the object's name, for the error.

    Returns:
        ``((nx, ny, nz), d)`` as doubles.

    Raises:
        ValueError: if the normal is the zero vector (or its length is not above 0). The message
            names the object.
    """
    nx, ny, nz = decimal_vector(normal)
    d = decimal_value(offset)
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if not length > 0.0:
        raise ValueError(f"Painterly: plane object {name!r} must have a non-zero normal")
    if length == 1.0:
        return (nx, ny, nz), d
    return (nx / length, ny / length, nz / length), d / length


def _add_plane_object(scene_core: Scene, obj, object_id: int, material_index_of) -> None:
    """Add one analytic plane object to the core: no triangles (SPEC §5, V1X-EXACT-03).

    The plane is given by ``painterly.plane_normal`` and ``painterly.plane_offset`` alone. The
    object's location and rotation are ignored, as the panel says. The material is that of the
    object's first slot.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        obj: the evaluated ``Object``; its original datablock holds the settings.
        object_id: the core object id of the plane.
        material_index_of: ``material -> scene material index``.

    Raises:
        ValueError: if the normal is the zero vector, or the object has no material slot. The
            message names the object.
    """
    name = obj.name
    source = obj.original
    if len(obj.material_slots) == 0:
        raise ValueError(f"Painterly: plane object {name!r} has no material slot")
    normal, offset = plane_coefficients(
        source.painterly.plane_normal, source.painterly.plane_offset, name
    )
    material = material_index_of(obj.material_slots[0].material)
    add_plane(scene_core, normal, offset, material, object_id)


def _add_sphere_object(
    scene_core: Scene, inst, obj, matrix_world: np.ndarray, object_id: int, material_index_of
) -> None:
    """Add one analytic sphere object to the core: no triangles (SPEC §5, V1X-EXACT-02).

    The centre is the object's world location read with :func:`decimal_vector` (SPEC §6), so a
    location typed as 1.45 is the double 1.45. The radius is ``painterly.sphere_radius`` read with
    :func:`decimal_value`. The object's scale is ignored, and so is its mesh, which is only the
    viewport shape. The material is that of the object's first slot.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        inst: the ``DepsgraphObjectInstance`` of the object, for ``is_instance``.
        obj: the evaluated ``Object``; its original datablock holds the settings.
        matrix_world: the instance's world matrix, (4, 4) float32, copied from the iteration.
        object_id: the core object id of the sphere.
        material_index_of: ``material -> scene material index``.

    Raises:
        ValueError: if the object is an instance, has a parent or a constraint, has no material
            slot, or has a radius that is not above 0. Each message names the object.
    """
    source = obj.original
    name = obj.name
    if inst.is_instance or source.parent is not None or len(source.constraints) > 0:
        raise ValueError(f"Painterly: sphere object {name!r} must have no parent or constraint")
    if len(obj.material_slots) == 0:
        raise ValueError(f"Painterly: sphere object {name!r} has no material slot")
    radius = decimal_value(source.painterly.sphere_radius)
    if not radius > 0.0:
        raise ValueError(f"Painterly: sphere object {name!r} must have a radius above 0")

    centre = decimal_vector(matrix_world[:3, 3])
    material = material_index_of(obj.material_slots[0].material)
    scene_core.add_sphere(
        centre,
        radius,
        material,
        intersection="ghost" if source.painterly.ghost else "exact",
        object_id=object_id,
    )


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

        if _is_sphere(obj):
            # An analytic sphere adds no mesh and no triangles; it takes an object id like a mesh.
            sphere_id = len(stats.object_ids)
            _add_sphere_object(scene_core, inst, obj, matrix_world, sphere_id, material_index_of)
            stats.object_ids[key] = sphere_id
            stats.object_pass_indices[sphere_id] = obj.pass_index
            objects += 1
            continue

        if _is_plane(obj):
            # An analytic plane adds no mesh and no triangles either; it takes an object id too.
            plane_id = len(stats.object_ids)
            _add_plane_object(scene_core, obj, plane_id, material_index_of)
            stats.object_ids[key] = plane_id
            stats.object_pass_indices[plane_id] = obj.pass_index
            objects += 1
            continue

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
                (
                    vertices,
                    triangle_indices,
                    slot_material_index,
                    corner_normals,
                    corner_uvs,
                    generated,
                    attributes,
                    smooth,
                ) = _mesh_arrays(mesh, requested_attributes(_slot_materials(obj)))
                triangle_materials = _triangle_materials(scene_indices, slot_material_index)
                mesh_id = scene_core.add_mesh(
                    vertices,
                    triangle_indices,
                    triangle_materials,
                    corner_normals,
                    corner_uvs=corner_uvs,
                    generated=generated,
                    attributes=attributes or None,
                    tri_smooth=smooth,
                )
                mesh_ids[mesh_key] = mesh_id
                meshes += 1
                triangles += len(triangle_materials)
            finally:
                if owned_mesh:
                    obj.to_mesh_clear()

        object_id = len(stats.object_ids)
        # Object Info's values (R10): the object's colour (RGB) and alpha, its pass index, and the
        # Random ID that Cycles' sync gives it (blender/object.cpp:337-350, object_random_id).
        object_index = scene_core.add_object(
            mesh_id,
            matrix_world,
            object_id=object_id,
            color=tuple(float(channel) for channel in obj.color[:3]),
            alpha=float(obj.color[3]),
            pass_index=int(obj.pass_index),
            random_id=object_random_id(inst, obj),
        )
        stats.object_ids[key] = object_id
        stats.object_indices[key] = object_index
        stats.object_pass_indices[object_id] = obj.pass_index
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
