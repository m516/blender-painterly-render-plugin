# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-017: render Generated and |Position| with Cycles (two sample positions) and Painterly.

Two halves in one file, as experiment 016's ``render_matrix.py``:

- **Host** (``python render.py [stage ...]``): runs Blender once per stage and repetition, one
  process at a time. Stages: ``prepare`` (build and save every scene), ``cycles`` (variants ``C``
  and ``C_centre``, SSE4.2 kernel, two repetitions each), ``painterly`` (two repetitions, units
  "blender", plus ``facts.json``: the camera matrices, the mesh and the Generated values the
add-on
  hands the core, for ``emulate.py``).
- **Blender** (``blender -b --factory-startup --python render.py -- <mode> ...``).

``C_centre`` sets ``scene.cycles.use_pixel_jitter`` and the custom property
``override_pixel_jitter_sample = (-0.5, -0.5)``: Cycles then samples at ``(x, y) - pixel_jitter``
(``intern/cycles/kernel/camera/camera.h:466-467``), the exact pixel centre.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
GOLDEN_DIR = REPO_ROOT / "tests" / "blender_it"
OUT = HERE / "out"
MAIN = Path("/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin")
BLENDER = Path(
    os.environ.get("BLENDER", str(MAIN / ".cache/blender/blender-5.2.2-linux-x64/blender"))
)
LOG_ARGS = ["--log", "*", "--log-level", "info"]
REPETITIONS = 2
# The Cycles variants: name -> sample at the exact pixel centre.
CYCLES_VARIANTS = {"C": False, "C_centre": True}
CENTRE_JITTER = (-0.5, -0.5)
PROFILE = OUT / "profile"
EXTENSION_PACKAGE = "bl_ext.user_default.painterly"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Blender half ------------------------------------------------------------------------------


def _position_scene(baked: bool):
    """B9's plane with Texture Coordinate Object -> Vector Math ABSOLUTE -> Emission.

    Object is the hit point P mapped into object space (``svm_node_tex_coord``'s NODE_TEXCO_OBJECT),
    a function of P alone through the same vendored code in both engines; the absolute value is
    exact. (Geometry Position is not in Painterly's node table.)
    """
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    scene = golden.build(baked=baked)
    tree = scene.objects["GoldenPlane"].data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    geometry = tree.nodes.new("ShaderNodeTexCoord")
    absolute = tree.nodes.new("ShaderNodeVectorMath")
    absolute.operation = "ABSOLUTE"
    tree.links.new(geometry.outputs["Object"], absolute.inputs[0])
    emit = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(absolute.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return scene


def scene_builders() -> dict[str, object]:
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    batch14 = GOLDEN_DIR / "golden_batch_14_scenes.py"
    return {
        "gen": lambda: golden.build(),
        "gen_baked": lambda: golden.build(baked=True),
        "pos": lambda: _position_scene(False),
        "pos_baked": lambda: _position_scene(True),
        # Exploratory: N14's steepest gap scene (experiment 016: 26.06 band units).
        "magic": lambda: _load("golden_batch_14_scenes", batch14).magic_scene(),
    }


def extra_scene_builders() -> dict[str, object]:
    """The ``extra`` stage's scenes, added after the results commit (2026-11-05, the coordinator's
    note on compile flags and packed normals; README Results, "Added after the results"): N14's
    gap scenes, also baked. Their plane and camera are B9's, so their Generated input per pixel is
    ``gen``'s or ``gen_baked``'s, which the main stages measured."""
    batch14 = GOLDEN_DIR / "golden_batch_14_scenes.py"
    batch13 = GOLDEN_DIR / "golden_batch_13_scenes.py"

    def module() -> ModuleType:
        return _load("golden_batch_14_scenes", batch14)

    return {
        "magic_baked": lambda: module().magic_scene(baked=True),
        "wave_bands": lambda: module().wave_scene(),
        "wave_bands_baked": lambda: module().wave_scene(baked=True),
        "wave_rings": lambda: module().wave_rings_scene(),
        "wave_rings_baked": lambda: module().wave_rings_scene(baked=True),
        # Noise (golden_batch_13_scenes.py:noise_scene, 3D fBM at defaults).
        "noise": lambda: _load("golden_batch_13_scenes", batch13).noise_scene(),
        "noise_baked": lambda: _load("golden_batch_13_scenes", batch13).noise_scene(baked=True),
    }


def _worker_prepare(out_dir: Path, scene_set: str = "main") -> None:
    import bpy

    out_dir.mkdir(parents=True, exist_ok=True)
    builders = scene_builders() if scene_set == "main" else extra_scene_builders()
    names = []
    for name, builder in builders.items():
        builder()
        bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))
        names.append(name)
    (out_dir / "scenes.json").write_text(json.dumps(names, indent=1) + "\n", encoding="utf-8")


def _geometry_facts(scene) -> dict[str, object]:
    """What the add-on passes the core for the plane and the camera (for emulate.py)."""
    import importlib

    import numpy as np

    camera_sync = importlib.import_module(f"{EXTENSION_PACKAGE}.sync.camera")
    geometry_sync = importlib.import_module(f"{EXTENSION_PACKAGE}.sync.geometry")
    depsgraph = __import__("bpy").context.evaluated_depsgraph_get()
    raster_to_camera, camera_to_world = camera_sync._camera_matrices(
        scene.camera, depsgraph, scene.render, 64, 64
    )
    obj = scene.objects["GoldenPlane"].evaluated_get(depsgraph)
    mesh = obj.to_mesh()
    arrays = geometry_sync._mesh_arrays(mesh)
    facts = {
        "raster_to_camera": np.asarray(raster_to_camera, dtype=np.float64).tolist(),
        "camera_to_world": np.asarray(camera_to_world, dtype=np.float64).tolist(),
        "camera_matrix_world": [list(map(float, row)) for row in scene.camera.matrix_world],
        "camera_clip_start": float(scene.camera.data.clip_start),
        "camera_clip_end": float(scene.camera.data.clip_end),
        "object_matrix_world": [list(map(float, row)) for row in obj.matrix_world],
        "vertices": arrays[0].astype(np.float64).tolist(),
        "triangles": arrays[1].astype(np.int64).tolist(),
        "generated": arrays[5].astype(np.float64).tolist(),
        "texspace_location": list(map(float, mesh.texspace_location)),
        "texspace_size": list(map(float, mesh.texspace_size)),
        # The packed-normal question (README Results, "Added after the results"): a flat face
        # makes Cycles read no vertex normal.
        "polygons": len(mesh.polygons),
        "smooth_polygons": int(sum(bool(p.use_smooth) for p in mesh.polygons)),
    }
    obj.to_mesh_clear()
    return facts


def _worker_render(mode: str, scenes_dir: Path, out_dir: Path, centre: bool) -> None:
    import _cycles
    import bpy
    import numpy as np

    render = _load("render_golden", GOLDEN_DIR / "render_golden.py")
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    out_dir.mkdir(parents=True, exist_ok=True)
    names = json.loads((scenes_dir / "scenes.json").read_text(encoding="utf-8"))
    facts: dict[str, object] = {"mode": mode, "blender": bpy.app.version_string, "scenes": {}}
    first = True
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"))
        scene = bpy.context.scene
        if mode == "cycles":
            prefs = bpy.context.preferences
            prefs.experimental.use_cycles_debug = True
            prefs.view.show_developer_ui = True
            scene.cycles.debug_use_cpu_avx2 = False
            if centre:
                scene.cycles.use_pixel_jitter = True
                scene["override_pixel_jitter_sample"] = CENTRE_JITTER
            if first:
                _cycles.debug_flags_update(scene.as_pointer())
                facts["debug_use_cpu_avx2"] = bool(scene.cycles.debug_use_cpu_avx2)
            facts["scenes"][name] = {
                "use_pixel_jitter": bool(scene.cycles.use_pixel_jitter),
                "override": list(scene.get("override_pixel_jitter_sample", [])),
            }
        else:
            render.enable_extension()
            render.painterly_configure(scene)
            scene.painterly.units = "blender"
            facts["scenes"][name] = _geometry_facts(scene)
        first = False
        scene.render.filepath = str(out_dir / f"{name}-still")
        pixels = render.render_pixels(out_dir, name, scene, golden.SIZE)
        np.save(out_dir / f"{name}.npy", pixels)
        (out_dir / f"{name}-render-result.exr").unlink(missing_ok=True)
        print(f"render: {mode} {name} done", flush=True)
    (out_dir / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


def blender_main(argv: list[str]) -> int:
    if argv[:1] == ["prepare"] and len(argv) in (2, 3):
        _worker_prepare(Path(argv[1]), argv[2] if len(argv) == 3 else "main")
    elif argv[:1] == ["cycles"] and len(argv) == 4:
        _worker_render("cycles", Path(argv[1]), Path(argv[2]), argv[3] == "1")
    elif argv[:1] == ["painterly"] and len(argv) == 3:
        _worker_render("painterly", Path(argv[1]), Path(argv[2]), False)
    else:
        raise SystemExit(f"render.py: bad arguments {argv}")
    return 0


# --- Host half ---------------------------------------------------------------------------------


def run_blender(args: list[str], log: Path, env: dict[str, str] | None = None) -> None:
    cmd = [
        str(BLENDER),
        "-b",
        "--factory-startup",
        *LOG_ARGS,
        "--python-exit-code",
        "1",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        *args,
    ]
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as handle:
        proc = subprocess.run(cmd, stdout=handle, stderr=subprocess.STDOUT, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"Blender failed ({proc.returncode}); log {log}")


def host_main(stages: list[str]) -> int:
    scenes_dir = OUT / "scenes"
    for stage in stages or ["prepare", "cycles", "painterly"]:
        if stage == "prepare":
            run_blender(["prepare", str(scenes_dir)], OUT / "logs" / "prepare.log")
        elif stage == "cycles":
            for variant, centre in CYCLES_VARIANTS.items():
                for rep in range(1, REPETITIONS + 1):
                    run_blender(
                        [
                            "cycles",
                            str(scenes_dir),
                            str(OUT / f"{variant}-r{rep}"),
                            "1" if centre else "0",
                        ],
                        OUT / "logs" / f"{variant}-r{rep}.log",
                    )
        elif stage == "painterly":
            env = dict(os.environ)
            env["BLENDER_USER_RESOURCES"] = str(PROFILE)
            for rep in range(1, REPETITIONS + 1):
                run_blender(
                    ["painterly", str(scenes_dir), str(OUT / f"P-r{rep}")],
                    OUT / "logs" / f"P-r{rep}.log",
                    env,
                )
        elif stage == "extra":
            # Not part of the default stages: the extra scenes into their own directories, so the
            # main stages' renders stay as the Results measured them.
            extra_dir = OUT / "scenes_extra"
            run_blender(["prepare", str(extra_dir), "extra"], OUT / "logs" / "prepare-extra.log")
            for variant, centre in CYCLES_VARIANTS.items():
                for rep in range(1, REPETITIONS + 1):
                    run_blender(
                        [
                            "cycles",
                            str(extra_dir),
                            str(OUT / f"{variant}-extra-r{rep}"),
                            "1" if centre else "0",
                        ],
                        OUT / "logs" / f"{variant}-extra-r{rep}.log",
                    )
            env = dict(os.environ)
            env["BLENDER_USER_RESOURCES"] = str(PROFILE)
            for rep in range(1, REPETITIONS + 1):
                run_blender(
                    ["painterly", str(extra_dir), str(OUT / f"P-extra-r{rep}")],
                    OUT / "logs" / f"P-extra-r{rep}.log",
                    env,
                )
        else:
            raise SystemExit(f"render.py: no stage {stage!r}")
        print(f"render: stage {stage} done", flush=True)
    return 0


if __name__ == "__main__":
    if "--" in sys.argv:
        sys.exit(blender_main(sys.argv[sys.argv.index("--") + 1 :]))
    sys.exit(host_main(sys.argv[1:]))
