# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The v2 closure warnings (V1X-V2WARN, SPEC §6 "Blender extras", ruling D10 and M2).

Hair, subsurface and true volumes are not rendered in v1.x. :func:`deferred_closure_messages` says
so once per material and rule, naming the first node of its kind; :class:`MaterialTable` records
those messages on the node path and on the constant fallback. Each expected message is a literal
built from the module's templates, compared with exact equality.
"""

from __future__ import annotations

import bpy
import pytest
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader.export import (
    HAIR_DEFERRED_MESSAGE,
    SUBSURFACE_DEFERRED_MESSAGE,
    SUBSURFACE_WEIGHT_DEFERRED_MESSAGE,
    VOLUME_DEFERRED_MESSAGE,
    deferred_closure_messages,
)
from painterly.sync.shader.flatten import flatten_tree


def _material(name: str) -> bpy.types.Material:
    """A new material with its default nodes removed and an empty Material Output.

    An earlier test's material of the same name is removed first, so the name is not suffixed.
    """
    if name in bpy.data.materials:
        bpy.data.materials.remove(bpy.data.materials[name])
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    tree.nodes.new("ShaderNodeOutputMaterial").name = "output"
    return material


def _output(material: bpy.types.Material) -> bpy.types.Node:
    return material.node_tree.nodes["output"]


def _surface(material: bpy.types.Material, idname: str, name: str = "closure") -> bpy.types.Node:
    """A node of ``idname`` linked to the Surface input."""
    node = material.node_tree.nodes.new(idname)
    node.name = name
    material.node_tree.links.new(node.outputs[0], _output(material).inputs["Surface"])
    return node


def _flat(material: bpy.types.Material):
    return flatten_tree(material.node_tree)


def _messages(material: bpy.types.Material) -> list[str]:
    return deferred_closure_messages(_flat(material), material.name)


def test_a_plain_principled_material_has_no_message() -> None:
    """A Principled BSDF with no subsurface weight and no v2 closure warns nothing."""
    material = _material("plain")
    _surface(material, "ShaderNodeBsdfPrincipled")
    assert _messages(material) == []


@pytest.mark.parametrize("idname", ["ShaderNodeBsdfHair", "ShaderNodeBsdfHairPrincipled"])
def test_a_hair_bsdf_in_the_surface_warns_naming_the_node(idname: str) -> None:
    """Each Hair BSDF warns that hair is not rendered and names its node and material."""
    material = _material("hair_mat")
    _surface(material, idname, name="hair")
    assert _messages(material) == [HAIR_DEFERRED_MESSAGE.format(material="hair_mat", node="hair")]


def test_a_subsurface_scattering_node_warns_naming_the_node() -> None:
    """A Subsurface Scattering node in the surface graph warns once, with its fallback."""
    material = _material("sss_mat")
    _surface(material, "ShaderNodeSubsurfaceScattering", name="sss")
    assert _messages(material) == [
        SUBSURFACE_DEFERRED_MESSAGE.format(material="sss_mat", node="sss")
    ]


def test_a_principled_with_zero_subsurface_weight_warns_nothing() -> None:
    """A Principled whose Subsurface Weight is 0 and unlinked is not subsurface."""
    material = _material("zero_sss")
    principled = _surface(material, "ShaderNodeBsdfPrincipled")
    principled.inputs["Subsurface Weight"].default_value = 0.0
    assert _messages(material) == []


def test_a_principled_with_a_non_zero_subsurface_weight_warns() -> None:
    """A Principled with a non-zero Subsurface Weight warns naming it, as its diffuse limit."""
    material = _material("weighted_sss")
    principled = _surface(material, "ShaderNodeBsdfPrincipled", name="principled")
    principled.inputs["Subsurface Weight"].default_value = 0.5
    assert _messages(material) == [
        SUBSURFACE_WEIGHT_DEFERRED_MESSAGE.format(material="weighted_sss", node="principled")
    ]


def test_a_principled_with_a_linked_subsurface_weight_warns() -> None:
    """A linked Subsurface Weight is subsurface whatever its default value is."""
    material = _material("linked_sss")
    principled = _surface(material, "ShaderNodeBsdfPrincipled", name="principled")
    value = material.node_tree.nodes.new("ShaderNodeValue")
    value.name = "weight"
    material.node_tree.links.new(value.outputs[0], principled.inputs["Subsurface Weight"])
    assert _messages(material) == [
        SUBSURFACE_WEIGHT_DEFERRED_MESSAGE.format(material="linked_sss", node="principled")
    ]


@pytest.mark.parametrize(
    "idname",
    [
        "ShaderNodeVolumeScatter",
        "ShaderNodeVolumeAbsorption",
        "ShaderNodeVolumeCoefficients",
        "ShaderNodeVolumePrincipled",
    ],
)
def test_a_volume_node_on_a_linked_surface_warns(idname: str) -> None:
    """Each volume node linked to the Volume input of a material with a linked Surface warns."""
    material = _material("volume_mat")
    _surface(material, "ShaderNodeBsdfDiffuse", name="diffuse")
    volume = material.node_tree.nodes.new(idname)
    volume.name = "vol"
    material.node_tree.links.new(volume.outputs[0], _output(material).inputs["Volume"])
    assert _messages(material) == [
        VOLUME_DEFERRED_MESSAGE.format(material="volume_mat", node="vol")
    ]


def test_a_volume_only_material_has_no_v2_message() -> None:
    """A material whose Surface is unlinked is a volume boundary (D6), not this card's warning."""
    material = _material("volume_only")
    volume = material.node_tree.nodes.new("ShaderNodeVolumeScatter")
    volume.name = "vol"
    material.node_tree.links.new(volume.outputs[0], _output(material).inputs["Volume"])
    assert _messages(material) == []


def test_two_hair_nodes_give_one_message_naming_the_first() -> None:
    """Two hair nodes in one material warn once, naming the first in node order."""
    material = _material("two_hair")
    first = _surface(material, "ShaderNodeBsdfHair", name="first_hair")
    mix = material.node_tree.nodes.new("ShaderNodeMixShader")
    mix.name = "mix"
    second = material.node_tree.nodes.new("ShaderNodeBsdfHairPrincipled")
    second.name = "second_hair"
    material.node_tree.links.new(first.outputs[0], mix.inputs[1])
    material.node_tree.links.new(second.outputs[0], mix.inputs[2])
    material.node_tree.links.new(mix.outputs[0], _output(material).inputs["Surface"])
    messages = _messages(material)
    assert len(messages) == 1
    assert messages == [HAIR_DEFERRED_MESSAGE.format(material="two_hair", node="first_hair")]


class _RecordingScene:
    """A ``_painterly.Scene`` stand-in that only counts materials; the node path is not reached."""

    def __init__(self) -> None:
        self.materials = 0

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.materials += 1
        return self.materials - 1


def test_a_hair_material_warns_through_the_constant_fallback_once() -> None:
    """The hair material takes the constant fallback (no row for hair); its v2 message is recorded
    once in the stats, with the fallback's own warning, and a second request adds nothing."""
    material = _material("hair_fallback")
    _surface(material, "ShaderNodeBsdfHair", name="hair")
    stats = SyncStats()
    table = MaterialTable(_RecordingScene(), warn=lambda message: None, stats=stats)
    table.material_index_of(material)
    table.material_index_of(material)
    deferred = [
        message
        for message in stats.warnings
        if message.startswith("Painterly: hair_fallback: hair")
    ]
    assert deferred == [HAIR_DEFERRED_MESSAGE.format(material="hair_fallback", node="hair")]
    assert len(stats.warnings) == 2


def test_each_rule_message_is_the_literal_text() -> None:
    """The three messages, written out: the material and node names, then the fallback."""
    hair = _material("lit_hair")
    _surface(hair, "ShaderNodeBsdfHair", name="hair")
    assert _messages(hair) == [
        "Painterly: lit_hair: hair is not rendered in v1.x; the hair node 'hair' is a hair "
        "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
    ]
    sss = _material("lit_sss")
    _surface(sss, "ShaderNodeSubsurfaceScattering", name="sss")
    assert _messages(sss) == [
        "Painterly: lit_sss: subsurface is not rendered in v1.x; the node 'sss' is a subsurface "
        "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
    ]
    volume = _material("lit_volume")
    _surface(volume, "ShaderNodeBsdfDiffuse", name="diffuse")
    node = volume.node_tree.nodes.new("ShaderNodeVolumeScatter")
    node.name = "vol"
    volume.node_tree.links.new(node.outputs[0], _output(volume).inputs["Volume"])
    assert _messages(volume) == [
        "Painterly: lit_volume: the volume is not rendered in v1.x; the node 'vol' is a volume "
        "closure, so the material uses constant values instead of its node graph (v2, SPEC §6)"
    ]


def test_a_volume_node_behind_an_add_shader_warns() -> None:
    """A Volume Scatter reached through an Add Shader on the Volume input warns, naming it."""
    material = _material("add_volume")
    _surface(material, "ShaderNodeBsdfDiffuse", name="diffuse")
    add = material.node_tree.nodes.new("ShaderNodeAddShader")
    add.name = "add"
    scatter = material.node_tree.nodes.new("ShaderNodeVolumeScatter")
    scatter.name = "scatter"
    absorb = material.node_tree.nodes.new("ShaderNodeVolumeAbsorption")
    absorb.name = "absorb"
    material.node_tree.links.new(scatter.outputs[0], add.inputs[0])
    material.node_tree.links.new(absorb.outputs[0], add.inputs[1])
    material.node_tree.links.new(add.outputs[0], _output(material).inputs["Volume"])
    assert _messages(material) == [
        VOLUME_DEFERRED_MESSAGE.format(material="add_volume", node="scatter")
    ]


@pytest.mark.parametrize(
    ("idname", "message"),
    [
        ("ShaderNodeBsdfHair", HAIR_DEFERRED_MESSAGE),
        ("ShaderNodeSubsurfaceScattering", SUBSURFACE_DEFERRED_MESSAGE),
    ],
)
def test_a_closure_behind_an_add_shader_warns(idname: str, message: str) -> None:
    """A hair or subsurface node behind an Add Shader in the surface graph warns, naming it."""
    material = _material("add_surface")
    add = material.node_tree.nodes.new("ShaderNodeAddShader")
    add.name = "add"
    closure = material.node_tree.nodes.new(idname)
    closure.name = "closure"
    diffuse = material.node_tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.name = "diffuse"
    material.node_tree.links.new(closure.outputs[0], add.inputs[0])
    material.node_tree.links.new(diffuse.outputs[0], add.inputs[1])
    material.node_tree.links.new(add.outputs[0], _output(material).inputs["Surface"])
    assert _messages(material) == [message.format(material="add_surface", node="closure")]


def test_a_hair_inside_a_node_group_warns_naming_the_node() -> None:
    """A hair BSDF inside a node group, reached after flattening, warns naming the node inside."""
    group = bpy.data.node_groups.new("v2warnb_group", "ShaderNodeTree")
    group.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    group.nodes.new("NodeGroupInput")
    inner_out = group.nodes.new("NodeGroupOutput")
    hair = group.nodes.new("ShaderNodeBsdfHair")
    hair.name = "inner_hair"
    group.links.new(hair.outputs[0], inner_out.inputs[0])
    material = _material("group_hair")
    instance = material.node_tree.nodes.new("ShaderNodeGroup")
    instance.node_tree = group
    material.node_tree.links.new(instance.outputs[0], _output(material).inputs["Surface"])
    # The flat name is the instance's name, a slash, then the node's name (flatten_tree's rule 1).
    assert _messages(material) == [
        HAIR_DEFERRED_MESSAGE.format(material="group_hair", node="Group/inner_hair")
    ]


def test_a_principled_weight_on_a_falling_back_material_is_not_called_diffuse() -> None:
    """A material that also has a hair node takes the constant fallback, so its Principled's
    subsurface is reported as the fallback's, not as its diffuse limit."""
    material = _material("mixed_fallback")
    principled = material.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
    principled.name = "principled"
    principled.inputs["Subsurface Weight"].default_value = 0.5
    hair = material.node_tree.nodes.new("ShaderNodeBsdfHair")
    hair.name = "hair"
    mix = material.node_tree.nodes.new("ShaderNodeMixShader")
    material.node_tree.links.new(principled.outputs[0], mix.inputs[1])
    material.node_tree.links.new(hair.outputs[0], mix.inputs[2])
    material.node_tree.links.new(mix.outputs[0], _output(material).inputs["Surface"])
    assert _messages(material) == [
        HAIR_DEFERRED_MESSAGE.format(material="mixed_fallback", node="hair"),
        SUBSURFACE_DEFERRED_MESSAGE.format(material="mixed_fallback", node="principled"),
    ]
