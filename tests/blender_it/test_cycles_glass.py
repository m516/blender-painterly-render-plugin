# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the Cycles-sampled glass and refraction lobes in ``bounce = cycles``
(V1X-TRANSMISSION, SPEC §4 "Cycles-sampled lobes", ruling D2).

The scene of each material is one furnace sphere under a uniform white world of strength 1, seen
whole by an orthographic camera (furnace-<key>.blend). The sphere is a UV sphere mesh, so its
back faces are triangle back faces, which carry Cycles' back-face convention (V1X-BACKFACE). The
sphere is white, so an energy-conserving closure gives 1 on its own sphere. The five materials:

- Glass BSDF (GGX, IOR 1.45) at roughness 0, 0.3 and 0.7;
- Refraction BSDF (GGX, IOR 1.45) at roughness 0.3;
- Principled BSDF with Transmission Weight 1 at roughness 0.2 (IOR 1.45, Metallic 0).

The decision compares, per material, the ensemble of per-seed means of the sphere's eroded mask
(the mean of the RGB channels over the mask) between Painterly with ``bounce = cycles`` (16 seeds,
256 passes), Painterly with ``bounce = smallpaint`` (16 seeds, 256 passes), and Cycles (16 seeds,
512 samples, Clamp 0, default filter width 1.5 Gaussian). ``ensemble.decide`` at alpha 0.01 is a
sign-flip test of each side's values about the Cycles ensemble mean, Holm-corrected over the family.
``bounce = cycles`` must not be rejected on any key, and ``bounce = smallpaint`` must be rejected on
at least one key (the scene detects the smallpaint glass, which has no Fresnel reflection).

Depth: Painterly's max depth D is Cycles' max_bounce D - 1 (SPEC §6, S6-1c;
scene/integrator.cpp:222), so Painterly's max_depth 8 is Cycles' Max Bounces 7. Transmission
bounces are 8, above 7, so they do not limit the paths. Clamp 0.

Filter Glossy is 0: Painterly does not implement Cycles' adaptive roughness blur
(`surface_shader.h:189-213`, `blur_glossy`), and SPEC §6 ("Back faces") records that departure.
The Cycles side therefore runs the shared script with ``c.blur_glossy = 0.0`` inserted (see
``CYCLES_GLASS_SCRIPT``).

The helpers (installing the extension, the Blender profile, rendering both sides, the eroded mask)
are those of test_cycles_glossy.py and test_cycles_select.py. The tests are slow and are marked
``slow``. They skip as the other Blender tests do. Run them alone with
``pytest -m slow tests/blender_it/test_cycles_glass.py``.
"""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble


def _load_sibling(name: str) -> ModuleType:
    """A sibling test module by file path (pytest imports test modules with importlib mode)."""
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(name[:-3], path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


select = _load_sibling("test_cycles_select.py")
glossy = _load_sibling("test_cycles_glossy.py")

# The Cycles side with Filter Glossy off: the shared script (test_cycles_select.py) with one line
# inserted before its clamp settings. The shared script and the other tests keep blur_glossy 1.0.
_CYCLES_GLASS_MARKER = "    c.sample_clamp_direct"
assert select.CYCLES_RENDER_SCRIPT.count(_CYCLES_GLASS_MARKER) == 1
CYCLES_GLASS_SCRIPT = select.CYCLES_RENDER_SCRIPT.replace(
    _CYCLES_GLASS_MARKER, "    c.blur_glossy = 0.0\n" + _CYCLES_GLASS_MARKER
)

# The family-wise level of the decision (alpha = 0.01, as the other statistical tests).
ALPHA = 0.01
ENSEMBLE_SIZE = 16
# Scene parameter: the square render size. Not tuned.
RESOLUTION = 200
PAINTERLY_PASSES = 256
CYCLES_SAMPLES = 512
PAINTERLY_THREADS = 8
PAINTERLY_CHAIN = "row"
# SPEC §6 S6-1c: Painterly's max depth D is Cycles' Max Bounces D - 1.
PAINTERLY_MAX_DEPTH = 8
CYCLES_MAX_BOUNCES = 7
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
CYCLES_FILTER_WIDTH = 1.5
CYCLES_FILTER_TYPE = "GAUSSIAN"
CYCLES_CLAMP = 0.0
MASK_SAMPLES = 1
MASK_FILTER_WIDTH = 0.01
MASK_MAX_BOUNCES = 0
MASK_SEED = 1
MASK_ERODE_ITERATIONS = 3
# The sphere's view: an orthographic camera whose width is GRID_VIEW Blender units. Not tuned.
GRID_VIEW = 4.0
IOR = 1.45

# (key, kind, parameters). Each material is one scene and one key.
MATERIALS = (
    ("glass.r0.0", "glass", {"distribution": "ggx", "roughness": 0.0, "ior": IOR}),
    ("glass.r0.3", "glass", {"distribution": "ggx", "roughness": 0.3, "ior": IOR}),
    ("glass.r0.7", "glass", {"distribution": "ggx", "roughness": 0.7, "ior": IOR}),
    ("refraction.r0.3", "refraction", {"distribution": "ggx", "roughness": 0.3, "ior": IOR}),
    (
        "principled.transmission.r0.2",
        "principled",
        {"metallic": 0.0, "roughness": 0.2, "transmission": 1.0, "ior": IOR},
    ),
)
ALL_KEYS = [material[0] for material in MATERIALS]

# The embedded Blender script that builds one sphere's scene: furnace-<key>.blend (lit by a white
# world) and labels-<key>.blend (the emission-only mask copy). It takes one material, as MATERIALS
# lists it.
SPHERE_SCRIPT = '''\
"""Build one furnace sphere: furnace-<key>.blend (white world) and labels-<key>.blend (mask)."""

import sys
from pathlib import Path

import bmesh
import bpy

out_dir = Path(sys.argv[sys.argv.index("--") + 1])
resolution = int(sys.argv[sys.argv.index("--") + 2])
material = eval(sys.argv[sys.argv.index("--") + 3])
grid_view = float(sys.argv[sys.argv.index("--") + 4])
out_dir.mkdir(parents=True, exist_ok=True)

SPHERE_RADIUS = 1.0
CAMERA_DISTANCE = 10.0
WHITE = (1.0, 1.0, 1.0, 1.0)
name, kind, params = material


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Raw"
    return scene


def add_camera(scene):
    camera = bpy.data.cameras.new("camera")
    camera.type = "ORTHO"
    camera.ortho_scale = grid_view
    obj = bpy.data.objects.new("camera", camera)
    obj.location = (0.0, -CAMERA_DISTANCE, 0.0)
    obj.rotation_euler = (1.5707963267948966, 0.0, 0.0)
    scene.collection.objects.link(obj)
    scene.camera = obj


def glass_material(name, distribution, roughness, ior):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    glass = nodes.new("ShaderNodeBsdfGlass")
    glass.distribution = distribution.upper()
    glass.inputs["Color"].default_value = WHITE
    glass.inputs["Roughness"].default_value = roughness
    glass.inputs["IOR"].default_value = ior
    links.new(glass.outputs["BSDF"], out.inputs["Surface"])
    return mat


def refraction_material(name, distribution, roughness, ior):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    refraction = nodes.new("ShaderNodeBsdfRefraction")
    refraction.distribution = distribution.upper()
    refraction.inputs["Color"].default_value = WHITE
    refraction.inputs["Roughness"].default_value = roughness
    refraction.inputs["IOR"].default_value = ior
    links.new(refraction.outputs["BSDF"], out.inputs["Surface"])
    return mat


def principled_material(name, metallic, roughness, transmission, ior):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = WHITE
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Transmission Weight"].default_value = transmission
    bsdf.inputs["IOR"].default_value = ior
    return mat


def emission_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = WHITE
    emission.inputs["Strength"].default_value = 1.0
    links.new(emission.outputs["Emission"], out.inputs["Surface"])
    return mat


def sphere_material(name, kind, params):
    if kind == "glass":
        return glass_material(name, params["distribution"], params["roughness"], params["ior"])
    if kind == "refraction":
        return refraction_material(
            name, params["distribution"], params["roughness"], params["ior"]
        )
    return principled_material(
        name, params["metallic"], params["roughness"], params["transmission"], params["ior"]
    )


def add_sphere(scene, mat):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=SPHERE_RADIUS)
    mesh = bpy.data.meshes.new(f"sphere-{name}")
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(f"sphere-{name}", mesh)
    scene.collection.objects.link(obj)


scene = empty_scene()
world = bpy.data.worlds.new("furnace")
world.use_nodes = True
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = WHITE
background.inputs["Strength"].default_value = 1.0
scene.world = world
add_camera(scene)
add_sphere(scene, sphere_material(name, kind, params))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"furnace-{name}.blend"), check_existing=False)

scene = empty_scene()
scene.world = None
add_camera(scene)
add_sphere(scene, emission_material(name))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"labels-{name}.blend"), check_existing=False)
print("make_sphere: wrote", name, flush=True)
'''


def _render_painterly(base, env, script, blend, out_dir, seeds, passes, bounce, what):
    select._run(
        base
        + [
            "--python",
            str(script),
            "--",
            "--blend",
            str(blend),
            "--out-dir",
            str(out_dir),
            "--seeds",
            seeds,
            "--passes",
            str(passes),
            "--threads",
            str(PAINTERLY_THREADS),
            "--chain",
            PAINTERLY_CHAIN,
            "--max-depth",
            str(PAINTERLY_MAX_DEPTH),
            "--spiral-frame",
            PAINTERLY_SPIRAL_FRAME,
            "--units",
            PAINTERLY_UNITS,
            "--bounce",
            bounce,
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        what,
    )


def _render_cycles(base, env, script, blend, out_dir, seeds, samples, what):
    select._run(
        base
        + [
            "--python",
            str(script),
            "--",
            "--blend",
            str(blend),
            "--out-dir",
            str(out_dir),
            "--seeds",
            seeds,
            "--samples",
            str(samples),
            "--filter-width",
            str(CYCLES_FILTER_WIDTH),
            "--filter-type",
            CYCLES_FILTER_TYPE,
            "--max-bounces",
            str(CYCLES_MAX_BOUNCES),
            "--clamp",
            str(CYCLES_CLAMP),
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        what,
    )


def _make_sphere(base, env, scene_script: Path, scenes: Path, material) -> tuple[Path, Path]:
    key = material[0]
    select._run(
        base
        + [
            "--python",
            str(scene_script),
            "--",
            str(scenes),
            str(RESOLUTION),
            repr(material),
            str(GRID_VIEW),
        ],
        env,
        f"make_sphere {key}",
    )
    return scenes / f"furnace-{key}.blend", scenes / f"labels-{key}.blend"


def _mask_of(base, env, cycles_script: Path, labels_blend: Path, labels_dir: Path) -> np.ndarray:
    select._run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(labels_blend),
            "--out-dir",
            str(labels_dir),
            "--seeds",
            str(MASK_SEED),
            "--samples",
            str(MASK_SAMPLES),
            "--filter-width",
            str(MASK_FILTER_WIDTH),
            "--filter-type",
            CYCLES_FILTER_TYPE,
            "--max-bounces",
            str(MASK_MAX_BOUNCES),
            "--clamp",
            str(CYCLES_CLAMP),
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        "mask render",
    )
    return glossy._sphere_mask(labels_dir)


def test_cycles_glass_script_turns_filter_glossy_off() -> None:
    """The Cycles side of this file sets blur_glossy 0 before the clamp, once (the replacement ran).

    A later edit of the shared script must not silently drop the line: the decision depends on it
    (the table of V1X-TRANSMISSION's card: the Cycles side at blur_glossy 1.0 is 0.92706 against
    0.94049 at 0.0 for glass.r0.3).
    """
    lines = CYCLES_GLASS_SCRIPT.splitlines()
    index = lines.index("    c.blur_glossy = 0.0")
    assert CYCLES_GLASS_SCRIPT.count("c.blur_glossy") == 1
    assert lines[index + 1].startswith(_CYCLES_GLASS_MARKER)


@pytest.fixture(scope="module")
def glass_run(tmp_path_factory) -> dict:
    """Render every glass sphere once: the per-seed ensembles of the three sides, the timings and
    the ratios of means and variance ratios of the bounce = cycles side."""
    tmp_path = tmp_path_factory.mktemp("glass")
    base, env, zip_path = glossy._blender_env(tmp_path)
    glossy._install(base, env, zip_path)

    scene_script = tmp_path / "make_sphere.py"
    scene_script.write_text(SPHERE_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(CYCLES_GLASS_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    scenes = tmp_path / "scenes"

    cycles_per_key: list[list[dict[str, float]]] = []
    painterly_per_key: list[list[dict[str, float]]] = []
    smallpaint_per_key: list[list[dict[str, float]]] = []
    seconds = {"cycles": 0.0, "painterly_cycles": 0.0, "painterly_smallpaint": 0.0}
    for material in MATERIALS:
        key = material[0]
        furnace_blend, labels_blend = _make_sphere(base, env, scene_script, scenes, material)
        mask = _mask_of(base, env, cycles_script, labels_blend, tmp_path / f"labels-{key}")

        cycles_dir = tmp_path / f"cycles-{key}"
        started = time.perf_counter()
        _render_cycles(
            base,
            env,
            cycles_script,
            furnace_blend,
            cycles_dir,
            select._seeds(ENSEMBLE_SIZE),
            CYCLES_SAMPLES,
            f"Cycles renders ({key})",
        )
        seconds["cycles"] += time.perf_counter() - started
        cycles_per_key.append(glossy._keys_of(cycles_dir, key, mask))

        cycles_side = tmp_path / f"painterly-cycles-{key}"
        started = time.perf_counter()
        _render_painterly(
            base,
            env,
            painterly_script,
            furnace_blend,
            cycles_side,
            select._seeds(ENSEMBLE_SIZE),
            PAINTERLY_PASSES,
            "cycles",
            f"Painterly renders (bounce = cycles, {key})",
        )
        seconds["painterly_cycles"] += time.perf_counter() - started
        painterly_per_key.append(glossy._keys_of(cycles_side, key, mask))

        smallpaint_side = tmp_path / f"painterly-smallpaint-{key}"
        started = time.perf_counter()
        _render_painterly(
            base,
            env,
            painterly_script,
            furnace_blend,
            smallpaint_side,
            select._seeds(ENSEMBLE_SIZE),
            PAINTERLY_PASSES,
            "smallpaint",
            f"Painterly renders (bounce = smallpaint, {key})",
        )
        seconds["painterly_smallpaint"] += time.perf_counter() - started
        smallpaint_per_key.append(glossy._keys_of(smallpaint_side, key, mask))

    cycles_keys = glossy._merge(cycles_per_key)
    painterly_keys = glossy._merge(painterly_per_key)
    smallpaint_keys = glossy._merge(smallpaint_per_key)

    ratios = {}
    variance_ratios = {}
    for key in ALL_KEYS:
        p_values = np.array([k[key] for k in painterly_keys])
        c_values = np.array([k[key] for k in cycles_keys])
        ratios[key] = float(np.mean(p_values) / np.mean(c_values))
        variance_ratios[key] = float(np.var(p_values, ddof=1) / np.var(c_values, ddof=1))
    return {
        "cycles": cycles_keys,
        "painterly": painterly_keys,
        "smallpaint": smallpaint_keys,
        "seconds": seconds,
        "ratios": ratios,
        "variance_ratios": variance_ratios,
    }


@pytest.mark.slow
def test_cycles_glass_matches_cycles_on_furnace_spheres(glass_run: dict) -> None:
    """``bounce = cycles`` matches Cycles on the five glass and refraction keys.

    ``ensemble.decide`` at alpha 0.01, Holm-corrected over the five keys: none may be rejected for
    ``bounce = cycles``. ``bounce = smallpaint`` must be rejected on at least one key (the power
    check). Prints the runtimes, the ratios of means and the p-values.
    """
    comparison = ensemble.decide(glass_run["painterly"], glass_run["cycles"], ALL_KEYS, alpha=ALPHA)
    smallpaint_comparison = ensemble.decide(
        glass_run["smallpaint"], glass_run["cycles"], ALL_KEYS, alpha=ALPHA
    )
    report = {
        "resolution": RESOLUTION,
        "renders_per_side": ENSEMBLE_SIZE,
        "seconds": {name: round(value, 1) for name, value in glass_run["seconds"].items()},
        "min_attainable_p": comparison.min_attainable_p,
        "bounce_cycles": {
            "rejected": comparison.rejected,
            "pvalues": comparison.pvalues,
            "ratio_of_means": {key: glass_run["ratios"][key] for key in ALL_KEYS},
            "variance_ratio_painterly_over_cycles": {
                key: glass_run["variance_ratios"][key] for key in ALL_KEYS
            },
        },
        "bounce_smallpaint": {
            "rejected": smallpaint_comparison.rejected,
            "pvalues": smallpaint_comparison.pvalues,
            "ratio_of_means": {
                key: float(
                    np.mean([k[key] for k in glass_run["smallpaint"]])
                    / np.mean([k[key] for k in glass_run["cycles"]])
                )
                for key in ALL_KEYS
            },
        },
    }
    print("test_cycles_glass:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in comparison.rejected.items() if hit]
    assert not rejected, f"bounce = cycles differs from Cycles on {rejected}: {report}"
    assert any(smallpaint_comparison.rejected.values()), (
        "bounce = smallpaint is not rejected on any key, so the scene does not detect the "
        f"smallpaint glass: {report}"
    )
