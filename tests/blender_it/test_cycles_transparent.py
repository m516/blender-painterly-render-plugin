# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of transparent bounces in ``bounce = cycles`` (V1X-TRANSPDEPTH, SPEC §6).

The scene is built here, not taken from an experiment: a constant world (strength 1, grey 0.8), a
diffuse wall (grey 0.6) at z = 0 filling an orthographic view, and three parallel planes of
Transparent BSDF (tint 0.8) at z = 1, 2 and 3, in front of the wall and toward the camera. The
camera looks straight down the axis, so every pixel sees the wall through the stack.

Painterly with ``bounce = cycles``, ``max_depth = 4`` and ``transparent_max_depth = 8`` must reach
the wall through the three sheets: a transparent vertex counts against ``transparent_max_depth``
and not against ``max_depth``. Cycles at Max Bounces 4 and Transparent Max Bounces 8 (clamp 0) is
the reference. The key is the mean of the wall's central crop, eroded once. The decision is
``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01 with Holm over the one key, with
``ENSEMBLE_SIZE`` renders on each side (seeds 1 to 8). Its power guard raises rather than passes
when the design cannot reject.

Two claims are tested, and both can fail:

- no key is rejected for ``bounce = cycles``;
- the key is rejected for ``bounce = smallpaint`` with ``max_depth = 2``: the three sheets exhaust
  that budget, so the wall is unreachable (SPEC §6), and the test has the power to see it.

It is slow (sixteen Painterly renders of 128 x 128 at 256 passes, and eight Cycles renders), so it
is marked ``slow``. It skips exactly as ``test_cycles_bounce.py`` does (``BLENDER`` unset, or no zip
from ``make extension``). Run it alone with ``pytest -m slow`` on this file.
"""

from __future__ import annotations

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
BOUNCE_CYCLES = "cycles"
BOUNCE_SMALLPAINT = "smallpaint"
# The family-wise level of the decision (the same as the bounce test and experiment 015).
ALPHA = 0.01
# Renders per ensemble, on each side. The card's n = m = 8 (seeds 1 to 8 of each renderer).
ENSEMBLE_SIZE = 8
RESOLUTION = 128
KEY = "wall_through_stack"
# The Painterly settings that are not under test (those of experiment 015, its cfg.PAINTERLY_*).
PASSES = 256
THREADS = 8
CHAIN = "row"
SPIRAL_FRAME = "camera"
UNITS = "blender"
PAINTERLY_MAX_DEPTH = 4
PAINTERLY_TRANSPARENT_MAX_DEPTH = 8
SMALLPAINT_MAX_DEPTH = 2
# The Cycles reference: 512 samples, Max Bounces 4, Transparent Max Bounces 8, clamp 0.
CYCLES_SAMPLES = 512
CYCLES_MAX_BOUNCES = 4
CYCLES_TRANSPARENT_MAX_BOUNCES = 8
CYCLES_CLAMP = 0.0
# The matched pixel footprint (SPEC §7, experiment 021), as in test_cycles_select.py: Painterly's
# jitter is 0.5/F (the whole pixel) and Cycles' pixel filter is a box of width 1 px.
PAINTERLY_JITTER = 0.5 / RESOLUTION
CYCLES_FILTER_TYPE = "BOX"
CYCLES_FILTER_WIDTH = 1.0

# The embedded Blender script that builds the scene and saves it as a .blend. It runs in the same
# Blender as the renders, with --factory-startup.
BUILD_SCENE_SCRIPT = '''\
"""Build the wall-behind-three-sheets scene of the transparent-depth test (embedded)."""

import sys
from pathlib import Path

import bpy

RESOLUTION = {resolution}
WALL_GREY = 0.6
WORLD_GREY = 0.8
SHEET_TINT = 0.8
SHEET_Z = (1.0, 2.0, 3.0)
CAMERA_Z = 5.0
ORTHO_SCALE = 4.0
PLANE_SIZE = 10.0


def clear_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def world():
    scene = bpy.context.scene
    world = bpy.data.worlds.new("TransparentWorld")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (WORLD_GREY, WORLD_GREY, WORLD_GREY, 1.0)
    background.inputs["Strength"].default_value = 1.0
    scene.world = world


def diffuse_material(name, grey):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    bsdf = nodes.new("ShaderNodeBsdfDiffuse")
    bsdf.inputs["Color"].default_value = (grey, grey, grey, 1.0)
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return mat


def transparent_material(name, tint):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    bsdf = nodes.new("ShaderNodeBsdfTransparent")
    bsdf.inputs["Color"].default_value = (tint, tint, tint, 1.0)
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return mat


def plane(name, z, material):
    bpy.ops.mesh.primitive_plane_add(size=PLANE_SIZE, location=(0.0, 0.0, z))
    obj = bpy.context.active_object
    obj.name = name
    obj.data.materials.append(material)
    return obj


def camera():
    scene = bpy.context.scene
    data = bpy.data.cameras.new("TransparentCamera")
    data.type = "ORTHO"
    data.ortho_scale = ORTHO_SCALE
    obj = bpy.data.objects.new("TransparentCamera", data)
    obj.location = (0.0, 0.0, CAMERA_Z)
    scene.collection.objects.link(obj)
    scene.camera = obj


def main():
    out = Path(sys.argv[sys.argv.index("--") + 1])
    clear_scene()
    scene = bpy.context.scene
    world()
    wall = diffuse_material("TransparentWall", WALL_GREY)
    sheet = transparent_material("TransparentSheet", SHEET_TINT)
    plane("Wall", 0.0, wall)
    for index, z in enumerate(SHEET_Z):
        plane(f"Sheet{{index}}", z, sheet)
    camera()
    scene.render.resolution_x = RESOLUTION
    scene.render.resolution_y = RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))


main()
'''

# The embedded Blender script that renders the scene with Cycles, one render per seed. Its settings
# are the card's: Max Bounces and Transparent Max Bounces are set separately.
CYCLES_RENDER_SCRIPT = '''\
"""Render one .blend with Cycles, one render per seed (embedded)."""

import argparse
import sys
from pathlib import Path

import bpy
import numpy as np


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seeds", type=str, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--max-bounces", type=int, required=True)
    parser.add_argument("--transparent-max-bounces", type=int, required=True)
    parser.add_argument("--clamp", type=float, required=True)
    parser.add_argument("--filter-type", type=str, required=True)
    parser.add_argument("--filter-width", type=float, required=True)
    parser.add_argument("--resolution", type=int, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def configure(scene, args):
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
    c.transparent_max_bounces = args.transparent_max_bounces
    c.sample_clamp_direct = args.clamp
    c.sample_clamp_indirect = args.clamp


def main():
    args = parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False)
    scene = bpy.context.scene
    configure(scene, args)
    for seed in seeds:
        stem = args.out_dir / f"seed-{seed:02d}"
        if stem.with_suffix(".npy").exists():
            continue
        scene.cycles.seed = seed
        bpy.ops.render.render()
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
        print(f"render_cycles_transparent: seed {seed} done", flush=True)


main()
'''

# The embedded Blender script that renders the scene with Painterly, one render per seed. It is the
# bounce test's script, with the transparent depth knob added.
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
    parser.add_argument("--transparent-max-depth", type=int, required=True)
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
    s.transparent_max_depth = args.transparent_max_depth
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
        print(
            f"render_painterly_transparent: {args.bounce} seed {seed}: {elapsed:.1f} s",
            flush=True,
        )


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


def _run(cmd: list[str], env: dict[str, str], what: str) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` and fail with its output when it exits non-zero."""
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(
            f"{what} failed with status {proc.returncode}: {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
        )
    return proc


def _erode(mask):
    """One iteration of binary erosion with the 4-neighbour cross (as ``test_cycles_bounce``)."""
    import jax.numpy as jnp

    p = jnp.pad(mask, 1, constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _wall_mask() -> np.ndarray:
    """The central 50% crop of the image, eroded once: the pixels that see the wall."""
    import jax.numpy as jnp

    crop = np.zeros((RESOLUTION, RESOLUTION), dtype=bool)
    crop[RESOLUTION // 4 : 3 * RESOLUTION // 4, RESOLUTION // 4 : 3 * RESOLUTION // 4] = True
    return np.asarray(_erode(jnp.asarray(crop)))


def _keys_of(directory: Path, mask: np.ndarray) -> list[dict[str, float]]:
    """The key of every render in ``directory``: the mean grey level under the mask."""
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        grey = np.load(path)[..., :3].astype(np.float64).mean(axis=-1)
        keys.append({KEY: float(np.sum(grey * mask) / np.sum(mask))})
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _seeds(count: int) -> str:
    return ",".join(str(seed) for seed in range(1, count + 1))


@pytest.fixture(scope="module")
def ensembles(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Render the scene once and return the keys of the Cycles and the two Painterly ensembles."""
    blender = _require_blender()
    zip_path = _require_zip()
    root = tmp_path_factory.mktemp("transparent")
    env = dict(os.environ)
    # One isolated Blender profile for this test, so the install touches no user directory.
    user_resources = root / "blender-user"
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

    # The scene: the wall, the three sheets and the camera, written by the embedded build script.
    build = root / "build_transparent_scene.py"
    build.write_text(BUILD_SCENE_SCRIPT.format(resolution=RESOLUTION), encoding="utf-8")
    scene_blend = root / "scene" / "transparent.blend"
    _run(
        base + ["--python", str(build), "--", str(scene_blend)],
        env,
        "scene build",
    )

    # The Cycles ensemble: the reference, one seed per render.
    cycles_script = root / "render_cycles_transparent.py"
    cycles_script.write_text(CYCLES_RENDER_SCRIPT, encoding="utf-8")
    cycles_dir = root / "cycles"
    started = time.perf_counter()
    _run(
        base
        + [
            "--python",
            str(cycles_script),
            "--",
            "--blend",
            str(scene_blend),
            "--out-dir",
            str(cycles_dir),
            "--seeds",
            _seeds(ENSEMBLE_SIZE),
            "--samples",
            str(CYCLES_SAMPLES),
            "--max-bounces",
            str(CYCLES_MAX_BOUNCES),
            "--transparent-max-bounces",
            str(CYCLES_TRANSPARENT_MAX_BOUNCES),
            "--clamp",
            str(CYCLES_CLAMP),
            "--filter-type",
            CYCLES_FILTER_TYPE,
            "--filter-width",
            str(CYCLES_FILTER_WIDTH),
            "--resolution",
            str(RESOLUTION),
        ],
        env,
        "Cycles renders",
    )
    cycles_seconds = time.perf_counter() - started

    # The two Painterly ensembles: bounce = cycles (the knob under test), and bounce = smallpaint
    # with max_depth 2 (the power check: the three sheets exhaust that budget).
    painterly_script = root / "render_painterly_transparent.py"
    painterly_script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    settings = {
        BOUNCE_CYCLES: PAINTERLY_MAX_DEPTH,
        BOUNCE_SMALLPAINT: SMALLPAINT_MAX_DEPTH,
    }
    painterly_dirs: dict[str, Path] = {}
    painterly_seconds: dict[str, float] = {}
    for bounce, max_depth in settings.items():
        out_dir = root / f"painterly-{bounce}"
        painterly_dirs[bounce] = out_dir
        started = time.perf_counter()
        _run(
            base
            + [
                "--python",
                str(painterly_script),
                "--",
                "--blend",
                str(scene_blend),
                "--out-dir",
                str(out_dir),
                "--seeds",
                _seeds(ENSEMBLE_SIZE),
                "--passes",
                str(PASSES),
                "--threads",
                str(THREADS),
                "--chain",
                CHAIN,
                "--max-depth",
                str(max_depth),
                "--transparent-max-depth",
                str(PAINTERLY_TRANSPARENT_MAX_DEPTH),
                "--spiral-frame",
                SPIRAL_FRAME,
                "--units",
                UNITS,
                "--bounce",
                bounce,
                "--jitter",
                repr(PAINTERLY_JITTER),
                "--resolution",
                str(RESOLUTION),
            ],
            env,
            f"Painterly renders ({bounce})",
        )
        painterly_seconds[bounce] = time.perf_counter() - started

    mask = _wall_mask()
    return {
        "cycles": _keys_of(cycles_dir, mask),
        "cycles_seconds": cycles_seconds,
        BOUNCE_CYCLES: _keys_of(painterly_dirs[BOUNCE_CYCLES], mask),
        BOUNCE_SMALLPAINT: _keys_of(painterly_dirs[BOUNCE_SMALLPAINT], mask),
        "painterly_seconds": painterly_seconds,
    }


def _report(label: str, painterly: list[dict], cycles: list[dict], seconds: float) -> dict:
    """Print the runtime and the Painterly / Cycles mean ratio of the key, and return them."""
    painterly_mean = float(np.mean([run[KEY] for run in painterly]))
    cycles_mean = float(np.mean([run[KEY] for run in cycles]))
    ratio = painterly_mean / cycles_mean if cycles_mean else float("nan")
    print(
        f"test_cycles_transparent: {label}: runtime {seconds:.1f} s; {KEY}: "
        f"painterly mean {painterly_mean:.6f}, cycles mean {cycles_mean:.6f}, "
        f"ratio {ratio:.4f}",
        flush=True,
    )
    return {"painterly_mean": painterly_mean, "cycles_mean": cycles_mean, "ratio": ratio}


@pytest.mark.slow
def test_cycles_transparent_not_rejected(ensembles: dict) -> None:
    """``bounce = cycles`` with ``transparent_max_depth`` 8 reaches the wall like Cycles does."""
    cycles_keys = ensembles["cycles"]
    painterly_keys = ensembles[BOUNCE_CYCLES]
    summary = _report(
        BOUNCE_CYCLES,
        painterly_keys,
        cycles_keys,
        ensembles["painterly_seconds"][BOUNCE_CYCLES],
    )
    result = ensemble.compare_ensembles(painterly_keys, cycles_keys, [KEY], alpha=ALPHA)
    print(
        "test_cycles_transparent: not_rejected:",
        {"pvalues": result.pvalues, "min_attainable_p": result.min_attainable_p},
        {"ratio": summary["ratio"], "cycles_seconds": round(ensembles["cycles_seconds"], 1)},
        flush=True,
    )
    rejected = [key for key, hit in result.rejected.items() if hit]
    assert not rejected, (
        f"bounce = cycles differs from Cycles on {rejected}: pvalues {result.pvalues}, "
        f"summary {summary}"
    )


@pytest.mark.slow
def test_smallpaint_max_depth_2_rejected(ensembles: dict) -> None:
    """``bounce = smallpaint`` with ``max_depth`` 2 cannot reach the wall, so it is rejected."""
    cycles_keys = ensembles["cycles"]
    painterly_keys = ensembles[BOUNCE_SMALLPAINT]
    summary = _report(
        f"{BOUNCE_SMALLPAINT} max_depth {SMALLPAINT_MAX_DEPTH}",
        painterly_keys,
        cycles_keys,
        ensembles["painterly_seconds"][BOUNCE_SMALLPAINT],
    )
    result = ensemble.compare_ensembles(painterly_keys, cycles_keys, [KEY], alpha=ALPHA)
    print(
        "test_smallpaint_max_depth_2_rejected:",
        {"pvalues": result.pvalues, "min_attainable_p": result.min_attainable_p},
        {"ratio": summary["ratio"]},
        flush=True,
    )
    rejected = [key for key, hit in result.rejected.items() if hit]
    assert rejected, f"bounce = smallpaint with max_depth 2 is not rejected: {summary}"
