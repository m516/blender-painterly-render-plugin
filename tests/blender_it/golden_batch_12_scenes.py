# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 12: Mix Shader and Add Shader (N12), and the batch's world.

Each mixer builder starts from B9's ``build()`` (the plane, the camera and the film of
``golden_scenes``), replaces the node tree of that scene's one material with its own tree, and
returns the scene. Both scenes keep Cycles' radiance inside the band's domain [0, DOMAIN_MAX] (B9
rulings, "The band's domain"): each emitter driven by Texture Coordinate's Generated output runs at
``EMISSION_STRENGTH``, and each builder derives its scene's bound. ``background_world`` is the world
of the Background node's export test; it is a builder and not a golden scene, because B9's plane
covers every pixel (N12 card, ``## Open for Opus`` 2).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each mixer
builder lazily by path (``_batch_builder``), so this module is loaded only when its scene is
rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Emission's Strength in both mixer scenes, for both emitters. At Strength 1.0 each scene leaves
# the band's domain. The Mix scene's Generated emitter reaches 0.9921875596046448 on a pixel centre
# (N6's probe) at fac 0, one float32 step above DOMAIN_MAX = 0.9921875. The Add scene's normalised
# emitter's largest component reaches 1.0 at the corner (x, y) = (0, 0) of its Generated box, where
# N = (0, 0, 1) (a supremum: the corner is not a pixel centre), and its constant emitter 0.75, so
# their sum reaches 1.75. At 0.5 each scene's radiance stays inside the domain: its bound is derived
# in its builder.
EMISSION_STRENGTH = 0.5

# The constant Emission Color of the second emitter, in each mixer scene (linear RGB, dyadic). The
# first emitter's Color is linked from Generated, so it has no constant colour.
MIX_CONSTANT_COLOR = (0.5, 0.25, 0.125)
ADD_CONSTANT_COLOR = (0.25, 0.5, 0.75)

# The world of the Background node's export test: a Background of this Color and this Strength.
WORLD_COLOR = (0.125, 0.25, 0.5, 1.0)
WORLD_STRENGTH = 2.0
WORLD_NAME = "batch 12 world"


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
    """The reference scene's plane material, with its node tree emptied for this batch's tree.

    The plane is the object ``GoldenPlane`` of ``build()``, whose one material is the one the tree
    is replaced in (N1's ruling: ``build()`` supplies the plane, the camera and the film).
    """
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


def mix_shader_scene() -> bpy.types.Scene:
    """Generated blends two emitters through a Mix Shader, with Generated also driving Fac.

    The plane's surface is ``mix``. Its ``Shader`` input is ``emit1``, an Emission whose Color is
    Generated, and its ``Shader_001`` is ``emit2``, an Emission of MIX_CONSTANT_COLOR; both have
    Strength EMISSION_STRENGTH. Its Fac is Generated. So the plane's radiance is
    ``0.5 * G * (1 - fac) + 0.5 * C * fac``, with G the Generated colour, fac its factor, and C
    MIX_CONSTANT_COLOR. Each component of G lies in [0, 1] and C's largest is 0.5, so the radiance
    is at most max(0.5 * 0.9921875596046448, 0.5 * 0.5) = 0.4960937798 (the Generated bound, which
    is one float32 step above the dyadic 0.9921875 / 2 = 0.49609375), well inside the domain. Every
    channel varies: the R channel through G.x, the G channel through G.y and every channel through
    fac.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit1 = _node(tree, "ShaderNodeEmission", "emit1")
    emit2 = _node(tree, "ShaderNodeEmission", "emit2")
    mix = _node(tree, "ShaderNodeMixShader", "mix")
    emit1.inputs["Strength"].default_value = EMISSION_STRENGTH
    emit2.inputs["Color"].default_value = (*MIX_CONSTANT_COLOR, 1.0)
    emit2.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Generated"], emit1.inputs["Color"])
    tree.links.new(coords.outputs["Generated"], mix.inputs["Fac"])
    tree.links.new(emit1.outputs["Emission"], mix.inputs["Shader"])
    tree.links.new(emit2.outputs["Emission"], mix.inputs["Shader_001"])
    tree.links.new(mix.outputs["Shader"], output.inputs["Surface"])
    return scene


def add_shader_scene() -> bpy.types.Scene:
    """Normalised Generated and a constant emitter summed through an Add Shader.

    The plane's surface is ``add``. Its ``Shader`` input is ``emit1``, an Emission whose Color is
    ``normalize`` (a Vector Math NORMALIZE of Generated), and its ``Shader_001`` is ``emit2``, an
    Emission of ADD_CONSTANT_COLOR; both have Strength EMISSION_STRENGTH. An add has no factor, so
    the plane's radiance is ``0.5 * N + 0.5 * C`` with ``N = G / |G|``. Generated is
    ``G = (x, y, 0.5)``: the plane's z is the constant 0.5, so a plain Generated link would leave
    blue constant. Normalising makes every channel depend on x and y. Each component of G is
    non-negative, so each component of N is in [0, 1] (N is a unit vector, so no component exceeds
    1). The radiance is therefore at most ``0.5 * 1 + 0.5 * 0.75 = 0.875``, inside the domain.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    normalize = _node(tree, "ShaderNodeVectorMath", "normalize")
    normalize.operation = "NORMALIZE"
    emit1 = _node(tree, "ShaderNodeEmission", "emit1")
    emit2 = _node(tree, "ShaderNodeEmission", "emit2")
    add = _node(tree, "ShaderNodeAddShader", "add")
    emit1.inputs["Strength"].default_value = EMISSION_STRENGTH
    emit2.inputs["Color"].default_value = (*ADD_CONSTANT_COLOR, 1.0)
    emit2.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Generated"], normalize.inputs["Vector"])
    tree.links.new(normalize.outputs["Vector"], emit1.inputs["Color"])
    tree.links.new(emit1.outputs["Emission"], add.inputs["Shader"])
    tree.links.new(emit2.outputs["Emission"], add.inputs["Shader_001"])
    tree.links.new(add.outputs["Shader"], output.inputs["Surface"])
    return scene


def background_world() -> bpy.types.World:
    """The world of the Background node's export test: one Background node and the world output.

    The world is Blender's default tree (output and Background) with the Background's Color set to
    WORLD_COLOR and its Strength to WORLD_STRENGTH, linked to the world output's Surface. It is not
    a golden scene: B9's harness renders a material on a plane and has no world scene (N12 card,
    ``## Open for Opus`` 2). A world of the same name from an earlier call is removed first, so the
    datablock keeps its name.
    """
    for world in list(bpy.data.worlds):
        if world.name == WORLD_NAME:
            bpy.data.worlds.remove(world)
    world = bpy.data.worlds.new(WORLD_NAME)
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    background.inputs["Color"].default_value = WORLD_COLOR
    background.inputs["Strength"].default_value = WORLD_STRENGTH
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    return world
