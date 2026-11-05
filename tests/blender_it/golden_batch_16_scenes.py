# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 16 (N16): the converters that have one row each.

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Every
scene's emission plane is driven by ``NORMAL``, the unit vector of Generated (a Vector Math
NORMALIZE). Generated's z is the plane's constant 0.5, so Generated alone leaves blue constant; the
normalised vector varies in every component, and every component lies in [0, 1] because Generated's
components are non-negative (N12's add scene uses the same trick).

Every scene's Emission Strength is ``EMISSION_STRENGTH``, so Cycles' radiance is at most
``EMISSION_STRENGTH * m`` where ``m`` is the largest value the scene's colour can take; each builder
states its ``m`` and the bound follows. The largest ``m`` is 1.5 (Bright/Contrast), so the largest
radiance is 0.75, below DOMAIN_MAX = 0.9921875: every scene stays inside the band's domain
[0, DOMAIN_MAX] (B9 rulings, "The band's domain").

Mix and Map Range have no scene: their rows are not in this batch (see ``node_table.py``).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Emission's Strength in every scene. 0.5 is a dyadic rational, so the scaling is exact in
# float32; each builder's bound multiplies it by the colour's largest value.
EMISSION_STRENGTH = 0.5

# Clamp: the MINMAX scene clamps Generated's average to [0.25, 0.75]; the RANGE scene gives the
# bounds reversed, which Cycles sorts (clamp.h: min > max swaps them), so the same interval.
CLAMP_LOW = 0.25
CLAMP_HIGH = 0.75

# Invert: the factor, not the default 1.0, so the linkless Fac socket's default is exported.
INVERT_FAC = 0.75

# Gamma: an exponent other than the default 1.0 (Gamma's default is an identity).
GAMMA_EXPONENT = 2.0

# Brightness / Contrast: Cycles maps x to (1 + contrast) * x + (bright - contrast / 2), which with
# these values is 1.5 * x, so its largest output is 1.5 (color_util.h:373, a and b).
BRIGHT = 0.25
CONTRAST = 0.5
BRIGHT_CONTRAST_MAX = 1.5

# Hue / Saturation / Value: a hue shift, a halved saturation and a value of 0.75. Cycles' value is
# multiplied by V and the RGB is at most V, so the largest output is 0.75 (hsv.h:25-31).
HUE = 0.25
SATURATION = 0.5
VALUE = 0.75
HUE_SATURATION_MAX = 0.75

# The unit vector of Generated has every component in [0, 1] (see the module docstring).
UNIT_MAX = 1.0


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
    """The reference scene's plane material, with its node tree emptied for this batch's tree."""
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


def _unit_generated(tree: bpy.types.NodeTree) -> bpy.types.NodeSocket:
    """Generated, normalised: the socket that every scene's converter reads.

    Returns:
        The ``Vector`` output of a Vector Math NORMALIZE node whose input is Generated.
    """
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    normalize = _node(tree, "ShaderNodeVectorMath", "normalize")
    normalize.operation = "NORMALIZE"
    tree.links.new(coords.outputs["Generated"], normalize.inputs["Vector"])
    return normalize.outputs["Vector"]


def _emit(tree: bpy.types.NodeTree, output: bpy.types.Node, colour: bpy.types.NodeSocket) -> None:
    """An Emission of Strength EMISSION_STRENGTH coloured by ``colour``, on the output's Surface."""
    emission = _node(tree, "ShaderNodeEmission", "emit")
    emission.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(colour, emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])


def clamp_scene(mode: str, low: float, high: float) -> bpy.types.Scene:
    """Generated's average clamped by a Clamp node of ``mode``, shown as grey.

    The Clamp's Value is Generated (a vector converted to a float), so the output varies with x
    and y. Its largest value is ``high`` in both modes, so the radiance is at most
    ``EMISSION_STRENGTH * high`` (0.375 with HIGH = 0.75), inside the domain.

    Args:
        mode: ``MINMAX`` or ``RANGE``, Clamp's ``clamp_type``.
        low: the Clamp's Min.
        high: the Clamp's Max.

    Returns:
        The golden scene.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    clamp = _node(tree, "ShaderNodeClamp", "clamp")
    clamp.clamp_type = mode
    clamp.inputs["Min"].default_value = low
    clamp.inputs["Max"].default_value = high
    tree.links.new(coords.outputs["Generated"], clamp.inputs["Value"])
    _emit(tree, output, clamp.outputs["Result"])
    return scene


def clamp_minmax_scene() -> bpy.types.Scene:
    """Clamp, MINMAX mode: Generated's average clamped to [CLAMP_LOW, CLAMP_HIGH]."""
    return clamp_scene("MINMAX", CLAMP_LOW, CLAMP_HIGH)


def clamp_range_scene() -> bpy.types.Scene:
    """Clamp, RANGE mode with the bounds reversed: Cycles sorts them to [CLAMP_LOW, CLAMP_HIGH]."""
    return clamp_scene("RANGE", CLAMP_HIGH, CLAMP_LOW)


def invert_scene() -> bpy.types.Scene:
    """Invert of the unit vector with Fac INVERT_FAC: the colour is 1 - N blended by Fac.

    The output is ``(1 - f) * N + f * (1 - N)`` with f = INVERT_FAC, so each component is in [0, 1]
    and the radiance is at most ``EMISSION_STRENGTH * UNIT_MAX`` (0.5).
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    invert = _node(tree, "ShaderNodeInvert", "invert")
    invert.inputs["Fac"].default_value = INVERT_FAC
    tree.links.new(_unit_generated(tree), invert.inputs["Color"])
    _emit(tree, output, invert.outputs["Color"])
    return scene


def gamma_scene() -> bpy.types.Scene:
    """Gamma of the unit vector with an exponent of GAMMA_EXPONENT: each component is N ** 2.

    N is in [0, 1], so the output is too and the radiance is at most ``EMISSION_STRENGTH``.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    gamma = _node(tree, "ShaderNodeGamma", "gamma")
    gamma.inputs["Gamma"].default_value = GAMMA_EXPONENT
    tree.links.new(_unit_generated(tree), gamma.inputs["Color"])
    _emit(tree, output, gamma.outputs["Color"])
    return scene


def brightness_contrast_scene() -> bpy.types.Scene:
    """Bright/Contrast of the unit vector: each component becomes 1.5 * N (see BRIGHT_CONTRAST_MAX).

    The radiance is at most ``EMISSION_STRENGTH * BRIGHT_CONTRAST_MAX`` (0.75), inside the domain.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    bright = _node(tree, "ShaderNodeBrightContrast", "bright")
    bright.inputs["Bright"].default_value = BRIGHT
    bright.inputs["Contrast"].default_value = CONTRAST
    tree.links.new(_unit_generated(tree), bright.inputs["Color"])
    _emit(tree, output, bright.outputs["Color"])
    return scene


def hue_saturation_scene() -> bpy.types.Scene:
    """Hue/Saturation/Value of the unit vector with a hue shift, a halved saturation and V = VALUE.

    Fac keeps its default 1.0, so the output is the adjusted colour. Its largest component is at
    most VALUE, so the radiance is at most ``EMISSION_STRENGTH * HUE_SATURATION_MAX`` (0.375).
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    hue_sat = _node(tree, "ShaderNodeHueSaturation", "hue_sat")
    hue_sat.inputs["Hue"].default_value = HUE
    hue_sat.inputs["Saturation"].default_value = SATURATION
    hue_sat.inputs["Value"].default_value = VALUE
    tree.links.new(_unit_generated(tree), hue_sat.inputs["Color"])
    _emit(tree, output, hue_sat.outputs["Color"])
    return scene


def separate_combine_color_scene(mode: str) -> bpy.types.Scene:
    """Separate Color and Combine Color of ``mode``, with the three channels permuted.

    Separate Color reads the unit vector in ``mode`` and gives its three outputs (Red, Green, Blue,
    whatever the mode names them); Combine Color in the same mode takes them back as (Blue, Red,
    Green), a cyclic permutation. Every output of Separate in these modes is in [0, 1], and both
    conversions map [0, 1] components to [0, 1] channels, so the radiance is at most
    ``EMISSION_STRENGTH * UNIT_MAX``. The permutation makes each channel of the output a different
    component, so a swapped socket changes the image.

    Args:
        mode: ``RGB``, ``HSV`` or ``HSL``, the mode of both nodes.

    Returns:
        The golden scene.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    separate = _node(tree, "ShaderNodeSeparateColor", "separate")
    combine = _node(tree, "ShaderNodeCombineColor", "combine")
    separate.mode = mode
    combine.mode = mode
    tree.links.new(_unit_generated(tree), separate.inputs["Color"])
    tree.links.new(separate.outputs["Blue"], combine.inputs["Red"])
    tree.links.new(separate.outputs["Red"], combine.inputs["Green"])
    tree.links.new(separate.outputs["Green"], combine.inputs["Blue"])
    _emit(tree, output, combine.outputs["Color"])
    return scene


def separate_combine_color_rgb_scene() -> bpy.types.Scene:
    """Separate and Combine Color in RGB mode (the default mode of both nodes)."""
    return separate_combine_color_scene("RGB")


# The HSV and HSL scenes are not registered in golden_scenes.py: they miss the band (V1X-N16 golden
# gaps, measured with max |P - C| = 1.979e-09 and 2.445e-09 against BAND = 2^-30). Their builders
# stay here, so experiment 016 can render them with the same recipe.
def separate_combine_color_hsv_scene() -> bpy.types.Scene:
    """Separate and Combine Color in HSV mode (a golden gap: not registered)."""
    return separate_combine_color_scene("HSV")


def separate_combine_color_hsl_scene() -> bpy.types.Scene:
    """Separate and Combine Color in HSL mode (a golden gap: not registered)."""
    return separate_combine_color_scene("HSL")


def separate_combine_xyz_scene() -> bpy.types.Scene:
    """Separate XYZ and Combine XYZ with the three components permuted: the vector (Z, X, Y).

    Every component of the unit vector is in [0, 1], so the radiance is at most
    ``EMISSION_STRENGTH * UNIT_MAX``.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    separate = _node(tree, "ShaderNodeSeparateXYZ", "separate")
    combine = _node(tree, "ShaderNodeCombineXYZ", "combine")
    tree.links.new(_unit_generated(tree), separate.inputs["Vector"])
    tree.links.new(separate.outputs["Z"], combine.inputs["X"])
    tree.links.new(separate.outputs["X"], combine.inputs["Y"])
    tree.links.new(separate.outputs["Y"], combine.inputs["Z"])
    _emit(tree, output, combine.outputs["Vector"])
    return scene
