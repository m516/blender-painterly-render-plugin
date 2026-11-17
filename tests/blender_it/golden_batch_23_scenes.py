# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 23 (V1X-N23): the Metallic BSDF.

Each builder starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``), replaces the node tree of its one material with its own tree, gives the scene a
constant world, and returns the scene. The plane is opaque and covers the image, so the only light
is the world, reflected by the Metallic BSDF at each pixel: the radiance is the Fresnel reflectance
times the world's value. The world is a Background of WORLD_GREY, so the radiance stays in the
band's domain [0, DOMAIN_MAX] (B9 rulings, "The band's domain"): the reflectance of a conductor is
at most 1 and the multiscatter GGX's energy is at most 1, so the radiance is at most WORLD_GREY.

The colour of the F82 scenes is a Color Ramp of Generated (N5's row), as in batch 21, so every
channel varies. The physical conductor's colour is constant, so its Roughness is Generated's
average, which varies over the plane; without a varying input its image would be constant and the
golden rule's non-degeneracy would refuse it.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of the F82 scenes: two stops at 0 and 1, each channel at most RAMP_MAX = 0.875 and
# differing between the stops (batch 21's ramp).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)

# The world: a Background of this grey at Strength 1. Every reflected ray of a plane seen head-on
# reaches it, so the radiance is the reflectance times WORLD_GREY <= 0.75 < DOMAIN_MAX.
WORLD_GREY = 0.75
WORLD_NAME = "batch 23 world"

# Gold's complex IOR and Extinction per channel (the physical conductor scene; the node's defaults
# are a different metal). Blender's float32 sockets hold these decimals to float32 precision.
GOLD_IOR = (0.143, 0.374, 1.442)
GOLD_EXTINCTION = (3.983, 2.385, 1.603)
# The Roughness of the scenes whose Roughness is a constant (Blender's default is 0.5).
ROUGHNESS = 0.5


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _world() -> bpy.types.World:
    """A world of one Background of WORLD_GREY at Strength 1 into the world output."""
    for world in list(bpy.data.worlds):
        if world.name == WORLD_NAME:
            bpy.data.worlds.remove(world)
    world = bpy.data.worlds.new(WORLD_NAME)
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (WORLD_GREY, WORLD_GREY, WORLD_GREY, 1.0)
    background.inputs["Strength"].default_value = 1.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    return world


def _metallic_scene(
    distribution: str,
    fresnel_type: str,
    *,
    ramp_colour: bool,
    gold: bool,
) -> bpy.types.Scene:
    """The plane under one Metallic BSDF, lit by the world.

    Args:
        distribution: the node's ``distribution`` identifier (BECKMANN, GGX or MULTI_GGX).
        fresnel_type: the node's ``fresnel_type`` identifier (F82 or PHYSICAL_CONDUCTOR).
        ramp_colour: whether Base Color is a Color Ramp of Generated (an F82 scene's colour).
        gold: whether IOR and Extinction are GOLD_IOR and GOLD_EXTINCTION.
    """
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    coords = tree.nodes.new("ShaderNodeTexCoord")
    coords.name = "coords"
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.name = "output"
    metallic = tree.nodes.new("ShaderNodeBsdfMetallic")
    metallic.name = "metallic"
    metallic.distribution = distribution
    metallic.fresnel_type = fresnel_type
    metallic.inputs["Roughness"].default_value = ROUGHNESS
    if ramp_colour:
        ramp = tree.nodes.new("ShaderNodeValToRGB")
        ramp.name = "ramp"
        elements = ramp.color_ramp.elements
        elements[0].position = 0.0
        elements[0].color = (*RAMP_LOW, 1.0)
        elements[1].position = 1.0
        elements[1].color = (*RAMP_HIGH, 1.0)
        tree.links.new(coords.outputs["Generated"], ramp.inputs["Fac"])
        tree.links.new(ramp.outputs["Color"], metallic.inputs["Base Color"])
    if gold:
        metallic.inputs["IOR"].default_value = GOLD_IOR
        metallic.inputs["Extinction"].default_value = GOLD_EXTINCTION
    if not ramp_colour:
        tree.links.new(coords.outputs["Generated"], metallic.inputs["Roughness"])
    tree.links.new(metallic.outputs["BSDF"], output.inputs["Surface"])
    scene.world = _world()
    return scene


def f82_ggx_scene() -> bpy.types.Scene:
    """F82 Tint, GGX, Roughness 0.5, Base Color a ramp of Generated."""
    return _metallic_scene("GGX", "F82", ramp_colour=True, gold=False)


def f82_beckmann_scene() -> bpy.types.Scene:
    """F82 Tint, Beckmann, Roughness 0.5, Base Color a ramp of Generated."""
    return _metallic_scene("BECKMANN", "F82", ramp_colour=True, gold=False)


def f82_multi_ggx_scene() -> bpy.types.Scene:
    """F82 Tint, Multiscatter GGX, Roughness 0.5, Base Color a ramp of Generated."""
    return _metallic_scene("MULTI_GGX", "F82", ramp_colour=True, gold=False)


def physical_gold_scene() -> bpy.types.Scene:
    """Physical Conductor, GGX, gold's IOR and Extinction, Roughness Generated's average."""
    return _metallic_scene("GGX", "PHYSICAL_CONDUCTOR", ramp_colour=False, gold=True)
