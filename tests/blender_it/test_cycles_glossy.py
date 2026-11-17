# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the Cycles-sampled glossy lobes in ``bounce = cycles`` (V1X-GLOSSY).

The scene is a furnace of eight spheres under a uniform white world of strength 1, one sphere per
material, in a 4 by 2 grid that an orthographic camera sees whole. Each sphere is white, so a
perfectly energy-conserving closure gives 1 on its own sphere. The materials:

- Glossy BSDF GGX at roughness 0.1, 0.3 and 0.7; multiscatter GGX at 0.7; Beckmann at 0.3;
  Ashikhmin-Shirley at 0.3;
- Principled BSDF metallic 1 at roughness 0.5, and Principled dielectric (metallic 0) at 0.5.

Every render has max depth 2 (Painterly) and one bounce (Cycles' Max Bounces 1): one reflection,
then the world. The spheres are five units apart, so a reflection that hits a neighbour ends there
in both renderers, which keeps the two paths comparable.

The decision compares, per material, the ensemble of per-seed means of the sphere's eroded mask
(the mean of the RGB channels over the mask; one key per sphere) between

- Painterly with ``bounce = cycles`` (8 seeds, 256 passes),
- Painterly with ``bounce = smallpaint`` (8 seeds, 256 passes), and
- Cycles (8 seeds, 512 samples, Clamp 0, default filter width 1.5 Gaussian),

by ``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01, Holm-corrected over the eight
keys. The test asserts that no key is rejected for ``bounce = cycles``, and that ``bounce =
smallpaint`` is rejected on at least one key (the test then shows the scene detects the tinted
mirror of the old specular lobe).

The report (not asserted, D9): the lag-profile S(l) of the GGX roughness 0.3 sphere in ``bounce =
cycles`` against an iid control, from 16 renders at 64 passes, split into two groups of 8.

The scene, the samples and the settings are fixed here; the resolution is a scene parameter, not a
tuned value. The mask of each sphere is the Cycles render of an emission-only copy of the grid,
eroded by three iterations of the 4-neighbour cross (experiment 015's erosion, as in
test_cycles_select.py).

The test is slow, so it is marked ``slow``. It skips as the other Blender tests do (``BLENDER``
unset, or no zip from ``make extension``). Run it alone with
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

# The family-wise level of the decision (alpha = 0.01, as the other statistical tests).
ALPHA = 0.01
# Renders per ensemble, on each side: seeds 1 to 8.
ENSEMBLE_SIZE = 8
# Scene parameter: the square render size. Not tuned.
RESOLUTION = 200
# Painterly's and Cycles' sample counts (the card's 256 passes and 512 samples).
PAINTERLY_PASSES = 256
CYCLES_SAMPLES = 512
PAINTERLY_THREADS = 8
PAINTERLY_CHAIN = "row"
# The furnace's depth: Painterly's max depth 2 matches Cycles' one bounce (module docstring).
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
# The lag profile (D9, report only): 16 renders at 64 passes, in two groups of 8, lags 1 to 16.
LAG_RENDERS = 16
LAG_PASSES = 64
LAG_LAGS = (1, 2, 4, 8, 16)
# The grid of spheres: the orthographic view width in Blender units, and the spacing.
GRID_VIEW = 20.0
GRID_SPACING = 5.0
GRID_COLUMNS = 4
GRID_ROWS = 2

# (key, Blender material kind, parameters). Each sphere is one key.
MATERIALS = (
    ("ggx.r0.1", "glossy", {"distribution": "ggx", "roughness": 0.1}),
    ("ggx.r0.3", "glossy", {"distribution": "ggx", "roughness": 0.3}),
    ("ggx.r0.7", "glossy", {"distribution": "ggx", "roughness": 0.7}),
    ("multi_ggx.r0.7", "glossy", {"distribution": "multi_ggx", "roughness": 0.7}),
    ("beckmann.r0.3", "glossy", {"distribution": "beckmann", "roughness": 0.3}),
    ("ashikhmin.r0.3", "glossy", {"distribution": "ashikhmin_shirley", "roughness": 0.3}),
    ("principled.metal.r0.5", "principled", {"metallic": 1.0, "roughness": 0.5}),
    ("principled.dielectric.r0.5", "principled", {"metallic": 0.0, "roughness": 0.5}),
)

# The embedded Blender script that builds the grid: furnace.blend (lit by a white world) and
# labels.blend (the emission-only mask copy). Materials are as MATERIALS lists them.
GRID_SCRIPT = '''\
"""Build the grid of furnace spheres: furnace.blend (white world) and labels.blend (mask)."""

import sys
from pathlib import Path

import bmesh
import bpy

out_dir = Path(sys.argv[sys.argv.index("--") + 1])
resolution = int(sys.argv[sys.argv.index("--") + 2])
materials = eval(sys.argv[sys.argv.index("--") + 3])
grid_view = float(sys.argv[sys.argv.index("--") + 4])
spacing = float(sys.argv[sys.argv.index("--") + 5])
columns = int(sys.argv[sys.argv.index("--") + 6])
out_dir.mkdir(parents=True, exist_ok=True)

SPHERE_RADIUS = 1.0
CAMERA_DISTANCE = 10.0
WHITE = (1.0, 1.0, 1.0, 1.0)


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


def principled_material(name, metallic, roughness):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = WHITE
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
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


def add_grid(scene, make_material):
    for index, (name, kind, params) in enumerate(materials):
        col = index % columns
        row = index // columns
        x = (col - (columns - 1) / 2.0) * spacing
        z = ((len(materials) // columns) - 1) / 2.0 * spacing - row * spacing
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=SPHERE_RADIUS)
        mesh = bpy.data.meshes.new(f"sphere-{name}")
        bm.to_mesh(mesh)
        bm.free()
        for poly in mesh.polygons:
            poly.use_smooth = True
        mesh.materials.append(make_material(name, kind, params))
        obj = bpy.data.objects.new(f"sphere-{name}", mesh)
        obj.location = (x, 0.0, z)
        scene.collection.objects.link(obj)


def sphere_material(name, kind, params):
    if kind == "glossy":
        return glossy_material(name, params["distribution"], params["roughness"])
    return principled_material(name, params["metallic"], params["roughness"])


scene = empty_scene()
world = bpy.data.worlds.new("furnace")
world.use_nodes = True
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = WHITE
background.inputs["Strength"].default_value = 1.0
scene.world = world
add_camera(scene)
add_grid(scene, sphere_material)
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "furnace.blend"), check_existing=False)

scene = empty_scene()
scene.world = None
add_camera(scene)
add_grid(scene, lambda name, kind, params: emission_material(name))
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "labels.blend"), check_existing=False)
print("make_grid: wrote", out_dir / "furnace.blend", out_dir / "labels.blend", flush=True)
'''


def _grid_masks(labels_dir: Path) -> dict[str, np.ndarray]:
    """The eroded mask of every sphere: its cell of the emission-only render, cut at one half.

    The grid's cells are equal rectangles: ``GRID_COLUMNS`` columns, and ``len(MATERIALS) //
    GRID_COLUMNS`` rows. Each cell holds exactly one sphere, so the cell is the sphere's region.
    """
    lit = np.load(labels_dir / f"seed-{MASK_SEED:02d}.npy")[..., 0] > 0.5
    height, width = lit.shape
    rows = len(MATERIALS) // GRID_COLUMNS
    masks: dict[str, np.ndarray] = {}
    for index, (key, _kind, _params) in enumerate(MATERIALS):
        col = index % GRID_COLUMNS
        row = index // GRID_COLUMNS
        cell = np.zeros_like(lit)
        r0, r1 = row * height // rows, (row + 1) * height // rows
        c0, c1 = col * width // GRID_COLUMNS, (col + 1) * width // GRID_COLUMNS
        cell[r0:r1, c0:c1] = True
        mask = lit & cell
        for _ in range(MASK_ERODE_ITERATIONS):
            mask = select._erode(mask)
        if not mask.any():
            raise AssertionError(f"the eroded mask of {key} is empty")
        masks[key] = mask
    return masks


def _keys_of(directory: Path, masks: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """The keys of every render in ``directory``: the mean of the RGB channels over each mask."""
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = np.load(path)[..., :3].astype(np.float64)
        keys.append({key: float(np.mean(rgb[mask])) for key, mask in masks.items()})
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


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


@pytest.mark.slow
def test_cycles_glossy_matches_cycles_on_a_furnace_grid(tmp_path: Path) -> None:
    """``bounce = cycles`` with Cycles-sampled glossy lobes matches Cycles on every glossy material.

    Asserts that no key is rejected for ``bounce = cycles``, and that ``bounce = smallpaint`` is
    rejected on at least one key. Prints the runtimes and every key's ratio of means.
    """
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
    select._run(
        base
        + [
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "-e",
            str(zip_path),
        ],
        env,
        "extension install-file",
    )

    scene_script = tmp_path / "make_grid.py"
    scene_script.write_text(GRID_SCRIPT, encoding="utf-8")
    scenes = tmp_path / "scenes"
    select._run(
        base
        + [
            "--python",
            str(scene_script),
            "--",
            str(scenes),
            str(RESOLUTION),
            repr(tuple((name, kind, params) for name, kind, params in MATERIALS)),
            str(GRID_VIEW),
            str(GRID_SPACING),
            str(GRID_COLUMNS),
        ],
        env,
        "make_grid.py",
    )
    furnace_blend = scenes / "furnace.blend"
    labels_blend = scenes / "labels.blend"

    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(select.CYCLES_RENDER_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")

    labels_dir = tmp_path / "labels"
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
    masks = _grid_masks(labels_dir)

    cycles_dir = tmp_path / "cycles"
    started = time.perf_counter()
    select._run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(furnace_blend),
            "--out-dir",
            str(cycles_dir),
            "--seeds",
            select._seeds(ENSEMBLE_SIZE),
            "--samples",
            str(CYCLES_SAMPLES),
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
        "Cycles renders",
    )
    cycles_seconds = time.perf_counter() - started
    cycles_keys = _keys_of(cycles_dir, masks)

    started = time.perf_counter()
    cycles_side = tmp_path / "painterly-cycles"
    _render_painterly(
        base,
        env,
        painterly_script,
        furnace_blend,
        cycles_side,
        select._seeds(ENSEMBLE_SIZE),
        PAINTERLY_PASSES,
        "cycles",
        "Painterly renders (bounce = cycles)",
    )
    painterly_seconds = time.perf_counter() - started
    painterly_keys = _keys_of(cycles_side, masks)

    smallpaint_side = tmp_path / "painterly-smallpaint"
    _render_painterly(
        base,
        env,
        painterly_script,
        furnace_blend,
        smallpaint_side,
        select._seeds(ENSEMBLE_SIZE),
        PAINTERLY_PASSES,
        "smallpaint",
        "Painterly renders (bounce = smallpaint)",
    )
    smallpaint_keys = _keys_of(smallpaint_side, masks)

    keys = [key for key, _kind, _params in MATERIALS]
    comparison = ensemble.compare_ensembles(painterly_keys, cycles_keys, keys, alpha=ALPHA)
    smallpaint_comparison = ensemble.compare_ensembles(
        smallpaint_keys, cycles_keys, keys, alpha=ALPHA
    )

    ratios = {}
    for key in keys:
        p_mean = float(np.mean([k[key] for k in painterly_keys]))
        c_mean = float(np.mean([k[key] for k in cycles_keys]))
        ratios[key] = p_mean / c_mean
    report = {
        "resolution": RESOLUTION,
        "cycles_seconds": round(cycles_seconds, 1),
        "painterly_seconds": round(painterly_seconds, 1),
        "min_attainable_p": comparison.min_attainable_p,
        "bounce_cycles": {
            "rejected": comparison.rejected,
            "pvalues": comparison.pvalues,
            "ratio_of_means": ratios,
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
def test_cycles_glossy_lag_profile_report(tmp_path: Path) -> None:
    """Report only (D9, no assertion): the lag profile of the GGX roughness 0.3 sphere.

    S(l) is the noise-corrected lag-l autocorrelation (metrics.noise_corrected_lag) of two group
    means of 8 renders each at 64 passes, ``bounce = cycles``, and of an iid control with the same
    mask and shape. The test prints both profiles.
    """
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
    select._run(
        base
        + ["--command", "extension", "install-file", "-r", "user_default", "-e", str(zip_path)],
        env,
        "extension install-file",
    )
    scene_script = tmp_path / "make_grid.py"
    scene_script.write_text(GRID_SCRIPT, encoding="utf-8")
    scenes = tmp_path / "scenes"
    select._run(
        base
        + [
            "--python",
            str(scene_script),
            "--",
            str(scenes),
            str(RESOLUTION),
            repr(tuple((name, kind, params) for name, kind, params in MATERIALS)),
            str(GRID_VIEW),
            str(GRID_SPACING),
            str(GRID_COLUMNS),
        ],
        env,
        "make_grid.py",
    )
    furnace_blend = scenes / "furnace.blend"
    labels_blend = scenes / "labels.blend"
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(select.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(select.CYCLES_RENDER_SCRIPT, encoding="utf-8")

    labels_dir = tmp_path / "labels"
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
    mask = _grid_masks(labels_dir)["ggx.r0.3"]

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
    images = [
        np.load(path)[..., :3].astype(np.float64) for path in sorted(renders.glob("seed-*.npy"))
    ]
    assert len(images) == LAG_RENDERS, f"{len(images)} renders, not {LAG_RENDERS}"
    group_a = np.mean(images[: LAG_RENDERS // 2], axis=0)
    group_b = np.mean(images[LAG_RENDERS // 2 :], axis=0)
    rng = np.random.default_rng(0)
    control_a = rng.standard_normal(group_a.shape)
    control_b = rng.standard_normal(group_b.shape)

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

    report = {
        "renders": LAG_RENDERS,
        "passes": LAG_PASSES,
        "S_cycles": profile(group_a, group_b),
        "S_iid_control": profile(control_a, control_b),
    }
    print("test_cycles_glossy lag profile:", json.dumps(report, indent=2, sort_keys=True))
