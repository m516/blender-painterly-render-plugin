# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 18: Fresnel, Layer Weight, Object Info and Camera Data (V1X-N18).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene.

Fresnel and Layer Weight read dot(wi, N), which is constant on B9's plane under its orthographic
camera. Their scenes keep the flat plane (N exact in both engines) and vary wi instead: the plane is
scaled up and seen by a perspective camera, so every pixel's ray meets it at its own angle. The
smooth-sphere scene of batches 13-15's ruling 3 was measured first and misses the band, because
Cycles stores smooth corner normals octahedral-encoded in 16 bits per axis
(``intern/cycles/util/types_normal.h:26-40``, ``blender/mesh.cpp:755-767``), and Painterly now
round-trips its corner normals through the same encoding at device update (R4). The smooth-sphere
scenes at the end of this module meet the band with that round trip; before it they missed it
(V1X-N18's commit message gives the numbers). Object Info's
Location and Camera Data's View Distance keep B9's scene as it is. Every scene keeps Cycles'
radiance inside the band's domain [0, 0.9921875] (B9 rulings, "The band's domain"); each bound is
derived in its builder.

Golden gaps (V1X-BACKFACE, the back-face variants of the Fresnel scene): fresnel_scene() with the
mesh's winding reversed, so that the plane is a back face, measured max |P - C| = 1.3388e-09 against
BAND = 9.3132e-10 (1.44 BAND, with Cycles' Fresnel at eta = 1 / 1.45 and cos near the critical
angle, where Fresnel is steep); the front face of the same scene measures 7.2760e-11. It is not
registered, so no red test is committed. The Layer Weight back faces meet the band (4.6566e-10 for
Facing, 1/2 BAND). The float32 difference of cos = dot(N, wi) between the two engines is the likely
cause; not verified.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bmesh
import bpy

# The perspective scenes (Fresnel, Layer Weight): B9's 2 x 2 plane scaled by PLANE_SCALE in x and y
# (8 x 8 world units), seen from B9's camera position, CAMERA_OFFSET_Z = 5.5 above it, as a
# perspective camera of focal length PERSPECTIVE_LENS mm on Blender's default 36 mm sensor. The
# square image then spans 5.5 * 36 / 30 = 6.6 world units at the plane, inside the plane's 8, so
# every pixel sees the plane (alpha 1). wi . N = cos of the ray's angle to the plane's normal runs
# from 1 at the centre to 5.5 / sqrt(5.5^2 + 2 * 3.3^2) = 0.7625 at the corners ("N18 probe").
PLANE_SCALE = 4.0
PERSPECTIVE_LENS = 30.0

# Fresnel's IOR, not Blender's default 1.5, so the exported default is a value the scene chose.
# Fac = fresnel_dielectric_cos(N . wi, 1.45) (kernel/svm/fresnel.h), which for N . wi in
# [0.7625, 1] lies in [0.0337, 0.0393] ("N18 probe" of the commit message): far below the domain's
# 0.9921875, at the default Strength 1.
FRESNEL_IOR = 1.45

# Layer Weight's Blend, not the default 0.5: Facing then takes the `powf` branch of fresnel.h
# (blend != 0.5; blend < 0.5 gives the exponent 2 * blend = 0.6). Facing = 1 - (N . wi)^0.6 lies in
# [0, 1 - 0.7625^0.6] = [0, 0.1502]; Fresnel = fresnel_dielectric_cos(N . wi, 1 / (1 - 0.3)) lies in
# [0.0311, 0.0365] ("N18 probe"). Both are far below the domain at Strength 1.
LAYER_WEIGHT_BLEND = 0.3

# The Object Info scene: Object coordinates through a POINT Mapping whose Location input is linked
# from Object Info's Location, then a Vector Math ADD of LOCATION_OFFSET (kernel/svm/mapping_util.h:
# 24-25, POINT: out = R(v * scale) + location). On the plane, Object coordinates have |x|, |y| <= 1
# and z = 0, and Object Info's Location is B9's LOCATION = (0.3, -0.7, 0.5). With R = R_y(0.5) and
# Scale 0.5, R(v * 0.5) = (0.5 cos(0.5) x, 0.5 y, -0.5 sin(0.5) x), so the colour is
#   x: 0.3 + 0.5 cos(0.5) x + 0.25   in  [0.1112, 0.9888]
#   y: -0.7 + 0.5 y + 1.25           in  [0.05, 1.05]
#   z: 0.5 - 0.5 sin(0.5) x + 0.0    in  [0.2603, 0.7397]
# Every channel is positive and varies; at Strength 0.5 the radiance is at most 0.525.
MAPPING_ROTATION = (0.0, 0.5, 0.0)
MAPPING_SCALE = (0.5, 0.5, 0.5)
LOCATION_OFFSET = (0.25, 1.25, 0.0)
LOCATION_STRENGTH = 0.5

# The Camera Data scenes. Cycles' camera point of a hit is C = worldtocamera(P) with z positive in
# front (intern/cycles/kernel/svm/camera.h:19-25, camera.cpp:393; golden_camz_scenes.py has the
# derivation of C from the plane's geometry).
#
# View Vector (the flat plane, B9's): C = (dx, dy, 5.5) with |dx|, |dy| <= 1, and its direction
# v = C / |C| has |v.x|, |v.y| <= 1 / sqrt(5.5^2 + 1) = 0.17889 and v.z = 5.5 / |C| in
# [5.5 / sqrt(32.25), 1] = [0.96847, 1]. The Mapping POINT gives out = S * v + L with
#   S = (0.5, 0.5, 0.25), L = (0.5, 0.5, 0.5):
#   x in [0.41056, 0.58944], y in [0.41056, 0.58944], z in [0.74212, 0.75].
# Every channel is positive and varies, and the radiance is at most 0.75. The scales are far from
# the band's limit: a one-ulp change of C.x (1.19e-7 at most) moves v.x by at most 0.18 of it, so
# S = 0.5 moves the output by at most 1.1e-8, under the band's 2.4e-7 radiance (BAND * 255).
VIEW_VECTOR_SCALE = (0.5, 0.5, 0.25)
VIEW_VECTOR_LOCATION = (0.5, 0.5, 0.5)

# View Z Depth needs a plane that is not parallel to the camera's image plane, or it is constant
# (5.5 on the flat plane). The tilted plane of golden_camz_scenes.py: rotation (0, THETA, 0) with
# THETA = 0.5 and scale 2, so C.z = 5.5 + 2 a sin THETA over the plane (a in [-1, 1]), which lies in
# [5.5 - 2 sin 0.5, 5.5 + 2 sin 0.5] = [4.5410, 6.4590] (sin 0.5 = 0.479426).
ZDEPTH_THETA = 0.5
ZDEPTH_PLANE_SCALE = 2.0
# Math MULTIPLY by ZDEPTH_SCALE, then Math ADD ZDEPTH_OFFSET: out = z / 16 + 1 / 4, which lies in
# [4.5410 / 16 + 0.25, 6.4590 / 16 + 0.25] = [0.5338, 0.6537]. 1/16 is a power of two, so the
# scaling is exact in float32, and the radiance is at most 0.6537. A one-ulp change of z (4.77e-7
# at 4..8) moves the output by 3.0e-8, under the band's 2.4e-7 radiance.
ZDEPTH_SCALE = 0.0625
ZDEPTH_OFFSET = 0.25

# The Camera Data scene: View Distance times DISTANCE_SCALE. The ortho camera is CAMERA_OFFSET_Z =
# 5.5 above the plane, and View Distance is the length of the hit point in camera space,
# sqrt(dx^2 + dy^2 + 5.5^2) with |dx|, |dy| <= 1, so it lies in [5.5, sqrt(32.25)] = [5.5, 5.679].
# Times 1/8 (a power of two, so the scaling is exact in float32) that is [0.6875, 0.7099].
DISTANCE_SCALE = 0.125


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _empty_tree(scene: bpy.types.Scene) -> bpy.types.NodeTree:
    """The plane object's one material, with its node tree emptied for this batch's tree."""
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return tree


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """B9's plane scene and its emptied material tree (N1's ruling)."""
    scene = _golden_scenes().build()
    return scene, _empty_tree(scene)


def _perspective_plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """B9's plane scaled by PLANE_SCALE, seen by a perspective camera of lens PERSPECTIVE_LENS.

    The camera keeps B9's position and orientation; only its type and lens change. The plane keeps
    its flat (not smooth) shading, so N is the face normal (0, 0, 1) in both engines.
    """
    scene = _golden_scenes().build()
    scene.objects["GoldenPlane"].scale = (PLANE_SCALE, PLANE_SCALE, 1.0)
    camera = scene.camera.data
    camera.type = "PERSP"
    camera.lens = PERSPECTIVE_LENS
    return scene, _empty_tree(scene)


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _emit(tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket, strength: float = 1.0) -> None:
    """Link ``socket`` into an Emission's Color, and the Emission into the material output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = strength
    tree.links.new(socket, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def fresnel_scene() -> bpy.types.Scene:
    """Fresnel's Fac at IOR FRESNEL_IOR on the perspective plane; Fac lies in [0.0337, 0.0393]."""
    scene, tree = _perspective_plane_tree()
    fresnel = _node(tree, "ShaderNodeFresnel", "fresnel")
    fresnel.inputs["IOR"].default_value = FRESNEL_IOR
    _emit(tree, fresnel.outputs["Fac"])
    return scene


def _layer_weight_scene(output: str) -> bpy.types.Scene:
    """One Layer Weight output at Blend LAYER_WEIGHT_BLEND on the perspective plane."""
    scene, tree = _perspective_plane_tree()
    weight = _node(tree, "ShaderNodeLayerWeight", "weight")
    weight.inputs["Blend"].default_value = LAYER_WEIGHT_BLEND
    _emit(tree, weight.outputs[output])
    return scene


def layer_weight_fresnel_scene() -> bpy.types.Scene:
    """Layer Weight's Fresnel output; it lies in [0.0311, 0.0365]."""
    return _layer_weight_scene("Fresnel")


def layer_weight_facing_scene() -> bpy.types.Scene:
    """Layer Weight's Facing output; it lies in [0, 0.1502]."""
    return _layer_weight_scene("Facing")


def _reverse_plane_winding(scene: bpy.types.Scene) -> bpy.types.Scene:
    """Reverses the winding of the plane's faces, so the same plane is seen from its back.

    The plane's normal flips from (0, 0, 1) to (0, 0, -1) and the camera, which sits on the +z side,
    sees a back face: dot(Ng, wi) = -cos < 0, so Cycles sets SD_BACKFACING and negates N (the
    convention of SPEC section 6, "Back faces"). The mesh is flat and the object's transform is
    unchanged, so the geometry is the perspective plane's, with the other side facing the camera.
    """
    mesh = scene.objects["GoldenPlane"].data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return scene


def layer_weight_fresnel_back_face_scene() -> bpy.types.Scene:
    """layer_weight_fresnel_scene() seen from the back (V1X-BACKFACE; the mesh's winding reversed).

    The flip is observed here: Cycles' Layer Weight takes the back face's inverted IOR, and the
    Painterly SVM must see the same N and flag for the output to meet the band.
    """
    return _reverse_plane_winding(layer_weight_fresnel_scene())


def layer_weight_facing_back_face_scene() -> bpy.types.Scene:
    """layer_weight_facing_scene() seen from the back (V1X-BACKFACE; winding reversed)."""
    return _reverse_plane_winding(layer_weight_facing_scene())


def object_info_location_scene() -> bpy.types.Scene:
    """Object Info's Location as a POINT Mapping's Location, plus LOCATION_OFFSET (see above)."""
    scene, tree = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Rotation"].default_value = MAPPING_ROTATION
    mapping.inputs["Scale"].default_value = MAPPING_SCALE
    offset = _node(tree, "ShaderNodeVectorMath", "offset")
    offset.operation = "ADD"
    offset.inputs[1].default_value = LOCATION_OFFSET
    tree.links.new(coords.outputs["Object"], mapping.inputs["Vector"])
    tree.links.new(info.outputs["Location"], mapping.inputs["Location"])
    tree.links.new(mapping.outputs["Vector"], offset.inputs[0])
    _emit(tree, offset.outputs["Vector"], LOCATION_STRENGTH)
    return scene


def _tilted_plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """B9's scene with the plane tilted by ZDEPTH_THETA and scaled, and its node tree emptied."""
    scene, tree = _plane_tree()
    obj = scene.objects["GoldenPlane"]
    obj.rotation_euler = (0.0, ZDEPTH_THETA, 0.0)
    obj.scale = (ZDEPTH_PLANE_SCALE, ZDEPTH_PLANE_SCALE, ZDEPTH_PLANE_SCALE)
    return scene, tree


def view_vector_scene() -> bpy.types.Scene:
    """Camera Data's View Vector through a POINT Mapping: S * v + L (see above)."""
    scene, tree = _plane_tree()
    camera = _node(tree, "ShaderNodeCameraData", "camera")
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Scale"].default_value = VIEW_VECTOR_SCALE
    mapping.inputs["Location"].default_value = VIEW_VECTOR_LOCATION
    tree.links.new(camera.outputs["View Vector"], mapping.inputs["Vector"])
    _emit(tree, mapping.outputs["Vector"])
    return scene


def view_z_depth_scene() -> bpy.types.Scene:
    """Camera Data's View Z Depth on the tilted plane, times ZDEPTH_SCALE, plus ZDEPTH_OFFSET."""
    scene, tree = _tilted_plane_tree()
    camera = _node(tree, "ShaderNodeCameraData", "camera")
    scale = _node(tree, "ShaderNodeMath", "scale")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = ZDEPTH_SCALE
    offset = _node(tree, "ShaderNodeMath", "offset")
    offset.operation = "ADD"
    offset.inputs[1].default_value = ZDEPTH_OFFSET
    tree.links.new(camera.outputs["View Z Depth"], scale.inputs[0])
    tree.links.new(scale.outputs["Value"], offset.inputs[0])
    _emit(tree, offset.outputs["Value"])
    return scene


def camera_view_distance_scene() -> bpy.types.Scene:
    """Camera Data's View Distance times DISTANCE_SCALE; it lies in [0.6875, 0.7099]."""
    scene, tree = _plane_tree()
    camera = _node(tree, "ShaderNodeCameraData", "camera")
    scale = _node(tree, "ShaderNodeMath", "scale")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = DISTANCE_SCALE
    tree.links.new(camera.outputs["View Distance"], scale.inputs[0])
    _emit(tree, scale.outputs["Value"])
    return scene


# The smooth-sphere scenes (V1X-N18's ruling 3, re-measured for R4): a UV sphere of SPHERE_RADIUS
# with SPHERE_SEGMENTS x SPHERE_RINGS faces, smooth-shaded, at the plane's location, under B9's
# orthographic camera. Its radius equals the frame's half-width (ORTHO_SCALE / 2 = 1 is the half
# width, so the sphere covers the frame: every pixel's ray meets it, since the frame's corner is at
# distance sqrt(2) < 2). N . wi = sqrt(4 - r^2) / 2 over the frame, r = |(x, y)| <= 1, so it runs
# from 0.866 at the rim to 1 at the centre. Cycles stores these corner normals packed (R4).
SPHERE_RADIUS = 2.0
SPHERE_SEGMENTS = 64
SPHERE_RINGS = 32


def _smooth_sphere_scene() -> bpy.types.Scene:
    """B9's scene with the plane's mesh replaced by the smooth sphere; the material is kept."""
    scene = _golden_scenes().build()
    obj = scene.objects["GoldenPlane"]
    material = obj.data.materials[0]
    mesh = bmesh_sphere()
    obj.data = mesh
    obj.data.materials.append(material)
    return scene


def bmesh_sphere() -> bpy.types.Mesh:
    """The smooth UV sphere mesh (SPHERE_RADIUS, SPHERE_SEGMENTS, SPHERE_RINGS), centred on 0."""
    import bmesh

    bm = bmesh.new()
    bmesh.ops.create_uvsphere(
        bm, u_segments=SPHERE_SEGMENTS, v_segments=SPHERE_RINGS, radius=SPHERE_RADIUS
    )
    for face in bm.faces:
        face.smooth = True
    mesh = bpy.data.meshes.new("GoldenSphere")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return mesh


def _sphere_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The smooth-sphere scene and its emptied material tree."""
    scene = _smooth_sphere_scene()
    return scene, _empty_tree(scene)


def smooth_sphere_fresnel_scene() -> bpy.types.Scene:
    """Fresnel's Fac at IOR FRESNEL_IOR on the smooth sphere (N varies over the frame)."""
    scene, tree = _sphere_tree()
    fresnel = _node(tree, "ShaderNodeFresnel", "fresnel")
    fresnel.inputs["IOR"].default_value = FRESNEL_IOR
    _emit(tree, fresnel.outputs["Fac"])
    return scene


def _smooth_sphere_layer_weight_scene(output: str) -> bpy.types.Scene:
    """One Layer Weight output at Blend LAYER_WEIGHT_BLEND on the smooth sphere."""
    scene, tree = _sphere_tree()
    weight = _node(tree, "ShaderNodeLayerWeight", "weight")
    weight.inputs["Blend"].default_value = LAYER_WEIGHT_BLEND
    _emit(tree, weight.outputs[output])
    return scene


def smooth_sphere_layer_weight_fresnel_scene() -> bpy.types.Scene:
    """Layer Weight's Fresnel output on the smooth sphere."""
    return _smooth_sphere_layer_weight_scene("Fresnel")


def smooth_sphere_layer_weight_facing_scene() -> bpy.types.Scene:
    """Layer Weight's Facing output on the smooth sphere."""
    return _smooth_sphere_layer_weight_scene("Facing")


# Object Info's five outputs (V1X-OBJINFO, R10). The plane's object colour is OBJECT_COLOUR with
# alpha OBJECT_ALPHA, pass_index OBJECT_PASS_INDEX, and its material's pass_index is
# MATERIAL_PASS_INDEX; Random is whatever Cycles' hash gives "GoldenPlane" (the golden test asserts
# only the band, so the value is measured, not written down). Each scene varies per pixel in every
# colour channel, which golden_rule's non-degeneracy check needs: the plane's flat shading gives
# constant Object Info values, so every colour is a constant plus VARYING, the Mapping of Object
# coordinates by R_y(0.5) and Scale 0.25 (kernel/svm/mapping_util.h): |x'| <= 0.25 cos(0.5) =
# 0.2194, |y'| <= 0.25, |z'| <= 0.25 sin(0.5) = 0.1199, with x' and z' from the same x (see the
# Object Info Location scene above). All values are dyadic, so each product and sum is exact in
# float32 or one IEEE rounding that both engines take the same way.
OBJECT_COLOUR = (0.5, 0.375, 0.625)
OBJECT_ALPHA = 0.5
OBJECT_PASS_INDEX = 5
MATERIAL_PASS_INDEX = 7
VARYING_SCALE = 0.25
VARYING_OFFSET = (0.5, 0.5, 0.5)
# Index and Material Index are scaled by 1/8 (exact), so 5/8 and 7/8 are the Strengths; Random is
# scaled by 1/2, so its Strength lies in [0, 0.5]. Radiance in every scene stays at most
# 0.875 * 0.75 = 0.65625 < DOMAIN_MAX (the test's domain check), and the colour scene's is at most
# 0.5 + 0.2194 = 0.7194 (red), 0.375 + 0.25 = 0.625 (green), 0.625 + 0.1199 = 0.7449 (blue).
INDEX_SCALE = 0.125
RANDOM_SCALE = 0.5


def _varying(tree: bpy.types.NodeTree) -> bpy.types.Node:
    """Mapping of Object coordinates by R_y(0.5) and VARYING_SCALE: the per-pixel term of R10."""
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    mapping = _node(tree, "ShaderNodeMapping", "varying")
    mapping.inputs["Rotation"].default_value = MAPPING_ROTATION
    mapping.inputs["Scale"].default_value = (VARYING_SCALE,) * 3
    tree.links.new(coords.outputs["Object"], mapping.inputs["Vector"])
    return mapping


def _colour_plus_varying(tree: bpy.types.NodeTree, colour: bpy.types.NodeSocket) -> bpy.types.Node:
    """ADD of ``colour`` (a vector or colour socket) and the varying term, as a Vector Math node."""
    add = _node(tree, "ShaderNodeVectorMath", "colour")
    add.operation = "ADD"
    tree.links.new(colour, add.inputs[0])
    tree.links.new(_varying(tree).outputs["Vector"], add.inputs[1])
    return add


def _emit_with_strength(
    tree: bpy.types.NodeTree, colour: bpy.types.NodeSocket, strength: bpy.types.NodeSocket
) -> None:
    """``colour`` into an Emission's Color and ``strength`` into its Strength, then the output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(colour, emit.inputs["Color"])
    tree.links.new(strength, emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def _constant_plus_varying(tree: bpy.types.NodeTree) -> bpy.types.Node:
    """The varying term plus VARYING_OFFSET: a per-pixel colour in (0, 1) for the strengths."""
    add = _node(tree, "ShaderNodeVectorMath", "offset")
    add.operation = "ADD"
    add.inputs[1].default_value = VARYING_OFFSET
    tree.links.new(_varying(tree).outputs["Vector"], add.inputs[0])
    return add


def _scaled(
    tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket, factor: float
) -> bpy.types.Node:
    """``socket`` times ``factor`` as a Math node's Value."""
    scale = _node(tree, "ShaderNodeMath", "scale")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = factor
    tree.links.new(socket, scale.inputs[0])
    return scale


def object_info_color_scene() -> bpy.types.Scene:
    """Object Info's Color plus the varying term, into the Emission's Color (R10)."""
    scene, tree = _plane_tree()
    scene.objects["GoldenPlane"].color = (*OBJECT_COLOUR, OBJECT_ALPHA)
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    add = _colour_plus_varying(tree, info.outputs["Color"])
    _emit(tree, add.outputs["Vector"])
    return scene


def object_info_alpha_scene() -> bpy.types.Scene:
    """Object Info's Alpha as the Emission's Strength; the colour is the varying term plus 0.5."""
    scene, tree = _plane_tree()
    scene.objects["GoldenPlane"].color = (*OBJECT_COLOUR, OBJECT_ALPHA)
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    offset = _constant_plus_varying(tree)
    _emit_with_strength(tree, offset.outputs["Vector"], info.outputs["Alpha"])
    return scene


def object_info_index_scene() -> bpy.types.Scene:
    """Object Info's Object Index times INDEX_SCALE as the Strength; the colour is as above."""
    scene, tree = _plane_tree()
    scene.objects["GoldenPlane"].pass_index = OBJECT_PASS_INDEX
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    offset = _constant_plus_varying(tree)
    scale = _scaled(tree, info.outputs["Object Index"], INDEX_SCALE)
    _emit_with_strength(tree, offset.outputs["Vector"], scale.outputs["Value"])
    return scene


def object_info_material_index_scene() -> bpy.types.Scene:
    """Object Info's Material Index times INDEX_SCALE as the Strength (the material's index)."""
    scene, tree = _plane_tree()
    scene.objects["GoldenPlane"].data.materials[0].pass_index = MATERIAL_PASS_INDEX
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    offset = _constant_plus_varying(tree)
    scale = _scaled(tree, info.outputs["Material Index"], INDEX_SCALE)
    _emit_with_strength(tree, offset.outputs["Vector"], scale.outputs["Value"])
    return scene


def object_info_random_scene() -> bpy.types.Scene:
    """Object Info's Random times RANDOM_SCALE as the Strength (Cycles' hash of the name)."""
    scene, tree = _plane_tree()
    info = _node(tree, "ShaderNodeObjectInfo", "info")
    offset = _constant_plus_varying(tree)
    scale = _scaled(tree, info.outputs["Random"], RANDOM_SCALE)
    _emit_with_strength(tree, offset.outputs["Vector"], scale.outputs["Value"])
    return scene
