# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 27 (V1X-N27): the Sky Texture row, its Preetham and Hosek-Wilkie exports and the world
path, on bpy 5.2.2. The Nishita types, which this card first left out, are exported by V1X-NODES
batch 28 (test_sync_shader_batch_28.py).

The row is checked against its vendored node definition (read from ``third_party/`` and never
written) and the Blender sockets against the row. Each parameter has its own test that changes it
and asserts the exported value moves, so a getter or swap mutant dies by name. Every expected value
is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph, export_world
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, _sky_texture_parameters

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
TYPE_ENUM = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')

# The RNA identifiers of ShaderNodeTexSky's sky_type (bpy 5.2.2, the batch's probe), in RNA order.
SKY_TYPES = ("SINGLE_SCATTERING", "MULTIPLE_SCATTERING", "PREETHAM", "HOSEK_WILKIE")
# A fresh Sky Texture: Blender's default sky_type, sun_direction, turbidity and ground_albedo.
DEFAULT_DIRECTION = (0.0, 0.0, 1.0)
DEFAULT_TURBIDITY = 2.200000047683716
DEFAULT_ALBEDO = 0.30000001192092896


def _material(name: str) -> bpy.types.Material:
    """An empty node material."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    for node in list(material.node_tree.nodes):
        material.node_tree.nodes.remove(node)
    return material


def _sky_material(name: str, sky_type: str, **settings: object) -> bpy.types.Material:
    """A material whose Emission's Color is a Sky Texture named ``"sky"`` of ``sky_type``.

    ``settings`` are the Sky Texture's properties, set by name.
    """
    material = _material(name)
    tree = material.node_tree
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    sky = tree.nodes.new("ShaderNodeTexSky")
    sky.name = "sky"
    sky.sky_type = sky_type
    for key, value in settings.items():
        setattr(sky, key, value)
    tree.links.new(sky.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return material


def _sky_nodes(material: bpy.types.Material) -> list:
    """The exported ``sky_texture`` node specs of a material (Preetham or Hosek-Wilkie)."""
    nodes, _ = export_graph(flatten_tree(material.node_tree))
    return [node for node in nodes if node[0] == "sky_texture"]


# The nine members that batch 28 added to the Sky Texture export (every member is read for every
# sky_type): a fresh node's defaults, probed on bpy 5.2.2 (test_sync_shader_batch_28.FRESH).
SKY_DEFAULTS = {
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


def _sky_parameters(material: bpy.types.Material) -> dict:
    """The parameters of the one exported Sky Texture of a material."""
    (sky,) = _sky_nodes(material)
    return sky[1]


def test_the_row_is_the_vendored_node_definition() -> None:
    """SkyTextureNode.inc: type ``sky_texture``, one linkable input (Vector), one output (Color)."""
    text = (NODE_DEFINE / "SkyTextureNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "sky_texture"
    assert SOCKET_IN.findall(text) == ["Vector"]
    assert SOCKET_OUT.findall(text) == ["Color"]
    row = NODE_TABLE["ShaderNodeTexSky"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "sky_texture",
        ["Vector"],
        ["Color"],
    )


def test_the_blender_sockets_reach_the_row() -> None:
    """Blender's Sky Texture has the sockets the row names, in the same order."""
    node = bpy.data.materials.new("batch 27 sockets").node_tree.nodes.new("ShaderNodeTexSky")
    assert [socket.identifier for socket in node.inputs] == ["Vector"]
    assert [socket.identifier for socket in node.outputs] == ["Color"]


def test_the_sky_type_enum_names_are_the_node_enum_names() -> None:
    """The four sky_type identifiers lowercase onto SkyTextureNode's four NodeEnum names."""
    text = (NODE_DEFINE / "SkyTextureNode.inc").read_text()
    assert TYPE_ENUM.findall(text) == [
        "preetham",
        "hosek_wilkie",
        "single_scattering",
        "multiple_scattering",
    ]
    node = bpy.data.materials.new("batch 27 enum").node_tree.nodes.new("ShaderNodeTexSky")
    identifiers = tuple(item.identifier for item in node.bl_rna.properties["sky_type"].enum_items)
    assert identifiers == SKY_TYPES


@pytest.mark.parametrize(
    ("sky_type", "expected"),
    [("PREETHAM", "preetham"), ("HOSEK_WILKIE", "hosek_wilkie")],
)
def test_the_sky_type_parameter(sky_type: str, expected: str) -> None:
    """Preetham and Hosek-Wilkie export as their NodeEnum names."""
    node = bpy.data.materials.new("batch 27 type").node_tree.nodes.new("ShaderNodeTexSky")
    node.sky_type = sky_type
    assert _sky_texture_parameters(node)["sky_type"] == expected


def test_the_preetham_sky_exports_these_lists() -> None:
    """A Preetham sky at turbidity 3.5 and albedo 0.25, its direction (0, 3, 4): normalized.

    3.5 and 0.25 are dyadic, so Blender's float32 properties hold them exactly, and (0, 3, 4) has
    length 5, so the normalized direction is (0, 0.6, 0.8) exactly as the division gives it.
    """
    material = _sky_material(
        "batch 27 preetham",
        "PREETHAM",
        turbidity=3.5,
        ground_albedo=0.25,
        sun_direction=(0.0, 3.0, 4.0),
    )
    nodes, links = export_graph(flatten_tree(material.node_tree))
    # The walk order puts the Emission first (index 0); its Color is linked, so it has no default.
    assert nodes == [
        ("emission", {}, {"Strength": 1.0}),
        (
            "sky_texture",
            {
                "sky_type": "preetham",
                "sun_direction": (0.0, 0.6000000238418579, 0.800000011920929),
                "turbidity": 3.5,
                "ground_albedo": 0.25,
                **SKY_DEFAULTS,
            },
            {"Vector": (0.0, 0.0, 0.0)},
        ),
    ]
    assert links == [(1, "Color", 0, "Color"), (0, "Emission", -1, "Surface")]


def test_the_hosek_wilkie_sky_exports_these_lists() -> None:
    """A Hosek-Wilkie sky at the same settings: only the sky_type name differs."""
    material = _sky_material(
        "batch 27 hosek",
        "HOSEK_WILKIE",
        turbidity=3.5,
        ground_albedo=0.25,
        sun_direction=(0.0, 3.0, 4.0),
    )
    nodes, links = export_graph(flatten_tree(material.node_tree))
    assert nodes[1] == (
        "sky_texture",
        {
            "sky_type": "hosek_wilkie",
            "sun_direction": (0.0, 0.6000000238418579, 0.800000011920929),
            "turbidity": 3.5,
            "ground_albedo": 0.25,
            **SKY_DEFAULTS,
        },
        {"Vector": (0.0, 0.0, 0.0)},
    )
    assert links == [(1, "Color", 0, "Color"), (0, "Emission", -1, "Surface")]


@pytest.mark.parametrize(
    ("key", "changed"),
    [
        ("sky_type", ("HOSEK_WILKIE", "PREETHAM")),
        ("turbidity", (3.5, 2.0)),
        ("ground_albedo", (0.25, 0.5)),
        ("sun_direction", ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))),
    ],
)
def test_each_parameter_changes_the_exported_value(
    key: str, changed: tuple[object, object]
) -> None:
    """Each of the four parameters moves the exported value when it changes (no swap, no fixed)."""
    setting, other = changed
    if key == "sky_type":
        base = _sky_parameters(_sky_material("batch 27 base type", setting))
        moved = _sky_parameters(_sky_material("batch 27 moved type", other))
    else:
        base = _sky_parameters(_sky_material("batch 27 base", "PREETHAM", **{key: other}))
        moved = _sky_parameters(_sky_material("batch 27 moved", "PREETHAM", **{key: setting}))
    assert base[key] != moved[key]


def test_the_direction_is_normalized_not_dropped() -> None:
    """Cycles normalizes sun_direction (shader.cpp:1096-1099): a length-2 vector exports as unit."""
    material = _sky_material("batch 27 unit", "PREETHAM", sun_direction=(0.0, 0.0, 2.0))
    assert _sky_parameters(material)["sun_direction"] == (0.0, 0.0, 1.0)


def test_the_default_sky_is_a_nishita_sky() -> None:
    """A fresh Sky Texture is MULTIPLE_SCATTERING (Blender's default), a Nishita sky (batch 28)."""
    node = bpy.data.materials.new("batch 27 default").node_tree.nodes.new("ShaderNodeTexSky")
    assert node.sky_type == "MULTIPLE_SCATTERING"
    assert tuple(node.sun_direction) == DEFAULT_DIRECTION
    assert node.turbidity == pytest.approx(DEFAULT_TURBIDITY)
    assert node.ground_albedo == pytest.approx(DEFAULT_ALBEDO)


def _world_with_sky(name: str, sky_type: str) -> bpy.types.World:
    """A world whose Background Color is a Sky Texture of ``sky_type`` (the common case)."""
    world = bpy.data.worlds.new(name)
    world.use_nodes = True
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    sky = tree.nodes.new("ShaderNodeTexSky")
    sky.sky_type = sky_type
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    return world


class _FakeCore:
    """A recording fake of ``_painterly.Scene``'s shader methods (the calls made)."""

    def __init__(self) -> None:
        self.shaders: list[list] = []
        self.background: int | None = None

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.shaders.append(nodes)
        return len(self.shaders) - 1

    def set_background_shader(self, shader: int) -> None:
        self.background = shader


def test_a_world_sky_exports_through_the_world_path() -> None:
    """A Preetham sky linked to Background Color is exported by export_world, with no warning."""
    world = _world_with_sky("batch 27 world preetham", "PREETHAM")
    flat = flatten_tree(world.node_tree)
    core = _FakeCore()
    export_world(core, flat)
    assert core.background == 0
    (nodes,) = core.shaders
    sky = [node for node in nodes if node[0] == "sky_texture"]
    assert [node[1]["sky_type"] for node in sky] == ["preetham"]
    assert [node[0] for node in nodes] == ["background_shader", "sky_texture"]
