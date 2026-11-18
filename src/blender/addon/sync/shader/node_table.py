# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The node table: Blender's ``bl_idname`` → Cycles' type name and socket names (B8, BRIEF.md:223).

Rule 1: :data:`NODE_TABLE` maps a Blender node's ``bl_idname`` to a :class:`NodeRow`, which holds
the Cycles type name (``NodeType::add``'s first argument, e.g. ``"emission"``, which is a Cycles
type name and not a Blender idname: BRIEF.md:52-55), the Cycles UI names of the node's linkable
inputs and outputs, and the getter that reads the node's parameters from Blender's RNA. Each row is
transcribed from the vendored node definition named beside it. The table holds B8's four rows, batch
1's four (N1: Value, RGB, Math and Vector Math), batch 5's two (N5: Color Ramp and RGB Curves),
batch 6's one (N6: Mapping; Texture Coordinate is B8's row), batch 10's one (N10: Image Texture),
batch 11's six (N11: the Principled, Diffuse, Glossy, Glass, Refraction and Transparent BSDFs;
Emission is B8's row), batch 12's three (N12: Mix Shader, Add Shader and Background), batch 13's
three (V1X-N13: Noise, White Noise and Voronoi), batch 14's five (N14: Gradient, Checker, Brick,
Magic and Wave), batch 15's two (N15: Geometry and Environment Texture), batch 16's nine (N16:
Clamp, Invert, Gamma, Bright/Contrast, Hue/Saturation, Separate and Combine Color, Separate and
Combine XYZ), batch 17's four (V1X-N17: RGB to BW, Vector Rotate, Wavelength and Blackbody) and
batch 20's two (V1X-N20: Attribute and UV Map), V1X-ATTRS's Vertex Color, batch 18's four (V1X-N18:
Fresnel, Layer Weight, Object Info and Camera Data) and batch 19's four (V1X-N19: Bump, Normal Map,
Tangent and Displacement), batch 16b's three (N16b: Mix, Map Range and the legacy Mix RGB) and
batch 21's nine (V1X-N21: Float Curve, Mix (Legacy; N16b's row), Normal, Radial Tiling, Light
Falloff, Gabor Texture, Curves Info, Point Info, Volume Info) and the Vector Curves row
(V1X-VECCURVES, N21's deviation 1), V1X-N27's and V1X-NODES batch 28's Sky Texture (all four of
its types, with the single and multiple scattering tests of batch 28), batch 23's Metallic BSDF
(V1X-N23), batch 25's two (V1X-N25: Wireframe and Particle Info), and batch 31's Raycast (V1X-NODES
batch 31; its sample attribute outputs are not synced and warn, export.py), and batch 32's
Scene Time (V1X-NODES batch 32; a geometry node, not a ShaderNode, see its row). The three
shaped-closure BSDFs (V1X-SHEENTOON: Sheen, Toon and Translucent) are rows too; their types are in
the cycles-sampled set (SPEC §4). A node outside them has no row and :func:`export_graph`
reports it. A Geometry output that Painterly's ShaderData does not provide has
a row like any other, and :data:`UNPROVIDED_OUTPUTS` names it: its links are dropped. Mix and Map
Range are rows of the N16b batch: their Cycles class depends on the node's settings
(shader.cpp:467-493, :518-532), so ``cycles_class`` picks it and :mod:`export` uses it in place of
``cycles_type`` (N16b).

Rule 2: :func:`input_candidates` and :func:`output_candidates` are Cycles' socket-name ladders
(``intern/cycles/blender/shader.cpp:1212-1281`` and ``:1283-1323``). :func:`socket_name` returns the
first candidate that the row names.

Rule 3: :func:`enum_name` turns an RNA enum identifier (a Math or Vector Math ``operation``, a
BSDF's ``distribution``, Principled's ``subsurface_method``, a Clamp ``clamp_type``, a Separate or
Combine Color ``mode``, a Mix ``blend_type`` or a Map Range ``interpolation_type``) into Cycles'
``NodeEnum`` name: the lowercase of the identifier, except the four entries of :data:`ENUM_ALIASES`.
Every BSDF identifier of bpy 5.2.2 lowercases onto its Cycles name, so the BSDF rows need no alias
(batch 11's test pins it); batch 16's and 16b's enums do too.

No value here is a tunable: every entry is a Cycles or Blender definition. Nothing is exported by
this module; :mod:`export` uses it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Literal, NamedTuple

import bpy
import numpy as np

from ..ies import ies_bytes_of
from ..image import alpha_type_of, classify_colorspace, frame_file_of, is_image_animated

# The EEVEE-only nodes that Cycles does not sync: ``node == nullptr`` in ``add_nodes_inlined``
# (intern/cycles/blender/shader.cpp:1449-1452), so their output links are dropped and no node is
# exported (D7, V1X-HOLDOUT). Each maps its Blender idname to its warning, which :mod:`export` gives
# once per node. A consumer of such a link keeps its socket default (export.py).
EEVEE_ONLY_NODES: Final[Mapping[str, str]] = {
    "ShaderNodeEeveeSpecular": (
        "EEVEE-only: Cycles does not sync it; its links are dropped (the surface it feeds is black)"
    ),
    "ShaderNodeShaderToRGB": (
        "EEVEE-only: Cycles does not sync it; its links are dropped "
        "(the consumer's default is used)"
    ),
}

# The nodes Cycles 5.2.2 does not sync for a material (NODES-batch-22, V1X-NODES-22): no branch of
# ``add_node`` creates them, so ``node == nullptr`` in ``add_nodes_inlined`` (shader.cpp:1449-1452).
# Like EEVEE_ONLY_NODES, each is absent from the export, its links are dropped, a consumer keeps its
# socket default, and each warns once (export.py). Script's branch (shader.cpp:878-893) builds an
# OSL node only under WITH_OSL and use_osl(); the SVM has no OSL. AOV Output has a branch
# (shader.cpp:1180-1185), but Painterly writes no AOV pass, so the surface is unaffected.
CYCLES_DROPPED_NODES: Final[Mapping[str, str]] = {
    "ShaderNodeScript": (
        "not in Cycles' SVM: Cycles builds a Script node only with OSL, which Painterly does not "
        "have; its links are dropped (the consumer's default is used)"
    ),
    "ShaderNodeSqueeze": (
        "not in Cycles' SVM: Cycles has no node for it; its links are dropped "
        "(the consumer's default is used)"
    ),
    "ShaderNodeOutputLineStyle": (
        "not in Cycles' SVM: a Freestyle node that Cycles does not sync; its links are dropped"
    ),
    "ShaderNodeUVAlongStroke": (
        "not in Cycles' SVM: a Freestyle node that Cycles does not sync; its links are dropped "
        "(the consumer's default is used)"
    ),
    "ShaderNodeOutputLight": (
        "not in Cycles' SVM: only a light's tree reads a Light Output, so a material's tree drops "
        "it; its links are dropped (the consumer's default is used)"
    ),
    "ShaderNodeOutputAOV": (
        "an AOV Output: its AOV pass is not written; the surface is unaffected"
    ),
}

# Every node a material's export drops without a row: the EEVEE-only and the Cycles-dropped nodes.
DROPPED_NODES: Final[Mapping[str, str]] = {**EEVEE_ONLY_NODES, **CYCLES_DROPPED_NODES}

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


class CyclesClass(NamedTuple):
    """The Cycles class a node's settings pick (N16b), as a row's ``cycles_class`` returns it.

    Attributes:
        cycles_type: ``NodeType::add``'s name of the picked class, e.g. ``"mix_color"``.
        internal_defaults: values of linkable Cycles inputs that Blender keeps as node properties,
            not sockets, by Cycles UI name; :mod:`export` appends them to the node's defaults.
            Only Map Range's ``Clamp`` (a ``SOCKET_IN_BOOLEAN``, MapRangeNode.inc) is one: B6
            refuses a linkable input as a parameter (python.cpp:1007-1010).
    """

    cycles_type: str
    internal_defaults: Mapping[str, object]


@dataclass(frozen=True)
class NodeRow:
    """One row of the table: a Cycles node type and its socket names.

    Attributes:
        cycles_type: ``NodeType::add``'s name, e.g. ``"emission"``.
        inputs: the Cycles UI names of the linkable inputs, in Cycles' order.
        outputs: the Cycles UI names of the outputs, in Cycles' order.
        parameters: reads the node's parameters from Blender's RNA, keyed by Cycles member name,
            or ``None`` for a node with no parameter a caller must set.
        hidden_inputs: reads the values of the Cycles linkable inputs that Blender's node has no
            socket for, keyed by Cycles UI name, or ``None`` when there are none. Cycles' Blender
            sync sets such an input from the node's RNA (UV Map's ``from dupli``,
            ``shader.cpp:1161``), and B6 takes a linkable input only among the defaults
            (``src/blender/python.cpp:1015-1018``), so :mod:`export` merges these into them.
        cycles_class: for a node whose Cycles class depends on its settings, reads that class
            from Blender's RNA; ``None`` (every other row) exports ``cycles_type``. The row's
            ``inputs`` and ``outputs`` are then the union of the classes' sockets: only available
            sockets are exported (export.py, flatten.py), and each class has its own.
    """

    cycles_type: str
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    parameters: Callable[[bpy.types.Node], dict[str, object]] | None = None
    hidden_inputs: Callable[[bpy.types.Node], dict[str, object]] | None = None
    cycles_class: Callable[[bpy.types.Node], CyclesClass] | None = None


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


def _curve_range(mapping: bpy.types.CurveMapping, count: int = 4) -> tuple[float, float]:
    """Cycles' ``min_x`` and ``max_x``: the smallest first and the largest last point x of the
    first ``count`` curves (``curvemapping_minmax``, blender/util.h:152-173). An RGB Curves node
    has four (shader.cpp:375), a Vector Curves node three (shader.cpp:387).

    Args:
        mapping: a ``CurveMapping`` of a ``ShaderNodeRGBCurve`` or ``ShaderNodeVectorCurve``.
        count: how many curves, from curve 0, the range covers.

    Returns:
        ``(min_x, max_x)``, unitless.
    """
    min_x = min(curve.points[0].location[0] for curve in mapping.curves[:count])
    max_x = max(curve.points[-1].location[0] for curve in mapping.curves[:count])
    return float(min_x), float(max_x)


# The index of the combined curve in a CurveMapping's ``curves``: R, G and B are 0, 1 and 2, and the
# fourth, ``cm[3]``, is the combined curve I that the R, G and B curves follow (blender/util.h:255).
COMBINED_CURVE: Final = 3
# The number of curves of a Vector Curves node (shader.cpp:387: X, Y and Z, no combined curve).
VECTOR_CURVES: Final = 3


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
            float(
                mapping.evaluate(
                    mapping.curves[channel], mapping.evaluate(mapping.curves[COMBINED_CURVE], t)
                )
            )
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


def _vector_curves_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `curves`, `min_x`, `max_x` and `extrapolate`: curves 0-2 sampled at 257 positions.

    ``curvemapping_color_to_array`` with ``rgb_curve = false`` (blender/util.h:218-284, called by
    shader.cpp:383-386) gives sample ``i`` as ``(X(t), Y(t), Z(t))`` at
    ``t = min_x + i / 256 * (max_x - min_x)``, each curve evaluated on its own: the combined curve
    is skipped. ``min_x`` and ``max_x`` are the smallest first and the largest last point x of
    curves 0-2 only (``curvemapping_minmax`` with three curves, shader.cpp:387).
    ``extrapolate`` is ``CUMA_EXTEND_EXTRAPOLATE`` (shader.cpp:391). ``update()`` rebuilds the
    curves' tables first, as the upstream call does (blender/util.h:242).

    Args:
        node: a ``ShaderNodeVectorCurve``.

    Returns:
        ``{"curves": 257 RGB-shaped tuples, "min_x": float, "max_x": float, "extrapolate": bool}``.
        The three channels are the X, Y and Z curves, as Cycles' ``packed_float3`` holds them.
    """
    mapping = node.mapping
    mapping.update()
    min_x, max_x = _curve_range(mapping, VECTOR_CURVES)
    positions = (min_x + i / (RAMP_SAMPLES - 1) * (max_x - min_x) for i in range(RAMP_SAMPLES))
    samples = [
        tuple(float(mapping.evaluate(mapping.curves[channel], t)) for channel in range(3))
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


def _image_colour_parameters(image: bpy.types.Image | None) -> dict[str, object]:
    """``colorspace`` and ``alpha_type`` of an image slot's image: the classes ``add_image`` takes.

    Shared by Image Texture and Environment Texture (both read the same image members, N15 step 3).

    Args:
        image: the slot's ``bpy.types.Image``, or ``None`` when the node has none.

    Returns:
        ``{"colorspace": str, "alpha_type": str}``: :func:`~sync.image.classify_colorspace` of the
        colour space and :func:`~sync.image.alpha_type_of` of the alpha mode, or Cycles' defaults
        (``ImageTextureNode.inc:8`` and ``:11``) when the image is ``None``.
    """
    if image is None:
        return {"colorspace": _NO_IMAGE_COLORSPACE, "alpha_type": _NO_IMAGE_ALPHA_TYPE}
    # A data image is "data" without the configuration, as :func:`~sync.image.image_class` says.
    colorspace = image.colorspace_settings
    return {
        "colorspace": "data" if colorspace.is_data else classify_colorspace(colorspace.name),
        "alpha_type": alpha_type_of(image),
    }


def _image_animation_parameters(
    image: bpy.types.Image | None, image_user: bpy.types.ImageUser
) -> dict[str, object]:
    """``animated`` and the frame file of a sampling node's image, as Cycles reads them (N10b).

    ``animated`` is :func:`~sync.image.is_image_animated` (``shader.cpp:296-302``: a movie or a
    sequence with ``use_auto_refresh``). An animated sequence also gives ``image_frame_file``, the
    file of the frame the node's image user holds (:func:`~sync.image.frame_file_of`,
    ``shader.cpp:966``). Blender computes that frame on the evaluated node tree only for an image
    user with ``use_auto_refresh`` (measured on 5.2.2: ``frame_current`` stays 0 otherwise), so a
    sequence that does not refresh keeps its current pixels, as before N10b. A movie has no file
    and no key: its pixels are the image's own (``shader.cpp:928-930``).

    Args:
        image: the node's image, or ``None``.
        image_user: the node's ``image_user``.

    Returns:
        ``{"animated": bool}``, plus ``"image_frame_file": str`` when the image is a sequence.
    """
    if image is None:
        return {"animated": False}
    animated = is_image_animated(image, image_user)
    parameters: dict[str, object] = {"animated": animated}
    frame = frame_file_of(image, image_user) if animated else None
    if frame is not None:
        parameters["image_frame_file"] = frame
    return parameters


def _image_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `ImageTextureNode` members of ``NODE_SOCKET_API`` (scene/shader_nodes.h:128-137).

    ``filename`` is ``""``: Painterly's images are in memory, and a Blender image has no path it
    needs (a generated image has none, and a loaded one goes through ``add_image``'s pixels).
    ``colorspace`` is :func:`~sync.image.classify_colorspace` of the image's colour space and
    ``alpha_type`` is :func:`~sync.image.alpha_type_of` of its ``alpha_mode``, so both are the
    classes that ``add_image`` takes. ``animated`` and the frame file are Cycles' (``shader.cpp:
    914``, ``:938``, ``:966``): see :func:`_image_animation_parameters`.
    ``vector`` and ``tiles`` are not parameters (the ``Vector`` input is a linkable input, and
    UDIM is out of T6.8's scope).

    The ``image`` entry is the node's ``bpy.types.Image`` and no name of Cycles': :mod:`export`
    replaces it with the index of :func:`~sync.image.export_image` before the graph is added. It is
    absent when the node has no image, so the core then reports the empty handle.

    Args:
        node: a ``ShaderNodeTexImage``.

    Returns:
        ``{"filename", "colorspace", "alpha_type", "projection", "interpolation", "extension",
        "projection_blend", "animated"}``, plus ``"image"`` when the node has an image, and
        ``"image_frame_file"`` when its animated image is a sequence (see
        :func:`_image_animation_parameters`).
    """
    image = node.image
    parameters: dict[str, object] = {
        "filename": "",
        **_image_colour_parameters(image),
        "projection": _IMAGE_PROJECTION_NAMES[node.projection],
        "interpolation": enum_name(node.interpolation),
        "extension": _IMAGE_EXTENSION_NAMES[node.extension],
        "projection_blend": float(node.projection_blend),
        **_image_animation_parameters(image, node.image_user),
    }
    if image is not None:
        parameters["image"] = image
    return parameters


def _environment_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `EnvironmentTextureNode` members (EnvironmentTextureNode.inc:3-27), N15.

    The image members are those of Image Texture (:func:`_image_colour_parameters`), read the same
    way. ``projection`` is the node's ``equirectangular`` or ``mirror_ball`` (:func:`enum_name` of
    Blender's ``EQUIRECTANGULAR`` and ``MIRROR_BALL``). ``animated`` and the frame file are
    Cycles' (``shader.cpp:972-1009``), as for Image Texture. Blender has no ``extension`` or
    ``projection_blend`` for this node,
    and the core's sampling extension is fixed by Cycles' ``image_params`` (see
    :data:`~sync.shader.export.NO_EXTENSION_MEMBER`). ``texture_mapping`` is not read, as for Image
    Texture (N10): Cycles reads it (``shader.cpp:972``), so a mapped environment is not exported
    faithfully.

    Args:
        node: a ``ShaderNodeTexEnvironment``.

    Returns:
        ``{"filename", "colorspace", "alpha_type", "projection", "interpolation", "animated"}``,
        plus ``"image"`` when the node has an image, and ``"image_frame_file"`` for a sequence.
    """
    image = node.image
    parameters: dict[str, object] = {
        "filename": "",
        **_image_colour_parameters(image),
        "projection": enum_name(node.projection),
        "interpolation": enum_name(node.interpolation),
        **_image_animation_parameters(image, node.image_user),
    }
    if image is not None:
        parameters["image"] = image
    return parameters


def _normalized_float32(vector) -> tuple[float, float, float]:
    """Cycles' normalize() of a float3, in float32 (util/math_float3.h, the SSE4.2 branch).

    blender/shader.cpp:1098-1099 normalizes the Sky Texture's sun_direction before it sets it. The
    SSE4.2 branch divides by sqrt(_mm_dp_ps(a, a, 0x7F)), which sums (x * x + y * y) + z * z in
    float32 (DPPS); numpy's float32 scalars round each step the same way.

    Args:
        vector: the three components (unitless).

    Returns:
        The unit vector as three Python floats, each a float32 value.
    """
    x, y, z = (np.float32(component) for component in vector)
    length = np.sqrt((x * x + y * y) + z * z, dtype=np.float32)
    return (float(x / length), float(y / length), float(z / length))


def _sky_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' SkyTextureNode members (SkyTextureNode.inc) as blender/shader.cpp:1094-1110 sets them
    (V1X-NODES batch 28).

    Every member is read for every sky_type, as Cycles' sync does: sky_type (the lowercase of the
    RNA identifier is the NodeEnum name), the normalized sun_direction, turbidity and ground_albedo
    (Preetham and Hosek-Wilkie read them), and the Nishita members sun_disc, sun_size (radians),
    sun_intensity, sun_elevation and sun_rotation (radians), altitude (metres), air_density,
    aerosol_density and ozone_density. texture_mapping is not read, as for the other textures (N10).

    Args:
        node: a ShaderNodeTexSky.

    Returns:
        The thirteen members by Cycles member name.
    """
    return {
        "sky_type": enum_name(node.sky_type),
        "sun_direction": _normalized_float32(node.sun_direction),
        "turbidity": float(node.turbidity),
        "ground_albedo": float(node.ground_albedo),
        "sun_disc": bool(node.sun_disc),
        "sun_size": float(node.sun_size),
        "sun_intensity": float(node.sun_intensity),
        "sun_elevation": float(node.sun_elevation),
        "sun_rotation": float(node.sun_rotation),
        "altitude": float(node.altitude),
        "air_density": float(node.air_density),
        "aerosol_density": float(node.aerosol_density),
        "ozone_density": float(node.ozone_density),
    }


def _ies_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' IESLightNode members (scene/shader_nodes.cpp:1406-1421) for an IES Texture"
    "(V1X-NODES"
    "batch 29).

    ``ies`` is the profile's bytes, read by :func:`~sync.ies.ies_bytes_of` (EXTERNAL reads the file,
    INTERNAL the Text datablock, as blender/shader.cpp:1115-1131 does). It is not a parameter of the
    core:
    :mod:`export` replaces it by ``ies_slot``, the index of ``Scene.add_ies``, before the graph is
    added
    (binding revision 3). Cycles' ``filename`` is not read, since the file's bytes are the profile.
    ``Strength`` and ``Vector`` are linkable inputs, not parameters.

    Args:
        node: a ``ShaderNodeTexIES``.

    Returns:
        ``{"ies": bytes}``.
    """
    return {"ies": ies_bytes_of(node)}


def _mapping_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `mapping_type`: Blender's `vector_type` RNA as a `NodeEnum` name (MappingNode.inc).

    Args:
        node: a ``ShaderNodeMapping``; ``vector_type`` is Cycles' ``Type`` enum
            (shader.cpp:568-571).

    Returns:
        ``{"mapping_type": str}``, one of ``point``, ``texture``, ``vector`` and ``normal``.
    """
    return {"mapping_type": enum_name(node.vector_type)}


# The Cycles NodeEnum names of the `dimensions` enum (NoiseTextureNode.inc:7-12 and its
# WhiteNoise and Voronoi twins): RNA's `1D`..`4D` are Cycles' names too, but `enum_name` would
# lowercase them, so the four are listed here. Private to the three batch-13 rows.
_TEXTURE_DIMENSION_NAMES: Final[Mapping[str, str]] = {
    "1D": "1D",
    "2D": "2D",
    "3D": "3D",
    "4D": "4D",
}
# The Cycles NodeEnum name of Noise's `type` whose RNA identifier is not its lowercase: Cycles has
# `fBM` (NoiseTextureNode.inc:16), RNA has `FBM` (bpy 5.2.2's noise_type items). The other four
# lowercase onto their names.
_NOISE_TYPE_NAMES: Final[Mapping[str, str]] = {"FBM": "fBM"}


def _dimensions_name(identifier: str) -> str:
    """The Cycles NodeEnum name of a `noise_dimensions` or `voronoi_dimensions` RNA identifier.

    Args:
        identifier: ``"1D"``, ``"2D"``, ``"3D"`` or ``"4D"``.

    Returns:
        The same name, as Cycles' ``dimensions`` enum has it (:data:`_TEXTURE_DIMENSION_NAMES`).
    """
    return _TEXTURE_DIMENSION_NAMES[identifier]


def _noise_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `dimensions`, `type` and `use_normalize` of the Noise Texture
    (NoiseTextureNode.inc:7-22).

    ``noise_type`` is the RNA enum of Blender's Noise Texture; ``type`` is Cycles' ``NodeEnum``
    (:data:`_NOISE_TYPE_NAMES`, then :func:`enum_name`). ``normalize`` is Cycles' ``Normalize``
    boolean (:22).

    Args:
        node: a ``ShaderNodeTexNoise``.

    Returns:
        ``{"dimensions": str, "type": str, "use_normalize": bool}``.
    """
    return {
        "dimensions": _dimensions_name(node.noise_dimensions),
        "type": _NOISE_TYPE_NAMES.get(node.noise_type, enum_name(node.noise_type)),
        "use_normalize": bool(node.normalize),
    }


def _white_noise_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `dimensions` of the White Noise Texture (WhiteNoiseTextureNode.inc:3-16).

    Args:
        node: a ``ShaderNodeTexWhiteNoise``; its ``noise_dimensions`` is Cycles' ``dimensions``.

    Returns:
        ``{"dimensions": str}``.
    """
    return {"dimensions": _dimensions_name(node.noise_dimensions)}


def _voronoi_texture_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `dimensions`, `metric`, `feature` and `use_normalize` of the Voronoi Texture.

    Blender's ``voronoi_dimensions``, ``distance`` and ``feature`` are Cycles' ``dimensions``,
    ``metric`` and ``feature`` (VoronoiTextureNode.inc:7-29). Every RNA identifier of ``distance``
    and ``feature`` lowercases onto its Cycles name (bpy 5.2.2's items, batch 13's probe), so
    :func:`enum_name` maps them.

    Args:
        node: a ``ShaderNodeTexVoronoi``.

    Returns:
        ``{"dimensions": str, "metric": str, "feature": str, "use_normalize": bool}``.
    """
    return {
        "dimensions": _dimensions_name(node.voronoi_dimensions),
        "metric": enum_name(node.distance),
        "feature": enum_name(node.feature),
        "use_normalize": bool(node.normalize),
    }


# The Cycles NodeEnum names of Wave's `profile` whose RNA identifiers are not the lowercase of the
# name (WaveTextureNode.inc:28-31): `SIN` is `sine`, `SAW` and `TRI` lowercase onto theirs. This
# table is private to this row, as Image Texture's is (N10 rulings, ruling 5(b)).
_WAVE_PROFILE_NAMES: Final[Mapping[str, str]] = {"SIN": "sine", "SAW": "saw", "TRI": "tri"}


def _gradient_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `gradient_type` (a NodeEnum name, GradientTextureNode.inc:7-15).

    Args:
        node: a ``ShaderNodeTexGradient``; its ``gradient_type`` is Cycles'
            ``storage.gradient_type`` (shader.cpp:1010-1013).

    Returns:
        ``{"gradient_type": str}``, one of the seven names of the definition.
    """
    return {"gradient_type": enum_name(node.gradient_type)}


def _brick_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' Brick members `offset`, `offset_frequency`, `squash` and `squash_frequency`
    (BrickTextureNode.inc:7-10; shader.cpp:1055-1061).

    Args:
        node: a ``ShaderNodeTexBrick``. Blender's `offset_frequency` and `squash_frequency` are
            Cycles' `offset_freq` and `squash_freq` storage.

    Returns:
        ``{"offset": float, "offset_frequency": int, "squash": float, "squash_frequency": int}``.
    """
    return {
        "offset": float(node.offset),
        "offset_frequency": int(node.offset_frequency),
        "squash": float(node.squash),
        "squash_frequency": int(node.squash_frequency),
    }


def _magic_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `depth`: Blender's `turbulence_depth` (MagicTextureNode.inc:7; shader.cpp:1029-1035).

    Args:
        node: a ``ShaderNodeTexMagic``.

    Returns:
        ``{"depth": int}``, the number of turbulence iterations.
    """
    return {"depth": int(node.turbulence_depth)}


def _wave_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `wave_type`, `bands_direction`, `rings_direction` and `profile` (WaveTextureNode.inc:
    7-32; shader.cpp:1037-1046), each by NodeEnum name.

    Args:
        node: a ``ShaderNodeTexWave``.

    Returns:
        ``{"wave_type": str, "bands_direction": str, "rings_direction": str, "profile": str}``.
    """
    return {
        "wave_type": enum_name(node.wave_type),
        "bands_direction": enum_name(node.bands_direction),
        "rings_direction": enum_name(node.rings_direction),
        "profile": _WAVE_PROFILE_NAMES[node.wave_profile],
    }


def _clamp_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `clamp_type` (a NodeEnum name): MINMAX or RANGE (ClampNode.inc:6-8).

    Args:
        node: a ``ShaderNodeClamp``; its ``clamp_type`` is Cycles' ``custom1`` (shader.cpp:533-536).

    Returns:
        ``{"clamp_type": str}``, one of ``minmax`` and ``range``.
    """
    return {"clamp_type": enum_name(node.clamp_type)}


def _color_mode_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `color_type` (a NodeEnum name) of Separate and Combine Color (shader.cpp:494-504).

    Blender's ``mode`` is Cycles' ``NodeCombSepColorType`` (``storage.mode``); the NodeEnum names
    are ``rgb``, ``hsv`` and ``hsl`` (SeparateColorNode.inc:6-9, CombineColorNode.inc:6-9).

    Args:
        node: a ``ShaderNodeSeparateColor`` or ``ShaderNodeCombineColor``.

    Returns:
        ``{"color_type": str}``.
    """
    return {"color_type": enum_name(node.mode)}


# V1X-N17: the one Vector Rotate ``rotation_type`` identifier whose lowercase is not its NodeEnum
# name. bpy 5.2.2's identifiers are AXIS_ANGLE, X_AXIS, Y_AXIS, Z_AXIS and EULER_XYZ; Cycles' names
# are axis, x_axis, y_axis, z_axis and euler_xyz (VectorRotateNode.inc:5-10). The integer values
# agree, since Cycles casts Blender's custom1 to NodeVectorRotateType (shader.cpp:549-554).
VECTOR_ROTATE_TYPE_ALIASES: Final[Mapping[str, str]] = {"AXIS_ANGLE": "axis"}


def _vector_rotate_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `rotate_type` and `invert` (VectorRotateNode.inc:5-13), from shader.cpp:549-554.

    Args:
        node: a ``ShaderNodeVectorRotate``; ``rotation_type`` is Cycles' ``Type`` enum
            (``custom1``) and ``invert`` its ``Invert`` boolean (``custom2``).

    Returns:
        ``{"rotate_type": str, "invert": bool}``; ``rotate_type`` is one of ``axis``, ``x_axis``,
        ``y_axis``, ``z_axis`` and ``euler_xyz``.
    """
    identifier = node.rotation_type
    return {
        "rotate_type": VECTOR_ROTATE_TYPE_ALIASES.get(identifier, enum_name(identifier)),
        "invert": bool(node.invert),
    }


def _vector_transform_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `transform_type`, `convert_from` and `convert_to` (VectorTransformNode.inc:5-14).

    Args:
        node: a ``ShaderNodeVectorTransform``. Its ``vector_type`` (POINT, VECTOR or NORMAL),
            ``convert_from`` and ``convert_to`` (WORLD, OBJECT or CAMERA) are the identifiers
            that shader.cpp:555-562 hands to Cycles' enums; enum_name lowercases each one.

    Returns:
        ``{"transform_type": str, "convert_from": str, "convert_to": str}``, each a NodeEnum name
        (``point``/``vector``/``normal``; ``world``/``object``/``camera``).
    """
    return {
        "transform_type": enum_name(node.vector_type),
        "convert_from": enum_name(node.convert_from),
        "convert_to": enum_name(node.convert_to),
    }


# The Cycles type names of the Mix classes (MixFloatNode.inc:3, MixVectorNode.inc:3,
# MixVectorNonUniformNode.inc:3, MixColorNode.inc:3) and the Blender settings that pick them
# (shader.cpp:467-493): VECTOR with UNIFORM or NON_UNIFORM, RGBA, and anything else (FLOAT,
# ROTATION) is the float class (the `else`, :487-491).
MIX_FLOAT: Final = "mix_float"
MIX_VECTOR: Final = "mix_vector"
MIX_VECTOR_NON_UNIFORM: Final = "mix_vector_non_uniform"
MIX_COLOR: Final = "mix_color"
_MIX_VECTOR_DATA_TYPE: Final = "VECTOR"
_MIX_COLOR_DATA_TYPE: Final = "RGBA"
_MIX_UNIFORM_FACTOR: Final = "UNIFORM"


def _mix_class(node: bpy.types.Node) -> CyclesClass:
    """The Cycles class of a Mix node (shader.cpp:467-493); Mix sets no internal default.

    Args:
        node: a ``ShaderNodeMix``.

    Returns:
        ``mix_vector`` or ``mix_vector_non_uniform`` for ``data_type`` VECTOR by ``factor_mode``,
        ``mix_color`` for RGBA, ``mix_float`` otherwise.
    """
    if node.data_type == _MIX_VECTOR_DATA_TYPE:
        if node.factor_mode == _MIX_UNIFORM_FACTOR:
            return CyclesClass(MIX_VECTOR, {})
        return CyclesClass(MIX_VECTOR_NON_UNIFORM, {})
    if node.data_type == _MIX_COLOR_DATA_TYPE:
        return CyclesClass(MIX_COLOR, {})
    return CyclesClass(MIX_FLOAT, {})


def _mix_parameters(node: bpy.types.Node) -> dict[str, object]:
    """The members upstream sets on the picked Mix class (shader.cpp:470-490).

    ``use_clamp`` is ``clamp_factor`` in every class; the colour class also takes ``blend_type`` (a
    NodeEnum name, MixColorNode.inc:6-25) and ``use_clamp_result`` from ``clamp_result``.

    Args:
        node: a ``ShaderNodeMix``.

    Returns:
        ``{"use_clamp": bool}``, plus ``blend_type`` and ``use_clamp_result`` for ``mix_color``.
    """
    parameters: dict[str, object] = {"use_clamp": bool(node.clamp_factor)}
    if _mix_class(node).cycles_type == MIX_COLOR:
        parameters["blend_type"] = enum_name(node.blend_type)
        parameters["use_clamp_result"] = bool(node.clamp_result)
    return parameters


# The Cycles type names of the Map Range classes (MapRangeNode.inc:3, VectorMapRangeNode.inc:3)
# and the setting that picks the vector one (CD_PROP_FLOAT3, RNA FLOAT_VECTOR; shader.cpp:520).
MAP_RANGE: Final = "map_range"
VECTOR_MAP_RANGE: Final = "vector_map_range"
_MAP_RANGE_VECTOR_DATA_TYPE: Final = "FLOAT_VECTOR"
# MapRangeNode's `clamp` is the linkable input "Clamp" (MapRangeNode.inc, SOCKET_IN_BOOLEAN).
MAP_RANGE_CLAMP_INPUT: Final = "Clamp"


def _map_range_class(node: bpy.types.Node) -> CyclesClass:
    """The Cycles class of a Map Range node (shader.cpp:518-532).

    The float class's ``clamp`` is a linkable input that Blender keeps as the node's ``clamp``
    property (``set_clamp(storage.clamp)``, :528), so it is an internal default; the vector class's
    ``use_clamp`` is a plain parameter (:522).

    Args:
        node: a ``ShaderNodeMapRange``.

    Returns:
        ``vector_map_range`` with no internal default for FLOAT_VECTOR, else ``map_range`` with
        ``{"Clamp": bool}``.
    """
    if node.data_type == _MAP_RANGE_VECTOR_DATA_TYPE:
        return CyclesClass(VECTOR_MAP_RANGE, {})
    return CyclesClass(MAP_RANGE, {MAP_RANGE_CLAMP_INPUT: bool(node.clamp)})


def _map_range_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `range_type` (a NodeEnum name of ``interpolation_type``), and the vector class's
    `use_clamp` (shader.cpp:521-522, :529).

    Args:
        node: a ``ShaderNodeMapRange``.

    Returns:
        ``{"range_type": str}``, plus ``use_clamp`` for ``vector_map_range``.
    """
    parameters: dict[str, object] = {"range_type": enum_name(node.interpolation_type)}
    if _map_range_class(node).cycles_type == VECTOR_MAP_RANGE:
        parameters["use_clamp"] = bool(node.clamp)
    return parameters


# The inputs of the two Map Range classes, in file order: MapRangeNode.inc's six float inputs
# (its seventh, `Clamp`, is the internal default above, Blender having no socket for it) and
# VectorMapRangeNode.inc's six vector inputs. Blender's identifiers are these names.
MAP_RANGE_INPUTS: Final[tuple[str, ...]] = (
    "Value",
    "From Min",
    "From Max",
    "To Min",
    "To Max",
    "Steps",
    "Vector",
    "From_Min_FLOAT3",
    "From_Max_FLOAT3",
    "To_Min_FLOAT3",
    "To_Max_FLOAT3",
    "Steps_FLOAT3",
)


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


def _wireframe_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `use_pixel_size` (WireframeNode, scene/shader_nodes.cpp:6443), Blender's
    `use_pixel_size` (blender/shader.cpp:835-839 reads `custom1`, the same bit).

    Args:
        node: a ``ShaderNodeWireframe``.

    Returns:
        ``{"use_pixel_size": bool}``.
    """
    return {"use_pixel_size": bool(node.use_pixel_size)}


def _raycast_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `only_local` (RaycastNode.inc), Blender's ``custom1`` (shader.cpp:1188).

    Args:
        node: a ``ShaderNodeRaycast``; bpy 5.2.2 names ``custom1`` ``only_local``.

    Returns:
        ``{"only_local": bool}``.
    """
    return {"only_local": bool(node.only_local)}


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


def _component_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `component` (the Toon definition), by NodeEnum name.

    Args:
        node: a ``ShaderNodeBsdfToon``.

    Returns:
        ``{"component": str}``.
    """
    return {"component": enum_name(node.component)}


def _metallic_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `distribution` and `fresnel_type` (MetallicBsdfNode, shader_nodes.cpp:2223-2330).

    Both are NodeEnum names by lowercase: ``BECKMANN``, ``GGX`` and ``MULTI_GGX`` onto the three
    distributions, ``PHYSICAL_CONDUCTOR`` and ``F82`` onto the two Fresnel types (bpy 5.2.2
    probe, batch 23 step 1). Blender's ``custom1`` and ``custom2`` are these properties
    (shader.cpp:620-646).

    Args:
        node: a ``ShaderNodeBsdfMetallic``.

    Returns:
        ``{"distribution": str, "fresnel_type": str}``.
    """
    return {
        "distribution": enum_name(node.distribution),
        "fresnel_type": enum_name(node.fresnel_type),
    }


# The Blender outputs of a row that Painterly's ShaderData (painterly/kernel/svm/shader_data.h) does
# not provide, keyed by (idname, output name), with the reason quoted from the source. The row still
# names them, since it transcribes the vendored definition. A link from one is dropped by
# :func:`~sync.shader.export.export_graph`, and a material that has one is warned about once
# (:func:`~sync.shader.export.unprovided_output_messages`). Geometry's Tangent and Parametric are
# provided for triangles only: an analytic hit has no primitive, so its Tangent is zero and its
# Parametric is (1, 0, 0) (shader_data.h, the analytic branch sets u = v = 0 and no dPdu).
# Empty since V1X-NODES 26: Pointiness and Random Per Island are the std attributes "pointiness" and
# "random_per_island" (binding revision 3), computed host-side by sync/geometry.py when a Geometry
# node's output is linked, and True Normal is Ng (shader_data.h:171).
UNPROVIDED_OUTPUTS: Final[Mapping[tuple[str, str], str]] = {}

# The prefix Cycles gives an Attribute node's name for each ``attribute_type``
# (``blender_attribute_name_add_type``, blender/shader.cpp:127-143): a GEOMETRY name is kept, the
# other three are marked so that the object, instancer or view-layer attribute is looked up.
ATTRIBUTE_TYPE_PREFIXES: Final[Mapping[str, str]] = {
    "GEOMETRY": "",
    "OBJECT": "\x01object:",
    "INSTANCER": "\x01instancer:",
    "VIEW_LAYER": "\x01layer:",
}


def _attribute_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `attribute` member: the name with its type's prefix (shader.cpp:585-590).

    Args:
        node: a ``ShaderNodeAttribute``.

    Returns:
        ``{"attribute": str}``, :data:`ATTRIBUTE_TYPE_PREFIXES` of ``attribute_type`` followed by
        ``attribute_name``.
    """
    return {"attribute": ATTRIBUTE_TYPE_PREFIXES[node.attribute_type] + str(node.attribute_name)}


def _uv_map_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `attribute` member: the UV map name, empty for the render map (shader.cpp:1160).

    Args:
        node: a ``ShaderNodeUVMap``.

    Returns:
        ``{"attribute": str}``.
    """
    return {"attribute": str(node.uv_map)}


def _uv_map_hidden_inputs(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `from dupli` input (UVMapNode.inc:5, a linkable boolean) from ``from_instancer``.

    Cycles sets it with ``set_from_dupli(b_node.custom1)`` (shader.cpp:1161); bpy 5.2.2 names
    ``custom1`` ``from_instancer``.

    Args:
        node: a ``ShaderNodeUVMap``.

    Returns:
        ``{"from dupli": bool}``.
    """
    return {"from dupli": bool(node.from_instancer)}


def _vertex_color_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `layer_name` (VertexColorNode.inc:5, shader.cpp:867-872): Blender's ``layer_name``.

    The empty name is the default colour attribute (``ATTR_STD_VERTEX_COLOR``,
    scene/shader_nodes.cpp:5176-5181); the compile reads it by that std id.

    Args:
        node: a ``ShaderNodeVertexColor``.

    Returns:
        ``{"layer_name": str}``.
    """
    return {"layer_name": str(node.layer_name)}


def _bump_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `invert` (BumpNode.inc:5): Blender's ``invert``, which is ``custom1``
    (``shader.cpp:873-877``). ``use_object_space`` keeps its default, false: Blender's sync never
    sets it; only the displacement-as-bump graph does (``ShaderGraph::bump_from_displacement``).

    Args:
        node: a ``ShaderNodeBump``.

    Returns:
        ``{"invert": bool}``.
    """
    return {"invert": bool(node.invert)}


def _normal_map_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `space`, `convention`, `base` and `attribute` (NormalMapNode.inc:5-23).

    The three enums' bpy 5.2.2 identifiers (``TANGENT``, ``OBJECT``, ``WORLD``,
    ``BLENDER_OBJECT``, ``BLENDER_WORLD``; ``OPENGL``, ``DIRECTX``; ``ORIGINAL``, ``DISPLACED``)
    lowercase onto the NodeEnum names; ``attribute`` is the node's ``uv_map``
    (``shader.cpp:1134-1142``).

    Args:
        node: a ``ShaderNodeNormalMap``.

    Returns:
        ``{"space": str, "convention": str, "base": str, "attribute": str}``.
    """
    return {
        "space": enum_name(node.space),
        "convention": enum_name(node.convention),
        "base": enum_name(node.base),
        "attribute": str(node.uv_map),
    }


def _tangent_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `direction_type`, `axis` and `attribute` (TangentNode.inc:5-16).

    bpy 5.2.2's identifiers ``RADIAL``, ``UV_MAP`` and ``X``, ``Y``, ``Z`` lowercase onto the
    NodeEnum names; ``attribute`` is the node's ``uv_map`` (``shader.cpp:1149-1156``).

    Args:
        node: a ``ShaderNodeTangent``.

    Returns:
        ``{"direction_type": str, "axis": str, "attribute": str}``.
    """
    return {
        "direction_type": enum_name(node.direction_type),
        "axis": enum_name(node.axis),
        "attribute": str(node.uv_map),
    }


def _displacement_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `space` (DisplacementNode.inc:5-9): bpy's ``OBJECT``/``WORLD`` lowercased
    (``shader.cpp:1169-1173``, where it is ``custom1``).

    Args:
        node: a ``ShaderNodeDisplacement``.

    Returns:
        ``{"space": str}``.
    """
    return {"space": enum_name(node.space)}


def _vector_displacement_parameters(node: bpy.types.Node) -> dict[str, object]:
    """Cycles' `space` and `attribute` (the NODE_DEFINE of VectorDisplacementNode,
    scene/shader_nodes.cpp:8074-8092).

    bpy 5.2.2's ``TANGENT``, ``OBJECT`` and ``WORLD`` lowercase onto the NodeEnum names. The node
    has no UV-map property in bpy 5.2.2 (probe in the commit), so ``attribute`` is always ``""``:
    the active UV map, which the mesh sync does not carry as tangents (warned, V1X-DISPBUMP).

    Args:
        node: a ``ShaderNodeVectorDisplacement``.

    Returns:
        ``{"space": str, "attribute": str}``.
    """
    return {"space": enum_name(node.space), "attribute": ""}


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
    # MetallicBsdfNode (V1X-N23, shader_nodes.cpp:2223-2330). The eleven linkable inputs in the
    # definition's order (SurfaceMixWeight is SVM_INTERNAL). `distribution` and `fresnel_type` are
    # parameters (:2232-2240). Blender shows only the sockets of the active Fresnel type: IOR and
    # Extinction under PHYSICAL_CONDUCTOR, Base Color and Edge Tint under F82; export.py skips the
    # unavailable ones, so Cycles keeps its own defaults for them, as the Cycles class reads only
    # the active pair (closure.h:560-580).
    "ShaderNodeBsdfMetallic": NodeRow(
        "metallic_bsdf",
        (
            "Base Color",
            "Normal",
            "Edge Tint",
            "IOR",
            "Extinction",
            "Tangent",
            "Roughness",
            "Anisotropy",
            "Rotation",
            "Thin Film Thickness",
            "Thin Film IOR",
        ),
        ("BSDF",),
        _metallic_parameters,
    ),
    # SheenBsdfNode.inc (V1X-SHEENTOON, shader_nodes.cpp:2552-2590). `Color`, `Normal`, `Roughness`;
    # SurfaceMixWeight is SVM_INTERNAL. `distribution` is a parameter: Blender's ASHIKHMIN (velvet)
    # and MICROFIBER (sheen) lowercase onto the NodeEnum names `ashikhmin` and `microfiber`.
    "ShaderNodeBsdfSheen": NodeRow(
        "sheen_bsdf",
        ("Color", "Normal", "Roughness"),
        ("BSDF",),
        _distribution_parameters,
    ),
    # ToonBsdfNode.inc (V1X-SHEENTOON, shader_nodes.cpp:2508-2548). `Color`, `Normal`, `Size`,
    # `Smooth`; SurfaceMixWeight is SVM_INTERNAL. `component` is a parameter: DIFFUSE and GLOSSY
    # lowercase onto the NodeEnum names `diffuse` and `glossy`.
    "ShaderNodeBsdfToon": NodeRow(
        "toon_bsdf",
        ("Color", "Normal", "Size", "Smooth"),
        ("BSDF",),
        _component_parameters,
    ),
    # TranslucentBsdfNode.inc (V1X-SHEENTOON, shader_nodes.cpp:2895-2924). `Color` and `Normal`;
    # SurfaceMixWeight is SVM_INTERNAL. No parameter.
    "ShaderNodeBsdfTranslucent": NodeRow("translucent_bsdf", ("Color", "Normal"), ("BSDF",)),
    # MixClosureNode.inc:3-9. `Fac` is the only non-closure input; `Closure1` and `Closure2` are the
    # two closure sockets, which Blender's `Shader` and `Shader_001` reach through the input ladder
    # (Shader -> Closure -> Closure1, Shader_001 -> Closure_001 -> Closure2). No parameter: `fac` is
    # a socket (MixClosureNode.inc:5), not a member of the node's type alone.
    "ShaderNodeMixShader": NodeRow("mix_closure", ("Fac", "Closure1", "Closure2"), ("Closure",)),
    # AddClosureNode.inc:3-7. No `Fac`: an add has no factor, and its two closures carry the same
    # names as a mix's.
    "ShaderNodeAddShader": NodeRow("add_closure", ("Closure1", "Closure2"), ("Closure",)),
    # HoldoutNode.inc (scene/shader_nodes.cpp:3179-3189). No linkable input: Blender's Weight is
    # unavailable (bpy 5.2.2 probe, V1X-HOLDOUT), and Cycles' SurfaceMixWeight is SVM_INTERNAL, so
    # the row names none. The output is the closure ``Holdout``.
    "ShaderNodeHoldout": NodeRow("holdout", (), ("Holdout",)),
    # RayPortalBsdfNode (scene/shader_nodes.cpp:2957-2970, vendored by V1X-NODES batch 33). Color is
    # the closure weight; Position (LINK_POSITION) is the restart point, which Cycles takes as the
    # hit point when unlinked (SVM stack_load_float3_default); Direction is the restart direction,
    # and zero means -wi. SurfaceMixWeight is SVM_INTERNAL and Blender's Weight is unavailable (bpy
    # 5.2.2 probe), so the row names neither. The output is the closure ``BSDF``.
    "ShaderNodeBsdfRayPortal": NodeRow(
        "ray_portal_bsdf", ("Color", "Position", "Direction"), ("BSDF",)
    ),
    # BackgroundNode.inc:3-9. `SurfaceMixWeight` is SVM_INTERNAL (:7) and Blender's own `Weight`
    # input is unavailable (N12 step 1's probe), so the row names neither; the output is
    # `Background`.
    "ShaderNodeBackground": NodeRow("background_shader", ("Color", "Strength"), ("Background",)),
    # NoiseTextureNode.inc:1-35. Nine linkable inputs (Vector is LINK_TEXTURE_GENERATED, the rest
    # are FLOAT sockets) and two outputs. `dimensions`, `type` and `normalize` are parameters
    # (:7-22); the TEXTURE_MAPPING_DEFINE members are the identity mapping, which Painterly's
    # export does not read (the Noise Texture has no Mapping socket).
    "ShaderNodeTexNoise": NodeRow(
        "noise_texture",
        (
            "Vector",
            "W",
            "Scale",
            "Detail",
            "Roughness",
            "Lacunarity",
            "Offset",
            "Gain",
            "Distortion",
        ),
        ("Fac", "Color"),
        _noise_texture_parameters,
    ),
    # WhiteNoiseTextureNode.inc:1-16. Two linkable inputs (Vector and W) and two outputs; its only
    # parameter is `dimensions` (:7-10).
    "ShaderNodeTexWhiteNoise": NodeRow(
        "white_noise_texture",
        ("Vector", "W"),
        ("Value", "Color"),
        _white_noise_texture_parameters,
    ),
    # VoronoiTextureNode.inc:1-45. Nine linkable inputs and five outputs (Distance, Color, Position,
    # W and Radius). `dimensions`, `metric`, `feature` and `normalize` are parameters (:7-29); the
    # TEXTURE_MAPPING_DEFINE members are as the Noise Texture's.
    "ShaderNodeTexVoronoi": NodeRow(
        "voronoi_texture",
        (
            "Vector",
            "W",
            "Scale",
            "Detail",
            "Roughness",
            "Lacunarity",
            "Smoothness",
            "Exponent",
            "Randomness",
        ),
        ("Distance", "Color", "Position", "W", "Radius"),
        _voronoi_texture_parameters,
    ),
    # GradientTextureNode.inc:3-20. One linkable input, `Vector`; `gradient_type` is the parameter.
    # Blender's `Factor` output is the socket `Fac` (N14 probe), so the row names `Fac`.
    "ShaderNodeTexGradient": NodeRow(
        "gradient_texture", ("Vector",), ("Color", "Fac"), _gradient_parameters
    ),
    # CheckerTextureNode.inc:3-16. Every member is a socket, so the row has no parameter.
    "ShaderNodeTexChecker": NodeRow(
        "checker_texture", ("Vector", "Color1", "Color2", "Scale"), ("Color", "Fac")
    ),
    # BrickTextureNode.inc:3-28. `offset`, `offset_frequency`, `squash` and `squash_frequency` are
    # parameters (:7-10); the other nine are linkable inputs. Blender's `Mortar Smooth` is Cycles'
    # `Mortar Smooth` (:19), so no rename is needed.
    "ShaderNodeTexBrick": NodeRow(
        "brick_texture",
        (
            "Vector",
            "Color1",
            "Color2",
            "Mortar",
            "Scale",
            "Mortar Size",
            "Mortar Smooth",
            "Bias",
            "Brick Width",
            "Row Height",
        ),
        ("Color", "Fac"),
        _brick_parameters,
    ),
    # MagicTextureNode.inc:3-17. `depth` is the parameter (:7); three linkable inputs.
    "ShaderNodeTexMagic": NodeRow(
        "magic_texture", ("Vector", "Scale", "Distortion"), ("Color", "Fac"), _magic_parameters
    ),
    # WaveTextureNode.inc:3-45. `wave_type`, `bands_direction`, `rings_direction` and `profile` are
    # parameters (:7-32); the seven linkable inputs are :34-40.
    "ShaderNodeTexWave": NodeRow(
        "wave_texture",
        (
            "Vector",
            "Scale",
            "Distortion",
            "Detail",
            "Detail Scale",
            "Detail Roughness",
            "Phase Offset",
        ),
        ("Color", "Fac"),
        _wave_parameters,
    ),
    # GeometryNode.inc:3-15. No linkable input; the nine outputs are the Cycles names. Which of them
    # Painterly provides is UNPROVIDED_OUTPUTS' business (N15 step 1's probe): Position, Normal,
    # Tangent, Incoming, Parametric and Backfacing (NODE_LIGHT_PATH, which reads SD_BACKFACING,
    # shader_data.h:116-122), True Normal (NODE_GEOM_Ng, the geometric sd->Ng of a triangle,
    # shader_data.h:171), and Pointiness and Random Per Island (the std attributes of the
    # V1X-NODES 26 binding, sync/geometry.py) are all provided.
    "ShaderNodeNewGeometry": NodeRow(
        "geometry",
        (),
        (
            "Position",
            "Normal",
            "Tangent",
            "True Normal",
            "Incoming",
            "Parametric",
            "Backfacing",
            "Pointiness",
            "Random Per Island",
        ),
    ),
    # EnvironmentTextureNode.inc:3-27. One linkable input, `Vector`, and the two outputs of the
    # definition. Blender's node has only `Color` (N15 step 1's probe), so `Alpha` has no socket to
    # name. Every other member is a parameter (`_environment_texture_parameters`).
    "ShaderNodeTexEnvironment": NodeRow(
        "environment_texture", ("Vector",), ("Color", "Alpha"), _environment_texture_parameters
    ),
    # SkyTextureNode.inc:22-23: one linkable input, `Vector` (LINK_TEXTURE_GENERATED), and one
    # output, `Color`. The parameters are `sky_type` (:10) and the legacy `sun_direction`,
    # `turbidity` and `ground_albedo` (:26-28); the Nishita members (:12-21) are read for the
    # Nishita types (V1X-NODES batch 28), and the texture mapping is not read, as in the batch 13
    # rows (see _sky_texture_parameters).
    "ShaderNodeTexSky": NodeRow("sky_texture", ("Vector",), ("Color",), _sky_texture_parameters),
    # IESLightNode (scene/shader_nodes.cpp:1406-1421; V1X-NODES batch 29). `Strength` and `Vector`
    # (default zero, as
    # Blender's socket) are the linkable inputs, in Cycles' order, and `Fac` the output. The profile
    # is the `ies` parameter
    # (_ies_texture_parameters), which export turns into the `ies_slot` of Scene.add_ies.
    "ShaderNodeTexIES": NodeRow(
        "ies_light", ("Strength", "Vector"), ("Fac",), _ies_texture_parameters
    ),
    # ClampNode.inc:3-14. `Value`, `Min` and `Max` are floats, the output `Result`; `clamp_type` is
    # a parameter (:6-8), read from Blender's `clamp_type` (shader.cpp:533-536).
    "ShaderNodeClamp": NodeRow("clamp", ("Value", "Min", "Max"), ("Result",), _clamp_parameters),
    # InvertNode.inc:3-10. `Fac` and `Color` are the linkable inputs, `Color` the output; no
    # parameter.
    "ShaderNodeInvert": NodeRow("invert", ("Fac", "Color"), ("Color",)),
    # GammaNode.inc:3-10. `Color` and `Gamma` are the inputs, `Color` the output; no parameter.
    "ShaderNodeGamma": NodeRow("gamma", ("Color", "Gamma"), ("Color",)),
    # BrightContrastNode.inc:3-12. Blender's `Bright` and `Contrast` sockets (named Brightness and
    # Contrast in the UI) keep their identifiers, so Cycles' `Bright` and `Contrast` are the names.
    "ShaderNodeBrightContrast": NodeRow(
        "brightness_contrast", ("Color", "Bright", "Contrast"), ("Color",)
    ),
    # HSVNode.inc:3-14. The Blender idname is ShaderNodeHueSaturation; its `Fac` socket is named
    # Factor in the UI and keeps the identifier `Fac`, which is Cycles' name. No parameter.
    "ShaderNodeHueSaturation": NodeRow(
        "hsv", ("Hue", "Saturation", "Value", "Fac", "Color"), ("Color",)
    ),
    # SeparateColorNode.inc:3-15. `Type` is the `color_type` parameter (:6-9, `rgb`, `hsv`, `hsl`);
    # the three outputs keep Blender's identifiers in every mode (`Red`, `Green`, `Blue`).
    "ShaderNodeSeparateColor": NodeRow(
        "separate_color",
        ("Color",),
        ("Red", "Green", "Blue"),
        _color_mode_parameters,
    ),
    # CombineColorNode.inc:3-15. The same `color_type` parameter; the three inputs keep their
    # identifiers in every mode, and the output is `Color`.
    "ShaderNodeCombineColor": NodeRow(
        "combine_color",
        ("Red", "Green", "Blue"),
        ("Color",),
        _color_mode_parameters,
    ),
    # SeparateXYZNode.inc:3-12. One vector input and three float outputs; no parameter.
    "ShaderNodeSeparateXYZ": NodeRow("separate_xyz", ("Vector",), ("X", "Y", "Z")),
    # CombineXYZNode.inc:3-12. Three float inputs and one vector output; no parameter.
    "ShaderNodeCombineXYZ": NodeRow("combine_xyz", ("X", "Y", "Z"), ("Vector",)),
    # V1X-N17 (batch 17). RGBToBWNode.inc:3-8: one colour input and the float output `Val`; no
    # parameter (shader.cpp:515-517).
    "ShaderNodeRGBToBW": NodeRow("rgb_to_bw", ("Color",), ("Val",)),
    # VectorRotateNode.inc:3-22. Five linkable inputs in file order; `Type` and `Invert` are the
    # parameters (SOCKET_ENUM and SOCKET_BOOLEAN, not SOCKET_IN_).
    "ShaderNodeVectorRotate": NodeRow(
        "vector_rotate",
        ("Vector", "Rotation", "Center", "Axis", "Angle"),
        ("Vector",),
        _vector_rotate_parameters,
    ),
    # WavelengthNode.inc:3-8: `Wavelength` in nanometres, output `Color` (shader.cpp:840-842).
    "ShaderNodeWavelength": NodeRow("wavelength", ("Wavelength",), ("Color",)),
    # BlackbodyNode.inc:3-8: `Temperature` in kelvin, output `Color` (shader.cpp:843-845). Cycles'
    # default Temperature is 1200 K and Blender's 6500 K; the export carries Blender's value.
    "ShaderNodeBlackbody": NodeRow("blackbody", ("Temperature",), ("Color",)),
    # AttributeNode.inc:3-13. `Attribute` is a SOCKET_STRING parameter (no linkable input); the four
    # outputs are the node's four (Blender's names match).
    "ShaderNodeAttribute": NodeRow(
        "attribute", (), ("Color", "Vector", "Fac", "Alpha"), _attribute_parameters
    ),
    # UVMapNode.inc:3-11. `attribute` is a SOCKET_STRING parameter; `from dupli` is a linkable
    # boolean that Blender's node has no socket for, so it comes from `hidden_inputs`.
    "ShaderNodeUVMap": NodeRow(
        "uvmap", ("from dupli",), ("UV",), _uv_map_parameters, _uv_map_hidden_inputs
    ),
    # FresnelNode.inc:3-13. `Normal` is LINK_NORMAL | OSL_INTERNAL: unlinked, the SVM reads sd->N
    # (fresnel.h, stack_load_float3_default). Blender lists IOR first; the row keeps Cycles' order.
    # VertexColorNode.inc:3-9 (V1X-ATTRS). `Layer Name` is a SOCKET_STRING parameter (no linkable
    # input); the two outputs are Color and Alpha. The colour layer is exported by name by the
    # geometry sync (geometry.py requested_attributes, the default layer as the std vertex_color).
    "ShaderNodeVertexColor": NodeRow(
        "vertex_color", (), ("Color", "Alpha"), _vertex_color_parameters
    ),
    # Blender's output identifier is `Fac` (its name is "Factor").
    "ShaderNodeFresnel": NodeRow("fresnel", ("Normal", "IOR"), ("Fac",)),
    # LayerWeightNode.inc:3-14. Both outputs; each compiles one NODE_LAYER_WEIGHT only when linked
    # (LayerWeightNode.compile-SVMCompiler.inc).
    "ShaderNodeLayerWeight": NodeRow("layer_weight", ("Normal", "Blend"), ("Fresnel", "Facing")),
    # ObjectInfoNode.inc:3-13, all six outputs (V1X-OBJINFO, R10): Location, and Color, Alpha,
    # Object Index, Material Index and Random, which Scene.add_object and Scene.add_shader store.
    "ShaderNodeObjectInfo": NodeRow(
        "object_info",
        (),
        ("Location", "Color", "Alpha", "Object Index", "Material Index", "Random"),
    ),
    # CameraNode.inc:3-9: all three outputs, in Cycles' order. View Vector and View Z Depth are
    # provided since M8-FIX-CAMZ flipped the core's camera z as Cycles does (camera.cpp:393).
    "ShaderNodeCameraData": NodeRow(
        "camera_info", (), ("View Vector", "View Z Depth", "View Distance")
    ),
    # LightPathNode's NODE_DEFINE (scene/shader_nodes.cpp:4392-4412): no input, the fifteen outputs
    # in
    # Cycles' order. All fifteen are exact under the path state a node graph sees (SPEC §6, R2;
    # V1X-LIGHTPATH):
    # Is Shadow Ray and Is Volume Scatter Ray are 0. Portal Depth counts the Ray Portal restarts of
    # the path (V1X-NODES batch 33; path_state.h).
    "ShaderNodeLightPath": NodeRow(
        "light_path",
        (),
        (
            "Is Camera Ray",
            "Is Shadow Ray",
            "Is Diffuse Ray",
            "Is Glossy Ray",
            "Is Singular Ray",
            "Is Reflection Ray",
            "Is Transmission Ray",
            "Is Volume Scatter Ray",
            "Ray Length",
            "Ray Depth",
            "Diffuse Depth",
            "Glossy Depth",
            "Transparent Depth",
            "Transmission Depth",
            "Portal Depth",
        ),
    ),
    # BumpNode.inc:3-23 (V1X-N19). The row names the five inputs Blender's node has, in Cycles'
    # order; SampleCenter, SampleX and SampleY (:12-14) are filled by
    # ShaderGraph::refine_bump_nodes from Height's copies and no Blender socket reaches them.
    "ShaderNodeBump": NodeRow(
        "bump",
        ("Height", "Normal", "Strength", "Distance", "Filter Width"),
        ("Normal",),
        _bump_parameters,
    ),
    # NormalMapNode.inc:3-31.
    "ShaderNodeNormalMap": NodeRow(
        "normal_map", ("Strength", "Color"), ("Normal",), _normal_map_parameters
    ),
    # TangentNode.inc:3-21. No input.
    "ShaderNodeTangent": NodeRow("tangent", (), ("Tangent",), _tangent_parameters),
    # DisplacementNode.inc:3-19.
    "ShaderNodeDisplacement": NodeRow(
        "displacement",
        ("Height", "Midlevel", "Scale", "Normal"),
        ("Displacement",),
        _displacement_parameters,
    ),
    # VectorDisplacementNode (node_define/VectorDisplacementNode.inc): Vector, Midlevel and Scale
    # in, Displacement out.
    "ShaderNodeVectorDisplacement": NodeRow(
        "vector_displacement",
        ("Vector", "Midlevel", "Scale"),
        ("Displacement",),
        _vector_displacement_parameters,
    ),
    # Mix{Float,Vector,VectorNonUniform,Color}Node.inc: every class has `Factor`, `A`, `B` and
    # `Result`, which Blender's `Factor_*`, `A_*`, `B_*` and `Result_*` reach through the MIX_*
    # renames of the ladders (shader.cpp:1212-1323). `_mix_class` picks the class.
    "ShaderNodeMix": NodeRow(
        MIX_FLOAT, ("Factor", "A", "B"), ("Result",), _mix_parameters, cycles_class=_mix_class
    ),
    # MapRangeNode.inc and VectorMapRangeNode.inc: the union of their inputs (MAP_RANGE_INPUTS) and
    # their outputs, `Result` (float) and `Vector` (vector). `_map_range_class` picks the class.
    "ShaderNodeMapRange": NodeRow(
        MAP_RANGE,
        MAP_RANGE_INPUTS,
        ("Result", "Vector"),
        _map_range_parameters,
        cycles_class=_map_range_class,
    ),
    # MixNode.inc:3-24 (the legacy Mix RGB, still registered in bpy 5.2.2): `Fac`, `Color1`,
    # `Color2`, output `Color`; `mix_type` and `use_clamp` are parameters.
    "ShaderNodeMixRGB": NodeRow(
        "mix", ("Fac", "Color1", "Color2"), ("Color",), _mix_legacy_parameters
    ),
    # VectorCurvesNode.inc:1-13. `curves` is a VECTOR_ARRAY parameter (the binding's COLOR_ARRAY
    # form, python.cpp); `Min X`, `Max X` and `Extrapolate` are scalars; `Fac` and `Vector` are the
    # linkable inputs and `Vector` the output.
    "ShaderNodeVectorCurve": NodeRow(
        "vector_curves", ("Fac", "Vector"), ("Vector",), _vector_curves_parameters
    ),
    # FloatCurveNode.inc:1-16. `Curve` is a FLOAT_ARRAY parameter; `Min X`, `Max X`, `Extrapolate`
    # scalars; `Factor` and `Value` are the linkable inputs and `Value` the output.
    "ShaderNodeFloatCurve": NodeRow(
        "float_curve", ("Factor", "Value"), ("Value",), _float_curve_parameters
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
    # VectorTransformNode.inc:3-20 (V1X-VECTRANSFORM, batch 24). One linkable input `Vector` and one
    # output `Vector`; `Type`, `Convert From` and `Convert To` are the parameters (SOCKET_ENUM,
    # not SOCKET_IN_). The enum identifiers of bpy 5.2.2 lowercase onto the NodeEnum names.
    "ShaderNodeVectorTransform": NodeRow(
        "vector_transform", ("Vector",), ("Vector",), _vector_transform_parameters
    ),
    # WireframeNode.NODE_DEFINE (scene/shader_nodes.cpp:6440-6449): `Size` in, `Fac` out, and
    # `use_pixel_size` (the Pixel Size mode). Pixel Size reads the hit's compact dP, which
    # ShaderData sets from the ray differentials (shader_data.h, painterly_hit_dP).
    "ShaderNodeWireframe": NodeRow("wireframe", ("Size",), ("Fac",), _wireframe_parameters),
    # ParticleInfoNode.NODE_DEFINE (scene/shader_nodes.cpp:4730-4747): no input, and the eight
    # outputs in Cycles' order (Rotation is `#if 0` upstream and has no socket). Each reads the
    # particles array's entry of the object's particle_index, which is 0 on a mesh: constant.
    "ShaderNodeParticleInfo": NodeRow(
        "particle_info",
        (),
        (
            "Index",
            "Random",
            "Age",
            "Lifetime",
            "Location",
            "Size",
            "Velocity",
            "Angular Velocity",
        ),
    ),
    # RaycastNode.inc (scene/shader_nodes.cpp:8206-8223; V1X-NODES batch 31). Position
    # (LINK_POSITION) and Direction (LINK_NORMAL) read the shading point and its normal when
    # unlinked; `only_local` is a parameter. The outputs are the five fixed ones: a sample
    # attribute item's output has no name here, so its links are dropped (with the warning
    # export.RAYCAST_ATTRIBUTE_MESSAGE).
    "ShaderNodeRaycast": NodeRow(
        "raycast",
        ("Position", "Direction", "Length"),
        ("Is Hit", "Self Hit", "Hit Distance", "Hit Position", "Hit Normal"),
        _raycast_parameters,
    ),
    # SceneTimeNode.NODE_DEFINE (scene/shader_nodes.cpp:8396-8404; V1X-NODES batch 32): no input
    # and the outputs Seconds and Frame, which read kernel_data.scene_time (scene_time.h:14-26).
    # The idname is a geometry node (bpy's GeometryNodeInputSceneTime), not a ShaderNode subclass:
    # Cycles syncs it in a material tree (blender/shader.cpp:1192-1194), so it has a row.
    # Painterly's values come from Scene.set_time, which the add-on calls on every sync and frame
    # change (sync/__init__.py, viewport.py).
    "GeometryNodeInputSceneTime": NodeRow("scene_time", (), ("Seconds", "Frame")),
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

    The identifier; then ``Shader…`` → ``Closure…``; for ``ShaderNodeMix`` only, the
    Factor and A/B renames; then ``_001``/``.001`` → ``2`` and
    ``_002``/``.002`` → ``3``, else the name with ``1`` appended. Each stage works on the previous
    stage's name, and a name produced twice is listed once.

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
