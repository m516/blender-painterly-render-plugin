# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 10: Image Texture (N10).

Two scenes, one per storage type of an image, each an emission plane whose Emission Color is an
Image Texture's Color, driven by Texture Coordinate's UV (BRIEF.md:239-246):

- ``image_texture_float``: a float image tagged Linear Rec.709 (scene linear). Its 64 floats are
  exact dyadic values, so they reach the core as float32 bits and no colour transform applies.
- ``image_texture_byte``: a byte image tagged sRGB (class ``scene_linear_srgb``) with dyadic bytes,
  so Cycles and Painterly both decode the texels with the sRGB transfer function
  (``NODE_IMAGE_COMPRESS_AS_SRGB`` in the core).

Both images are packed into the .blend, because ``render_golden.py`` saves the scene and reopens it
before the Painterly render. Packed bytes and packed scene-linear floats come back unchanged; the
golden test checks that before it compares any render (N10 rulings, after the second run).

Every texel lies inside the band's domain: the scene's radiance is a convex combination of texels,
and each scene's bound is the largest decoded texel, which the test derives from the same values.

The float scene's UVs run over [0, 2], not [0, 1]: its plane's second half samples past the image's
edge, so the Image Texture's extension decides those texels. Both scenes set the extension to Repeat
(the core's ``periodic`` / ``repeat``) explicitly, so the test does not depend on Blender's default.
Repeat is the mode the TESTS-9 mutant (Repeat mapped to ``extend``) must fail. The byte scene's UVs
stay in [0, 1], so its texels never reach the extension (TQ.7 TESTS-9).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers the builders
lazily by path (``_batch_builder``), so this module is loaded only when a scene is rendered.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import bpy

# The image is IMAGE_SIZE x IMAGE_SIZE texels. A texel is addressed by its row (0 is the bottom
# scanline, Blender's order) and its column.
IMAGE_SIZE = 4
# The float image's grey level of column i is (i + 1) * FLOAT_VALUE_STEP. 1/8 is a dyadic rational,
# so the values 0.125, 0.25, 0.375 and 0.5 are exact in float32, and so is any interpolation
# between them with a dyadic weight (N10 step 1's probe: a float image stores 0.125 as 0.125).
FLOAT_VALUE_STEP = 0.125
# The byte image's bytes are multiples of BYTE_STEP, a dyadic rational: 32, 64, 96 and 128.
BYTE_STEP = 32
# The colour spaces the two images are tagged with. Linear Rec.709 is Blender's scene linear
# space; sRGB is the byte default and the sRGB transfer function's class (scene_linear_srgb).
FLOAT_COLORSPACE = "Linear Rec.709"
BYTE_COLORSPACE = "sRGB"
# The plane spans [-1, 1] in its local x and y (golden_scenes.PLANE); its UV map is that span
# mapped to [0, 1], so u = (x + 1) / 2, with 2 the span's width (a definition, not a tuned value).
PLANE_SPAN = 2.0
PLANE_UV_OFFSET = 1.0
UV_LAYER_NAME = "UVMap"
# The byte maximum of the byte image: a byte b is b / BYTE_MAX (a definition: 2**8 - 1 levels, the
# largest byte; util/color.h:19-22 divides a byte by the same 255).
BYTE_MAX = 255
# The UV scale of each scene: the float scene's u and v run over [0, 2] (the plane's [0, 1] scaled
# by two), so the Repeat extension acts on the float image. The byte scene stays in [0, 1].
FLOAT_UV_SCALE = 2.0
BYTE_UV_SCALE = 1.0
# The Image Texture's extension, set explicitly on both scenes. Repeat is also Blender's default; it
# is named here so the exercised mode does not change with the default.
EXTENSION = "REPEAT"


def float_texel(row: int, column: int) -> float:
    """The float image's grey level at (row, column), in every colour channel."""
    del row  # the float image varies by column only
    return (column + 1) * FLOAT_VALUE_STEP


def byte_texel(row: int, column: int) -> tuple[int, int, int]:
    """The byte image's (R, G, B) bytes at (row, column); R and B vary by column, G by row.

    The three channels differ, so each channel of the render varies on its own (the rule's
    non-degeneracy check, per channel).
    """
    red = (column + 1) * BYTE_STEP
    green = (row + 1) * BYTE_STEP
    blue = (IMAGE_SIZE - column) * BYTE_STEP
    return red, green, blue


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
    """The reference scene's plane material, with its node tree emptied for this batch's tree."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _add_uv_map(scene: bpy.types.Scene, uv_scale: float) -> None:
    """Give the plane a UV map: each corner's (x, y) of [-1, 1]^2 mapped to [0, uv_scale]^2.

    With ``uv_scale`` 1 the map is the unit square; a larger scale leaves [0, 1] (see the module).
    """
    mesh = scene.objects["GoldenPlane"].data
    uv_layer = mesh.uv_layers.new(name=UV_LAYER_NAME)
    for loop in mesh.loops:
        co = mesh.vertices[loop.vertex_index].co
        uv_layer.data[loop.index].uv = (
            uv_scale * (co.x + PLANE_UV_OFFSET) / PLANE_SPAN,
            uv_scale * (co.y + PLANE_UV_OFFSET) / PLANE_SPAN,
        )


def _float_image() -> bpy.types.Image:
    """The float image: texel (row, column) is float_texel in RGB, alpha 1; packed, scene linear."""
    image = bpy.data.images.new("golden_float", IMAGE_SIZE, IMAGE_SIZE, float_buffer=True)
    image.colorspace_settings.name = FLOAT_COLORSPACE
    pixels: list[float] = []
    for row in range(IMAGE_SIZE):
        for column in range(IMAGE_SIZE):
            value = float_texel(row, column)
            pixels.extend((value, value, value, 1.0))
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


def _byte_image() -> bpy.types.Image:
    """The byte image: texel (row, column) is byte_texel over 255, alpha 255; packed, sRGB."""
    image = bpy.data.images.new("golden_byte", IMAGE_SIZE, IMAGE_SIZE, alpha=True)
    image.colorspace_settings.name = BYTE_COLORSPACE
    pixels: list[float] = []
    for row in range(IMAGE_SIZE):
        for column in range(IMAGE_SIZE):
            red, green, blue = byte_texel(row, column)
            pixels.extend((red / BYTE_MAX, green / BYTE_MAX, blue / BYTE_MAX, 1.0))
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _image_texture_scene(
    make_image: Callable[[], bpy.types.Image], uv_scale: float
) -> bpy.types.Scene:
    """Texture Coordinate's UV drives an Image Texture of ``make_image()``; its Color is emitted.

    The image is made after the plane: ``build()`` starts from a factory reset, which removes every
    image made before it. ``uv_scale`` is the UV map's scale (see :func:`_add_uv_map`).
    """
    scene, tree = _plane_tree()
    _add_uv_map(scene, uv_scale)
    image = make_image()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    image_node = _node(tree, "ShaderNodeTexImage", "image")
    image_node.image = image
    # Closest, not Linear: a linear weight carries the float32 round-off of the interpolated UV in
    # each engine (measured: about 4 ulps of radiance, above BAND), while Closest returns the texel
    # itself in both (N10 deviation, recorded in the report). Linear is covered at texel centres by
    # the core's doctest.
    image_node.interpolation = "Closest"
    image_node.extension = EXTENSION
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["UV"], image_node.inputs["Vector"])
    tree.links.new(image_node.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def image_texture_float_scene() -> bpy.types.Scene:
    """The float image's scene: scene-linear floats, no transfer function."""
    return _image_texture_scene(_float_image, FLOAT_UV_SCALE)


def image_texture_byte_scene() -> bpy.types.Scene:
    """The byte image's scene: sRGB bytes, decoded by both engines' sRGB transfer function."""
    return _image_texture_scene(_byte_image, BYTE_UV_SCALE)
