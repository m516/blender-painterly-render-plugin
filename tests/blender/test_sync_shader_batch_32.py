# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 32 (V1X-NODES batch 32): Scene Time, on bpy 5.2.2.

The row is checked against its vendored node definition (read from ``third_party/`` and never
written), each output exported into Emission's Strength, the time the add-on computes from the
scene (``sync.scene_time``: the subframe-aware frame and FRA2TIME's seconds), the call of
``Scene.set_time`` on every content sync, and on a viewport frame change. Every expected value is a
literal compared with exact equality, and the golden scene's export is checked against its lists.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType, SimpleNamespace

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE

from painterly import sync

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_32_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')

IDNAME = "GeometryNodeInputSceneTime"


def _new_tree(name: str) -> bpy.types.NodeTree:
    """An empty node tree of a new material."""
    tree = bpy.data.materials.new(name).node_tree
    tree.nodes.clear()
    return tree


def _set_time(scene: bpy.types.Scene, fps: int, fps_base: float, frame: int, subframe: float):
    """Set the render frame rate and the current frame of ``scene``."""
    scene.render.fps = fps
    scene.render.fps_base = fps_base
    scene.frame_set(frame, subframe=subframe)


def test_the_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type and the outputs of SceneTimeNode's definition, exactly."""
    text = (NODE_DEFINE / "SceneTimeNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "scene_time"
    assert SOCKET_IN.findall(text) == []
    assert SOCKET_OUT.findall(text) == ["Seconds", "Frame"]
    row = NODE_TABLE[IDNAME]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "scene_time",
        [],
        ["Seconds", "Frame"],
    )
    assert row.parameters is None


def test_the_blender_sockets_reach_the_row() -> None:
    """The node's outputs are the row's names, in order, and it has no input."""
    node = _new_tree("batch 32 sockets").nodes.new(IDNAME)
    assert [socket.identifier for socket in node.inputs] == []
    assert [socket.identifier for socket in node.outputs] == ["Seconds", "Frame"]


def test_the_idname_is_not_a_shader_node_and_is_named_as_the_exception() -> None:
    """Scene Time is a geometry node that Cycles syncs in a material (node_table.py), so the
    'every key is a ShaderNode' reading does not hold for it, and the node table names it."""
    assert not issubclass(getattr(bpy.types, IDNAME), bpy.types.ShaderNode)
    assert IDNAME in NODE_TABLE


@pytest.mark.parametrize("output", ["Seconds", "Frame"])
def test_an_output_exports_with_no_parameter(output: str) -> None:
    """Each output exports as the row, with no parameter, and its link into Emission."""
    tree = _new_tree(f"batch 32 export {output}")
    time = tree.nodes.new(IDNAME)
    emit = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(time.outputs[output], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes[0] == ("scene_time", {}, {})
    assert (0, output, 1, "Strength") in links


@pytest.mark.parametrize(
    ("fps", "fps_base", "frame", "subframe", "expected"),
    [
        (24, 1.0, 24, 0.0, (1.0, 24.0)),
        (24, 1.0, 12, 0.5, (12.5 / 24.0, 12.5)),
        (30, 1.0, 45, 0.0, (1.5, 45.0)),
    ],
)
def test_the_scene_time_is_the_subframe_frame_and_fra2time(
    fps: int, fps_base: float, frame: int, subframe: float, expected: tuple[float, float]
) -> None:
    """The frame is frame_current + frame_subframe; the seconds are FRA2TIME's (fps_base * frame)
    / fps (sync/__init__.py scene_time)."""
    scene = bpy.data.scenes.new("batch 32 time")
    try:
        _set_time(scene, fps, fps_base, frame, subframe)
        assert sync.scene_time(scene) == expected
    finally:
        bpy.data.scenes.remove(scene)


def test_a_fractional_fps_base_uses_the_stored_float32_value() -> None:
    """fps_base is a float32 in Blender, so the seconds use the value the scene reads back."""
    scene = bpy.data.scenes.new("batch 32 fps base")
    try:
        _set_time(scene, 30, 1.001, 30, 0.0)
        fps_base = float(scene.render.fps_base)
        assert sync.scene_time(scene) == ((fps_base * 30.0) / 30.0, 30.0)
    finally:
        bpy.data.scenes.remove(scene)


def _recording_core(calls: list) -> SimpleNamespace:
    """A stand-in core scene that records set_time."""

    def set_time(seconds: float, frame: float) -> None:
        calls.append((seconds, frame))

    return SimpleNamespace(set_time=set_time)


def _no_colour_config():
    """The colour config of a build without PyOpenColorIO (sync/__init__.py catches the error)."""
    raise RuntimeError("no OpenColorIO in this test")


@pytest.fixture()
def content_sync_stubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    """sync_content with its geometry, lights, world and colour rows stubbed, so only the time is
    the code under test."""
    monkeypatch.setattr(sync, "colour_config", _no_colour_config)
    stub = SimpleNamespace(images={}, material_index_of=lambda *args: 0)
    monkeypatch.setattr(sync, "MaterialTable", lambda *args, **kwargs: stub)
    monkeypatch.setattr(sync, "sync_geometry", lambda *args, **kwargs: None)
    monkeypatch.setattr(sync, "sync_lights", lambda *args, **kwargs: None)
    monkeypatch.setattr(sync, "sync_world", lambda *args, **kwargs: None)


def test_every_content_sync_sets_the_scene_time(addon: ModuleType, content_sync_stubbed) -> None:
    """sync_content sets the time of the scene's frame, so build_scene and the viewport's rebuild
    both give the core the frame's values."""
    scene = bpy.data.scenes.new("batch 32 sync")
    try:
        _set_time(scene, 24, 1.0, 24, 0.0)
        calls: list = []
        depsgraph = SimpleNamespace(scene=scene, view_layer=SimpleNamespace(world_override=None))
        sync.sync_content(_recording_core(calls), depsgraph, scene.painterly)
        assert calls == [(1.0, 24.0)]
        _set_time(scene, 24, 1.0, 25, 0.0)
        sync.sync_content(_recording_core(calls), depsgraph, scene.painterly)
        assert calls[-1] == (25.0 / 24.0, 25.0)
    finally:
        bpy.data.scenes.remove(scene)


def test_the_golden_scene_exports_these_lists() -> None:
    """scene_time_frame: Combine Color of Math divide, Math multiplies and Scene Time, emitted."""
    spec = importlib.util.spec_from_file_location("golden_batch_32_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scene = module.scene_time_frame_scene()
    assert (scene.render.fps, scene.render.fps_base, scene.frame_current) == (24, 1.0, 24)
    tree = scene.objects["GoldenPlane"].data.materials[0].node_tree
    nodes, links = export_graph(flatten_tree(tree))
    types = [node[0] for node in nodes]
    assert "scene_time" in types
    assert types.count("math") == 3
    assert "combine_color" in types
    scene_time = nodes[types.index("scene_time")]
    assert scene_time == ("scene_time", {}, {})
