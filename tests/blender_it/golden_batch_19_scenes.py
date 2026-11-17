# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 19: Tangent, Normal Map, Displacement and displacement as bump.

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene
(docs/tasks/V1X/NODES-batch-19.md). The plane lies in z = 0 with its normal +Z, and its object
transform is a translation (``golden_scenes.LOCATION``), so the object's normal and direction
transforms are the identity: the shading normal is (0, 0, 1) exactly in both engines.

A normal or a tangent lies in [-1, 1] per component, and on this plane its z is constant
(Generated's z is constant on a flat plane). :func:`_emit_vector` maps it into the band's domain
and makes every channel vary: Color = v * 0.25 + 0.5 lies in [0.25, 0.75], and Strength =
mean(Generated) * 0.5 + 0.5 lies in [0.5, 1], so the radiance lies in [0.125, 0.75], inside
[0, 0.9921875] (B9's domain), and each channel varies with Strength. Every constant here is dyadic,
so float32 holds it.

Golden gaps under the default Cycles sample (measured 2026-11-05 with ``make.sh blender-it``; band
2^-30 = 9.313e-10). Under the centred references of experiment 019 (2026-11-17, measured on this
tree) the Normal Map, Tangent and World Displacement scenes meet the band (0 band units each),
and they are registered in ``golden_scenes.GOLDEN_SCENES`` and tested by ``test_golden_centred.py``.
The table above is the default-sample record; Bump remains a gap (156098 band units, centred).

=====================================  ==================  ===========
scene                                  max |P - C|          band units
=====================================  ==================  ===========
tangent_radial_scene                   6.984919309616089e-09    7.50
normal_map_world_scene                 6.984919309616089e-09    7.50
normal_map_object_scene                7.043126970529556e-09    7.56
normal_map_blender_world_scene         6.984919309616089e-09    7.50
normal_map_blender_object_scene        6.984919309616089e-09    7.50
normal_map_directx_scene               6.984919309616089e-09    7.50
normal_map_strength_scene              5.005858838558197e-09    5.38
displacement_world_scene               1.1641532182693481e-09   1.25
bump_scene                             0.6767632253468037   7.27e+08
=====================================  ==================  ===========

Re-measured 2026-11-17 (V1X-NORMALMAP, card step 2) with the same extension and render_golden.py:
the numbers above are unchanged for every row (the scenes read no UV tangent).

The cause is not diagnosed. The seven Normal Map and Tangent scenes share :func:`_emit_vector`,
and Normal Map in Object space normalizes nothing, yet misses by the same order; the two
Displacement scenes do not use :func:`_emit_vector`, and only the World one misses. Bump has no
golden scene: painterly has no ray differentials, so its Bump outputs its Normal input while
Cycles' does not (docs/tasks/V1X/NODES-batch-19.md); :func:`bump_scene` is the measured gap.
The tangent-space scenes at the end of this module (V1X-NORMALMAP) read the mesh's UV tangents and
meet the band: measured 2026-11-17 (``make.sh extension reference-blend`` and pytest of
``test_golden_batch_19.py``), max |P - C| = 4.656612873077393e-10 = 2^-31, 0.5 band units, for
normal_map_tangent, normal_map_tangent_strength, normal_map_tangent_dx and tangent_uv_map. Their
normal is constant on the plane (a constant Normal Map Color), which is why they are exact where
the Generated-driven scenes above are not. The two mutation scenes (normal_map_mirrored, whose right
half has a tangent sign of -1, and normal_map_second_uv, whose Normal Map names the non-render map
UVMap2) meet it too: the same measurement, max |P - C| = 4.656612873077393e-10 = 2^-31, 0.5 band
units each. Each fails under its mutant (V1X-NORMALMAP, the commit message).
normal_map_render_second_uv (the render map is the mesh's second UV map and the Normal Map names it)
measured max |P - C| = 3.4924596548080444e-10, 0.375 band units, and meets the band; under the
mutant that stops exporting the render map's named tangent it misses (max |P - C| = 3.66e-4).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# _emit_vector's affine map of a [-1, 1] vector into [0.25, 0.75] per component.
VECTOR_SCALE = (0.25, 0.25, 0.25)
VECTOR_OFFSET = (0.5, 0.5, 0.5)
# _emit_vector's Strength: mean(Generated) * STRENGTH_SCALE + STRENGTH_OFFSET, in [0.5, 1].
STRENGTH_SCALE = 0.5
STRENGTH_OFFSET = 0.5
# The Normal Map strength of normal_map_strength_scene: below 1, so Cycles' linear interpolation
# towards the shading normal runs (tex_coord.h:331-334).
NORMAL_MAP_STRENGTH = 0.5
# The Displacement node's Midlevel and Scale in the displacement scenes: Midlevel 0 keeps
# (Height - Midlevel) >= 0, so the output (a product of Generated terms) stays in [0, 1).
DISPLACEMENT_MIDLEVEL = 0.0
DISPLACEMENT_SCALE = 1.0
# The Bump node's Distance in bump_scene (Blender's default is 0.001, too small to show).
BUMP_DISTANCE = 1.0
# The Emission Strength of displacement_bump_scene. With Strength 1 Cycles' radiance reached
# 0.9921875596046448, one float32 ulp above B9's domain maximum 0.9921875 (the first blender-it run
# of this batch); a power of two halves it exactly, to at most 0.4961, inside the domain.
DISPLACEMENT_BUMP_STRENGTH = 0.5


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.Material, bpy.types.NodeTree]:
    """The reference scene's plane material, with its node tree emptied for this batch's tree."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, material, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _emit_vector(tree: bpy.types.NodeTree, vector: bpy.types.NodeSocket) -> bpy.types.Node:
    """Output <- Emission(Color = vector * 0.25 + 0.5, Strength = mean(Generated) * 0.5 + 0.5).

    Returns the Texture Coordinate node it adds, so a scene can link its Generated output too.
    """
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    vmath = _node(tree, "ShaderNodeVectorMath", "vmath")
    vmath.operation = "MULTIPLY_ADD"
    vmath.inputs["Vector_001"].default_value = VECTOR_SCALE
    vmath.inputs["Vector_002"].default_value = VECTOR_OFFSET
    math = _node(tree, "ShaderNodeMath", "math")
    math.operation = "MULTIPLY_ADD"
    math.inputs["Value_001"].default_value = STRENGTH_SCALE
    math.inputs["Value_002"].default_value = STRENGTH_OFFSET
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(vector, vmath.inputs["Vector"])
    tree.links.new(coords.outputs["Generated"], math.inputs["Value"])
    tree.links.new(vmath.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(math.outputs["Value"], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return coords


def tangent_radial_scene() -> bpy.types.Scene:
    """Tangent, Radial about Z: tangent = (-(g.y - 0.5), g.x - 0.5, 0) made orthogonal to N.

    About X or Y the radial tangent on this plane is parallel to N (Generated's z is constant), so
    only Z varies; X and Y are tested by export. No pixel centre has g.x = g.y = 0.5 (centres are
    (i + 0.5) / 64), so the normalize never sees a zero vector.
    """
    scene, _, tree = _plane_tree()
    tangent = _node(tree, "ShaderNodeTangent", "tangent")
    tangent.direction_type = "RADIAL"
    tangent.axis = "Z"
    _emit_vector(tree, tangent.outputs["Tangent"])
    return scene


def _normal_map_scene(
    space: str, convention: str = "OPENGL", strength: float | None = None
) -> bpy.types.Scene:
    """Normal Map in ``space`` whose Color is Generated, mapped by :func:`_emit_vector`."""
    scene, _, tree = _plane_tree()
    nmap = _node(tree, "ShaderNodeNormalMap", "nmap")
    nmap.space = space
    nmap.convention = convention
    if strength is not None:
        nmap.inputs["Strength"].default_value = strength
    coords = _emit_vector(tree, nmap.outputs["Normal"])
    tree.links.new(coords.outputs["Generated"], nmap.inputs["Color"])
    return scene


def normal_map_world_scene() -> bpy.types.Scene:
    """Normal Map, World space: safe_normalize(2 * (Generated - 0.5)) (tex_coord.h:303-318)."""
    return _normal_map_scene("WORLD")


def normal_map_object_scene() -> bpy.types.Scene:
    """Normal Map, Object space: 2 * (Generated - 0.5) through the object's normal transform."""
    return _normal_map_scene("OBJECT")


def normal_map_blender_world_scene() -> bpy.types.Scene:
    """Normal Map, Blender World space: World with y and z negated (tex_coord.h:306-311)."""
    return _normal_map_scene("BLENDER_WORLD")


def normal_map_blender_object_scene() -> bpy.types.Scene:
    """Normal Map, Blender Object space: Object with y and z negated."""
    return _normal_map_scene("BLENDER_OBJECT")


def normal_map_directx_scene() -> bpy.types.Scene:
    """Normal Map, World space, DirectX convention: the green channel negated first (:229-231)."""
    return _normal_map_scene("WORLD", convention="DIRECTX")


def normal_map_strength_scene() -> bpy.types.Scene:
    """Normal Map, World space, Strength 0.5: the linear interpolation towards N (:331-334)."""
    return _normal_map_scene("WORLD", strength=NORMAL_MAP_STRENGTH)


def _displacement_scene(space: str) -> bpy.types.Scene:
    """Displacement(Height = mean(Generated), Midlevel 0, Scale 1, Normal = Generated) as Color.

    The output is mean(g) * g (displace.h:114-145), in [0, 1) per component, and varies in every
    channel because the mean does.
    """
    scene, _, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    disp = _node(tree, "ShaderNodeDisplacement", "disp")
    disp.space = space
    disp.inputs["Midlevel"].default_value = DISPLACEMENT_MIDLEVEL
    disp.inputs["Scale"].default_value = DISPLACEMENT_SCALE
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], disp.inputs["Height"])
    tree.links.new(coords.outputs["Generated"], disp.inputs["Normal"])
    tree.links.new(disp.outputs["Displacement"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def displacement_object_scene() -> bpy.types.Scene:
    """The Displacement node in Object space."""
    return _displacement_scene("OBJECT")


def displacement_world_scene() -> bpy.types.Scene:
    """The Displacement node in World space."""
    return _displacement_scene("WORLD")


def displacement_bump_scene() -> bpy.types.Scene:
    """Generated as the Emission's Color, with the Material Output's Displacement linked.

    The material's displacement method stays BUMP (Blender's default), so Cycles evaluates the
    displacement graph as a bump and sets the shading normal (ShaderGraph::bump_from_displacement);
    an Emission does not read the normal, so the image is Generated * 0.5 in both engines. Before
    batch 19 painterly refused this shader (NODE_SET_BUMP and NODE_SET_DISPLACEMENT had no case).
    """
    scene, material, tree = _plane_tree()
    material.displacement_method = "BUMP"
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    disp = _node(tree, "ShaderNodeDisplacement", "disp")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = DISPLACEMENT_BUMP_STRENGTH
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    tree.links.new(coords.outputs["Generated"], disp.inputs["Height"])
    tree.links.new(disp.outputs["Displacement"], output.inputs["Displacement"])
    return scene


def bump_scene() -> bpy.types.Scene:
    """Bump(Height = mean(Generated), Distance 1) as a colour: the measured gap, not a test."""
    scene, _, tree = _plane_tree()
    bump = _node(tree, "ShaderNodeBump", "bump")
    bump.inputs["Distance"].default_value = BUMP_DISTANCE
    coords = _emit_vector(tree, bump.outputs["Normal"])
    tree.links.new(coords.outputs["Generated"], bump.inputs["Height"])
    return scene


# V1X-NORMALMAP: the tangent-space scenes read the mesh's UV tangents. The plane gets one UV map,
# UV_MAP, with the corner UVs below: u runs along +X and v along +Y, so the tangent of UV_MAP is +X
# and the bitangent +Y, both exact in float32.
UV_MAP = "UVMap"
UV_CORNERS = {0: (0.0, 0.0), 1: (1.0, 0.0), 2: (1.0, 1.0), 3: (0.0, 1.0)}
# The Normal Map's constant Color (RGBA), a dyadic rational per channel: its tangent-space normal is
# 2 * (color - 0.5) = (0.5, -0.5, 1) per channel before normalization. The green channel is
# non-zero, so the DirectX convention, which negates it, changes the normal.
NORMAL_MAP_COLOUR = (0.75, 0.25, 1.0, 1.0)


def _plane_with_uv_map() -> tuple[bpy.types.Scene, bpy.types.Material, bpy.types.NodeTree]:
    """:func:`_plane_tree`, with the plane's one UV map (UV_MAP, :data:`UV_CORNERS`) added."""
    scene, material, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    layer = mesh.uv_layers.new(name=UV_MAP)
    for loop in mesh.loops:
        layer.data[loop.index].uv = UV_CORNERS[loop.vertex_index]
    return scene, material, tree


def _normal_map_tangent_scene(
    convention: str = "OPENGL", strength: float | None = None
) -> bpy.types.Scene:
    """Normal Map in tangent space (the render map: its tangents are ATTR_STD_UV_TANGENT), its
    Color the constant :data:`NORMAL_MAP_COLOUR`, mapped by :func:`_emit_vector`."""
    scene, _, tree = _plane_with_uv_map()
    nmap = _node(tree, "ShaderNodeNormalMap", "nmap")
    nmap.space = "TANGENT"
    nmap.convention = convention
    nmap.inputs["Color"].default_value = NORMAL_MAP_COLOUR
    if strength is not None:
        nmap.inputs["Strength"].default_value = strength
    _emit_vector(tree, nmap.outputs["Normal"])
    return scene


def normal_map_tangent_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, OpenGL convention, Strength 1."""
    return _normal_map_tangent_scene()


def normal_map_tangent_strength_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, Strength 0.5: the linear interpolation towards N (tex_coord.h)."""
    return _normal_map_tangent_scene(strength=NORMAL_MAP_STRENGTH)


def normal_map_tangent_dx_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, DirectX convention: the green channel is negated first."""
    return _normal_map_tangent_scene(convention="DIRECTX")


def tangent_uv_map_scene() -> bpy.types.Scene:
    """Tangent in UV Map mode (the render map): ATTR_STD_UV_TANGENT, into :func:`_emit_vector`."""
    scene, _, tree = _plane_with_uv_map()
    tangent = _node(tree, "ShaderNodeTangent", "tangent")
    tangent.direction_type = "UV_MAP"
    _emit_vector(tree, tangent.outputs["Tangent"])
    return scene


# V1X-NORMALMAP mutation scenes. The sign and the named-map scenes make two mutants observable: a
# core that ignores the tangent sign, and one that reads the render map's tangent for every Normal
# Map. Both reuse the constant NORMAL_MAP_COLOUR, so only the tangent frame differs between engines.
#
# A mirrored layout: the plane is split at x = 0 into a left half (standard UVs, tangent sign +1)
# and a right half whose UVs are mirrored, u = (1 - x) / 2 (tangent sign -1). The split is at x = 0,
# and no pixel centre lies on it ((i + 0.5) / 64 is never 0), so no ray grazes an edge. (The plane's
# own diagonal runs through pixel centres, where the two engines pick different triangles.)
MIRROR_VERTICES = (
    (-1.0, -1.0, 0.0),
    (0.0, -1.0, 0.0),
    (1.0, -1.0, 0.0),
    (1.0, 1.0, 0.0),
    (0.0, 1.0, 0.0),
    (-1.0, 1.0, 0.0),
)
MIRROR_TRIANGLES = ((0, 1, 4), (0, 4, 5), (1, 2, 3), (1, 3, 4))
# The two halves' UVs by vertex: the left half's triangles take STANDARD, the right half's MIRRORED.
STANDARD_CORNERS = {
    v: ((x + 1.0) / 2.0, (y + 1.0) / 2.0) for v, (x, y, _) in enumerate(MIRROR_VERTICES)
}
MIRRORED_CORNERS = {
    v: ((1.0 - x) / 2.0, (y + 1.0) / 2.0) for v, (x, y, _) in enumerate(MIRROR_VERTICES)
}
# The second UV map: the render map turned a quarter turn, u = (1 - y) / 2 and v = (x + 1) / 2, a
# rotation (sign +1). Its tangent is -Y, where UV_MAP's is +X, so a Normal Map that reads the
# render map's tangent differs from one that reads this map's.
UV_MAP_SECOND = "UVMap2"
SECOND_UV_CORNERS = {0: (1.0, 0.0), 1: (1.0, 1.0), 2: (0.0, 1.0), 3: (0.0, 0.0)}


def _set_uv(
    mesh: bpy.types.Mesh, name: str, corners_by_polygon: list[dict[int, tuple[float, float]]]
) -> None:
    """A UV map ``name``: polygon ``p``'s corner UVs are ``corners_by_polygon[p][vertex]``."""
    layer = mesh.uv_layers.new(name=name)
    for polygon in mesh.polygons:
        corners = corners_by_polygon[polygon.index]
        for loop_index in polygon.loop_indices:
            layer.data[loop_index].uv = corners[mesh.loops[loop_index].vertex_index]


def _mirrored_plane() -> tuple[bpy.types.Scene, bpy.types.Material, bpy.types.NodeTree]:
    """:func:`_plane_tree` with the split plane (:data:`MIRROR_TRIANGLES`) and one UV map whose
    right half is mirrored: the left triangles (polygons 0 and 1) have sign +1, the right -1."""
    scene, material, tree = _plane_tree()
    obj = scene.objects["GoldenPlane"]
    mesh = bpy.data.meshes.new("GoldenPlaneMirrored")
    mesh.from_pydata(MIRROR_VERTICES, [], MIRROR_TRIANGLES)
    mesh.update()
    obj.data = mesh
    mesh.materials.append(material)
    _set_uv(mesh, UV_MAP, [STANDARD_CORNERS, STANDARD_CORNERS, MIRRORED_CORNERS, MIRRORED_CORNERS])
    return scene, material, tree


def normal_map_mirrored_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, on the mirrored layout: the tangent sign differs across it."""
    scene, _, tree = _mirrored_plane()
    nmap = _node(tree, "ShaderNodeNormalMap", "nmap")
    nmap.space = "TANGENT"
    nmap.inputs["Color"].default_value = NORMAL_MAP_COLOUR
    _emit_vector(tree, nmap.outputs["Normal"])
    return scene


def normal_map_second_uv_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, naming the non-render UV map (UVMap2) in its uv_map.

    The render map (UV_MAP, the active render layer) has tangent +X; UVMap2 has tangent -Y. The
    core must read ``UVMap2.tangent``, not the render map's tangent.
    """
    scene, _, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    _set_uv(mesh, UV_MAP, [UV_CORNERS, UV_CORNERS])
    _set_uv(mesh, UV_MAP_SECOND, [SECOND_UV_CORNERS, SECOND_UV_CORNERS])
    mesh.uv_layers[UV_MAP].active_render = True
    nmap = _node(tree, "ShaderNodeNormalMap", "nmap")
    nmap.space = "TANGENT"
    nmap.uv_map = UV_MAP_SECOND
    nmap.inputs["Color"].default_value = NORMAL_MAP_COLOUR
    _emit_vector(tree, nmap.outputs["Normal"])
    return scene


def normal_map_render_second_uv_scene() -> bpy.types.Scene:
    """Normal Map, tangent space, naming the render UV map, which is the mesh's second map.

    The first map (UV_MAP, tangent +X) is not the render map; the second (UV_MAP_SECOND, tangent
    -Y) is the active render layer, and the Normal Map names it in its uv_map. The core must read
    the render map's named tangent (``UVMap2.tangent``), which the sync exports under its name as
    well as the std ``uv_tangent``. A Normal Map that read the first map, or the std tangent of
    another layer, would differ from Cycles.
    """
    scene, _, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    _set_uv(mesh, UV_MAP, [UV_CORNERS, UV_CORNERS])
    _set_uv(mesh, UV_MAP_SECOND, [SECOND_UV_CORNERS, SECOND_UV_CORNERS])
    mesh.uv_layers[UV_MAP].active_render = False
    mesh.uv_layers[UV_MAP_SECOND].active_render = True
    nmap = _node(tree, "ShaderNodeNormalMap", "nmap")
    nmap.space = "TANGENT"
    nmap.uv_map = UV_MAP_SECOND
    nmap.inputs["Color"].default_value = NORMAL_MAP_COLOUR
    _emit_vector(tree, nmap.outputs["Normal"])
    return scene
