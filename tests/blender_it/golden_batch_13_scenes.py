# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 13: Noise, White Noise and Voronoi (V1X-N13).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Each
scene drives its texture node from Texture Coordinate's Generated output, or from a quantized copy
of it (the hash-driven scenes, Opus ruling 1), and shows one of the node's outputs on an Emission of
strength ``EMISSION_STRENGTH``.

Committed golden scenes (their tests are in ``test_golden_batch_13.py``): White Noise at its
defaults and in 4D, and Voronoi's Color-driven scenes (the defaults, Manhattan, Smooth F1, 1D and
normalised), all quantized. Noise's scenes and the scaled Voronoi Distance are registered
and measured for experiment 016 (the "Golden gaps" table of the commit), but have no golden test
(Opus ruling 2).

Every builder takes ``**variant``, the keywords of ``golden_scenes.build()``, so the lever spread of
a gap scene is measured with the same levers as the reference scene (the commit's gap measurement).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import bpy
import numpy as np

# The Emission's Strength in every scene. A texture's colour output lies in [0, 1] wherever the
# domain check of the golden test holds, and 0.5 is a power of two, so 0.5 * value is exact in
# float32 and the radiance is at most 0.5 * 1 = 0.5, inside the domain.
EMISSION_STRENGTH = 0.5

# The factor of the scaled Voronoi Distance (``voronoi_distance_scaled``). Voronoi's Distance is not
# bounded by 1 (N13's card), so the scene multiplies it by this power of two and clamps the product
# to [0, 1] (Math MULTIPLY with ``use_clamp``); the clamp is what bounds the radiance.
DISTANCE_SCALE = 0.5

# The offset added after the scale of ``_quantized`` (a quarter cell, derived there): it keeps every
# coordinate 0.25 from a FLOOR boundary, so no float32 round-off of Generated can change a floor.
QUANTUM_OFFSET = 0.25

# The value of the Math node's second operand where the operand is a plain zero (the clamp of
# ``noise_unnormalized``'s ADD).
ZERO = 0.0

# The Noise Texture's Scale of ``noise_small_scale``: the smallest power of two in the ladder
# 2^0 .. 2^-10 that varies every colour channel (distinct values > 1), as the commit's gap
# measurement's scale scan reports (V1X-N13 ruling 2). A power of two, so exact in float32.
NOISE_SMALLEST_SCALE = 2.0**-10


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree(variant: dict[str, object]) -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene's plane material, with its node tree emptied for this batch's tree.

    ``variant`` is the lever keywords of ``golden_scenes.build()`` (empty for the reference).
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


def _quantized(tree: bpy.types.NodeTree, source: bpy.types.NodeSocket) -> bpy.types.NodeSocket:
    """Generated quantized to the pixel grid: ``FLOOR(source * k + QUANTUM_OFFSET)``, ``k = SIZE``.

    Opus ruling 1: a hash node's input must be exactly equal in both engines. ``k`` is ``SIZE``, so
    a pixel centre ``(x + 0.5) / SIZE`` maps to ``k * (x + 0.5) / SIZE = x + 0.5``. The edge rule
    (no coordinate within one float32 ulp of a FLOOR boundary) is what sets QUANTUM_OFFSET: without
    it the centres sit at x + 0.5, midway between boundaries, but the constant z of Generated is
    0.5 (varying by one ulp between pixels, 0.49999997 and 0.5 as measured), and ``k * z = 32``
    sits exactly on a boundary, so some pixels floor to 31 and others to 32. The offset moves every
    coordinate to a quarter of the way into its cell: centres to x + 0.75, z to 32.25 (+/- 6e-6).
    Every coordinate is then 0.25 from the nearest boundary, that is ``0.25 / SIZE = 2**-8`` in
    Generated, which is 2**15 float32 ulps of a value below 1 (2**-23).

    Args:
        tree: the material's node tree, to which three Vector Math nodes are added.
        source: Generated's output socket.

    Returns:
        The floored Vector socket.
    """
    scale = _node(tree, "ShaderNodeVectorMath", "quantize_scale")
    scale.operation = "SCALE"
    scale.inputs["Scale"].default_value = float(_golden_scenes().SIZE)
    tree.links.new(source, scale.inputs["Vector"])
    offset = _node(tree, "ShaderNodeVectorMath", "quantize_offset")
    offset.operation = "ADD"
    offset.inputs[1].default_value = (QUANTUM_OFFSET,) * 3
    tree.links.new(scale.outputs["Vector"], offset.inputs[0])
    floor = _node(tree, "ShaderNodeVectorMath", "quantize_floor")
    floor.operation = "FLOOR"
    tree.links.new(offset.outputs["Vector"], floor.inputs["Vector"])
    return floor.outputs["Vector"]


def _texture_scene(
    idname: str,
    name: str,
    parameters: dict[str, object],
    output: str,
    *,
    variant: dict[str, object],
    quantize: bool = False,
    scale: float | None = None,
    post: Callable[[bpy.types.NodeTree, bpy.types.NodeSocket], bpy.types.NodeSocket] | None = None,
) -> bpy.types.Scene:
    """Generated drives the texture's Vector; one of its outputs drives an Emission.

    Args:
        idname: the texture node's ``bl_idname``.
        name: the texture node's name in the tree.
        parameters: the texture node's RNA properties, set before linking.
        output: the texture's output socket that the Emission takes (``"Color"``, ``"Fac"``,
            ``"Distance"`` or ``"Value"``).
        variant: the lever keywords of ``golden_scenes.build()``.
        quantize: drive the texture from :func:`_quantized` (the hash-driven scenes) instead of
            Generated itself.
        scale: the texture's Scale socket, or None for the node's default.
        post: an optional step between the output and the Emission, which returns the socket the
            Emission takes (the clamp of the two scenes that need one).

    Returns:
        The scene, with the plane's material replaced by this tree.
    """
    scene, tree = _plane_tree(variant)
    output_node = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    generated = coords.outputs["Generated"]
    driver = _quantized(tree, generated) if quantize else generated
    texture = _node(tree, idname, name)
    for key, value in parameters.items():
        setattr(texture, key, value)
    if scale is not None:
        texture.inputs["Scale"].default_value = scale
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    if texture.inputs.get("Vector") is not None and texture.inputs["Vector"].enabled:
        tree.links.new(driver, texture.inputs["Vector"])
    else:
        # One dimension hides Vector and reads W: W takes the driver's x (the dot product with
        # (1, 0, 0)).
        x_of = _node(tree, "ShaderNodeVectorMath", "x")
        x_of.operation = "DOT_PRODUCT"
        x_of.inputs[1].default_value = (1.0, 0.0, 0.0)
        tree.links.new(driver, x_of.inputs[0])
        tree.links.new(x_of.outputs["Value"], texture.inputs["W"])
    source = texture.outputs[output]
    if post is not None:
        source = post(tree, source)
    tree.links.new(source, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output_node.inputs["Surface"])
    return scene


def _clamped_math(
    operation: str, operand: float
) -> Callable[[bpy.types.NodeTree, bpy.types.NodeSocket], bpy.types.NodeSocket]:
    """A ``post`` step: the socket through a Math node of ``operation`` with ``use_clamp`` set.

    The Math node's first operand is the socket and its second is ``operand``, so the result is
    clamped to [0, 1] by the node.
    """

    def post(tree: bpy.types.NodeTree, source: bpy.types.NodeSocket) -> bpy.types.NodeSocket:
        math = _node(tree, "ShaderNodeMath", "clamp")
        math.operation = operation
        math.use_clamp = True
        math.inputs[1].default_value = operand
        tree.links.new(source, math.inputs[0])
        return math.outputs["Value"]

    return post


def noise_scene(**variant: object) -> bpy.types.Scene:
    """The Noise Texture at its defaults: 3D, fBM, normalised; its Color drives the Emission.

    Measured for experiment 016 only (no golden test; V1X-N13 ruling 2).
    """
    return _texture_scene("ShaderNodeTexNoise", "noise", {}, "Color", variant=variant)


def noise_1d_scene(**variant: object) -> bpy.types.Scene:
    """The Noise Texture's 1D dimensions family member; its Color drives the Emission. Only
    Generated's x enters the noise in one dimension. Measured for experiment 016 only."""
    return _texture_scene(
        "ShaderNodeTexNoise", "noise_1d", {"noise_dimensions": "1D"}, "Color", variant=variant
    )


def noise_ridged_multifractal_scene(**variant: object) -> bpy.types.Scene:
    """The Noise Texture's Ridged Multifractal type, one of the five noise_type family members; its
    Color drives the Emission. Measured for experiment 016 only."""
    return _texture_scene(
        "ShaderNodeTexNoise",
        "noise_ridged",
        {"noise_type": "RIDGED_MULTIFRACTAL"},
        "Color",
        variant=variant,
    )


def noise_unnormalized_scene(**variant: object) -> bpy.types.Scene:
    """The Noise Texture with ``normalize`` off, its Fac clamped to [0, 1] by a Math ADD.

    Without normalisation the fBM is a signed sum, so Fac can be negative. The Math ADD of ZERO with
    ``use_clamp`` clamps Fac to [0, 1] (the radiance is then at most EMISSION_STRENGTH), and the
    clamped value drives the Emission's grey Color. Measured for experiment 016 only.
    """
    return _texture_scene(
        "ShaderNodeTexNoise",
        "noise_unnormalized",
        {"normalize": False},
        "Fac",
        variant=variant,
        post=_clamped_math("ADD", ZERO),
    )


def noise_small_scale_scene(**variant: object) -> bpy.types.Scene:
    """The Noise Texture at NOISE_SMALLEST_SCALE, the smallest ladder Scale that varies every
    colour channel; its Color drives the Emission. Measured for experiment 016 only."""
    return _texture_scene(
        "ShaderNodeTexNoise",
        "noise_small_scale",
        {},
        "Color",
        variant=variant,
        scale=NOISE_SMALLEST_SCALE,
    )


def noise_scale_scene(scale: float, **variant: object) -> bpy.types.Scene:
    """The Noise Texture at a given Scale, for the commit's scale scan only."""
    return _texture_scene(
        "ShaderNodeTexNoise", "noise_scale", {}, "Color", variant=variant, scale=scale
    )


def white_noise_scene(**variant: object) -> bpy.types.Scene:
    """The White Noise Texture at its default, 3D, on the quantized Generated (ruling 1); its Color
    drives the Emission."""
    return _texture_scene(
        "ShaderNodeTexWhiteNoise", "white_noise", {}, "Color", variant=variant, quantize=True
    )


def white_noise_4d_scene(**variant: object) -> bpy.types.Scene:
    """The White Noise Texture at its 4D dimensions family member, on the quantized Generated; its
    Color drives the Emission.

    The fourth coordinate is W, at its default 0, so the scene's W is exported as its default.
    """
    return _texture_scene(
        "ShaderNodeTexWhiteNoise",
        "white_noise_4d",
        {"noise_dimensions": "4D"},
        "Color",
        variant=variant,
        quantize=True,
    )


def voronoi_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture at its defaults (F1, Euclidean, not normalised) on the quantized
    Generated (ruling 1: its Color is the cell's hash); its Color drives the Emission."""
    return _texture_scene(
        "ShaderNodeTexVoronoi", "voronoi", {}, "Color", variant=variant, quantize=True
    )


def voronoi_distance_scaled_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture's Distance, multiplied by DISTANCE_SCALE and clamped to [0, 1].

    Voronoi's Distance is not bounded by 1 (N13's card), so the Math MULTIPLY with ``use_clamp``
    scales it into the domain: its value is in [0, 1], and the radiance is at most
    EMISSION_STRENGTH. The Distance is continuous in Generated, not hash-like, so the scene takes
    Generated itself (ruling 1 quantizes only hash-driven outputs).
    """
    return _texture_scene(
        "ShaderNodeTexVoronoi",
        "voronoi_distance_scaled",
        {},
        "Distance",
        variant=variant,
        post=_clamped_math("MULTIPLY", DISTANCE_SCALE),
    )


def voronoi_manhattan_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture with the Manhattan distance metric, one of the four distance family
    members, on the quantized Generated; its Color drives the Emission."""
    return _texture_scene(
        "ShaderNodeTexVoronoi",
        "voronoi_manhattan",
        {"distance": "MANHATTAN"},
        "Color",
        variant=variant,
        quantize=True,
    )


def voronoi_smooth_f1_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture with the Smooth F1 feature, one of the five feature family members, on
    the quantized Generated; its Color drives the Emission."""
    return _texture_scene(
        "ShaderNodeTexVoronoi",
        "voronoi_smooth_f1",
        {"feature": "SMOOTH_F1"},
        "Color",
        variant=variant,
        quantize=True,
    )


def voronoi_1d_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture's 1D dimensions family member, on the quantized Generated; its Color
    drives the Emission."""
    return _texture_scene(
        "ShaderNodeTexVoronoi",
        "voronoi_1d",
        {"voronoi_dimensions": "1D"},
        "Color",
        variant=variant,
        quantize=True,
    )


def voronoi_normalized_scene(**variant: object) -> bpy.types.Scene:
    """The Voronoi Texture with ``normalize`` on, on the quantized Generated; its Color drives the
    Emission."""
    return _texture_scene(
        "ShaderNodeTexVoronoi",
        "voronoi_normalized",
        {"normalize": True},
        "Color",
        variant=variant,
        quantize=True,
    )


# The gap measurement (V1X-N13 ruling 2), run inside Blender as a script. It produces the "Golden
# gaps" table of the V1X-N13 commit, so it is committed with it. With BATCH13 standing for
# tests/blender_it/golden_batch_13_scenes.py, the commands are:
#
#   <blender> -b --factory-startup --log "*" --log-level info --python-exit-code 1 \
#       --python BATCH13 -- gaps <scene> <out_dir>
#   <blender> -b --factory-startup --log "*" --log-level info --python-exit-code 1 \
#       --python BATCH13 -- scale-scan <out_dir>
#
# Every Cycles render uses Cycles' SSE4.2 kernel and checks it from Cycles' log
# (render_golden.render_cycles_sse42, experiment 016), hence the log arguments.
# `gaps` renders the scene for the golden rule (render_golden.py: Painterly and Cycles, golden.json,
# cycles.npy, painterly.npy under <out_dir>/gold), then Cycles' reference and its ten lever renders
# (golden_scenes.LEVERS, under <out_dir>/levers), and prints one JSON line. `scale-scan` renders
# noise_scale_scene at 2^0 .. 2^-10 and prints the distinct R/G/B counts of each rung. Both need the
# extension installed in the Blender profile first (render_golden.py enables it).
LEVER_KEYS: tuple[str, ...] = ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "L9", "L10")
# The top of the domain of the golden test (test_golden_batch_13.py:31, DOMAIN_MAX).
DOMAIN_MAX = 0.9921875
# The gap scenes by golden-registry name (GOLDEN_SCENES registers the same builders).
GAP_BUILDERS: dict[str, Callable[..., bpy.types.Scene]] = {
    "noise": noise_scene,
    "noise_1d": noise_1d_scene,
    "noise_ridged_multifractal": noise_ridged_multifractal_scene,
    "noise_unnormalized": noise_unnormalized_scene,
    "noise_small_scale": noise_small_scale_scene,
    "white_noise": white_noise_scene,
    "white_noise_4d": white_noise_4d_scene,
    "voronoi": voronoi_scene,
    "voronoi_distance_scaled": voronoi_distance_scaled_scene,
    "voronoi_manhattan": voronoi_manhattan_scene,
    "voronoi_smooth_f1": voronoi_smooth_f1_scene,
    "voronoi_1d": voronoi_1d_scene,
    "voronoi_normalized": voronoi_normalized_scene,
}


def _sibling(name: str) -> ModuleType:
    """A module beside this file (``render_golden.py``, ``golden_rule.py``), loaded by path."""
    path = Path(__file__).resolve().with_name(name)
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _distinct_rgb(rgb: np.ndarray) -> list[int]:
    """The number of distinct values in each colour channel of an (H, W, 3) array."""
    return [int(np.unique(rgb[..., channel]).size) for channel in range(3)]


def measure_gap(scene_name: str, out_dir: Path) -> dict[str, object]:
    """Painterly against Cycles for one gap scene, and Cycles' lever spread, as one record.

    ``max_abs_P_minus_C`` and ``band_ratio`` are the golden rule's own numbers (render_golden.py's
    golden.json and painterly.npy, through golden_rule.max_abs_difference). ``lever_spread`` is the
    largest per-pixel max-min over the ten lever renders in Painterly's output space (the spread
    B9's band is measured from); ``max_lever_vs_reference`` is the largest one-lever difference from
    Cycles' reference.
    """
    golden = _golden_scenes()
    render = _sibling("render_golden.py")
    rule = _sibling("golden_rule.py")
    builder = GAP_BUILDERS[scene_name]
    out_dir.mkdir(parents=True, exist_ok=True)

    levers_dir = out_dir / "levers"
    levers_dir.mkdir(exist_ok=True)
    for key, variant in {"reference": {}, **golden.LEVERS}.items():
        scene = builder(**variant)
        scene.render.filepath = str(levers_dir / f"{key}-still")
        np.save(
            levers_dir / f"{key}.npy",
            render.render_cycles_sse42(levers_dir, key, scene, golden.SIZE),
        )
    reference = rule.scene_linear(np.load(levers_dir / "reference.npy"))[..., :3]
    stack = np.stack(
        [rule.scene_linear(np.load(levers_dir / f"{key}.npy"))[..., :3] for key in LEVER_KEYS]
    )
    spread = stack.max(axis=0).astype(np.float64) - stack.min(axis=0).astype(np.float64)
    lever_vs_reference = max(
        float(np.abs(stack[i].astype(np.float64) - reference.astype(np.float64)).max())
        for i in range(len(LEVER_KEYS))
    )

    if render.main([scene_name, str(out_dir / "gold")]) != 0:
        raise RuntimeError(f"render_golden.py failed for {scene_name!r}")
    gold = out_dir / "gold"
    golden_json = json.loads((gold / "golden.json").read_text(encoding="utf-8"))
    cycles = np.load(gold / "cycles.npy")
    painterly = np.load(gold / "painterly.npy")
    difference = rule.max_abs_difference(painterly, cycles)
    radiance_max = float(cycles[..., :3].max())
    lever_band = float(spread.max())
    return {
        "scene": scene_name,
        "golden_scene": golden_json["scene"],
        "max_abs_P_minus_C": difference,
        "band_ratio": difference / rule.BAND,
        "meets_rule": bool(difference <= rule.BAND),
        "cycles_radiance_max": radiance_max,
        "in_domain": bool(radiance_max <= DOMAIN_MAX),
        "distinct_rgb": _distinct_rgb(cycles[..., :3]),
        "lever_spread": lever_band,
        "lever_spread_over_BAND": lever_band / rule.BAND,
        "max_lever_vs_reference": lever_vs_reference,
    }


def scale_scan(out_dir: Path) -> list[dict[str, object]]:
    """Noise's distinct R/G/B counts at each power of two of the Scale ladder 2^0 .. 2^-10."""
    golden = _golden_scenes()
    render = _sibling("render_golden.py")
    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for exponent in range(0, 11):
        scene = noise_scale_scene(2.0**-exponent)
        scene.render.filepath = str(out_dir / f"scale-{exponent}-still")
        pixels = render.render_cycles_sse42(out_dir, f"scale-{exponent}", scene, golden.SIZE)
        np.save(out_dir / f"scale-{exponent}.npy", pixels)
        records.append({"scale": 2.0**-exponent, "distinct_rgb": _distinct_rgb(pixels[..., :3])})
    return records


def _main(argv: list[str]) -> None:
    """``gaps <scene> <out_dir>`` or ``scale-scan <out_dir>``; each prints JSON lines."""
    if len(argv) == 3 and argv[0] == "gaps":
        print(json.dumps(measure_gap(argv[1], Path(argv[2]).resolve())))
    elif len(argv) == 2 and argv[0] == "scale-scan":
        for record in scale_scan(Path(argv[1]).resolve()):
            print(json.dumps(record))
    else:
        raise SystemExit(
            "usage: golden_batch_13_scenes.py -- gaps <scene> <out_dir> | scale-scan <out_dir>"
        )


if __name__ == "__main__":
    _main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])


def noise_baked_scene() -> bpy.types.Scene:
    """noise_scene on the baked plane, rendered with centred references (experiment 019)."""
    return noise_scene(baked=True)


def voronoi_distance_scaled_baked_scene() -> bpy.types.Scene:
    """voronoi_distance_scaled_scene on the baked plane; centred references (experiment 019)."""
    return voronoi_distance_scaled_scene(baked=True)
