# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 12 (N12): the rows of Mix Shader, Add Shader and Background on bpy 5.2.2.

The three rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), the closure ladder of the two mixers against Blender's socket identifiers, and the
exports of the two mixer golden scenes and of the batch's world against literals. Every expected
value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import bpy
from painterly.sync.geometry import SyncStats
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, socket_name
from painterly.sync.world import sync_world

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_12_scenes.py"

# One declaration per match: the arguments run to the closing parenthesis, with one level of nested
# calls such as make_float3(...). The `rest` group holds the declaration's trailing arguments, which
# carry SVM_INTERNAL.
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')

# The three rows of this batch: Blender idname, vendored definition, Cycles type name.
ROWS = (
    ("ShaderNodeMixShader", "MixClosureNode", "mix_closure"),
    ("ShaderNodeAddShader", "AddClosureNode", "add_closure"),
    ("ShaderNodeBackground", "BackgroundNode", "background_shader"),
)


def _definition(name: str) -> tuple[str, list[str], list[str], list[str]]:
    """A vendored node definition: (Cycles type, all SOCKET_IN names, linkable inputs, outputs).

    The linkable inputs drop the ``SVM_INTERNAL`` sockets, which the compiler sets and no caller
    does (``SocketType::SVM_INTERNAL``), so they are not linkable and not in a row.
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    declared = SOCKET_IN.findall(text)
    everything = [socket for socket, _ in declared]
    inputs = [socket for socket, rest in declared if "SVM_INTERNAL" not in rest]
    return NODE_TYPE.search(text).group(1), everything, inputs, SOCKET_OUT.findall(text)


def _load_batch_module():
    """``golden_batch_12_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_12_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reloaded_tree(tmp_path: Path, builder) -> bpy.types.NodeTree:
    """Build a golden scene, write its material to ``tmp_path``, load it back and return its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that logs every call with its arguments (E15's shape)."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.shaders = 0

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.calls.append(("add_shader", nodes, links))
        self.shaders += 1
        return self.shaders - 1

    def set_background_shader(self, shader: int) -> None:
        self.calls.append(("set_background_shader", shader))


def test_the_three_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type, the linkable inputs and the outputs of its definition.

    The definitions declare sockets the rows do not name: BackgroundNode.inc:7 declares
    SurfaceMixWeight with SocketType::SVM_INTERNAL, which the SOCKET_IN_ regex matches and the row
    omits. The filter on the flag drops it, because an internal socket is the compiler's, not a
    caller's.
    """
    expected = {
        "ShaderNodeMixShader": ("mix_closure", ["Fac", "Closure1", "Closure2"], ["Closure"]),
        "ShaderNodeAddShader": ("add_closure", ["Closure1", "Closure2"], ["Closure"]),
        "ShaderNodeBackground": ("background_shader", ["Color", "Strength"], ["Background"]),
    }
    for idname, definition, cycles in ROWS:
        kind, _, inputs, outputs = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == expected[idname]
        assert (kind, inputs, outputs) == expected[idname]
        assert row.parameters is None
    everything = _definition("BackgroundNode")[1]
    assert everything == ["Color", "Strength", "SurfaceMixWeight"]


def test_the_mix_row_uses_the_closure_ladder() -> None:
    """Blender's Shader and Shader_001 reach Closure1 and Closure2; the outputs reach Closure.

    The same ladder serves the Add Shader. ``Weight`` is unavailable on the Background node (step
    1's probe), and no row names it, so its ladder returns None: a dropped link, not an error.
    """
    assert socket_name("ShaderNodeMixShader", "Fac", "in") == "Fac"
    assert socket_name("ShaderNodeMixShader", "Shader", "in") == "Closure1"
    assert socket_name("ShaderNodeMixShader", "Shader_001", "in") == "Closure2"
    assert socket_name("ShaderNodeMixShader", "Shader", "out") == "Closure"
    assert socket_name("ShaderNodeAddShader", "Shader", "in") == "Closure1"
    assert socket_name("ShaderNodeAddShader", "Shader_001", "in") == "Closure2"
    assert socket_name("ShaderNodeAddShader", "Shader", "out") == "Closure"
    assert socket_name("ShaderNodeBackground", "Background", "out") == "Background"
    assert socket_name("ShaderNodeBackground", "Weight", "in") is None


def test_the_mix_shader_scene_exports_these_lists(tmp_path: Path) -> None:
    """mix_shader_scene: Generated drives emit1's Color and the mixer's Fac; emit2 is a constant.

    emit1's Color is linked, so only its Strength is exported; emit2 carries its Color and Strength.
    Fac is linked, so the mixer exports no default. The two Generated links share node 0.
    """
    tree = _reloaded_tree(tmp_path, _load_batch_module().mix_shader_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("emission", {}, {"Strength": 0.5}),
            ("emission", {}, {"Color": (0.5, 0.25, 0.125), "Strength": 0.5}),
            ("mix_closure", {}, {}),
        ],
        [
            (0, "Generated", 1, "Color"),
            (0, "Generated", 3, "Fac"),
            (1, "Emission", 3, "Closure1"),
            (2, "Emission", 3, "Closure2"),
            (3, "Closure", -1, "Surface"),
        ],
    )


def test_the_add_shader_scene_exports_these_lists(tmp_path: Path) -> None:
    """add_shader_scene: Generated is normalised into emit1's Color; emit2 is a constant.

    The NORMALIZE node is a unary Vector Math: its ``Vector1`` is linked and its ``Vector2`` and
    ``Vector3`` are unavailable for that operation, so it exports no defaults (the same rule as
    batch 5's ABSOLUTE). An add's inputs are closures, and every SHADER socket is skipped (B8's rule
    4), so add_closure exports no defaults at all.
    """
    tree = _reloaded_tree(tmp_path, _load_batch_module().add_shader_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("vector_math", {"math_type": "normalize"}, {}),
            ("emission", {}, {"Strength": 0.5}),
            ("emission", {}, {"Color": (0.25, 0.5, 0.75), "Strength": 0.5}),
            ("add_closure", {}, {}),
        ],
        [
            (0, "Generated", 1, "Vector1"),
            (1, "Vector", 2, "Color"),
            (2, "Emission", 4, "Closure1"),
            (3, "Emission", 4, "Closure2"),
            (4, "Closure", -1, "Surface"),
        ],
    )


def test_the_background_world_exports_these_lists(tmp_path: Path) -> None:
    """background_world: one Background node, whose Color and Strength are the world's constants.

    The world's output is the graph's output and is not a node (B8's rule 4), so the world exports
    one node and one link.
    """
    world = _load_batch_module().background_world()
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {world})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.worlds = source.worlds
    tree = target.worlds[0].node_tree
    assert export_graph(flatten_tree(tree)) == (
        [("background_shader", {}, {"Color": (0.125, 0.25, 0.5), "Strength": 2.0})],
        [(0, "Background", -1, "Surface")],
    )


def test_the_background_world_binds_the_world_shader() -> None:
    """The batch's world through sync_world records add_shader and set_background_shader(0).

    E15's assertion shape (test_sync_node_materials.py), for a Background world that now has a row.
    Before this batch the Background had no row and sync_world fell back to world.color.
    """
    world = _load_batch_module().background_world()
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert scene.calls == [
        (
            "add_shader",
            [("background_shader", {}, {"Color": (0.125, 0.25, 0.5), "Strength": 2.0})],
            [(0, "Background", -1, "Surface")],
        ),
        ("set_background_shader", 0),
    ]
    assert stats.warnings == []
