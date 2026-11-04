# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 15: Geometry (N15) and Environment Texture (N15).

Geometry scenes. The reference plane is flat, so its Normal, Tangent and Incoming are constant over
it (a constant scene fails non-degeneracy). Each Geometry scene therefore puts a smooth-shaded UV
sphere in the plane's place (the object ``GoldenPlane`` keeps its material and location). The sphere
covers the whole ortho frame, so every pixel is an opaque surface and alpha is 1 everywhere. Each
scene's emission is an affine map of one Geometry output, with a dyadic factor:

- ``geometry_position``: Position * POSITION_FACTOR + 0.5. Committed (meets the band).
- ``geometry_incoming``: Incoming * UNIT_FACTOR + 0.5. Committed (meets the band).
- ``geometry_normal``: Normal * UNIT_FACTOR + 0.5. A gap scene: built and registered so that
  ``render_golden.py`` can measure it, but its golden test is not committed (it misses the band; see
  the commit's "Golden gaps" table and ``test_golden_batch_15.py``).
- ``geometry_tangent``: Tangent * UNIT_FACTOR + 0.5. A gap scene, as Normal.

Parametric has no golden scene: it is discontinuous at every triangle edge by definition (N15
ruling 3), so it is tested by export only (``test_sync_shader_batch_15.py``).

Environment Texture scenes. The reference plane's Generated drives the Vector input, so each pixel
looks up the image along a direction in the plane's xy quadrant. One scene per projection: the
default Equirectangular and Mirror Ball. Both use Closest interpolation (N10's ruling 3: Linear adds
float operations whose order differs between the engines, and the band was measured without them).

Every scene keeps Cycles' radiance inside the band's domain [0, DOMAIN_MAX] (B9 rulings): each
builder's comment derives its bound, and :func:`radiance_bound` returns it for the golden test.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers the builders
lazily by path (``_batch_builder``), so this module is loaded only when a scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bmesh
import bpy

# The sphere is centred on the plane's location and has this radius (world units). Its extent
# covers the ortho frame (ORTHO_SCALE / 2 = 1 about the camera axis) with room to spare: the frame's
# corners lie at sqrt(2) < SPHERE_RADIUS.
SPHERE_RADIUS = 1.5
SPHERE_SEGMENTS = 16
SPHERE_RINGS = 8

# Every emission factor is a power of two, so the products are exact in float32.
UNIT_FACTOR = 0.25
POSITION_FACTOR = 0.125
# The offset that centres a signed value in [0, 1]: the emission is value * factor + 0.5.
SIGNED_OFFSET = 0.5

# The sphere's shift, in pixels of the golden frame (x, y), so that no pixel centre lies on a mesh
# edge that passes through the image centre. The sphere's meridians at multiples of 45 degrees
# project onto the lines x = +-y through the centre, and the pixel centres (i + 1/2, j + 1/2) lie on
# those lines. The flat-shaded first run needed this (a pixel centre on an edge let the two engines
# pick mirrored facets); the smooth-shaded sphere keeps it, so all Geometry scenes share one
# placement. The shift is dyadic, so the object's location is exact in float32, and it makes x - y,
# x + y, x and y non-zero at every pixel centre: an offset of (1/8, 3/8) px.
SPHERE_SHIFT_PIXELS = (0.125, 0.375)

# The environment lookup's shift, in pixels of the golden frame (x, y). Equirectangular's u is
# atan2(y, x) / 2pi + 1/2, so the texel edges at multiples of 45 degrees are the lines x = +-y
# through the image centre. The pixel centres of those diagonals lie on the edges, and Cycles and
# Painterly round u to different texels there (the whole mismatch of the unshifted scene, 8 pixels,
# all on the diagonal). The shift of (1/4, 0) px is dyadic and moves every pixel centre off the
# lines x = +-y, x = 0 and y = 0, so no centre is a texel-edge tie (the card's rule for a pattern
# edge: move the pattern by a derived offset and say so; the band is never widened).
ENV_SHIFT_PIXELS = (0.25, 0.0)

# The environment image: ENV_WIDTH x ENV_HEIGHT texels, float, tagged Linear Rec.709 (scene linear,
# so it survives the save and reopen as float bits: N10's ruling after the second run). Texel
# (row, column) is (column + 1) / 16 in red, (row + 1) / 8 in green and (ENV_WIDTH - column) / 16 in
# blue: every channel varies, and every value is a dyadic rational at most ENV_MAX.
ENV_WIDTH = 8
ENV_HEIGHT = 4
ENV_COLORSPACE = "Linear Rec.709"
ENV_IMAGE = "golden_environment"
ENV_MAX = 0.5
ENV_RED_STEP = 1 / 16
ENV_GREEN_STEP = 1 / 8
ENV_BLUE_STEP = 1 / 16
# The Environment Texture's interpolation: Closest, as N10's Image Texture golden scenes use it.
ENV_INTERPOLATION = "Closest"

# The sphere's extent bound (every surface point p has |p_i| <= |location_i| + SPHERE_RADIUS):
# the plane's location is (0.3, -0.7, 0.5), so the largest coordinate magnitude is 0.7, and the
# bound is 0.7 + 1.5 = 2.2. A Position scene's radiance is p * POSITION_FACTOR + 0.5, so it lies in
# [0.5 - 2.2 / 8, 0.5 + 2.2 / 8] = [0.225, 0.775].
LOCATION_MAX_ABS = 0.7
POSITION_BOUND = LOCATION_MAX_ABS + SPHERE_RADIUS


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene and its plane material, with the material's node tree emptied."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _sphere_mesh() -> bpy.types.Mesh:
    """A smooth-shaded UV sphere of SPHERE_RADIUS, triangulated, centred on its origin.

    Smooth shading makes the vertex normals, and so Normal and Tangent, continuous across the
    triangle edges (N15 ruling 3); a flat-shaded sphere has a facet normal that jumps at each edge.
    """
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(
        bm, u_segments=SPHERE_SEGMENTS, v_segments=SPHERE_RINGS, radius=SPHERE_RADIUS
    )
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    for face in bm.faces:
        face.smooth = True
    mesh = bpy.data.meshes.new("GoldenSphere")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return mesh


def _sphere_scene() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene with its plane replaced by the sphere, and its material's tree emptied.

    The sphere takes the plane object's location and material, so the camera and the film are
    ``build()``'s.
    """
    scene, tree = _plane_tree()
    obj = scene.objects["GoldenPlane"]
    old_mesh = obj.data
    mesh = _sphere_mesh()
    mesh.materials.append(old_mesh.materials[0])
    obj.data = mesh
    bpy.data.meshes.remove(old_mesh)
    unit = _golden_scenes().WORLD_UNITS_PER_PIXEL
    shift_x, shift_y = SPHERE_SHIFT_PIXELS
    obj.location = (
        obj.location[0] + shift_x * unit,
        obj.location[1] + shift_y * unit,
        obj.location[2],
    )
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _scaled_offset(
    tree: bpy.types.NodeTree, source: bpy.types.NodeSocket, factor: float, offset: float
) -> bpy.types.NodeSocket:
    """``source * factor + offset`` as two Vector Math nodes; returns the sum's output socket.

    Multiply by a constant vector, then Add a constant vector. Both are Vector Math's own inputs
    (B8's rows Vector1 and Vector2), so the constants are exported as the node's defaults.
    """
    scale = _node(tree, "ShaderNodeVectorMath", "scale")
    scale.operation = "MULTIPLY"
    scale.inputs[0].default_value = (0.0, 0.0, 0.0)
    scale.inputs[1].default_value = (factor, factor, factor)
    tree.links.new(source, scale.inputs[0])
    shift = _node(tree, "ShaderNodeVectorMath", "shift")
    shift.operation = "ADD"
    shift.inputs[1].default_value = (offset, offset, offset)
    tree.links.new(scale.outputs["Vector"], shift.inputs[0])
    return shift.outputs["Vector"]


def _geometry_scene(socket_name: str, factor: float) -> bpy.types.Scene:
    """The sphere, emitting Geometry's ``socket_name`` times ``factor`` plus SIGNED_OFFSET."""
    scene, tree = _sphere_scene()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    geometry = _node(tree, "ShaderNodeNewGeometry", "geometry")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    colour = _scaled_offset(tree, geometry.outputs[socket_name], factor, SIGNED_OFFSET)
    tree.links.new(colour, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def geometry_position_scene() -> bpy.types.Scene:
    """Position on the sphere. Radiance per channel is in [0.225, 0.775] (POSITION_BOUND)."""
    return _geometry_scene("Position", POSITION_FACTOR)


def geometry_normal_scene() -> bpy.types.Scene:
    """Normal on the sphere (a gap scene): each component in [-1, 1], radiance in [0.25, 0.75]."""
    return _geometry_scene("Normal", UNIT_FACTOR)


def geometry_tangent_scene() -> bpy.types.Scene:
    """Tangent on the sphere (a gap scene): a unit vector, so radiance is in [0.25, 0.75]."""
    return _geometry_scene("Tangent", UNIT_FACTOR)


def geometry_incoming_scene() -> bpy.types.Scene:
    """Incoming on the sphere: a unit vector, so radiance is in [0.25, 0.75]."""
    scene = _geometry_scene("Incoming", UNIT_FACTOR)
    camera = scene.camera.data
    camera.type = "PERSP"
    camera.lens = 100.0
    return scene


def _env_image() -> bpy.types.Image:
    """The environment image: texel (row, column) per the module's ENV_* constants; packed."""
    image = bpy.data.images.new(ENV_IMAGE, ENV_WIDTH, ENV_HEIGHT, float_buffer=True)
    image.colorspace_settings.name = ENV_COLORSPACE
    pixels: list[float] = []
    for row in range(ENV_HEIGHT):
        for column in range(ENV_WIDTH):
            red = (column + 1) * ENV_RED_STEP
            green = (row + 1) * ENV_GREEN_STEP
            blue = (ENV_WIDTH - column) * ENV_BLUE_STEP
            pixels.extend((red, green, blue, 1.0))
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


def _environment_scene(projection: str) -> bpy.types.Scene:
    """The plane's Generated drives an Environment Texture of the projection; its Color is emitted.

    The image is made after ``build()``, which starts from a factory reset that removes images.
    """
    scene, tree = _plane_tree()
    image = _env_image()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    env = _node(tree, "ShaderNodeTexEnvironment", "environment")
    env.image = image
    env.projection = projection
    env.interpolation = ENV_INTERPOLATION
    emit = _node(tree, "ShaderNodeEmission", "emit")
    shift = _node(tree, "ShaderNodeVectorMath", "shift")
    shift.operation = "ADD"
    # Generated spans the plane's ORTHO_SCALE world units over SIZE pixels: 1 / SIZE per pixel.
    per_pixel = 1.0 / _golden_scenes().SIZE
    shift.inputs[1].default_value = (
        ENV_SHIFT_PIXELS[0] * per_pixel,
        ENV_SHIFT_PIXELS[1] * per_pixel,
        0.0,
    )
    tree.links.new(coords.outputs["Generated"], shift.inputs[0])
    tree.links.new(shift.outputs["Vector"], env.inputs["Vector"])
    tree.links.new(env.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def environment_texture_equirectangular_scene() -> bpy.types.Scene:
    """The default projection: radiance is a texel, so it lies in [0, ENV_MAX]."""
    return _environment_scene("EQUIRECTANGULAR")


def environment_texture_mirror_ball_scene() -> bpy.types.Scene:
    """The Mirror Ball projection: radiance is a texel, so it lies in [0, ENV_MAX]."""
    return _environment_scene("MIRROR_BALL")
