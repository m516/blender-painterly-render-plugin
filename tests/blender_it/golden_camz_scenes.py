# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of the Texture Coordinate Camera and Window outputs (M8-FIX-CAMZ).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of its one material with its own tree, and returns the scene. The plane is
tilted and enlarged so that both outputs vary in every colour channel, and it still covers the
whole frame.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.

Geometry (golden_scenes.py: the plane's local corners are (+-1, +-1, 0), the object sits at
LOCATION = (0.3, -0.7, 0.5), the orthographic camera at (0.3, -0.7, 6.0) looks down -Z, ortho scale
2). The object here has scale 2 and rotation (0, THETA, 0) with THETA = 0.5 rad. A local corner
(2a, 2b, 0) for a, b in [-1, 1] is then at world

    P = LOCATION + (2a cos THETA, 2b, -2a sin THETA).

Blender's camera points along -z, and Cycles' camera transform is matrix * scale(1, 1, -1)
(intern/cycles/blender/camera.cpp:393), so Cycles' camera point is
C = (P.x - 0.3, P.y + 0.7, -(P.z - 6.0)):

    C = (2a cos THETA, 2b, 5.5 + 2a sin THETA)

(Cycles' camera z is positive in front.)

Over the plane: C.x in [-1.7552, 1.7552], C.y in [-2, 2], C.z in [4.5410, 6.4590].

The frame is X, Y in [-1, 1] (ortho scale 2), and the plane covers it: a frame point (X, Y) is hit
at a = X / (2 cos THETA), b = Y / 2, both within [-1, 1].
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The tilt of the plane about Y, and its scale: the geometry of the module docstring.
THETA = 0.5
PLANE_SCALE = 2.0

# The Mapping's per-component scale and location (POINT: out = scale * v + location, no rotation).
# Camera: C.x in [-1.7552, 1.7552] -> 0.25 * C.x + 0.5 in [0.0612, 0.9388];
#         C.y in [-2, 2]           -> 0.2 * C.y + 0.5 in [0.1, 0.9];
#         C.z in [4.5410, 6.4590]  -> 0.25 * C.z - 0.75 in [0.3853, 0.8647].
# Every bound is inside the band's domain [0, 0.9921875] (B9's rulings, "The band's domain"), and
# Emission Strength keeps its default 1.0, so the radiance equals the mapped colour.
# The z scale is 0.25 and not 0.5: a camera z near 5.5 has a float32 ulp of 4.77e-7, and the
# radiance's error from one ulp of z is that ulp times the scale. At 0.5 one ulp (which the
# camera-point rounding of the two engines' hit positions can give) is 9.3e-10 in the output space
# of the rule, exactly the band, and the measured 1.16e-9 misses it; at 0.25 it is 4.7e-10.
CAMERA_SCALE = (0.25, 0.2, 0.25)
CAMERA_LOCATION = (0.5, 0.5, -0.75)

# Window: x = (X + 1) / 2 and y = (Y + 1) / 2 over the frame, both in [0, 1]. Cycles sets the Window
# z to 0 (tex_coord.h:140-141, `data.z = 0.0f`), so a Window output alone is constant in blue and
# cannot pass the non-degeneracy check. The Mapping therefore rotates by WINDOW_ROTATION about Y
# (N6's rotation): POINT gives out = R(v * scale) + location; with v = (x, y, 0) and R = R_y(0.5):
#   out.x = 0.25 + 0.5 cos(0.5) x  in  [0.25, 0.6888]     (cos 0.5 = 0.8776)
#   out.y = 0.25 + 0.5 y           in  [0.25, 0.75]
#   out.z = 0.5 - 0.5 sin(0.5) x   in  [0.2603, 0.5]      (sin 0.5 = 0.4794)
# so every component lies in [0, 1], inside the domain, and blue varies with x.
WINDOW_SCALE = (0.5, 0.5, 0.5)
WINDOW_ROTATION = (0.0, 0.5, 0.0)
WINDOW_LOCATION = (0.25, 0.25, 0.5)

# The Emission's Strength is left at its default 1.0 (BRIEF.md:253-254).


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tilted_plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene with its plane tilted and scaled, and its node tree emptied."""
    scene = _golden_scenes().build()
    obj = scene.objects["GoldenPlane"]
    obj.rotation_euler = (0.0, THETA, 0.0)
    obj.scale = (PLANE_SCALE, PLANE_SCALE, PLANE_SCALE)
    material = obj.data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _mapped_output(
    tree: bpy.types.NodeTree,
    socket: str,
    scale: tuple,
    location: tuple,
    rotation: tuple = (0.0, 0.0, 0.0),
) -> None:
    """Texture Coordinate's ``socket`` -> Mapping (POINT) -> Emission Color -> Output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Scale"].default_value = scale
    mapping.inputs["Location"].default_value = location
    mapping.inputs["Rotation"].default_value = rotation
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs[socket], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def camera_scene() -> bpy.types.Scene:
    """Texture Coordinate's Camera output -> Mapping -> the Emission's Color."""
    scene, tree = _tilted_plane_tree()
    _mapped_output(tree, "Camera", CAMERA_SCALE, CAMERA_LOCATION)
    return scene


def window_scene() -> bpy.types.Scene:
    """Texture Coordinate's Window output -> Mapping -> the Emission's Color."""
    scene, tree = _tilted_plane_tree()
    _mapped_output(tree, "Window", WINDOW_SCALE, WINDOW_LOCATION, WINDOW_ROTATION)
    return scene
