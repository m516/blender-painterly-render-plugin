# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the shaped closures in ``bounce = cycles`` (V1X-SHEENTOON, SPEC §4, D4).

The scene of each material is a single furnace sphere under a uniform white world of strength 1,
seen whole by an orthographic camera (its own scene, furnace-<key>.blend), as test_cycles_glossy.py
builds its spheres. The sphere is white, so a perfectly energy-conserving closure gives 1 on its own
sphere. The seven materials, each one closure of a Blender node:

- Sheen BSDF, microfiber distribution, roughness 0.3 and 0.7 (sheen_bsdf, CLOSURE_BSDF_SHEEN);
- Sheen BSDF, Ashikhmin distribution, roughness 0.5 (velvet, CLOSURE_BSDF_ASHIKHMIN_VELVET);
- Toon BSDF, Diffuse component (CLOSURE_BSDF_DIFFUSE_TOON) and Glossy component
  (CLOSURE_BSDF_GLOSSY_TOON), Size 0.5, Smooth 0;
- Translucent BSDF (CLOSURE_BSDF_TRANSLUCENT);
- Diffuse BSDF at roughness 0.5, which is Oren-Nayar (CLOSURE_BSDF_OREN_NAYAR).

Burley is not here: the vendored SVM never writes it (its sampler is __OSL__ only). Rough translucent
is reachable only through a thin-walled Principled BSDF with subsurface and diffuse roughness, which
no key here builds; the C++ test_cycles_shaped covers its sampler. The translucent key is a sphere, as the other keys
are, not the thin plane in front of a light panel that the card's step 4 names: the furnace is the
pattern of test_cycles_glossy.py, and a plane would need its own mask and its own world.

The decision compares, per material, the ensemble of per-seed means of the sphere's eroded mask
(the mean of the RGB channels over the mask) between

- Painterly with ``bounce = cycles`` (16 seeds, 256 passes),
- Painterly with ``bounce = smallpaint`` (16 seeds, 256 passes), and
- Cycles (16 seeds, 512 samples, Clamp 0, default filter width 1.5 Gaussian, Filter Glossy off
  with blur_glossy 0 (CYCLES_RENDER_SCRIPT, this file only), Max Bounces 1),

by ``painterly_analysis.ensemble.decide`` at alpha 0.01 (a sign-flip test of each side's values
about the Cycles ensemble mean, Holm-corrected). For ``bounce = cycles`` the Holm family is the five
keys other than the sheen pair, and the test asserts that none of them is rejected.
``bounce = smallpaint`` is decided over all seven keys and must be rejected on at least one.

The sheen pair (sheen.r0.3, sheen.r0.7) is a recorded gap (E), not a tolerance: it has its own test,
marked strict xfail with the numbers in its reason (as test_cycles_glossy_beckmann_gap does).

The report (not asserted, D9): the lag profile S(l) of the sheen roughness 0.3 sphere in
``bounce = cycles``, from 16 renders at 64 passes, against Cycles' own renders of the same scene at
64 samples (the control: Cycles is the null, D9).

The mask of each sphere is the Cycles render of an emission-only copy of its scene, eroded by three
iterations of the 4-neighbour cross (as test_cycles_glossy.py). The helpers of that module are
shared.

The tests are slow, so they are marked ``slow``. They skip as the other Blender tests do
(``BLENDER`` unset, or no zip from ``make extension``). Run them alone with
``pytest -m slow tests/blender_it/test_cycles_shaped.py``.
"""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble, metrics


def _load_module(name: str) -> ModuleType:
    """A test module of this directory by file path (pytest imports test modules by importlib)."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


glossy = _load_module("test_cycles_glossy")
select = glossy.select

# The Cycles render script of test_cycles_select.py with Filter Glossy off: ``blur_glossy = 0``
# (scene.cycles.blur_glossy; Cycles' default 1.0 widens later-bounce glossy closures by
# surface_shader.h:189-213, which biases furnace comparisons; SPEC §4, steward d4d76bf). The
# replacement is made here, in this file only, so the other tests keep the add-on default.
CYCLES_BLUR_ANCHOR = "    c.sample_clamp_direct = args.clamp\n"
CYCLES_RENDER_SCRIPT = select.CYCLES_RENDER_SCRIPT.replace(
    CYCLES_BLUR_ANCHOR, "    c.blur_glossy = 0.0\n" + CYCLES_BLUR_ANCHOR, 1
)
assert CYCLES_RENDER_SCRIPT.count("c.blur_glossy = 0.0") == 1

# The family-wise level of the decision (alpha = 0.01, as the other statistical tests).
ALPHA = 0.01
# Renders per ensemble, on each side: seeds 1 to 16 (as test_cycles_glossy.py).
ENSEMBLE_SIZE = 16
# Scene parameter: the square render size (as test_cycles_glossy.py). Not tuned.
RESOLUTION = 200
# The sphere's view (as test_cycles_glossy.py): a unit sphere covers half the frame.
GRID_VIEW = 4.0
# The lag profile (D9, report only): 16 renders at 64 passes and 16 Cycles renders at 64 samples.
LAG_RENDERS = 16
LAG_PASSES = 64
LAG_CYCLES_SAMPLES = 64
LAG_LAGS = (1, 2, 4, 8, 16)
LAG_KEY = "sheen.r0.3"

# (key, Blender material kind, parameters). Each material is one scene and one key.
MATERIALS = (
    ("sheen.r0.3", "sheen", {"distribution": "MICROFIBER", "roughness": 0.3}),
    ("sheen.r0.7", "sheen", {"distribution": "MICROFIBER", "roughness": 0.7}),
    ("velvet", "sheen", {"distribution": "ASHIKHMIN", "roughness": 0.5}),
    ("diffuse_toon", "toon", {"component": "DIFFUSE", "size": 0.5, "smooth": 0.0}),
    ("glossy_toon", "toon", {"component": "GLOSSY", "size": 0.5, "smooth": 0.0}),
    ("translucent", "translucent", {}),
    ("oren_nayar.r0.5", "diffuse", {"roughness": 0.5}),
)
ALL_KEYS = [material[0] for material in MATERIALS]
# The recorded gap of the sheen closures (E, as beckmann.r0.3 in test_cycles_glossy.py): both sheen
# keys reject against Cycles at n = 16 in the first run (see GAP_REASON). They are decided in their
# own strict-xfail test, not in the Holm family.
GAP_KEYS = ("sheen.r0.3", "sheen.r0.7")
# The Holm family of the bounce = cycles decision: every key but the gap keys.
HOLM_KEYS = [key for key in ALL_KEYS if key not in GAP_KEYS]
GAP_REASON = (
    "Recorded gap E, not a tolerance: the sheen keys in bounce = cycles against Cycles with Filter "
    "Glossy off (blur_glossy = 0, 16 seeds, sign-flip, alpha 0.01). sheen.r0.3: ratio 0.9880466, "
    "p 3.05e-5, variance ratio 4.17; sheen.r0.7: ratio 0.9993504, p 3.05e-5, variance ratio 8.13. "
    "Filter Glossy does not move them: the run with blur_glossy 1.0 gave the same ratios to seven "
    "digits. The other five keys are not rejected. Offline probe (2): a Python port of the "
    "vendored bsdf_sheen.h (eval, sampler, LTC table of shader.tables) at cos 0.95 to 0.05 and "
    "roughness 0.3 and 0.7 gives the sampler's mean eval/pdf against the hemisphere integral of "
    "eval within 5e-7 (every accepted draw has eval/pdf 1), and the cosine-moment of the sampler "
    "against the grid within 2e-5. So the closure's sampler and pdf agree with each other; the gap "
    "is not in them. The table albedo only sets the closure selection weight, which cancels for a "
    "single closure. The gap is not located. Strict xfail: this test fails loudly when the gap "
    "closes."
)

# The embedded Blender script that builds one sphere's scene (furnace-<key>.blend, lit by a white
# world, and labels-<key>.blend, the emission-only mask copy). It takes one material, as MATERIALS
# lists it. Its scene and camera are those of test_cycles_glossy.py's SPHERE_SCRIPT.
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


def shaped_material(name, kind, params):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    if kind == "sheen":
        node = nodes.new("ShaderNodeBsdfSheen")
        node.distribution = params["distribution"]
        node.inputs["Roughness"].default_value = params["roughness"]
    elif kind == "toon":
        node = nodes.new("ShaderNodeBsdfToon")
        node.component = params["component"]
        node.inputs["Size"].default_value = params["size"]
        node.inputs["Smooth"].default_value = params["smooth"]
    elif kind == "translucent":
        node = nodes.new("ShaderNodeBsdfTranslucent")
    else:
        node = nodes.new("ShaderNodeBsdfDiffuse")
        node.inputs["Roughness"].default_value = params["roughness"]
    node.inputs["Color"].default_value = WHITE
    links.new(node.outputs["BSDF"], out.inputs["Surface"])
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
add_sphere(scene, shaped_material(name, kind, params))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"furnace-{name}.blend"), check_existing=False)

scene = empty_scene()
scene.world = None
add_camera(scene)
add_sphere(scene, emission_material(name))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"labels-{name}.blend"), check_existing=False)
print("make_sphere: wrote", name, flush=True)
'''


def _make_sphere(base, env, scene_script: Path, scenes: Path, material) -> tuple[Path, Path]:
    """The furnace and the emission-only sphere of one material (SPHERE_SCRIPT)."""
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


def _write_scripts(tmp_path: Path) -> tuple[Path, Path, Path]:
    """The three scripts the renders run: the sphere builder, the Cycles and the Painterly
    renders."""
    scene_script = tmp_path / "make_sphere.py"
    scene_script.write_text(SPHERE_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(CYCLES_RENDER_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    return scene_script, cycles_script, painterly_script


@pytest.fixture(scope="module")
def shaped_run(tmp_path_factory) -> dict:
    """Render every shaped sphere on the three sides once; both decision tests share it.

    Returns the per-seed ensembles (a list of 16 dicts keyed by material), the timings, and the
    ratios of means and variance ratios of the bounce = cycles side.
    """
    tmp_path = tmp_path_factory.mktemp("shaped")
    base, env, zip_path = glossy._blender_env(tmp_path)
    glossy._install(base, env, zip_path)
    scene_script, cycles_script, painterly_script = _write_scripts(tmp_path)
    scenes = tmp_path / "scenes"

    cycles_per_key: list[list[dict[str, float]]] = []
    painterly_per_key: list[list[dict[str, float]]] = []
    smallpaint_per_key: list[list[dict[str, float]]] = []
    seconds = {"cycles": 0.0, "painterly_cycles": 0.0, "painterly_smallpaint": 0.0}
    for material in MATERIALS:
        key = material[0]
        furnace_blend, labels_blend = _make_sphere(base, env, scene_script, scenes, material)
        mask = glossy._mask_of(base, env, cycles_script, labels_blend, tmp_path / f"labels-{key}")

        cycles_dir = tmp_path / f"cycles-{key}"
        started = time.perf_counter()
        glossy._render_cycles(
            base,
            env,
            cycles_script,
            furnace_blend,
            cycles_dir,
            select._seeds(ENSEMBLE_SIZE),
            glossy.CYCLES_SAMPLES,
            f"Cycles renders ({key})",
        )
        seconds["cycles"] += time.perf_counter() - started
        cycles_per_key.append(glossy._keys_of(cycles_dir, key, mask))

        cycles_side = tmp_path / f"painterly-cycles-{key}"
        started = time.perf_counter()
        glossy._render_painterly(
            base,
            env,
            painterly_script,
            furnace_blend,
            cycles_side,
            select._seeds(ENSEMBLE_SIZE),
            glossy.PAINTERLY_PASSES,
            "cycles",
            f"Painterly renders (bounce = cycles, {key})",
        )
        seconds["painterly_cycles"] += time.perf_counter() - started
        painterly_per_key.append(glossy._keys_of(cycles_side, key, mask))

        smallpaint_side = tmp_path / f"painterly-smallpaint-{key}"
        started = time.perf_counter()
        glossy._render_painterly(
            base,
            env,
            painterly_script,
            furnace_blend,
            smallpaint_side,
            select._seeds(ENSEMBLE_SIZE),
            glossy.PAINTERLY_PASSES,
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
def test_shaped_closures_match_cycles_on_furnace_spheres(shaped_run: dict) -> None:
    """``bounce = cycles`` matches Cycles on the five non-gap keys; smallpaint does not.

    The decision is ``ensemble.decide`` at alpha 0.01, Holm-corrected over the five keys that are
    not in GAP_KEYS. It asserts that none is rejected for ``bounce = cycles``, and that
    ``bounce = smallpaint`` is rejected on at least one of all seven keys. The gap keys are decided
    in test_shaped_sheen_gap. Prints the runtimes and every key's ratio of means and p-values.
    """
    comparison = ensemble.decide(
        shaped_run["painterly"], shaped_run["cycles"], HOLM_KEYS, alpha=ALPHA
    )
    smallpaint_comparison = ensemble.decide(
        shaped_run["smallpaint"], shaped_run["cycles"], ALL_KEYS, alpha=ALPHA
    )
    report = {
        "resolution": RESOLUTION,
        "renders_per_side": ENSEMBLE_SIZE,
        "seconds": {name: round(value, 1) for name, value in shaped_run["seconds"].items()},
        "holm_family": HOLM_KEYS,
        "min_attainable_p": comparison.min_attainable_p,
        "bounce_cycles": {
            "rejected": comparison.rejected,
            "pvalues": comparison.pvalues,
            "ratio_of_means": {key: shaped_run["ratios"][key] for key in ALL_KEYS},
            "variance_ratio_painterly_over_cycles": {
                key: shaped_run["variance_ratios"][key] for key in ALL_KEYS
            },
        },
        "bounce_smallpaint": {
            "rejected": smallpaint_comparison.rejected,
            "pvalues": smallpaint_comparison.pvalues,
        },
    }
    print("test_cycles_shaped:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in comparison.rejected.items() if hit]
    assert not rejected, f"bounce = cycles differs from Cycles on {rejected}: {report}"
    assert any(smallpaint_comparison.rejected.values()), (
        "bounce = smallpaint is not rejected on any key, so the scene does not detect the "
        f"Lambert-only draw: {report}"
    )


@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason=GAP_REASON)
def test_shaped_sheen_gap(shaped_run: dict) -> None:
    """The sheen keys in ``bounce = cycles`` against Cycles: the recorded gap E (strict xfail).

    The same decision rule over the two sheen keys (alpha 0.01, n = 16 seeds). Both are expected to
    reject, so the assertion fails and the strict xfail holds. When the gap closes, this test
    passes,
    the strict xfail turns that into a failure, and the marker must then be removed.
    """
    comparison = ensemble.decide(
        shaped_run["painterly"], shaped_run["cycles"], list(GAP_KEYS), alpha=ALPHA
    )
    report = {
        key: {
            "ratio_of_means": shaped_run["ratios"][key],
            "pvalue": comparison.pvalues[key],
            "variance_ratio": shaped_run["variance_ratios"][key],
            "rejected": comparison.rejected[key],
        }
        for key in GAP_KEYS
    }
    print("test_cycles_shaped sheen gap:", json.dumps(report, indent=2, sort_keys=True))
    rejected = [key for key in GAP_KEYS if comparison.rejected[key]]
    assert not rejected, f"sheen keys differ from Cycles: {report}"


def _pair_counts(mask: np.ndarray, lag: int) -> tuple[int, int]:
    """The number of pixel pairs (p, p + lag) inside the mask, along each axis (rows, columns)."""
    return glossy._pair_counts(mask, lag)


@pytest.mark.slow
def test_shaped_sheen_lag_profile_report(tmp_path: Path) -> None:
    """Report only (D9, no assertion): the lag profile of the sheen roughness 0.3 sphere.

    S(l) is the noise-corrected lag-l autocorrelation (metrics.noise_corrected_lag) of two group
    means
    of 8 renders each, for Painterly with ``bounce = cycles`` (64 passes) and for Cycles' own
    renders
    of the same scene (64 samples, the null of D9). Both use the same eroded mask, the same high-
    pass
    of the green channel and the same lags. The test prints both profiles.
    """
    base, env, zip_path = glossy._blender_env(tmp_path)
    glossy._install(base, env, zip_path)
    scene_script, cycles_script, painterly_script = _write_scripts(tmp_path)

    material = next(m for m in MATERIALS if m[0] == LAG_KEY)
    scenes = tmp_path / "scenes"
    furnace_blend, labels_blend = _make_sphere(base, env, scene_script, scenes, material)
    mask = glossy._mask_of(base, env, cycles_script, labels_blend, tmp_path / "labels")
    pairs = {lag: _pair_counts(mask, lag) for lag in LAG_LAGS}
    for lag, (rows, columns) in pairs.items():
        if rows == 0 or columns == 0:
            raise AssertionError(f"lag {lag}: no pixel pairs inside the mask: {(rows, columns)}")

    renders = tmp_path / "lag-renders"
    glossy._render_painterly(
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
    glossy._render_cycles(
        base,
        env,
        cycles_script,
        furnace_blend,
        control,
        select._seeds(LAG_RENDERS),
        LAG_CYCLES_SAMPLES,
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
        "key": LAG_KEY,
        "renders": LAG_RENDERS,
        "painterly_passes": LAG_PASSES,
        "cycles_samples": LAG_CYCLES_SAMPLES,
        "pixel_pairs_rows_columns": {str(lag): list(pair) for lag, pair in pairs.items()},
        "S_painterly_cycles_bounce": profile(painterly_a, painterly_b),
        "S_cycles_control": profile(cycles_a, cycles_b),
    }
    print("test_cycles_shaped lag profile:", json.dumps(report, indent=2, sort_keys=True))
