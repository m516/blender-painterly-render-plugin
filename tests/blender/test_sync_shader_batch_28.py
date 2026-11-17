# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 28 (V1X-NODES): the Sky Texture row, its getter and its export on bpy 5.2.2.

The row is checked against the vendored definition (read from ``third_party/`` and never written),
and the enum and the defaults against Blender's own RNA (probed on bpy 5.2.2, quoted in each test).
Every expected value is a literal compared with exact equality; no tolerance appears. The Nishita
values are dyadic, so they are exact in float32; the sun direction literals are the float32 results
of Cycles' normalize (blender/shader.cpp:1098-1099).
"""

from __future__ import annotations

import re
from pathlib import Path

import _painterly
import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, enum_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
SKY_DEFINE = (
    REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define/SkyTextureNode.inc"
)

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
TYPE_ENUM = re.compile(r'type_enum\.insert\("([a-z_]+)"')

# Probed on bpy 5.2.2: the RNA enum identifiers of sky_type, in order, and their NodeEnum names.
SKY_TYPES = ("SINGLE_SCATTERING", "MULTIPLE_SCATTERING", "PREETHAM", "HOSEK_WILKIE")
SKY_TYPE_NAMES = {
    "SINGLE_SCATTERING": "single_scattering",
    "MULTIPLE_SCATTERING": "multiple_scattering",
    "PREETHAM": "preetham",
    "HOSEK_WILKIE": "hosek_wilkie",
}
# Probed on bpy 5.2.2: a fresh ShaderNodeTexSky's members (float32 values, read back as floats).
FRESH = {
    "sky_type": "multiple_scattering",
    "sun_direction": (0.0, 0.0, 1.0),
    "turbidity": 2.200000047683716,
    "ground_albedo": 0.30000001192092896,
    "sun_disc": True,
    "sun_size": 0.009512044489383698,
    "sun_intensity": 1.0,
    "sun_elevation": 0.2617993950843811,
    "sun_rotation": 0.0,
    "altitude": 100.0,
    "air_density": 1.0,
    "aerosol_density": 1.0,
    "ozone_density": 1.0,
}
# Dyadic, so exact in float32; all distinct from FRESH and from each other, so a swap shows.
NISHITA = {
    "sun_size": 0.03125,
    "sun_intensity": 0.5,
    "sun_elevation": 0.75,
    "sun_rotation": 1.25,
    "altitude": 2048.0,
    "air_density": 1.5,
    "aerosol_density": 0.25,
    "ozone_density": 2.0,
}


def _sky(name: str) -> bpy.types.Node:
    """A new world's Sky Texture node, with the world's other nodes removed."""
    for datablock in list(bpy.data.worlds):
        if datablock.name == name:
            bpy.data.worlds.remove(datablock)
    world = bpy.data.worlds.new(name)
    world.node_tree.nodes.clear()
    return world.node_tree.nodes.new("ShaderNodeTexSky")


def _parameters(node: bpy.types.Node) -> dict[str, object]:
    return NODE_TABLE["ShaderNodeTexSky"].parameters(node)


def test_the_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type ``sky_texture``, one input ``Vector`` and the output ``Color``.

    The vendored SkyTextureNode.inc declares SOCKET_IN_POINT(vector, "Vector") and
    SOCKET_OUT_COLOR(color, "Color"), and NodeType::add("sky_texture").
    """
    text = SKY_DEFINE.read_text(encoding="utf-8")
    assert NODE_TYPE.search(text).group(1) == "sky_texture"
    assert SOCKET_IN.findall(text) == ["Vector"]
    assert SOCKET_OUT.findall(text) == ["Color"]
    row = NODE_TABLE["ShaderNodeTexSky"]
    assert (row.cycles_type, row.inputs, row.outputs) == ("sky_texture", ("Vector",), ("Color",))


def test_every_sky_type_lowercases_onto_its_node_enum_name() -> None:
    """The RNA ``sky_type`` items are the four identifiers, and each lowercases onto its NodeEnum.

    The vendored ``type_enum.insert`` names are the same four strings, so the enum is complete.
    """
    items = bpy.types.ShaderNodeTexSky.bl_rna.properties["sky_type"].enum_items
    assert [item.identifier for item in items] == list(SKY_TYPES)
    assert {item: enum_name(item) for item in SKY_TYPES} == SKY_TYPE_NAMES
    assert sorted(SKY_TYPE_NAMES.values()) == sorted(TYPE_ENUM.findall(SKY_DEFINE.read_text()))


def test_a_fresh_node_exports_blenders_defaults() -> None:
    """A fresh Sky Texture exports the defaults Blender reports (bpy 5.2.2 probe)."""
    assert _parameters(_sky("batch 28 fresh")) == FRESH


@pytest.mark.parametrize("sky_type", ["SINGLE_SCATTERING", "MULTIPLE_SCATTERING"])
def test_each_nishita_type_exports_every_member(sky_type: str) -> None:
    """A Nishita type exports every Nishita member, the sun disc off and each value distinct."""
    node = _sky(f"batch 28 nishita {sky_type}")
    node.sky_type = sky_type
    node.sun_disc = False
    for member, value in NISHITA.items():
        setattr(node, member, value)
    assert _parameters(node) == {
        **FRESH,
        **NISHITA,
        "sky_type": SKY_TYPE_NAMES[sky_type],
        "sun_disc": False,
    }


def test_the_sun_direction_is_normalized_in_float32() -> None:
    """The exported sun direction is Cycles' normalize, in float32 (blender/shader.cpp:1098-1099).

    RNA stores the vector unnormalized. (0, 0, 2) normalizes to (0, 0, 1) exactly. (0, 3, 4) has
    squared length 25 in float32, its square root is 5, and 3/5 and 4/5 round to the float32 values
    below.
    """
    node = _sky("batch 28 unit z")
    node.sun_direction = (0.0, 0.0, 2.0)
    assert _parameters(node)["sun_direction"] == (0.0, 0.0, 1.0)
    node.sun_direction = (0.0, 3.0, 4.0)
    assert _parameters(node)["sun_direction"] == (0.0, 0.6000000238418579, 0.800000011920929)


@pytest.mark.parametrize("sky_type", SKY_TYPES)
def test_a_sky_world_exports_on_the_node_path_and_the_core_takes_it(sky_type: str) -> None:
    """A world Sky Texture feeds a Background feeds the output: the export lists both, and the core
    accepts every member name the export gives (so the core takes every exported member)."""
    for datablock in list(bpy.data.worlds):
        if datablock.name == f"batch 28 world {sky_type}":
            bpy.data.worlds.remove(datablock)
    world = bpy.data.worlds.new(f"batch 28 world {sky_type}")
    tree = world.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    sky = tree.nodes.new("ShaderNodeTexSky")
    sky.sky_type = sky_type
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    # The export lists the walk from the output upstream: the Background first, then the Sky.
    assert [node[0] for node in nodes] == ["background_shader", "sky_texture"]
    assert nodes[1][1]["sky_type"] == SKY_TYPE_NAMES[sky_type]
    assert links == [(1, "Color", 0, "Color"), (0, "Background", -1, "Surface")]
    assert _painterly.Scene().add_shader(nodes, links) == 0
