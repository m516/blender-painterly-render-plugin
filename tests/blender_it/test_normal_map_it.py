# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the tangent-space Normal Map (V1X-NORMALMAP, card step 5, R10, M1).

The scene is a plane lit by one emissive quad above it (an area light: Painterly's emissive quads
agree with Cycles on this scene, while its point light does not: see ``LIGHT_HALF``), with a Diffuse
BSDF whose Normal is a tangent-space Normal Map of a tilted constant colour, read from the plane's
UV map (the render map). Its tangent is +X and its sign +1 everywhere, so the normal is (0.5, -0.5,
1) normalized in the tangent frame. Painterly runs with ``bounce = cycles`` (V1X-LOBENORMAL: the
mapped normal lights the surface).

The decision is the one of experiment 015 (``painterly_analysis.ensemble.compare_ensembles``):
an ensemble of ``ENSEMBLE_SIZE`` Painterly renders (seeds 1 to 8, ``PASSES_MAIN`` passes) against
``ENSEMBLE_SIZE`` Cycles renders (seeds 1 to 8, ``CYCLES_SAMPLES`` samples, no clamp), on the three
keys of the plane's interior mean (R, G, B), Holm-corrected at ``ALPHA = 0.01``. Two claims are
tested, and both can fail:

- the tilted Normal Map of Painterly is not rejected on any key (the claim of the card);
- the flat-normal control (the same plane with no Normal Map, so the normal is Ng) is rejected on at
  least one key. The control is the power run: a Painterly that ignored the Normal Map would give
  the flat image, and this test must see that difference, or a pass above means nothing.

Nothing here is a tolerance: ``ALPHA``, ``ENSEMBLE_SIZE`` and the passes are the card's and the
experiment's, and ``compare_ensembles`` raises when the design cannot reject at ``ALPHA``.

The scene is ``RESOLUTION`` pixels square (128, not experiment 015's 500: it cuts the run time by
about 15 times, and the keys are means over the plane's interior). The interior is the pixels whose
centres lie within ``INTERIOR_HALF`` world units of the plane's centre (the plane is 2 units wide,
the camera frames ``ORTHO_SCALE`` units), so the keys never read the plane's edge.

It is slow (16 Painterly renders and 8 Cycles renders), so it is marked ``slow``. It skips
exactly as the golden tests do (``BLENDER`` unset, or no zip from ``make extension``). Run it
alone with ``pytest -m slow tests/blender_it/test_normal_map_it.py``.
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
EXPERIMENT = REPO_ROOT / "experiments" / "015-2026-11-04-cycles-bounce"
ZIP_PATH_FILE = REPO_ROOT / "build" / "extension" / "zip_path.txt"

# The family-wise level of the decision (experiment 015's Method: alpha = 0.01, Holm over the keys).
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
# Painterly at experiment 015's settings (exp_config). The threads and passes are the same.
PASSES = 256
PAINTERLY_THREADS = 8
PAINTERLY_CHAIN = "row"
PAINTERLY_MAX_DEPTH = 20
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
BOUNCE_CYCLES = "cycles"
# The tilted colour of the Normal Map (dyadic, so exact in float32): tangent-space (0.5, -0.5, 1).
NORMAL_COLOUR = (0.75, 0.25, 1.0, 1.0)
# The light: an emissive quad of half-width LIGHT_HALF, centred at LIGHT_LOCATION and facing down,
# with Emission Strength LIGHT_RADIANCE. It replaces the card's point light: one seed of 32 passes
# at 128 px (2026-11-17) gave Painterly's point light (100 W, radius 0.1) a mean of 62.7 against
# Cycles' 0.247, about 250 times. The emissive quad, at (0.5, -0.5, 2) (inside the frame), gave
# 0.586 against 0.576. At LIGHT_LOCATION the quad is outside the camera's frame (+-1.2 world
# units), so the keys never see it.
LIGHT_LOCATION = (2.0, 2.0, 2.0)
LIGHT_HALF = 0.5
LIGHT_RADIANCE = 3.0
CAMERA_LOCATION = (0.0, 0.0, 5.0)
# The plane's albedo, the same for both engines.
ALBEDO = 0.8
# The keys: the interior mean of each colour channel.
KEYS = ("mean.r", "mean.g", "mean.b")
CHANNELS = {"mean.r": 0, "mean.g": 1, "mean.b": 2}
EXTENSION_MODULE = "bl_ext.user_default.painterly"

# Embedded Blender script: the scene of this test, with the tilted Normal Map or without it (the
# flat-normal control). Written as a .blend for each render engine's runs.
SCENE_SCRIPT = '''\
"""Build the plane, its material, the light and the camera of test_normal_map_it, and save them."""

import argparse
import sys
from pathlib import Path

import bpy


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--flat", action="store_true")
    parser.add_argument("--resolution", type=int, required=True)
    parser.add_argument("--ortho-scale", type=float, required=True)
    parser.add_argument("--albedo", type=float, required=True)
    parser.add_argument("--normal-colour", type=str, required=True)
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

    # The plane: two triangles over [-1, 1]^2 in z = 0, with the UV map (u, v) = ((x + 1) / 2,
    # (y + 1) / 2) per corner, so the tangent of UVMap is +X and the bitangent +Y.
    corners = [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)]
    mesh = bpy.data.meshes.new("Plane")
    mesh.from_pydata(corners, [], [(0, 1, 2), (0, 2, 3)])
    mesh.update()
    layer = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        x, y, _ = corners[loop.vertex_index]
        layer.data[loop.index].uv = ((x + 1.0) / 2.0, (y + 1.0) / 2.0)
    obj = bpy.data.objects.new("Plane", mesh)
    scene.collection.objects.link(obj)

    material = bpy.data.materials.new("Tilted")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (args.albedo, args.albedo, args.albedo, 1.0)
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    if not args.flat:
        nmap = tree.nodes.new("ShaderNodeNormalMap")
        nmap.space = "TANGENT"
        nmap.uv_map = "UVMap"
        nmap.inputs["Color"].default_value = vec(args.normal_colour) + (1.0,)
        tree.links.new(nmap.outputs["Normal"], diffuse.inputs["Normal"])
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
        print(f"render_cycles_normal_map: seed {seed}: {elapsed:.1f} s", flush=True)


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


@pytest.mark.slow
def test_tilted_normal_map_matches_cycles_and_the_flat_control_does_not(tmp_path: Path) -> None:
    """Painterly's tilted tangent-space Normal Map matches Cycles; the flat control does not."""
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

    # The two scenes: the tilted Normal Map, and the flat-normal control (no Normal Map).
    scene_script = tmp_path / "make_normal_map_scene.py"
    scene_script.write_text(SCENE_SCRIPT, encoding="utf-8")
    scenes = {}
    for name, flat in (("tilted", False), ("flat", True)):
        blend = tmp_path / f"{name}.blend"
        command = [
            "--python",
            str(scene_script),
            "--",
            "--out",
            str(blend),
            "--resolution",
            str(RESOLUTION),
            "--ortho-scale",
            str(ORTHO_SCALE),
            "--albedo",
            str(ALBEDO),
            "--normal-colour",
            ",".join(str(v) for v in NORMAL_COLOUR[:3]),
            "--light-location",
            ",".join(str(v) for v in LIGHT_LOCATION),
            "--light-half",
            str(LIGHT_HALF),
            "--light-radiance",
            str(LIGHT_RADIANCE),
            "--camera-location",
            ",".join(str(v) for v in CAMERA_LOCATION),
        ]
        if flat:
            command.append("--flat")
        _run(base + command, env, f"scene {name}")
        scenes[name] = blend

    # The Cycles ensemble of the tilted scene (the reference).
    cycles_script = tmp_path / "render_cycles_normal_map.py"
    cycles_script.write_text(CYCLES_RENDER_SCRIPT, encoding="utf-8")
    cycles_dir = tmp_path / "cycles"
    started = time.perf_counter()
    _run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(scenes["tilted"]),
            "--out-dir",
            str(cycles_dir),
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
        "Cycles renders",
    )
    cycles_seconds = time.perf_counter() - started
    cycles_keys = _keys_of(cycles_dir)

    # The two Painterly ensembles: the tilted Normal Map (the claim), and the flat control (power).
    script = tmp_path / "render_painterly_normal_map.py"
    script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    painterly_keys: dict[str, list[dict[str, float]]] = {}
    painterly_seconds: dict[str, float] = {}
    for name in ("tilted", "flat"):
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

    # The decisions: compare_ensembles at ALPHA, Holm over the three keys.
    tilted = ensemble.compare_ensembles(painterly_keys["tilted"], cycles_keys, KEYS, alpha=ALPHA)
    flat = ensemble.compare_ensembles(painterly_keys["flat"], cycles_keys, KEYS, alpha=ALPHA)
    report = {
        "resolution": RESOLUTION,
        "ensemble_size": ENSEMBLE_SIZE,
        "passes": PASSES,
        "cycles_samples": CYCLES_SAMPLES,
        "alpha": ALPHA,
        "cycles_seconds": round(cycles_seconds, 1),
        "painterly_seconds": {k: round(v, 1) for k, v in painterly_seconds.items()},
        "min_attainable_p": tilted.min_attainable_p,
        "means": {
            "cycles": {k: float(np.mean([run[k] for run in cycles_keys])) for k in KEYS},
            "tilted": {
                k: float(np.mean([run[k] for run in painterly_keys["tilted"]])) for k in KEYS
            },
            "flat": {k: float(np.mean([run[k] for run in painterly_keys["flat"]])) for k in KEYS},
        },
        "pvalues": {"tilted": tilted.pvalues, "flat": flat.pvalues},
        "rejected": {"tilted": tilted.rejected, "flat": flat.rejected},
    }
    print("test_normal_map_it:", json.dumps(report, indent=2, sort_keys=True))

    rejected_tilted = [key for key, hit in tilted.rejected.items() if hit]
    assert not rejected_tilted, (
        f"tilted Normal Map differs from Cycles on {rejected_tilted}: {report}"
    )
    rejected_flat = [key for key, hit in flat.rejected.items() if hit]
    assert rejected_flat, f"the flat-normal control is not rejected on any key: {report}"
