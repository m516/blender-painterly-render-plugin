# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The shader node tree flattener (B7, ``sync/shader/flatten.py``) on bpy 5.2.2.

Each test builds its own tree in a fresh material or world, names every node it creates, and
compares the flat graph with an expected value written as a literal: the node list in walk order as
``(idname, name)`` pairs, and the sorted links as ``(from_node, from_socket, to_node, to_socket)``.
Nothing is rendered and nothing is written to disk.
"""

from __future__ import annotations

import bpy
import pytest
from painterly.sync.shader.flatten import (
    FlattenedTree,
    PainterlyUnsupportedNode,
    flatten_tree,
    reached_nodes,
    zone_of,
)


def _tree(name: str) -> bpy.types.NodeTree:
    """A fresh material's node tree, emptied."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    return tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _plain_nodes(tree: bpy.types.NodeTree) -> dict[str, bpy.types.Node]:
    """The plain fixture's nodes: output, coords, scale, bsdf."""
    return {
        "output": _node(tree, "ShaderNodeOutputMaterial", "output"),
        "coords": _node(tree, "ShaderNodeTexCoord", "coords"),
        "scale": _node(tree, "ShaderNodeMath", "scale"),
        "bsdf": _node(tree, "ShaderNodeBsdfDiffuse", "bsdf"),
    }


def _plain_tree(name: str) -> dict[str, bpy.types.Node]:
    """The plain fixture's nodes, with its three links: coords → scale → bsdf → output."""
    tree = _tree(name)
    nodes = _plain_nodes(tree)
    tree.links.new(nodes["coords"].outputs["Object"], nodes["scale"].inputs["Value"])
    tree.links.new(nodes["scale"].outputs["Value"], nodes["bsdf"].inputs["Color"])
    tree.links.new(nodes["bsdf"].outputs["BSDF"], nodes["output"].inputs["Surface"])
    return nodes


def _socket(node: bpy.types.Node, identifier: str, *, output: bool = False) -> bpy.types.NodeSocket:
    """The socket of a node with an identifier; a Mix node indexes its sockets by type, not name."""
    sockets = node.outputs if output else node.inputs
    return next(s for s in sockets if s.identifier == identifier)


def _graph(flat: FlattenedTree) -> tuple[list[tuple[str, str]], list[tuple[int, str, int, str]]]:
    """The comparable form of a flat graph: (idname, name) per node, and sorted link tuples."""
    return (
        [(node.idname, node.name) for node in flat.nodes],
        sorted((x.from_node, x.from_socket, x.to_node, x.to_socket) for x in flat.links),
    )


def _interface_group(name: str) -> bpy.types.NodeTree:
    """A group with a float input (Fac) and a float output (Value), built empty.

    Each direction also has an unused float socket created first, so the used socket is not at
    index 0 of its side: a lookup by position would pick the unused socket and fail the tests.
    """
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    group.interface.new_socket("Unused in", in_out="INPUT", socket_type="NodeSocketFloat")
    group.interface.new_socket("Fac", in_out="INPUT", socket_type="NodeSocketFloat")
    group.interface.new_socket("Unused out", in_out="OUTPUT", socket_type="NodeSocketFloat")
    group.interface.new_socket("Value", in_out="OUTPUT", socket_type="NodeSocketFloat")
    return group


def _shade_group(name: str) -> bpy.types.NodeTree:
    """Group ``shade``: NodeGroupInput → math.0 → NodeGroupOutput, with math named ``math``."""
    group = _interface_group(name)
    group_input = group.nodes.new("NodeGroupInput")
    group_output = group.nodes.new("NodeGroupOutput")
    math = group.nodes.new("ShaderNodeMath")
    math.name = "math"
    group.links.new(group_input.outputs["Fac"], math.inputs[0])
    group.links.new(math.outputs[0], group_output.inputs["Value"])
    return group


def _group_instance(
    tree: bpy.types.NodeTree, name: str, group: bpy.types.NodeTree
) -> bpy.types.Node:
    instance = _node(tree, "ShaderNodeGroup", name)
    instance.node_tree = group
    return instance


def _group_tree(name: str) -> dict[str, bpy.types.Node]:
    """The group fixture's top tree: output, shade (group ``shade``), coords and bsdf."""
    tree = _tree(name)
    group = _shade_group(f"{name}-shade")
    nodes = {
        "output": _node(tree, "ShaderNodeOutputMaterial", "output"),
        "shade": _group_instance(tree, "shade", group),
        "coords": _node(tree, "ShaderNodeTexCoord", "coords"),
        "bsdf": _node(tree, "ShaderNodeBsdfDiffuse", "bsdf"),
    }
    tree.links.new(nodes["coords"].outputs["Object"], nodes["shade"].inputs["Fac"])
    tree.links.new(nodes["shade"].outputs["Value"], nodes["bsdf"].inputs["Color"])
    tree.links.new(nodes["bsdf"].outputs["BSDF"], nodes["output"].inputs["Surface"])
    return nodes


def test_a_plain_tree_flattens_to_its_own_nodes_and_links() -> None:
    nodes = _plain_tree("b7-plain")
    flat = flatten_tree(nodes["output"].id_data)
    assert _graph(flat) == (
        [
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeMath", "scale"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Object", 1, "Value"), (1, "Value", 2, "Color"), (2, "BSDF", -1, "Surface")],
    )
    assert flat.output_idname == "ShaderNodeOutputMaterial"


def test_a_reroute_is_removed() -> None:
    tree = _tree("b7-reroute")
    nodes = _plain_nodes(tree)
    hop = _node(tree, "NodeReroute", "hop")
    tree.links.new(nodes["coords"].outputs["Object"], hop.inputs[0])
    tree.links.new(hop.outputs[0], nodes["scale"].inputs["Value"])
    tree.links.new(nodes["scale"].outputs["Value"], nodes["bsdf"].inputs["Color"])
    tree.links.new(nodes["bsdf"].outputs["BSDF"], nodes["output"].inputs["Surface"])
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeMath", "scale"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Object", 1, "Value"), (1, "Value", 2, "Color"), (2, "BSDF", -1, "Surface")],
    )


def test_a_muted_node_passes_through_its_internal_links() -> None:
    nodes = _plain_tree("b7-muted")
    nodes["scale"].mute = True
    assert _graph(flatten_tree(nodes["output"].id_data)) == (
        [("ShaderNodeTexCoord", "coords"), ("ShaderNodeBsdfDiffuse", "bsdf")],
        [(0, "Object", 1, "Color"), (1, "BSDF", -1, "Surface")],
    )


def test_frames_are_ignored() -> None:
    nodes = _plain_tree("b7-frame")
    frame = _node(nodes["output"].id_data, "NodeFrame", "frame")
    nodes["scale"].parent = frame
    nodes["bsdf"].parent = frame
    assert _graph(flatten_tree(nodes["output"].id_data)) == (
        [
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeMath", "scale"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Object", 1, "Value"), (1, "Value", 2, "Color"), (2, "BSDF", -1, "Surface")],
    )


def test_a_group_is_inlined() -> None:
    nodes = _group_tree("b7-group")
    assert _graph(flatten_tree(nodes["output"].id_data)) == (
        [
            ("ShaderNodeMath", "shade/math"),
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Value", 2, "Color"), (1, "Object", 0, "Value"), (2, "BSDF", -1, "Surface")],
    )


def test_nested_groups_are_inlined() -> None:
    inner = _shade_group("b7-nested-inner")
    outer = _interface_group("b7-nested-outer")
    group_input = outer.nodes.new("NodeGroupInput")
    group_output = outer.nodes.new("NodeGroupOutput")
    inner_instance = _group_instance(outer, "inner", inner)
    outer.links.new(group_input.outputs["Fac"], inner_instance.inputs["Fac"])
    outer.links.new(inner_instance.outputs["Value"], group_output.inputs["Value"])

    tree = _tree("b7-nested")
    nodes = {
        "output": _node(tree, "ShaderNodeOutputMaterial", "output"),
        "outer": _group_instance(tree, "outer", outer),
        "coords": _node(tree, "ShaderNodeTexCoord", "coords"),
        "bsdf": _node(tree, "ShaderNodeBsdfDiffuse", "bsdf"),
    }
    tree.links.new(nodes["coords"].outputs["Object"], nodes["outer"].inputs["Fac"])
    tree.links.new(nodes["outer"].outputs["Value"], nodes["bsdf"].inputs["Color"])
    tree.links.new(nodes["bsdf"].outputs["BSDF"], nodes["output"].inputs["Surface"])
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeMath", "outer/inner/math"),
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Value", 2, "Color"), (1, "Object", 0, "Value"), (2, "BSDF", -1, "Surface")],
    )


def test_a_muted_group_passes_through_its_internal_links() -> None:
    nodes = _group_tree("b7-muted-group")
    nodes["shade"].mute = True
    assert _graph(flatten_tree(nodes["output"].id_data)) == (
        [("ShaderNodeTexCoord", "coords"), ("ShaderNodeBsdfDiffuse", "bsdf")],
        [(0, "Object", 1, "Color"), (1, "BSDF", -1, "Surface")],
    )


def test_two_instances_of_one_group_are_two_copies() -> None:
    shade = _shade_group("b7-two-instances")
    tree = _tree("b7-two")
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    first = _group_instance(tree, "first", shade)
    _group_instance(tree, "second", shade)
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(first.outputs["Value"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeMath", "first/math"),
            ("ShaderNodeMath", "second/math"),
            ("ShaderNodeEmission", "emit"),
        ],
        [(0, "Value", 2, "Color"), (2, "Emission", -1, "Surface")],
    )


def test_one_output_feeds_two_inputs() -> None:
    tree = _tree("b7-fan-out")
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    a = _node(tree, "ShaderNodeMath", "a")
    b = _node(tree, "ShaderNodeMath", "b")
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "RGBA"
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Object"], a.inputs[0])
    tree.links.new(coords.outputs["Object"], b.inputs[0])
    tree.links.new(a.outputs[0], _socket(mix, "A_Color"))
    tree.links.new(b.outputs[0], _socket(mix, "B_Color"))
    tree.links.new(_socket(mix, "Result_Color", output=True), emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeMath", "a"),
            ("ShaderNodeMath", "b"),
            ("ShaderNodeMix", "mix"),
            ("ShaderNodeEmission", "emit"),
        ],
        [
            (0, "Object", 1, "Value"),
            (0, "Object", 2, "Value"),
            (1, "Value", 3, "A_Color"),
            (2, "Value", 3, "B_Color"),
            (3, "Result_Color", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    )


def test_an_invalid_link_is_skipped() -> None:
    tree = _tree("b7-invalid")
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    value = _node(tree, "ShaderNodeMath", "value")
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "FLOAT"
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Object"], value.inputs[0])
    switch = tree.links.new(value.outputs["Value"], _socket(mix, "A_Float"))
    tree.links.new(_socket(mix, "Result_Float", output=True), emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    mix.data_type = "RGBA"
    a_float = _socket(mix, "A_Float")
    # The premise: the link is invalid after the switch, so the test cannot pass vacuously.
    assert switch.is_valid is False
    assert a_float.is_unavailable is True
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeMath", "value"),
            ("ShaderNodeMix", "mix"),
            ("ShaderNodeEmission", "emit"),
        ],
        [(0, "Object", 1, "Value"), (3, "Emission", -1, "Surface")],
    )


def test_a_muted_link_is_skipped() -> None:
    tree = _tree("b7-muted-link")
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    bsdf = _node(tree, "ShaderNodeBsdfDiffuse", "bsdf")
    muted = tree.links.new(coords.outputs["Normal"], bsdf.inputs["Normal"])
    muted.is_muted = True
    tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    # The premise: the link is valid and muted, so the mute rule and not the validity rule drops it.
    assert muted.is_valid is True
    assert muted.is_muted is True
    assert _graph(flatten_tree(tree)) == (
        [("ShaderNodeTexCoord", "coords"), ("ShaderNodeBsdfDiffuse", "bsdf")],
        [(1, "BSDF", -1, "Surface")],
    )


def _reach(tree: bpy.types.NodeTree, zone: bpy.types.Node, output: bpy.types.Node) -> None:
    """Link a zone's output so that the output reaches it through valid links.

    A closure or repeat zone's ``__extend__`` output takes a shader socket. A bundle takes a
    Separate Bundle (the only shader-typed path out of a bundle), and the Separate Bundle's output
    takes a Diffuse BSDF's colour, which feeds the surface.
    """
    if zone_of(zone) == "bundle":
        separate = _node(tree, "NodeSeparateBundle", "separate")
        tree.links.new(zone.outputs["Bundle"], _socket(separate, "Bundle"))
        bsdf = _node(tree, "ShaderNodeBsdfDiffuse", "bsdf")
        tree.links.new(_socket(separate, "__extend__", output=True), _socket(bsdf, "Color"))
        tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    else:
        tree.links.new(_socket(zone, "__extend__", output=True), output.inputs["Surface"])


def _zone_tree(name: str, idname: str, zone: str, *, reached: bool) -> bpy.types.NodeTree:
    """A tree with one zone node named ``zone``, reached by the output or not.

    An unreached tree has a Diffuse BSDF that the output does reach, so the reached set is not
    empty.
    """
    tree = _tree(name)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    node = _node(tree, idname, "zone")
    assert zone_of(node) == zone
    if reached:
        _reach(tree, node, output)
    else:
        bsdf = _node(tree, "ShaderNodeBsdfDiffuse", "bsdf")
        tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return tree


def _raise_for_zone(idname: str, zone: str) -> tuple[str, str, str]:
    """Flatten a tree whose output reaches a zone named ``zone``; return the error's fields."""
    tree = _zone_tree(f"b7-zone-{zone}", idname, zone, reached=True)
    with pytest.raises(PainterlyUnsupportedNode) as caught:
        flatten_tree(tree)
    return str(caught.value), caught.value.node_name, caught.value.zone


def test_a_closure_zone_raises() -> None:
    assert _raise_for_zone("NodeClosureInput", "closure") == (
        "zone: the closure zone is not supported",
        "zone",
        "closure",
    )


def test_a_bundle_zone_raises() -> None:
    assert _raise_for_zone("NodeCombineBundle", "bundle") == (
        "zone: the bundle zone is not supported",
        "zone",
        "bundle",
    )


def test_a_repeat_zone_raises() -> None:
    assert _raise_for_zone("GeometryNodeRepeatInput", "repeat") == (
        "zone: the repeat zone is not supported",
        "zone",
        "repeat",
    )


ZONES = [
    ("NodeClosureInput", "closure"),
    ("NodeCombineBundle", "bundle"),
    ("GeometryNodeRepeatInput", "repeat"),
]


@pytest.mark.parametrize(("idname", "zone"), ZONES)
def test_an_unreached_zone_is_dropped_without_a_raise(idname: str, zone: str) -> None:
    """B7-R: an unlinked zone is not refused, as Cycles' ShaderGraph::clean drops it unchecked.

    The zone stays a graph node, so the reachability check sees it, but the output does not reach
    it: only the Diffuse BSDF is reached.
    """
    flat = flatten_tree(_zone_tree(f"b7-unreached-{zone}", idname, zone, reached=False))
    reached = reached_nodes(flat)
    assert {flat.nodes[index].name for index in reached} == {"bsdf"}
    (zone_index,) = [index for index, node in enumerate(flat.nodes) if node.name == "zone"]
    assert zone_index not in reached


def test_a_tree_without_a_cycles_output_raises() -> None:
    tree = _tree("b7-no-output")
    _node(tree, "ShaderNodeBsdfDiffuse", "bsdf")
    with pytest.raises(ValueError) as caught:
        flatten_tree(tree)
    assert str(caught.value) == "'Shader Nodetree' has no Cycles output node"


def test_a_world_tree_flattens_to_its_background() -> None:
    world = bpy.data.worlds.new("b7-world")
    tree = world.node_tree
    tree.nodes.clear()
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    flat = flatten_tree(tree)
    assert (
        flat.output_idname,
        _graph(flat),
    ) == (
        "ShaderNodeOutputWorld",
        ([("ShaderNodeBackground", "background")], [(0, "Background", -1, "Surface")]),
    )


def test_the_zone_node_types_are_the_ones_bpy_registers() -> None:
    tree = _tree("b7-zone-table")
    found: set[tuple[str, str]] = set()
    for attribute in dir(bpy.types):
        node_type = getattr(bpy.types, attribute)
        try:
            if not issubclass(node_type, bpy.types.Node):
                continue
        except TypeError:
            continue
        identifier = node_type.bl_rna.identifier
        try:
            node = tree.nodes.new(identifier)
        except Exception:
            continue
        zone = zone_of(node)
        if zone is not None:
            found.add((identifier, zone))
        tree.nodes.remove(node)
    assert found == {
        ("GeometryNodeRepeatInput", "repeat"),
        ("GeometryNodeRepeatOutput", "repeat"),
        ("NodeClosureInput", "closure"),
        ("NodeClosureOutput", "closure"),
        ("NodeCombineBundle", "bundle"),
        ("NodeEvaluateClosure", "closure"),
        ("NodeJoinBundle", "bundle"),
        ("NodeSeparateBundle", "bundle"),
    }


def test_an_inactive_group_output_is_not_the_group_output() -> None:
    """TESTS-5: a group's inactive Group Output feeds nothing; the active one is the output.

    The active output is created first and the inactive one second, so the walk reaches the
    inactive output last. A flattener that took the last Group Output would take the inactive one,
    whose input is the group input (no real source), and the instance's output link would drop.
    """
    group = _interface_group("b7-inactive-output")
    group_input = group.nodes.new("NodeGroupInput")
    active = group.nodes.new("NodeGroupOutput")
    math = group.nodes.new("ShaderNodeMath")
    math.name = "math"
    inactive = group.nodes.new("NodeGroupOutput")
    active.is_active_output = True
    inactive.is_active_output = False
    assert active.is_active_output and not inactive.is_active_output
    group.links.new(group_input.outputs["Fac"], math.inputs[0])
    group.links.new(math.outputs[0], active.inputs["Value"])
    group.links.new(group_input.outputs["Fac"], inactive.inputs["Value"])

    tree = _tree("b7-inactive-output-top")
    nodes = {
        "output": _node(tree, "ShaderNodeOutputMaterial", "output"),
        "shade": _group_instance(tree, "shade", group),
        "coords": _node(tree, "ShaderNodeTexCoord", "coords"),
        "bsdf": _node(tree, "ShaderNodeBsdfDiffuse", "bsdf"),
    }
    tree.links.new(nodes["coords"].outputs["Object"], nodes["shade"].inputs["Fac"])
    tree.links.new(nodes["shade"].outputs["Value"], nodes["bsdf"].inputs["Color"])
    tree.links.new(nodes["bsdf"].outputs["BSDF"], nodes["output"].inputs["Surface"])
    assert _graph(flatten_tree(tree)) == (
        [
            ("ShaderNodeMath", "shade/math"),
            ("ShaderNodeTexCoord", "coords"),
            ("ShaderNodeBsdfDiffuse", "bsdf"),
        ],
        [(0, "Value", 2, "Color"), (1, "Object", 0, "Value"), (2, "BSDF", -1, "Surface")],
    )
