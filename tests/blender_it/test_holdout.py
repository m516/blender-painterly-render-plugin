# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The slow Painterly-vs-Cycles holdout ensemble test (V1X-HOLDOUT, ruling D7).

The scene has three planes above a diffuse wall, each with one material whose surface is one of
the nodes that Cycles does not sync or that ends the path:

- x = -3: a Holdout node, which ends the path with its emission only (black, ruling D7);
- x = 0: an EEVEE Specular BSDF, which Cycles drops with its links (its surface is unlit by Cycles);
- x = 3: Diffuse -> Shader to RGB -> Emission, where Cycles drops Shader to RGB, so the emission
  keeps its default white colour and reads 1.0.

The test renders the scene with Cycles (experiment 015's ``render_cycles.py``) and with Painterly
(``bounce = cycles``), both at 500 x 500, and compares the per-key means of the R channel over
eroded geometric masks with ``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01, Holm
over the three keys. A second check fixes the Cycles means themselves, so that a scene in which
both renderers agree on a wrong value (the grey 0.8 fallback for the Shader to RGB plane, say)
still fails.

The helpers are those of ``test_cycles_bounce.py``, loaded by path, not copied.

It is slow (eight Cycles renders and eight Painterly renders at 500 x 500), so it is marked
``slow``. It skips exactly as the other Blender tests do (``BLENDER`` unset, or no zip from
``make extension``). Run it alone with ``pytest -m slow tests/blender_it/test_holdout.py``.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from painterly_analysis import ensemble


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as the golden tests do."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helpers = _load_by_path("cycles_bounce_helpers", Path(__file__).with_name("test_cycles_bounce.py"))

cfg = helpers.cfg
EXPERIMENT = helpers.EXPERIMENT
ALPHA = helpers.ALPHA
ENSEMBLE_SIZE = helpers.ENSEMBLE_SIZE
BOUNCE_CYCLES = helpers.BOUNCE_CYCLES
PAINTERLY_RENDER_SCRIPT = helpers.PAINTERLY_RENDER_SCRIPT
# The matched pixel footprint (SPEC §7, experiment 021), from test_cycles_bounce.py.
PAINTERLY_JITTER = helpers.PAINTERLY_JITTER
CYCLES_FILTER_TYPE = helpers.CYCLES_FILTER_TYPE
CYCLES_FILTER_WIDTH = helpers.CYCLES_FILTER_WIDTH

# The three keys, and their eroded masks in pixels (rows, columns) of the 500 x 500 render. The
# planes cover columns 50..150, 200..300 and 350..450 and rows 200..300; each mask is the plane
# shrunk by 6 px on every side.
MASKS = {
    "holdout": (slice(206, 294), slice(56, 144)),
    "eevee_specular": (slice(206, 294), slice(206, 294)),
    "shader_to_rgb": (slice(206, 294), slice(356, 444)),
}
KEYS = list(MASKS)
# Cycles' means must match the expected surfaces: Holdout black, EEVEE Specular dropped (black),
# and the Shader to RGB emission default white (1.0). The 0.9 bound leaves the grey 0.8 fallback
# (what a wall-like diffuse would read) outside it.
CYCLES_HOLDOUT_MAX = 1e-6
CYCLES_EEVEE_SPECULAR_MAX = 1e-6
CYCLES_SHADER_TO_RGB_MIN = 0.9

# The Painterly-side knobs of the holdout test: 64 passes, as the card asks.
HOLDOUT_PASSES = 64
# The Cycles-side samples of the holdout test, as the card asks.
HOLDOUT_CYCLES_SAMPLES = 64

# The embedded Blender script that builds the holdout scene. RESOLUTION is substituted with
# cfg.RESOLUTION before the script is written.
HOLDOUT_SCENE_SCRIPT = '''\
"""Build the V1X-HOLDOUT scene and save it (embedded)."""

import sys
from pathlib import Path

import bpy

RESOLUTION = __RESOLUTION__
WALL_COLOUR = (0.8, 0.8, 0.8, 1.0)
PLANE_SIZE = 2.0
PLANE_Z = 2.0
PLANE_XS = {"holdout": -3.0, "eevee_specular": 0.0, "shader_to_rgb": 3.0}
LIGHT_ENERGY = 2000.0
LIGHT_SIZE = 6.0
LIGHT_LOCATION = (0.0, -8.0, 4.0)
LIGHT_ROTATION = (1.107, 0.0, 0.0)
CAMERA_LOCATION = (0.0, 0.0, 10.0)
ORTHO_SCALE = 10.0


def build_holdout(nodes, links, output):
    node = nodes.new("ShaderNodeHoldout")
    links.new(node.outputs["Holdout"], output.inputs["Surface"])


def build_eevee_specular(nodes, links, output):
    node = nodes.new("ShaderNodeEeveeSpecular")
    links.new(node.outputs["BSDF"], output.inputs["Surface"])


def build_shader_to_rgb(nodes, links, output):
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    to_rgb = nodes.new("ShaderNodeShaderToRGB")
    emission = nodes.new("ShaderNodeEmission")
    links.new(diffuse.outputs["BSDF"], to_rgb.inputs["Shader"])
    links.new(to_rgb.outputs["Color"], emission.inputs["Color"])
    links.new(emission.outputs["Emission"], output.inputs["Surface"])


def make_material(name, build):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    build(nodes, links, output)
    return material


def add_plane(name, size, location, material):
    bpy.ops.mesh.primitive_plane_add(size=size, location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.data.materials.append(material)
    return obj


def main():
    out = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    scene = bpy.context.scene
    # Delete the default objects of the factory scene.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    scene.render.engine = "CYCLES"
    scene.render.resolution_x = RESOLUTION
    scene.render.resolution_y = RESOLUTION
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"

    camera_data = bpy.data.cameras.new("Camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = ORTHO_SCALE
    camera = bpy.data.objects.new("Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = CAMERA_LOCATION
    camera.rotation_euler = (0.0, 0.0, 0.0)
    scene.camera = camera

    light_data = bpy.data.lights.new("Key", type="AREA")
    light_data.energy = LIGHT_ENERGY
    light_data.size = LIGHT_SIZE
    light = bpy.data.objects.new("Key", light_data)
    scene.collection.objects.link(light)
    light.location = LIGHT_LOCATION
    light.rotation_euler = LIGHT_ROTATION

    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    background.inputs["Strength"].default_value = 0.0
    scene.world = world

    wall_material = make_material("Wall", build_wall)
    add_plane("Wall", 12.0, (0.0, 0.0, 0.0), wall_material)

    builders = {
        "holdout": build_holdout,
        "eevee_specular": build_eevee_specular,
        "shader_to_rgb": build_shader_to_rgb,
    }
    for name, x in PLANE_XS.items():
        material = make_material(name, builders[name])
        add_plane(name, PLANE_SIZE, (x, 0.0, PLANE_Z), material)

    bpy.ops.wm.save_as_mainfile(filepath=str(out))


def build_wall(nodes, links, output):
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = WALL_COLOUR
    links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])


main()
'''


def _keys(directory: Path) -> list[dict[str, float]]:
    """The three keys of each of the ``ENSEMBLE_SIZE`` renders in ``directory`` (R channel means).

    Each render is ``seed-NN.npy`` with the pixels as (rows, columns, channels), so ``[..., 0]``
    is the R channel. The mask of each key is the eroded plane of ``MASKS``.
    """
    renders = []
    for seed in range(1, ENSEMBLE_SIZE + 1):
        path = directory / f"seed-{seed:02d}.npy"
        assert path.is_file(), f"{path} is missing"
        red = np.load(path)[..., 0].astype(np.float64)
        renders.append({key: float(red[rows, cols].mean()) for key, (rows, cols) in MASKS.items()})
    return renders


def _means(renders: list[dict[str, float]]) -> dict[str, float]:
    """The mean over the renders of each key."""
    return {key: float(np.mean([r[key] for r in renders])) for key in KEYS}


@pytest.mark.slow
def test_holdout_and_eevee_only_nodes_match_cycles(tmp_path: Path) -> None:
    """Painterly with ``bounce = cycles`` matches Cycles on the holdout scene's three keys."""
    blender = helpers._require_blender()
    zip_path = helpers._require_zip()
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

    helpers._run(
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

    # The holdout scene, built and saved by the embedded script.
    scene_script = tmp_path / "make_holdout_scene.py"
    scene_script.write_text(
        HOLDOUT_SCENE_SCRIPT.replace("__RESOLUTION__", str(cfg.RESOLUTION)), encoding="utf-8"
    )
    blend = tmp_path / "holdout.blend"
    helpers._run(
        base + ["--python", str(scene_script), "--", str(blend)],
        env,
        "holdout scene build",
    )

    # The Cycles ensemble: experiment 015's render_cycles.py, at the card's 64 samples.
    cycles_dir = tmp_path / "cycles"
    helpers._run(
        base
        + [
            "--python",
            str(EXPERIMENT / "render_cycles.py"),
            "--",
            "--blend",
            str(blend),
            "--out-dir",
            str(cycles_dir),
            "--seeds",
            helpers._seeds(ENSEMBLE_SIZE),
            "--samples",
            str(HOLDOUT_CYCLES_SAMPLES),
            "--filter-width",
            str(CYCLES_FILTER_WIDTH),
            "--filter-type",
            CYCLES_FILTER_TYPE,
        ],
        env,
        "Cycles renders",
    )
    cycles_keys = _keys(cycles_dir)

    # The Painterly ensemble: bounce = cycles, at 64 passes, the experiment's threads and chain.
    painterly_script = tmp_path / "render_painterly_bounce.py"
    painterly_script.write_text(PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    painterly_dir = tmp_path / "painterly"
    helpers._run(
        base
        + [
            "--python",
            str(painterly_script),
            "--",
            "--blend",
            str(blend),
            "--out-dir",
            str(painterly_dir),
            "--seeds",
            helpers._seeds(ENSEMBLE_SIZE),
            "--passes",
            str(HOLDOUT_PASSES),
            "--threads",
            str(cfg.PAINTERLY_THREADS),
            "--chain",
            cfg.PAINTERLY_CHAIN,
            "--max-depth",
            str(cfg.PAINTERLY_MAX_DEPTH),
            "--spiral-frame",
            cfg.PAINTERLY_SPIRAL_FRAME,
            "--units",
            cfg.PAINTERLY_UNITS,
            "--bounce",
            BOUNCE_CYCLES,
            "--jitter",
            repr(PAINTERLY_JITTER),
            "--resolution",
            str(cfg.RESOLUTION),
        ],
        env,
        "Painterly renders (bounce = cycles)",
    )
    painterly_keys = _keys(painterly_dir)

    # The decision: compare_ensembles at alpha 0.01, Holm over the three keys. Its power guard
    # raises ValueError itself when the ensembles are too small to reject, so it is not caught.
    result = ensemble.compare_ensembles(painterly_keys, cycles_keys, KEYS, alpha=ALPHA)
    painterly_means = _means(painterly_keys)
    cycles_means = _means(cycles_keys)
    report = {
        "painterly_means": painterly_means,
        "cycles_means": cycles_means,
        "pvalues": result.pvalues,
        "rejected": result.rejected,
        "min_attainable_p": result.min_attainable_p,
    }
    print("test_holdout:", json.dumps(report, indent=2, sort_keys=True))

    rejected = [key for key, hit in result.rejected.items() if hit]
    assert not rejected, (
        f"bounce = cycles differs from Cycles on {rejected}; "
        f"painterly means {painterly_means}, cycles means {cycles_means}"
    )

    # The test can fail on a tie too: the Cycles means must be the expected surfaces.
    assert cycles_means["holdout"] < CYCLES_HOLDOUT_MAX, f"Cycles holdout mean: {cycles_means}"
    assert cycles_means["eevee_specular"] < CYCLES_EEVEE_SPECULAR_MAX, (
        f"Cycles eevee_specular mean: {cycles_means}"
    )
    assert cycles_means["shader_to_rgb"] > CYCLES_SHADER_TO_RGB_MIN, (
        f"Cycles shader_to_rgb mean: {cycles_means}"
    )
