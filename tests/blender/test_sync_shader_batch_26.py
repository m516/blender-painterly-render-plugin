# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The node batch 26 tests (V1X-NODES 26): Geometry's True Normal, Pointiness and Random Per Island.

True Normal is provided: NODE_GEOM_Ng reads sd->Ng, which is the geometric normal of a triangle
(shader_data.h, the triangle branch), so the output leaves UNPROVIDED_OUTPUTS. Its core test is in
src/test/test_svm_shader_data.cpp.

Pointiness and Random Per Island are computed host-side by ports of Cycles' attr_create_pointiness
and attr_create_random_per_island (blender/mesh.cpp:413-531 and :573-600), and reach the core as the
std attributes "pointiness" and "random_per_island" (binding revision 3, _painterly.pyi). They are
requested only when a Geometry node's output is linked, and their outputs leave UNPROVIDED_OUTPUTS.
"""

from __future__ import annotations

import math

import bpy
import numpy as np
from painterly.sync.geometry import (
    POINTINESS_NAME,
    RANDOM_PER_ISLAND_NAME,
    AttributeRequests,
    _attribute_entries,
    cycles_hash_uint,
    cycles_hash_uint_to_float,
    pointiness_values,
    random_per_island_values,
    requested_attributes,
)
from painterly.sync.shader import node_table
from painterly.sync.shader.export import export_graph, unprovided_output_messages
from painterly.sync.shader.flatten import flatten_tree

# Reference values of Cycles' hash_uint and hash_uint_to_float, compiled from the vendored
# third_party/cycles/util/hash.h (V1X-NODES 26). The float is the float32 value of the C++ result.
HASH_VECTORS = (
    (0, 2501500005, 0.582425833),
    (1, 1255655072, 0.292354971),
    (5, 2182711001, 0.508202016),
    (123456, 176665951, 0.0411332473),
    (0xFFFFFFFF, 1116397369, 0.259931505),
)

# A cube's corners, index = 4 x-bit + 2 y-bit + z-bit, at (+-1, +-1, +-1). Its twelve edges join
# corners that differ in one bit. A corner's normal is its position over sqrt(3) (the average of
# its three faces' normals), and every corner has the same pointiness: the mean of its three unit
# edge directions is -corner/3, so dot(normal, mean) = -1/sqrt(3) and raw = acos(-1/sqrt(3)) / pi,
# which the blur (raw + 3 raw) / 4 keeps.
CUBE_CORNERS = np.array(
    [[1.0 if (i >> bit) & 1 else -1.0 for bit in (2, 1, 0)] for i in range(8)],
    dtype=np.float32,
)
CUBE_EDGES = np.array(
    [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1],
    dtype=np.int64,
)
CUBE_CORNER_POINTINESS = math.acos(-1.0 / math.sqrt(3.0)) / math.pi


def _grid(size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A size x size grid of vertices in the plane z = 0 with its grid edges and normals."""
    positions = np.array(
        [[float(x), float(y), 0.0] for y in range(size) for x in range(size)],
        dtype=np.float32,
    )
    edges = []
    for y in range(size):
        for x in range(size):
            v = y * size + x
            if x + 1 < size:
                edges.append((v, v + 1))
            if y + 1 < size:
                edges.append((v, v + size))
    normals = np.tile(np.array([0.0, 0.0, 1.0], dtype=np.float32), (size * size, 1))
    return positions, normals, np.array(edges, dtype=np.int64)


def test_true_normal_is_provided_and_no_longer_unprovided() -> None:
    """True Normal is a row output that Painterly provides (NODE_GEOM_Ng reads sd->Ng)."""
    row = node_table.NODE_TABLE["ShaderNodeNewGeometry"]
    assert "True Normal" in row.outputs
    assert ("ShaderNodeNewGeometry", "True Normal") not in node_table.UNPROVIDED_OUTPUTS
    assert ("ShaderNodeNewGeometry", "Pointiness") not in node_table.UNPROVIDED_OUTPUTS
    assert ("ShaderNodeNewGeometry", "Random Per Island") not in node_table.UNPROVIDED_OUTPUTS
    assert node_table.UNPROVIDED_OUTPUTS == {}


def _material_with_geometry(name: str, linked: tuple[str, ...]) -> bpy.types.Material:
    """A material whose Geometry node feeds an Emission per output in ``linked``."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    geometry = tree.nodes.new("ShaderNodeNewGeometry")
    for socket in linked:
        emit = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(geometry.outputs[socket], emit.inputs["Strength"])
    return material


def test_the_attributes_are_requested_only_when_linked() -> None:
    """Pointiness and Random Per Island request their std attributes only when linked."""
    unlinked = _material_with_geometry("nb26-unlinked", ())
    pointiness = _material_with_geometry("nb26-pointiness", ("Pointiness",))
    island = _material_with_geometry("nb26-island", ("Random Per Island",))
    try:
        none = requested_attributes([unlinked])
        assert (none.pointiness, none.random_per_island) == (False, False)
        only_pointiness = requested_attributes([pointiness])
        assert (only_pointiness.pointiness, only_pointiness.random_per_island) == (True, False)
        only_island = requested_attributes([island])
        assert (only_island.pointiness, only_island.random_per_island) == (False, True)
    finally:
        for material in (unlinked, pointiness, island):
            bpy.data.materials.remove(material)


def test_a_group_contained_geometry_node_requests_its_attributes() -> None:
    """A Geometry node inside a node group is flattened into the shader, so it requests too."""
    group = bpy.data.node_groups.new("nb26-group", "ShaderNodeTree")
    group.interface.new_socket("Out", in_out="OUTPUT", socket_type="NodeSocketFloat")
    geometry = group.nodes.new("ShaderNodeNewGeometry")
    group_output = group.nodes.new("NodeGroupOutput")
    group.links.new(geometry.outputs["Pointiness"], group_output.inputs[0])
    material = bpy.data.materials.new("nb26-group-material")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    holder = tree.nodes.new("ShaderNodeGroup")
    holder.node_tree = group
    try:
        requests = requested_attributes([material])
        assert (requests.pointiness, requests.random_per_island) == (True, False)
    finally:
        bpy.data.materials.remove(material)
        bpy.data.node_groups.remove(group)


def test_the_attribute_entries_are_the_ported_values_of_the_mesh() -> None:
    """The std entries of a cube read the mesh's coordinates, normals and edges, and are the ports'.

    The expected values are the ports called on the same mesh arrays, so this checks the plumbing
    (dtype, element, shape, name and std), not the algorithm (the functions tests do that).
    """
    mesh = bpy.data.meshes.new("nb26-cube")
    faces = []
    for bit in (0, 1, 2):
        others = [b for b in (0, 1, 2) if b != bit]
        for value in (0, 1):
            cycle = [(0, 0), (0, 1), (1, 1), (1, 0)]
            faces.append(
                tuple((value << bit) | (u << others[0]) | (w << others[1]) for u, w in cycle)
            )
    mesh.from_pydata(CUBE_CORNERS.tolist(), [], faces)
    mesh.update()
    mesh.calc_loop_triangles()
    try:
        triangles = mesh.loop_triangles
        loops = np.array([tri.loops for tri in triangles], dtype=np.uint32).reshape(-1)
        entries = _attribute_entries(
            mesh,
            AttributeRequests(pointiness=True, random_per_island=True),
            loops,
            triangles,
        )
        by_name = {entry[0]: entry for entry in entries}
        assert set(by_name) == {POINTINESS_NAME, RANDOM_PER_ISLAND_NAME}
        _, domain, std, values = by_name[POINTINESS_NAME]
        assert (domain, std) == ("vertex", "pointiness")
        co = np.array([v.co for v in mesh.vertices], dtype=np.float32)
        normals = np.array([n.vector for n in mesh.vertex_normals], dtype=np.float32)
        edges = np.array([e.vertices for e in mesh.edges], dtype=np.int64)
        assert values.dtype == np.float32
        assert values.shape == (8, 1)
        assert np.array_equal(values[:, 0], pointiness_values(co, normals, edges))
        _, domain, std, island = by_name[RANDOM_PER_ISLAND_NAME]
        assert (domain, std) == ("face", "random_per_island")
        tri_vertices = np.array([tri.vertices for tri in triangles], dtype=np.int64)
        assert island.dtype == np.float32
        assert island.shape == (len(triangles), 1)
        assert np.array_equal(island[:, 0], random_per_island_values(tri_vertices, 8, edges))
    finally:
        bpy.data.meshes.remove(mesh)


def test_the_hash_uint_is_cycles_hash() -> None:
    """hash_uint and hash_uint_to_float match the vendored C++ values bit for bit."""
    for value, expected_hash, expected_float in HASH_VECTORS:
        assert cycles_hash_uint(value) == expected_hash
        assert float(cycles_hash_uint_to_float(value)) == np.float32(expected_float)


def test_the_disjoint_set_roots_follow_the_cycles_joins() -> None:
    """Islands are rooted as DisjointSet roots their joins leave (union by rank, path compression).

    Joins (0,1), (1,2), (2,3) make 0 the root of {0,1,2,3}: the equal ranks of 0 and 1 give 0,
    then the higher rank 0 takes 2 and 3. Join (4,5) makes 4 the root of {4,5}.
    """
    from painterly.sync.geometry import _disjoint_set_roots

    edges = np.array([(0, 1), (1, 2), (2, 3), (4, 5)], dtype=np.int64)
    assert _disjoint_set_roots(6, edges) == [0, 0, 0, 0, 4, 4]


def test_random_per_island_is_one_hash_per_island() -> None:
    """Two disconnected triangles, each with its island's root hashed (mesh.cpp:588-598)."""
    triangles = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64)
    edges = np.array([(0, 1), (1, 2), (3, 4), (4, 5)], dtype=np.int64)
    values = random_per_island_values(triangles, 6, edges)
    assert values.dtype == np.float32
    assert values[0] == cycles_hash_uint_to_float(0)
    assert values[1] == cycles_hash_uint_to_float(3)
    assert values[0] != values[1]


def test_pointiness_of_a_cube_is_the_closed_form() -> None:
    """Every corner of a cube has pointiness acos(-1/sqrt(3)) / pi (the derivation above)."""
    normals = (CUBE_CORNERS / math.sqrt(3.0)).astype(np.float32)
    values = pointiness_values(CUBE_CORNERS, normals, CUBE_EDGES)
    assert values.dtype == np.float32
    assert np.allclose(values, CUBE_CORNER_POINTINESS, atol=1e-5)


def test_pointiness_of_a_flat_grid_is_one_half() -> None:
    """A flat plane (Blender's 0.5 for flat) on a 3 x 3 grid: every vertex has raw 0.5, so 0.5."""
    positions, normals, edges = _grid(3)
    values = pointiness_values(positions, normals, edges)
    assert np.allclose(values, 0.5, atol=1e-6)


def test_pointiness_welds_coincident_vertices() -> None:
    """A duplicate of a corner takes its original's value (STEP 4, the welded copy)."""
    positions, normals, edges = _grid(2)
    doubled = np.vstack([positions, positions[0:1]])
    doubled_normals = np.vstack([normals, normals[0:1]])
    values = pointiness_values(doubled, doubled_normals, edges)
    assert values[4] == values[0]
    assert np.allclose(values[:4], 0.5, atol=1e-6)


def test_a_true_normal_link_exports_and_is_not_warned() -> None:
    """True Normal is exported as a Geometry output link and records no warning (V1X-NODES 26)."""
    material = bpy.data.materials.new("nb26-true-normal")
    try:
        material.use_nodes = True
        tree = material.node_tree
        for node in list(tree.nodes):
            tree.nodes.remove(node)
        geometry = tree.nodes.new("ShaderNodeNewGeometry")
        emit = tree.nodes.new("ShaderNodeEmission")
        output = tree.nodes.new("ShaderNodeOutputMaterial")
        tree.links.new(geometry.outputs["True Normal"], emit.inputs["Color"])
        tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
        flat = flatten_tree(tree)
        assert unprovided_output_messages(flat) == []
        _, links = export_graph(flat)
    finally:
        bpy.data.materials.remove(material)
    assert (0, "True Normal", 1, "Color") in links
