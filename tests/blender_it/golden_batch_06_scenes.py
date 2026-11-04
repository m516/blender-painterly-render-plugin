# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 6: Texture Coordinate and Mapping (N6).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Both
scenes keep Cycles' radiance inside the band's domain [0, DOMAIN_MAX] (B9 rulings, "The band's
domain"): the Texture Coordinate scene by Generated's own range, the Mapping scene by its inputs.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Mapping node's inputs in the mapping scene (POINT sockets; Vector is linked from Object).
# Location and Scale are not Cycles' defaults, so the transform is non-trivial (fold_mapping's
# bypass needs Location zero and Scale one, constant_fold.cpp:583-592). Rotation is 0.5 radians
# about Y: a point's z then varies with its x, so the output's blue channel varies too (a flat
# plane's Object coordinates have z = 0, and a POINT mapping with zero rotation keeps z constant).
#
# Derivation (kernel/svm/mapping_util.h:24-25, POINT: out = R(v * scale) + location). On the plane,
# z = 0 and |x|, |y| <= 1. For R = R_y(0.5), R(v) = (cos(0.5) x, y, -sin(0.5) x) when z = 0. With
# Scale 0.5 and Location 0.5, each output component is
#   x: 0.5 + 0.5 cos(0.5) x  in  [0.5 - 0.5 cos(0.5), 0.5 + 0.5 cos(0.5)] = [0.0612, 0.9388]
#   y: 0.5 + 0.5 y           in  [0, 1]
#   z: 0.5 - 0.5 sin(0.5) x  in  [0.5 - 0.5 sin(0.5), 0.5 + 0.5 sin(0.5)] = [0.2603, 0.7397]
# so every component lies in [0, 1], and y reaches 1.0 at the plane's corners. The maximum over the
# plane is measured by the "N6 probe" quoted in this commit's message: over a 201 x 201 grid that
# contains the corners, max (0.9387912750244141, 1.0, 0.7397127747535706), min (0.0612..., 0.0,
# 0.2602...). Both scenes use EMISSION_STRENGTH = 0.5, so the radiance is at most 0.5 * 1.0 = 0.5.
MAPPING_LOCATION = (0.5, 0.5, 0.5)
MAPPING_ROTATION = (0.0, 0.5, 0.0)
MAPPING_SCALE = (0.5, 0.5, 0.5)

# The Emission's Strength in both scenes. Each scene's Vector or Generated lies in [0, 1], so the
# radiance is at most this value (see texcoord_scene and mapping_scene). At the default 1.0 the
# texture-coordinate render reaches 0.9921875596046448 (one float32 step above DOMAIN_MAX), as the
# "N6 probe" of this commit's message measures. The mapping scene's bound at 1.0 is 1.0, a plane
# corner that no pixel centre reaches (its render at 1.0 peaks at 0.9921875), but the domain is
# decided on the bound, not on which pixel centres a 64 px grid happens to hit; 0.5 keeps both
# scenes' bounds, and so their renders, inside the band's domain.
EMISSION_STRENGTH = 0.5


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


def texcoord_scene() -> bpy.types.Scene:
    """Generated drives the Emission's Color (B9's own scene, rebuilt as this batch's tree).

    Generated runs over the plane's bounding box, so each component lies in [0, 1]. The Emission's
    Strength is EMISSION_STRENGTH = 0.5 (N5's precedent): with the default 1.0 Cycles' float32
    radiance reaches 0.9921875596046448, one ulp above DOMAIN_MAX = 0.9921875.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def mapping_scene() -> bpy.types.Scene:
    """Object drives the Mapping's Vector; the Mapping's Vector is the Emission's Color.

    Object is the object-space position of each hit (``NODE_TEXCO_OBJECT``): the plane's local
    coordinates, in [-1, 1] in x and y and 0 in z. Mapping is POINT (its default), so the output is
    ``R(vector * scale) + location`` (kernel/svm/mapping_util.h:24-25), with the constants above.
    Strength is EMISSION_STRENGTH = 0.5. The output's components lie in [0, 1] and reach 1.0 at a
    plane corner (the "N6 probe" of this commit's message), so at Strength 1.0 the bound on the
    radiance is 1.0, outside the domain; at 0.5 it is at most 0.5.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Location"].default_value = MAPPING_LOCATION
    mapping.inputs["Rotation"].default_value = MAPPING_ROTATION
    mapping.inputs["Scale"].default_value = MAPPING_SCALE
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Object"], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene
