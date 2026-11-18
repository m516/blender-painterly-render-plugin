# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's world → the core's background radiance (T5.3, SPEC §6).

The background is the radiance a ray that misses every object sees. A world whose node graph the
node table can export is a node background (B8, :func:`sync_world`). Any other world falls back to
one constant colour, read as Cycles reads a world
(``intern/cycles/blender/shader.cpp:1772-1797``): the Background node linked to the Cycles World
Output, as ``color · strength``. A world whose output
has no shader linked is black. A node tree with no Cycles output is black too, since Cycles has no
shader for the background then (``shader.cpp:1349``). Only a world with no node tree uses its
viewport colour, and so does a world whose linked shader is not a Background (with a warning). No
world at all is black. The view layer's ``world_override``, when set, replaces the scene's world
(``shader.cpp:1772``).
"""

from __future__ import annotations

from .image import end_sync
from .material import (
    BLACK,
    CYCLES_TARGET,
    SURFACE_INPUT,
    WarnOnce,
    fallback_message,
    input_value,
    linked_node,
    rgb,
    scaled,
)
from .shader.export import (
    animated_image_messages,
    colourspace_messages,
    export_world,
    tiled_image_messages,
    unprovided_output_messages,
)
from .shader.flatten import PainterlyUnsupportedNode, flatten_tree
from .shader.node_table import PainterlyUnknownNode

# The Background shader node, whose Color and Strength give the world's radiance.
BACKGROUND = "ShaderNodeBackground"


def world_radiance(world, warn) -> tuple[float, float, float]:
    """The constant background radiance of ``world``, RGB, in linear units.

    Args:
        world: a ``bpy.types.World``.
        warn: where the warnings go.

    Returns:
        The radiance: the Background node's ``Color · Strength`` when one is linked to the Cycles
        World Output; black when the output has no shader linked; the world's ``color`` when the
        world has no node tree, or when the linked shader is not a Background (with a warning).
    """
    viewport_colour = rgb(world.color)
    # Blender 5.2 always evaluates a world's node tree (``World.use_nodes`` is deprecated), so this
    # branch is the one Cycles takes for a world with no tree (``shader.cpp:1795-1797``).
    if world.node_tree is None:
        return viewport_colour
    output = world.node_tree.get_output_node(CYCLES_TARGET)
    node = None if output is None else linked_node(output.inputs[SURFACE_INPUT])
    if node is None:
        # Cycles' output then has no shader, and the background renders black.
        return BLACK
    if node.bl_idname != BACKGROUND:
        warn(
            f"Painterly: the world's shader node {node.name!r} ({node.bl_idname}) is not "
            "supported yet; the world's viewport colour is used: replace the node with a "
            "Background node (see docs/install.md)"
        )
        return viewport_colour
    colour = rgb(input_value(node, "Color", warn))
    strength = float(input_value(node, "Strength", warn))
    return scaled(colour, strength)


def _has_cycles_output(world) -> bool:
    """Whether ``world`` has a node tree with a Cycles output (B8 exports only such a world)."""
    return (
        world is not None
        and world.node_tree is not None
        and (world.node_tree.get_output_node(CYCLES_TARGET) is not None)
    )


def sync_world(scene_core, scene, world_override=None, stats=None, images=None) -> None:
    """Set the core's background from the world the frame renders with.

    A world whose node graph the node table can export becomes a node background (B8,
    ``Scene.set_background_shader``). A world whose output's Surface is unlinked is such a graph
    with no link to the output, so it is black. Any other world takes the constant radiance of
    :func:`world_radiance`, with one warning naming the node that the table lacks.

    It is the sync's last step, so it ends the sync's colour-space cache
    (:func:`~sync.image.end_sync`).

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        scene: the scene whose ``world`` is the background, e.g. ``depsgraph.scene``.
        world_override: the view layer's ``world_override`` (``depsgraph.view_layer``), or ``None``
            when it is unset. When set it replaces ``scene.world``, as Cycles reads it
            (``intern/cycles/blender/shader.cpp:1772``).
        stats: the :class:`~sync.geometry.SyncStats` whose ``warnings`` receive the node-graph
            fallback's message, or ``None``. The message is emitted once through a
            :class:`WarnOnce` whether or not ``stats`` is given.
        images: the images added so far in this sync, as
            ``{(image, interpolation, extension): index}``, updated in place (see
            :func:`~sync.shader.export.export_world`), or ``None`` for a new dict.

    Returns:
        None. The background is set on ``scene_core``.
    """
    world = scene.world if world_override is None else world_override
    warn = WarnOnce()

    def record(message: str) -> None:
        """Warn once, and keep the message in the stats when there are any."""
        warn(message)
        if stats is not None:
            stats.warnings.append(message)

    try:
        if _has_cycles_output(world):
            try:
                flat = flatten_tree(world.node_tree)
                pending = (
                    tiled_image_messages(flat, images)
                    + colourspace_messages(flat, images)
                    + animated_image_messages(flat)
                    + unprovided_output_messages(flat)
                )
                export_world(scene_core, flat, images)
            except (PainterlyUnsupportedNode, PainterlyUnknownNode) as error:
                record(fallback_message(error, f"the world {world.name!r}"))
            else:
                for message in pending:
                    record(message)
                return
        radiance = BLACK if world is None else world_radiance(world, warn)
        scene_core.set_background(radiance)
    finally:
        # The sync's last step (sync.build_scene): its colour-space classes end with it (ADDON-3).
        end_sync()
