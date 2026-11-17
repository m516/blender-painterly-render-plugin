# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 28 (V1X-NODES batch 28): Sky Texture, Nishita types.

Four scenes, one per Nishita sky type (SINGLE_SCATTERING, MULTIPLE_SCATTERING) and per placement:

- ``sky_single_scattering_plane`` and ``sky_multiple_scattering_plane``: the reference plane's
  Generated (pixel centres (i + 1/2) / SIZE, dyadic) becomes a direction, normalize(AZIMUTH_SCALE *
  x + AZIMUTH_OFFSET, 1, HEIGHT_SCALE * y + HEIGHT_OFFSET), built from Separate XYZ, two Math
  MULTIPLY_ADD nodes, Combine XYZ (Y default 1.0) and Vector Math NORMALIZE. The direction drives
  the Sky Texture's Vector input. Azimuths are about +Y, where a sun of rotation 0 sits after
  SkyTextureNode::simplify_settings. Heights run from below the horizon to above the default
  15-degree sun. The sun disc is OFF in the plane scenes: with the disc on, bpy 5.2.2 makes the
  Sky's Vector input unavailable (probed), and Cycles' sync and the export both drop the link. The
  plane's atmosphere (ALTITUDE, AIR_DENSITY, AEROSOL_DENSITY, OZONE_DENSITY) is non-default, so a
  misplaced member changes the image.
- ``sky_single_scattering_world`` and ``sky_multiple_scattering_world``: the plane moves behind the
  camera (PLANE_BEHIND). A perspective camera at the origin looks along +Y, level with the horizon,
  with a 90-degree field (WORLD_LENS, WORLD_SENSOR_WIDTH). The World's Background is a Sky Texture
  with Blender's defaults: disc on, sun at 15 degrees in view.

Every scene scales the Sky's Color by SKY_SCALE and takes Vector Math MINIMUM with SKY_CLAMP.
Cycles' radiance therefore lies in [0, SKY_CLAMP], because sky_radiance_nishita ends in
xyz_to_rgb_clamped. The disc saturates at SKY_CLAMP in both engines, so a missing disc still shows.

Golden gaps: the world scenes are measured but not committed as golden tests. They miss the band
by 3.0 and 3.625 times BAND (max |P - C| of a few float32 ulps at radiance near 0.03; see
the Results section of docs/tasks/V1X/NODES-batch-28-sky-nishita.md and
``test_golden_batch_28.py``). The plane scenes are the committed goldens.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers the builders
lazily by path (``_batch_builder``), so this module is loaded only when a scene is rendered.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from types import ModuleType

import bpy

# The plane's direction: x in [0, 1] maps to an azimuth offset in [-0.375, 0.375] about +Y, and y in
# [0, 1] maps to a height offset in [-0.125, 0.625] above the horizon (about -7 to +32 degrees).
# Every constant is dyadic, so the products are exact in float32.
AZIMUTH_SCALE = 0.75
AZIMUTH_OFFSET = -0.375
HEIGHT_SCALE = 0.75
HEIGHT_OFFSET = -0.125

# The sky's radiance is scaled by SKY_SCALE (a power of two) and capped at SKY_CLAMP. SKY_CLAMP is
# 1/2, below the band's domain bound DOMAIN_MAX = 127/128, so Cycles' radiance is in [0, SKY_CLAMP].
SKY_SCALE = 0.03125
SKY_CLAMP = 0.5

# The plane's Nishita atmosphere: non-default values, so that a misplaced member changes the image.
# ALTITUDE is in metres; the densities are Blender's own units (dyadic, so exact in float32).
ALTITUDE = 1000.0
AIR_DENSITY = 1.5
AEROSOL_DENSITY = 0.5
OZONE_DENSITY = 2.0

# The world scenes' camera: an 18 mm lens on a 36 mm sensor is a 90-degree horizontal field.
WORLD_LENS = 18.0
WORLD_SENSOR_WIDTH = 36.0
# The plane's location in the world scenes: behind the camera, out of the frame.
PLANE_BEHIND = (0.0, -100.0, 0.0)


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene and its plane material, with the material's node tree emptied."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _sky_radiance(tree: bpy.types.NodeTree, sky: bpy.types.Node) -> bpy.types.NodeSocket:
    """``min(sky Color * SKY_SCALE, SKY_CLAMP)`` as two Vector Math nodes; the cap's output."""
    scale = _node(tree, "ShaderNodeVectorMath", "scale")
    scale.operation = "SCALE"
    scale.inputs["Scale"].default_value = SKY_SCALE
    tree.links.new(sky.outputs["Color"], scale.inputs[0])
    cap = _node(tree, "ShaderNodeVectorMath", "cap")
    cap.operation = "MINIMUM"
    cap.inputs[1].default_value = (SKY_CLAMP, SKY_CLAMP, SKY_CLAMP)
    tree.links.new(scale.outputs["Vector"], cap.inputs[0])
    return cap.outputs["Vector"]


def _plane_scene(sky_type: str) -> bpy.types.Scene:
    """The plane's Generated becomes a direction (see the module docstring) that drives the sky."""
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    separate = _node(tree, "ShaderNodeSeparateXYZ", "separate")
    azimuth = _node(tree, "ShaderNodeMath", "azimuth")
    azimuth.operation = "MULTIPLY_ADD"
    azimuth.inputs[1].default_value = AZIMUTH_SCALE
    azimuth.inputs[2].default_value = AZIMUTH_OFFSET
    height = _node(tree, "ShaderNodeMath", "height")
    height.operation = "MULTIPLY_ADD"
    height.inputs[1].default_value = HEIGHT_SCALE
    height.inputs[2].default_value = HEIGHT_OFFSET
    combine = _node(tree, "ShaderNodeCombineXYZ", "combine")
    # Combine XYZ's Y defaults to 0; the direction's Y is 1 (the sky looks along +Y at azimuth 0).
    combine.inputs["Y"].default_value = 1.0
    unit = _node(tree, "ShaderNodeVectorMath", "unit")
    unit.operation = "NORMALIZE"
    sky = _node(tree, "ShaderNodeTexSky", "sky")
    sky.sky_type = sky_type
    # The disc is off in the plane scenes: with it on, the Vector input is unavailable (probed).
    sky.sun_disc = False
    sky.altitude = ALTITUDE
    sky.air_density = AIR_DENSITY
    sky.aerosol_density = AEROSOL_DENSITY
    sky.ozone_density = OZONE_DENSITY
    emit = _node(tree, "ShaderNodeEmission", "emit")

    tree.links.new(coords.outputs["Generated"], separate.inputs["Vector"])
    tree.links.new(separate.outputs["X"], azimuth.inputs[0])
    tree.links.new(separate.outputs["Y"], height.inputs[0])
    tree.links.new(azimuth.outputs["Value"], combine.inputs["X"])
    tree.links.new(height.outputs["Value"], combine.inputs["Z"])
    tree.links.new(combine.outputs["Vector"], unit.inputs[0])
    tree.links.new(unit.outputs["Vector"], sky.inputs["Vector"])
    tree.links.new(_sky_radiance(tree, sky), emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def _world_scene(sky_type: str) -> bpy.types.Scene:
    """The plane behind the camera; the world's Background is the capped Sky Texture."""
    scene = _golden_scenes().build()
    scene.objects["GoldenPlane"].location = PLANE_BEHIND
    camera = scene.camera
    camera.data.type = "PERSP"
    camera.data.lens = WORLD_LENS
    camera.data.sensor_width = WORLD_SENSOR_WIDTH
    # The camera sits at the origin, level with the horizon, looking along +Y (a rotation of
    # pi/2 about X turns the camera's -Z into +Y).
    camera.location = (0.0, 0.0, 0.0)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)

    world = bpy.data.worlds.new("GoldenSkyWorld")
    world.use_nodes = True
    scene.world = world
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    sky = _node(tree, "ShaderNodeTexSky", "sky")
    sky.sky_type = sky_type
    tree.links.new(_sky_radiance(tree, sky), background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    return scene


def sky_single_scattering_plane_scene() -> bpy.types.Scene:
    """The SINGLE_SCATTERING Sky Texture driven by the plane's direction (capped at SKY_CLAMP)."""
    return _plane_scene("SINGLE_SCATTERING")


def sky_multiple_scattering_plane_scene() -> bpy.types.Scene:
    """The MULTIPLE_SCATTERING Sky Texture driven by the plane's direction (capped at SKY_CLAMP)."""
    return _plane_scene("MULTIPLE_SCATTERING")


def sky_single_scattering_world_scene() -> bpy.types.Scene:
    """The SINGLE_SCATTERING Sky Texture as the world, seen level with the horizon."""
    return _world_scene("SINGLE_SCATTERING")


def sky_multiple_scattering_world_scene() -> bpy.types.Scene:
    """The MULTIPLE_SCATTERING Sky Texture as the world, seen level with the horizon."""
    return _world_scene("MULTIPLE_SCATTERING")
