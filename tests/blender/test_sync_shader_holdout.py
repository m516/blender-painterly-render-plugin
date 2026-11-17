# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""V1X-HOLDOUT (D7, SPEC §6): the Holdout row and the EEVEE-only nodes, on bpy 5.2.2.

A Holdout exports as its closure ``holdout`` with no parameter and no default. The two EEVEE-only
nodes (Specular BSDF, Shader to RGB) are absent from the export and their links are dropped, as
Cycles drops them (intern/cycles/blender/shader.cpp:1449-1452). A consumer whose link was dropped
keeps its socket default (Shader to RGB into Emission Color gives the default white). Each
EEVEE-only node warns once. Every expected value is a literal compared with equality.
"""

from __future__ import annotations

import bpy
from painterly.sync.material import material_lobes
from painterly.sync.shader.export import eevee_only_messages, export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import EEVEE_ONLY_NODES, NODE_TABLE, socket_name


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


def test_the_holdout_row_and_the_eevee_only_nodes_are_disjoint() -> None:
    """Holdout has a row with its closure output and no input; the EEVEE-only idnames have none."""
    row = NODE_TABLE["ShaderNodeHoldout"]
    assert (row.cycles_type, row.inputs, row.outputs) == ("holdout", (), ("Holdout",))
    assert row.parameters is None
    assert socket_name("ShaderNodeHoldout", "Holdout", "out") == "Holdout"
    assert set(EEVEE_ONLY_NODES) == {"ShaderNodeEeveeSpecular", "ShaderNodeShaderToRGB"}
    assert not set(EEVEE_ONLY_NODES) & set(NODE_TABLE)


def test_a_holdout_exports_as_its_closure_with_no_parameter() -> None:
    """Holdout → Surface: one ``holdout`` node, no parameter or default, one link to the output."""
    _, tree, output = _material_tree("holdout_only")
    holdout = tree.nodes.new("ShaderNodeHoldout")
    tree.links.new(holdout.outputs["Holdout"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes == [("holdout", {}, {})]
    assert links == [(0, "Holdout", -1, "Surface")]


def test_shader_to_rgb_drops_its_link_and_the_emission_takes_its_default() -> None:
    """Diffuse → Shader to RGB → Emission Color: the EEVEE node and both its links vanish, and the
    Emission keeps its Color default (1, 1, 1), as Cycles renders it (1.0)."""
    _, tree, output = _material_tree("shader_to_rgb")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    to_rgb = tree.nodes.new("ShaderNodeShaderToRGB")
    emission = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(diffuse.outputs["BSDF"], to_rgb.inputs["Shader"])
    tree.links.new(to_rgb.outputs["Color"], emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    kinds = [cycles_type for cycles_type, _, _ in nodes]
    assert "shader_to_rgb" not in kinds
    emission_index = kinds.index("emission")
    emission_spec = nodes[emission_index]
    assert emission_spec[2]["Color"] == (1.0, 1.0, 1.0)
    assert emission_spec[2]["Strength"] == 1.0
    assert links == [(emission_index, "Emission", -1, "Surface")]


def test_eevee_specular_into_the_surface_leaves_the_surface_unlinked() -> None:
    """EEVEE Specular → Surface: the node is absent and the surface has no link (black)."""
    _, tree, output = _material_tree("eevee_specular")
    specular = tree.nodes.new("ShaderNodeEeveeSpecular")
    tree.links.new(specular.outputs["BSDF"], output.inputs["Surface"])
    assert export_graph(flatten_tree(tree)) == ([], [])


def test_each_eevee_only_node_gets_one_message() -> None:
    """Three EEVEE-only nodes give three messages, each naming its node as EEVEE-only."""
    _, tree, output = _material_tree("eevee_messages")
    specular = tree.nodes.new("ShaderNodeEeveeSpecular")
    to_rgb = tree.nodes.new("ShaderNodeShaderToRGB")
    second = tree.nodes.new("ShaderNodeShaderToRGB")
    specular.name = "Spec"
    to_rgb.name = "ToRGB"
    second.name = "ToRGB2"
    tree.links.new(specular.outputs["BSDF"], output.inputs["Surface"])
    messages = eevee_only_messages(flatten_tree(tree))
    assert len(messages) == 3
    assert [m.split("'")[1] for m in messages] == ["Spec", "ToRGB", "ToRGB2"]
    assert all("EEVEE-only: Cycles does not sync it" in m for m in messages)


def test_a_holdout_in_the_constant_mapping_is_black_with_one_warning() -> None:
    """The constant mapping has no holdout: Holdout → Surface gives one black diffuse lobe and no
    emission, with one warning."""
    material, tree, output = _material_tree("holdout_constant")
    holdout = tree.nodes.new("ShaderNodeHoldout")
    tree.links.new(holdout.outputs["Holdout"], output.inputs["Surface"])
    messages: list[str] = []
    lobes, emission = material_lobes(material, messages.append)
    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert emission == (0.0, 0.0, 0.0)
    assert len(messages) == 1
    assert "renders black" in messages[0]
