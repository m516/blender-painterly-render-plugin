# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scene of the Light Path node (V1X-LIGHTPATH, SPEC §6 "Path state", ruling R2).

It starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``), replaces
the node tree of the plane's one material with its own tree, and returns the scene. The scene
exercises the path state a node graph sees:

- ``light_path_camera``: the plane is seen directly, so Is Camera Ray is 1 on every pixel. It scales
  a Generated gradient, which keeps the render non-degenerate, by Is Camera Ray.

The ray-length scene (Ray Length on a perspective plane) and the glossy-mirror scene (a world that
reads Is Glossy Ray) are not committed: they miss the band, and their numbers are in the commit
message's Golden gaps table of V1X-LIGHTPATH.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The camera-ray scene: Generated x is in [0, 1] over the plane, so 0.5 * x + 0.25 lies in
# [0.25, 0.75] (exact in float32); Is Camera Ray is 1 on every pixel, so Cycles' value is that
# gradient.
GRADIENT_SCALE = 0.5
GRADIENT_OFFSET = 0.25


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    return _load(Path(__file__).resolve().with_name("golden_scenes.py"), "golden_scenes")


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _empty_tree(scene: bpy.types.Scene) -> bpy.types.NodeTree:
    """The plane object's one material, with its node tree emptied for this batch's tree."""
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _emit(tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket) -> None:
    """Link ``socket`` into an Emission's Color, and the Emission into the material output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = 1.0
    tree.links.new(socket, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def _math(
    tree: bpy.types.NodeTree, name: str, operation: str, b: float | None = None
) -> bpy.types.Node:
    """A Math node ``operation`` whose second input is ``b`` (unlinked when None)."""
    node = _node(tree, "ShaderNodeMath", name)
    node.operation = operation
    if b is not None:
        node.inputs[1].default_value = b
    return node


def _gradient(tree: bpy.types.NodeTree) -> bpy.types.NodeSocket:
    """GRADIENT_SCALE * Generated.x + GRADIENT_OFFSET, as a float socket in [0.25, 0.75]."""
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    scale = _math(tree, "gradient_scale", "MULTIPLY", GRADIENT_SCALE)
    offset = _math(tree, "gradient_offset", "ADD", GRADIENT_OFFSET)
    tree.links.new(coords.outputs["Generated"], scale.inputs[0])
    tree.links.new(scale.outputs["Value"], offset.inputs[0])
    return offset.outputs["Value"]


def light_path_camera_scene() -> bpy.types.Scene:
    """Is Camera Ray (1 on the directly seen plane) times the gradient; in [0.25, 0.75]."""
    scene = _golden_scenes().build()
    tree = _empty_tree(scene)
    light = _node(tree, "ShaderNodeLightPath", "light")
    gradient = _gradient(tree)
    product = _math(tree, "camera_product", "MULTIPLY")
    tree.links.new(gradient, product.inputs[0])
    tree.links.new(light.outputs["Is Camera Ray"], product.inputs[1])
    _emit(tree, product.outputs["Value"])
    return scene


# The ray-length scene: the camera is a perspective camera 5.5 world units above the plane (the
# golden camera's height), so Ray Length at depth 0 is the camera-to-plane distance, which varies
# over the image. A lens of 100 mm gives a visible half-width of 5.5 * 18 / 100 = 0.99 world units
# at the plane, inside the plane's half-width of 1, so the plane covers the frame (alpha 1).
PERSPECTIVE_LENS_MM = 100.0
# Ray Length is about 5.5 to 5.6 over the frame; this exact power of two maps it into [0.68, 0.7].
RAY_LENGTH_SCALE = 0.125


def light_path_ray_length_scene() -> bpy.types.Scene:
    """Ray Length at depth 0 on a perspective plane, times RAY_LENGTH_SCALE (a Light Path row)."""
    scene = _golden_scenes().build()
    camera = scene.camera.data
    camera.type = "PERSP"
    camera.lens = PERSPECTIVE_LENS_MM
    tree = _empty_tree(scene)
    light = _node(tree, "ShaderNodeLightPath", "light")
    scale = _math(tree, "ray_length_scale", "MULTIPLY", RAY_LENGTH_SCALE)
    tree.links.new(light.outputs["Ray Length"], scale.inputs[0])
    _emit(tree, scale.outputs["Value"])
    return scene
