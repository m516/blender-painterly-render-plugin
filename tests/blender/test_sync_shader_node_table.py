# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The node table and its socket ladders (B8, ``sync/shader/node_table.py``) on bpy 5.2.2.

The table and the two ladders are pure data; only the enum test needs bpy, for the RNA
``operation`` enum of the Math and Vector Math nodes. Every expected value is a literal compared
with exact equality. The rows are checked against the vendored node definitions, which are read
from ``third_party/`` and never written.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.node_table import (
    CYCLES_DROPPED_NODES,
    EEVEE_ONLY_NODES,
    ENUM_ALIASES,
    NODE_TABLE,
    PainterlyUnknownNode,
    cycles_type,
    enum_name,
    input_candidates,
    output_candidates,
    socket_name,
)

# tests/blender/<this file> → the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"([^;]*);')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')


def _definition(name: str) -> tuple[str, list[str], list[str], list[str]]:
    """A vendored node definition: (Cycles type, unfiltered inputs, filtered inputs, outputs).

    The filtered inputs drop the ``SVM_INTERNAL`` sockets, which the compiler sets and no caller
    does (``SocketType::SVM_INTERNAL``), so they are not linkable and not in the table's rows.
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    declared = SOCKET_IN.findall(text)
    unfiltered = [socket for socket, _ in declared]
    filtered = [socket for socket, rest in declared if "SVM_INTERNAL" not in rest]
    return NODE_TYPE.search(text).group(1), unfiltered, filtered, SOCKET_OUT.findall(text)


def test_the_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type and the sockets of its vendored definition, exactly."""
    expected = {
        "ShaderNodeOutputMaterial": ("output", ["Surface", "Volume", "Displacement", "Normal"], []),
        "ShaderNodeOutputWorld": ("output", ["Surface", "Volume", "Displacement", "Normal"], []),
        "ShaderNodeEmission": ("emission", ["Color", "Strength"], ["Emission"]),
        "ShaderNodeTexCoord": (
            "texture_coordinate",
            [],
            ["Generated", "Normal", "UV", "Object", "Camera", "Window", "Reflection"],
        ),
        # V1X-HOLDOUT: no linkable input (both mix weights are SVM_INTERNAL); the output is the
        # closure.
        "ShaderNodeHoldout": ("holdout", [], ["Holdout"]),
        # V1X-NODES batch 33: Color, and Position and Direction (LINK_POSITION and a value); the
        # output is the closure.
        "ShaderNodeBsdfRayPortal": (
            "ray_portal_bsdf",
            ["Color", "Position", "Direction"],
            ["BSDF"],
        ),
        # V1X-NODES batch 29: IESLightNode's Strength and Vector (scene/shader_nodes.cpp:1417-1419);
        # Fac is the output.
        "ShaderNodeTexIES": ("ies_light", ["Strength", "Vector"], ["Fac"]),
    }
    definitions = {
        "ShaderNodeOutputMaterial": "OutputNode",
        "ShaderNodeOutputWorld": "OutputNode",
        "ShaderNodeEmission": "EmissionNode",
        "ShaderNodeTexCoord": "TextureCoordinateNode",
        "ShaderNodeHoldout": "HoldoutNode",
        "ShaderNodeBsdfRayPortal": "RayPortalBsdfNode",
        "ShaderNodeTexIES": "IESLightNode",
    }
    for idname, (cycles, inputs, outputs) in expected.items():
        kind, _, filtered, found_outputs = _definition(definitions[idname])
        assert kind == cycles
        assert found_outputs == outputs
        row = NODE_TABLE[idname]
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)
        assert filtered == list(row.inputs)
    # The unfiltered list of Emission keeps its two mix weights, so a vendored change shows here.
    _, emission_unfiltered, _, _ = _definition("EmissionNode")
    assert emission_unfiltered == ["Color", "Strength", "SurfaceMixWeight", "VolumeMixWeight"]
    _, holdout_unfiltered, _, _ = _definition("HoldoutNode")
    assert holdout_unfiltered == ["SurfaceMixWeight", "VolumeMixWeight"]
    _, output_unfiltered, _, _ = _definition("OutputNode")
    assert output_unfiltered == ["Surface", "Volume", "Displacement", "Normal"]


def test_the_input_socket_ladder_is_cycles_own() -> None:
    """The input ladder of shader.cpp:1212-1281, measured on bpy 5.2.2 (B8 step 3)."""
    ladders = [
        ("ShaderNodeMixShader", "Shader", ("Shader", "Closure", "Closure1")),
        ("ShaderNodeMixShader", "Shader_001", ("Shader_001", "Closure_001", "Closure2")),
        ("ShaderNodeMath", "Value", ("Value", "Value1")),
        ("ShaderNodeMath", "Value_001", ("Value_001", "Value2")),
        ("ShaderNodeMath", "Value_002", ("Value_002", "Value3")),
        ("ShaderNodeMix", "A_Color", ("A_Color", "A", "A1")),
        ("ShaderNodeMix", "Factor_Float", ("Factor_Float", "Factor", "Factor1")),
        ("ShaderNodeTexImage", "Vector", ("Vector", "Vector1")),
        ("ShaderNodeOutputMaterial", "Surface", ("Surface", "Surface1")),
    ]
    for idname, identifier, expected in ladders:
        assert input_candidates(idname, identifier) == expected


def test_the_output_socket_ladder_is_cycles_own() -> None:
    """The output ladder of shader.cpp:1283-1323, measured on bpy 5.2.2 (B8 step 3)."""
    ladders = [
        ("ShaderNodeMixShader", "Shader", ("Shader", "Closure")),
        ("ShaderNodeMix", "Result_Color", ("Result_Color", "Result")),
        ("ShaderNodeMix", "Result_Float", ("Result_Float", "Result")),
        ("ShaderNodeMix", "Result_Vector", ("Result_Vector", "Result")),
        ("FunctionNodeInputVector", "Vector", ("Vector", "Color")),
        ("ShaderNodeMath", "Value", ("Value",)),
    ]
    for idname, identifier, expected in ladders:
        assert output_candidates(idname, identifier) == expected


def _operation_summary(idname: str, definition: str) -> str:
    """The enum guard's line for one node: the RNA operations against the NodeEnum names."""
    enum = set(ENUM_INSERT.findall((NODE_DEFINE / f"{definition}.inc").read_text()))
    node = bpy.data.materials.new(f"enum guard {idname}").node_tree.nodes.new(idname)
    rna = [item.identifier for item in node.bl_rna.properties["operation"].enum_items]
    lower_alone = [identifier for identifier in rna if identifier.lower() in enum]
    aliases = sorted(identifier for identifier in rna if identifier in ENUM_ALIASES)
    mapped = {identifier: enum_name(identifier) for identifier in rna}
    unmapped = sorted(identifier for identifier in rna if mapped[identifier] not in enum)
    unused = sorted(name for name in enum if name not in set(mapped.values()))
    return (
        f"{idname}: RNA {len(rna)}, NodeEnum {len(enum)}, lowercase alone {len(lower_alone)}, "
        f"aliases {aliases}, unmapped {unmapped}, unused {unused}"
    )


def test_the_math_enum_aliases_cover_every_rna_identifier() -> None:
    """The enum guard of B8 step 5, measured on bpy 5.2.2, and the four aliases it requires."""
    assert _operation_summary("ShaderNodeMath", "MathNode") == (
        "ShaderNodeMath: RNA 41, NodeEnum 41, lowercase alone 37, aliases "
        "['FRACT', 'INVERSE_SQRT', 'SMOOTH_MAX', 'SMOOTH_MIN'], unmapped [], unused []"
    )
    assert _operation_summary("ShaderNodeVectorMath", "VectorMathNode") == (
        "ShaderNodeVectorMath: RNA 30, NodeEnum 30, lowercase alone 30, aliases [], "
        "unmapped [], unused []"
    )
    assert ENUM_ALIASES == {
        "FRACT": "fraction",
        "INVERSE_SQRT": "inversesqrt",
        "SMOOTH_MAX": "smoothmax",
        "SMOOTH_MIN": "smoothmin",
    }
    assert enum_name("ADD") == "add"


def test_the_table_has_only_the_rows_this_card_adds() -> None:
    """Eighty-two idnames and eighty-one Cycles rows (V1X-NODES batch 29 adds IES Texture). Before
    it, eighty-one idnames and eighty Cycles rows (V1X-NODES batch 32 adds Scene Time). Before it,
    eighty idnames and seventy-nine Cycles rows (V1X-NODES batch 31 adds Raycast). Before it,
    seventy-nine idnames and seventy-eight Cycles rows (V1X-NODES batch 33 adds the Ray Portal
    BSDF); before it, seventy-eight idnames and seventy-seven rows (V1X-N27 adds Sky Texture, which
    batch 28 completes; V1X-N23 adds the Metallic BSDF; V1X-N25 adds Wireframe and Particle Info).

    Before the N27 row: seventy-seven idnames and seventy-six Cycles rows. Before the N23 and N25
    rows: seventy-four idnames and seventy-three Cycles rows (V1X-VECTRANSFORM adds Vector
    Transform); seventy-two idnames and seventy-one Cycles rows (V1X-SHEENTOON adds the Sheen,
    Toon and Translucent BSDFs); sixty-nine idnames and sixty-eight Cycles rows (V1X-LIGHTPATH
    adds Light Path); B8's four, batch 1's four (N1), batch 5's two (N5), batch 6's one (N6,
    Mapping), batch 10's one (N10, Image Texture), batch 11's six (N11: the six BSDFs; Emission is
    B8's), batch 12's three (N12: Mix Shader, Add Shader and Background), batch 13's three
    (V1X-N13: Noise, White Noise and Voronoi), batch 14's five (N14: Gradient, Checker, Brick,
    Magic and Wave), batch 15's two (N15: Geometry and Environment Texture), batch 16's nine (N16:
    Clamp, Invert, Gamma, Bright/Contrast, Hue/Saturation, Separate and Combine Color, Separate
    and Combine XYZ), batch 17's four (V1X-N17: RGB to BW, Vector Rotate, Wavelength, Blackbody),
    batch 20's two (V1X-N20: Attribute and UV Map), V1X-ATTRS's Vertex Color, batch 18's four
    (V1X-N18: Fresnel, Layer Weight, Object Info and Camera Data), batch 19's four (V1X-N19: Bump,
    Normal Map, Tangent and Displacement), batch 16b's three (N16b: Mix, Map Range and the legacy
    Mix RGB), batch 21's nine (V1X-N21: Float Curve, Mix (Legacy; N16b's row), Normal, Radial
    Tiling, Light Falloff, Gabor Texture, Curves Info, Point Info, Volume Info), V1X-LIGHTPATH's
    one (Light Path), V1X-HOLDOUT's one (Holdout; the EEVEE-only nodes have no row, see
    node_table.EEVEE_ONLY_NODES), and the Vector Curves row (V1X-VECCURVES, batch 21's deviation
    1).

    The two output nodes share one row (B8 step 12); every other row is one idname. Mix's and Map
    Range's ``cycles_type`` is the class of Blender's default settings (``mix_float``,
    ``map_range``); their ``cycles_class`` picks the others (test_sync_shader_batch_16b.py).
    """
    assert set(NODE_TABLE) == {
        "ShaderNodeOutputMaterial",
        "ShaderNodeOutputWorld",
        "ShaderNodeEmission",
        "ShaderNodeTexCoord",
        "ShaderNodeHoldout",
        "ShaderNodeBsdfRayPortal",
        "ShaderNodeValue",
        "ShaderNodeRGB",
        "ShaderNodeMath",
        "ShaderNodeVectorMath",
        "ShaderNodeValToRGB",
        "ShaderNodeRGBCurve",
        "ShaderNodeMapping",
        "ShaderNodeTexImage",
        "ShaderNodeBsdfPrincipled",
        "ShaderNodeBsdfDiffuse",
        "ShaderNodeBsdfAnisotropic",
        "ShaderNodeBsdfGlass",
        "ShaderNodeBsdfRefraction",
        "ShaderNodeBsdfTransparent",
        "ShaderNodeBsdfSheen",
        "ShaderNodeBsdfToon",
        "ShaderNodeBsdfTranslucent",
        "ShaderNodeBsdfMetallic",
        "ShaderNodeMixShader",
        "ShaderNodeAddShader",
        "ShaderNodeBackground",
        "ShaderNodeTexNoise",
        "ShaderNodeTexWhiteNoise",
        "ShaderNodeTexVoronoi",
        "ShaderNodeTexGradient",
        "ShaderNodeTexChecker",
        "ShaderNodeTexBrick",
        "ShaderNodeTexMagic",
        "ShaderNodeTexWave",
        "ShaderNodeNewGeometry",
        "ShaderNodeTexEnvironment",
        "ShaderNodeTexSky",
        "ShaderNodeTexIES",
        "ShaderNodeClamp",
        "ShaderNodeInvert",
        "ShaderNodeGamma",
        "ShaderNodeBrightContrast",
        "ShaderNodeHueSaturation",
        "ShaderNodeSeparateColor",
        "ShaderNodeCombineColor",
        "ShaderNodeSeparateXYZ",
        "ShaderNodeCombineXYZ",
        "ShaderNodeRGBToBW",
        "ShaderNodeVectorRotate",
        "ShaderNodeWavelength",
        "ShaderNodeBlackbody",
        "ShaderNodeAttribute",
        "ShaderNodeUVMap",
        "ShaderNodeVertexColor",
        "ShaderNodeFresnel",
        "ShaderNodeLayerWeight",
        "ShaderNodeObjectInfo",
        "ShaderNodeCameraData",
        "ShaderNodeLightPath",
        "ShaderNodeBump",
        "ShaderNodeNormalMap",
        "ShaderNodeTangent",
        "ShaderNodeDisplacement",
        "ShaderNodeVectorDisplacement",
        "ShaderNodeMix",
        "ShaderNodeMapRange",
        "ShaderNodeMixRGB",
        "ShaderNodeFloatCurve",
        "ShaderNodeNormal",
        "ShaderNodeRadialTiling",
        "ShaderNodeLightFalloff",
        "ShaderNodeTexGabor",
        "ShaderNodeHairInfo",
        "ShaderNodePointInfo",
        "ShaderNodeVolumeInfo",
        "ShaderNodeVectorCurve",
        "ShaderNodeVectorTransform",
        "ShaderNodeWireframe",
        "ShaderNodeParticleInfo",
        "ShaderNodeRaycast",
        "GeometryNodeInputSceneTime",
    }
    assert {row.cycles_type for row in NODE_TABLE.values()} == {
        "output",
        "emission",
        "holdout",
        "ray_portal_bsdf",
        "texture_coordinate",
        "value",
        "color",
        "math",
        "vector_math",
        "rgb_ramp",
        "rgb_curves",
        "mapping",
        "image_texture",
        "principled_bsdf",
        "diffuse_bsdf",
        "glossy_bsdf",
        "glass_bsdf",
        "refraction_bsdf",
        "transparent_bsdf",
        "sheen_bsdf",
        "toon_bsdf",
        "translucent_bsdf",
        "metallic_bsdf",
        "mix_closure",
        "add_closure",
        "background_shader",
        "noise_texture",
        "white_noise_texture",
        "voronoi_texture",
        "gradient_texture",
        "checker_texture",
        "brick_texture",
        "magic_texture",
        "wave_texture",
        "geometry",
        "environment_texture",
        "sky_texture",
        "ies_light",
        "clamp",
        "invert",
        "gamma",
        "brightness_contrast",
        "hsv",
        "separate_color",
        "combine_color",
        "separate_xyz",
        "combine_xyz",
        "rgb_to_bw",
        "vector_rotate",
        "wavelength",
        "blackbody",
        "attribute",
        "uvmap",
        "vertex_color",
        "fresnel",
        "layer_weight",
        "object_info",
        "camera_info",
        "light_path",
        "bump",
        "normal_map",
        "tangent",
        "displacement",
        "vector_displacement",
        "mix_float",
        "map_range",
        "mix",
        "float_curve",
        "normal",
        "radial_tiling",
        "light_falloff",
        "gabor_texture",
        "hair_info",
        "point_info",
        "volume_info",
        "vector_curves",
        "vector_transform",
        "wireframe",
        "particle_info",
        "raycast",
        "scene_time",
    }


def test_an_unknown_idname_raises_with_its_name() -> None:
    """A node with no row raises at cycles_type and socket_name; a socket with no name is None.

    ShaderNodeScript (OSL Script) is a Blender node with no row: Painterly has no OSL (batch 11's
    Opus ruling 3).
    """
    idname = "ShaderNodeScript"
    message = f"{idname}: the node type {idname} is not in the node table"
    with pytest.raises(PainterlyUnknownNode, match=re.escape(message)) as by_type:
        cycles_type(idname)
    assert (by_type.value.node_name, by_type.value.idname) == (idname, idname)
    with pytest.raises(PainterlyUnknownNode) as by_socket:
        socket_name(idname, "BSDF", "out")
    assert str(by_socket.value) == message
    assert (by_socket.value.node_name, by_socket.value.idname) == (idname, idname)
    assert socket_name("ShaderNodeEmission", "Weight", "in") is None


def test_the_dropped_tables_are_disjoint_from_the_rows_and_name_bpy_shader_nodes() -> None:
    """NODES-batch-22: CYCLES_DROPPED_NODES, EEVEE_ONLY_NODES and NODE_TABLE are pairwise disjoint,
    and every key of the two dropped tables is a bpy 5.2.2 ShaderNode class."""
    assert not set(CYCLES_DROPPED_NODES) & set(NODE_TABLE)
    assert not set(EEVEE_ONLY_NODES) & set(NODE_TABLE)
    assert not set(CYCLES_DROPPED_NODES) & set(EEVEE_ONLY_NODES)
    for idname in (*CYCLES_DROPPED_NODES, *EEVEE_ONLY_NODES):
        node_class = getattr(bpy.types, idname, None)
        assert node_class is not None, idname
        assert issubclass(node_class, bpy.types.ShaderNode), idname
