# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 15 (N15): the rows, exports and warnings of Geometry and Environment Texture.

The two rows are checked against their vendored node definitions (read from ``third_party/`` and
never written) and against Blender's own sockets and enums (probed on bpy 5.2.2, quoted in each
test). Each Geometry output gets an export test: the provided ones export a link, the four
unprovided ones drop it and warn once per material (the MaterialTable path). The Environment Texture
exports its image with the classifier patched (N10's rulings), and each projection and interpolation
value is checked against its literal. Every expected value is a literal compared with exact
equality;
no tolerance appears.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
import pytest
from painterly.sync import image as sync_image
from painterly.sync.geometry import SyncStats
from painterly.sync.image import _CORE_EXTENSION
from painterly.sync.material import MaterialTable
from painterly.sync.shader import node_table
from painterly.sync.shader.export import (
    NO_EXTENSION_MEMBER,
    export_graph,
    export_material,
    unprovided_output_messages,
)
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import (
    NODE_TABLE,
    UNPROVIDED_OUTPUTS,
    enum_name,
    socket_name,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
PROJECTION_ENUM = re.compile(r'projection_enum\.insert\("([a-z_]+)"')
INTERPOLATION_ENUM = re.compile(r'interpolation_enum\.insert\("([a-z_]+)"')

# Probed on bpy 5.2.2 (node.outputs of a fresh ShaderNodeNewGeometry, in order): the nine outputs
# of GeometryNode.inc, with the same names.
GEOMETRY_OUTPUTS = (
    "Position",
    "Normal",
    "Tangent",
    "True Normal",
    "Incoming",
    "Parametric",
    "Backfacing",
    "Pointiness",
    "Random Per Island",
)
# The outputs Painterly's ShaderData provides (shader_data.h, painterly_svm_shader_setup): P
# (Position),
# N (Normal), dPdu-free Tangent from the Generated attribute (primitive_tangent), wi (Incoming),
# the barycentrics (Parametric), Backfacing (NODE_LIGHT_PATH, SD_BACKFACING, V1X-BACKFACE) and
# True Normal (V1X-NODES 26: sd->Ng, the geometric normal). The other two are UNPROVIDED_OUTPUTS.
PROVIDED_OUTPUTS = (
    "Position",
    "Normal",
    "Tangent",
    "True Normal",
    "Incoming",
    "Parametric",
    "Backfacing",
)
UNPROVIDED = ("Pointiness", "Random Per Island")
# Probed on bpy 5.2.2: a fresh ShaderNodeTexEnvironment has the outputs ['Color'] (no Alpha), the
# inputs ['Vector'], the enum items below, and the defaults EQUIRECTANGULAR and Linear.
ENVIRONMENT_PROJECTIONS = {"EQUIRECTANGULAR": "equirectangular", "MIRROR_BALL": "mirror_ball"}
ENVIRONMENT_INTERPOLATIONS = {
    "Linear": "linear",
    "Closest": "closest",
    "Cubic": "cubic",
    "Smart": "smart",
}


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that logs every call with its arguments (E15's shape)."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.shaders = 0
        self.materials = 0
        self.images = 0

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.calls.append(("add_shader", nodes, links))
        self.shaders += 1
        return self.shaders - 1

    def add_node_material(self, shader: int) -> int:
        self.calls.append(("add_node_material", shader))
        self.materials += 1
        return self.materials - 1

    def add_image(self, pixels, **kwargs) -> int:
        self.calls.append(("add_image", kwargs))
        self.images += 1
        return self.images - 1


@pytest.fixture
def classes(monkeypatch):
    """Patch the classifier: sRGB is scene_linear_srgb (B10's ``_BUILTIN_CLASSES``).

    PyOpenColorIO is not importable in the project venv (test_sync_image.py), so the colour space
    class is patched as test_sync_shader_batch_10.py does. The environment image below is sRGB.
    """
    classes = {"sRGB": "scene_linear_srgb"}

    def classify(colorspace: str) -> str:
        return classes[colorspace]

    monkeypatch.setattr(node_table, "classify_colorspace", classify)
    monkeypatch.setattr(sync_image, "classify_colorspace", classify)
    return classify


def _definition(name: str) -> tuple[str, list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, outputs)."""
    text = (NODE_DEFINE / f"{name}.inc").read_text(encoding="utf-8")
    return NODE_TYPE.search(text).group(1), SOCKET_IN.findall(text), SOCKET_OUT.findall(text)


def _material(name: str) -> bpy.types.Material:
    """A fresh material with its nodes emptied, removing an earlier one of the same name."""
    for datablock in list(bpy.data.materials):
        if datablock.name == name:
            bpy.data.materials.remove(datablock)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material


def _emission_to_output(tree: bpy.types.NodeTree, source, socket: str = "Color"):
    """An Emission whose ``socket`` takes ``source``, linked to the Surface of a new output node."""
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(source, emit.inputs[socket])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return emit


def test_the_geometry_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type, no input and the nine outputs of GeometryNode.inc.

    The outputs are the same nine names, in the same order, as Blender's sockets (probed above), so
    each socket name is its own Cycles name (the output ladder returns it unchanged).
    """
    kind, inputs, outputs = _definition("GeometryNode")
    assert (kind, inputs) == ("geometry", [])
    assert outputs == list(GEOMETRY_OUTPUTS)
    row = NODE_TABLE["ShaderNodeNewGeometry"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "geometry",
        [],
        list(GEOMETRY_OUTPUTS),
    )
    assert row.parameters is None
    material = _material("n15-geometry-probe")
    try:
        node = material.node_tree.nodes.new("ShaderNodeNewGeometry")
        assert [socket.name for socket in node.outputs] == list(GEOMETRY_OUTPUTS)
        assert [socket.name for socket in node.inputs] == []
    finally:
        bpy.data.materials.remove(material)


def test_the_geometry_outputs_are_provided_or_named_as_unprovided() -> None:
    """The three unprovided outputs are the Geometry keys of UNPROVIDED_OUTPUTS, and no other
    output is.

    Other nodes' keys (V1X-N18's Object Info and Camera Data) are not this card's to check.
    """
    geometry_keys = {key for key in UNPROVIDED_OUTPUTS if key[0] == "ShaderNodeNewGeometry"}
    assert geometry_keys == {("ShaderNodeNewGeometry", name) for name in UNPROVIDED}
    assert set(GEOMETRY_OUTPUTS) - set(UNPROVIDED) == set(PROVIDED_OUTPUTS)
    for name in UNPROVIDED:
        assert UNPROVIDED_OUTPUTS[("ShaderNodeNewGeometry", name)]


@pytest.mark.parametrize("output", PROVIDED_OUTPUTS)
def test_a_provided_geometry_output_exports_its_link(output: str) -> None:
    """A provided output linked to an Emission's Color exports one link, as a Geometry node.

    The Emission's Color is linked, so only its Strength (the node's default, 1.0) is exported.
    The Geometry node is the first node (upstream first, B7's walk), so its link is (0, output).
    """
    material = _material(f"n15-provided {output}")
    try:
        tree = material.node_tree
        geometry = tree.nodes.new("ShaderNodeNewGeometry")
        _emission_to_output(tree, geometry.outputs[output])
        nodes, links = export_graph(flatten_tree(tree))
        assert nodes == [("geometry", {}, {}), ("emission", {}, {"Strength": 1.0})]
        assert links == [(0, output, 1, "Color"), (1, "Emission", -1, "Surface")]
    finally:
        bpy.data.materials.remove(material)


@pytest.mark.parametrize("output", UNPROVIDED)
def test_an_unprovided_geometry_output_drops_its_link(output: str) -> None:
    """An unprovided output's link is dropped; the Geometry node is still exported, with no link."""
    material = _material(f"n15-unprovided {output}")
    try:
        tree = material.node_tree
        geometry = tree.nodes.new("ShaderNodeNewGeometry")
        _emission_to_output(tree, geometry.outputs[output])
        nodes, links = export_graph(flatten_tree(tree))
        assert nodes == [("geometry", {}, {}), ("emission", {}, {"Strength": 1.0})]
        assert links == [(1, "Emission", -1, "Surface")]
    finally:
        bpy.data.materials.remove(material)


def test_the_unprovided_warning_is_once_per_output_per_material() -> None:
    """Two links from Pointiness and one from Random Per Island give two warnings, once each.

    Pointiness feeds two inputs (one output, two links): one warning. Random Per Island feeds one
    Color input: one warning. The warnings name the node, the output and the reason (the reason
    quoted in UNPROVIDED_OUTPUTS). The message is the export's, with the material's name appended
    by the sync.
    """
    material = _material("n15-warn")
    try:
        tree = material.node_tree
        geometry = tree.nodes.new("ShaderNodeNewGeometry")
        emit_a = _emission_to_output(tree, geometry.outputs["Pointiness"], "Strength")
        emit_b = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(geometry.outputs["Pointiness"], emit_b.inputs["Strength"])
        tree.links.new(geometry.outputs["Random Per Island"], emit_a.inputs["Color"])
        messages = unprovided_output_messages(flatten_tree(tree))
    finally:
        bpy.data.materials.remove(material)
    assert len(messages) == 2
    pointiness, random_per_island = messages
    head = (
        "Painterly: the output {!r} of the node 'Geometry' (ShaderNodeNewGeometry) is not provided"
    )
    assert pointiness.startswith(head.format("Pointiness") + ", so its link is dropped: ")
    assert random_per_island.startswith(
        head.format("Random Per Island") + ", so its link is dropped: "
    )
    assert "ATTR_STD_POINTINESS" in pointiness
    assert "ATTR_STD_RANDOM_PER_ISLAND" in random_per_island


def test_the_material_sync_records_the_unprovided_warning_once(classes) -> None:
    """MaterialTable records one warning per unprovided output per material, and no repeat sync.

    The first material has Pointiness linked to two inputs (one warning) and the second has its
    own Pointiness (one more, naming the second material). A second ``material_index_of`` of the
    first material adds nothing, because the table caches its index.
    """
    scene = RecordingScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    first = _material("n15-sync one")
    second = _material("n15-sync two")
    try:
        for material in (first, second):
            tree = material.node_tree
            geometry = tree.nodes.new("ShaderNodeNewGeometry")
            emit = _emission_to_output(tree, geometry.outputs["Pointiness"], "Strength")
            other = tree.nodes.new("ShaderNodeEmission")
            tree.links.new(geometry.outputs["Pointiness"], other.inputs["Strength"])
            emit.name = "emit"
        table.material_index_of(first)
        table.material_index_of(first)
        table.material_index_of(second)
    finally:
        bpy.data.materials.remove(first)
        bpy.data.materials.remove(second)
    assert len(stats.warnings) == 2
    assert stats.warnings[0].endswith("; material 'n15-sync one'")
    assert stats.warnings[1].endswith("; material 'n15-sync two'")
    assert [call[0] for call in scene.calls] == [
        "add_shader",
        "add_node_material",
        "add_shader",
        "add_node_material",
    ]


def _environment_scene(tree: bpy.types.NodeTree, image, projection: str, interpolation: str):
    """Generated drives an Environment Texture's Vector; its Color goes to an Emission's Color."""
    coords = tree.nodes.new("ShaderNodeTexCoord")
    env = tree.nodes.new("ShaderNodeTexEnvironment")
    env.image = image
    env.projection = projection
    env.interpolation = interpolation
    tree.links.new(coords.outputs["Generated"], env.inputs["Vector"])
    _emission_to_output(tree, env.outputs["Color"])
    return env


def test_the_environment_texture_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type, the Vector input and the Color output of the definition.

    EnvironmentTextureNode.inc declares Alpha too, but Blender's node has only Color (probed on
    bpy 5.2.2), so no link can leave the Alpha output; the row names both and the export never
    reads Alpha.
    """
    kind, inputs, outputs = _definition("EnvironmentTextureNode")
    assert (kind, inputs, outputs) == ("environment_texture", ["Vector"], ["Color", "Alpha"])
    row = NODE_TABLE["ShaderNodeTexEnvironment"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (kind, inputs, outputs)
    assert socket_name("ShaderNodeTexEnvironment", "Vector", "in") == "Vector"
    assert socket_name("ShaderNodeTexEnvironment", "Color", "out") == "Color"


def test_the_environment_texture_parameters_are_the_node_members() -> None:
    """A fresh node's getter returns Cycles' defaults; no image means no ``image`` entry.

    Blender's defaults (probed): EQUIRECTANGULAR and Linear. Cycles' defaults for the members
    Blender has no socket for are ``auto`` (colour space and alpha) and ``false`` (animated), and
    the filename is empty for a node with no image.
    """
    material = _material("n15-env-fresh")
    try:
        node = material.node_tree.nodes.new("ShaderNodeTexEnvironment")
        assert NODE_TABLE["ShaderNodeTexEnvironment"].parameters(node) == {
            "filename": "",
            "colorspace": "auto",
            "alpha_type": "auto",
            "projection": "equirectangular",
            "interpolation": "linear",
            "animated": False,
        }
    finally:
        bpy.data.materials.remove(material)


def test_the_environment_texture_enums_are_cycles_node_enum_names() -> None:
    """Each enum maps onto the NodeEnum names of EnvironmentTextureNode.inc, value by value."""
    text = (NODE_DEFINE / "EnvironmentTextureNode.inc").read_text(encoding="utf-8")
    assert sorted(PROJECTION_ENUM.findall(text)) == sorted(ENVIRONMENT_PROJECTIONS.values())
    assert sorted(INTERPOLATION_ENUM.findall(text)) == sorted(ENVIRONMENT_INTERPOLATIONS.values())
    material = _material("n15-env-enums")
    try:
        node = material.node_tree.nodes.new("ShaderNodeTexEnvironment")
        for identifier, cycles in ENVIRONMENT_PROJECTIONS.items():
            node.projection = identifier
            assert NODE_TABLE["ShaderNodeTexEnvironment"].parameters(node)["projection"] == cycles
        for identifier, cycles in ENVIRONMENT_INTERPOLATIONS.items():
            node.interpolation = identifier
            got = NODE_TABLE["ShaderNodeTexEnvironment"].parameters(node)["interpolation"]
            assert got == cycles
            assert enum_name(identifier) == cycles
    finally:
        bpy.data.materials.remove(material)


@pytest.mark.parametrize(
    ("projection", "interpolation", "cycles_projection", "cycles_interpolation"),
    [
        ("EQUIRECTANGULAR", "Closest", "equirectangular", "closest"),
        ("MIRROR_BALL", "Linear", "mirror_ball", "linear"),
        ("MIRROR_BALL", "Closest", "mirror_ball", "closest"),
        ("EQUIRECTANGULAR", "Cubic", "equirectangular", "cubic"),
        ("EQUIRECTANGULAR", "Smart", "equirectangular", "smart"),
    ],
)
def test_the_environment_texture_export_lists_by_projection_and_interpolation(
    classes, projection, interpolation, cycles_projection, cycles_interpolation
) -> None:
    """The exported lists of the Environment Texture on a fresh sRGB image, for each enum value.

    Generated is linked into Vector (no default for it), the Color is linked into the Emission (so
    only its Strength, 1.0, is exported). The image is exported by its name here (the core index
    is the sync's business, test_sync_shader_batch_10.py). ``colorspace`` is the sRGB class patched
    above, and ``alpha_type`` is ``unassociated``: a new image's alpha mode is STRAIGHT (B10's
    probe).
    """
    material = _material(f"n15-env {projection} {interpolation}")
    image = bpy.data.images.new(f"n15-env-image {projection} {interpolation}", 4, 4)
    try:
        tree = material.node_tree
        _environment_scene(tree, image, projection, interpolation)
        nodes, links = export_graph(flatten_tree(tree))
        named = [
            (cycles_type, {k: (v.name if k == "image" else v) for k, v in params.items()}, defaults)
            for cycles_type, params, defaults in nodes
        ]
        assert named == [
            ("texture_coordinate", {"from_dupli": False}, {}),
            (
                "environment_texture",
                {
                    "filename": "",
                    "colorspace": "scene_linear_srgb",
                    "alpha_type": "unassociated",
                    "projection": cycles_projection,
                    "interpolation": cycles_interpolation,
                    "animated": False,
                    "image": image.name,
                },
                {},
            ),
            ("emission", {}, {"Strength": 1.0}),
        ]
        assert links == [
            (0, "Generated", 1, "Vector"),
            (1, "Color", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ]
    finally:
        bpy.data.materials.remove(material)
        bpy.data.images.remove(image)


def test_the_environment_texture_without_an_image_exports_no_image(classes) -> None:
    """A node with no image exports no ``image`` (the core then reports the empty handle).

    Its Vector is unlinked, so the export gives its default, the zero vector (``Vector`` is
    SOCKET_IN_POINT with zero_float3, EnvironmentTextureNode.inc).
    """
    material = _material("n15-env-no-image")
    try:
        tree = material.node_tree
        env = tree.nodes.new("ShaderNodeTexEnvironment")
        output = tree.nodes.new("ShaderNodeOutputMaterial")
        tree.links.new(env.outputs["Color"], output.inputs["Surface"])
        nodes, links = export_graph(flatten_tree(tree))
        ((cycles_type, parameters, defaults),) = nodes
        assert cycles_type == "environment_texture"
        assert "image" not in parameters
        assert parameters["projection"] == "equirectangular"
        assert defaults == {"Vector": (0.0, 0.0, 0.0)}
        assert links == [(0, "Color", -1, "Surface")]
    finally:
        bpy.data.materials.remove(material)


def test_the_environment_texture_samples_its_image_with_the_repeat_extension(classes) -> None:
    """Environment Texture has no ``extension`` member, so its image is added with the periodic
    extension (EXTENSION_REPEAT, EnvironmentTextureNode.image_params.inc:7), which the core names
    ``repeat`` (``_CORE_EXTENSION``).

    The core's add_image receives the extension of the image entry, so this pins the mapping of
    NO_EXTENSION_MEMBER end to end: a mutant of that constant changes the kwarg.
    """
    assert NO_EXTENSION_MEMBER == "periodic"
    assert _CORE_EXTENSION[NO_EXTENSION_MEMBER] == "repeat"
    scene = RecordingScene()
    material = _material("n15-env-extension")
    image = bpy.data.images.new("n15-env-extension image", 4, 4)
    try:
        tree = material.node_tree
        _environment_scene(tree, image, "EQUIRECTANGULAR", "Closest")
        export_material(scene, flatten_tree(tree))
    finally:
        bpy.data.materials.remove(material)
        bpy.data.images.remove(image)
    ((kind, kwargs),) = [call for call in scene.calls if call[0] == "add_image"]
    assert kind == "add_image"
    assert kwargs["extension"] == "repeat"
    assert kwargs["interpolation"] == "closest"
