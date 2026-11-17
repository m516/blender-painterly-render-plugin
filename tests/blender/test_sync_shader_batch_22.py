# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""NODES-batch-22 (V1X-NODES-22): the six nodes Cycles 5.2.2 drops, on bpy 5.2.2.

Script, Squeeze Value, Line Style Output, UV Along Stroke, Light Output and AOV Output have no row.
A material that reaches one of them still exports on the node path (not the constant fallback): the
node is absent from the export, its links are dropped, a consumer keeps its socket default, and
each node warns once. Cycles drops them the same way (intern/cycles/blender/shader.cpp:1449-1452).
Every expected value is a literal compared with equality.
"""

from __future__ import annotations

import bpy
import pytest
from painterly.sync.material import material_lobes
from painterly.sync.shader.export import eevee_only_messages, export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import (
    CYCLES_DROPPED_NODES,
    DROPPED_NODES,
    EEVEE_ONLY_NODES,
    NODE_TABLE,
    PainterlyUnknownNode,
    cycles_type,
)

# The six nodes of this card, by idname (the keys of CYCLES_DROPPED_NODES).
SIX = (
    "ShaderNodeScript",
    "ShaderNodeSqueeze",
    "ShaderNodeOutputLineStyle",
    "ShaderNodeUVAlongStroke",
    "ShaderNodeOutputLight",
    "ShaderNodeOutputAOV",
)
# Principled BSDF's Roughness default in Blender 5.2.2 (the socket's own default_value).
PRINCIPLED_ROUGHNESS_DEFAULT = 0.5


def _material_tree(name: str):
    """A new material with an empty node tree and one Cycles output node.

    Returns:
        ``(material, tree, output)``.
    """
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    return material, tree, output


def _emission_surface(tree, output):
    """An Emission into the output's Surface; the Emission node."""
    emission = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return emission


def _kinds(nodes) -> list[str]:
    """The Cycles type names of an exported node list, in order."""
    return [cycles_type_name for cycles_type_name, _, _ in nodes]


def test_the_six_are_dropped_and_disjoint_from_the_rows() -> None:
    """The six idnames are CYCLES_DROPPED_NODES keys, with no row and no EEVEE-only entry."""
    assert set(SIX) <= set(CYCLES_DROPPED_NODES)
    assert set(CYCLES_DROPPED_NODES) == set(SIX)
    assert not set(CYCLES_DROPPED_NODES) & set(NODE_TABLE)
    assert not set(CYCLES_DROPPED_NODES) & set(EEVEE_ONLY_NODES)
    assert set(DROPPED_NODES) == set(SIX) | set(EEVEE_ONLY_NODES)


@pytest.mark.parametrize("idname", SIX)
def test_each_dropped_node_exports_on_the_node_path(idname: str) -> None:
    """A material with the node reached by the output exports; the node is absent from the list."""
    _, tree, output = _material_tree(f"drop_{idname}")
    dropped = tree.nodes.new(idname)
    emission = _emission_surface(tree, output)
    # The dropped node joins the reached graph only through a link into the Emission, if it has an
    # output; a sink node (Script, Line Style, Light, AOV) is unreached, and the export still runs.
    for socket in dropped.outputs:
        if socket.type == "VALUE":
            tree.links.new(socket, emission.inputs["Strength"])
            break
    nodes, links = export_graph(flatten_tree(tree))
    assert "emission" in _kinds(nodes)
    assert len(nodes) == 1
    assert links == [(0, "Emission", -1, "Surface")]


@pytest.mark.parametrize("idname", SIX)
def test_each_dropped_node_gives_the_material_the_node_path_not_the_fallback(idname: str) -> None:
    """The material's lobes come from the node path: the dropped node raises nothing."""
    material, tree, output = _material_tree(f"path_{idname}")
    tree.nodes.new(idname)
    _emission_surface(tree, output)
    messages: list[str] = []
    _, emission = material_lobes(material, messages.append)
    # The Emission's default colour (1, 1, 1) reaches the material: the node path, not black.
    assert emission == (1.0, 1.0, 1.0)
    assert not any("constant values instead" in message for message in messages)


def test_a_squeeze_link_into_principled_roughness_is_dropped_and_the_default_is_used() -> None:
    """Squeeze Value → Principled Roughness: the Squeeze and its link vanish; Roughness is 0.5."""
    _, tree, output = _material_tree("squeeze_roughness")
    squeeze = tree.nodes.new("ShaderNodeSqueeze")
    principled = tree.nodes.new("ShaderNodeBsdfPrincipled")
    tree.links.new(squeeze.outputs["Value"], principled.inputs["Roughness"])
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert _kinds(nodes) == [cycles_type("ShaderNodeBsdfPrincipled")]
    _, _, defaults = nodes[0]
    assert defaults["Roughness"] == PRINCIPLED_ROUGHNESS_DEFAULT
    assert links == [(0, "BSDF", -1, "Surface")]


def test_a_uv_along_stroke_link_into_principled_normal_is_dropped() -> None:
    """UV Along Stroke UV → Principled Normal: the node and its link vanish, the BSDF stays."""
    _, tree, output = _material_tree("uv_along_stroke")
    stroke = tree.nodes.new("ShaderNodeUVAlongStroke")
    principled = tree.nodes.new("ShaderNodeBsdfPrincipled")
    tree.links.new(stroke.outputs["UV"], principled.inputs["Normal"])
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert _kinds(nodes) == [cycles_type("ShaderNodeBsdfPrincipled")]
    assert links == [(0, "BSDF", -1, "Surface")]


def test_an_aov_output_leaves_the_surface_unchanged() -> None:
    """An AOV Output fed by an RGB node next to the surface: the surface's export is the same as
    without the AOV Output, and the RGB node (reached only through the AOV) is not exported."""
    _, tree, output = _material_tree("aov_unaffected")
    _emission_surface(tree, output)
    aov = tree.nodes.new("ShaderNodeOutputAOV")
    rgb = tree.nodes.new("ShaderNodeRGB")
    tree.links.new(rgb.outputs["Color"], aov.inputs["Color"])
    assert export_graph(flatten_tree(tree)) == (
        [("emission", {}, {"Color": (1.0, 1.0, 1.0), "Strength": 1.0})],
        [(0, "Emission", -1, "Surface")],
    )


def test_a_script_node_is_dropped_and_leaves_the_surface_unchanged() -> None:
    """A Script node (no sockets without a script) beside an Emission: only the Emission exports."""
    _, tree, output = _material_tree("script_beside")
    _emission_surface(tree, output)
    tree.nodes.new("ShaderNodeScript")
    nodes, links = export_graph(flatten_tree(tree))
    assert _kinds(nodes) == ["emission"]
    assert links == [(0, "Emission", -1, "Surface")]


def test_a_dropped_node_inside_a_group_is_dropped_too() -> None:
    """A Squeeze inside a group, feeding the group's Emission: the group is flattened and the
    Squeeze and its link are dropped, so the Emission keeps its Strength default."""
    _, tree, output = _material_tree("squeeze_in_group")
    group = bpy.data.node_groups.new("squeeze_group", "ShaderNodeTree")
    group.interface.new_socket(name="Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    inner_out = group.nodes.new("NodeGroupOutput")
    inner_emission = group.nodes.new("ShaderNodeEmission")
    inner_squeeze = group.nodes.new("ShaderNodeSqueeze")
    group.links.new(inner_squeeze.outputs["Value"], inner_emission.inputs["Strength"])
    group.links.new(inner_emission.outputs["Emission"], inner_out.inputs["Shader"])
    group_node = tree.nodes.new("ShaderNodeGroup")
    group_node.node_tree = group
    tree.links.new(group_node.outputs[0], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert _kinds(nodes) == ["emission"]
    assert nodes[0][2]["Strength"] == 1.0
    assert links == [(0, "Emission", -1, "Surface")]


def test_an_unrelated_unknown_node_still_falls_back() -> None:
    """An Ambient Occlusion (no row until card 30; IES Texture has one since NODES-batch-29)"
    "feeding"
    "the surface still
    raises: only the dropped nodes are exempt."""
    _, tree, output = _material_tree("ies_still_unknown")
    ao = tree.nodes.new("ShaderNodeAmbientOcclusion")
    emission = _emission_surface(tree, output)
    tree.links.new(ao.outputs["AO"], emission.inputs["Color"])
    with pytest.raises(PainterlyUnknownNode):
        export_graph(flatten_tree(tree))


def test_each_dropped_node_gets_one_warning() -> None:
    """Six dropped nodes give six warnings, each naming its node and its idname, and the AOV
    Output's names its AOV pass."""
    _, tree, output = _material_tree("six_warnings")
    _emission_surface(tree, output)
    for idname in SIX:
        node = tree.nodes.new(idname)
        node.name = idname.removeprefix("ShaderNode")
    messages = eevee_only_messages(flatten_tree(tree))
    assert len(messages) == len(SIX)
    for idname in SIX:
        assert sum(idname in message for message in messages) == 1
    assert sum("not in Cycles' SVM" in m for m in messages) == 5
    assert sum("its AOV pass is not written; the surface is unaffected" in m for m in messages) == 1


def test_each_warning_text_is_its_own_dropped_node_text() -> None:
    """The warning of a dropped node is CYCLES_DROPPED_NODES' text, not an EEVEE one."""
    _, tree, output = _material_tree("warning_text")
    _emission_surface(tree, output)
    node = tree.nodes.new("ShaderNodeSqueeze")
    node.name = "Squeeze"
    (message,) = eevee_only_messages(flatten_tree(tree))
    text = CYCLES_DROPPED_NODES["ShaderNodeSqueeze"]
    assert text
    assert message == f"Painterly: the node 'Squeeze' (ShaderNodeSqueeze) is {text}"
    assert "EEVEE-only" not in message
