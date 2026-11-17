# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the closure selection in ``bounce = cycles`` (V1X-SELECT, SPEC §6, R5).

The scene is a furnace: a diffuse-and-specular sphere of saturated red base colour (Principled BSDF:
Base Color (1, 0, 0), Metallic 0, Specular IOR Level 0.5) under a uniform white world of strength 1.
Its two lobes (diffuse and specular) have very different luma and channel means, so a selection
rule that uses the wrong weight is biased on this scene.

The decision compares the ensemble of per-seed means of the sphere's eroded mask (one key,
``sphere.mean``: the mean of the RGB channels over the mask) between

- Painterly with ``bounce = cycles`` (16 seeds, 256 passes), and
- Cycles (16 seeds, 512 samples, Clamp 0),

by ``painterly_analysis.ensemble.decide`` at alpha 0.01: a sign-flip test of Painterly's per-seed
values about the Cycles ensemble mean, Holm-corrected over the keys (one key here). The test asserts
that the key is not rejected. The power guard of ``decide`` is checked by the call itself.

Why ``decide`` and not ``compare_ensembles``: the permutation test of ``compare_ensembles`` is
exact only under exchangeability (equal distributions). Cycles' ensemble is nearly noise-free here
(the variance ratio of Painterly's per-seed means to Cycles' is 159.5 at 8 seeds), and with unequal
variances the permutation test rejected a null-true pair at about 2.5 % at alpha 0.01 (simulated at
a standard-deviation ratio of 12.6, docs/tasks/V1X/CLOSURES-glossy-fixes.md, B). ``decide`` treats
the Cycles mean as a known value, which is valid when the reference's per-seed spread is far below
Painterly's (its validity condition is stated in ``ensemble.decide``). The variance ratio is printed
as a check of that condition, not asserted.

The scene and the render settings are fixed here; the resolution is a scene parameter, not a tuned
value. The mask is the Cycles render of an emission-only copy of the scene (one sample, filter width
0.01, no bounces), eroded by three iterations of the 4-neighbour cross, as in experiment 015.

The test is slow, so it is marked ``slow``. It skips exactly as the golden tests do (``BLENDER``
unset, or no zip from ``make extension``). Run it alone with
``pytest -m slow tests/blender_it/test_cycles_select.py``.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
from painterly_analysis import ensemble

REPO_ROOT = Path(__file__).resolve().parents[2]
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"

# The extension's module name once `extension install-file -r user_default` installed it.
EXTENSION_MODULE = "bl_ext.user_default.painterly"
# The family-wise level of the decision (alpha = 0.01, as the other statistical tests).
ALPHA = 0.01
# Renders per ensemble, on each side: seeds 1 to 16. The exact sign-flip enumeration of 2**16
# patterns has minimum two-sided p = 2 / 2**16 = 3.1e-5, which clears alpha, Holm-corrected, for one
# key and for the nine keys of test_cycles_glossy.py.
ENSEMBLE_SIZE = 16
# Scene parameter: the square render size. Not tuned.
RESOLUTION = 200
# Painterly's and Cycles' sample counts (the card's 256 passes and 512 samples).
PAINTERLY_PASSES = 256
CYCLES_SAMPLES = 512
# Painterly's render threads per process (the host runs the test alone; no tuning).
PAINTERLY_THREADS = 8
# Painterly's render settings other than the bounce, as experiment 015 uses them.
PAINTERLY_CHAIN = "row"
PAINTERLY_MAX_DEPTH = 20
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
# The pixel footprint of every statistical comparison on a non-uniform image (SPEC §7, experiment
# 021): Painterly's jitter is 0.5/F of the image side, the whole pixel, and Cycles' pixel filter is
# a box of width 1 px, so both sides integrate the pixel area. The default jitter (1/1400) and the
# default Gaussian 1.5 px point-sample the pixel centres, which left the furnace keys' footprint
# unmatched. Every statistical test of tests/blender_it uses this footprint.
PAINTERLY_JITTER = 0.5 / RESOLUTION
# Cycles' settings: the matched box filter of width 1 px, Clamp 0, 128 bounces.
CYCLES_FILTER_WIDTH = 1.0
CYCLES_FILTER_TYPE = "BOX"
CYCLES_MAX_BOUNCES = 128
CYCLES_CLAMP = 0.0
# The mask render: one sample, a near-point filter, no bounces (experiment 015's Masks). The mask
# keeps its own filter (a Gaussian of width 0.01, unchanged): it is not part of the comparison.
MASK_SAMPLES = 1
MASK_FILTER_WIDTH = 0.01
MASK_FILTER_TYPE = "GAUSSIAN"
MASK_MAX_BOUNCES = 0
MASK_SEED = 1
# The 1.5 px filter's support, doubled: three iterations of a 4-neighbour erosion (experiment 015).
MASK_ERODE_ITERATIONS = 3
# The one key of the decision: the mean over the eroded mask of the RGB channels.
KEY = "sphere.mean"

# The embedded Blender script that builds the furnace scene: the .blend of the render and the
# emission-only .blend of the mask. Both are written into the test's tmp directory.
FURNACE_SCRIPT = '''\
"""Build the furnace sphere: furnace.blend (lit by a white world) and labels.blend (mask)."""

import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

out_dir = Path(sys.argv[sys.argv.index("--") + 1])
resolution = int(sys.argv[sys.argv.index("--") + 2])
out_dir.mkdir(parents=True, exist_ok=True)

SPHERE_RADIUS = 1.0
CAMERA_DISTANCE = 4.0
SPHERE_BASE_COLOUR = (1.0, 0.0, 0.0, 1.0)
SPHERE_METALLIC = 0.0
SPHERE_SPECULAR_IOR_LEVEL = 0.5
WORLD_COLOUR = (1.0, 1.0, 1.0, 1.0)
WORLD_STRENGTH = 1.0


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Raw"
    return scene


def add_sphere(scene, material):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=SPHERE_RADIUS)
    mesh = bpy.data.meshes.new("sphere")
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    mesh.materials.append(material)
    obj = bpy.data.objects.new("sphere", mesh)
    scene.collection.objects.link(obj)


def add_camera(scene):
    camera = bpy.data.cameras.new("camera")
    obj = bpy.data.objects.new("camera", camera)
    obj.location = (0.0, -CAMERA_DISTANCE, 0.0)
    # The camera looks down its -Z axis; a rotation of 90 degrees about X turns that to +Y.
    obj.rotation_euler = (1.5707963267948966, 0.0, 0.0)
    scene.collection.objects.link(obj)
    scene.camera = obj


def principled_material():
    mat = bpy.data.materials.new("sphere_principled")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = SPHERE_BASE_COLOUR
    bsdf.inputs["Metallic"].default_value = SPHERE_METALLIC
    bsdf.inputs["Specular IOR Level"].default_value = SPHERE_SPECULAR_IOR_LEVEL
    return mat


def emission_material():
    mat = bpy.data.materials.new("sphere_emission")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emission.inputs["Strength"].default_value = 1.0
    links.new(emission.outputs["Emission"], out.inputs["Surface"])
    return mat


# The render: the sphere under a white world of strength 1 (a furnace).
scene = empty_scene()
world = bpy.data.worlds.new("furnace")
world.use_nodes = True
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = WORLD_COLOUR
background.inputs["Strength"].default_value = WORLD_STRENGTH
scene.world = world
add_camera(scene)
add_sphere(scene, principled_material())
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "furnace.blend"), check_existing=False)

# The mask: the same geometry with an emission of 1 and no world, so the sphere is 1 and the
# background is 0.
scene = empty_scene()
scene.world = None
add_camera(scene)
add_sphere(scene, emission_material())
bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "labels.blend"), check_existing=False)
print("make_furnace: wrote", out_dir / "furnace.blend", out_dir / "labels.blend", flush=True)
'''

# The embedded Blender script that renders the furnace with Cycles, one render per seed.
CYCLES_RENDER_SCRIPT = '''\
"""Render one .blend with Cycles, one render per seed (embedded)."""

import argparse
import sys
import time
from pathlib import Path

import bpy
import numpy as np


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--filter-width", type=float, required=True)
    parser.add_argument("--filter-type", type=str, required=True)
    parser.add_argument("--max-bounces", type=int, required=True)
    parser.add_argument("--clamp", type=float, required=True)
    parser.add_argument("--resolution", type=int, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def main():
    args = parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.resolution_x = args.resolution
    scene.render.resolution_y = args.resolution
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    c = scene.cycles
    c.device = "CPU"
    c.samples = args.samples
    c.use_adaptive_sampling = False
    c.use_denoising = False
    c.use_animated_seed = False
    c.pixel_filter_type = args.filter_type
    c.filter_width = args.filter_width
    c.max_bounces = args.max_bounces
    c.diffuse_bounces = args.max_bounces
    c.glossy_bounces = args.max_bounces
    c.transmission_bounces = args.max_bounces
    c.volume_bounces = args.max_bounces
    c.transparent_max_bounces = args.max_bounces
    c.sample_clamp_direct = args.clamp
    c.sample_clamp_indirect = args.clamp
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        c.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        exr_path = stem.with_suffix(".exr")
        bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
        image = bpy.data.images.load(str(exr_path))
        try:
            if tuple(image.size) != (args.resolution, args.resolution):
                raise RuntimeError(f"render is {tuple(image.size)}, not square {args.resolution}")
            flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
            image.pixels.foreach_get(flat)
            pixels = flat.reshape(image.size[1], image.size[0], image.channels)
        finally:
            bpy.data.images.remove(image)
        np.save(stem.with_suffix(".npy"), pixels)
        print(f"render_cycles_select: {args.blend.name} seed {seed}: {elapsed:.1f} s", flush=True)


main()
'''

# The embedded Blender script that renders the furnace with Painterly, one render per seed.
PAINTERLY_RENDER_SCRIPT = '''\
"""Render one .blend through the installed Painterly extension, one render per seed (embedded)."""

import argparse
import sys
import time
from pathlib import Path

import addon_utils
import bpy
import numpy as np

EXTENSION = "bl_ext.user_default.painterly"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--passes", type=int, required=True)
    parser.add_argument("--threads", type=int, required=True)
    parser.add_argument("--chain", type=str, required=True)
    parser.add_argument("--max-depth", type=int, required=True)
    parser.add_argument("--spiral-frame", type=str, required=True)
    parser.add_argument("--units", type=str, required=True)
    parser.add_argument("--bounce", type=str, required=True)
    parser.add_argument("--jitter", type=float, required=True)
    parser.add_argument("--resolution", type=int, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def main():
    args = parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    module = addon_utils.enable(EXTENSION, default_set=True)
    if module is None:
        raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    scene.render.engine = "PAINTERLY"
    scene.render.resolution_x = args.resolution
    scene.render.resolution_y = args.resolution
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    s = scene.painterly
    s.units = args.units
    s.chain = args.chain
    s.passes = args.passes
    s.max_depth = args.max_depth
    s.spiral_frame = args.spiral_frame
    s.seed_per_frame = False
    s.threads = args.threads
    s.bounce = args.bounce
    s.jitter = args.jitter
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        s.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        exr_path = stem.with_suffix(".exr")
        bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
        image = bpy.data.images.load(str(exr_path))
        try:
            if tuple(image.size) != (args.resolution, args.resolution):
                raise RuntimeError(f"render is {tuple(image.size)}, not square {args.resolution}")
            flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
            image.pixels.foreach_get(flat)
            pixels = flat.reshape(image.size[1], image.size[0], image.channels)
        finally:
            bpy.data.images.remove(image)
        np.save(stem.with_suffix(".npy"), pixels)
        print(f"render_painterly_select: {args.bounce} seed {seed}: {elapsed:.1f} s", flush=True)


main()
'''


def _require_blender() -> Path:
    """The Blender executable, or skip when it is not there."""
    if not os.environ.get("BLENDER"):
        pytest.skip(
            "BLENDER is unset; `make blender` fetches Blender 5.2.2 and the Makefile exports it"
        )
    blender = Path(os.environ["BLENDER"])
    if not blender.is_file():
        pytest.skip(f"no Blender executable at {blender}; run `make blender`")
    return blender


def _require_zip() -> Path:
    """The zip that ``make extension`` built, or skip when there is none."""
    if not ZIP_PATH_FILE.is_file():
        pytest.skip(
            f"no {ZIP_PATH_FILE.relative_to(REPO_ROOT)}; run `make blender-it`, which builds the "
            "extension (when no painterly-core wheel can be built, it writes no zip and this "
            "test skips)"
        )
    zip_path = Path(ZIP_PATH_FILE.read_text(encoding="utf-8").strip())
    if not zip_path.is_file():
        pytest.skip(f"{ZIP_PATH_FILE.name} names {zip_path}, which does not exist")
    return zip_path


def _run(cmd: list[str], env: dict[str, str], what: str) -> None:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
        )


def _erode(mask: np.ndarray) -> np.ndarray:
    """One iteration of binary erosion with the 4-neighbour cross."""
    p = np.pad(mask, 1, constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _sphere_mask(labels_dir: Path) -> np.ndarray:
    """The eroded mask of the sphere: its emission-only render, thresholded at one half."""
    lit = np.load(labels_dir / f"seed-{MASK_SEED:02d}.npy")[..., 0] > 0.5
    mask = lit
    for _ in range(MASK_ERODE_ITERATIONS):
        mask = _erode(mask)
    if not mask.any():
        raise AssertionError("the eroded sphere mask is empty")
    return mask


def _keys_of(directory: Path, mask: np.ndarray) -> list[dict[str, float]]:
    """The key of every render in ``directory``: the mean of the RGB channels over the mask."""
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = np.load(path)[..., :3].astype(np.float64)
        keys.append({KEY: float(np.mean(rgb[mask]))})
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _seeds(count: int) -> str:
    return ",".join(str(seed) for seed in range(1, count + 1))


@pytest.mark.slow
def test_cycles_select_matches_cycles_on_a_furnace_sphere(tmp_path: Path) -> None:
    """``bounce = cycles`` lobe selection leaves the furnace sphere's mask mean Cycles-consistent.

    Fails when the key is rejected by ``ensemble.decide`` at alpha 0.01 (16 seeds per side). The
    specular lobe is a Cycles-sampled GGX lobe in bounce = cycles (V1X-GLOSSY).
    """
    blender = _require_blender()
    zip_path = _require_zip()
    env = dict(os.environ)
    # One isolated Blender profile for this test, so the install touches no user directory.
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

    _run(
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

    # The scenes: the lit furnace and its emission-only mask copy.
    scene_script = tmp_path / "make_furnace.py"
    scene_script.write_text(FURNACE_SCRIPT, encoding="utf-8")
    scenes = tmp_path / "scenes"
    _run(
        base + ["--python", str(scene_script), "--", str(scenes), str(RESOLUTION)],
        env,
        "make_furnace.py",
    )
    furnace_blend = scenes / "furnace.blend"
    labels_blend = scenes / "labels.blend"

    cycles_script = tmp_path / "render_cycles_select.py"
    cycles_script.write_text(CYCLES_RENDER_SCRIPT, encoding="utf-8")
    painterly_script = tmp_path / "render_painterly_select.py"
    painterly_script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")

    # The mask: one sample, no bounces, a near-point filter.
    labels_dir = tmp_path / "labels"
    _run(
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
            MASK_FILTER_TYPE,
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
    mask = _sphere_mask(labels_dir)

    # The Cycles ensemble: 512 samples, Clamp 0, one seed per render.
    cycles_dir = tmp_path / "cycles"
    started = time.perf_counter()
    _run(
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
            _seeds(ENSEMBLE_SIZE),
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
    cycles_keys = _keys_of(cycles_dir, mask)

    # The Painterly ensemble with bounce = cycles, the knob's selection under test.
    painterly_dir = tmp_path / "painterly-cycles"
    started = time.perf_counter()
    _run(
        base
        + [
            "--python",
            str(painterly_script),
            "--",
            "--blend",
            str(furnace_blend),
            "--out-dir",
            str(painterly_dir),
            "--seeds",
            _seeds(ENSEMBLE_SIZE),
            "--passes",
            str(PAINTERLY_PASSES),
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
            "cycles",
            "--jitter",
            repr(PAINTERLY_JITTER),
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        "Painterly renders (bounce = cycles)",
    )
    painterly_seconds = time.perf_counter() - started
    painterly_keys = _keys_of(painterly_dir, mask)

    # The decision: decide at alpha 0.01 (one key, so no Holm correction across keys).
    comparison = ensemble.decide(painterly_keys, cycles_keys, [KEY], alpha=ALPHA)

    painterly_means = np.array([k[KEY] for k in painterly_keys])
    cycles_means = np.array([k[KEY] for k in cycles_keys])
    # Report only: the variance ratio of Painterly's per-seed means to Cycles' per-seed means.
    variance_ratio = float(np.var(painterly_means, ddof=1) / np.var(cycles_means, ddof=1))
    report = {
        "resolution": RESOLUTION,
        "cycles_seconds": round(cycles_seconds, 1),
        "painterly_seconds": round(painterly_seconds, 1),
        "min_attainable_p": comparison.min_attainable_p,
        "pvalues": comparison.pvalues,
        "rejected": comparison.rejected,
        "painterly_mean": float(np.mean(painterly_means)),
        "cycles_mean": float(np.mean(cycles_means)),
        "variance_ratio_painterly_over_cycles": variance_ratio,
    }
    print("test_cycles_select:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in comparison.rejected.items() if hit]
    assert not rejected, f"bounce = cycles differs from Cycles on {rejected}: {report}"
