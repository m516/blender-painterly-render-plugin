# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's world → the core's background radiance (T5.3, SPEC §6).

The background is the radiance a ray that misses every object sees. Until M6 it is one constant
colour: the Background node linked to the Cycles World Output, as ``color · strength``, or else the
world's viewport colour. A world with no nodes, or no world at all, is black, as Blender renders it.
"""

from __future__ import annotations

from .material import (
    BLACK,
    CYCLES_TARGET,
    SURFACE_INPUT,
    WarnOnce,
    input_value,
    linked_node,
    rgb,
    scaled,
)

# The Background shader node, whose Color and Strength give the world's radiance.
BACKGROUND = "ShaderNodeBackground"


def world_radiance(world, warn) -> tuple[float, float, float]:
    """The constant background radiance of ``world``, RGB, in linear units.

    Args:
        world: a ``bpy.types.World``.
        warn: where the warnings go.

    Returns:
        The radiance: the Background node's ``Color · Strength`` when one is linked to the Cycles
        World Output, else the world's ``color``.
    """
    viewport_colour = rgb(world.color)
    # Blender 5.2 always evaluates a world's node tree (``World.use_nodes`` is deprecated), so a
    # world with no tree is the viewport colour, as is one whose output has no shader.
    if world.node_tree is None:
        return viewport_colour
    output = world.node_tree.get_output_node(CYCLES_TARGET)
    node = None if output is None else linked_node(output.inputs[SURFACE_INPUT])
    if node is None:
        return viewport_colour
    if node.bl_idname != BACKGROUND:
        warn(
            f"Painterly: the world's shader node {node.name!r} ({node.bl_idname}) is not "
            "supported before M6; the world's viewport colour is used"
        )
        return viewport_colour
    colour = rgb(input_value(node, "Color", warn))
    strength = float(input_value(node, "Strength", warn))
    return scaled(colour, strength)


def sync_world(scene_core, scene) -> None:
    """Set the core's background radiance from the scene's world.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        scene: the scene whose ``world`` is the background, e.g. ``depsgraph.scene``.

    Returns:
        None. The background is set on ``scene_core`` with ``set_background``.
    """
    world = scene.world
    radiance = BLACK if world is None else world_radiance(world, WarnOnce())
    scene_core.set_background(radiance)
