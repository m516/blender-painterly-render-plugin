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
from painterly.sync import image as sync_image
from painterly.sync.shader.export import (
    _export_images,
    batch_19_messages,
    export_graph,
)
from painterly.sync.shader.flatten import (
    OUTPUT_NODE,
    FlatLink,
    FlatNode,
    FlattenedTree,
    flatten_tree,
)
from painterly.sync.shader.node_table import NODE_TABLE, PainterlyUnknownNode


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
    """E5: a Hair BSDF has no row in any batch, so the export names it and raises.

    Batch 11 gives Principled a row, so Hair stands in for it as the surface shader (its Opus
    ruling, 2026-11-03, after the first run).
    """
    material = _material("e5 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    sheen = _node(tree, "ShaderNodeBsdfHair", "sheen")
    tree.links.new(sheen.outputs["BSDF"], output.inputs["Surface"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    with pytest.raises(PainterlyUnknownNode) as error:
        _export(loaded)
    assert str(error.value) == ("sheen: the node type ShaderNodeBsdfHair is not in the node table")
    assert error.value.node_name == "sheen"
    assert error.value.idname == "ShaderNodeBsdfHair"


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


def test_the_ambient_occlusion_node_has_no_row(tmp_path) -> None:
    """E7: a Background has a row from batch 12, so the export names the Ambient Occlusion linked"
    "into it.

    The world is B8's E7 world with an Ambient Occlusion linked into the Background's Color. Ambient
    Occlusion is card 30 (unsupported, its probe found it infeasible), so the export raises naming
    it.
    IES Texture has a row since V1X-NODES batch 29, and Sky Texture since batch 28, so neither
    serves
    this test.
    """
    world = _world("evening")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    ao = _node(tree, "ShaderNodeAmbientOcclusion", "ao")
    tree.links.new(ao.outputs["AO"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    loaded = _reload(tmp_path, world).worlds[0].node_tree
    with pytest.raises(PainterlyUnknownNode) as error:
        _export(loaded)
    assert (
        str(error.value) == "ao: the node type ShaderNodeAmbientOcclusion is not in the node table"
    )
    assert error.value.node_name == "ao"
    assert error.value.idname == "ShaderNodeAmbientOcclusion"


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


def test_the_texture_coordinate_getter_reads_from_instancer() -> None:
    """TESTS-2: ``from_instancer`` (Cycles' ``from_dupli``) is read, not fixed to False.

    The default of Texture Coordinate's ``from_instancer`` is False, which the E1 and E3 exports
    already pin; this test sets it True and checks the getter follows it.
    """
    material = _material("e13 instancer")
    node = _node(material.node_tree, "ShaderNodeTexCoord", "coords")
    node.from_instancer = True
    assert NODE_TABLE["ShaderNodeTexCoord"].parameters(node) == {"from_dupli": True}


class CoreRecorder:
    """A fake ``Scene.add_image``: records each call's extension and returns the next index."""

    def __init__(self) -> None:
        self.extensions: list[str] = []

    def add_image(self, pixels, **kwargs) -> int:
        self.extensions.append(kwargs["extension"])
        return len(self.extensions) - 1


def test_a_skipped_output_before_a_node_does_not_shift_its_index(tmp_path) -> None:
    """TESTS-4: a skipped output node at walk position 0 does not move the later nodes' indices.

    The flat graph is walk-ordered with the output first, so the coordinates are flat node 1 and
    the emission flat node 2; the exported graph numbers them 0 and 1. The graph is built directly
    (not reloaded) so the order is the one the test states.
    """
    material = _material("e15 walk order")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    flat = FlattenedTree(
        nodes=(
            FlatNode("ShaderNodeOutputMaterial", "output", output),
            FlatNode("ShaderNodeTexCoord", "coords", coords),
            FlatNode("ShaderNodeEmission", "emit", emit),
        ),
        links=(
            FlatLink(1, "Generated", 2, "Color"),
            FlatLink(2, "Emission", OUTPUT_NODE, "Surface"),
        ),
        output_idname="ShaderNodeOutputMaterial",
    )
    assert export_graph(flat) == EMISSION_PLANE


def test_a_shared_image_with_two_extensions_is_added_once_per_extension(monkeypatch) -> None:
    """TESTS-3: the image key keeps the extension, so a Repeat and a Clip node add two entries.

    Three nodes sample one image: Repeat, Clip and Repeat again. The Repeat nodes share an entry,
    and the Clip node gets its own, so the core adds the image twice with the extensions
    ``repeat`` and ``clip``. A key without the extension would add it once, and the Clip node
    would sample with Repeat.
    """
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear_srgb")
    image = bpy.data.images.new("export shared extensions", width=1, height=1, alpha=True)
    try:
        repeat = {"image": image, "interpolation": "linear", "extension": "periodic"}
        clip = {"image": image, "interpolation": "linear", "extension": "black"}
        nodes = [("image_texture", dict(p), {}) for p in (repeat, clip, repeat)]
        core = CoreRecorder()
        exported = _export_images(core, nodes, {})
        assert [parameters["image"] for _, parameters, _ in exported] == [0, 1, 0]
        assert core.extensions == ["repeat", "clip"]
    finally:
        bpy.data.images.remove(image)


def _principled_plane(tmp_path, name: str, *, hair: bool):
    """A Principled BSDF on the surface, and, when ``hair``, an unconnected Hair BSDF beside it."""
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    if hair:
        _node(tree, "ShaderNodeBsdfHair", "hair")
    return _reload(tmp_path, material).materials[0].node_tree


def test_an_unconnected_hair_bsdf_is_dropped_and_the_principled_graph_exports(tmp_path) -> None:
    """E17: a Hair BSDF with no link to the output has no row, and Cycles removes it unchecked.

    Cycles' ShaderGraph::clean removes every node the output does not reach
    (shader_graph.cpp:801-860), so the export is the export of the same material without the Hair
    BSDF, and nothing raises.
    """
    with_hair = _export(_principled_plane(tmp_path, "e17 hair", hair=True))
    assert with_hair == _export(_principled_plane(tmp_path, "e17 control", hair=False))
    nodes, links = with_hair
    assert len(nodes) == 1
    assert links == [(0, "BSDF", -1, "Surface")]


def test_an_unconnected_unknown_node_inside_a_group_is_dropped(tmp_path) -> None:
    """E18: a group whose Hair BSDF feeds nothing exports the Emission the output reaches, as E9.

    The group's Hair BSDF is never linked to its Group Output, so the output does not reach it; the
    instance's Shader is the Emission, and the export is E9's emission with its links.
    """
    _fresh(bpy.data.node_groups, "e18 group")
    group = bpy.data.node_groups.new("e18 group", "ShaderNodeTree")
    group.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    emit = _node(group, "ShaderNodeEmission", "emit")
    _node(group, "ShaderNodeBsdfHair", "hair")
    group_output = _node(group, "NodeGroupOutput", "group output")
    group.links.new(emit.outputs["Emission"], group_output.inputs["Shader"])
    material = _material("e18 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    instance = _node(tree, "ShaderNodeGroup", "grp")
    instance.node_tree = group
    tree.links.new(instance.outputs["Shader"], output.inputs["Surface"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert _export(loaded) == (
        [("emission", {}, {"Color": (1.0, 1.0, 1.0), "Strength": 1.0})],
        [(0, "Emission", -1, "Surface")],
    )


def test_a_reached_unknown_node_still_raises_beside_an_unreached_one(tmp_path) -> None:
    """E19: the Hair BSDF is created first, so a walk that ignored reachability would name it.

    The Hair BSDF feeds the surface, so the output reaches it and the export raises naming Hair.
    """
    material = _material("e19 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    _node(tree, "ShaderNodeBsdfHair", "hair")
    sheen = _node(tree, "ShaderNodeBsdfHair", "sheen")
    tree.links.new(sheen.outputs["BSDF"], output.inputs["Surface"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    with pytest.raises(PainterlyUnknownNode) as error:
        _export(loaded)
    assert error.value.node_name == "sheen"


def test_an_unreached_bump_gives_no_batch_19_warning(tmp_path) -> None:
    """E20: an unlinked Bump gives none, and a reached Bump gives none either (V1X-BUMP)."""
    material = _material("e20 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    _node(tree, "ShaderNodeBump", "bump")
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert batch_19_messages(flatten_tree(loaded), "e20 plane") == []
    bump = tree.nodes["bump"]
    tree.links.new(bump.outputs["Normal"], principled.inputs["Normal"])
    loaded = _reload(tmp_path, material).materials[0].node_tree
    assert batch_19_messages(flatten_tree(loaded), "e20 plane") == []
