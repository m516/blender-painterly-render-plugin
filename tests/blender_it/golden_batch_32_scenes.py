# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scene of node batch 32 (V1X-NODES batch 32): Scene Time, at frame 24.

The scene starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``) and sets the scene's time: 24 frames at 24 fps (fps_base 1), so Scene Time's
Seconds is 1.0 and its Frame is 24.0, the values Cycles' sync_scene_attributes gives
(blender/sync.cpp:598-604). The material's colour is Combine Color of three channels, each
exact in float32:

- Red: the plane's Generated X times Frame / FRAME_DIVISOR (a Math divide). Generated X runs over
  [0, 1] across the plane, so Red runs over [0, 0.5]: the non-degeneracy the rule needs.
- Green: Frame / FRAME_DIVISOR = 0.5, a constant.
- Blue: Seconds times BLUE_SCALE = 0.25, a constant.

Emission Strength is STRENGTH = 1, so Cycles' radiance is at most 0.5 < DOMAIN_MAX.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The scene's time: frame FRAME at FPS frames per second with fps_base 1.
FRAME = 24
FPS = 24

# The divisor of the Math divide (Frame / 48 = 0.5, exact) and the Blue scale (Seconds * 0.25).
FRAME_DIVISOR = 48.0
BLUE_SCALE = 0.25
STRENGTH = 1.0


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def scene_time_frame_scene() -> bpy.types.Scene:
    """Scene Time at frame 24 (fps 24) into the three channels of a Combine Color, emitted."""
    scene = _golden_scenes().build()
    scene.render.fps = FPS
    scene.render.fps_base = 1.0
    scene.frame_set(FRAME)
    obj = scene.objects["GoldenPlane"]
    tree = obj.data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    time = _node(tree, "GeometryNodeInputSceneTime", "time")
    texcoord = _node(tree, "ShaderNodeTexCoord", "texcoord")
    split = _node(tree, "ShaderNodeSeparateXYZ", "split")
    frame_over = _node(tree, "ShaderNodeMath", "frame_over")
    frame_over.operation = "DIVIDE"
    frame_over.inputs[1].default_value = FRAME_DIVISOR
    red = _node(tree, "ShaderNodeMath", "red")
    red.operation = "MULTIPLY"
    blue = _node(tree, "ShaderNodeMath", "blue")
    blue.operation = "MULTIPLY"
    blue.inputs[1].default_value = BLUE_SCALE
    combine = _node(tree, "ShaderNodeCombineColor", "combine")
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = STRENGTH

    tree.links.new(texcoord.outputs["Generated"], split.inputs["Vector"])
    tree.links.new(time.outputs["Frame"], frame_over.inputs[0])
    tree.links.new(split.outputs["X"], red.inputs[0])
    tree.links.new(frame_over.outputs["Value"], red.inputs[1])
    tree.links.new(time.outputs["Seconds"], blue.inputs[0])
    tree.links.new(red.outputs["Value"], combine.inputs["Red"])
    tree.links.new(frame_over.outputs["Value"], combine.inputs["Green"])
    tree.links.new(blue.outputs["Value"], combine.inputs["Blue"])
    tree.links.new(combine.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene
