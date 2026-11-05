# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-016: decide the hypotheses from ``render_matrix.py``'s renders; write ``results.json``.

For every scene, reference ``C`` (``C_avx2``, ``C_sse42``) and build ``P`` (``P0``-``P2``) it
computes ``max |P - C|`` with ``tests/blender_it/golden_rule.py`` (repetition 1), and in band units
(``/ golden_rule.BAND``). It also records:

- determinism: each run's repetition 2 against repetition 1, bit for bit (``np.array_equal``);
- the kernel each reference ran, from Cycles' ``Using <uarch> CPU kernels.`` log lines;
- ``C_avx2`` against ``C_sse42`` in Painterly's output space (H1);
- Cycles' largest radiance per scene, against the band's domain (``DOMAIN_MAX``).

The hypotheses are decided exactly as the README pre-registers them: "bit for bit" means 0.

Usage: ``python analyse.py`` (the project venv; reads ``out/``, writes ``results.json``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import numpy as np

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
OUT = HERE / "out"

REFERENCES = ("C_avx2", "C_sse42")
BUILDS = ("P0", "P1", "P2")
NODE_SCENES = (
    "const_noise",
    "const_magic",
    "const_wave_bands",
    "const_wave_rings",
    "const_voronoi",
)
CONTROL_SCENES = ("const_white_noise", "const_math_add")
# The band's domain (B9 rulings; golden_batch_13_scenes.py DOMAIN_MAX): Cycles radiance <= 127/128.
DOMAIN_MAX = 0.9921875
KERNEL_RE = re.compile(r"Using (\S+) CPU kernels\.")


def _load(name: str, path: Path) -> ModuleType:
    """Import a module by file path."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rule = _load("golden_rule", REPO_ROOT / "tests" / "blender_it" / "golden_rule.py")


def _npy(run: str, scene: str) -> np.ndarray:
    return np.load(OUT / run / f"{scene}.npy")


def _kernel_lines(run: str) -> dict[str, int]:
    """Each distinct ``Using <uarch> CPU kernels.`` message of a run's log (the text after the
    log's time and category columns), with the number of times it appears."""
    text = (OUT / "logs" / f"{run}.log").read_text(encoding="utf-8", errors="replace")
    counts: dict[str, int] = {}
    for line in text.splitlines():
        match = KERNEL_RE.search(line)
        if match:
            counts[match.group(0)] = counts.get(match.group(0), 0) + 1
    return counts


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    scenes = json.loads((OUT / "scenes" / "scenes.json").read_text(encoding="utf-8"))
    runs = [*REFERENCES, *BUILDS]

    determinism = {
        run: {s: bool(np.array_equal(_npy(f"{run}-r1", s), _npy(f"{run}-r2", s))) for s in scenes}
        for run in runs
    }
    deterministic = all(all(v.values()) for v in determinism.values())

    kernels = {
        f"{ref}-r{rep}": _kernel_lines(f"{ref}-r{rep}") for ref in REFERENCES for rep in (1, 2)
    }

    matrix: dict[str, dict[str, dict[str, float]]] = {}
    for scene in scenes:
        cycles = {ref: _npy(f"{ref}-r1", scene) for ref in REFERENCES}
        row: dict[str, dict[str, float]] = {}
        for build in BUILDS:
            painterly = _npy(f"{build}-r1", scene)
            row[build] = {
                ref: rule.max_abs_difference(painterly, cycles[ref]) for ref in REFERENCES
            }
        matrix[scene] = row

    # Pairs of builds whose renders are bit-identical on every scene, and the scenes where not.
    build_pairs = {}
    for i, first in enumerate(BUILDS):
        for second in BUILDS[i + 1 :]:
            build_pairs[f"{first}-{second}"] = [
                s
                for s in scenes
                if not np.array_equal(_npy(f"{first}-r1", s), _npy(f"{second}-r1", s))
            ]

    kernel_diff = {}
    radiance = {}
    for scene in scenes:
        a = rule.scene_linear(_npy("C_avx2-r1", scene)).astype(np.float64)
        s = rule.scene_linear(_npy("C_sse42-r1", scene)).astype(np.float64)
        kernel_diff[scene] = float(np.abs(a - s).max())
        radiance[scene] = max(float(_npy(f"{ref}-r1", scene)[..., :3].max()) for ref in REFERENCES)

    controls_ok = all(
        matrix[s][b][r] == 0.0 for s in CONTROL_SCENES for b in BUILDS for r in REFERENCES
    )
    h1 = any(kernel_diff[s] != 0.0 for s in NODE_SCENES)
    h2 = all(matrix[s]["P1"]["C_sse42"] == 0.0 for s in NODE_SCENES)
    h3 = all(matrix[s]["P2"]["C_avx2"] == 0.0 for s in NODE_SCENES)
    h4 = any(matrix[s]["P0"]["C_sse42"] != 0.0 for s in NODE_SCENES)

    builds = {}
    for build in BUILDS:
        sha = (OUT / build / "sha256.txt").read_text(encoding="utf-8").split("\n")
        builds[build] = {
            "patch": f"build-{build}.patch",
            "patch_sha256": _sha256(HERE / f"build-{build}.patch"),
            "artifacts_sha256": [line for line in sha if line],
        }

    results = {
        "experiment": "016-2026-11-04-svm-flags",
        "band": rule.BAND,
        "domain_max": DOMAIN_MAX,
        "scenes": scenes,
        "node_scenes": list(NODE_SCENES),
        "control_scenes": list(CONTROL_SCENES),
        "builds": builds,
        "kernel_log_lines": kernels,
        "deterministic": deterministic,
        "determinism": determinism,
        "controls_all_zero": controls_ok,
        "hypotheses": {"H1": h1, "H2": h2, "H3": h3, "H4": h4},
        "build_pairs_scenes_that_differ": build_pairs,
        "c_avx2_vs_c_sse42": kernel_diff,
        "cycles_radiance_max": radiance,
        "max_abs_P_minus_C": matrix,
        "band_units": {
            s: {b: {r: v / rule.BAND for r, v in row.items()} for b, row in m.items()}
            for s, m in matrix.items()
        },
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")

    print(f"deterministic={deterministic} controls_all_zero={controls_ok}")
    print(f"H1={h1} H2={h2} H3={h3} H4={h4}")
    for run, lines in kernels.items():
        print(run, lines)
    for pair, differing in build_pairs.items():
        print(pair, "differ on:", differing)
    header = (
        "scene".ljust(28)
        + "avx2-sse42".rjust(11)
        + "".join(f"{b}/{r[2:]}".rjust(13) for b in BUILDS for r in REFERENCES)
    )
    print(header)
    for scene in scenes:
        cells = "".join(
            f"{matrix[scene][b][r] / rule.BAND:13.4g}" for b in BUILDS for r in REFERENCES
        )
        print(f"{scene:28s}{kernel_diff[scene] / rule.BAND:11.4g}{cells}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
