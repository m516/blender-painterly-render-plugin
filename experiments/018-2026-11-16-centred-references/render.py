# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-018: Cycles references on the default and the centred sample, and Painterly, for 15 scenes.

Two halves in one file, as experiment 017's ``render.py``:

- **Host** (``python render.py [stage ...]``): runs Blender once per stage and repetition, one
  process at a time. Stages, in order: ``install`` (the extension zip into a fresh profile under
  ``out/profile``), ``prepare`` (build and save every scene), ``cycles`` (variants ``C`` and
  ``C_centre``, SSE4.2 kernel, two repetitions each), ``painterly`` (two repetitions, the golden
  harness's ``PAINTERLY_KNOBS`` in ``smallpaint`` units).
- **Blender** (``blender -b --factory-startup --python render.py -- <mode> ...``).

Differences from experiment 017's script: every scene is rendered with
``render_golden.render_cycles_sse42``, which checks Cycles' kernel line for every render (017
checked only the first process); Painterly uses the golden harness's knobs and units
(``render_golden.painterly_configure``), so ``P`` is the value the golden test compares.

``C_centre`` sets ``scene.cycles.use_pixel_jitter`` and the custom property
``override_pixel_jitter_sample`` to ``(-0.5, -0.5)``: Cycles then samples at
``(x, y) - pixel_jitter`` (``intern/cycles/kernel/camera/camera.h:466-467``), the exact pixel
centre.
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
EXTENSION_MODULE = "bl_ext.user_default.painterly"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Blender half ------------------------------------------------------------------------------


def _position_free_scene_builders() -> dict[str, object]:
    """The 16 scenes, from the committed builders (none is defined here)."""
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    b13 = _load("golden_batch_13_scenes", GOLDEN_DIR / "golden_batch_13_scenes.py")
    b14 = _load("golden_batch_14_scenes", GOLDEN_DIR / "golden_batch_14_scenes.py")
    b16 = _load("golden_batch_16_scenes", GOLDEN_DIR / "golden_batch_16_scenes.py")
    return {
        "gen": lambda: golden.build(),
        "gen_baked": lambda: golden.build(baked=True),
        "noise": lambda: b13.noise_scene(),
        "noise_baked": lambda: b13.noise_scene(baked=True),
        "voronoi": lambda: b13.voronoi_scene(),
        "voronoi_distance_scaled": lambda: b13.voronoi_distance_scaled_scene(),
        "voronoi_distance_scaled_baked": lambda: b13.voronoi_distance_scaled_scene(baked=True),
        "magic": lambda: b14.magic_scene(),
        "magic_baked": lambda: b14.magic_scene(baked=True),
        "wave_bands": lambda: b14.wave_scene(),
        "wave_bands_baked": lambda: b14.wave_scene(baked=True),
        "wave_rings": lambda: b14.wave_rings_scene(),
        "wave_rings_baked": lambda: b14.wave_rings_scene(baked=True),
        "hsv": lambda: b16.separate_combine_color_hsv_scene(),
        "hsl": lambda: b16.separate_combine_color_hsl_scene(),
    }


def _worker_prepare(out_dir: Path) -> None:
    import bpy

    out_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for name, builder in _position_free_scene_builders().items():
        builder()
        bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))
        names.append(name)
    (out_dir / "scenes.json").write_text(json.dumps(names, indent=1) + "\n", encoding="utf-8")


def _worker_cycles(scenes_dir: Path, out_dir: Path, centre: bool) -> None:
    import bpy
    import numpy as np

    render = _load("render_golden", GOLDEN_DIR / "render_golden.py")
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    out_dir.mkdir(parents=True, exist_ok=True)
    names = json.loads((scenes_dir / "scenes.json").read_text(encoding="utf-8"))
    facts: dict[str, object] = {"blender": bpy.app.version_string, "centre": centre, "scenes": {}}
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"))
        scene = bpy.context.scene
        if centre:
            scene.cycles.use_pixel_jitter = True
            scene["override_pixel_jitter_sample"] = CENTRE_JITTER
        facts["scenes"][name] = {
            "use_pixel_jitter": bool(scene.cycles.use_pixel_jitter),
            "override": list(scene.get("override_pixel_jitter_sample", [])),
        }
        # render_cycles_sse42 sets the SSE4.2 kernel, renders, and checks Cycles' kernel line in
        # this render's log.
        pixels = render.render_cycles_sse42(out_dir, name, scene, golden.SIZE)
        np.save(out_dir / f"{name}.npy", pixels)
        print(f"render: cycles {name} done", flush=True)
    (out_dir / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


def _worker_painterly(scenes_dir: Path, out_dir: Path) -> None:
    import bpy
    import numpy as np

    render = _load("render_golden", GOLDEN_DIR / "render_golden.py")
    golden = _load("golden_scenes", GOLDEN_DIR / "golden_scenes.py")
    out_dir.mkdir(parents=True, exist_ok=True)
    names = json.loads((scenes_dir / "scenes.json").read_text(encoding="utf-8"))
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(scenes_dir / f"{name}.blend"))
        render.enable_extension()
        scene = bpy.context.scene
        render.painterly_configure(scene)
        scene.render.filepath = str(out_dir / f"{name}-still")
        pixels = render.render_pixels(out_dir, name, scene, golden.SIZE)
        np.save(out_dir / f"{name}.npy", pixels)
        (out_dir / f"{name}-render-result.exr").unlink(missing_ok=True)
        print(f"render: painterly {name} done", flush=True)
    (out_dir / "facts.json").write_text(
        json.dumps({"blender": bpy.app.version_string, "knobs": render.PAINTERLY_KNOBS}, indent=1)
        + "\n",
        encoding="utf-8",
    )


def blender_main(argv: list[str]) -> int:
    if argv[:1] == ["prepare"] and len(argv) == 2:
        _worker_prepare(Path(argv[1]))
    elif argv[:1] == ["cycles"] and len(argv) == 4:
        _worker_cycles(Path(argv[1]), Path(argv[2]), argv[3] == "1")
    elif argv[:1] == ["painterly"] and len(argv) == 3:
        _worker_painterly(Path(argv[1]), Path(argv[2]))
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


def _zip_path() -> Path:
    path = Path(
        (REPO_ROOT / "build" / "extension" / "zip_path.txt").read_text(encoding="utf-8").strip()
    )
    if not path.is_file():
        raise SystemExit(
            f"render.py: the extension zip {path} does not exist; run make.sh extension"
        )
    return path


def host_main(stages: list[str]) -> int:
    scenes_dir = OUT / "scenes"
    for stage in stages or ["install", "prepare", "cycles", "painterly"]:
        if stage == "install":
            # A fresh profile, as tests/blender_it/test_golden.py's install (`extension install-file
            # -r user_default -e`).
            if PROFILE.exists():
                raise SystemExit(f"render.py: {PROFILE} exists; remove it for a fresh install")
            PROFILE.mkdir(parents=True)
            env = dict(os.environ)
            env["BLENDER_USER_RESOURCES"] = str(PROFILE)
            zip_path = _zip_path()
            log = OUT / "logs" / "install.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("w", encoding="utf-8") as handle:
                proc = subprocess.run(
                    [
                        str(BLENDER),
                        "--command",
                        "extension",
                        "install-file",
                        "-r",
                        "user_default",
                        "-e",
                        str(zip_path),
                    ],
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    env=env,
                )
            if proc.returncode != 0:
                raise RuntimeError(f"extension install-file failed ({proc.returncode}); log {log}")
            (OUT / "zip_sha256.txt").write_text(
                subprocess.run(
                    ["sha256sum", str(zip_path)], capture_output=True, text=True, check=True
                ).stdout,
                encoding="utf-8",
            )
        elif stage == "prepare":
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
        else:
            raise SystemExit(f"render.py: no stage {stage!r}")
        print(f"render: stage {stage} done", flush=True)
    return 0


if __name__ == "__main__":
    if "--" in sys.argv:
        # Blender's `--python render.py -- <mode> ...`: everything after the "--" is the Blender
        # half's argument list.
        sys.exit(blender_main(sys.argv[sys.argv.index("--") + 1 :]))
    sys.exit(host_main(sys.argv[1:]))
