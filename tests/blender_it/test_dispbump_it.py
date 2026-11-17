# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the displacement as bump (V1X-DISPBUMP, card step 7, SPEC §6).

The scene is a plane whose Material Output Displacement is a Noise Texture's Fac through a
Displacement
node (Object space, Midlevel ``MIDLEVEL``, Scale ``DISPLACEMENT_SCALE``), with a Diffuse BSDF of
albedo
``ALBEDO`` whose Normal is unlinked, so the bump of Cycles' ``bump_from_displacement`` shades it.
The
plane is lit by one emissive quad above it, exactly as in ``test_normal_map_it.py`` (an area light:
Painterly's emissive quads agree with Cycles on this scene). Painterly runs with ``bounce = cycles``
(V1X-LOBENORMAL: the bumped normal lights the surface).

The decision is that of experiment 015 (``painterly_analysis.ensemble.compare_ensembles``): an
ensemble of
``ENSEMBLE_SIZE`` Painterly renders (seeds 1 to 8, ``PASSES`` passes) against ``ENSEMBLE_SIZE``
Cycles
renders (seeds 1 to 8, ``CYCLES_SAMPLES`` samples, no clamp), on the three keys of the plane's
interior
mean (R, G, B), Holm-corrected at ``ALPHA = 0.01``. Three decisions are made, and each can fail:

- the displaced Painterly image is not rejected against the displaced Cycles image on any key (the
  claim of the card);
- power, in Painterly: the flat control (the same plane with Displacement Scale 0, so the bump is
  zero) is rejected against the displaced image on the one key ``POWER_KEY`` (the interior mean of
  the red channel), by a one-sided paired sign-flip test over the same seeds 1 to 8 (flat minus
  displaced, direction fixed in advance). The power check uses one key, not three, because the
  grey scene makes the three channels identical: the plane is grey and the light is white, so the
  R, G and B means are the same statistic by construction (decided from the scene's construction,
  not from any p-value). Holm over three copies of one statistic would only divide ``ALPHA`` by
  three;
- power, in Cycles: the same rejection on Cycles' own renders.

The power decisions show that the test can see the displacement in each engine. Without them a pass
on
the claim would mean nothing: a Painterly that dropped the bump would give the flat image, and the
claim
would then reject it.

Painterly is deterministic per (seed, pass), so the displaced and flat renders of one seed share
their random numbers. An independent-ensemble comparison of the two Painterly ensembles could not
see the displacement: in the first run (commit 8964efb) Painterly's interior means were 0.014077
displaced and 0.014386 flat, a shift of about 0.0003, the same as Cycles' (0.014329 and 0.014640).
So the Painterly power decision pairs the renders by seed with
``ensemble.paired_sign_flip_pvalues``, as test_bump_it.py does. The direction ("flat greater than
displaced") is fixed here, before the renders of this test are seen, from Cycles' sign in that run.

Nothing here is a tolerance: ``ALPHA``, ``ENSEMBLE_SIZE`` and the passes are the card's and the
experiment's, and ``compare_ensembles`` raises when a design cannot reject at ``ALPHA``.

The scene is ``RESOLUTION`` pixels square (128: the keys are means over the plane's interior, and
the
interior is the pixels whose centres lie within ``INTERIOR_HALF`` world units of the centre, so the
keys
never read the plane's edge).

It is slow (16 Painterly renders and 16 Cycles renders), so it is marked ``slow``. It skips exactly
as the
golden tests do (``BLENDER`` unset, or no zip from ``make extension``). Run it alone with
``pytest -m slow tests/blender_it/test_dispbump_it.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble

REPO_ROOT = Path(__file__).resolve().parents[2]
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"

# The family-wise level of the decisions (experiment 015's Method: alpha = 0.01, Holm over the
# keys).
ALPHA = 0.01
# Renders per ensemble, on each side (the card's n = m = 8).
ENSEMBLE_SIZE = 8
# The image side, in pixels (see the module docstring).
RESOLUTION = 128
# The camera's orthographic width in world units; the plane is 2 units wide, centred at the origin.
ORTHO_SCALE = 2.4
# The keys are means over the pixels whose centres lie within this half-width of the centre.
INTERIOR_HALF = 0.8
# Cycles at experiment 015's samples and no clamp, with the matched pixel footprint (SPEC §7,
# experiment 021; as test_cycles_select.py): a box of width 1 px, and Painterly's jitter 0.5/F.
CYCLES_SAMPLES = 512
CYCLES_FILTER_TYPE = "BOX"
CYCLES_FILTER_WIDTH = 1.0
PAINTERLY_JITTER = 0.5 / RESOLUTION
CYCLES_MAX_BOUNCES = 128
CYCLES_CLAMP = 0.0
# Painterly at experiment 015's settings (the same as test_normal_map_it.py).
PASSES = 256
PAINTERLY_THREADS = 8
PAINTERLY_CHAIN = "row"
PAINTERLY_MAX_DEPTH = 20
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
BOUNCE_CYCLES = "cycles"
# The displacement: a Noise Texture (3D, the plane's Generated coordinate) through a Displacement
# node.
# Every constant is dyadic, so float32 holds it exactly.
NOISE_SCALE = 4.0
NOISE_DETAIL = 0.0
NOISE_ROUGHNESS = 0.5
MIDLEVEL = 0.5
DISPLACEMENT_SCALE = 0.125
# The flat control: the same graph with Scale 0, so the bump is zero.
FLAT_SCALE = 0.0
# The plane's albedo, the same for both engines (the card's Diffuse, Color 0.5).
ALBEDO = 0.5
# The light: the emissive quad of test_normal_map_it.py, centred at LIGHT_LOCATION and facing down,
# outside the camera's frame, so the keys never see it.
LIGHT_LOCATION = (2.0, 2.0, 2.0)
LIGHT_HALF = 0.5
LIGHT_RADIANCE = 3.0
CAMERA_LOCATION = (0.0, 0.0, 5.0)
# The keys: the interior mean of each colour channel.
KEYS = ("mean.r", "mean.g", "mean.b")
CHANNELS = {"mean.r": 0, "mean.g": 1, "mean.b": 2}
# The one key of the Painterly power check. The scene is grey under a white emissive quad, so the
# channel means are the same statistic by construction (decided from the scene, not from a
# p-value); Holm over three copies of one statistic would only divide ALPHA by three. The claim
# keeps all KEYS.
POWER_KEY = "mean.r"
ENGINES = ("painterly", "cycles")
SCALES = {"displaced": DISPLACEMENT_SCALE, "flat": FLAT_SCALE}

# Embedded Blender script: the plane with the displacement of the given Scale, the light and the
# camera,
# saved as a .blend for each render engine's runs.
SCENE_SCRIPT = '''\
"""Build the plane, its displacement material, the light and the camera of test_dispbump_it, and
save them."""

import argparse
import sys
from pathlib import Path

import bpy


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scale", type=float, required=True)
    parser.add_argument("--midlevel", type=float, required=True)
    parser.add_argument("--noise-scale", type=float, required=True)
    parser.add_argument("--noise-detail", type=float, required=True)
    parser.add_argument("--noise-roughness", type=float, required=True)
    parser.add_argument("--resolution", type=int, required=True)
    parser.add_argument("--ortho-scale", type=float, required=True)
    parser.add_argument("--albedo", type=float, required=True)
    parser.add_argument("--light-location", type=str, required=True)
    parser.add_argument("--light-half", type=float, required=True)
    parser.add_argument("--light-radiance", type=float, required=True)
    parser.add_argument("--camera-location", type=str, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def vec(text):
    return tuple(float(v) for v in text.split(","))


def main():
    args = parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # The plane: two triangles over [-1, 1]^2 in z = 0 (normal +Z).
    corners = [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)]
    mesh = bpy.data.meshes.new("Plane")
    mesh.from_pydata(corners, [], [(0, 1, 2), (0, 2, 3)])
    mesh.update()
    obj = bpy.data.objects.new("Plane", mesh)
    scene.collection.objects.link(obj)

    # The displacement material: Generated -> Noise (Fac) -> Displacement (object space) -> Output.
    material = bpy.data.materials.new("Bumped")
    material.use_nodes = True
    material.displacement_method = "BUMP"
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (args.albedo, args.albedo, args.albedo, 1.0)
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    coords = tree.nodes.new("ShaderNodeTexCoord")
    noise = tree.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "3D"
    noise.inputs["Scale"].default_value = args.noise_scale
    noise.inputs["Detail"].default_value = args.noise_detail
    noise.inputs["Roughness"].default_value = args.noise_roughness
    disp = tree.nodes.new("ShaderNodeDisplacement")
    disp.space = "OBJECT"
    disp.inputs["Midlevel"].default_value = args.midlevel
    disp.inputs["Scale"].default_value = args.scale
    tree.links.new(coords.outputs["Generated"], noise.inputs["Vector"])
    tree.links.new(noise.outputs["Fac"], disp.inputs["Height"])
    tree.links.new(disp.outputs["Displacement"], output.inputs["Displacement"])
    obj.data.materials.append(material)

    # The emissive quad: two triangles over the square of half-width args.light_half, centred at
    # args.light_location, with normal -Z (it faces the plane). Its Emission is one-sided.
    lx, ly, lz = vec(args.light_location)
    half = args.light_half
    quad = [(lx - half, ly - half, lz), (lx - half, ly + half, lz), (lx + half, ly + half, lz),
            (lx + half, ly - half, lz)]
    light_mesh = bpy.data.meshes.new("Light")
    light_mesh.from_pydata(quad, [], [(0, 1, 2), (0, 2, 3)])
    light_mesh.update()
    light_material = bpy.data.materials.new("Light")
    light_material.use_nodes = True
    light_tree = light_material.node_tree
    for node in list(light_tree.nodes):
        light_tree.nodes.remove(node)
    light_output = light_tree.nodes.new("ShaderNodeOutputMaterial")
    emission = light_tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emission.inputs["Strength"].default_value = args.light_radiance
    light_tree.links.new(emission.outputs["Emission"], light_output.inputs["Surface"])
    light_mesh.materials.append(light_material)
    light = bpy.data.objects.new("Light", light_mesh)
    scene.collection.objects.link(light)

    camera_data = bpy.data.cameras.new("Camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = args.ortho_scale
    camera = bpy.data.objects.new("Camera", camera_data)
    camera.location = vec(args.camera_location)
    scene.collection.objects.link(camera)
    scene.camera = camera

    render = scene.render
    render.resolution_x = args.resolution
    render.resolution_y = args.resolution
    render.resolution_percentage = 100
    render.image_settings.file_format = "OPEN_EXR"
    render.image_settings.color_depth = "32"
    render.image_settings.color_mode = "RGBA"
    # Raw: both engines' radiance, unmapped (the same convention as experiment 015).
    view = scene.view_settings
    view.view_transform = "Raw"
    view.look = "None"
    view.exposure = 0.0
    view.gamma = 1.0
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out))


main()
'''

# Embedded Blender script: one Cycles render per seed, with experiment 015's Cycles settings.
CYCLES_RENDER_SCRIPT = '''\
"""Render one .blend with Cycles, one render per seed, and save each as .npy (embedded)."""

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
    parser.add_argument("--filter-type", type=str, required=True)
    parser.add_argument("--filter-width", type=float, required=True)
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
        print(f"render_cycles_dispbump: seed {seed}: {elapsed:.1f} s", flush=True)


main()
'''


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as the golden and bounce tests do."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The Painterly render script of experiment 015's test (its knobs and bounce, one render per seed).
bounce = _load_by_path("test_cycles_bounce", Path(__file__).with_name("test_cycles_bounce.py"))
PAINTERLY_RENDER_SCRIPT = bounce.PAINTERLY_RENDER_SCRIPT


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


def _run(cmd: list[str], env: dict[str, str], what: str) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
        )
    return proc


def _seeds(count: int) -> str:
    return ",".join(str(seed) for seed in range(1, count + 1))


def _interior_mask() -> np.ndarray:
    """The pixels whose centres lie within INTERIOR_HALF of the plane's centre (square)."""
    centres = (np.arange(RESOLUTION) + 0.5) / RESOLUTION * ORTHO_SCALE - ORTHO_SCALE / 2.0
    inside = np.abs(centres) <= INTERIOR_HALF
    return np.outer(inside, inside)


def _keys_of(directory: Path) -> list[dict[str, float]]:
    """The interior mean of each colour channel of every render in ``directory``."""
    mask = _interior_mask()
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = np.load(path)[..., :3].astype(np.float64)
        values = {key: float(rgb[..., CHANNELS[key]][mask].mean()) for key in KEYS}
        keys.append(values)
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _rejected_keys(result: ensemble.Comparison) -> list[str]:
    return [key for key, hit in result.rejected.items() if hit]


def _paired_power(
    flat: list[dict[str, float]], displaced: list[dict[str, float]]
) -> ensemble.Comparison:
    """One-sided paired sign-flip test of 'flat is brighter than displaced' on POWER_KEY at ALPHA.

    ``flat[i]`` and ``displaced[i]`` are renders of the same seed (seed i + 1), so they share their
    random numbers and the per-seed difference cancels the sampling noise. The direction is fixed in
    advance, from Cycles' sign and the physics (see the module docstring). One key, so Holm divides
    nothing (see POWER_KEY).
    """
    return ensemble.paired_sign_flip_pvalues(flat, displaced, [POWER_KEY], "greater", alpha=ALPHA)


@pytest.mark.slow
def test_displacement_as_bump_matches_cycles_and_the_flat_control_is_seen(tmp_path: Path) -> None:
    """The displaced plane matches Cycles; the flat control (Scale 0) is seen in both engines."""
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
        + ["--command", "extension", "install-file", "-r", "user_default", "-e", str(zip_path)],
        env,
        "extension install-file",
    )

    # The two scenes: the displaced plane, and the flat control (Scale 0).
    scene_script = tmp_path / "make_dispbump_scene.py"
    scene_script.write_text(SCENE_SCRIPT, encoding="utf-8")
    scenes = {}
    for name, scale in SCALES.items():
        blend = tmp_path / f"{name}.blend"
        command = [
            "--python",
            str(scene_script),
            "--",
            "--out",
            str(blend),
            "--scale",
            str(scale),
            "--midlevel",
            str(MIDLEVEL),
            "--noise-scale",
            str(NOISE_SCALE),
            "--noise-detail",
            str(NOISE_DETAIL),
            "--noise-roughness",
            str(NOISE_ROUGHNESS),
            "--resolution",
            str(RESOLUTION),
            "--ortho-scale",
            str(ORTHO_SCALE),
            "--albedo",
            str(ALBEDO),
            "--light-location",
            ",".join(str(v) for v in LIGHT_LOCATION),
            "--light-half",
            str(LIGHT_HALF),
            "--light-radiance",
            str(LIGHT_RADIANCE),
            "--camera-location",
            ",".join(str(v) for v in CAMERA_LOCATION),
        ]
        _run(base + command, env, f"scene {name}")
        scenes[name] = blend

    # The Cycles ensembles: the displaced plane (the reference) and the flat control (its power).
    cycles_script = tmp_path / "render_cycles_dispbump.py"
    cycles_script.write_text(CYCLES_RENDER_SCRIPT, encoding="utf-8")
    cycles_keys: dict[str, list[dict[str, float]]] = {}
    cycles_seconds: dict[str, float] = {}
    for name in SCALES:
        out_dir = tmp_path / f"cycles-{name}"
        started = time.perf_counter()
        _run(
            base
            + [
                "--python",
                str(cycles_script),
                "--",
                "--blend",
                str(scenes[name]),
                "--out-dir",
                str(out_dir),
                "--seeds",
                _seeds(ENSEMBLE_SIZE),
                "--samples",
                str(CYCLES_SAMPLES),
                "--filter-type",
                CYCLES_FILTER_TYPE,
                "--filter-width",
                str(CYCLES_FILTER_WIDTH),
                "--max-bounces",
                str(CYCLES_MAX_BOUNCES),
                "--clamp",
                str(CYCLES_CLAMP),
                "--resolution",
                str(RESOLUTION),
            ],
            env,
            f"Cycles renders ({name})",
        )
        cycles_seconds[name] = time.perf_counter() - started
        cycles_keys[name] = _keys_of(out_dir)

    # The Painterly ensembles: the displaced plane (the claim) and the flat control (its power).
    script = tmp_path / "render_painterly_dispbump.py"
    script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    painterly_keys: dict[str, list[dict[str, float]]] = {}
    painterly_seconds: dict[str, float] = {}
    for name in SCALES:
        out_dir = tmp_path / f"painterly-{name}"
        started = time.perf_counter()
        _run(
            base
            + [
                "--python",
                str(script),
                "--",
                "--blend",
                str(scenes[name]),
                "--out-dir",
                str(out_dir),
                "--seeds",
                _seeds(ENSEMBLE_SIZE),
                "--passes",
                str(PASSES),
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
                BOUNCE_CYCLES,
                "--jitter",
                repr(PAINTERLY_JITTER),
                "--resolution",
                str(RESOLUTION),
            ],
            env,
            f"Painterly renders ({name})",
        )
        painterly_seconds[name] = time.perf_counter() - started
        painterly_keys[name] = _keys_of(out_dir)

    # The decisions, each compare_ensembles at ALPHA with Holm over the three keys.
    claim = ensemble.compare_ensembles(
        painterly_keys["displaced"], cycles_keys["displaced"], KEYS, alpha=ALPHA
    )
    power_painterly = _paired_power(painterly_keys["flat"], painterly_keys["displaced"])
    power_cycles = ensemble.compare_ensembles(
        cycles_keys["displaced"], cycles_keys["flat"], KEYS, alpha=ALPHA
    )
    report = {
        "resolution": RESOLUTION,
        "ensemble_size": ENSEMBLE_SIZE,
        "passes": PASSES,
        "cycles_samples": CYCLES_SAMPLES,
        "alpha": ALPHA,
        "cycles_seconds": {k: round(v, 1) for k, v in cycles_seconds.items()},
        "painterly_seconds": {k: round(v, 1) for k, v in painterly_seconds.items()},
        "min_attainable_p": claim.min_attainable_p,
        "means": {
            "cycles_displaced": {
                k: float(np.mean([r[k] for r in cycles_keys["displaced"]])) for k in KEYS
            },
            "cycles_flat": {k: float(np.mean([r[k] for r in cycles_keys["flat"]])) for k in KEYS},
            "painterly_displaced": {
                k: float(np.mean([r[k] for r in painterly_keys["displaced"]])) for k in KEYS
            },
            "painterly_flat": {
                k: float(np.mean([r[k] for r in painterly_keys["flat"]])) for k in KEYS
            },
        },
        "pvalues": {
            "claim_painterly_vs_cycles": claim.pvalues,
            "power_painterly_flat_minus_displaced_paired": power_painterly.pvalues,
            "power_cycles_displaced_vs_flat": power_cycles.pvalues,
        },
        "rejected": {
            "claim_painterly_vs_cycles": claim.rejected,
            "power_painterly_flat_minus_displaced_paired": power_painterly.rejected,
            "power_cycles_displaced_vs_flat": power_cycles.rejected,
        },
    }
    print("test_dispbump_it:", json.dumps(report, indent=2, sort_keys=True))

    rejected_claim = _rejected_keys(claim)
    assert not rejected_claim, (
        f"displaced Painterly differs from Cycles on {rejected_claim}: {report}"
    )
    assert _rejected_keys(power_painterly), (
        "Painterly does not see the displacement (flat control not rejected, paired by seed): "
        f"{report}"
    )
    assert _rejected_keys(power_cycles), (
        f"Cycles' flat control is not rejected either, so the power check is void: {report}"
    )
