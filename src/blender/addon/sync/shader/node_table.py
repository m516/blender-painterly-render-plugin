# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The node table: Blender's ``bl_idname`` → Cycles' type name and socket names (B8, BRIEF.md:223).

Rule 1: :data:`NODE_TABLE` maps a Blender node's ``bl_idname`` to a :class:`NodeRow`, which holds
the Cycles type name (``NodeType::add``'s first argument, e.g. ``"emission"``, which is a Cycles
type name and not a Blender idname: BRIEF.md:52-55), the Cycles UI names of the node's linkable
inputs and outputs, and the getter that reads the node's parameters from Blender's RNA. Each row is
transcribed from the vendored node definition named beside it. The table holds B8's four rows,
batch 1's four (N1: Value, RGB, Math and Vector Math), batch 5's two (N5: Color Ramp and RGB
Curves), batch 6's one (N6: Mapping; Texture Coordinate is B8's row), batch 10's one (N10: Image
Texture), batch 11's six (N11: the Principled, Diffuse, Glossy, Glass, Refraction and
Transparent BSDFs; Emission is B8's row), batch 12's three (N12: Mix Shader, Add Shader and
Background) and batch 21's nine (V1X-N21: Float Curve, Mix (Legacy), Normal, Radial Tiling, Light
Falloff, Gabor Texture, Curves Info, Point Info and Volume Info). A node outside them has no row and
:func:`export_graph` reports it.

Rule 2: :func:`input_candidates` and :func:`output_candidates` are Cycles' socket-name ladders
(``intern/cycles/blender/shader.cpp:1212-1281`` and ``:1283-1323``). :func:`socket_name` returns the
first candidate that the row names.

Rule 3: :func:`enum_name` turns an RNA enum identifier (a Math or Vector Math ``operation``, or a
BSDF's ``distribution`` or Principled's ``subsurface_method``) into Cycles' ``NodeEnum`` name: the
lowercase of the identifier, except the four entries of :data:`ENUM_ALIASES`. Every BSDF identifier
of bpy 5.2.2 lowercases onto its Cycles name, so the BSDF rows need no alias (batch 11's test pins
it).

No value here is a tunable: every entry is a Cycles or Blender definition. Nothing is exported by
this module; :mod:`export` uses it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Literal

import bpy

from ..image import alpha_type_of, classify_colorspace

# The Cycles type name of the graph's output node (``OutputNode.inc:3``). Both Blender output nodes
# map to it, because Cycles has one graph output (BRIEF.md:224, shader.cpp:1451-1453). A row of
# this type is never exported as a node (export.py).
CYCLES_OUTPUT: Final = "output"

# The Cycles prefixes, renames and suffixes of the socket ladders (shader.cpp:1212-1323).
CLOSURE_PREFIX: Final = "Shader"
CLOSURE_NAME: Final = "Closure"
MIX_IDNAME: Final = "ShaderNodeMix"
MIX_INPUT_RENAMES: Final[Mapping[str, str]] = {
    "Factor_Float": "Factor",
    "Factor_Vector": "Factor",
    "A_Float": "A",
    "B_Float": "B",
    "A_Color": "A",
    "B_Color": "B",
    "A_Vector": "A",
    "B_Vector": "B",
}
# The numbering suffixes: a second or third socket of one name (shader.cpp:1212-1281).
NUMBERING: Final[tuple[tuple[str, str], ...]] = (
    ("_001", "2"),
    (".001", "2"),
    ("_002", "3"),
    (".002", "3"),
)
# The name a socket gets when no numbering suffix matched (shader.cpp:1212-1281).
FIRST_COPY_SUFFIX: Final = "1"
MIX_OUTPUT_RENAMES: Final[Mapping[str, str]] = {
    "Result_Float": "Result",
    "Result_Color": "Result",
    "Result_Vector": "Result",
}
FUNCTION_VECTOR_IDNAME: Final = "FunctionNodeInputVector"
FUNCTION_VECTOR_OUTPUT: Final = "Vector"
FUNCTION_VECTOR_OUTPUT_RENAME: Final = "Color"

# The four Math operations whose bpy RNA identifier is not their NodeEnum name (MathNode.inc:6-46
# against bpy 5.2.2's 41 identifiers; the enum guard of B8 step 5 pins both sides).
ENUM_ALIASES: Final[Mapping[str, str]] = {
    "FRACT": "fraction",
    "INVERSE_SQRT": "inversesqrt",
    "SMOOTH_MAX": "smoothmax",
    "SMOOTH_MIN": "smoothmin",
}


class PainterlyUnknownNode(Exception):
    """A node this table has no row for (BRIEF.md:230)."""

    def __init__(self, node_name: str, idname: str) -> None:
        """Name the node and its Blender type.

        Args:
            node_name: the Blender node's name, as ``bpy.types.Node.name`` gives it. Where no node
                is at hand (:func:`cycles_type`, :func:`socket_name`), the idname.
            idname: the node's ``bpy.types.Node.bl_idname``.
        """
        super().__init__(f"{node_name}: the node type {idname} is not in the node table")
        self.node_name = node_name
        self.idname = idname


@dataclass(frozen=True)
class NodeRow:
    """One row of the table: a Cycles node type and its socket names.

    Attributes:
        cycles_type: ``NodeType::add``'s name, e.g. ``"emission"``.
        inputs: the Cycles UI names of the linkable inputs, in Cycles' order.
        outputs: the Cycles UI names of the outputs, in Cycles' order.
        parameters: reads the node's parameters from Blender's RNA, keyed by Cycles member name,
            or ``None`` for a node with no parameter a caller must set.
    """

    cycles_type: str
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    parameters: Callable[[bpy.types.Node], dict[str, object]] | None = None


def _texture_coordinate_parameters(node: bpy.types.Node) -> dict[str, object]:
    """The parameters of a Texture Coordinate node (shader.cpp:1084-1093, :1087-1091).

    ``from_dupli`` is Blender's ``from_instancer`` (bpy 5.2.2 has no ``custom1``). When the node
    names an object, ``use_transform`` is set and ``ob_tfm`` is the object's ``matrix_world`` as
    four rows of four floats, the form B6's ``TRANSFORM`` takes; Cycles reads its first three rows.

    Args:
        node: a ``ShaderNodeTexCoord``.

    Returns:
        ``{"from_dupli": bool}``, plus ``use_transform`` and ``ob_tfm`` when ``node.object`` is set.
    """
    parameters: dict[str, object] = {"from_dupli": bool(node.from_instancer)}
    if node.object is not None:
        parameters["use_transform"] = True
        parameters["ob_tfm"] = tuple(
            tuple(float(value) for value in row) for row in node.object.matrix_world
        )
    return parameters


def _value_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `value` member (unitless): the float Blender stores on the node's Value output.

    Args:
        node: a ``ShaderNodeValue``.

    Returns:
        ``{"value": float}``, read from the output socket default as Cycles' ``add_node`` does
        (``shader.cpp:432-436``).
    """
    return {"value": float(node.outputs["Value"].default_value)}


def _color_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `value` member as a float3: the RGB of the node's Color output, alpha dropped.

    Args:
        node: a ``ShaderNodeRGB``.

    Returns:
        ``{"value": (r, g, b)}``, read from the output socket default (``shader.cpp:421-425``).
    """
    return {"value": tuple(float(channel) for channel in node.outputs["Color"].default_value)[:3]}


def _math_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `math_type` (a NodeEnum name) and `use_clamp`.

    Args:
        node: a ``ShaderNodeMath``; its ``operation`` is Cycles' ``custom1``
            (``shader.cpp:538-542``).

    Returns:
        ``{"math_type": str, "use_clamp": bool}``.
    """
    return {"math_type": enum_name(node.operation), "use_clamp": bool(node.use_clamp)}


def _vector_math_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `math_type` (a NodeEnum name); Vector Math has no clamp.

    Args:
        node: a ``ShaderNodeVectorMath``; its ``operation`` is Cycles' ``custom1``
            (``shader.cpp:544-548``).

    Returns:
        ``{"math_type": str}``.
    """
    return {"math_type": enum_name(node.operation)}


# The number of samples of a colour ramp or curve table: RAMP_TABLE_SIZE + 1 (kernel/types.h:35,
# blender/util.h:139-140), at the positions i / (RAMP_SAMPLES - 1) of the table's range.
RAMP_SAMPLES: Final = 257


def _color_ramp_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `interpolate`, `ramp` and `ramp_alpha`: the ramp sampled at i / 256 (unitless).

    ``colorramp_to_array`` (blender/util.h:134-150) evaluates the ramp at ``i / size`` for
    ``size = RAMP_TABLE_SIZE``; ``interpolate`` is false only for CONSTANT (shader.cpp:418-419).

    Args:
        node: a ``ShaderNodeValToRGB``.

    Returns:
        ``{"interpolate": bool, "ramp": 257 RGB tuples, "ramp_alpha": 257 floats}``.
    """
    ramp = node.color_ramp
    samples = [ramp.evaluate(i / (RAMP_SAMPLES - 1)) for i in range(RAMP_SAMPLES)]
    return {
        "interpolate": ramp.interpolation != "CONSTANT",
        "ramp": tuple(tuple(float(channel) for channel in sample[:3]) for sample in samples),
        "ramp_alpha": tuple(float(sample[3]) for sample in samples),
    }


def _curve_range(mapping: bpy.types.CurveMapping) -> tuple[float, float]:
    """Cycles' ``min_x`` and ``max_x``: the smallest first and the largest last point x of all four
    curves (``curvemapping_minmax`` with four curves, blender/util.h:152-173, shader.cpp:375).

    Args:
        mapping: a ``CurveMapping`` of a ``ShaderNodeRGBCurve``.

    Returns:
        ``(min_x, max_x)``, unitless.
    """
    min_x = min(curve.points[0].location[0] for curve in mapping.curves)
    max_x = max(curve.points[-1].location[0] for curve in mapping.curves)
    return float(min_x), float(max_x)


def _rgb_curves_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `curves`, `min_x`, `max_x` and `extrapolate`: the curve sampled at 257 positions.

    ``curvemapping_color_to_array`` (blender/util.h:218-284) gives sample ``i`` as
    ``R(G(B(I(t))))`` per channel at ``t = min_x + i / 256 * (max_x - min_x)``; ``extrapolate`` is
    ``CUMA_EXTEND_EXTRAPOLATE`` (shader.cpp:379). ``update()`` rebuilds the curves' tables first,
    as the upstream call does (blender/util.h:242).

    Args:
        node: a ``ShaderNodeRGBCurve``.

    Returns:
        ``{"curves": 257 RGB tuples, "min_x": float, "max_x": float, "extrapolate": bool}``.
    """
    mapping = node.mapping
    mapping.update()
    min_x, max_x = _curve_range(mapping)
    positions = (min_x + i / (RAMP_SAMPLES - 1) * (max_x - min_x) for i in range(RAMP_SAMPLES))
    samples = [
        tuple(
            float(mapping.evaluate(mapping.curves[channel], mapping.evaluate(mapping.curves[3], t)))
            for channel in range(3)
        )
        for t in positions
    ]
    return {
        "curves": tuple(samples),
        "min_x": min_x,
        "max_x": max_x,
        "extrapolate": mapping.extend == "EXTRAPOLATED",
    }


# The Cycles NodeEnum names of Image Texture's `extension` whose RNA identifiers are not the
# lowercase of the name (ImageTextureNode.inc:26-31): `REPEAT` is `periodic`, `EXTEND` is `clamp`,
# `CLIP` is `black` and `MIRROR` is `mirror`. This table is private to this row (N10 rulings,
# ruling 5(b)); B8's ENUM_ALIASES is for the Math operations only.
_IMAGE_EXTENSION_NAMES: Final[Mapping[str, str]] = {
    "REPEAT": "periodic",
    "EXTEND": "clamp",
    "CLIP": "black",
    "MIRROR": "mirror",
}
# The four projections (ImageTextureNode.inc:33-38). The RNA identifiers are upper case, so each is
# written out here rather than lowercased, as the table of `extension` above is.
_IMAGE_PROJECTION_NAMES: Final[Mapping[str, str]] = {
    "FLAT": "flat",
    "BOX": "box",
    "SPHERE": "sphere",
    "TUBE": "tube",
}
# The `colorspace` and `alpha_type` of a node whose image is not set: Cycles' defaults
# (ImageTextureNode.inc:8 `u_colorspace_auto`, :11 `IMAGE_ALPHA_AUTO`).
_NO_IMAGE_COLORSPACE: Final = "auto"
_NO_IMAGE_ALPHA_TYPE: Final = "auto"


def _image_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `ImageTextureNode` members of ``NODE_SOCKET_API`` (scene/shader_nodes.h:128-137).

    ``filename`` is ``""``: Painterly's images are in memory, and a Blender image has no path it
    needs (a generated image has none, and a loaded one goes through ``add_image``'s pixels).
    ``colorspace`` is :func:`~sync.image.classify_colorspace` of the image's colour space and
    ``alpha_type`` is :func:`~sync.image.alpha_type_of` of its ``alpha_mode``, so both are the
    classes that ``add_image`` takes. ``animated`` is ``False``: a still image (``shader.cpp:915``).
    ``vector`` and ``tiles`` are not parameters (the ``Vector`` input is a linkable input, and
    UDIM is out of T6.8's scope).

    The ``image`` entry is the node's ``bpy.types.Image`` and no name of Cycles': :mod:`export`
    replaces it with the index of :func:`~sync.image.export_image` before the graph is added. It is
    absent when the node has no image, so the core then reports the empty handle.

    Args:
        node: a ``ShaderNodeTexImage``.

    Returns:
        ``{"filename", "colorspace", "alpha_type", "projection", "interpolation", "extension",
        "projection_blend", "animated"}``, plus ``"image"`` when the node has an image.
    """
    image = node.image
    parameters: dict[str, object] = {
        "filename": "",
        "colorspace": _NO_IMAGE_COLORSPACE
        if image is None
        else classify_colorspace(image.colorspace_settings.name),
        "alpha_type": _NO_IMAGE_ALPHA_TYPE if image is None else alpha_type_of(image),
        "projection": _IMAGE_PROJECTION_NAMES[node.projection],
        "interpolation": enum_name(node.interpolation),
        "extension": _IMAGE_EXTENSION_NAMES[node.extension],
        "projection_blend": float(node.projection_blend),
        "animated": False,
    }
    if image is not None:
        parameters["image"] = image
    return parameters


def _mapping_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `mapping_type`: Blender's `vector_type` RNA as a `NodeEnum` name (MappingNode.inc).

    Args:
        node: a ``ShaderNodeMapping``; ``vector_type`` is Cycles' ``Type`` enum
            (shader.cpp:568-571).

    Returns:
        ``{"mapping_type": str}``, one of ``point``, ``texture``, ``vector`` and ``normal``.
    """
    return {"mapping_type": enum_name(node.vector_type)}


def _float_curve_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `curve`, `min_x`, `max_x` and `extrapolate`: curve 0 sampled at 257 positions.

    ``curvemapping_float_to_array`` (blender/util.h:192-216) gives sample ``i`` as the curve at
    ``t = min_x + i / 256 * (max_x - min_x)``, where ``min_x`` and ``max_x`` are the first and last
    point x of the one curve (``curvemapping_minmax`` with one curve, shader.cpp:403-405);
    ``extrapolate`` is ``CUMA_EXTEND_EXTRAPOLATE`` (shader.cpp:406). ``update()`` rebuilds the
    curve's table first, as the upstream ``BKE_curvemapping_changed_all`` does.

    Args:
        node: a ``ShaderNodeFloatCurve``.

    Returns:
        ``{"curve": 257 floats, "min_x": float, "max_x": float, "extrapolate": bool}``, unitless.
    """
    mapping = node.mapping
    mapping.update()
    curve = mapping.curves[0]
    min_x = float(curve.points[0].location[0])
    max_x = float(curve.points[-1].location[0])
    positions = (min_x + i / (RAMP_SAMPLES - 1) * (max_x - min_x) for i in range(RAMP_SAMPLES))
    return {
        "curve": tuple(float(mapping.evaluate(curve, t)) for t in positions),
        "min_x": min_x,
        "max_x": max_x,
        "extrapolate": mapping.extend == "EXTRAPOLATED",
    }


def _mix_legacy_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `mix_type` and `use_clamp` of Mix (Legacy) (MixNode.inc:5-27, shader.cpp:461-466).

    ``blend_type`` is Blender's ``custom1``; each of its 19 bpy 5.2.2 identifiers lowercases onto
    MixNode's ``NodeEnum`` name (``SOFT_LIGHT`` -> ``soft_light``), so :func:`enum_name` maps it
    (batch 21's test pins both sides). ``use_clamp`` is ``custom2 & SHD_MIXRGB_CLAMP``.

    Args:
        node: a ``ShaderNodeMixRGB``.

    Returns:
        ``{"mix_type": str, "use_clamp": bool}``.
    """
    return {"mix_type": enum_name(node.blend_type), "use_clamp": bool(node.use_clamp)}


def _normal_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `direction` (NormalNode.inc:5): the vector Blender stores on the `Normal` output.

    Args:
        node: a ``ShaderNodeNormal``; Cycles reads the output socket's default
            (``get_node_output_vector``, shader.cpp:563-567). The kernel normalizes it
            (kernel/svm/normal.h:18).

    Returns:
        ``{"direction": (x, y, z)}``.
    """
    return {"direction": tuple(float(value) for value in node.outputs["Normal"].default_value)}


def _radial_tiling_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `use_normalize` (RadialTilingNode.inc:5), Blender's `normalize` (shader.cpp:1147).

    Args:
        node: a ``ShaderNodeRadialTiling``.

    Returns:
        ``{"use_normalize": bool}``.
    """
    return {"use_normalize": bool(node.normalize)}


# The Cycles NodeEnum names of the Gabor Texture's `type` (GaborTextureNode.inc:7-10). RNA's `2D`
# and `3D` are Cycles' names too, but `enum_name` would lowercase them, so both are listed here.
# Private to this row.
_GABOR_TYPE_NAMES: Final[Mapping[str, str]] = {"2D": "2D", "3D": "3D"}


def _gabor_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `type` of the Gabor Texture (GaborTextureNode.inc:7-10, shader.cpp:1077-1083).

    The TEXTURE_MAPPING_DEFINE members are the identity mapping, which this export does not read,
    as batch 13's texture rows do not.

    Args:
        node: a ``ShaderNodeTexGabor``; its ``gabor_type`` is Cycles' ``type``.

    Returns:
        ``{"type": str}``.
    """
    return {"type": _GABOR_TYPE_NAMES[node.gabor_type]}


# The 31 linkable inputs of PrincipledBsdfNode.inc:21-60, in file order: the file's 32 SOCKET_IN_
# lines less the internal SurfaceMixWeight (:62).
PRINCIPLED_INPUTS: Final[tuple[str, ...]] = (
    "Base Color",
    "Metallic",
    "Roughness",
    "IOR",
    "Alpha",
    "Thin Wall",
    "Normal",
    "Diffuse Roughness",
    "Subsurface Weight",
    "Subsurface Scale",
    "Subsurface Radius",
    "Subsurface IOR",
    "Subsurface Anisotropy",
    "Specular IOR Level",
    "Specular Tint",
    "Anisotropic",
    "Anisotropic Rotation",
    "Tangent",
    "Transmission Weight",
    "Sheen Weight",
    "Sheen Roughness",
    "Sheen Tint",
    "Coat Weight",
    "Coat Roughness",
    "Coat IOR",
    "Coat Tint",
    "Coat Normal",
    "Emission Color",
    "Emission Strength",
    "Thin Film Thickness",
    "Thin Film IOR",
)


def _principled_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `distribution` and `subsurface_method` (PrincipledBsdfNode.inc:6-19), by NodeEnum.

    Args:
        node: a ``ShaderNodeBsdfPrincipled``.

    Returns:
        ``{"distribution": str, "subsurface_method": str}``.
    """
    return {
        "distribution": enum_name(node.distribution),
        "subsurface_method": enum_name(node.subsurface_method),
    }


def _distribution_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `distribution` (the Glossy, Glass and Refraction definitions), by NodeEnum name.

    Args:
        node: a ``ShaderNodeBsdfAnisotropic``, ``ShaderNodeBsdfGlass`` or
            ``ShaderNodeBsdfRefraction``.

    Returns:
        ``{"distribution": str}``.
    """
    return {"distribution": enum_name(node.distribution)}


# One row per Blender node type, transcribed from the vendored definition named in its comment
# (third_party/cycles/fragments/scene/shader_nodes_cpp/node_define/). A batch card adds its rows.
NODE_TABLE: Final[Mapping[str, NodeRow]] = {
    # OutputNode.inc:3-8. Both Blender output nodes are Cycles' one graph output.
    "ShaderNodeOutputMaterial": NodeRow(
        CYCLES_OUTPUT, ("Surface", "Volume", "Displacement", "Normal")
    ),
    "ShaderNodeOutputWorld": NodeRow(
        CYCLES_OUTPUT, ("Surface", "Volume", "Displacement", "Normal")
    ),
    # EmissionNode.inc:3-10. Its two SVM_INTERNAL mix weights are set by the compiler, not a caller.
    "ShaderNodeEmission": NodeRow("emission", ("Color", "Strength"), ("Emission",)),
    # TextureCoordinateNode.inc:3-15. The node has no linkable input; its three SOCKET_* members
    # are parameters.
    "ShaderNodeTexCoord": NodeRow(
        "texture_coordinate",
        (),
        ("Generated", "Normal", "UV", "Object", "Camera", "Window", "Reflection"),
        _texture_coordinate_parameters,
    ),
    # ValueNode.inc:3-6. `value` is a parameter (SOCKET_FLOAT), not a linkable input: Blender has no
    # input socket for it, and Cycles reads it from the node's output socket default
    # (blender/shader.cpp:185-192, :432-436).
    "ShaderNodeValue": NodeRow("value", (), ("Value",), _value_parameters),
    # ColorNode.inc:3-6. The same shape for the colour: SOCKET_COLOR `value`, output `Color`
    # (shader.cpp:177-185, :421-425).
    "ShaderNodeRGB": NodeRow("color", (), ("Color",), _color_parameters),
    # MathNode.inc:3-55. `math_type` is the `Type` enum and `use_clamp` the `Use Clamp` boolean; the
    # three inputs are floats and the one output a float.
    "ShaderNodeMath": NodeRow("math", ("Value1", "Value2", "Value3"), ("Value",), _math_parameters),
    # VectorMathNode.inc:3-49. No clamp: Cycles' definition has no such member (step 1's probe).
    "ShaderNodeVectorMath": NodeRow(
        "vector_math",
        ("Vector1", "Vector2", "Vector3", "Scale"),
        ("Value", "Vector"),
        _vector_math_parameters,
    ),
    # RGBRampNode.inc:3-12. `Ramp` and `Ramp Alpha` are COLOR_ARRAY and FLOAT_ARRAY parameters and
    # `Interpolate` a boolean one; Blender's Color Ramp has one linkable input, `Fac`, and two
    # outputs. A Color Ramp without its table emits no SVM node
    # (RGBRampNode.compile-SVMCompiler.inc).
    "ShaderNodeValToRGB": NodeRow("rgb_ramp", ("Fac",), ("Color", "Alpha"), _color_ramp_parameters),
    # RGBCurvesNode.inc:3-13. `Curves` is a COLOR_ARRAY parameter; `Min X`, `Max X` and
    # `Extrapolate` are scalars. `Fac` and `Color` are the two linkable inputs. CurvesNode declares
    # the six socket accessors (scene/shader_nodes.h:1618-1623) and RGBCurvesNode's NODE_DEFINE
    # registers them (scene/shader_nodes.cpp:7352-7367), so this row is the node's whole surface.
    "ShaderNodeRGBCurve": NodeRow(
        "rgb_curves", ("Fac", "Color"), ("Color",), _rgb_curves_parameters
    ),
    # MappingNode.inc:3-17. `Type` is the `NodeEnum` of :5-10 (the parameter `mapping_type`); the
    # four inputs are POINT sockets, so B6's POINT form carries them, and the output is a POINT too.
    "ShaderNodeMapping": NodeRow(
        "mapping",
        ("Vector", "Location", "Rotation", "Scale"),
        ("Vector",),
        _mapping_parameters,
    ),
    # ImageTextureNode.inc:3-60. One linkable input, `Vector`, and two outputs, `Color` and `Alpha`.
    # Every other member is a NODE_SOCKET_API parameter, not a socket
    # (scene/shader_nodes.h:128-137). Blender's node has the same one input (N10 step 1's probe).
    "ShaderNodeTexImage": NodeRow(
        "image_texture", ("Vector",), ("Color", "Alpha"), _image_texture_parameters
    ),
    # PrincipledBsdfNode.inc:3-64. 31 linkable inputs (32 Blender sockets, one of them `Weight`,
    # which Cycles has no socket for; the file's 32nd SOCKET_IN_ is the internal SurfaceMixWeight,
    # :62). `distribution` and `subsurface_method` are parameters (:6-19); `Thin Wall` is an INT
    # (:27) that B8's export carries as 0 or 1 from Blender's BOOLEAN socket.
    "ShaderNodeBsdfPrincipled": NodeRow(
        "principled_bsdf", PRINCIPLED_INPUTS, ("BSDF",), _principled_parameters
    ),
    # DiffuseBsdfNode.inc:3-10. `Color`, `Normal`, `Roughness`; SurfaceMixWeight is SVM_INTERNAL.
    "ShaderNodeBsdfDiffuse": NodeRow("diffuse_bsdf", ("Color", "Normal", "Roughness"), ("BSDF",)),
    # GlossyBsdfNode.inc:3-22. The Blender idname is ShaderNodeBsdfAnisotropic (batch 11's step 1
    # probe: ShaderNodeBsdfGlossy's bl_idname is ShaderNodeBsdfAnisotropic); the row is keyed by it.
    "ShaderNodeBsdfAnisotropic": NodeRow(
        "glossy_bsdf",
        ("Color", "Normal", "Tangent", "Roughness", "Anisotropy", "Rotation"),
        ("BSDF",),
        _distribution_parameters,
    ),
    # GlassBsdfNode.inc:3-21.
    "ShaderNodeBsdfGlass": NodeRow(
        "glass_bsdf",
        ("Color", "Normal", "Roughness", "IOR", "Thin Film Thickness", "Thin Film IOR"),
        ("BSDF",),
        _distribution_parameters,
    ),
    # RefractionBsdfNode.inc:3-18.
    "ShaderNodeBsdfRefraction": NodeRow(
        "refraction_bsdf",
        ("Color", "Normal", "Roughness", "IOR"),
        ("BSDF",),
        _distribution_parameters,
    ),
    # TransparentBsdfNode.inc:3-8.
    "ShaderNodeBsdfTransparent": NodeRow("transparent_bsdf", ("Color",), ("BSDF",)),
    # MixClosureNode.inc:3-9. `Fac` is the only non-closure input; `Closure1` and `Closure2` are the
    # two closure sockets, which Blender's `Shader` and `Shader_001` reach through the input ladder
    # (Shader -> Closure -> Closure1, Shader_001 -> Closure_001 -> Closure2). No parameter: `fac` is
    # a socket (MixClosureNode.inc:5), not a member of the node's type alone.
    "ShaderNodeMixShader": NodeRow("mix_closure", ("Fac", "Closure1", "Closure2"), ("Closure",)),
    # AddClosureNode.inc:3-7. No `Fac`: an add has no factor, and its two closures carry the same
    # names as a mix's.
    "ShaderNodeAddShader": NodeRow("add_closure", ("Closure1", "Closure2"), ("Closure",)),
    # BackgroundNode.inc:3-9. `SurfaceMixWeight` is SVM_INTERNAL (:7) and Blender's own `Weight`
    # input is unavailable (N12 step 1's probe), so the row names neither; the output is
    # `Background`.
    "ShaderNodeBackground": NodeRow("background_shader", ("Color", "Strength"), ("Background",)),
    # FloatCurveNode.inc:1-16. `Curve` is a FLOAT_ARRAY parameter; `Min X`, `Max X`, `Extrapolate`
    # scalars; `Factor` and `Value` are the linkable inputs and `Value` the output.
    "ShaderNodeFloatCurve": NodeRow(
        "float_curve", ("Factor", "Value"), ("Value",), _float_curve_parameters
    ),
    # MixNode.inc:1-36 (Blender's Mix (Legacy), shader.cpp:461-466). `Type` and `Use Clamp` are
    # parameters; `Fac`, `Color1` and `Color2` the inputs.
    "ShaderNodeMixRGB": NodeRow(
        "mix", ("Fac", "Color1", "Color2"), ("Color",), _mix_legacy_parameters
    ),
    # NormalNode.inc:1-13. `direction` is a parameter (SOCKET_VECTOR) that Blender keeps on the
    # `Normal` output; `Normal` is also the one input, and `Dot` the second output.
    "ShaderNodeNormal": NodeRow("normal", ("Normal",), ("Normal", "Dot"), _normal_parameters),
    # RadialTilingNode.inc:1-16. `Normalize` is a parameter; three inputs, four outputs.
    "ShaderNodeRadialTiling": NodeRow(
        "radial_tiling",
        ("Vector", "Sides", "Roundness"),
        ("Segment Coordinates", "Segment ID", "Segment Width", "Segment Rotation"),
        _radial_tiling_parameters,
    ),
    # LightFalloffNode.inc:1-13. No parameter; reads sd->ray_length (kernel/svm/light_path.h).
    "ShaderNodeLightFalloff": NodeRow(
        "light_falloff", ("Strength", "Smooth"), ("Quadratic", "Linear", "Constant")
    ),
    # GaborTextureNode.inc:1-24. `Type` is a parameter; Vector is LINK_TEXTURE_GENERATED.
    "ShaderNodeTexGabor": NodeRow(
        "gabor_texture",
        ("Vector", "Scale", "Frequency", "Anisotropy", "Orientation 2D", "Orientation 3D"),
        ("Value", "Phase", "Intensity"),
        _gabor_texture_parameters,
    ),
    # HairInfoNode.inc:1-13 (Blender's Curves Info). Outputs only; each is constant on a mesh.
    "ShaderNodeHairInfo": NodeRow(
        "hair_info",
        (),
        ("Is Strand", "Intercept", "Length", "Thickness", "Tangent Normal", "Random"),
    ),
    # PointInfoNode.inc:1-10. Outputs only; each is constant on a mesh.
    "ShaderNodePointInfo": NodeRow("point_info", (), ("Position", "Radius", "Random")),
    # VolumeInfoNode.inc:1-11. Outputs only; VolumeInfoNode::expand relinks each to an
    # AttributeNode, which finds nothing on a mesh surface.
    "ShaderNodeVolumeInfo": NodeRow(
        "volume_info", (), ("Color", "Density", "Flame", "Temperature")
    ),
}


def _row(idname: str) -> NodeRow:
    """The row of an idname, or :class:`PainterlyUnknownNode` when it has none."""
    row = NODE_TABLE.get(idname)
    if row is None:
        raise PainterlyUnknownNode(idname, idname)
    return row


def cycles_type(idname: str) -> str:
    """The Cycles type name of a Blender node type.

    Args:
        idname: a ``bpy.types.Node.bl_idname``.

    Returns:
        ``NODE_TABLE[idname].cycles_type``.

    Raises:
        PainterlyUnknownNode: the idname has no row.
    """
    return _row(idname).cycles_type


def _input_stages(idname: str, identifier: str) -> list[str]:
    """The names a Cycles input lookup tries, each made from the previous one (shader.cpp:1212)."""
    names = [identifier]
    name = identifier
    if name.startswith(CLOSURE_PREFIX):
        name = CLOSURE_NAME + name[len(CLOSURE_PREFIX) :]
        names.append(name)
    if idname == MIX_IDNAME and name in MIX_INPUT_RENAMES:
        name = MIX_INPUT_RENAMES[name]
        names.append(name)
    numbered = False
    for suffix, replacement in NUMBERING:
        if suffix in name:
            name = name.replace(suffix, replacement)
            numbered = True
    if numbered:
        names.append(name)
    else:
        name = name + FIRST_COPY_SUFFIX
        names.append(name)
    return names


def input_candidates(idname: str, identifier: str) -> tuple[str, ...]:
    """The names Cycles tries for an input socket, in order (shader.cpp:1212-1281).

    The identifier; then ``Shader…`` → ``Closure…``; then, for ``ShaderNodeMix`` only, the
    Factor and A/B renames; then ``_001``/``.001`` → ``2`` and ``_002``/``.002`` → ``3``, else
    the name with ``1`` appended. Each stage works on the previous stage's name, and a name
    produced twice is listed once.

    Args:
        idname: the node's ``bl_idname``.
        identifier: the socket's ``bpy.types.NodeSocket.identifier``.

    Returns:
        The candidate names, first to last, without repeats.
    """
    return tuple(dict.fromkeys(_input_stages(idname, identifier)))


def output_candidates(idname: str, identifier: str) -> tuple[str, ...]:
    """The names Cycles tries for an output socket, in order (shader.cpp:1283-1323).

    The identifier; ``Shader…`` → ``Closure…``; for ``ShaderNodeMix`` the ``Result_*`` → ``Result``
    rename; for ``FunctionNodeInputVector`` ``Vector`` → ``Color``. There is no numbering step.

    Args:
        idname: the node's ``bl_idname``.
        identifier: the socket's ``bpy.types.NodeSocket.identifier``.

    Returns:
        The candidate names, first to last, without repeats.
    """
    names = [identifier]
    if identifier.startswith(CLOSURE_PREFIX):
        names.append(CLOSURE_NAME + identifier[len(CLOSURE_PREFIX) :])
    if idname == MIX_IDNAME and identifier in MIX_OUTPUT_RENAMES:
        names.append(MIX_OUTPUT_RENAMES[identifier])
    if idname == FUNCTION_VECTOR_IDNAME and identifier == FUNCTION_VECTOR_OUTPUT:
        names.append(FUNCTION_VECTOR_OUTPUT_RENAME)
    return tuple(dict.fromkeys(names))


def _first_named(candidates: tuple[str, ...], names: tuple[str, ...]) -> str | None:
    """The first candidate that ``names`` contains, or ``None`` when none does."""
    return next((candidate for candidate in candidates if candidate in names), None)


def socket_name(idname: str, identifier: str, side: Literal["in", "out"]) -> str | None:
    """The Cycles UI name of a socket of a node, or ``None`` when the row names none.

    Args:
        idname: the node's ``bl_idname``.
        identifier: the socket's ``bpy.types.NodeSocket.identifier``.
        side: ``"in"`` for an input, ``"out"`` for an output.

    Returns:
        The first candidate of the matching ladder that the row names, or ``None``. A ``None`` is a
        dropped link or a dropped default, not an error.

    Raises:
        PainterlyUnknownNode: the idname has no row.
    """
    row = _row(idname)
    if side == "in":
        return _first_named(input_candidates(idname, identifier), row.inputs)
    return _first_named(output_candidates(idname, identifier), row.outputs)


def enum_name(identifier: str) -> str:
    """The Cycles ``NodeEnum`` name of a Math or Vector Math RNA identifier (rule 3).

    Args:
        identifier: a ``operation`` enum identifier of bpy, e.g. ``"ADD"``.

    Returns:
        The alias of :data:`ENUM_ALIASES`, or the identifier lowercased.
    """
    return ENUM_ALIASES.get(identifier, identifier.lower())
