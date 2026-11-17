# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 21 (V1X-N21): the rows of Float Curve, Mix (Legacy), Normal, Radial Tiling, Light
Falloff, Gabor Texture, Curves Info, Point Info and Volume Info, and the golden scenes' exports, on
bpy 5.2.2.

Each row is checked against its vendored node definition (read from ``third_party/`` and never
written), each enum against Blender's own RNA enum, each getter against a node with a non-default
setting, and each golden scene of ``tests/blender_it/golden_batch_21_scenes.py`` against its
exported lists. Every expected value is a literal compared with exact equality; no tolerance
appears. The literals were printed by the batch's export probe (NODES-batch-21.md, "Results").
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import (
    NODE_TABLE,
    RAMP_SAMPLES,
    _float_curve_parameters,
    _gabor_texture_parameters,
    _mix_legacy_parameters,
    _normal_parameters,
    _radial_tiling_parameters,
    _vector_curves_parameters,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_21_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
TYPE_ENUM = re.compile(r'type_enum\.insert\("([A-Za-z0-9_]+)"')

ROWS = [
    ("ShaderNodeFloatCurve", "FloatCurveNode", "float_curve", ["Factor", "Value"], ["Value"]),
    ("ShaderNodeMixRGB", "MixNode", "mix", ["Fac", "Color1", "Color2"], ["Color"]),
    ("ShaderNodeNormal", "NormalNode", "normal", ["Normal"], ["Normal", "Dot"]),
    (
        "ShaderNodeRadialTiling",
        "RadialTilingNode",
        "radial_tiling",
        ["Vector", "Sides", "Roundness"],
        ["Segment Coordinates", "Segment ID", "Segment Width", "Segment Rotation"],
    ),
    (
        "ShaderNodeLightFalloff",
        "LightFalloffNode",
        "light_falloff",
        ["Strength", "Smooth"],
        ["Quadratic", "Linear", "Constant"],
    ),
    (
        "ShaderNodeTexGabor",
        "GaborTextureNode",
        "gabor_texture",
        ["Vector", "Scale", "Frequency", "Anisotropy", "Orientation 2D", "Orientation 3D"],
        ["Value", "Phase", "Intensity"],
    ),
    (
        "ShaderNodeHairInfo",
        "HairInfoNode",
        "hair_info",
        [],
        ["Is Strand", "Intercept", "Length", "Thickness", "Tangent Normal", "Random"],
    ),
    ("ShaderNodePointInfo", "PointInfoNode", "point_info", [], ["Position", "Radius", "Random"]),
    (
        "ShaderNodeVectorCurve",
        "VectorCurvesNode",
        "vector_curves",
        ["Fac", "Vector"],
        ["Vector"],
    ),
    (
        "ShaderNodeVolumeInfo",
        "VolumeInfoNode",
        "volume_info",
        [],
        ["Color", "Density", "Flame", "Temperature"],
    ),
]

# bpy 5.2.2's blend_type identifiers of Mix (Legacy), in RNA order (the batch's step-1 probe), and
# MixNode.inc:6-24's NodeEnum names, in file order.
BLEND_TYPES = (
    "MIX",
    "DARKEN",
    "MULTIPLY",
    "BURN",
    "LIGHTEN",
    "SCREEN",
    "DODGE",
    "ADD",
    "OVERLAY",
    "SOFT_LIGHT",
    "LINEAR_LIGHT",
    "DIFFERENCE",
    "EXCLUSION",
    "SUBTRACT",
    "DIVIDE",
    "HUE",
    "SATURATION",
    "COLOR",
    "VALUE",
)
MIX_NODE_ENUM = (
    "mix",
    "add",
    "multiply",
    "screen",
    "overlay",
    "subtract",
    "divide",
    "difference",
    "darken",
    "lighten",
    "dodge",
    "burn",
    "hue",
    "saturation",
    "value",
    "color",
    "soft_light",
    "linear_light",
    "exclusion",
)


def _new(idname: str) -> bpy.types.Node:
    """A fresh node of ``idname`` in a new material's tree."""
    return bpy.data.materials.new(f"batch 21 {idname}").node_tree.nodes.new(idname)


@pytest.mark.parametrize(("idname", "definition", "cycles", "inputs", "outputs"), ROWS)
def test_the_row_is_the_vendored_node_definition(
    idname: str, definition: str, cycles: str, inputs: list[str], outputs: list[str]
) -> None:
    """The row names the Cycles type and the sockets of its vendored definition, exactly."""
    text = (NODE_DEFINE / f"{definition}.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == cycles
    assert SOCKET_IN.findall(text) == inputs
    assert SOCKET_OUT.findall(text) == outputs
    row = NODE_TABLE[idname]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


@pytest.mark.parametrize(("idname", "definition", "cycles", "inputs", "outputs"), ROWS)
def test_the_blender_sockets_reach_the_row(
    idname: str, definition: str, cycles: str, inputs: list[str], outputs: list[str]
) -> None:
    """Every Blender socket identifier of the node is one of the row's names, in the same order."""
    node = _new(idname)
    assert [socket.identifier for socket in node.inputs] == inputs
    assert [socket.identifier for socket in node.outputs] == outputs


def test_the_nodes_without_a_parameter_have_no_getter() -> None:
    """Light Falloff and the three Info nodes have no parameter (their NODE_DEFINEs: sockets)."""
    for idname in (
        "ShaderNodeLightFalloff",
        "ShaderNodeHairInfo",
        "ShaderNodePointInfo",
        "ShaderNodeVolumeInfo",
    ):
        assert NODE_TABLE[idname].parameters is None


def test_every_blend_type_lowercases_onto_a_mix_node_enum_name() -> None:
    """Blender's 19 blend_type identifiers lowercase onto MixNode.inc's 19 names, one to one."""
    text = (NODE_DEFINE / "MixNode.inc").read_text()
    assert tuple(TYPE_ENUM.findall(text)) == MIX_NODE_ENUM
    node = _new("ShaderNodeMixRGB")
    identifiers = tuple(item.identifier for item in node.bl_rna.properties["blend_type"].enum_items)
    assert identifiers == BLEND_TYPES
    assert sorted(identifier.lower() for identifier in BLEND_TYPES) == sorted(MIX_NODE_ENUM)


@pytest.mark.parametrize("identifier", BLEND_TYPES)
def test_the_mix_type_parameter(identifier: str) -> None:
    """Each blend_type exports as its NodeEnum name, with Clamp at Blender's default (off)."""
    node = _new("ShaderNodeMixRGB")
    node.blend_type = identifier
    assert _mix_legacy_parameters(node) == {"mix_type": identifier.lower(), "use_clamp": False}


def test_the_mix_clamp_parameter() -> None:
    """Clamp exports as Cycles' ``use_clamp`` (shader.cpp:464, custom2 & SHD_MIXRGB_CLAMP)."""
    node = _new("ShaderNodeMixRGB")
    node.use_clamp = True
    assert _mix_legacy_parameters(node) == {"mix_type": "mix", "use_clamp": True}


def test_every_gabor_type_maps_to_its_node_enum_name() -> None:
    """Blender's gabor_type identifiers are GaborTextureNode.inc:8-9's names, and each exports."""
    text = (NODE_DEFINE / "GaborTextureNode.inc").read_text()
    assert TYPE_ENUM.findall(text) == ["2D", "3D"]
    node = _new("ShaderNodeTexGabor")
    identifiers = [item.identifier for item in node.bl_rna.properties["gabor_type"].enum_items]
    assert identifiers == ["2D", "3D"]
    assert _gabor_texture_parameters(node) == {"type": "2D"}
    node.gabor_type = "3D"
    assert _gabor_texture_parameters(node) == {"type": "3D"}


def test_the_normal_direction_parameter() -> None:
    """``direction`` is the Normal output's default: (0, 0, 1) by default, else what was set.

    0.5 and 0.25 are dyadic, so Blender's float32 socket holds them exactly.
    """
    node = _new("ShaderNodeNormal")
    assert _normal_parameters(node) == {"direction": (0.0, 0.0, 1.0)}
    node.outputs["Normal"].default_value = (0.5, -0.25, 0.75)
    assert _normal_parameters(node) == {"direction": (0.5, -0.25, 0.75)}


def test_the_radial_tiling_normalize_parameter() -> None:
    """Normalize exports as Cycles' ``use_normalize`` (shader.cpp:1147)."""
    node = _new("ShaderNodeRadialTiling")
    assert _radial_tiling_parameters(node) == {"use_normalize": False}
    node.normalize = True
    assert _radial_tiling_parameters(node) == {"use_normalize": True}


def test_the_float_curve_parameters_at_blenders_default() -> None:
    """The default curve, (0, 0) to (1, 1) with AUTO handles, over [0, 1], extrapolated.

    The samples are Blender's ``CurveMapping.evaluate`` at i / 256, which reads the curve's float32
    table, so they are not exactly i / 256: the batch's probe printed 19 of the 257 off by one
    float32 step, among them sample 1 = 0.003906250931322575 and sample 255 = 0.9960938096046448.
    Sample 0 is the first point's y, 0 exactly.
    """
    parameters = _float_curve_parameters(_new("ShaderNodeFloatCurve"))
    assert (parameters["min_x"], parameters["max_x"], parameters["extrapolate"]) == (
        0.0,
        1.0,
        True,
    )
    curve = parameters["curve"]
    assert len(curve) == RAMP_SAMPLES
    assert (curve[0], curve[1], curve[255]) == (0.0, 0.003906250931322575, 0.9960938096046448)


def test_the_float_curve_range_and_extend_parameters() -> None:
    """``min_x``/``max_x`` are the first and last point x; ``extrapolate`` is off for HORIZONTAL.

    bpy 5.2.2's ``extend`` items are HORIZONTAL and EXTRAPOLATED (the batch's probe).
    """
    node = _new("ShaderNodeFloatCurve")
    points = node.mapping.curves[0].points
    points[0].location = (-1.0, 0.0)
    points[1].location = (3.0, 1.0)
    node.mapping.extend = "HORIZONTAL"
    parameters = _float_curve_parameters(node)
    assert (parameters["min_x"], parameters["max_x"], parameters["extrapolate"]) == (
        -1.0,
        3.0,
        False,
    )
    assert len(parameters["curve"]) == RAMP_SAMPLES
    assert parameters["curve"][0] == 0.0


def _load_batch_module():
    """``golden_batch_21_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_21_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _export(tmp_path: Path, name: str) -> tuple[list, list]:
    """The exported (nodes, links) of the golden scene ``name``, after a .blend round trip."""
    scene = getattr(_load_batch_module(), name)()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return export_graph(flatten_tree(target.materials[0].node_tree))


_TEXCOORD = ("texture_coordinate", {"from_dupli": False}, {})


def _without_ramp(nodes: list) -> list:
    """The nodes with the Color Ramp's parameters checked and replaced by their two end stops.

    The ramp's 257 samples are N5's (``test_sync_shader_batch_05.py``); here only its stops matter:
    sample 0 is RAMP_LOW and sample 256 is RAMP_HIGH, alpha 1.
    """
    out = []
    for node_type, parameters, inputs in nodes:
        if node_type == "rgb_ramp":
            assert parameters["interpolate"] is True
            assert len(parameters["ramp"]) == RAMP_SAMPLES
            assert parameters["ramp_alpha"] == (1.0,) * RAMP_SAMPLES
            parameters = {"ends": (parameters["ramp"][0], parameters["ramp"][-1])}
        out.append((node_type, parameters, inputs))
    return out


_RAMP = ("rgb_ramp", {"ends": ((0.125, 0.75, 0.875), (0.875, 0.25, 0.125))}, {})


def test_the_float_curve_scene_exports_these_lists(tmp_path: Path) -> None:
    """float_curve_scene: the polyline (0, 0.125), (0.5, 0.875), (1, 0.25) sampled at i / 256.

    Sample 1 is 0.125 + 0.75 / 128 = 0.130859375 and sample 128 is 0.875 (dyadic, exact). The last
    sample is the curve at x = 1 as Blender's CurveMapping.evaluate gives it, 0.2500002086162567
    (its float32 table, measured by the probe), not 0.25.
    """
    nodes, links = _export(tmp_path, "float_curve_scene")
    curve = nodes[0][1]["curve"]
    assert (curve[0], curve[1], curve[128], curve[256]) == (
        0.125,
        0.130859375,
        0.875,
        0.2500002086162567,
    )
    nodes[0] = (nodes[0][0], {k: v for k, v in nodes[0][1].items() if k != "curve"}, nodes[0][2])
    assert (_without_ramp(nodes), links) == (
        [
            ("float_curve", {"min_x": 0.0, "max_x": 1.0, "extrapolate": True}, {"Factor": 1.0}),
            _TEXCOORD,
            ("emission", {}, {"Strength": 1.0}),
            _RAMP,
        ],
        [
            (1, "Generated", 0, "Value"),
            (2, "Emission", -1, "Surface"),
            (0, "Value", 3, "Fac"),
            (3, "Color", 2, "Color"),
        ],
    )


@pytest.mark.parametrize(
    ("name", "mix_type", "use_clamp"),
    [
        ("mix_legacy_multiply_scene", "multiply", False),
        ("mix_legacy_overlay_scene", "overlay", False),
        ("mix_legacy_hue_scene", "hue", False),
        ("mix_legacy_add_clamp_scene", "add", True),
    ],
)
def test_the_mix_legacy_scenes_export_these_lists(
    tmp_path: Path, name: str, mix_type: str, use_clamp: bool
) -> None:
    """mix_legacy_*_scene: the ramp of Generated into Color1, Generated into Color2, Fac 0.75."""
    nodes, links = _export(tmp_path, name)
    assert (_without_ramp(nodes), links) == (
        [
            _TEXCOORD,
            ("mix", {"mix_type": mix_type, "use_clamp": use_clamp}, {"Fac": 0.75}),
            _RAMP,
            ("emission", {}, {"Strength": 0.875}),
        ],
        [
            (0, "Generated", 2, "Fac"),
            (2, "Color", 1, "Color1"),
            (0, "Generated", 1, "Color2"),
            (3, "Emission", -1, "Surface"),
            (1, "Color", 3, "Color"),
        ],
    )


def test_the_normal_scene_exports_these_lists(tmp_path: Path) -> None:
    """normal_scene: (0.48, 0.6, 0.64) as Blender's float32 holds it, Dot into Strength."""
    nodes, links = _export(tmp_path, "normal_scene")
    assert (_without_ramp(nodes), links) == (
        [
            _TEXCOORD,
            (
                "normal",
                {"direction": (0.47999998927116394, 0.6000000238418579, 0.6399999856948853)},
                {},
            ),
            ("emission", {}, {}),
            _RAMP,
        ],
        [
            (0, "Generated", 1, "Normal"),
            (2, "Emission", -1, "Surface"),
            (0, "Generated", 3, "Fac"),
            (3, "Color", 2, "Color"),
            (1, "Dot", 2, "Strength"),
        ],
    )


def test_the_radial_tiling_scene_exports_these_lists(tmp_path: Path) -> None:
    """radial_tiling_scene: Generated to [-1, 1]^2, five sides; width, coordinates and id used."""
    nodes, links = _export(tmp_path, "radial_tiling_scene")
    assert (_without_ramp(nodes), links) == (
        [
            _TEXCOORD,
            (
                "mapping",
                {"mapping_type": "point"},
                {
                    "Location": (-1.0, -1.0, 0.0),
                    "Rotation": (0.0, 0.0, 0.0),
                    "Scale": (2.0, 2.0, 1.0),
                },
            ),
            ("radial_tiling", {"use_normalize": False}, {"Sides": 5.0, "Roundness": 0.0}),
            ("mix", {"mix_type": "mix", "use_clamp": True}, {}),
            _RAMP,
            (
                "math",
                {"math_type": "multiply_add", "use_clamp": False},
                {"Value2": 0.125, "Value3": 0.375},
            ),
            ("emission", {}, {}),
        ],
        [
            (0, "Generated", 1, "Vector"),
            (1, "Vector", 2, "Vector"),
            (2, "Segment Width", 3, "Fac"),
            (2, "Segment Coordinates", 3, "Color1"),
            (0, "Generated", 4, "Fac"),
            (4, "Color", 3, "Color2"),
            (2, "Segment ID", 5, "Value1"),
            (6, "Emission", -1, "Surface"),
            (3, "Color", 6, "Color"),
            (5, "Value", 6, "Strength"),
        ],
    )


@pytest.mark.parametrize(
    ("name", "output", "strength", "smooth"),
    [
        ("light_falloff_linear_scene", "Linear", 0.15625, 0.0),
        ("light_falloff_constant_smooth_scene", "Constant", 0.03125, 1.0),
    ],
)
def test_the_light_falloff_scenes_export_these_lists(
    tmp_path: Path, name: str, output: str, strength: float, smooth: float
) -> None:
    """light_falloff_*_scene: the chosen output into the Emission's Strength."""
    nodes, links = _export(tmp_path, name)
    assert (_without_ramp(nodes), links) == (
        [
            ("light_falloff", {}, {"Strength": strength, "Smooth": smooth}),
            ("emission", {}, {}),
            _TEXCOORD,
            _RAMP,
        ],
        [
            (1, "Emission", -1, "Surface"),
            (2, "Generated", 3, "Fac"),
            (3, "Color", 1, "Color"),
            (0, output, 1, "Strength"),
        ],
    )


def test_the_gabor_scenes_export_these_lists(tmp_path: Path) -> None:
    """gabor_*_scene: Blender's defaults; 2D has Orientation 2D (pi / 4 in float32), 3D has
    Orientation 3D ((sqrt 2, sqrt 2, 0) in float32), each only where Blender makes it available."""
    links = [
        (1, "Generated", 0, "Vector"),
        (2, "Emission", -1, "Surface"),
        (0, "Value", 3, "Fac"),
        (3, "Color", 2, "Color"),
    ]
    common = {"Scale": 5.0, "Frequency": 2.0, "Anisotropy": 1.0}
    nodes, exported_links = _export(tmp_path, "gabor_2d_scene")
    assert (_without_ramp(nodes), exported_links) == (
        [
            ("gabor_texture", {"type": "2D"}, {**common, "Orientation 2D": 0.7853981852531433}),
            _TEXCOORD,
            ("emission", {}, {"Strength": 1.0}),
            _RAMP,
        ],
        links,
    )
    nodes, exported_links = _export(tmp_path, "gabor_3d_scene")
    assert (_without_ramp(nodes), exported_links) == (
        [
            (
                "gabor_texture",
                {"type": "3D"},
                {**common, "Orientation 3D": (1.4142135381698608, 1.4142135381698608, 0.0)},
            ),
            _TEXCOORD,
            ("emission", {}, {"Strength": 1.0}),
            _RAMP,
        ],
        links,
    )


@pytest.mark.parametrize(
    ("idname", "output", "cycles_type"),
    [
        ("ShaderNodeHairInfo", "Thickness", "hair_info"),
        ("ShaderNodePointInfo", "Radius", "point_info"),
        ("ShaderNodeVolumeInfo", "Density", "volume_info"),
    ],
)
def test_an_info_node_exports_with_its_output_linked(
    idname: str, output: str, cycles_type: str
) -> None:
    """An Info node into an Emission's Strength exports as its row, with no parameter or default."""
    material = bpy.data.materials.new(f"info {idname}")
    tree = material.node_tree
    tree.nodes.clear()
    info = tree.nodes.new(idname)
    emit = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(info.outputs[output], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes[0] == (cycles_type, {}, {})
    assert (0, output, 1, "Strength") in links


def test_the_vector_curves_parameters_at_blenders_default() -> None:
    """Three curves, 257 samples, and the identity at Blender's default (VectorCurvesNode.inc:1-13).

    Vector Curves' signed default range is [-1, 1] (measured: each curve's first and last point are
    (-1, -1) and (1, 1), AUTO handles; the RGB Curves node's are [0, 1]), so min_x = -1 and
    max_x = 1 and the sample at i is t = -1 + 2 i / 256. Extrapolation is on, as the RGB default is.
    """
    node = _new("ShaderNodeVectorCurve")
    parameters = _vector_curves_parameters(node)
    assert (parameters["min_x"], parameters["max_x"], parameters["extrapolate"]) == (
        -1.0,
        1.0,
        True,
    )
    curves = parameters["curves"]
    assert len(curves) == RAMP_SAMPLES
    assert [curves[i][0] for i in (0, 64, 128, 192, 256)] == [
        -1.0,
        -0.5,
        -1.862645149230957e-09,
        0.5,
        1.0,
    ]
    assert curves[1] == (-0.9921875, -0.9921875, -0.9921875)


def test_the_vector_curves_sample_each_channel_from_its_own_curve() -> None:
    """Channel c of a sample is curve c alone (blender/util.h:262-266, no combined curve).

    Blender's Vector Curves node has three curves, so there is no combined curve to include: the
    mutant that composes the RGB form R(I(t)) has no curve 3 to read. A point added on curve 1
    changes channel 1 only (measured: sample 128 of channel 1 becomes -0.25142809748649597, the
    other channels are unchanged), so a getter that reads another curve for a channel fails here.
    """
    node = _new("ShaderNodeVectorCurve")
    before = _vector_curves_parameters(node)["curves"]
    node.mapping.curves[1].points.new(0.5, 0.25)
    node.mapping.update()
    after = _vector_curves_parameters(node)["curves"]
    assert [sample[0] for sample in after] == [sample[0] for sample in before]
    assert [sample[2] for sample in after] == [sample[2] for sample in before]
    assert after[128][1] == -0.25142809748649597
    assert after[64][1] != before[64][1]


def test_the_vector_curves_range_is_over_curves_zero_to_two() -> None:
    """min_x is the smallest first point x and max_x the largest last point x of curves 0-2.

    Mutation: taking min_x from curve 0 only, or max_x from curve 0 only, fails the two moved
    points: curve 1 starts at x = -2 and curve 2 ends at x = 3, and only the all-three range
    gives (-2, 3). The range is then the samples' t, and each sample is the curve at that t.
    """
    node = _new("ShaderNodeVectorCurve")
    mapping = node.mapping
    mapping.curves[1].points[0].location = (-2.0, -1.0)
    mapping.curves[2].points[-1].location = (3.0, 1.0)
    mapping.update()
    parameters = _vector_curves_parameters(node)
    assert (parameters["min_x"], parameters["max_x"]) == (-2.0, 3.0)
    curves = parameters["curves"]
    assert len(curves) == RAMP_SAMPLES
    for i in range(RAMP_SAMPLES):
        t = parameters["min_x"] + i / (RAMP_SAMPLES - 1) * (
            parameters["max_x"] - parameters["min_x"]
        )
        expected = tuple(float(mapping.evaluate(mapping.curves[c], t)) for c in range(3))
        assert curves[i] == expected


def test_the_vector_curves_extrapolate_parameter() -> None:
    """``extrapolate`` is off only for HORIZONTAL (shader.cpp:391, CUMA_EXTEND_EXTRAPOLATE)."""
    node = _new("ShaderNodeVectorCurve")
    node.mapping.extend = "HORIZONTAL"
    assert _vector_curves_parameters(node)["extrapolate"] is False
    node.mapping.extend = "EXTRAPOLATED"
    assert _vector_curves_parameters(node)["extrapolate"] is True


def test_the_vector_curves_scene_exports_these_lists(tmp_path: Path) -> None:
    """vector_curves_scene: ABSOLUTE(CROSS(Generated, (0, 1, 1))) into the curves, Fac 1.0.

    The curves are sampled at 257 positions over [0, 1] (the three curves' points at x = 0 and
    x = 1). Sample 1 is the channel-wise curve at t = 1/256; sample 128 is the curves at t = 0.5,
    and sample 256 the curves at t = 1, as Blender's CurveMapping.evaluate gives them in float32
    (measured by the probe, not the exact polyline values): the three channels are X, Y and Z.
    """
    nodes, links = _export(tmp_path, "vector_curves_scene")
    curves = nodes[3][1]["curves"]
    assert (len(curves), curves[0], curves[1], curves[128], curves[256]) == (
        257,
        (0.125, 0.75, 0.875),
        (0.130859375, 0.7421875, 0.87109375),
        (0.875, 0.4583333730697632, 0.37500038743019104),
        (0.2500002086162567, 0.8749997615814209, 0.4999997913837433),
    )
    nodes[3] = (
        "vector_curves",
        {k: v for k, v in nodes[3][1].items() if k != "curves"},
        nodes[3][2],
    )
    assert (nodes, links) == (
        [
            _TEXCOORD,
            ("vector_math", {"math_type": "cross_product"}, {"Vector2": (0.0, 1.0, 1.0)}),
            ("vector_math", {"math_type": "absolute"}, {}),
            ("vector_curves", {"min_x": 0.0, "max_x": 1.0, "extrapolate": True}, {"Fac": 1.0}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (4, "Emission", -1, "Surface"),
            (0, "Generated", 1, "Vector1"),
            (1, "Vector", 2, "Vector1"),
            (2, "Vector", 3, "Vector"),
            (3, "Vector", 4, "Color"),
        ],
    )
