# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 29 (V1X-NODES batch 29, binding revision 3): the IES Texture row, its profile"
"parameter and
the export through ``Scene.add_ies``, on bpy 5.2.2 and the built core.

The row is checked against its vendored node definition (read from ``third_party/`` and never
written) and
the Blender sockets against the row. The export swaps the profile for an ``ies_slot`` the core
returned, and
two nodes that read equal text share one slot (correction 2 of the binding revision). Each expected
value is
a literal compared with equality.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
from _painterly import Scene
from painterly.sync.ies import ies_bytes_of
from painterly.sync.shader.export import _export_ies, export_graph, export_material
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, _ies_texture_parameters

REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
FIXTURE = REPO / "tests/data/ies/painterly_fixture.ies"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')


def _material(name: str) -> bpy.types.Material:
    """An empty node material."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    for node in list(material.node_tree.nodes):
        material.node_tree.nodes.remove(node)
    return material


def _ies_material(name: str, text_name: str, text: bytes | None = None) -> bpy.types.Material:
    """A material whose Emission's Color is an IES Texture in INTERNAL mode reading the Text"
    "``text_name``."""
    material = _material(name)
    tree = material.node_tree
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    ies = tree.nodes.new("ShaderNodeTexIES")
    ies.name = "ies"
    if text is not None:
        datablock = bpy.data.texts.new(text_name)
        datablock.write(text.decode("utf-8").rstrip("\n"))
        ies.ies = datablock
    tree.links.new(ies.outputs["Fac"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return material


def test_the_row_is_the_vendored_node_definition() -> None:
    """IESLightNode (scene/shader_nodes.cpp:1406-1421): type ``ies_light``, the linkable inputs"
    "Strength and
    Vector, the output Fac. The row lists them in Cycles' order."""
    text = (NODE_DEFINE / "IESLightNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "ies_light"
    assert SOCKET_IN.findall(text) == ["Strength", "Vector"]
    assert SOCKET_OUT.findall(text) == ["Fac"]
    row = NODE_TABLE["ShaderNodeTexIES"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "ies_light",
        ["Strength", "Vector"],
        ["Fac"],
    )


def test_the_blender_sockets_reach_the_row() -> None:
    """Blender's IES Texture has the sockets the row names: Vector and Strength in, Fac out."""
    node = _material("batch 29 sockets").node_tree.nodes.new("ShaderNodeTexIES")
    assert sorted(socket.identifier for socket in node.inputs) == ["Strength", "Vector"]
    assert [socket.identifier for socket in node.outputs] == ["Fac"]


def test_a_fresh_node_has_no_profile_and_the_socket_defaults() -> None:
    """A fresh node: no text, so the empty profile; Strength 1.0 and the zero Vector (Blender's"
    "defaults)."""
    node = _material("batch 29 fresh").node_tree.nodes.new("ShaderNodeTexIES")
    assert _ies_texture_parameters(node) == {"ies": b""}
    nodes, _ = export_graph(flatten_tree(_ies_material("batch 29 fresh graph", "unused").node_tree))
    ies_nodes = [spec for spec in nodes if spec[0] == "ies_light"]
    assert ies_nodes == [("ies_light", {"ies": b""}, {"Strength": 1.0, "Vector": (0.0, 0.0, 0.0)})]


def test_the_export_names_the_profile_by_its_slot() -> None:
    """A profile given to the core: the node exports ``ies_slot`` 0, not the bytes, and the slot is"
    "valid."""
    material = _ies_material("batch 29 slot", "batch 29 slot profile", FIXTURE.read_bytes())
    scene = Scene()
    nodes, links = export_graph(flatten_tree(material.node_tree))
    exported = _export_ies(scene, nodes)
    ies_nodes = [spec for spec in exported if spec[0] == "ies_light"]
    assert ies_nodes == [
        ("ies_light", {"ies_slot": 0}, {"Strength": 1.0, "Vector": (0.0, 0.0, 0.0)})
    ]
    assert scene.ies_is_valid(0)
    assert links


def test_an_unparsable_profile_exports_an_invalid_slot() -> None:
    """Text that does not parse takes a slot, and that slot is invalid: its node renders 100 times"
    "Strength."""
    material = _ies_material("batch 29 invalid", "batch 29 invalid profile", b"not an IES file")
    scene = Scene()
    nodes, _ = export_graph(flatten_tree(material.node_tree))
    exported = _export_ies(scene, nodes)
    (slot,) = [parameters["ies_slot"] for name, parameters, _ in exported if name == "ies_light"]
    assert not scene.ies_is_valid(slot)


def test_two_nodes_that_read_one_text_share_one_slot() -> None:
    """Correction 2 of the binding revision: the slots are shared by content, so two nodes with"
    "equal text
    export the same slot, and a different text takes the next one."""
    text = FIXTURE.read_bytes()
    material = _material("batch 29 shared")
    tree = material.node_tree
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    add = tree.nodes.new("ShaderNodeAddShader")
    emit_a = tree.nodes.new("ShaderNodeEmission")
    emit_b = tree.nodes.new("ShaderNodeEmission")
    first = tree.nodes.new("ShaderNodeTexIES")
    second = tree.nodes.new("ShaderNodeTexIES")
    other = tree.nodes.new("ShaderNodeTexIES")
    shared = bpy.data.texts.new("batch 29 shared profile")
    shared.write(text.decode("utf-8").rstrip("\n"))
    different = bpy.data.texts.new("batch 29 other profile")
    different.write("a different profile")
    first.ies = shared
    second.ies = shared
    other.ies = different
    tree.links.new(first.outputs["Fac"], emit_a.inputs["Color"])
    tree.links.new(second.outputs["Fac"], emit_b.inputs["Color"])
    tree.links.new(other.outputs["Fac"], emit_b.inputs["Strength"])
    tree.links.new(emit_a.outputs["Emission"], add.inputs[0])
    tree.links.new(emit_b.outputs["Emission"], add.inputs[1])
    tree.links.new(add.outputs["Shader"], output.inputs["Surface"])
    scene = Scene()
    nodes, _ = export_graph(flatten_tree(tree))
    exported = _export_ies(scene, nodes)
    slots = [parameters["ies_slot"] for name, parameters, _ in exported if name == "ies_light"]
    assert slots == [0, 0, 1]


def test_the_export_material_adds_the_profile_to_the_core() -> None:
    """export_material runs the profile swap, so the material's shader names the slot: a valid slot"
    "is set."""
    material = _ies_material("batch 29 material", "batch 29 material profile", FIXTURE.read_bytes())
    scene = Scene()
    index = export_material(scene, flatten_tree(material.node_tree))
    assert index == 0
    assert scene.ies_is_valid(0)


def test_each_parameter_is_read_from_the_profile_only() -> None:
    """The ``ies`` entry of the row is the profile's bytes, the only parameter a node has."""
    material = _ies_material(
        "batch 29 profile param", "batch 29 profile param", FIXTURE.read_bytes()
    )
    ies = [node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeTexIES"][0]
    assert _ies_texture_parameters(ies) == {"ies": ies_bytes_of(ies)}
    assert ies_bytes_of(ies) == FIXTURE.read_bytes()
