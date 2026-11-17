# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of Bump through the compact ray differentials (V1X-BUMP, SPEC §6, D8).

The scene is a plane of Checker height under a Bump node (Distance 1, Strength 1), lit by one
emissive quad above it (an area light: Painterly's point and spot lights are ghost spheres that
do not match Cycles' brightness, SPEC §5 and §6, so a point or spot light would not be compared
like with like; the emissive quad is the light of test_normal_map_it and test_lobe_normal). The
plane's Normal drives the Diffuse BSDF. The flat control is the same scene with the Bump Strength
at 0, so its normal is the unperturbed normal.

Two keys are decided with ``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01, Holm
over the keys: the mean over the lit square and the mean over the unlit square. Both are eroded
by ``ERODE_PX`` pixels from the square's edges. The test makes three decisions, and each can fail:

- ``bounce = cycles`` Painterly with the bump agrees with Cycles' bumped render on both keys;
- the flat control differs from the bumped render in Painterly (power check, Painterly side),
  decided by a one-sided paired sign-flip test over the same seeds 1 to 8 (flat minus bumped,
  Holm over the keys);
- the flat control differs from the bumped render in Cycles (power check, Cycles side).

Painterly is deterministic per (seed, pass), so the flat and bumped renders of one seed share their
random numbers. An independent-ensemble comparison has per-render noise (sd about 0.0017 on the lit
mean), about 10 times the bump effect (about 0.00015), so it cannot see the bump; the paired
difference has sd about 0.00006. Cycles' noise is small enough for the independent test.

Each ensemble is ``ENSEMBLE_SIZE`` renders (seeds 1 to 8). Painterly renders at ``cfg.PASSES_MAIN``
passes and Cycles at ``cfg.CYCLES_SAMPLES`` samples with clamp ``cfg.CYCLES_CLAMP`` (0). The
minimum attainable p-value of 8 against 8 is the power guard of ``compare_ensembles``.

The test is slow (32 renders), so it is marked ``slow``. It skips exactly as the golden tests do
(``BLENDER`` unset, or no zip from ``make extension``). Run it alone with
``pytest -m slow tests/blender_it/test_bump_it.py``.
"""

from __future__ import annotations

import importlib.util
import json
import math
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

EXTENSION_MODULE = "bl_ext.user_default.painterly"
BOUNCE_CYCLES = "cycles"
# The family-wise level of every decision (experiment 015's alpha, Holm over the keys).
ALPHA = 0.01
# Renders per ensemble, on each side: the card's n = m = 8 (seeds 1 to 8).
ENSEMBLE_SIZE = 8
# The image side in pixels (square), and the orthographic camera's width in world units.
RESOLUTION = 128
ORTHO_SCALE = 2.2
# The Checker's Scale over the Generated coordinates, and the Bump Distance (world-independent).
CHECKER_SCALE = 5.0
BUMP_DISTANCE = 1.0
# The light: an emissive quad of half-width LIGHT_HALF, centred at LIGHT_LOCATION and facing down,
# with Emission Strength LIGHT_RADIANCE (the emitter of test_normal_map_it: at (2, 2, 2) the quad
# is outside the camera's frame, and it lights the plane from the +x +y side, so the bump shows).
LIGHT_LOCATION = (2.0, 2.0, 2.0)
LIGHT_HALF = 0.5
LIGHT_RADIANCE = 3.0
CAMERA_HEIGHT = 5.0
# The lit square's half-width, and the unlit square's band (world units from the centre). The keys
# keep the names of the spot-light design; with the emissive quad both are regions of the plane.
LIT_HALF_UNITS = 0.4
UNLIT_INNER_UNITS = 0.8
UNLIT_OUTER_UNITS = 1.0
# The erosion of both squares, in pixels from their edges (experiment 015 erodes its masks too).
ERODE_PX = 2
KEYS = ("lit", "unlit")


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as the golden tests do."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The experiment's pre-registered Painterly and Cycles settings (passes, chain, samples, clamp).
cfg = _load_by_path("exp_config", EXPERIMENT / "exp_config.py")
# The matched pixel footprint (SPEC §7, experiment 021; as test_cycles_select.py): Painterly's
# jitter is 0.5/F (the whole pixel) and Cycles' pixel filter is a box of width 1 px. This test sets
# the filter itself (Blender's default is a Blackman-Harris of width 1.5), so both are in settings.
PAINTERLY_JITTER = 0.5 / RESOLUTION
CYCLES_FILTER_TYPE = "BOX"
CYCLES_FILTER_WIDTH = 1.0


# The embedded Blender script: builds the scene (`build`) or renders one of its .blend files through
# Cycles or Painterly, one render per seed (`render`). It runs in the same Blender as the rest.
BUMP_SCRIPT = '''\
"""Build the bump test scene, or render it with Cycles or Painterly (embedded)."""

import argparse
import json
import math
import sys
import time
from pathlib import Path

import addon_utils
import bpy
import numpy as np

EXTENSION = "bl_ext.user_default.painterly"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["build", "render"])
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--strength", type=float, default=1.0)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--engine", type=str)
    parser.add_argument("--seeds", type=str)
    parser.add_argument("--settings", type=str)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def build(args):
    """The plane with a Checker-height Bump, an emissive quad light and an orthographic camera."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("Plane")
    mesh.from_pydata(
        [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)],
        [],
        [(0, 1, 2), (0, 2, 3)],
    )
    mesh.update()
    plane = bpy.data.objects.new("Plane", mesh)
    scene.collection.objects.link(plane)

    material = bpy.data.materials.new("Bumped")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    coords = tree.nodes.new("ShaderNodeTexCoord")
    checker = tree.nodes.new("ShaderNodeTexChecker")
    checker.inputs["Scale"].default_value = __CHECKER_SCALE__
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = args.strength
    bump.inputs["Distance"].default_value = __BUMP_DISTANCE__
    tree.links.new(coords.outputs["Generated"], checker.inputs["Vector"])
    tree.links.new(checker.outputs["Fac"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], diffuse.inputs["Normal"])
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    plane.data.materials.append(material)

    # The emissive quad: two triangles over the square of half-width __LIGHT_HALF__, centred at
    # __LIGHT_LOCATION__, facing down (normal -Z). Its Emission is one-sided.
    lx, ly, lz = __LIGHT_LOCATION__
    half = __LIGHT_HALF__
    light_corners = [
        (lx - half, ly - half, lz),
        (lx - half, ly + half, lz),
        (lx + half, ly + half, lz),
        (lx + half, ly - half, lz),
    ]
    light_mesh = bpy.data.meshes.new("Light")
    light_mesh.from_pydata(light_corners, [], [(0, 1, 2), (0, 2, 3)])
    light_mesh.update()
    light_material = bpy.data.materials.new("Light")
    light_material.use_nodes = True
    light_tree = light_material.node_tree
    for node in list(light_tree.nodes):
        light_tree.nodes.remove(node)
    light_output = light_tree.nodes.new("ShaderNodeOutputMaterial")
    emission = light_tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emission.inputs["Strength"].default_value = __LIGHT_RADIANCE__
    light_tree.links.new(emission.outputs["Emission"], light_output.inputs["Surface"])
    light_mesh.materials.append(light_material)
    light = bpy.data.objects.new("Light", light_mesh)
    scene.collection.objects.link(light)

    camera_data = bpy.data.cameras.new("Camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = __ORTHO_SCALE__
    camera = bpy.data.objects.new("Camera", camera_data)
    camera.location = (0.0, 0.0, __CAMERA_HEIGHT__)
    scene.collection.objects.link(camera)
    scene.camera = camera

    render = scene.render
    render.resolution_x = __RESOLUTION__
    render.resolution_y = __RESOLUTION__
    render.resolution_percentage = 100
    render.image_settings.file_format = "OPEN_EXR"
    render.image_settings.color_depth = "32"
    render.image_settings.color_mode = "RGBA"
    # Raw: both engines' radiance, unmapped (the convention of test_normal_map_it).
    view = scene.view_settings
    view.view_transform = "Raw"
    view.look = "None"
    view.exposure = 0.0
    view.gamma = 1.0
    args.blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.blend))


def render(args):
    """One render per seed through the engine ``args.engine``, saved as seed-NN.npy."""
    settings = json.loads(args.settings)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.engine == "painterly":
        module = addon_utils.enable(EXTENSION, default_set=True)
        if module is None:
            raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    scene.render.resolution_x = settings["resolution"]
    scene.render.resolution_y = settings["resolution"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    if args.engine == "painterly":
        scene.render.engine = "PAINTERLY"
        knobs = scene.painterly
        knobs.units = settings["units"]
        knobs.chain = settings["chain"]
        knobs.passes = settings["passes"]
        knobs.max_depth = settings["max_depth"]
        knobs.spiral_frame = settings["spiral_frame"]
        knobs.seed_per_frame = False
        knobs.threads = settings["threads"]
        knobs.bounce = settings["bounce"]
        knobs.jitter = settings["jitter"]
    else:
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = settings["samples"]
        scene.cycles.use_denoising = False
        scene.cycles.pixel_filter_type = settings["filter_type"]
        scene.cycles.filter_width = settings["filter_width"]
        scene.cycles.sample_clamp_direct = settings["clamp"]
        scene.cycles.sample_clamp_indirect = settings["clamp"]
    for seed in [int(s) for s in args.seeds.split(",")]:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        if args.engine == "painterly":
            knobs.seed = seed
        else:
            scene.cycles.seed = seed
        start = time.perf_counter()
        bpy.ops.render.render()
        elapsed = time.perf_counter() - start
        exr_path = stem.with_suffix(".exr")
        bpy.data.images["Render Result"].save_render(str(exr_path), scene=scene)
        image = bpy.data.images.load(str(exr_path))
        try:
            size = settings["resolution"]
            if tuple(image.size) != (size, size):
                raise RuntimeError(f"render is {tuple(image.size)}, not square {size}")
            flat = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
            image.pixels.foreach_get(flat)
            pixels = flat.reshape(image.size[1], image.size[0], image.channels)
        finally:
            bpy.data.images.remove(image)
        np.save(stem.with_suffix(".npy"), pixels)
        print(f"render_bump: {args.engine} seed {seed}: {elapsed:.1f} s", flush=True)


args = parse_args()
if args.command == "build":
    build(args)
else:
    render(args)
'''


def _render_script() -> str:
    """BUMP_SCRIPT with its scene constants filled in from this module's knobs."""
    replacements = {
        "__CHECKER_SCALE__": repr(CHECKER_SCALE),
        "__BUMP_DISTANCE__": repr(BUMP_DISTANCE),
        "__LIGHT_LOCATION__": repr(LIGHT_LOCATION),
        "__LIGHT_HALF__": repr(LIGHT_HALF),
        "__LIGHT_RADIANCE__": repr(LIGHT_RADIANCE),
        "__ORTHO_SCALE__": repr(ORTHO_SCALE),
        "__CAMERA_HEIGHT__": repr(CAMERA_HEIGHT),
        "__RESOLUTION__": str(RESOLUTION),
    }
    script = BUMP_SCRIPT
    for token, value in replacements.items():
        script = script.replace(token, value)
    return script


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


def _pixel(units: float) -> float:
    """The pixel coordinate of a world coordinate on the orthographic image (centre = side / 2)."""
    return RESOLUTION / 2 + units * RESOLUTION / ORTHO_SCALE


def _window(low_units: float, high_units: float) -> tuple[slice, slice]:
    """Row and column slices of the square ``[low, high]^2`` (world units), eroded by ERODE_PX.

    The square is symmetric about the centre, so the rows and columns use the same bounds.
    """
    low = math.ceil(_pixel(low_units)) + ERODE_PX
    high = math.floor(_pixel(high_units)) - ERODE_PX
    if high <= low:
        raise AssertionError(f"the eroded square [{low}, {high}) is empty; RESOLUTION too small")
    return slice(low, high), slice(low, high)


def _keys_of(directory: Path) -> list[dict[str, float]]:
    """The two keys of every render in ``directory``: the mean of each eroded square's RGB."""
    lit_rows, lit_cols = _window(-LIT_HALF_UNITS, LIT_HALF_UNITS)
    unlit_rows, unlit_cols = _window(UNLIT_INNER_UNITS, UNLIT_OUTER_UNITS)
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        rgb = np.load(path)[..., :3].astype(np.float64)
        keys.append(
            {
                "lit": float(rgb[lit_rows, lit_cols].mean()),
                "unlit": float(rgb[unlit_rows, unlit_cols].mean()),
            }
        )
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _seeds(count: int) -> str:
    return ",".join(str(seed) for seed in range(1, count + 1))


def _paired_power(
    flat: list[dict[str, float]], bumped: list[dict[str, float]]
) -> tuple[dict[str, float], dict[str, bool]]:
    """One-sided paired sign-flip test of 'flat is brighter than bumped', per key, Holm at ALPHA.

    Painterly is deterministic per (seed, pass), so the flat and bumped renders of one seed share
    their random numbers and the per-seed difference cancels the sampling noise that hides the
    bump in an independent-ensemble comparison. The direction is fixed in advance: a bump
    perturbs the normal of a diffuse surface lit from one side, and Cycles' flat-minus-bumped
    lit-square mean is positive. The exact sign-flip p-value over n = 8 pairs has minimum 1/256.
    """
    comparison = ensemble.paired_sign_flip_pvalues(flat, bumped, KEYS, "greater", alpha=ALPHA)
    return comparison.pvalues, comparison.rejected


def test_paired_power_detects_a_consistent_small_difference() -> None:
    """Eight seeds with a large shared spread and a small, consistently positive lit effect."""
    flat: list[dict[str, float]] = []
    bumped: list[dict[str, float]] = []
    for i in range(ENSEMBLE_SIZE):
        base = 1.0 + 0.01 * i
        flat.append({"lit": base + 1e-4 * (1 + 0.1 * i), "unlit": base})
        bumped.append({"lit": base, "unlit": base})
    pvalues, rejected = _paired_power(flat, bumped)
    assert pvalues["lit"] == pytest.approx(1 / 256)
    assert rejected["lit"] is True
    assert rejected["unlit"] is False


def test_paired_power_ignores_a_zero_effect() -> None:
    """Identical flat and bumped ensembles reject nothing."""
    ensemble_values = [
        {"lit": 0.5 + 0.01 * i, "unlit": 0.2 + 0.01 * i} for i in range(ENSEMBLE_SIZE)
    ]
    _, rejected = _paired_power(ensemble_values, [dict(v) for v in ensemble_values])
    assert not any(rejected.values())


@pytest.mark.slow
def test_bump_matches_cycles_and_the_flat_control_differs(tmp_path: Path) -> None:
    """Bump agrees with Cycles on both keys; the flat control differs in each engine."""
    blender = _require_blender()
    zip_path = _require_zip()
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
    _run(
        base
        + ["--command", "extension", "install-file", "-r", "user_default", "-e", str(zip_path)],
        env,
        "extension install-file",
    )

    script = tmp_path / "bump_scene.py"
    script.write_text(_render_script(), encoding="utf-8")
    scenes = {"bumped": 1.0, "flat": 0.0}
    for name, strength in scenes.items():
        _run(
            base
            + [
                "--python",
                str(script),
                "--",
                "build",
                "--blend",
                str(tmp_path / f"{name}.blend"),
                "--strength",
                str(strength),
            ],
            env,
            f"build {name}",
        )

    settings = {
        "resolution": RESOLUTION,
        "samples": cfg.CYCLES_SAMPLES,
        "clamp": cfg.CYCLES_CLAMP,
        "passes": cfg.PASSES_MAIN,
        "threads": cfg.PAINTERLY_THREADS,
        "chain": cfg.PAINTERLY_CHAIN,
        "max_depth": cfg.PAINTERLY_MAX_DEPTH,
        "spiral_frame": cfg.PAINTERLY_SPIRAL_FRAME,
        "units": cfg.PAINTERLY_UNITS,
        "bounce": BOUNCE_CYCLES,
        "jitter": PAINTERLY_JITTER,
        "filter_type": CYCLES_FILTER_TYPE,
        "filter_width": CYCLES_FILTER_WIDTH,
    }
    keys: dict[str, list[dict[str, float]]] = {}
    seconds: dict[str, float] = {}
    for name in scenes:
        for engine in ("painterly", "cycles"):
            label = f"{engine}-{name}"
            out_dir = tmp_path / label
            started = time.perf_counter()
            _run(
                base
                + [
                    "--python",
                    str(script),
                    "--",
                    "render",
                    "--blend",
                    str(tmp_path / f"{name}.blend"),
                    "--out-dir",
                    str(out_dir),
                    "--engine",
                    engine,
                    "--seeds",
                    _seeds(ENSEMBLE_SIZE),
                    "--settings",
                    json.dumps(settings),
                ],
                env,
                f"{label} renders",
            )
            seconds[label] = round(time.perf_counter() - started, 1)
            keys[label] = _keys_of(out_dir)

    key_names = list(KEYS)
    bumped_agreement = ensemble.compare_ensembles(
        keys["painterly-bumped"], keys["cycles-bumped"], key_names, alpha=ALPHA
    )
    paired_p, paired_rejected = _paired_power(keys["painterly-flat"], keys["painterly-bumped"])
    power_cycles = ensemble.compare_ensembles(
        keys["cycles-flat"], keys["cycles-bumped"], key_names, alpha=ALPHA
    )
    report = {
        "seconds": seconds,
        "min_attainable_p": bumped_agreement.min_attainable_p,
        "bumped_vs_cycles": {
            "pvalues": bumped_agreement.pvalues,
            "rejected": bumped_agreement.rejected,
        },
        "flat_vs_bumped_painterly": {
            "paired_sign_flip_pvalues": paired_p,
            "rejected": paired_rejected,
        },
        "flat_vs_bumped_cycles": {
            "pvalues": power_cycles.pvalues,
            "rejected": power_cycles.rejected,
        },
    }
    print("test_bump_it:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in bumped_agreement.rejected.items() if hit]
    assert not rejected, f"Painterly's bumped render differs from Cycles on {rejected}: {report}"
    assert any(paired_rejected.values()), (
        "the flat control does not differ from the bumped render in Painterly "
        f"(paired, same seeds): {report}"
    )
    assert any(power_cycles.rejected.values()), (
        f"the flat control does not differ from the bumped render in Cycles: {report}"
    )
