# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 27 (V1X-N27): Sky Texture, Preetham and Hosek-Wilkie.

Four scenes, each built from B9's ``build()`` (the plane, the camera and the film of
``golden_scenes``):

- ``sky_preetham_world`` and ``sky_hosek_world``: a world whose Background Color is a Sky Texture
  (the card's world path, ``export_world``), seen by a perspective camera at the horizon looking
  along +Y. The plane is removed: it lies 5.5 world units below the camera, outside the frame.
- ``sky_preetham_plane`` and ``sky_hosek_plane``: the Sky Texture's Color on the plane's Emission
  Color, its Vector input Generated (the plane is seen by B9's orthographic camera from above).

The camera of the world scenes must be perspective. An orthographic camera's rays are parallel, so
the sky would be one colour over the whole image and fail the non-degeneracy rule. The lens is
``CAMERA_LENS`` mm on Blender's default 36 mm sensor, so the image spans about +-31 degrees about
the horizon: the sky varies with the elevation of each pixel.

The sun is fixed by ``SUN_ELEVATION_DEG`` and ``SUN_ROTATION_DEG``, so the sky is not constant in
time. Every texture uses ``TURBIDITY``; the Hosek-Wilkie texture also uses ``GROUND_ALBEDO``. The
Emission strength (or the Background strength) is ``SKY_STRENGTH``, which scales the sky's radiance
into the band's domain [0, DOMAIN_MAX = 0.9921875]; the bound is written beside it.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from types import ModuleType

import bpy

# The sun of every scene: elevation 20 degrees above the horizon, rotation 40 degrees about the
# vertical axis. Blender stores the angles in radians; they are given here in degrees.
SUN_ELEVATION_DEG = 20.0
SUN_ROTATION_DEG = 40.0

# The turbidity of both models (Preetham and Hosek-Wilkie): Blender's default is 2.2, so the
# scenes choose 3.0, which is exact in float32.
TURBIDITY = 3.0

# The ground albedo of the Hosek-Wilkie scenes (Blender's default 0.3 is not exact in float32, so
# the value is set explicitly: 0.3 is the card's value).
GROUND_ALBEDO = 0.3

# The lens of the world scenes' perspective camera, on Blender's default 36 mm sensor (the same as
# golden_batch_18_scenes.PERSPECTIVE_LENS): the half-angle of the image is atan(18 / 30) ~ 31
# degrees, so the image covers both the sky above the horizon and the sky below it.
CAMERA_LENS = 30.0

# The Strength of the sky's Emission (or the Background). At Strength 1 the Preetham world reaches
# Cycles' radiance 2 * 0.5779320001602173 = 1.1558640003204346 > DOMAIN_MAX, so the scenes use 0.5
# (the probe of step 6: the largest Cycles radiance over the four scenes is 0.5779320001602173).
SKY_STRENGTH = 0.5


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


def _sky(tree: bpy.types.NodeTree, sky_type: str) -> bpy.types.Node:
    """A Sky Texture of ``sky_type`` with the scenes' sun, turbidity and (Hosek-Wilkie) albedo."""
    sky = _node(tree, "ShaderNodeTexSky", "sky")
    sky.sky_type = sky_type
    sky.sun_elevation = math.radians(SUN_ELEVATION_DEG)
    sky.sun_rotation = math.radians(SUN_ROTATION_DEG)
    sky.turbidity = TURBIDITY
    if sky_type == "HOSEK_WILKIE":
        sky.ground_albedo = GROUND_ALBEDO
    return sky


def _world_scene(sky_type: str) -> bpy.types.Scene:
    """Output <- Background <- Sky Texture, seen by a perspective camera at the horizon.

    The camera keeps B9's position and is turned to look along +Y (a rotation of pi / 2 about x
    turns the camera's -Z into +Y). The plane is removed, so the frame shows only the world.
    """
    scene = _golden_scenes().build()
    bpy.data.objects.remove(scene.objects["GoldenPlane"], do_unlink=True)
    camera = scene.camera
    camera.data.type = "PERSP"
    camera.data.lens = CAMERA_LENS
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)

    world = bpy.data.worlds.new("GoldenWorld")
    world.use_nodes = True
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    background.inputs["Strength"].default_value = SKY_STRENGTH
    sky = _sky(tree, sky_type)
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    scene.world = world
    return scene


def _plane_scene(sky_type: str) -> bpy.types.Scene:
    """Output <- Emission <- Sky Texture, its Vector Generated, on B9's plane."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = SKY_STRENGTH
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    sky = _sky(tree, sky_type)
    tree.links.new(coords.outputs["Generated"], sky.inputs["Vector"])
    tree.links.new(sky.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def sky_preetham_world_scene() -> bpy.types.Scene:
    """The world's Sky Texture, PREETHAM, at TURBIDITY, seen at the horizon."""
    return _world_scene("PREETHAM")


def sky_hosek_world_scene() -> bpy.types.Scene:
    """The world's Sky Texture, HOSEK_WILKIE, at TURBIDITY and GROUND_ALBEDO, at the horizon."""
    return _world_scene("HOSEK_WILKIE")


def sky_preetham_plane_scene() -> bpy.types.Scene:
    """The plane's Emission of a PREETHAM Sky Texture through Generated."""
    return _plane_scene("PREETHAM")


def sky_hosek_plane_scene() -> bpy.types.Scene:
    """The plane's Emission of a HOSEK_WILKIE Sky Texture (GROUND_ALBEDO) through Generated."""
    return _plane_scene("HOSEK_WILKIE")
