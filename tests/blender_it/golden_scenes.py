# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of the node golden test (B9), built inside Blender.

A golden scene is one emission plane, driven by one node, seen by an orthographic camera at pixel
centres. ``build()`` makes the scene of Texture Coordinate's Generated output, and its keyword
variants are the registered levers, non-levers, filter controls and stand-ins of
``experiments/012-2026-11-03-golden/measure_levers.py``. ``GOLDEN_SCENES`` maps a node's name to its
builder: a batch card adds one entry and nothing else in this file.

This module needs ``bpy`` and runs inside Blender only (``render_golden.py`` and the experiment
load it by path). ``golden_rule.py`` is the pure-numpy half and imports nothing from here.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import bpy
import numpy as np

# The image is square and a power of two, so Generated's ramp is exact: each pixel's centre is
# (x + 0.5) / SIZE, a dyadic rational (texcoord_generated's ramp, measured in the experiment).
SIZE = 64

# film.py:111's `passes` and `exposure`: the film's own unit and identity, as the rule maps them.
PASSES = 1
EXPOSURE = 1.0

# A float32 OpenEXR written with color_mode RGBA carries four channels (film.py:RGBA_CHANNELS).
RGBA_CHANNELS = 4

# The plane spans ORTHO_SCALE world units across the image, so one pixel is ORTHO_SCALE / SIZE.
ORTHO_SCALE = 2.0
WORLD_UNITS_PER_PIXEL = ORTHO_SCALE / SIZE

# Cycles' smallest pixel filter width, in pixels: the property's hard minimum (measured, step 4's
# `scene.filter_width_stored`). At this width the filter is a delta, so its type cannot matter.
FILTER_WIDTH = 0.01

# The filter type the scene leaves at Cycles' default (`## Open for Opus` 3, ruling (a)).
DEFAULT_FILTER_TYPE = "BLACKMAN_HARRIS"

# Cycles' seed of the one sample. Every lever of a seed (L2-L4) is measured against this one.
SEED = 0

# The plane's corners, in its own space: a quad, drawn as two triangles. The node reads Generated,
# which Cycles derives from the mesh's texture space, so the mesh needs no UV map.
PLANE = ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0))
TRIANGLES = ((0, 1, 2), (0, 2, 3))

# The object's location and the camera's offset above it, in world units. The camera looks down -Z
# at the plane, and the offset only has to put the plane inside the ortho frustum.
LOCATION = (0.3, -0.7, 0.5)
CAMERA_OFFSET_Z = 5.5

# The variant keywords of build(), with their defaults. Anything else is a TypeError.
VARIANT_DEFAULTS: dict[str, object] = {
    # The object's transform written into the vertices; the object transform is then the identity.
    "baked": False,
    "seed": SEED,
    # Camera offsets in world units, and in float32 ulps of the camera's own coordinate.
    "camera_dx": 0.0,
    "camera_dy": 0.0,
    "camera_dx_ulp": 0,
    "camera_dy_ulp": 0,
    # Every vertex's x moved by this many float32 ulps.
    "vertex_ulp": 0,
    "filter_type": DEFAULT_FILTER_TYPE,
    # Which Texture Coordinate output drives the Emission's Color.
    "socket": "Generated",
    # A constant Emission Color (grey) instead of a link, or None for the link.
    "constant": None,
}


def moved(value: float, steps: int) -> float:
    """Move ``value`` by ``steps`` float32 ulps.

    bpy stores transforms in float32, so one ulp is one step of ``np.nextafter`` on the float32
    value toward +inf (positive steps) or -inf (negative steps). This is a definition, not a
    tolerance: one float32 ulp is the smallest change a float32 coordinate can carry.

    Args:
        value: the coordinate, a float that float32 represents exactly or rounds to.
        steps: how many ulps to move; the sign gives the direction, 0 returns the float32 value.

    Returns:
        The moved coordinate as a Python float holding a float32 value.
    """
    towards = np.float32(np.inf) if steps >= 0 else np.float32(-np.inf)
    coordinate = np.float32(value)
    for _ in range(abs(steps)):
        coordinate = np.nextafter(coordinate, towards)
    return float(coordinate)


def _options(variant: dict[str, object]) -> dict[str, object]:
    """The variant keywords over their defaults; an unknown keyword is a TypeError."""
    unknown = sorted(set(variant) - set(VARIANT_DEFAULTS))
    if unknown:
        raise TypeError(f"golden_scenes.build: unknown variant keyword(s) {unknown}")
    return {**VARIANT_DEFAULTS, **variant}


def _plane_mesh(options: dict[str, object]) -> bpy.types.Mesh:
    """The quad as a mesh, baked into the object's location when ``baked`` is on.

    A baked corner is the float32 sum of the corner and LOCATION, which is what the object
    transform would give (the object is then at the origin). ``vertex_ulp`` moves x last.
    """
    vertex_ulp = int(options["vertex_ulp"])  # type: ignore[call-overload]
    offset = LOCATION if options["baked"] else (0.0, 0.0, 0.0)
    vertices = []
    for corner in PLANE:
        position = [float(np.float32(c + o)) for c, o in zip(corner, offset, strict=True)]
        position[0] = moved(position[0], vertex_ulp)
        vertices.append(tuple(position))
    mesh = bpy.data.meshes.new("GoldenPlane")
    mesh.from_pydata(vertices, [], TRIANGLES)
    mesh.update()
    return mesh


def _material(options: dict[str, object]) -> bpy.types.Material:
    """Output <- Emission <- Texture Coordinate, or a constant Emission Color (``constant``).

    Material Output and Emission are B8's node-table rows, and Texture Coordinate is B8's third;
    the Emission's Strength keeps its default 1.0 (BRIEF.md:253-254).
    """
    material = bpy.data.materials.new("GoldenMaterial")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    if options["constant"] is None:
        coords = tree.nodes.new("ShaderNodeTexCoord")
        tree.links.new(coords.outputs[str(options["socket"])], emission.inputs["Color"])
    else:
        grey = float(options["constant"])  # type: ignore[arg-type]
        emission.inputs["Color"].default_value = (grey, grey, grey, 1.0)
    return material


def _camera(options: dict[str, object]) -> bpy.types.Object:
    """An orthographic camera of ORTHO_SCALE above the plane, looking down -Z.

    Its x and y are LOCATION's plus the variant's ulp steps and world-unit offsets; the z is the
    offset above the plane.
    """
    camera_data = bpy.data.cameras.new("GoldenCamera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = ORTHO_SCALE
    camera = bpy.data.objects.new("GoldenCamera", camera_data)
    camera.location = (
        moved(LOCATION[0], int(options["camera_dx_ulp"])) + float(options["camera_dx"]),  # type: ignore[arg-type]
        moved(LOCATION[1], int(options["camera_dy_ulp"])) + float(options["camera_dy"]),  # type: ignore[arg-type]
        LOCATION[2] + CAMERA_OFFSET_Z,
    )
    return camera


def build(**variant: object) -> bpy.types.Scene:
    """The golden scene of Texture Coordinate's Generated output, with one variant applied.

    The order is the card's: a factory reset with an empty scene; the plane's mesh and object; the
    material; the camera; then the render settings. The settings are Cycles' one sample at the
    smallest filter width, Raw, a float32 OpenEXR (BRIEF.md:240-244).

    Args:
        **variant: keywords of ``VARIANT_DEFAULTS`` (the levers, non-levers, filter controls and
            stand-ins); none gives the reference scene.

    Returns:
        The scene of the current Blender session, ready to render or save.
    """
    options = _options(variant)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    mesh = _plane_mesh(options)
    obj = bpy.data.objects.new("GoldenPlane", mesh)
    obj.location = (0.0, 0.0, 0.0) if options["baked"] else LOCATION
    obj.data.materials.append(_material(options))
    scene.collection.objects.link(obj)

    camera = _camera(options)
    scene.collection.objects.link(camera)
    scene.camera = camera

    render = scene.render
    render.engine = "CYCLES"
    render.resolution_x = SIZE
    render.resolution_y = SIZE
    render.resolution_percentage = 100
    # film.py:111's float32 output: the EXR stores the Cycles float32 values unchanged.
    render.image_settings.file_format = "OPEN_EXR"
    render.image_settings.color_depth = "32"
    render.image_settings.color_mode = "RGBA"

    cycles = scene.cycles
    cycles.device = "CPU"
    cycles.samples = 1
    cycles.use_denoising = False
    cycles.seed = int(options["seed"])  # type: ignore[call-overload]
    cycles.filter_width = FILTER_WIDTH
    cycles.pixel_filter_type = str(options["filter_type"])

    # Raw is the view transform the engine never changes (spec.md:277-280); exposure 0 and gamma 1
    # are Blender's identities for a Raw view.
    view = scene.view_settings
    view.view_transform = "Raw"
    view.look = "None"
    view.exposure = 0.0
    view.gamma = 1.0
    return scene


def _batch_builder(module_file: str, name: str) -> Callable[[], bpy.types.Scene]:
    """A builder that loads a batch card's module by path when it is called, then runs it.

    A batch module (``golden_batch_NN_scenes.py``, beside this file) defines a function named
    after its node that takes no arguments and returns a scene built from ``build()``. Loading at
    call time keeps this module free of a top-level batch import, so there is no import cycle.

    Args:
        module_file: the batch module's file name, beside this file.
        name: the function of that module that builds the scene, the node's name.

    Returns:
        The lazy builder, which the registry maps the node's name to.
    """

    def builder() -> bpy.types.Scene:
        path = Path(__file__).resolve().parent / module_file
        spec = importlib.util.spec_from_file_location(path.stem, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"no module spec for {path}")
        module: ModuleType = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        scene_builder: Callable[[], bpy.types.Scene] = getattr(module, name)
        return scene_builder()

    return builder


def _colour_to_float_builder(name: str) -> Callable[[], bpy.types.Scene]:
    """A builder of the V1X-COLOUR-ROWS colour-to-float scene ``name`` (golden_colour_scenes.py)."""

    def builder() -> bpy.types.Scene:
        module = _load_beside("golden_colour_scenes.py")
        return module.build_colour_to_float_scene(name)

    return builder


def _float_colour_builder(name: str) -> Callable[[], bpy.types.Scene]:
    """A builder of the V1X-FLOAT-COLOUR scene ``name`` (golden_colour_scenes.py)."""

    def builder() -> bpy.types.Scene:
        module = _load_beside("golden_colour_scenes.py")
        return module.build_float_colour_scene(name)

    return builder


def _colour_builder(name: str) -> Callable[[], bpy.types.Scene]:
    """A builder of the V1X-COLOUR scene ``name``, loading ``golden_colour_scenes.py`` by path
    when it is called (as :func:`_batch_builder` loads a batch module)."""

    def builder() -> bpy.types.Scene:
        module = _load_beside("golden_colour_scenes.py")
        return module.build_colour_scene(name)

    return builder


def _load_beside(module_file: str) -> ModuleType:
    """The module ``module_file`` beside this file, loaded by path."""
    path = Path(__file__).resolve().parent / module_file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The node name -> builder registry. A batch card adds `"<node>": _batch_builder(...)` here.
GOLDEN_SCENES: dict[str, Callable[..., bpy.types.Scene]] = {
    "texcoord_generated": build,
    # Batch 1 (N1): golden_batch_01_scenes.py, loaded by path when its scene is called.
    "value": _batch_builder("golden_batch_01_scenes.py", "value_scene"),
    "color": _batch_builder("golden_batch_01_scenes.py", "rgb_scene"),
    "math": _batch_builder("golden_batch_01_scenes.py", "math_scene"),
    "vector_math": _batch_builder("golden_batch_01_scenes.py", "vector_math_scene"),
    # Batch 5 (N5): golden_batch_05_scenes.py, loaded by path when its scene is called.
    "color_ramp": _batch_builder("golden_batch_05_scenes.py", "color_ramp_scene"),
    "rgb_curves": _batch_builder("golden_batch_05_scenes.py", "rgb_curves_scene"),
    # Batch 6 (N6): golden_batch_06_scenes.py, loaded by path when its scene is called.
    "texture_coordinate": _batch_builder("golden_batch_06_scenes.py", "texcoord_scene"),
    "mapping": _batch_builder("golden_batch_06_scenes.py", "mapping_scene"),
    # Batch 10 (N10): golden_batch_10_scenes.py, loaded by path when its scene is called.
    "image_texture_float": _batch_builder("golden_batch_10_scenes.py", "image_texture_float_scene"),
    "image_texture_byte": _batch_builder("golden_batch_10_scenes.py", "image_texture_byte_scene"),
    # Batch 12 (N12): golden_batch_12_scenes.py, loaded by path when its scene is called.
    "mix_shader": _batch_builder("golden_batch_12_scenes.py", "mix_shader_scene"),
    "add_shader": _batch_builder("golden_batch_12_scenes.py", "add_shader_scene"),
    # Batch 13 (V1X-N13): golden_batch_13_scenes.py, loaded by path when its scene is called. The
    # Noise scenes are measured for experiment 016 (no golden test, Opus ruling 2).
    "noise": _batch_builder("golden_batch_13_scenes.py", "noise_scene"),
    "noise_1d": _batch_builder("golden_batch_13_scenes.py", "noise_1d_scene"),
    "noise_ridged_multifractal": _batch_builder(
        "golden_batch_13_scenes.py", "noise_ridged_multifractal_scene"
    ),
    "noise_unnormalized": _batch_builder("golden_batch_13_scenes.py", "noise_unnormalized_scene"),
    "noise_small_scale": _batch_builder("golden_batch_13_scenes.py", "noise_small_scale_scene"),
    "white_noise": _batch_builder("golden_batch_13_scenes.py", "white_noise_scene"),
    "white_noise_4d": _batch_builder("golden_batch_13_scenes.py", "white_noise_4d_scene"),
    "voronoi": _batch_builder("golden_batch_13_scenes.py", "voronoi_scene"),
    "voronoi_distance_scaled": _batch_builder(
        "golden_batch_13_scenes.py", "voronoi_distance_scaled_scene"
    ),
    "voronoi_manhattan": _batch_builder("golden_batch_13_scenes.py", "voronoi_manhattan_scene"),
    "voronoi_smooth_f1": _batch_builder("golden_batch_13_scenes.py", "voronoi_smooth_f1_scene"),
    "voronoi_1d": _batch_builder("golden_batch_13_scenes.py", "voronoi_1d_scene"),
    "voronoi_normalized": _batch_builder("golden_batch_13_scenes.py", "voronoi_normalized_scene"),
    # Batch 14 (N14): golden_batch_14_scenes.py, loaded by path when its scene is called. Magic and
    # Wave are registered below (centred references, experiment 019).
    "gradient": _batch_builder("golden_batch_14_scenes.py", "gradient_scene"),
    "checker": _batch_builder("golden_batch_14_scenes.py", "checker_scene"),
    "brick": _batch_builder("golden_batch_14_scenes.py", "brick_scene"),
    "magic_quarter_scale": _batch_builder("golden_batch_14_scenes.py", "magic_quarter_scale_scene"),
    "wave_bands_quarter_scale": _batch_builder(
        "golden_batch_14_scenes.py", "wave_bands_quarter_scale_scene"
    ),
    "wave_rings_quarter_scale": _batch_builder(
        "golden_batch_14_scenes.py", "wave_rings_quarter_scale_scene"
    ),
    # Batch 15 (N15): golden_batch_15_scenes.py, loaded by path when its scene is called.
    "geometry_position": _batch_builder("golden_batch_15_scenes.py", "geometry_position_scene"),
    "geometry_normal": _batch_builder("golden_batch_15_scenes.py", "geometry_normal_scene"),
    "geometry_tangent": _batch_builder("golden_batch_15_scenes.py", "geometry_tangent_scene"),
    "geometry_incoming": _batch_builder("golden_batch_15_scenes.py", "geometry_incoming_scene"),
    "environment_texture_equirectangular": _batch_builder(
        "golden_batch_15_scenes.py", "environment_texture_equirectangular_scene"
    ),
    "environment_texture_mirror_ball": _batch_builder(
        "golden_batch_15_scenes.py", "environment_texture_mirror_ball_scene"
    ),
    # Batch 16 (N16): golden_batch_16_scenes.py, loaded by path when its scene is called.
    "clamp_minmax": _batch_builder("golden_batch_16_scenes.py", "clamp_minmax_scene"),
    "clamp_range": _batch_builder("golden_batch_16_scenes.py", "clamp_range_scene"),
    "invert": _batch_builder("golden_batch_16_scenes.py", "invert_scene"),
    "gamma": _batch_builder("golden_batch_16_scenes.py", "gamma_scene"),
    "brightness_contrast": _batch_builder("golden_batch_16_scenes.py", "brightness_contrast_scene"),
    "hue_saturation": _batch_builder("golden_batch_16_scenes.py", "hue_saturation_scene"),
    "separate_combine_color_rgb": _batch_builder(
        "golden_batch_16_scenes.py", "separate_combine_color_rgb_scene"
    ),
    # The HSV and HSL colour modes are registered below (centred references, experiment 019).
    "separate_combine_xyz": _batch_builder(
        "golden_batch_16_scenes.py", "separate_combine_xyz_scene"
    ),
    # Batch 17 (V1X-N17): golden_batch_17_scenes.py, loaded by path when its scene is called.
    # blackbody, wavelength and rgb_to_bw under Linear Rec.709, and each again under Linear Rec.2020
    # and ACEScg (V1X-COLOUR-ROWS, R6): their colour rows come from the working space.
    "blackbody": _batch_builder("golden_batch_17_scenes.py", "blackbody_scene"),
    "wavelength": _batch_builder("golden_batch_17_scenes.py", "wavelength_scene"),
    "rgb_to_bw": _batch_builder("golden_batch_17_scenes.py", "rgb_to_bw_scene"),
    "blackbody_rec2020": _batch_builder("golden_batch_17_scenes.py", "blackbody_rec2020_scene"),
    "blackbody_acescg": _batch_builder("golden_batch_17_scenes.py", "blackbody_acescg_scene"),
    "wavelength_rec2020": _batch_builder("golden_batch_17_scenes.py", "wavelength_rec2020_scene"),
    "wavelength_acescg": _batch_builder("golden_batch_17_scenes.py", "wavelength_acescg_scene"),
    # The dim Wavelength scenes (golden_batch_17_scenes.WAVELENGTH_DIM_STRENGTH): the three above
    # are golden gaps and have no test.
    "wavelength_dim": _batch_builder("golden_batch_17_scenes.py", "wavelength_dim_scene"),
    "wavelength_dim_rec2020": _batch_builder(
        "golden_batch_17_scenes.py", "wavelength_dim_rec2020_scene"
    ),
    "wavelength_dim_acescg": _batch_builder(
        "golden_batch_17_scenes.py", "wavelength_dim_acescg_scene"
    ),
    "rgb_to_bw_rec2020": _batch_builder("golden_batch_17_scenes.py", "rgb_to_bw_rec2020_scene"),
    "rgb_to_bw_acescg": _batch_builder("golden_batch_17_scenes.py", "rgb_to_bw_acescg_scene"),
    "vector_rotate_axis": _batch_builder("golden_batch_17_scenes.py", "vector_rotate_axis_scene"),
    "vector_rotate_euler": _batch_builder("golden_batch_17_scenes.py", "vector_rotate_euler_scene"),
    # Batch 20 (V1X-N20): golden_batch_20_scenes.py, loaded by path when its scene is called.
    "uv_map": _batch_builder("golden_batch_20_scenes.py", "uv_map_scene"),
    "attribute_uv": _batch_builder("golden_batch_20_scenes.py", "attribute_uv_scene"),
    "attribute_generated": _batch_builder("golden_batch_20_scenes.py", "attribute_generated_scene"),
    "attribute_fac": _batch_builder("golden_batch_20_scenes.py", "attribute_fac_scene"),
    # V1X-LIGHTPATH: golden_light_path_scenes.py, loaded by path when its scene is called.
    "light_path_camera": _batch_builder("golden_light_path_scenes.py", "light_path_camera_scene"),
    # V1X-BACKFACE: golden_backfacing_scenes.py, loaded by path when its scene is called.
    "backfacing_front": _batch_builder("golden_backfacing_scenes.py", "backfacing_front_scene"),
    "backfacing_back": _batch_builder("golden_backfacing_scenes.py", "backfacing_back_scene"),
    "uv_map_named": _batch_builder("golden_batch_20_scenes.py", "uv_map_named_scene"),
    "attribute_named_uv": _batch_builder("golden_batch_20_scenes.py", "attribute_named_uv_scene"),
    "uv_map_render_named": _batch_builder("golden_batch_20_scenes.py", "uv_map_render_named_scene"),
    "attribute_render_named": _batch_builder(
        "golden_batch_20_scenes.py", "attribute_render_named_scene"
    ),
    "vertex_color": _batch_builder("golden_batch_20_scenes.py", "vertex_color_scene"),
    "vertex_color_named": _batch_builder("golden_batch_20_scenes.py", "vertex_color_named_scene"),
    "attribute_point_float": _batch_builder(
        "golden_batch_20_scenes.py", "attribute_point_float_scene"
    ),
    # Batch 22 (V1X-NODES-22): golden_batch_22_scenes.py, loaded by path when its scene is called.
    "script_dropped": _batch_builder("golden_batch_22_scenes.py", "script_dropped_scene"),
    "squeeze_dropped": _batch_builder("golden_batch_22_scenes.py", "squeeze_dropped_scene"),
    "aov_output_unaffected": _batch_builder(
        "golden_batch_22_scenes.py", "aov_output_unaffected_scene"
    ),
    # Batch 18 (V1X-N18): golden_batch_18_scenes.py, loaded by path when its scene is called.
    "fresnel": _batch_builder("golden_batch_18_scenes.py", "fresnel_scene"),
    "smooth_sphere_fresnel": _batch_builder(
        "golden_batch_18_scenes.py", "smooth_sphere_fresnel_scene"
    ),
    "smooth_sphere_layer_weight_fresnel": _batch_builder(
        "golden_batch_18_scenes.py", "smooth_sphere_layer_weight_fresnel_scene"
    ),
    "smooth_sphere_layer_weight_facing": _batch_builder(
        "golden_batch_18_scenes.py", "smooth_sphere_layer_weight_facing_scene"
    ),
    "layer_weight_fresnel": _batch_builder(
        "golden_batch_18_scenes.py", "layer_weight_fresnel_scene"
    ),
    "layer_weight_facing": _batch_builder("golden_batch_18_scenes.py", "layer_weight_facing_scene"),
    "object_info_location": _batch_builder(
        "golden_batch_18_scenes.py", "object_info_location_scene"
    ),
    "camera_view_distance": _batch_builder(
        "golden_batch_18_scenes.py", "camera_view_distance_scene"
    ),
    "view_vector": _batch_builder("golden_batch_18_scenes.py", "view_vector_scene"),
    "view_z_depth": _batch_builder("golden_batch_18_scenes.py", "view_z_depth_scene"),
    # V1X-BACKFACE: the back-face variants of two SVM scenes above (winding reversed). The Fresnel
    # back face misses the band (golden_batch_18_scenes.py's docstring, "Golden gaps").
    "layer_weight_fresnel_back_face": _batch_builder(
        "golden_batch_18_scenes.py", "layer_weight_fresnel_back_face_scene"
    ),
    "layer_weight_facing_back_face": _batch_builder(
        "golden_batch_18_scenes.py", "layer_weight_facing_back_face_scene"
    ),
    # Object Info's R10 outputs (V1X-OBJINFO): the same module, the scenes of its R10 block.
    "object_info_color": _batch_builder("golden_batch_18_scenes.py", "object_info_color_scene"),
    "object_info_alpha": _batch_builder("golden_batch_18_scenes.py", "object_info_alpha_scene"),
    "object_info_index": _batch_builder("golden_batch_18_scenes.py", "object_info_index_scene"),
    "object_info_material_index": _batch_builder(
        "golden_batch_18_scenes.py", "object_info_material_index_scene"
    ),
    "object_info_random": _batch_builder("golden_batch_18_scenes.py", "object_info_random_scene"),
    # Batch 19 (V1X-N19): golden_batch_19_scenes.py. Only the scenes that meet the band are
    # registered; the misses are in that module's docstring (the golden gaps).
    "displacement_object": _batch_builder("golden_batch_19_scenes.py", "displacement_object_scene"),
    "displacement_bump": _batch_builder("golden_batch_19_scenes.py", "displacement_bump_scene"),
    "normal_map_tangent": _batch_builder("golden_batch_19_scenes.py", "normal_map_tangent_scene"),
    "normal_map_tangent_strength": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_tangent_strength_scene"
    ),
    "normal_map_tangent_dx": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_tangent_dx_scene"
    ),
    "tangent_uv_map": _batch_builder("golden_batch_19_scenes.py", "tangent_uv_map_scene"),
    "normal_map_mirrored": _batch_builder("golden_batch_19_scenes.py", "normal_map_mirrored_scene"),
    "normal_map_second_uv": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_second_uv_scene"
    ),
    "normal_map_render_second_uv": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_render_second_uv_scene"
    ),
    "bump_plane": _batch_builder("golden_batch_19_scenes.py", "bump_plane_scene"),
    # The Bump node on the smooth height (Generated), and the plain smooth sphere (its control).
    # bump_sphere and dispbump_sphere miss the band (the gap table in golden_batch_19_scenes.py).
    "bump_scene": _batch_builder("golden_batch_19_scenes.py", "bump_scene"),
    "sphere_smooth": _batch_builder("golden_batch_19_scenes.py", "sphere_smooth_scene"),
    # V1X-DISPBUMP: a Displacement with Surface linked, as Cycles' bump (golden_batch_19_scenes.py).
    # dispbump_plane meets the band on the landed base; its control (Scale 0) and the sphere's
    # control do too. dispbump_sphere misses (the gap table there).
    "dispbump_plane": _batch_builder("golden_batch_19_scenes.py", "dispbump_plane_scene"),
    "dispbump_flat": _batch_builder("golden_batch_19_scenes.py", "dispbump_flat_scene"),
    "dispbump_sphere_flat": _batch_builder(
        "golden_batch_19_scenes.py", "dispbump_sphere_flat_scene"
    ),
    # Batch 16b (N16b): golden_batch_16b_scenes.py, loaded by path when its scene is called. The
    # DODGE, DIVIDE, SATURATION and VALUE colour mixes and the SMOOTHERSTEP vector Map Range are not
    # registered: they miss the band (V1X-N16b gaps table); their builders stay for EXP-016.
    "mix_float": _batch_builder("golden_batch_16b_scenes.py", "mix_float_scene"),
    "mix_float_unclamped_factor": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_float_unclamped_factor_scene"
    ),
    "mix_vector": _batch_builder("golden_batch_16b_scenes.py", "mix_vector_scene"),
    "mix_vector_non_uniform": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_vector_non_uniform_scene"
    ),
    "mix_color_mix": _batch_builder("golden_batch_16b_scenes.py", "mix_color_mix_scene"),
    "mix_color_darken": _batch_builder("golden_batch_16b_scenes.py", "mix_color_darken_scene"),
    "mix_color_multiply": _batch_builder("golden_batch_16b_scenes.py", "mix_color_multiply_scene"),
    "mix_color_burn": _batch_builder("golden_batch_16b_scenes.py", "mix_color_burn_scene"),
    "mix_color_lighten": _batch_builder("golden_batch_16b_scenes.py", "mix_color_lighten_scene"),
    "mix_color_screen": _batch_builder("golden_batch_16b_scenes.py", "mix_color_screen_scene"),
    "mix_color_add": _batch_builder("golden_batch_16b_scenes.py", "mix_color_add_scene"),
    "mix_color_overlay": _batch_builder("golden_batch_16b_scenes.py", "mix_color_overlay_scene"),
    "mix_color_soft_light": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_soft_light_scene"
    ),
    "mix_color_linear_light": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_linear_light_scene"
    ),
    "mix_color_difference": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_difference_scene"
    ),
    "mix_color_exclusion": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_exclusion_scene"
    ),
    "mix_color_subtract": _batch_builder("golden_batch_16b_scenes.py", "mix_color_subtract_scene"),
    "mix_color_hue": _batch_builder("golden_batch_16b_scenes.py", "mix_color_hue_scene"),
    "mix_color_color": _batch_builder("golden_batch_16b_scenes.py", "mix_color_color_scene"),
    "mix_color_unclamped_factor": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_unclamped_factor_scene"
    ),
    "mix_rgb": _batch_builder("golden_batch_16b_scenes.py", "mix_rgb_scene"),
    "mix_rgb_overlay_clamp": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_rgb_overlay_clamp_scene"
    ),
    "map_range_linear": _batch_builder("golden_batch_16b_scenes.py", "map_range_linear_scene"),
    "map_range_linear_unclamped": _batch_builder(
        "golden_batch_16b_scenes.py", "map_range_linear_unclamped_scene"
    ),
    "map_range_stepped": _batch_builder("golden_batch_16b_scenes.py", "map_range_stepped_scene"),
    "map_range_smoothstep": _batch_builder(
        "golden_batch_16b_scenes.py", "map_range_smoothstep_scene"
    ),
    "map_range_smootherstep": _batch_builder(
        "golden_batch_16b_scenes.py", "map_range_smootherstep_scene"
    ),
    "vector_map_range_linear": _batch_builder(
        "golden_batch_16b_scenes.py", "vector_map_range_linear_scene"
    ),
    "vector_map_range_linear_unclamped": _batch_builder(
        "golden_batch_16b_scenes.py", "vector_map_range_linear_unclamped_scene"
    ),
    "vector_map_range_stepped": _batch_builder(
        "golden_batch_16b_scenes.py", "vector_map_range_stepped_scene"
    ),
    "vector_map_range_smoothstep": _batch_builder(
        "golden_batch_16b_scenes.py", "vector_map_range_smoothstep_scene"
    ),
    # Batch 21 (V1X-N21): golden_batch_21_scenes.py, loaded by path when its scene is called.
    "float_curve": _batch_builder("golden_batch_21_scenes.py", "float_curve_scene"),
    "mix_legacy_multiply": _batch_builder("golden_batch_21_scenes.py", "mix_legacy_multiply_scene"),
    "mix_legacy_overlay": _batch_builder("golden_batch_21_scenes.py", "mix_legacy_overlay_scene"),
    "mix_legacy_hue": _batch_builder("golden_batch_21_scenes.py", "mix_legacy_hue_scene"),
    "mix_legacy_add_clamp": _batch_builder(
        "golden_batch_21_scenes.py", "mix_legacy_add_clamp_scene"
    ),
    "normal": _batch_builder("golden_batch_21_scenes.py", "normal_scene"),
    "radial_tiling": _batch_builder("golden_batch_21_scenes.py", "radial_tiling_scene"),
    "light_falloff_linear": _batch_builder(
        "golden_batch_21_scenes.py", "light_falloff_linear_scene"
    ),
    "light_falloff_constant_smooth": _batch_builder(
        "golden_batch_21_scenes.py", "light_falloff_constant_smooth_scene"
    ),
    "gabor_2d": _batch_builder("golden_batch_21_scenes.py", "gabor_2d_scene"),
    "gabor_3d": _batch_builder("golden_batch_21_scenes.py", "gabor_3d_scene"),
    "vector_curves": _batch_builder("golden_batch_21_scenes.py", "vector_curves_scene"),
    # Batch 24 (V1X-VECTRANSFORM): golden_batch_24_scenes.py, loaded by path when called.
    "point_world_to_object": _batch_builder(
        "golden_batch_24_scenes.py", "point_world_to_object_scene"
    ),
    "vector_camera_to_world": _batch_builder(
        "golden_batch_24_scenes.py", "vector_camera_to_world_scene"
    ),
    "normal_object_to_camera": _batch_builder(
        "golden_batch_24_scenes.py", "normal_object_to_camera_scene"
    ),
    # Batch 25 (V1X-N25): golden_batch_25_scenes.py, loaded by path when its scene is called.
    "wireframe_size": _batch_builder("golden_batch_25_scenes.py", "wireframe_size_scene"),
    # Batch 26 (V1X-NODES 26): golden_batch_26_scenes.py, loaded by path when its scene is called.
    "true_normal_sphere": _batch_builder("golden_batch_26_scenes.py", "true_normal_sphere_scene"),
    "pointiness_bumpy": _batch_builder("golden_batch_26_scenes.py", "pointiness_bumpy_scene"),
    "random_per_island": _batch_builder("golden_batch_26_scenes.py", "random_per_island_scene"),
    # Batch 23 (V1X-N23): golden_batch_23_scenes.py, the Metallic BSDF under a constant world.
    "metallic_f82_ggx": _batch_builder("golden_batch_23_scenes.py", "f82_ggx_scene"),
    "metallic_f82_beckmann": _batch_builder("golden_batch_23_scenes.py", "f82_beckmann_scene"),
    "metallic_f82_multi_ggx": _batch_builder("golden_batch_23_scenes.py", "f82_multi_ggx_scene"),
    "metallic_physical_gold": _batch_builder("golden_batch_23_scenes.py", "physical_gold_scene"),
    # Batch 27 (V1X-N27): golden_batch_27_scenes.py, loaded by path when its scene is called.
    "sky_preetham_world": _batch_builder("golden_batch_27_scenes.py", "sky_preetham_world_scene"),
    "sky_hosek_world": _batch_builder("golden_batch_27_scenes.py", "sky_hosek_world_scene"),
    "sky_preetham_plane": _batch_builder("golden_batch_27_scenes.py", "sky_preetham_plane_scene"),
    "sky_hosek_plane": _batch_builder("golden_batch_27_scenes.py", "sky_hosek_plane_scene"),
    # V1X-NODES batch 31: golden_batch_31_scenes.py, loaded by path when its scene is called.
    "raycast_hit_distance": _batch_builder(
        "golden_batch_31_scenes.py", "raycast_hit_distance_scene"
    ),
    "raycast_is_hit": _batch_builder("golden_batch_31_scenes.py", "raycast_is_hit_scene"),
    # V1X-NODES batch 32: golden_batch_32_scenes.py, loaded by path when its scene is called.
    "scene_time_frame": _batch_builder("golden_batch_32_scenes.py", "scene_time_frame_scene"),
    # V1X-NODES batch 29 (IES Texture): golden_batch_29_scenes.py, loaded by path when its scene is
    # called.
    "ies_plane_text": _batch_builder("golden_batch_29_scenes.py", "ies_plane_text_scene"),
    "ies_plane_file": _batch_builder("golden_batch_29_scenes.py", "ies_plane_file_scene"),
    # M8-FIX-CAMZ: golden_camz_scenes.py, the Texture Coordinate Camera and Window outputs.
    "texture_coordinate_camera": _batch_builder("golden_camz_scenes.py", "camera_scene"),
    "texture_coordinate_window": _batch_builder("golden_camz_scenes.py", "window_scene"),
    # Experiment 019: golden references sample the pixel centre (render_golden.py).
    # Every scene below meets the band against its centred reference (measured 2026-11-17, one
    # repetition each; the golden tests decide it). Scenes registered before 019 are above.
    "noise_baked": _batch_builder("golden_batch_13_scenes.py", "noise_baked_scene"),
    "voronoi_distance_scaled_baked": _batch_builder(
        "golden_batch_13_scenes.py", "voronoi_distance_scaled_baked_scene"
    ),
    "magic": _batch_builder("golden_batch_14_scenes.py", "magic_scene"),
    "magic_baked": _batch_builder("golden_batch_14_scenes.py", "magic_baked_scene"),
    "wave_bands": _batch_builder("golden_batch_14_scenes.py", "wave_scene"),
    "wave_bands_baked": _batch_builder("golden_batch_14_scenes.py", "wave_bands_baked_scene"),
    "wave_rings": _batch_builder("golden_batch_14_scenes.py", "wave_rings_scene"),
    "wave_rings_baked": _batch_builder("golden_batch_14_scenes.py", "wave_rings_baked_scene"),
    "separate_combine_color_hsv": _batch_builder(
        "golden_batch_16_scenes.py", "separate_combine_color_hsv_scene"
    ),
    "separate_combine_color_hsl": _batch_builder(
        "golden_batch_16_scenes.py", "separate_combine_color_hsl_scene"
    ),
    "vector_map_range_smootherstep": _batch_builder(
        "golden_batch_16b_scenes.py", "vector_map_range_smootherstep_scene"
    ),
    "mix_color_dodge": _batch_builder("golden_batch_16b_scenes.py", "mix_color_dodge_scene"),
    "mix_color_divide": _batch_builder("golden_batch_16b_scenes.py", "mix_color_divide_scene"),
    "mix_color_saturation": _batch_builder(
        "golden_batch_16b_scenes.py", "mix_color_saturation_scene"
    ),
    "mix_color_value": _batch_builder("golden_batch_16b_scenes.py", "mix_color_value_scene"),
    "tangent_radial": _batch_builder("golden_batch_19_scenes.py", "tangent_radial_scene"),
    "normal_map_world": _batch_builder("golden_batch_19_scenes.py", "normal_map_world_scene"),
    "normal_map_object": _batch_builder("golden_batch_19_scenes.py", "normal_map_object_scene"),
    "normal_map_blender_world": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_blender_world_scene"
    ),
    "normal_map_blender_object": _batch_builder(
        "golden_batch_19_scenes.py", "normal_map_blender_object_scene"
    ),
    "normal_map_directx": _batch_builder("golden_batch_19_scenes.py", "normal_map_directx_scene"),
    "normal_map_strength": _batch_builder("golden_batch_19_scenes.py", "normal_map_strength_scene"),
    "displacement_world": _batch_builder("golden_batch_19_scenes.py", "displacement_world_scene"),
    "light_path_ray_length": _batch_builder(
        "golden_light_path_scenes.py", "light_path_ray_length_scene"
    ),
    "light_path_glossy": _batch_builder("golden_light_path_scenes.py", "light_path_glossy_scene"),
    # Batch 28 (V1X-NODES batch 28): golden_batch_28_scenes.py, loaded by path when called.
    "sky_single_scattering_plane": _batch_builder(
        "golden_batch_28_scenes.py", "sky_single_scattering_plane_scene"
    ),
    "sky_multiple_scattering_plane": _batch_builder(
        "golden_batch_28_scenes.py", "sky_multiple_scattering_plane_scene"
    ),
    "sky_single_scattering_world": _batch_builder(
        "golden_batch_28_scenes.py", "sky_single_scattering_world_scene"
    ),
    "sky_multiple_scattering_world": _batch_builder(
        "golden_batch_28_scenes.py", "sky_multiple_scattering_world_scene"
    ),
    # Batch 33 (V1X-NODES, Ray Portal BSDF): golden_batch_33_scenes.py, loaded by path when its
    # scene is called. The knobs of each scene are in SCENE_KNOB_OVERRIDES of render_golden.py.
    "ray_portal": _batch_builder("golden_batch_33_scenes.py", "ray_portal_scene"),
    "ray_portal_cycles": _batch_builder("golden_batch_33_scenes.py", "ray_portal_cycles_scene"),
}
# V1X-COLOUR: one scene per (image colour space, working space) of golden_colour_scenes.py, whose
# module imports bpy only in its builder, so its table loads here without a cycle.
GOLDEN_SCENES.update(
    {name: _colour_builder(name) for name in _load_beside("golden_colour_scenes.py").COLOUR_SCENES}
)
# V1X-FLOAT-COLOUR: the float image in each colour space under Linear Rec.709
# (golden_colour_scenes.py).
GOLDEN_SCENES.update(
    {
        name: _float_colour_builder(name)
        for name in _load_beside("golden_colour_scenes.py").FLOAT_COLOUR_SCENES
    }
)
# V1X-COLOUR-ROWS: the colour-to-float scene under each working space (golden_colour_scenes.py).
GOLDEN_SCENES.update(
    {
        name: _colour_to_float_builder(name)
        for name in _load_beside("golden_colour_scenes.py").COLOUR_TO_FLOAT_SCENES
    }
)

# The registered variants of the experiment's lever set, one entry per variant. Each value is
# build()'s keywords; the experiment names them L1-L10, N1-N5, F1 and C1-C4 (step 4 of the card).
LEVERS: dict[str, dict[str, object]] = {
    "L1": {"baked": True},
    "L2": {"seed": 1},
    "L3": {"seed": 2},
    "L4": {"seed": 3},
    "L5": {"vertex_ulp": 1},
    "L6": {"vertex_ulp": -1},
    "L7": {"camera_dx_ulp": 1},
    "L8": {"camera_dx_ulp": -1},
    "L9": {"camera_dy_ulp": 1},
    "L10": {"camera_dy_ulp": -1},
}
NOT_LEVERS: dict[str, dict[str, object]] = {
    "N1": {"camera_dx": FILTER_WIDTH / 2 * WORLD_UNITS_PER_PIXEL},
    "N2": {"camera_dx": -FILTER_WIDTH / 2 * WORLD_UNITS_PER_PIXEL},
    "N3": {"camera_dy": FILTER_WIDTH / 2 * WORLD_UNITS_PER_PIXEL},
    "N4": {"camera_dy": -FILTER_WIDTH / 2 * WORLD_UNITS_PER_PIXEL},
    "N5": {"filter_type": "BOX"},
}
FILTER_CONTROL: dict[str, dict[str, object]] = {
    "F1": {"filter_type": "GAUSSIAN"},
}
STAND_INS: dict[str, dict[str, object]] = {
    "C1": {"constant": 0.5},
    "C2": {"socket": "UV"},
    "C3": {"socket": "Object"},
    "C4": {"camera_dx": WORLD_UNITS_PER_PIXEL},
}
