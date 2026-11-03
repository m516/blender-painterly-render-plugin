# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 5 (N5): the rows of Color Ramp and RGB Curves on bpy 5.2.2.

The two rows are checked against the vendored node definitions (read from ``third_party/`` and never
written), the two tables against Blender's own ``ColorRamp.evaluate`` and ``CurveMapping.evaluate``,
and each of the two golden scenes of ``tests/blender_it/golden_batch_05_scenes.py`` against its
exported lists. Every expected value is a literal or a call to Blender's own evaluation, compared
with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import (
    NODE_TABLE,
    RAMP_SAMPLES,
    _color_ramp_parameters,
    _rgb_curves_parameters,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_05_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
# Every non-linkable socket a caller sets: the SOCKET_ forms that are neither SOCKET_IN_ nor
# SOCKET_OUT_ (batch 5's parameters include the two ARRAY forms, which batch 1's regex misses).
PARAMETER = re.compile(r"SOCKET_(?!IN_|OUT_)[A-Z_]*\(\s*(\w+)\s*,")

# The two batch-5 rows and their vendored definitions (RGBRampNode.inc, RGBCurvesNode.inc).
DEFINITIONS = {"ShaderNodeValToRGB": "RGBRampNode", "ShaderNodeRGBCurve": "RGBCurvesNode"}
# The Cycles type, linkable inputs and outputs of each row, measured on bpy 5.2.2 (N5 step 1).
EXPECTED_ROWS = {
    "ShaderNodeValToRGB": ("rgb_ramp", ["Fac"], ["Color", "Alpha"]),
    "ShaderNodeRGBCurve": ("rgb_curves", ["Fac", "Color"], ["Color"]),
}
# The parameters of each vendored definition, by member name, in file order (N5 step 2).
EXPECTED_PARAMETERS = {
    "RGBRampNode": ["ramp", "ramp_alpha", "interpolate"],
    "RGBCurvesNode": ["curves", "min_x", "max_x", "extrapolate"],
}
# The Emission strength of both scenes (golden_batch_05_scenes.EMISSION_STRENGTH).
EMISSION_STRENGTH = 0.5


def _text(name: str) -> str:
    """The text of a vendored node definition."""
    return (NODE_DEFINE / f"{name}.inc").read_text()


def _load_batch_module():
    """``golden_batch_05_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_05_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reloaded_tree(tmp_path, builder) -> bpy.types.NodeTree:
    """Build a golden scene, write its material to ``tmp_path``, load it back and return its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


def _tables_by_length(nodes: list) -> list:
    """The exported node list with each table parameter replaced by its length.

    The full 257-entry tables are the LUT tests' job; the export tests check that each table has
    RAMP_SAMPLES entries and that its first and middle entries are the measured ones.
    """
    shrunk = []
    for cycles_type, parameters, defaults in nodes:
        parameters = {
            key: (len(value) if key in ("ramp", "ramp_alpha", "curves") else value)
            for key, value in parameters.items()
        }
        shrunk.append((cycles_type, parameters, defaults))
    return shrunk


def _fresh_node(idname: str) -> bpy.types.Node:
    """A node of ``idname`` in a new material's tree."""
    return bpy.data.materials.new(f"fresh {idname}").node_tree.nodes.new(idname)


def test_the_two_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type and the sockets of its vendored definition.

    The definitions declare more sockets than the rows name: the tables and the scalars are
    parameters (SOCKET_COLOR_ARRAY, SOCKET_FLOAT_ARRAY, SOCKET_FLOAT, SOCKET_BOOLEAN), which are not
    linkable. The parameter names are pinned here, and the getters cover their values.
    """
    for idname, (cycles, inputs, outputs) in EXPECTED_ROWS.items():
        definition = DEFINITIONS[idname]
        text = _text(definition)
        assert NODE_TYPE.search(text).group(1) == cycles
        assert SOCKET_IN.findall(text) == inputs
        assert SOCKET_OUT.findall(text) == outputs
        assert PARAMETER.findall(text) == EXPECTED_PARAMETERS[definition]
        row = NODE_TABLE[idname]
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


def test_the_color_ramp_table_is_cycles_ramp_table() -> None:
    """Ramp holds the ramp's 257 samples at i / 256 (colorramp_to_array, blender/util.h:134-150).

    On a fresh ramp the samples are the identity, ``(i / 256,) * 3`` and alpha 1.0 (N5 step 1's
    ``ramp lut is exactly i/256 True``). With one element at 0.5 of colour (0.25, 0.5, 0.75), the
    samples at 64 and 128 are measured: ``(0.125, 0.25, 0.375)`` (halfway between black and the
    element) and the element's colour itself. The linear interpolation is ramp_util.h:36-38's.
    """
    fresh = _color_ramp_parameters(_fresh_node("ShaderNodeValToRGB"))
    assert RAMP_SAMPLES == 257
    assert len(fresh["ramp"]) == 257
    assert fresh["ramp"] == tuple((i / 256.0,) * 3 for i in range(257))
    assert fresh["ramp_alpha"] == (1.0,) * 257

    node = _fresh_node("ShaderNodeValToRGB")
    element = node.color_ramp.elements.new(0.5)
    element.color = (0.25, 0.5, 0.75, 1.0)
    table = _color_ramp_parameters(node)
    assert table["ramp"][128] == (0.25, 0.5, 0.75)
    assert table["ramp"][64] == (0.125, 0.25, 0.375)
    assert table["ramp"] == tuple(
        tuple(float(c) for c in node.color_ramp.evaluate(i / 256.0)[:3]) for i in range(257)
    )


def test_the_rgb_curves_table_is_curvemapping_color_to_array() -> None:
    """Curves samples R(G(B(I(t)))) at t = min_x + i / 256 * (max_x - min_x) (util.h:218-284).

    Every entry equals the composite evaluation at its t (the getter's own expression). The five
    samples at i = 0, 64, 128, 192, 256 are pinned: identity ``0.0, 0.25, 0.5, 0.75, 1.0``, and with
    a point at (0.5, 0.25) on the first curve, the measured ``0.0, 0.08782973140478134, 0.25,
    0.5255768299102783, 1.0000001192092896`` (red channel). The point is added and ``update()``
    called by the test, because evaluate reads the cached table (N5 step 1's probe).
    """
    node = _fresh_node("ShaderNodeRGBCurve")
    mapping = node.mapping
    identity = _rgb_curves_parameters(node)["curves"]
    assert len(identity) == 257
    assert [identity[i][0] for i in (0, 64, 128, 192, 256)] == [0.0, 0.25, 0.5, 0.75, 1.0]

    mapping.curves[0].points.new(0.5, 0.25)
    mapping.update()
    table = _rgb_curves_parameters(node)["curves"]
    assert len(table) == 257
    assert [table[i][0] for i in (0, 64, 128, 192, 256)] == [
        0.0,
        0.08782973140478134,
        0.25,
        0.5255768299102783,
        1.0000001192092896,
    ]
    assert table[128] == (0.25, 0.5, 0.5)
    for i in range(257):
        t = i / (RAMP_SAMPLES - 1)
        expected = tuple(
            float(mapping.evaluate(mapping.curves[c], mapping.evaluate(mapping.curves[3], t)))
            for c in range(3)
        )
        assert table[i] == expected


def test_the_scalar_parameters_are_cycles_members() -> None:
    """Interpolate, min_x, max_x and extrapolate are Blender's settings mapped as Cycles' members.

    Interpolate is False only for CONSTANT (shader.cpp:418-419); extrapolate is True only for
    EXTRAPOLATED (shader.cpp:379). min_x and max_x are the range of all four curves: a point moved
    on the green curve (curves[1]) widens them.
    """
    ramp = _fresh_node("ShaderNodeValToRGB")
    assert _color_ramp_parameters(ramp)["interpolate"] is True
    for interpolation in ("EASE", "CARDINAL", "B_SPLINE"):
        ramp.color_ramp.interpolation = interpolation
        assert _color_ramp_parameters(ramp)["interpolate"] is True
    ramp.color_ramp.interpolation = "CONSTANT"
    assert _color_ramp_parameters(ramp)["interpolate"] is False

    curves = _fresh_node("ShaderNodeRGBCurve")
    fresh = _rgb_curves_parameters(curves)
    assert (fresh["min_x"], fresh["max_x"], fresh["extrapolate"]) == (0.0, 1.0, True)
    curves.mapping.extend = "HORIZONTAL"
    assert _rgb_curves_parameters(curves)["extrapolate"] is False

    # With use_clip on, update() clamps points to [clip_min_x, clip_max_x] = [0, 1] (measured), so
    # the widening is shown with use_clip off: the green curve's points at x = -0.25 and x = 1.5
    # survive update() and set min_x and max_x, while the red curve alone would give (0.0, 1.0).
    curves.mapping.use_clip = False
    curves.mapping.curves[1].points.new(-0.25, 0.5)
    curves.mapping.curves[1].points.new(1.5, 0.5)
    widened = _rgb_curves_parameters(curves)
    assert (widened["min_x"], widened["max_x"]) == (-0.25, 1.5)


def test_the_color_ramp_scene_exports_these_lists(tmp_path) -> None:
    """color_ramp_scene: Generated drives Fac, the ramp's colour drives the Emission's Color."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().color_ramp_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (_tables_by_length(nodes), links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("rgb_ramp", {"interpolate": True, "ramp": 257, "ramp_alpha": 257}, {}),
            ("emission", {}, {"Strength": EMISSION_STRENGTH}),
        ],
        [
            (0, "Generated", 1, "Fac"),
            (1, "Color", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    )
    table = _color_ramp_parameters(tree.nodes["ramp"])
    assert table["ramp"][0] == (0.0, 0.0, 0.0)
    assert table["ramp"][128] == (0.25, 0.5, 0.75)
    assert table["ramp"][256] == (1.0, 1.0, 1.0)


def test_the_rgb_curves_scene_exports_these_lists(tmp_path) -> None:
    """rgb_curves_scene: Generated's components drive Color through ABSOLUTE(CROSS), Fac is 1.0."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().rgb_curves_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (_tables_by_length(nodes), links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("vector_math", {"math_type": "cross_product"}, {"Vector2": (0.0, 1.0, 1.0)}),
            ("vector_math", {"math_type": "absolute"}, {}),
            (
                "rgb_curves",
                {"curves": 257, "min_x": 0.0, "max_x": 1.0, "extrapolate": True},
                {"Fac": 1.0},
            ),
            ("emission", {}, {"Strength": EMISSION_STRENGTH}),
        ],
        [
            (0, "Generated", 1, "Vector1"),
            (1, "Vector", 2, "Vector1"),
            (2, "Vector", 3, "Color"),
            (3, "Color", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    )
    curves = _rgb_curves_parameters(tree.nodes["curves"])["curves"]
    assert curves[0] == (0.0, 0.0, 0.0)
    assert curves[128] == (0.25, 0.5, 0.5)
    assert curves[256] == (1.0000001192092896, 1.0, 1.0)
