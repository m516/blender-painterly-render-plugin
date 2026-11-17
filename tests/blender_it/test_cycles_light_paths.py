# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical tests of Filter Glossy and the Caustics toggles in ``bounce = cycles``
(V1X-LIGHTPATHS, SPEC §6 "Filter Glossy and Caustics").

Three configurations, each one test function, so that each can run alone in its own foreground
window (``pytest -m slow tests/blender_it/test_cycles_light_paths.py -k <name>``):

- **A, the glass furnace at Filter Glossy 1.0 on both sides.** The scene of test_cycles_glass.py
  (one furnace sphere per glass material), with ``scene.cycles.blur_glossy`` 1.0 in the blend: the
  Cycles side is Cycles at its default, and the Painterly side reads the same value through the
  add-on's sync. ``bounce = cycles`` must not be rejected on any key. Power check: Painterly with
  the filter forced off (``blur_glossy`` 0 in its blend) against Cycles at 1.0 must be rejected on
  at least one key, or the scene cannot see the blur.
- **B, Filter Glossy off on both sides.** The same scene at ``blur_glossy`` 0 (the kernel's FLT_MAX
  sentinel): ``bounce = cycles`` must not be rejected on any key.
- **C, the caustics toggles off on both sides.** A floor under a light plate, with a rough metal
  sphere and a glass sphere on it (black world, so the floor is lit only through the spheres and
  the caustic paths). ``caustics_reflective`` and ``caustics_refractive`` are off in the blend, so
  both sides read them off. ``bounce = cycles`` must not be rejected on any of the three keys.
  Power check: Painterly with both toggles on against Cycles with them off must be rejected on at
  least one key.

  The one run of C is shared by four tests. C compares on a matched pixel footprint (experiment
  021, SPEC §7): Painterly's ``jitter`` is 0.5/F of the image side (a uniform half-pixel footprint)
  and Cycles' pixel filter is BOX of width 1 px, so both sides integrate the pixel area. On the
  default footprint (Painterly's jitter 1/1400, Cycles GAUSSIAN 1.5 px, which point-samples the
  pixel centres) the metal and glass keys were recorded gaps (ratios 0.9062 and 1.5034); experiment
  021 showed that the footprint is the cause, and on the matched footprint both keys agree.

The decision is the one of test_cycles_glass.py: ``ensemble.decide`` at alpha 0.01, Holm-corrected
over the keys, with 16 renders per side (seeds 1 to 16), 200 px, Painterly 256 passes, Cycles 512
samples, Clamp 0, Max Bounces 7 and Painterly max_depth 8 (SPEC §6, S6-1c). The helpers (the
extension install, the isolated Blender profile, the renders, the eroded masks) are those of
test_cycles_glass.py and test_cycles_glossy.py; they are imported, not copied.

The tests are marked ``slow`` and skip as the other Blender tests do.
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


glass = _load_sibling("test_cycles_glass.py")
select = glass.select
glossy = glass.glossy

ALPHA = glass.ALPHA
ENSEMBLE_SIZE = glass.ENSEMBLE_SIZE
RESOLUTION = glass.RESOLUTION
PAINTERLY_PASSES = glass.PAINTERLY_PASSES
CYCLES_SAMPLES = glass.CYCLES_SAMPLES
CYCLES_MAX_BOUNCES = glass.CYCLES_MAX_BOUNCES
CYCLES_CLAMP = glass.CYCLES_CLAMP
GRID_VIEW = glass.GRID_VIEW
MASK_ERODE_ITERATIONS = glass.MASK_ERODE_ITERATIONS
ALL_KEYS = glass.ALL_KEYS

# Configuration C's pixel footprint (experiment 021, SPEC §7). Painterly's jitter is a fraction of
# the image side, so 0.5/F is a uniform half-pixel footprint at F pixels; Cycles' BOX filter of
# width 1 px integrates the pixel area. A and B are uniform furnaces and keep their own footprint.
CAUSTICS_JITTER = 0.5 / RESOLUTION
CAUSTICS_FILTER_TYPE = "BOX"
CAUSTICS_FILTER_WIDTH = 1.0

_PAINTERLY_BOUNCE_LINE = "    s.bounce = args.bounce\n"
assert select.PAINTERLY_RENDER_SCRIPT.count(_PAINTERLY_BOUNCE_LINE) == 1
CAUSTICS_PAINTERLY_SCRIPT = select.PAINTERLY_RENDER_SCRIPT.replace(
    _PAINTERLY_BOUNCE_LINE, _PAINTERLY_BOUNCE_LINE + f"    s.jitter = {CAUSTICS_JITTER!r}\n", 1
)

# The one line of the furnace scene that the three configurations differ by: the blend's Filter
# Glossy. It is set on the scene before the world, so the furnace sphere's blend carries it.
_FURNACE_MARKER = 'scene = empty_scene()\nworld = bpy.data.worlds.new("furnace")'


def _furnace_script(blur_glossy: float) -> str:
    """The sphere script of test_cycles_glass.py with ``scene.cycles.blur_glossy`` set."""
    assert glass.SPHERE_SCRIPT.count(_FURNACE_MARKER) == 1
    return glass.SPHERE_SCRIPT.replace(
        _FURNACE_MARKER,
        f"scene = empty_scene()\nscene.cycles.blur_glossy = {float(blur_glossy)!r}\n"
        'world = bpy.data.worlds.new("furnace")',
    )


# The caustics scene (C): a floor, a rough metal sphere and a glass sphere on it, a light plate
# outside the frame, and a black world. The camera looks straight down (orthographic). The scene
# and the three label scenes share the geometry below. Not tuned.
CAUSTICS_COMMON = """\
import sys
from pathlib import Path

import bmesh
import bpy

WHITE = (1.0, 1.0, 1.0, 1.0)
FLOOR = {"center": (0.0, 0.0, -0.01), "size": (8.0, 8.0, 0.02)}
PLATE = {
    "center": (3.0, 0.0, 3.0),
    "size": (2.0, 2.0, 0.02),
    "rotation": (3.141592653589793, 0.0, 0.0),
}
METAL = {"center": (-0.5, 0.0, 0.25), "radius": 0.25}
GLASS = {"center": (0.6, 0.0, 0.1), "radius": 0.1}


def empty_scene(resolution):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Raw"
    scene.world = None
    return scene


def add_camera(scene, grid_view):
    camera = bpy.data.cameras.new("camera")
    camera.type = "ORTHO"
    camera.ortho_scale = grid_view
    obj = bpy.data.objects.new("camera", camera)
    obj.location = (0.0, 0.0, 8.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    scene.collection.objects.link(obj)
    scene.camera = obj


def diffuse_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = WHITE
    bsdf.inputs["Roughness"].default_value = 1.0
    bsdf.inputs["Specular IOR Level"].default_value = 0.0
    return mat


def metal_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = WHITE
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 0.1
    return mat


def glass_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    glass = nodes.new("ShaderNodeBsdfGlass")
    glass.distribution = "GGX"
    glass.inputs["Color"].default_value = WHITE
    glass.inputs["Roughness"].default_value = 0.0
    glass.inputs["IOR"].default_value = 1.45
    links.new(glass.outputs["BSDF"], out.inputs["Surface"])
    return mat


def emission_material(name, strength):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = WHITE
    emission.inputs["Strength"].default_value = strength
    links.new(emission.outputs["Emission"], out.inputs["Surface"])
    return mat


def add_box(scene, name, spec, mat):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= spec["size"][0]
        v.co.y *= spec["size"][1]
        v.co.z *= spec["size"][2]
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = spec["center"]
    obj.rotation_euler = spec.get("rotation", (0.0, 0.0, 0.0))
    scene.collection.objects.link(obj)


def add_sphere(scene, name, spec, mat):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=spec["radius"])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = spec["center"]
    scene.collection.objects.link(obj)
"""

CAUSTICS_SCENE_SCRIPT = (
    CAUSTICS_COMMON
    + """
out_dir = Path(sys.argv[sys.argv.index("--") + 1])
resolution = int(sys.argv[sys.argv.index("--") + 2])
caustics = sys.argv[sys.argv.index("--") + 3] == "1"
grid_view = float(sys.argv[sys.argv.index("--") + 4])
out_dir.mkdir(parents=True, exist_ok=True)
scene = empty_scene(resolution)
scene.cycles.caustics_reflective = caustics
scene.cycles.caustics_refractive = caustics
add_camera(scene, grid_view)
add_box(scene, "floor", FLOOR, diffuse_material("floor"))
add_box(scene, "plate", PLATE, emission_material("plate", 20.0))
add_sphere(scene, "metal", METAL, metal_material("metal"))
add_sphere(scene, "glass", GLASS, glass_material("glass"))
name = "on" if caustics else "off"
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"caustics-{name}.blend"), check_existing=False)
print("make_caustics: wrote", name, flush=True)
"""
)

CAUSTICS_LABEL_SCRIPT = (
    CAUSTICS_COMMON
    + """
out_dir = Path(sys.argv[sys.argv.index("--") + 1])
resolution = int(sys.argv[sys.argv.index("--") + 2])
key = sys.argv[sys.argv.index("--") + 3]
grid_view = float(sys.argv[sys.argv.index("--") + 4])
out_dir.mkdir(parents=True, exist_ok=True)
scene = empty_scene(resolution)
add_camera(scene, grid_view)
if key == "floor":
    add_box(scene, "floor", FLOOR, emission_material("floor", 1.0))
elif key == "metal":
    add_sphere(scene, "metal", METAL, emission_material("metal", 1.0))
else:
    add_sphere(scene, "glass", GLASS, emission_material("glass", 1.0))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"labels-{key}.blend"), check_existing=False)
print("make_label:", key, flush=True)
"""
)

CAUSTICS_KEYS = ("floor", "metal", "glass")


def _render_mask_lit(base, env, cycles_script: Path, labels_blend: Path, labels_dir: Path):
    """The raw lit region of an emission-only label render (before any erosion)."""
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
            str(glass.MASK_SEED),
            "--samples",
            str(glass.MASK_SAMPLES),
            "--filter-width",
            str(glass.MASK_FILTER_WIDTH),
            "--filter-type",
            glass.CYCLES_FILTER_TYPE,
            "--max-bounces",
            str(glass.MASK_MAX_BOUNCES),
            "--clamp",
            str(glass.CYCLES_CLAMP),
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        "label render",
    )
    return np.load(labels_dir / f"seed-{glass.MASK_SEED:02d}.npy")[..., 0] > 0.5


def _eroded(mask: np.ndarray) -> np.ndarray:
    for _ in range(MASK_ERODE_ITERATIONS):
        mask = select._erode(mask)
    assert mask.any(), "an eroded mask is empty"
    return mask


def _painterly_keys(base, env, painterly_script, blend, out_dir, key, mask, what):
    glass._render_painterly(
        base,
        env,
        painterly_script,
        blend,
        out_dir,
        select._seeds(ENSEMBLE_SIZE),
        PAINTERLY_PASSES,
        "cycles",
        what,
    )
    return glossy._keys_of(out_dir, key, mask)


def _cycles_keys(base, env, cycles_script, blend, out_dir, key, mask, what):
    glass._render_cycles(
        base,
        env,
        cycles_script,
        blend,
        out_dir,
        select._seeds(ENSEMBLE_SIZE),
        CYCLES_SAMPLES,
        what,
    )
    return glossy._keys_of(out_dir, key, mask)


def _caustics_cycles_keys(base, env, cycles_script, blend, out_dir, key, mask, what):
    """Configuration C's Cycles side: the matched BOX footprint (else as glass._render_cycles)."""
    select._run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(blend),
            "--out-dir",
            str(out_dir),
            "--seeds",
            select._seeds(ENSEMBLE_SIZE),
            "--samples",
            str(CYCLES_SAMPLES),
            "--filter-width",
            str(CAUSTICS_FILTER_WIDTH),
            "--filter-type",
            CAUSTICS_FILTER_TYPE,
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
    return glossy._keys_of(out_dir, key, mask)


def _report(name: str, comparison, power, ratios: dict, seconds: dict) -> dict:
    report = {
        "configuration": name,
        "resolution": RESOLUTION,
        "renders_per_side": ENSEMBLE_SIZE,
        "seconds": {k: round(v, 1) for k, v in seconds.items()},
        "min_attainable_p": comparison.min_attainable_p,
        "bounce_cycles": {
            "rejected": comparison.rejected,
            "pvalues": comparison.pvalues,
            "ratio_of_means": ratios,
        },
    }
    if power is not None:
        report["power_check"] = {"rejected": power.rejected, "pvalues": power.pvalues}
    print(f"test_cycles_light_paths {name}:", json.dumps(report, indent=2, sort_keys=True))
    return report


def _furnace_side_keys(tmp_path: Path, blur_glossy: float, power_blur: float | None):
    """Configurations A and B: every furnace material at one blur, and optionally a power side."""
    base, env, zip_path = glossy._blender_env(tmp_path)
    glossy._install(base, env, zip_path)
    scene_script = tmp_path / "make_sphere.py"
    scene_script.write_text(_furnace_script(blur_glossy), encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(select.CYCLES_RENDER_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    power_script = None
    if power_blur is not None:
        power_script = tmp_path / "make_sphere_power.py"
        power_script.write_text(_furnace_script(power_blur), encoding="utf-8")
    scenes = tmp_path / "scenes"
    power_scenes = tmp_path / "scenes-power"

    cycles_per_key, painterly_per_key, power_per_key = [], [], []
    seconds = {"cycles": 0.0, "painterly_cycles": 0.0, "painterly_power": 0.0}
    for material in glass.MATERIALS:
        key = material[0]
        furnace_blend, labels_blend = glass._make_sphere(base, env, scene_script, scenes, material)
        mask = glass._mask_of(base, env, cycles_script, labels_blend, tmp_path / f"labels-{key}")

        started = time.perf_counter()
        cycles_per_key.append(
            _cycles_keys(
                base,
                env,
                cycles_script,
                furnace_blend,
                tmp_path / f"cycles-{key}",
                key,
                mask,
                f"Cycles renders ({key})",
            )
        )
        seconds["cycles"] += time.perf_counter() - started

        started = time.perf_counter()
        painterly_per_key.append(
            _painterly_keys(
                base,
                env,
                painterly_script,
                furnace_blend,
                tmp_path / f"painterly-{key}",
                key,
                mask,
                f"Painterly renders (bounce = cycles, {key})",
            )
        )
        seconds["painterly_cycles"] += time.perf_counter() - started

        if power_script is not None:
            power_blend, _ = glass._make_sphere(base, env, power_script, power_scenes, material)
            started = time.perf_counter()
            power_per_key.append(
                _painterly_keys(
                    base,
                    env,
                    painterly_script,
                    power_blend,
                    tmp_path / f"power-{key}",
                    key,
                    mask,
                    f"Painterly power renders ({key})",
                )
            )
            seconds["painterly_power"] += time.perf_counter() - started
    return cycles_per_key, painterly_per_key, power_per_key, seconds


def _ratios(painterly_per_key, cycles_per_key, keys) -> dict:
    """The ratio of the two sides' means per key (the ensembles are per key, then merged)."""
    merged_p = glossy._merge(painterly_per_key)
    merged_c = glossy._merge(cycles_per_key)
    return {
        key: float(np.mean([k[key] for k in merged_p]) / np.mean([k[key] for k in merged_c]))
        for key in keys
    }


def _assert_furnace(name: str, blur_glossy: float, power_blur: float | None, tmp_path: Path):
    cycles_per_key, painterly_per_key, power_per_key, seconds = _furnace_side_keys(
        tmp_path, blur_glossy, power_blur
    )
    cycles_keys = glossy._merge(cycles_per_key)
    painterly_keys = glossy._merge(painterly_per_key)
    comparison = ensemble.decide(painterly_keys, cycles_keys, ALL_KEYS, alpha=ALPHA)
    power = None
    if power_per_key:
        power = ensemble.decide(glossy._merge(power_per_key), cycles_keys, ALL_KEYS, alpha=ALPHA)
    report = _report(
        name, comparison, power, _ratios(painterly_per_key, cycles_per_key, ALL_KEYS), seconds
    )
    rejected = [key for key, hit in comparison.rejected.items() if hit]
    assert not rejected, f"{name}: bounce = cycles differs from Cycles on {rejected}: {report}"
    if power is not None:
        assert any(power.rejected.values()), f"{name}: the power check sees no difference: {report}"


@pytest.mark.slow
def test_configuration_a_glass_furnace_at_filter_glossy_one(tmp_path: Path) -> None:
    """A: Filter Glossy 1.0 on both sides, bounce = cycles not rejected; filter off is rejected."""
    _assert_furnace("A", 1.0, 0.0, tmp_path)


@pytest.mark.slow
def test_configuration_b_glass_furnace_with_filter_glossy_off(tmp_path: Path) -> None:
    """B: Filter Glossy 0 on both sides (the FLT_MAX sentinel): bounce = cycles not rejected."""
    _assert_furnace("B", 0.0, None, tmp_path)


def _caustics_run(tmp_path: Path) -> dict:
    """C: the renders once (both caustics toggles off on both sides, then the power side with them
    on), and the decision and the report of every key."""
    base, env, zip_path = glossy._blender_env(tmp_path)
    glossy._install(base, env, zip_path)
    scene_script = tmp_path / "make_caustics.py"
    scene_script.write_text(CAUSTICS_SCENE_SCRIPT, encoding="utf-8")
    label_script = tmp_path / "make_label.py"
    label_script.write_text(CAUSTICS_LABEL_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(select.CYCLES_RENDER_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(CAUSTICS_PAINTERLY_SCRIPT, encoding="utf-8")

    def scene_blend(caustics: bool) -> Path:
        out = tmp_path / ("scene-on" if caustics else "scene-off")
        select._run(
            base
            + [
                "--python",
                str(scene_script),
                "--",
                str(out),
                str(RESOLUTION),
                "1" if caustics else "0",
                str(GRID_VIEW),
            ],
            env,
            "make_caustics",
        )
        return out / f"caustics-{'on' if caustics else 'off'}.blend"

    off_blend = scene_blend(False)
    on_blend = scene_blend(True)

    masks = {}
    lit = {}
    for key in CAUSTICS_KEYS:
        labels_dir = tmp_path / f"labels-{key}"
        labels_blend = tmp_path / f"labels-{key}" / f"labels-{key}.blend"
        select._run(
            base
            + [
                "--python",
                str(label_script),
                "--",
                str(labels_dir),
                str(RESOLUTION),
                key,
                str(GRID_VIEW),
            ],
            env,
            f"make_label {key}",
        )
        lit[key] = _render_mask_lit(base, env, cycles_script, labels_blend, labels_dir)
    # The floor excludes the two spheres; each sphere is its own eroded mask.
    masks["floor"] = _eroded(lit["floor"] & ~lit["metal"] & ~lit["glass"])
    masks["metal"] = _eroded(lit["metal"])
    masks["glass"] = _eroded(lit["glass"])

    seconds = {"cycles": 0.0, "painterly_off": 0.0, "painterly_on": 0.0}
    cycles_per_key, painterly_per_key, power_per_key = [], [], []
    started = time.perf_counter()
    for key in CAUSTICS_KEYS:
        cycles_per_key.append(
            _caustics_cycles_keys(
                base,
                env,
                cycles_script,
                off_blend,
                tmp_path / f"cycles-off-{key}",
                key,
                masks[key],
                f"Cycles renders (caustics off, {key})",
            )
        )
    seconds["cycles"] = time.perf_counter() - started

    started = time.perf_counter()
    for key in CAUSTICS_KEYS:
        painterly_per_key.append(
            _painterly_keys(
                base,
                env,
                painterly_script,
                off_blend,
                tmp_path / f"painterly-off-{key}",
                key,
                masks[key],
                f"Painterly renders (caustics off, {key})",
            )
        )
    seconds["painterly_off"] = time.perf_counter() - started

    started = time.perf_counter()
    for key in CAUSTICS_KEYS:
        power_per_key.append(
            _painterly_keys(
                base,
                env,
                painterly_script,
                on_blend,
                tmp_path / f"painterly-on-{key}",
                key,
                masks[key],
                f"Painterly renders (caustics on, {key})",
            )
        )
    seconds["painterly_on"] = time.perf_counter() - started

    cycles_keys = glossy._merge(cycles_per_key)
    keys = list(CAUSTICS_KEYS)
    comparison = ensemble.decide(glossy._merge(painterly_per_key), cycles_keys, keys, alpha=ALPHA)
    power = ensemble.decide(glossy._merge(power_per_key), cycles_keys, keys, alpha=ALPHA)
    report = _report(
        "C",
        comparison,
        power,
        _ratios(painterly_per_key, cycles_per_key, keys),
        seconds,
    )
    report["footprint"] = {
        "painterly_jitter": CAUSTICS_JITTER,
        "cycles_filter": [CAUSTICS_FILTER_TYPE, CAUSTICS_FILTER_WIDTH],
    }
    return {"comparison": comparison, "power": power, "report": report}


@pytest.fixture(scope="module")
def caustics_run(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The one run of configuration C that the four C tests read (renders once per session)."""
    return _caustics_run(tmp_path_factory.mktemp("configuration_c"))


@pytest.mark.slow
def test_configuration_c_floor_is_not_rejected(caustics_run: dict) -> None:
    """C, the floor: bounce = cycles is not rejected on the floor with both toggles off."""
    comparison = caustics_run["comparison"]
    assert not comparison.rejected["floor"], f"C floor: {caustics_run['report']}"


@pytest.mark.slow
def test_configuration_c_metal_key(caustics_run: dict) -> None:
    """C, the metal sphere: bounce = cycles is not rejected on the matched footprint (exp. 021).

    Was a strict xfail on the default footprint (ratio of means 0.9062, p 3.1e-5); on the matched
    footprint (Painterly jitter 0.5/F, Cycles BOX 1 px) the ratio is 0.9988, p 0.798.
    """
    comparison = caustics_run["comparison"]
    assert not comparison.rejected["metal"], f"C metal: {caustics_run['report']}"


@pytest.mark.slow
def test_configuration_c_glass_key(caustics_run: dict) -> None:
    """C, the glass sphere with caustics off: bounce = cycles not rejected on the matched footprint.

    Was a strict xfail on the default footprint (ratio of means 1.5034, p 0.0034); on the matched
    footprint (Painterly jitter 0.5/F, Cycles BOX 1 px) the ratio is 0.9766, p 0.813.
    """
    comparison = caustics_run["comparison"]
    assert not comparison.rejected["glass"], f"C glass: {caustics_run['report']}"


@pytest.mark.slow
def test_configuration_c_power_check(caustics_run: dict) -> None:
    """C, power: with the toggles on, Painterly differs from Cycles with them off on some key."""
    power = caustics_run["power"]
    assert any(power.rejected.values()), (
        f"C: the power check sees no difference: {caustics_run['report']}"
    )
