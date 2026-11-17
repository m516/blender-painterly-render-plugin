# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scenes of node batch 14: Gradient, Checker, Brick, Magic and Wave (V1X-N14).

Gradient, Checker and Brick have golden scenes (``test_golden_batch_14.py``). Magic and Wave have
golden scenes only at the quarter Scale (``QUARTER_SCALE``): against Cycles' SSE4.2 kernel
(experiment 016) those three meet the band, and the other Scales of the gap table do not. At Scale 4
and at the other Scales the Cycles-to-Painterly differences exceed the band (V1X ruling 2), so those
builders serve the export tests of ``test_sync_shader_batch_14.py`` and the gap table of the commit.

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Each
texture is driven by Texture Coordinate's Generated output and its Color drives an Emission of
``EMISSION_STRENGTH``. Every scene keeps Cycles' radiance inside the band's domain [0, DOMAIN_MAX]
(B9 rulings, "The band's domain"): every texture output lies in [0, 1] for the inputs chosen here
(each builder derives its bound), so the radiance is at most ``EMISSION_STRENGTH`` times 1.

Pattern placement (N14 card, "Checker's and Brick's discontinuities"): the golden rule compares
pixel centres, and the centres of this plane are ``(i + 0.5) / SIZE`` in Generated's x and y, with
Generated's z the constant 0.5 (a flat plane's object-space z is 0, which maps to 0.5). Measured in
float64 over all 64 x 64 pixel centres, the nearest pixel centre to a discontinuity is 1/384 of
Generated away for Checker (Scale 3) and 1/128 for Brick (Scale 4), that is 2^-8.6 and 2^-7 of
Generated, about 43690 and 131072 float32 ulps at 0.5. No edge is moved, and no band is widened.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Emission's Strength in every scene. Each texture output lies in [0, 1], so the radiance is at
# most this value, 0.5, which is inside the domain (at the default 1.0 a Generated ramp reaches
# 0.9921875596046448, one float32 step above DOMAIN_MAX = 0.9921875; N6's probe).
EMISSION_STRENGTH = 0.5

# Gradient: the Easing type (not Linear, the default); f = 3r^2 - 2r^3, r = saturate(x), in [0, 1].
GRADIENT_TYPE = "EASING"

# Checker: Scale 3 (the default is 5); the margin above is measured at this Scale.
CHECKER_SCALE = 3.0
CHECKER_COLOR1 = (0.75, 0.5, 0.25, 1.0)
CHECKER_COLOR2 = (0.125, 0.25, 0.5, 1.0)

# Brick: Scale 4; Mortar Size 1/16; Mortar Smooth 0 (a hard mortar edge, the case brick.h's
# `mortar_smooth == 0` branch); Offset 1/4 at Offset Frequency 3; Squash 1/2 at Squash Frequency 3.
# Width and Row Height keep their defaults, 0.5 and 0.25.
BRICK_SCALE = 4.0
BRICK_MORTAR_SIZE = 0.0625
BRICK_MORTAR_SMOOTH = 0.0
BRICK_OFFSET = 0.25
BRICK_OFFSET_FREQUENCY = 3
BRICK_SQUASH = 0.5
BRICK_SQUASH_FREQUENCY = 3
BRICK_COLOR1 = (0.75, 0.5, 0.25, 1.0)
BRICK_COLOR2 = (0.125, 0.25, 0.5, 1.0)
BRICK_MORTAR = (0.5, 0.5, 0.5, 1.0)

# Magic: Depth 3 (not 2, the default) at Scale 4. Distortion stays at 1.0, the default, which the
# bound needs: with distortion 1 every intermediate of svm_magic lies in [-1, 1] and the final
# division by 2 maps the colour into [0, 1] (magic.h).
MAGIC_SCALE = 4.0
MAGIC_DEPTH = 3

# Wave: Scale 1 in both builders. Only the quarter-Scale scenes have goldens (module docstring).
WAVE_SCALE = 1.0

# The Scale of the three committed Magic and Wave goldens: the smallest Scale of the N14 gap table
# (0.25). Against Cycles' SSE4.2 kernel (experiment 016, render_golden.py) each of the three meets
# the band (magic 0.875, wave bands 0.75, wave rings 0.625 band units); the other Scales of the
# ladder miss it. Each scene's own lever band is in the commit message.
QUARTER_SCALE = 0.25


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree(**variant: object) -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene's plane material, with its node tree emptied for this batch's tree.

    Args:
        **variant: build()'s keywords, the lever variants of measure_levers.py; none gives the
            committed scene.
    """
    scene = _golden_scenes().build(**variant)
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


def _emit(tree: bpy.types.NodeTree, output: bpy.types.Node, source: bpy.types.NodeSocket) -> None:
    """Emission of EMISSION_STRENGTH, its Color linked from ``source``, into the Surface."""
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(source, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def gradient_scene(**variant: object) -> bpy.types.Scene:
    """Generated drives an Easing Gradient, whose Color drives the Emission.

    Generated lies in [0, 1] on the plane. Easing is f = 3r^2 - 2r^3 with r = saturate(x)
    (gradient.h), which is continuous, and Fac is saturated to [0, 1], so the colour is (f, f, f)
    with f in [0, 1]
    and the radiance is at most EMISSION_STRENGTH.
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    gradient = _node(tree, "ShaderNodeTexGradient", "gradient")
    gradient.gradient_type = GRADIENT_TYPE
    tree.links.new(coords.outputs["Generated"], gradient.inputs["Vector"])
    _emit(tree, output, gradient.outputs["Color"])
    return scene


def checker_scene(**variant: object) -> bpy.types.Scene:
    """Generated drives a Checker of Scale 3, whose Color is one of two constant colours.

    The Color is CHECKER_COLOR1 or CHECKER_COLOR2, both in [0, 1], so the radiance is at most
    EMISSION_STRENGTH * 0.75 = 0.375. The two colours differ in every channel, so every
    channel of the render takes two values.
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    checker = _node(tree, "ShaderNodeTexChecker", "checker")
    checker.inputs["Scale"].default_value = CHECKER_SCALE
    checker.inputs["Color1"].default_value = CHECKER_COLOR1
    checker.inputs["Color2"].default_value = CHECKER_COLOR2
    tree.links.new(coords.outputs["Generated"], checker.inputs["Vector"])
    _emit(tree, output, checker.outputs["Color"])
    return scene


def brick_scene(**variant: object) -> bpy.types.Scene:
    """Generated drives a Brick of Scale 4 with hard mortar, offset and squash, into the Emission.

    The Brick's Color is ``color1 * (1 - f) + mortar * f`` with f in {0, 1} (Mortar Smooth 0), where
    color1 is a convex mix of BRICK_COLOR1 and BRICK_COLOR2 (brick.h). Every input lies in
    [0, 0.75], so the Color lies in [0, 0.75] and the radiance is at most EMISSION_STRENGTH * 0.75.
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    brick = _node(tree, "ShaderNodeTexBrick", "brick")
    brick.offset = BRICK_OFFSET
    brick.offset_frequency = BRICK_OFFSET_FREQUENCY
    brick.squash = BRICK_SQUASH
    brick.squash_frequency = BRICK_SQUASH_FREQUENCY
    brick.inputs["Scale"].default_value = BRICK_SCALE
    brick.inputs["Mortar Size"].default_value = BRICK_MORTAR_SIZE
    brick.inputs["Mortar Smooth"].default_value = BRICK_MORTAR_SMOOTH
    brick.inputs["Color1"].default_value = BRICK_COLOR1
    brick.inputs["Color2"].default_value = BRICK_COLOR2
    brick.inputs["Mortar"].default_value = BRICK_MORTAR
    tree.links.new(coords.outputs["Generated"], brick.inputs["Vector"])
    _emit(tree, output, brick.outputs["Color"])
    return scene


def magic_scene(node_scale: float = MAGIC_SCALE, **variant: object) -> bpy.types.Scene:
    """Generated drives a Magic texture of Depth 3 and Scale 4, into the Emission.

    With Distortion 1 every intermediate of svm_magic lies in [-1, 1] (each sin and cos is bounded,
    and the multiplications are by 1), and the final division by 2 leaves each component in
    [-0.5, 0.5], so the colour 0.5 - x lies in [0, 1]. The radiance is at most EMISSION_STRENGTH.
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    magic = _node(tree, "ShaderNodeTexMagic", "magic")
    magic.turbulence_depth = MAGIC_DEPTH
    magic.inputs["Scale"].default_value = node_scale
    tree.links.new(coords.outputs["Generated"], magic.inputs["Vector"])
    _emit(tree, output, magic.outputs["Color"])
    return scene


def wave_scene(node_scale: float = WAVE_SCALE, **variant: object) -> bpy.types.Scene:
    """Generated drives a Wave of Bands along the Diagonal with the Triangle profile.

    The triangle profile is continuous and lies in [0, 1] (wave.h), so the radiance is at most
    EMISSION_STRENGTH.
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    wave = _node(tree, "ShaderNodeTexWave", "wave")
    wave.wave_type = "BANDS"
    wave.bands_direction = "DIAGONAL"
    wave.wave_profile = "TRI"
    wave.inputs["Scale"].default_value = node_scale
    tree.links.new(coords.outputs["Generated"], wave.inputs["Vector"])
    _emit(tree, output, wave.outputs["Color"])
    return scene


def wave_rings_scene(node_scale: float = WAVE_SCALE, **variant: object) -> bpy.types.Scene:
    """Generated drives a Wave of Rings around the origin with the Spherical direction and Sawtooth.

    The sawtooth profile lies in [0, 1) (wave.h) and jumps at each wrap. Its export is tested; its
    golden is not committed (module docstring).
    """
    scene, tree = _plane_tree(**variant)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    wave = _node(tree, "ShaderNodeTexWave", "wave")
    wave.wave_type = "RINGS"
    wave.rings_direction = "SPHERICAL"
    wave.wave_profile = "SAW"
    wave.inputs["Scale"].default_value = node_scale
    tree.links.new(coords.outputs["Generated"], wave.inputs["Vector"])
    _emit(tree, output, wave.outputs["Color"])
    return scene


def magic_quarter_scale_scene() -> bpy.types.Scene:
    """magic_scene at QUARTER_SCALE (the golden scene of Magic)."""
    return magic_scene(node_scale=QUARTER_SCALE)


def wave_bands_quarter_scale_scene() -> bpy.types.Scene:
    """wave_scene (Bands, Diagonal, Triangle) at QUARTER_SCALE (the golden scene of Wave Bands)."""
    return wave_scene(node_scale=QUARTER_SCALE)


def wave_rings_quarter_scale_scene() -> bpy.types.Scene:
    """wave_rings_scene (Rings, Spherical, Sawtooth) at QUARTER_SCALE (Wave Rings' golden scene)."""
    return wave_rings_scene(node_scale=QUARTER_SCALE)


def magic_baked_scene() -> bpy.types.Scene:
    """magic_scene on the baked plane, rendered with centred references (experiment 019)."""
    return magic_scene(baked=True)


def wave_bands_baked_scene() -> bpy.types.Scene:
    """wave_scene (BANDS) on the baked plane; centred references (experiment 019)."""
    return wave_scene(baked=True)


def wave_rings_baked_scene() -> bpy.types.Scene:
    """wave_rings_scene on the baked plane; centred references (experiment 019)."""
    return wave_rings_scene(baked=True)
