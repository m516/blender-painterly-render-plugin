# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the Cycles-sampled glossy lobes in ``bounce = cycles`` (V1X-GLOSSY).

The scene of each material is a single furnace sphere under a uniform white world of strength 1,
seen whole by an orthographic camera (its own scene, furnace-<key>.blend). The sphere is white, so a
perfectly energy-conserving closure gives 1 on its own sphere. The nine materials:

- Glossy BSDF GGX at roughness 0.1, 0.3 and 0.7; multiscatter GGX at 0.7; Beckmann at 0.3;
  Ashikhmin-Shirley at 0.3;
- Principled BSDF metallic 1 at roughness 0.5, and Principled dielectric (metallic 0) at 0.5;
- Principled BSDF metallic 0 at roughness 0.3 with Specular Tint black (f0 = 0, so the specular lobe
  reflects nothing under its tint; its Cycles selection weight is positive, V1X-GLOSSY-FIXES).

Why one sphere per scene: an earlier version put the eight spheres in a 4 by 2 grid, five units
apart.
Painterly ends a reflection that hits a neighbour with that sphere's emission (0), while Cycles lets
the neighbour's vertex be lit by the world (shade_surface.h:319-325), so the neighbours' solid angle
biased the comparison. That grid, run unchanged at Painterly's max depth 2 (Cycles' Max Bounces 1,
SPEC §6 S6-1c), rejected five of its eight keys for bounce = cycles (p = 1.55e-4 each at 8 seeds;
ratios of means 1.0006, 1.0008, 1.0025, 1.0012 and 1.0016).

The decision compares, per material, the ensemble of per-seed means of the sphere's eroded mask
(the mean of the RGB channels over the mask) between

- Painterly with ``bounce = cycles`` (16 seeds, 256 passes),
- Painterly with ``bounce = smallpaint`` (16 seeds, 256 passes), and
- Cycles (16 seeds, 512 samples, Clamp 0, default filter width 1.5 Gaussian, Max Bounces 1),

by ``painterly_analysis.ensemble.decide`` at alpha 0.01 (a sign-flip test of each side's values
about the Cycles ensemble mean, Holm-corrected; the validity condition is stated in
``ensemble.decide`` and measured in test_cycles_select.py). For ``bounce = cycles`` the Holm family
is the eight keys other than beckmann.r0.3, and the test asserts that none of them is rejected.
``bounce = smallpaint`` is decided over all nine keys and must be rejected on at least one (so the
scene detects the tinted mirror of the old specular lobe).

beckmann.r0.3 in ``bounce = cycles`` is a recorded gap (E), not a tolerance: it has its own test,
marked strict xfail with the numbers in its reason, so it fails loudly once the gap closes.

The report (not asserted, D9): the lag profile S(l) of the GGX roughness 0.3 sphere in ``bounce =
cycles`` against Cycles' own renders of the same scene (the control: Cycles is the null, D9), from
16 renders at 64 passes and 16 renders at 64 samples, split into two groups of 8 each.

The scene, the samples and the settings are fixed here; the resolution is a scene parameter, not a
tuned value. The mask of each sphere is the Cycles render of an emission-only copy of its scene,
eroded by three iterations of the 4-neighbour cross (experiment 015's erosion, as in
test_cycles_select.py).

The tests are slow, so they are marked ``slow``. They skip as the other Blender tests do
(``BLENDER`` unset, or no zip from ``make extension``). Run them alone with
``pytest -m slow tests/blender_it/test_cycles_glossy.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble, metrics

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_select_module() -> ModuleType:
    """test_cycles_select.py by file path (pytest imports test modules with importlib mode)."""
    path = Path(__file__).with_name("test_cycles_select.py")
    spec = importlib.util.spec_from_file_location("test_cycles_select", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


select = _load_select_module()

# The Cycles side renders with Filter Glossy off (see test_cycles_select.py).
GLOSSY_CYCLES_SCRIPT = select.CYCLES_RENDER_SCRIPT_NO_FILTER_GLOSSY

# The family-wise level of the decision (alpha = 0.01, as the other statistical tests).
ALPHA = 0.01
# Renders per ensemble, on each side: seeds 1 to 16 (see test_cycles_select.py).
ENSEMBLE_SIZE = 16
# Scene parameter: the square render size. Not tuned.
RESOLUTION = 200
# Painterly's and Cycles' sample counts (the card's 256 passes and 512 samples).
PAINTERLY_PASSES = 256
CYCLES_SAMPLES = 512
PAINTERLY_THREADS = 8
PAINTERLY_CHAIN = "row"
# The furnace's depth: Painterly's max depth D is Cycles' max_bounce D - 1 (SPEC §6, S6-1c), so
# Cycles' Max Bounces 1 is Painterly's max depth 2.
PAINTERLY_MAX_DEPTH = 2
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
CYCLES_FILTER_WIDTH = 1.5
CYCLES_FILTER_TYPE = "GAUSSIAN"
CYCLES_MAX_BOUNCES = 1
CYCLES_CLAMP = 0.0
MASK_SAMPLES = 1
MASK_FILTER_WIDTH = 0.01
MASK_MAX_BOUNCES = 0
MASK_SEED = 1
MASK_ERODE_ITERATIONS = 3
# The sphere's view: an orthographic camera whose width is GRID_VIEW Blender units, so the unit
# sphere of radius 1 covers half the frame (100 px at RESOLUTION 200). Not tuned.
GRID_VIEW = 4.0
# The lag profile (D9, report only): 16 renders at 64 passes and 16 Cycles renders at 64 samples,
# in two groups of 8, lags 1 to 16.
LAG_RENDERS = 16
LAG_PASSES = 64
LAG_CYCLES_SAMPLES = 64
LAG_LAGS = (1, 2, 4, 8, 16)
LAG_KEY = "ggx.r0.3"

# (key, Blender material kind, parameters). Each material is one scene and one key.
MATERIALS = (
    ("ggx.r0.1", "glossy", {"distribution": "ggx", "roughness": 0.1}),
    ("ggx.r0.3", "glossy", {"distribution": "ggx", "roughness": 0.3}),
    ("ggx.r0.7", "glossy", {"distribution": "ggx", "roughness": 0.7}),
    ("multi_ggx.r0.7", "glossy", {"distribution": "multi_ggx", "roughness": 0.7}),
    ("beckmann.r0.3", "glossy", {"distribution": "beckmann", "roughness": 0.3}),
    ("ashikhmin.r0.3", "glossy", {"distribution": "ashikhmin_shirley", "roughness": 0.3}),
    ("principled.metal.r0.5", "principled", {"metallic": 1.0, "roughness": 0.5}),
    ("principled.dielectric.r0.5", "principled", {"metallic": 0.0, "roughness": 0.5}),
    (
        "principled.tint0.r0.3",
        "principled",
        {"metallic": 0.0, "roughness": 0.3, "specular_tint": 0.0},
    ),
)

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


def glossy_material(name, distribution, roughness):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    glossy = nodes.new("ShaderNodeBsdfGlossy")
    glossy.distribution = distribution.upper()
    glossy.inputs["Color"].default_value = WHITE
    glossy.inputs["Roughness"].default_value = roughness
    links.new(glossy.outputs["BSDF"], out.inputs["Surface"])
    return mat


def principled_material(name, metallic, roughness, specular_tint):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = WHITE
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if specular_tint is not None:
        tint = (specular_tint, specular_tint, specular_tint, 1.0)
        bsdf.inputs["Specular Tint"].default_value = tint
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
    if kind == "glossy":
        return glossy_material(name, params["distribution"], params["roughness"])
    return principled_material(
        name, params["metallic"], params["roughness"], params.get("specular_tint")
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


def _sphere_mask(labels_dir: Path) -> np.ndarray:
    """The eroded mask of the sphere: the lit region of its emission-only render, eroded.

    The emission copy has no world, so the lit region is the sphere alone (the whole frame).
    """
    lit = np.load(labels_dir / f"seed-{MASK_SEED:02d}.npy")[..., 0] > 0.5
    mask = lit
    for _ in range(MASK_ERODE_ITERATIONS):
        mask = select._erode(mask)
    if not mask.any():
        raise AssertionError("the eroded sphere mask is empty")
    return mask


def _keys_of(directory: Path, key: str, mask: np.ndarray) -> list[dict[str, float]]:
    """One key per render in ``directory``: the mean of the RGB channels over the mask."""
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = np.load(path)[..., :3].astype(np.float64)
        keys.append({key: float(np.mean(rgb[mask]))})
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _merge(per_key: list[list[dict[str, float]]]) -> list[dict[str, float]]:
    """Join the per-key ensembles seed by seed: seed i of every key in one dict."""
    merged: list[dict[str, float]] = [{} for _ in range(ENSEMBLE_SIZE)]
    for ensemble_of_key in per_key:
        for i, run in enumerate(ensemble_of_key):
            merged[i].update(run)
    return merged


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


def _install(base, env, zip_path: Path) -> None:
    """Install the extension into the test's own Blender profile."""
    select._run(
        base
        + ["--command", "extension", "install-file", "-r", "user_default", "-e", str(zip_path)],
        env,
        "extension install-file",
    )


def _blender_env(tmp_path: Path):
    """The Blender command prefix and environment: one isolated user profile per test."""
    blender = select._require_blender()
    zip_path = select._require_zip()
    env = dict(os.environ)
    user_resources = tmp_path / "blender-user"
    user_resources.mkdir()
    env["BLENDER_USER_RESOURCES"] = str(user_resources)
    base = [
        str(blender),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
    ]
    return base, env, zip_path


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
    return _sphere_mask(labels_dir)


GAP_KEY = "beckmann.r0.3"
ALL_KEYS = [material[0] for material in MATERIALS]
# The Holm family of the bounce = cycles decision: every key but the recorded gap E.
HOLM_KEYS = [key for key in ALL_KEYS if key != GAP_KEY]
GAP_REASON = (
    "Recorded gap E, not a tolerance: beckmann.r0.3 in bounce = cycles is Painterly/Cycles "
    "1.0000211 with Cycles' Filter Glossy at its default 1.0 (recorded), and 1.0000211455 "
    "with it off (blur_glossy = 0, this file's Cycles side; sign-flip p 3.05e-5 at n = 16, "
    "the minimum attainable). Filter Glossy does not explain it. Cycles' own Beckmann "
    "sampler/eval mismatch, measured offline (+2.35e-5 at 60 degrees, +5.76e-5 at 65, about "
    "+6e-6 averaged over the eroded disc), explains about a third. World sampling None vs "
    "Automatic is bit-identical in this scene. Cause open (task beckmanngap). Strict xfail: "
    "this test fails loudly when the gap closes."
)


@pytest.fixture(scope="module")
def furnace_run(tmp_path_factory) -> dict:
    """Render every furnace sphere once; the Holm-family test and the Beckmann gap test share it.

    Returns the per-seed ensembles of the three sides (Cycles, Painterly with bounce = cycles,
    Painterly with bounce = smallpaint), each a list of 16 dicts keyed by material key, and the
    timings and ratios of means and variance ratios of the bounce = cycles side.
    """
    tmp_path = tmp_path_factory.mktemp("glossy")
    base, env, zip_path = _blender_env(tmp_path)
    _install(base, env, zip_path)

    scene_script = tmp_path / "make_sphere.py"
    scene_script.write_text(SPHERE_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(GLOSSY_CYCLES_SCRIPT, encoding="utf-8")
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
        cycles_per_key.append(_keys_of(cycles_dir, key, mask))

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
        painterly_per_key.append(_keys_of(cycles_side, key, mask))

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
        smallpaint_per_key.append(_keys_of(smallpaint_side, key, mask))

    cycles_keys = _merge(cycles_per_key)
    painterly_keys = _merge(painterly_per_key)
    smallpaint_keys = _merge(smallpaint_per_key)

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
def test_cycles_glossy_matches_cycles_on_furnace_spheres(furnace_run: dict) -> None:
    """``bounce = cycles`` matches Cycles on the eight Holm-family keys (all but beckmann.r0.3).

    The decision is ``ensemble.decide`` at alpha 0.01, Holm-corrected over these eight keys. It
    asserts that none of them is rejected for ``bounce = cycles``, and that ``bounce = smallpaint``
    is rejected on at least one of the nine keys (unchanged: it detects the tinted mirror of the old
    specular lobe). beckmann.r0.3 is decided in test_cycles_glossy_beckmann_gap. Prints the runtimes
    and every key's ratio of means and p-values.
    """
    comparison = ensemble.decide(
        furnace_run["painterly"], furnace_run["cycles"], HOLM_KEYS, alpha=ALPHA
    )
    smallpaint_comparison = ensemble.decide(
        furnace_run["smallpaint"], furnace_run["cycles"], ALL_KEYS, alpha=ALPHA
    )
    report = {
        "resolution": RESOLUTION,
        "renders_per_side": ENSEMBLE_SIZE,
        "seconds": {name: round(value, 1) for name, value in furnace_run["seconds"].items()},
        "holm_family": HOLM_KEYS,
        "min_attainable_p": comparison.min_attainable_p,
        "bounce_cycles": {
            "rejected": comparison.rejected,
            "pvalues": comparison.pvalues,
            "ratio_of_means": {key: furnace_run["ratios"][key] for key in ALL_KEYS},
            "variance_ratio_painterly_over_cycles": {
                key: furnace_run["variance_ratios"][key] for key in ALL_KEYS
            },
        },
        "bounce_smallpaint": {
            "rejected": smallpaint_comparison.rejected,
            "pvalues": smallpaint_comparison.pvalues,
        },
    }
    print("test_cycles_glossy:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in comparison.rejected.items() if hit]
    assert not rejected, f"bounce = cycles differs from Cycles on {rejected}: {report}"
    assert any(smallpaint_comparison.rejected.values()), (
        "bounce = smallpaint is not rejected on any key, so the scene does not detect the tinted "
        f"mirror: {report}"
    )


@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason=GAP_REASON)
def test_cycles_glossy_beckmann_gap(furnace_run: dict) -> None:
    """beckmann.r0.3 in ``bounce = cycles`` against Cycles: the recorded gap E (strict xfail).

    The same decision rule as the Holm family, on this one key (alpha 0.01, n = 16 seeds). It is
    expected to reject: the gap is recorded, not tolerated. When the gap closes, this test passes,
    the strict xfail turns that into a failure, and the marker must then be removed.
    """
    comparison = ensemble.decide(
        furnace_run["painterly"], furnace_run["cycles"], [GAP_KEY], alpha=ALPHA
    )
    print(
        "test_cycles_glossy beckmann gap:",
        json.dumps(
            {
                "ratio_of_means": furnace_run["ratios"][GAP_KEY],
                "pvalue": comparison.pvalues[GAP_KEY],
                "rejected": comparison.rejected[GAP_KEY],
            },
            sort_keys=True,
        ),
    )
    assert not comparison.rejected[GAP_KEY], (
        f"{GAP_KEY} differs from Cycles: ratio {furnace_run['ratios'][GAP_KEY]!r}, "
        f"p {comparison.pvalues[GAP_KEY]!r}"
    )


def _pair_counts(mask: np.ndarray, lag: int) -> tuple[int, int]:
    """The number of pixel pairs (p, p + lag) inside the mask, along each axis (rows, columns)."""
    along_columns = int(np.count_nonzero(mask[:, lag:] & mask[:, :-lag]))
    along_rows = int(np.count_nonzero(mask[lag:, :] & mask[:-lag, :]))
    return along_rows, along_columns


@pytest.mark.slow
def test_cycles_glossy_lag_profile_report(tmp_path: Path) -> None:
    """Report only (D9, no assertion): the lag profile of the GGX roughness 0.3 sphere.

    S(l) is the noise-corrected lag-l autocorrelation (metrics.noise_corrected_lag) of two group
    means of 8 renders each, for Painterly with ``bounce = cycles`` (64 passes) and for Cycles' own
    renders of the same scene (64 samples, the null of D9). Both use the same eroded mask, the same
    high-pass of the green channel and the same lags. The test prints both profiles.
    """
    base, env, zip_path = _blender_env(tmp_path)
    _install(base, env, zip_path)

    scene_script = tmp_path / "make_sphere.py"
    scene_script.write_text(SPHERE_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(GLOSSY_CYCLES_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")

    material = next(m for m in MATERIALS if m[0] == LAG_KEY)
    scenes = tmp_path / "scenes"
    furnace_blend, labels_blend = _make_sphere(base, env, scene_script, scenes, material)
    mask = _mask_of(base, env, cycles_script, labels_blend, tmp_path / "labels")
    pairs = {lag: _pair_counts(mask, lag) for lag in LAG_LAGS}
    for lag, (rows, columns) in pairs.items():
        if rows == 0 or columns == 0:
            raise AssertionError(f"lag {lag}: no pixel pairs inside the mask: {(rows, columns)}")

    renders = tmp_path / "lag-renders"
    _render_painterly(
        base,
        env,
        painterly_script,
        furnace_blend,
        renders,
        select._seeds(LAG_RENDERS),
        LAG_PASSES,
        "cycles",
        "lag renders (bounce = cycles)",
    )
    control = tmp_path / "lag-cycles"
    select._run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(furnace_blend),
            "--out-dir",
            str(control),
            "--seeds",
            select._seeds(LAG_RENDERS),
            "--samples",
            str(LAG_CYCLES_SAMPLES),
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
        "lag control renders (Cycles)",
    )

    def groups(directory: Path) -> tuple[np.ndarray, np.ndarray]:
        images = [
            np.load(path)[..., :3].astype(np.float64)
            for path in sorted(directory.glob("seed-*.npy"))
        ]
        assert len(images) == LAG_RENDERS, f"{directory}: {len(images)} renders, not {LAG_RENDERS}"
        half = LAG_RENDERS // 2
        return np.mean(images[:half], axis=0), np.mean(images[half:], axis=0)

    def profile(a: np.ndarray, b: np.ndarray) -> dict[str, float]:
        hp_a = np.asarray(metrics.highpass(a[..., 1]))
        hp_b = np.asarray(metrics.highpass(b[..., 1]))
        out = {}
        for lag in LAG_LAGS:
            value = 0.5 * (
                float(metrics.noise_corrected_lag(hp_a, hp_b, mask, axis=1, lag=lag))
                + float(metrics.noise_corrected_lag(hp_a, hp_b, mask, axis=0, lag=lag))
            )
            out[str(lag)] = value
        return out

    painterly_a, painterly_b = groups(renders)
    cycles_a, cycles_b = groups(control)
    report = {
        "renders": LAG_RENDERS,
        "painterly_passes": LAG_PASSES,
        "cycles_samples": LAG_CYCLES_SAMPLES,
        "pixel_pairs_rows_columns": {str(lag): list(pair) for lag, pair in pairs.items()},
        "S_painterly_cycles_bounce": profile(painterly_a, painterly_b),
        "S_cycles_control": profile(cycles_a, cycles_b),
    }
    print("test_cycles_glossy lag profile:", json.dumps(report, indent=2, sort_keys=True))
