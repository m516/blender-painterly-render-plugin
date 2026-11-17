# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The statistical test of the lobe normal (V1X-LOBENORMAL, SPEC §6, "Lobe normal", R1).

The scene: one diffuse plane, lit by an emissive square above it, seen by one camera. The plane's
Diffuse BSDF has its Normal input linked to a Vector Math output that holds a constant tilted
vector (0.6, 0, 0.8), so the shading normal of every bounce is tilted towards +x. The untilted
scene is the same scene with the Normal input unlinked.

Two decisions are made, both by ``painterly_analysis.ensemble.compare_ensembles`` at alpha 0.01,
Holm-corrected over the three keys (the plane's eroded mask mean, and its left and right halves):

- ``bounce = cycles`` on the tilted scene is Cycles-consistent: no key is rejected against eight
  Cycles renders of the tilted scene (the claim that the lobe normal is used by the bounce);
- the power checks, both of which must reject: the untilted render (which is what a mutant that
  ignores the lobe normal produces on the tilted scene) is rejected against the tilted Cycles
  ensemble, and the tilted Painterly ensemble is rejected against the untilted one.

Deviations from the card, recorded here so the reader can check them:

- The card says "a point light". Spec §5 and §7 (docs/spec.md:326) say a ghost point light does not
  follow Cycles' inverse-square falloff, so a point light would not be compared like with like. The
  light is an emissive square (Emission, strength 100, the emitter strength of experiment 015),
  which both renderers see the same way.
- The resolution is experiment 015's 500 x 500 (``cfg.RESOLUTION``): ``render_cycles.py`` forces
  it, so the Painterly renders use it too.

Everything else is the experiment 015 procedure: its Cycles settings (``exp_config``, except the
matched pixel footprint of SPEC §7, experiment 021), its ``render_cycles.py``, its eroded-mask
keys, and ``PAINTERLY_RENDER_SCRIPT`` (the render script of ``test_cycles_bounce.py``, loaded by
path). The ensembles are ``ENSEMBLE_SIZE`` renders on each side
(seeds 1 to 8), with Painterly at ``PASSES_MAIN`` passes and Cycles at 512 samples, Clamp 0.

It is slow, marked ``slow``, and skips exactly as the other Blender tests do (``BLENDER`` unset, or
no zip from ``make extension``). Run it alone with
``pytest -m slow tests/blender_it/test_lobe_normal.py``.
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
from painterly_analysis import ensemble

REPO_ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
# The Cycles and Painterly renderers, their settings and the render script, shared with
# test_cycles_bounce.py (loaded by path, as the golden tests load their scene modules).
CYCLE_TEST = HERE / "test_cycles_bounce.py"
RENDER_CYCLES = REPO_ROOT / "experiments" / "015-2026-11-04-cycles-bounce" / "render_cycles.py"
# The extension's module name once `extension install-file -r user_default` installed it.
EXTENSION_MODULE = "bl_ext.user_default.painterly"
# The lobe normal is the bounce's business: the decision is made for bounce = cycles only.
BOUNCE = "cycles"
# The family-wise level of the decision (alpha = 0.01, Holm over the keys; experiment 015).
ALPHA = 0.01
# Renders per ensemble, on each side (seeds 1 to 8, as the card asks).
ENSEMBLE_SIZE = 8
# The tilt of the plane's Normal input: a unit vector, 36.9 degrees from +z towards +x.
TILT = (0.6, 0.0, 0.8)
PLANE_SIZE = 4.0
LIGHT_SIZE = 1.0
LIGHT_HEIGHT = 4.0
LIGHT_STRENGTH = 100.0
CAMERA_LOCATION = (0.0, -4.0, 2.0)
# The labels of the mask render: the plane is 1, the light 5 and the background 0.
PLANE_LABEL = 1
LIGHT_LABEL = 5
MASK_LABEL_SEED = 1
# The keys: the plane's eroded mask mean, and the mean on its left and right halves (x < 0, x >= 0).
KEYS = ("plane", "plane.left", "plane.right")

# The embedded Blender script that builds the three scenes: the tilted plane, the untilted plane,
# and the label scene of the masks. It is written to the test's tmp directory and run by Blender.
BUILD_SCENE_SCRIPT = '''\
"""Build the lobe-normal scenes (embedded): tilted.blend, untilted.blend and labels.blend."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

TILT = (0.6, 0.0, 0.8)
PLANE_SIZE = 4.0
LIGHT_SIZE = 1.0
LIGHT_HEIGHT = 4.0
LIGHT_STRENGTH = 100.0
CAMERA_LOCATION = (0.0, -4.0, 2.0)
# Experiment 015's cfg.RESOLUTION, which render_cycles.py forces on every render.
RESOLUTION = 500
PLANE_LABEL = 1
LIGHT_LABEL = 5


def emission_material(name, strength):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emission.inputs["Strength"].default_value = strength
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material


def plane_material(tilted):
    material = bpy.data.materials.new("plane")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (0.5, 0.5, 0.5, 1.0)
    if tilted:
        vmath = tree.nodes.new("ShaderNodeVectorMath")
        vmath.operation = "ADD"
        vmath.inputs[0].default_value = TILT
        vmath.inputs[1].default_value = (0.0, 0.0, 0.0)
        tree.links.new(vmath.outputs["Vector"], diffuse.inputs["Normal"])
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    return material


def quad(name, half, z, up, material, ccw):
    """A square in the plane z, facing +z when ``up`` (its winding is counter-clockwise from +z)."""
    mesh = bpy.data.meshes.new(name)
    verts = [(-half, -half, z), (half, -half, z), (half, half, z), (-half, half, z)]
    face = [0, 1, 2, 3] if up == ccw else [0, 3, 2, 1]
    mesh.from_pydata(verts, [], [face])
    mesh.materials.append(material)
    mesh.validate()
    return mesh


def build(path, tilted, labels):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.world = None
    scene.render.resolution_x = RESOLUTION
    scene.render.resolution_y = RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"

    if labels:
        plane_mat = emission_material("label_plane", float(PLANE_LABEL))
        light_mat = emission_material("label_light", float(LIGHT_LABEL))
    else:
        plane_mat = plane_material(tilted)
        light_mat = emission_material("light", LIGHT_STRENGTH)
    plane = bpy.data.objects.new(
        "plane", quad("plane", PLANE_SIZE / 2.0, 0.0, True, plane_mat, True)
    )
    scene.collection.objects.link(plane)
    light = bpy.data.objects.new(
        "light",
        quad("light", LIGHT_SIZE / 2.0, LIGHT_HEIGHT, False, light_mat, True),
    )
    scene.collection.objects.link(light)

    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    camera.location = CAMERA_LOCATION
    direction = Vector((0.0, 0.0, 0.0)) - Vector(CAMERA_LOCATION)
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(camera)
    scene.camera = camera

    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=False)


def main():
    out = Path(sys.argv[sys.argv.index("--") + 1])
    out.mkdir(parents=True, exist_ok=True)
    build(out / "tilted.blend", tilted=True, labels=False)
    build(out / "untilted.blend", tilted=False, labels=False)
    build(out / "labels.blend", tilted=False, labels=True)


main()
'''


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, as the golden tests do."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# test_cycles_bounce.py holds the shared helpers and the experiment's pre-registered constants.
cb = _load_by_path("test_cycles_bounce", CYCLE_TEST)
cfg = cb.cfg
# The side of the square render: experiment 015's, which render_cycles.py forces.
RESOLUTION = cfg.RESOLUTION
# The matched pixel footprint (SPEC §7, experiment 021), from test_cycles_bounce.py: Painterly's
# jitter 0.5/F and Cycles' box of width 1 px. The mask render keeps the experiment's filter.
PAINTERLY_JITTER = cb.PAINTERLY_JITTER
CYCLES_FILTER_TYPE = cb.CYCLES_FILTER_TYPE
CYCLES_FILTER_WIDTH = cb.CYCLES_FILTER_WIDTH


def _erode(mask: np.ndarray) -> np.ndarray:
    """One iteration of binary erosion with the 4-neighbour cross (experiment 015's erode)."""
    p = np.pad(mask, 1, constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _masks(labels_dir: Path) -> dict[str, np.ndarray]:
    """The eroded plane mask and its left and right halves, from the label render."""
    labels = np.round(np.load(labels_dir / f"seed-{MASK_LABEL_SEED:02d}.npy")[..., 0])
    plane = labels.astype(np.int64) == PLANE_LABEL
    for _ in range(cfg.MASK_ERODE_ITERATIONS):
        plane = _erode(plane)
    columns = np.arange(plane.shape[1])
    left = plane & (columns < plane.shape[1] // 2)[None, :]
    right = plane & (columns >= plane.shape[1] // 2)[None, :]
    masks = {"plane": plane, "plane.left": left, "plane.right": right}
    for name, mask in masks.items():
        assert mask.any(), f"the {name} mask is empty: the plane is not in the frame"
    return masks


def _keys_of(directory: Path, masks: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """The keys of every render in ``directory``: the mean of the RGB mean over each mask."""
    keys = []
    for path in sorted(directory.glob("seed-*.npy"))[:ENSEMBLE_SIZE]:
        value = np.load(path)[..., :3].astype(np.float64).mean(axis=-1)
        keys.append({name: float(value[mask].mean()) for name, mask in masks.items()})
    assert len(keys) == ENSEMBLE_SIZE, f"{directory}: {len(keys)} renders, not {ENSEMBLE_SIZE}"
    return keys


def _rejected(result: ensemble.Comparison) -> list[str]:
    return [key for key, hit in result.rejected.items() if hit]


@pytest.mark.slow
def test_lobe_normal_matches_cycles_and_power_rejects_the_untilted(tmp_path: Path) -> None:
    """bounce = cycles uses the lobe normal: Cycles-consistent tilted, rejected untilted."""
    blender = cb._require_blender()
    zip_path = cb._require_zip()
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
    cb._run(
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

    scenes = tmp_path / "scenes"
    build_script = tmp_path / "build_scenes.py"
    build_script.write_text(BUILD_SCENE_SCRIPT, encoding="utf-8")
    cb._run(
        base + ["--python", str(build_script), "--", str(scenes)],
        env,
        "build_scenes.py",
    )

    labels_dir = tmp_path / "labels"
    cb._run(
        base
        + [
            "--python",
            str(RENDER_CYCLES),
            "--",
            "--blend",
            str(scenes / "labels.blend"),
            "--out-dir",
            str(labels_dir),
            "--seeds",
            str(MASK_LABEL_SEED),
            "--samples",
            str(cfg.MASK_SAMPLES),
            "--filter-width",
            str(cfg.MASK_FILTER_WIDTH),
            "--max-bounces",
            str(cfg.MASK_MAX_BOUNCES),
        ],
        env,
        "label render",
    )
    masks = _masks(labels_dir)

    # The Cycles ensemble of the tilted scene: the experiment's settings (cfg.CYCLES_*).
    cycles_dir = tmp_path / "cycles-tilted"
    started = time.perf_counter()
    cb._run(
        base
        + [
            "--python",
            str(RENDER_CYCLES),
            "--",
            "--blend",
            str(scenes / "tilted.blend"),
            "--out-dir",
            str(cycles_dir),
            "--seeds",
            cb._seeds(ENSEMBLE_SIZE),
            "--samples",
            str(cfg.CYCLES_SAMPLES),
            "--filter-width",
            str(CYCLES_FILTER_WIDTH),
            "--max-bounces",
            str(cfg.CYCLES_MAX_BOUNCES),
            "--clamp",
            str(cfg.CYCLES_CLAMP),
            "--filter-type",
            CYCLES_FILTER_TYPE,
        ],
        env,
        "Cycles renders (tilted)",
    )
    cycles_seconds = time.perf_counter() - started
    cycles_keys = _keys_of(cycles_dir, masks)

    # The two Painterly ensembles at bounce = cycles: the tilted scene (the claim) and the
    # untilted scene (the stand-in for a mutant that ignores the lobe normal: on the tilted scene
    # such a mutant bounces about the hit normal, as the untilted plane does).
    script = tmp_path / "render_painterly_bounce.py"
    script.write_text(cb.PAINTERLY_RENDER_SCRIPT, encoding="utf-8")
    painterly_keys: dict[str, list[dict[str, float]]] = {}
    painterly_seconds: dict[str, float] = {}
    for label, blend in (("tilted", "tilted.blend"), ("untilted", "untilted.blend")):
        out_dir = tmp_path / f"painterly-{label}"
        started = time.perf_counter()
        cb._run(
            base
            + [
                "--python",
                str(script),
                "--",
                "--blend",
                str(scenes / blend),
                "--out-dir",
                str(out_dir),
                "--seeds",
                cb._seeds(ENSEMBLE_SIZE),
                "--passes",
                str(cfg.PASSES_MAIN),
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
                BOUNCE,
                "--jitter",
                repr(PAINTERLY_JITTER),
                "--resolution",
                str(RESOLUTION),
            ],
            env,
            f"Painterly renders ({label})",
        )
        painterly_seconds[label] = time.perf_counter() - started
        painterly_keys[label] = _keys_of(out_dir, masks)

    keys = list(KEYS)
    # The claim: the tilted Painterly ensemble is Cycles-consistent (no key rejected).
    claim = ensemble.compare_ensembles(painterly_keys["tilted"], cycles_keys, keys, alpha=ALPHA)
    # The power checks: the tilted and untilted Painterly ensembles differ; and a render that
    # ignores the lobe normal (the untilted one) is rejected against the tilted Cycles ensemble.
    tilt_effect = ensemble.compare_ensembles(
        painterly_keys["tilted"], painterly_keys["untilted"], keys, alpha=ALPHA
    )
    mutant = ensemble.compare_ensembles(painterly_keys["untilted"], cycles_keys, keys, alpha=ALPHA)
    report = {
        "cycles_seconds": round(cycles_seconds, 1),
        "painterly_seconds": {k: round(v, 1) for k, v in painterly_seconds.items()},
        "min_attainable_p": claim.min_attainable_p,
        "pvalues": {
            "tilted_vs_cycles": claim.pvalues,
            "tilted_vs_untilted": tilt_effect.pvalues,
            "untilted_vs_cycles": mutant.pvalues,
        },
        "rejected": {
            "tilted_vs_cycles": _rejected(claim),
            "tilted_vs_untilted": _rejected(tilt_effect),
            "untilted_vs_cycles": _rejected(mutant),
        },
    }
    print("test_lobe_normal:", json.dumps(report, indent=2, sort_keys=True))

    assert not _rejected(claim), f"tilted bounce = cycles differs from Cycles: {report}"
    assert _rejected(tilt_effect), (
        f"the tilt does not change the render beyond the spread: {report}"
    )
    assert _rejected(mutant), (
        f"an untilted render (a lobe normal ignored) is not rejected: {report}"
    )
