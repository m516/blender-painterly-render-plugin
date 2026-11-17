# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-021: the variants of the recorded runs (``python jobs.py`` writes ``variants_*.json``).

Resolution 200 px, frame 1.0 world unit wide, so one pixel is 0.005. ``BOX`` is Painterly's
``jitter`` = 0.5 / 200 (a uniform footprint of one pixel, SPEC §7) with Cycles' BOX filter of width
1.0 px: both estimate the pixel's area integral. ``DEFAULT`` is the add-on's jitter (1/1400 of the
image side) with Cycles' Gaussian of width 1.5 px, the setting of
tests/blender_it/test_cycles_glass.py.
"""

import json
from pathlib import Path

RES = 200
BOX = {"jitter": 0.5 / RES, "cfilter": "BOX", "cwidth": 1.0}
DEFAULT = {}
PLATE = {"plate_size": 0.5, "plate_pos": [1.0, 0.0, 3.0]}
SHADERS = {
    "metal": {"shader": "metal"},
    "glossy": {"shader": "glossy"},
    "glass": {"shader": "glass"},
    "rough": {"shader": "rough"},
}

variants = {}
groups = {}


def add(group, name, spec):
    key = f"{group}__{name}"
    variants[key] = spec
    groups.setdefault(group, []).append(key)


# G1/G2: every lobe and radius, default footprint against box footprint.
for cfg_name, cfg in (("default", DEFAULT), ("box", BOX)):
    for sh, shspec in SHADERS.items():
        for r in (0.1, 0.25, 0.5):
            add(f"lobes_{cfg_name}", f"{sh}_r{int(r * 100)}", {**PLATE, **shspec, "r": r, **cfg})
# G3: flat against smooth shading, glossy r 0.25.
for cfg_name, cfg in (("default", DEFAULT), ("box", BOX)):
    for sm in (True, False):
        add(
            f"shading_{cfg_name}",
            "smooth" if sm else "flat",
            {**PLATE, "shader": "glossy", "r": 0.25, "smooth": sm, **cfg},
        )
# G4: dose response of Painterly's footprint (Cycles: BOX 1.0 throughout), glossy r 0.25.
for f in (0.0, 1 / 1400, 0.125 / RES, 0.25 / RES, 0.5 / RES, 1.0 / RES):
    add(
        "dose",
        f"jit_{f:.5f}",
        {**PLATE, "shader": "glossy", "r": 0.25, "jitter": f, "cfilter": "BOX", "cwidth": 1.0},
    )
# G5: the emitter's evaluation: Emission Sampling NONE against AUTO (Cycles' light sampling
# off/on), the plate facing toward and away from the sphere, plate size, emissive floor;
# glossy r 0.25, box footprint.
for sm in ("AUTO", "NONE"):
    for down in (True, False):
        add(
            "emitter",
            f"{sm}_{'down' if down else 'up'}",
            {
                **PLATE,
                "shader": "glossy",
                "r": 0.25,
                "plate_sampling": sm,
                "plate_down": down,
                **BOX,
            },
        )
# The plate stays outside the frame (|x| > 0.5 over its whole width): only the reflection is seen.
for ps in (0.1, 0.5, 1.0):
    add(
        "emitter_size",
        f"plate_{ps}",
        {
            "plate_size": ps,
            "plate_pos": [1.0 + (ps - 0.5) / 2, 0.0, 3.0],
            "shader": "glossy",
            "r": 0.25,
            **BOX,
        },
    )
add(
    "emitter_floor",
    "glossy_floor",
    {**PLATE, "shader": "glossy", "r": 0.25, "floor": "emissive", **BOX},
)
add(
    "emitter_floor",
    "glass_floor",
    {**PLATE, "shader": "glass", "r": 0.25, "floor": "emissive", **BOX},
)

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    (here / "variants_main.json").write_text(json.dumps(variants, indent=1) + "\n")
    (here / "groups_main.json").write_text(json.dumps(groups, indent=1) + "\n")
    print(len(variants), "variants")

# The second run (variants_glass.json, more passes and samples): glass with the box footprint.
glass = {}
for r in (0.1, 0.25, 0.5):
    glass[f"glass_r{int(r * 100)}"] = {**PLATE, "shader": "glass", "r": r, **BOX}
glass["glass_r25_seg256"] = {**PLATE, "shader": "glass", "r": 0.25, "segments": 256, **BOX}
glass["glass_r25_flat"] = {**PLATE, "shader": "glass", "r": 0.25, "smooth": False, **BOX}
glass["glass_r25_bounce2"] = {**PLATE, "shader": "glass", "r": 0.25, "max_bounces": 2, **BOX}
glass["glass_r25_floor"] = {**PLATE, "shader": "glass", "r": 0.25, "floor": "emissive", **BOX}
glass["glass_r25_up"] = {**PLATE, "shader": "glass", "r": 0.25, "plate_down": False, **BOX}
glass["glass_r25_nolight"] = {
    **PLATE,
    "shader": "glass",
    "r": 0.25,
    "plate_sampling": "NONE",
    **BOX,
}
if __name__ == "__main__":
    (Path(__file__).resolve().parent / "variants_glass.json").write_text(
        json.dumps(glass, indent=1) + "\n"
    )

# The third run (variants_scan.json, 512 passes and 1024 samples): the plate's position moves
# the default footprint's ratio.
scan = {}
for cfg_name, cfg in (("default", DEFAULT), ("box", BOX)):
    for sh in ("glossy", "glass"):
        for x in (0.8, 1.0, 1.2, 1.5):
            scan[f"scan_{cfg_name}__{sh}_x{x}"] = {
                "plate_size": 0.3,
                "plate_pos": [x, 0.0, 3.0],
                "shader": sh,
                "r": 0.15,
                **cfg,
            }
if __name__ == "__main__":
    (Path(__file__).resolve().parent / "variants_scan.json").write_text(
        json.dumps(scan, indent=1) + "\n"
    )

# The lobes run (variants_lobes.json, 512 passes and 1024 samples): the groups lobes_default
# and lobes_box of the main variants.
if __name__ == "__main__":
    lobes = {k: v for k, v in variants.items() if k.startswith("lobes_")}
    (Path(__file__).resolve().parent / "variants_lobes.json").write_text(
        json.dumps(lobes, indent=1) + "\n"
    )

# The fourth run (variants_check.json, 16 passes and 16 samples): is Emission Sampling NONE
# effective? A diffuse sphere beside the plate (light sampling matters there): the per-pixel
# noise of Cycles must differ between AUTO and NONE.
check = {
    f"diffuse_{sm}": {
        "shader": "diffuse_white",
        "r": 0.25,
        "plate_size": 0.5,
        "plate_pos": [1.0, 0.0, 1.0],
        "plate_sampling": sm,
        **BOX,
    }
    for sm in ("AUTO", "NONE")
}
if __name__ == "__main__":
    (Path(__file__).resolve().parent / "variants_check.json").write_text(
        json.dumps(check, indent=1) + "\n"
    )
