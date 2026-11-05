# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-016: render every scene with both Cycles kernels and with the three Painterly builds.

Two halves in one file:

- **Host** (``python render_matrix.py [stage ...]``, the project venv): runs Blender once per
  stage and repetition, each call under the host wrapper's build-slot loop (``make.sh``), and
  writes the logs next to the renders under ``out/``. Stages, in order:

  1. ``prepare``: one Blender builds every scene of :func:`scene_builders` and saves it as
     ``out/scenes/<scene>.blend``, so every render below reads the same file.
  2. ``cycles``: for each reference (``C_avx2``: ``debug_use_cpu_avx2 = True``; ``C_sse42``:
     ``False``) and each of ``REPETITIONS`` repetitions, one Blender opens every ``.blend`` and
     renders it with Cycles. The process's log keeps Cycles' info-level line
     ``Using <uarch> CPU kernels.`` (``device/cpu/device_impl.cpp:51-52``).
  3. ``painterly``: for each build (``P0``, ``P1``, ``P2``) and repetition, one Blender with that
     build's fresh profile (``out/<build>/profile``, from ``build_variants.sh``) opens every
     ``.blend`` and renders it with the installed extension at ``render_golden.PAINTERLY_KNOBS``.

- **Blender** (``blender -b --factory-startup --python render_matrix.py -- <mode> ...``): the
  ``prepare``, ``cycles`` and ``painterly`` workers.

Cycles fixes its CPU kernels once per process, in a function-local static
(``intern/cycles/device/device.cpp:515-520``), when the first CPU device is made. The add-on makes
the session (``engine.create``) before it syncs the debug flags (``engine.reset``,
``blender/addon/__init__.py:61-71``), and syncs them only with the Cycles-debug and developer-UI
preferences on (``blender/addon/engine.py:126-130``). The ``cycles`` worker therefore sets those two
preferences and ``scene.cycles.debug_use_cpu_avx2``, and calls ``_cycles.debug_flags_update`` before
its first render; the log line then names the kernel that ran.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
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

# The host wrapper's slots (make.sh): PAINTERLY_SLOTS slot files, the shared GPU lock, and its
# low CPU and IO priority. A slot is held for one Blender process.
SLOT_DIR = Path("/home/ai/.cache/painterly-slots")
SLOTS = int(os.environ.get("PAINTERLY_SLOTS", "2"))
SLOT_POLL_SECONDS = 5
GPU_LOCK = "/home/ai/.cache/adp/gpu.lock"
PRIORITY = ["nice", "-n", "10", "ionice", "-c3", "flock", "-s", GPU_LOCK]

# Cycles' info-level log, which carries "Using <uarch> CPU kernels." (Blender 5.2.2 `--help`).
LOG_ARGS = ["--log", "cycles", "--log-level", "info"]
KERNEL_LINE = "CPU kernels."

# The Method's determinism check: every value is rendered twice.
REPETITIONS = 2
REFERENCES = {"C_avx2": True, "C_sse42": False}
BUILDS = ("P0", "P1", "P2")

# The constant input of the node scenes (Method): Generated * 0 + CONSTANT_VECTOR.
CONSTANT_VECTOR = (0.25, 0.5, 0.75)
# The scenes' Emission Strength, as the batch scenes have it (golden_batch_13/14_scenes.py:
# EMISSION_STRENGTH): every output used here lies in [0, 1], so the radiance is at most 0.5.
EMISSION_STRENGTH = 0.5
# Magic and Wave at the batch scenes' parameters (golden_batch_14_scenes.py:MAGIC_*, WAVE_SCALE).
MAGIC_DEPTH = 3
MAGIC_SCALE = 4.0
WAVE_SCALE = 1.0
# The Math ADD control: the constant's x (DOT_PRODUCT with the x axis), plus MATH_ADDEND. Every
# step is exact in float32 (0.25 * 1 + 0.5 * 0 + 0.75 * 0 = 0.25; 0.25 + 0.25 = 0.5), with or
# without contraction or reciprocal-math, so any difference would be the harness's.
X_AXIS = (1.0, 0.0, 0.0)
MATH_ADDEND = 0.25

# The pre-registered scenes: five nodes and two controls, all on the constant input.
NODE_SCENES = (
    "const_noise",
    "const_magic",
    "const_wave_bands",
    "const_wave_rings",
    "const_voronoi",
)
CONTROL_SCENES = ("const_white_noise", "const_math_add")
# N14's Generated-driven Magic and Wave scenes, which golden_scenes.py does not register.
BATCH_14_GAP_SCENES = {
    "magic": "magic_scene",
    "wave_bands": "wave_scene",
    "wave_rings": "wave_rings_scene",
}


def _load(name: str, path: Path) -> ModuleType:
    """Import a module by file path."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Blender half ------------------------------------------------------------------------------


def _constant_scene(
    idname: str, settings: dict[str, object], inputs: dict[str, float], output: str
):
    """B9's plane, with ``idname``'s Vector linked to Generated * 0 + CONSTANT_VECTOR and its
    ``output`` into an Emission of EMISSION_STRENGTH."""
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    scene = golden.build()
    tree = scene.objects["GoldenPlane"].data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    coords = tree.nodes.new("ShaderNodeTexCoord")
    zero = tree.nodes.new("ShaderNodeVectorMath")
    zero.operation = "SCALE"
    zero.inputs["Scale"].default_value = 0.0
    tree.links.new(coords.outputs["Generated"], zero.inputs["Vector"])
    add = tree.nodes.new("ShaderNodeVectorMath")
    add.operation = "ADD"
    add.inputs[1].default_value = CONSTANT_VECTOR
    tree.links.new(zero.outputs["Vector"], add.inputs[0])
    if idname == "ShaderNodeMath":
        x_of = tree.nodes.new("ShaderNodeVectorMath")
        x_of.operation = "DOT_PRODUCT"
        x_of.inputs[1].default_value = X_AXIS
        tree.links.new(add.outputs["Vector"], x_of.inputs[0])
        node = tree.nodes.new("ShaderNodeMath")
        node.operation = "ADD"
        node.inputs[1].default_value = MATH_ADDEND
        tree.links.new(x_of.outputs["Value"], node.inputs[0])
    else:
        node = tree.nodes.new(idname)
        for key, value in settings.items():
            setattr(node, key, value)
        for key, value in inputs.items():
            node.inputs[key].default_value = value
        tree.links.new(add.outputs["Vector"], node.inputs["Vector"])
    emit = tree.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(node.outputs[output], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return scene


def scene_builders() -> dict[str, object]:
    """Every scene of the matrix: the seven pre-registered ones, then the exploratory ones (every
    ``GOLDEN_SCENES`` entry, and N14's three Generated-driven gap scenes)."""
    const = {
        "const_noise": ("ShaderNodeTexNoise", {}, {}, "Color"),
        "const_magic": (
            "ShaderNodeTexMagic",
            {"turbulence_depth": MAGIC_DEPTH},
            {"Scale": MAGIC_SCALE},
            "Color",
        ),
        "const_wave_bands": (
            "ShaderNodeTexWave",
            {"wave_type": "BANDS", "bands_direction": "DIAGONAL", "wave_profile": "TRI"},
            {"Scale": WAVE_SCALE},
            "Color",
        ),
        "const_wave_rings": (
            "ShaderNodeTexWave",
            {"wave_type": "RINGS", "rings_direction": "SPHERICAL", "wave_profile": "SAW"},
            {"Scale": WAVE_SCALE},
            "Color",
        ),
        "const_voronoi": ("ShaderNodeTexVoronoi", {}, {}, "Color"),
        "const_white_noise": ("ShaderNodeTexWhiteNoise", {}, {}, "Color"),
        "const_math_add": ("ShaderNodeMath", {}, {}, "Value"),
    }
    builders: dict[str, object] = {
        name: (lambda spec=spec: _constant_scene(*spec)) for name, spec in const.items()
    }
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    for name, builder in golden.GOLDEN_SCENES.items():
        builders[name] = builder
    batch14 = GOLDEN_DIR / "golden_batch_14_scenes.py"
    for name, function in BATCH_14_GAP_SCENES.items():
        builders[name] = lambda function=function: getattr(
            _load("golden_batch_14_scenes", batch14), function
        )()
    return builders


def _worker_prepare(out_dir: Path) -> None:
    """Build and save every scene; write ``scenes.json`` (the names, in order)."""
    import bpy

    out_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for name, builder in scene_builders().items():
        builder()
        bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))
        names.append(name)
    (out_dir / "scenes.json").write_text(json.dumps(names, indent=1) + "\n", encoding="utf-8")


def _worker_render(mode: str, scenes_dir: Path, out_dir: Path, avx2: bool) -> None:
    """Open every saved scene and render it with Cycles (``mode == "cycles"``) or Painterly."""
    import _cycles
    import bpy
    import numpy as np

    render = _load("render_golden", GOLDEN_DIR / "render_golden.py")
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    out_dir.mkdir(parents=True, exist_ok=True)
    names = json.loads((scenes_dir / "scenes.json").read_text(encoding="utf-8"))
    facts: dict[str, object] = {"mode": mode, "blender": bpy.app.version_string}
    first = True
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"))
        scene = bpy.context.scene
        if mode == "cycles":
            prefs = bpy.context.preferences
            prefs.experimental.use_cycles_debug = True
            prefs.view.show_developer_ui = True
            scene.cycles.debug_use_cpu_avx2 = avx2
            if first:
                _cycles.debug_flags_update(scene.as_pointer())
                facts["debug_use_cpu_avx2"] = bool(scene.cycles.debug_use_cpu_avx2)
                facts["cycles_device"] = scene.cycles.device
        else:
            render.enable_extension()
            render.painterly_configure(scene)
        first = False
        scene.render.filepath = str(out_dir / f"{name}-still")
        pixels = render.render_pixels(out_dir, name, scene, golden.SIZE)
        np.save(out_dir / f"{name}.npy", pixels)
        (out_dir / f"{name}-render-result.exr").unlink(missing_ok=True)
        print(f"render_matrix: {mode} {name} done", flush=True)
    (out_dir / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


def blender_main(argv: list[str]) -> int:
    """``prepare <scenes_dir>`` | ``cycles <scenes_dir> <out_dir> <0|1>`` |
    ``painterly <scenes_dir> <out_dir>``."""
    if argv[:1] == ["prepare"] and len(argv) == 2:
        _worker_prepare(Path(argv[1]))
    elif argv[:1] == ["cycles"] and len(argv) == 4:
        _worker_render("cycles", Path(argv[1]), Path(argv[2]), argv[3] == "1")
    elif argv[:1] == ["painterly"] and len(argv) == 3:
        _worker_render("painterly", Path(argv[1]), Path(argv[2]), True)
    else:
        raise SystemExit(f"render_matrix.py: bad arguments {argv}")
    return 0


# --- Host half ---------------------------------------------------------------------------------


def _take_slot() -> int:
    """Block until one of the wrapper's slots is free; return its locked file descriptor."""
    SLOT_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        for i in range(SLOTS):
            fd = os.open(SLOT_DIR / f"slot{i}", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                os.close(fd)
        time.sleep(SLOT_POLL_SECONDS)


def run_blender(args: list[str], log: Path, env: dict[str, str] | None = None) -> None:
    """Run Blender with ``args`` in a slot, at the wrapper's priority; output to ``log``."""
    cmd = [
        *PRIORITY,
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
    fd = _take_slot()
    try:
        with log.open("w", encoding="utf-8") as handle:
            proc = subprocess.run(cmd, stdout=handle, stderr=subprocess.STDOUT, env=env)
    finally:
        os.close(fd)
    if proc.returncode != 0:
        raise RuntimeError(f"Blender failed ({proc.returncode}): {' '.join(cmd)}; log {log}")


def host_main(stages: list[str]) -> int:
    """Run the stages named (default: all three, in order)."""
    scenes_dir = OUT / "scenes"
    for stage in stages or ["prepare", "cycles", "painterly"]:
        if stage == "prepare":
            run_blender(["prepare", str(scenes_dir)], OUT / "logs" / "prepare.log")
        elif stage == "cycles":
            for ref, avx2 in REFERENCES.items():
                for rep in range(1, REPETITIONS + 1):
                    run_dir = OUT / f"{ref}-r{rep}"
                    run_blender(
                        ["cycles", str(scenes_dir), str(run_dir), "1" if avx2 else "0"],
                        OUT / "logs" / f"{ref}-r{rep}.log",
                    )
        elif stage == "painterly":
            for build in BUILDS:
                env = dict(os.environ)
                env["BLENDER_USER_RESOURCES"] = str(OUT / build / "profile")
                for rep in range(1, REPETITIONS + 1):
                    run_dir = OUT / f"{build}-r{rep}"
                    run_blender(
                        ["painterly", str(scenes_dir), str(run_dir)],
                        OUT / "logs" / f"{build}-r{rep}.log",
                        env,
                    )
        else:
            raise SystemExit(f"render_matrix.py: no stage {stage!r}")
        print(f"render_matrix: stage {stage} done", flush=True)
    return 0


if __name__ == "__main__":
    # Blender passes the worker's arguments after "--"; the host call never has one.
    if "--" in sys.argv:
        sys.exit(blender_main(sys.argv[sys.argv.index("--") + 1 :]))
    sys.exit(host_main(sys.argv[1:]))
