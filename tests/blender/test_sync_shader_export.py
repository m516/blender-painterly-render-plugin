# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The graph export (B8, ``sync/shader/export.py``) on bpy 5.2.2.

Each test builds a tree, writes its datablocks to ``tmp_path`` with ``bpy.data.libraries.write``,
loads them back with ``bpy.data.libraries.load``, and compares ``export_graph(flatten_tree(tree))``
with a literal. The round trip makes the expected values a ``.blend``'s, not a live session's
(BRIEF.md:233). Nothing is rendered; every expected value is exact.
"""

from __future__ import annotations

import re

import bpy
import pytest
from mathutils import Matrix
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import PainterlyUnknownNode


def _fresh(collection, name: str) -> None:
    """Remove every datablock of the session named ``name`` or ``name.NNN`` (earlier test runs)."""
    for datablock in list(collection):
        if re.fullmatch(rf"{re.escape(name)}(\.\d+)?", datablock.name):
            collection.remove(datablock)


def _material(name: str) -> bpy.types.Material:
    """A material with its nodes emptied, so the test adds exactly the nodes it needs."""
    _fresh(bpy.data.materials, name)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material


def _world(name: str) -> bpy.types.World:
    """A world with its nodes emptied."""
    _fresh(bpy.data.worlds, name)
    world = bpy.data.worlds.new(name)
    world.use_nodes = True
    world.node_tree.nodes.clear()
    return world


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _reload(tmp_path, *datablocks):
    """Write the datablocks to a ``.blend`` in ``tmp_path`` and load them back."""
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), set(datablocks))
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
        target.worlds = source.worlds
        target.objects = source.objects
    return target


def _export(tree: bpy.types.NodeTree):
    return export_graph(flatten_tree(tree))


def _emission_plane(tmp_path, name: str):
    """E1's fixture, reloaded: coords.Generated → emit.Color, emit.Emission → output.Surface."""
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return _reload(tmp_path, material).materials[0].node_tree


EMISSION_PLANE = (
    [
        ("texture_coordinate", {"from_dupli": False}, {}),
        ("emission", {}, {"Strength": 1.0}),
    ],
    [(0, "Generated", 1, "Color"), (1, "Emission", -1, "Surface")],
)


def test_the_emission_plane_exports_its_two_nodes_and_two_links(tmp_path) -> None:
    """E1: output is not a node, Generated is linked so its default is not exported."""
    assert _export(_emission_plane(tmp_path, "e1 plane")) == EMISSION_PLANE


def test_a_link_into_an_input_the_row_does_not_name_is_dropped(tmp_path) -> None:
    """E2: coords.Object → output.Thickness is dropped: the output row has no Thickness."""
    material = _material("e2 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    tree.links.new(coords.outputs["Object"], output.inputs["Thickness"])
    assert _export(_reload(tmp_path, material).materials[0].node_tree) == EMISSION_PLANE


def test_a_texture_coordinate_object_sets_use_transform_and_ob_tfm(tmp_path) -> None:
    """E3: an object on Texture Coordinate sets use_transform and its matrix as four rows."""
    material = _material("e3 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    _fresh(bpy.data.objects, "marker")
    marker = bpy.data.objects.new("marker", None)
    bpy.context.scene.collection.objects.link(marker)
    marker.matrix_world = Matrix.Translation((1.0, 2.0, 3.0))
    coords.object = marker
    loaded = _reload(tmp_path, material, marker)
    # Without linking and updating the view layer, the reloaded object's matrix_world is identity.
    bpy.context.scene.collection.objects.link(loaded.objects[0])
    bpy.context.view_layer.update()
    nodes, links = _export(loaded.materials[0].node_tree)
    assert nodes[0] == (
        "texture_coordinate",
        {
            "from_dupli": False,
            "use_transform": True,
            "ob_tfm": (
                (1.0, 0.0, 0.0, 1.0),
                (0.0, 1.0, 0.0, 2.0),
                (0.0, 0.0, 1.0, 3.0),
                (0.0, 0.0, 0.0, 1.0),
            ),
        },
        {},
    )
    assert links == EMISSION_PLANE[1]


def test_the_world_output_is_the_graph_output(tmp_path) -> None:
    """E4: a world's output is the graph's output, and the RGBA default keeps three floats."""
    world = _world("emission world")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Color"].default_value = (0.25, 0.5, 0.75, 1.0)
    emit.inputs["Strength"].default_value = 2.0
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    loaded = _reload(tmp_path, world).worlds[0].node_tree
    assert flatten_tree(loaded).output_idname == "ShaderNodeOutputWorld"
    assert _export(loaded) == (
        [("emission", {}, {"Color": (0.25, 0.5, 0.75), "Strength": 2.0})],
        [(0, "Emission", -1, "Surface")],
    )


def test_an_unknown_node_raises_with_its_name(tmp_path) -> None:
    """E5: a Sheen BSDF has no row in any batch, so the export names it and raises.

    Batch 11 gives Principled a row, so Sheen stands in for it as the surface shader (its Opus
    ruling, 2026-11-03, after the first run).
    """
    material = _material("e5 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    sheen = _node(tree, "ShaderNodeBsdfSheen", "sheen")
    tree.links.new(sheen.outputs["BSDF"], output.inputs["Surface"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    with pytest.raises(PainterlyUnknownNode) as error:
        _export(loaded)
    assert str(error.value) == ("sheen: the node type ShaderNodeBsdfSheen is not in the node table")
    assert error.value.node_name == "sheen"
    assert error.value.idname == "ShaderNodeBsdfSheen"


def test_a_second_output_node_is_not_exported(tmp_path) -> None:
    """E6: a second output node is not a node, and the link into it is dropped (shader.cpp:1180)."""
    material = _material("e6 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    second = _node(tree, "ShaderNodeOutputMaterial", "second")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    tree.links.new(emit.outputs["Emission"], second.inputs["Surface"])
    assert _export(_reload(tmp_path, material).materials[0].node_tree) == EMISSION_PLANE


def test_the_sky_texture_node_has_no_row(tmp_path) -> None:
    """E7: a Background has a row from batch 12, so the export names the Sky Texture linked into it.

    The world is B8's E7 world with a Sky Texture linked into the Background's Color. Sky Texture is
    in no batch (N12 step 8), so the export raises naming it.
    """
    world = _world("evening")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    sky = _node(tree, "ShaderNodeTexSky", "sky")
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    loaded = _reload(tmp_path, world).worlds[0].node_tree
    with pytest.raises(PainterlyUnknownNode) as error:
        _export(loaded)
    assert str(error.value) == "sky: the node type ShaderNodeTexSky is not in the node table"
    assert error.value.node_name == "sky"
    assert error.value.idname == "ShaderNodeTexSky"


def test_an_empty_tree_exports_no_nodes(tmp_path) -> None:
    """E8: a tree whose only node is its output exports nothing."""
    material = _material("e8 plane")
    _node(material.node_tree, "ShaderNodeOutputMaterial", "output")
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert _export(loaded) == ([], [])


def test_unlinked_inputs_export_their_defaults(tmp_path) -> None:
    """E9: an emission with no input linked exports Blender's defaults, white and 1.0."""
    material = _material("e9 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert _export(loaded) == (
        [("emission", {}, {"Color": (1.0, 1.0, 1.0), "Strength": 1.0})],
        [(0, "Emission", -1, "Surface")],
    )


def test_a_link_into_volume_survives(tmp_path) -> None:
    """E10: Volume is named by the output row, so its link keeps the name and the -1 to-node."""
    material = _material("e10 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(emit.outputs["Emission"], output.inputs["Volume"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert _export(loaded) == (
        [("emission", {}, {"Color": (1.0, 1.0, 1.0), "Strength": 1.0})],
        [(0, "Emission", -1, "Volume")],
    )
