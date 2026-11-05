# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-017 emulation: rebuild each engine's Generated (and Object coordinate) per pixel from
Embree hits.

Usage: ``python emulate.py`` after ``render.py`` and ``build_emulate.sh``. Reads
``out/P-r1/facts.json`` (what the add-on handed the core) and the renders, writes
``out/emulation.json`` (``analyse.py`` copies it into ``results.json``).

Factors, each with Painterly's choice and Cycles' (README, Hypothesis):
- ``ray``: ``painterly`` = camera.h's orthographic ray (binary64, origin on the camera plane, no
near
  clip), rounded to binary32; ``cycles`` = camera_sample_orthographic at the exact pixel centre
  (binary32, origin moved by the near clip along the view axis, cycles/kernel/camera/camera.h:207,
  :219 with util/transform.h:86-99's madd order);
- ``geometry``: ``instance`` = object-space mesh under an Embree instance with the object transform;
  ``world`` = vertices mapped by the transform in binary32 (Cycles' applied static transform);
- ``library``: ``ours`` / ``blender`` Embree 4.4.1;
- ``quality``: ``high`` (Painterly) / ``medium`` (Cycles);
- ``query``: ``plain`` (Painterly's rtcIntersect1) / ``filter`` (Cycles' filter function in the
  intersect arguments, accepting every hit; added after the first emulation run, see README
  Deviations).

Generated = ``(1 - u - v) * f0 + u * f1 + v * f2`` in binary32 in that order
(cycles/kernel/geom/triangle.h:24-27), with f the corner values the add-on computed. Every array is
in Blender's order (row 0 at the bottom), like the renders. Rows and columns of the image map to
world x and y as both cameras do on this scene: x = 0.3 + (col + 0.5) / 32 - 1, y = -0.7 + (row +
0.5) / 32 - 1 (from facts.json's raster_to_camera and camera_to_world).
"""

from __future__ import annotations

import itertools
import json
import subprocess
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SIZE = 64
F = np.float32
LIBRARIES = {"ours": OUT / "emulate_ours", "blender": OUT / "emulate_blender"}
QUALITY = {"medium": 1, "high": 2}


def hexf(x: np.float32) -> str:
    return float(x).hex()


def rays(facts: dict, kind: str) -> np.ndarray:
    """(SIZE, SIZE, 6) float32 rays, Blender row order."""
    r2c = np.array(facts["raster_to_camera"])
    c2w = np.array(facts["camera_to_world"])
    out = np.empty((SIZE, SIZE, 6), dtype=np.float32)
    for row_b in range(SIZE):
        core_row = SIZE - 1 - row_b  # the core's row 0 is the top row (SPEC §0)
        for col in range(SIZE):
            rx, ry = col + 0.5, core_row + 0.5
            if kind == "painterly":
                # camera.h:39-46 and :127-133, in binary64; then embree.cpp:360-365's cast.
                pcx = (r2c[0, 0] * rx + r2c[0, 1] * ry + r2c[0, 3]) / 1.0
                pcy = (r2c[1, 0] * rx + r2c[1, 1] * ry + r2c[1, 3]) / 1.0
                o = c2w[:3, :3] @ np.array([pcx, pcy, 0.0]) + c2w[:3, 3]
                d = c2w[:3, :3] @ np.array([0.0, 0.0, -1.0])
                d = d / np.sqrt((d * d).sum())
                out[row_b, col] = np.array([*o, *d]).astype(np.float32)
            else:
                # Pcamera = (x, y, 0) exactly here (power-of-two matrices); + (0, 0, nearclip);
                # world = madd chain t + z*R[:,2] + y*R[:,1] + x*R[:,0] in binary32, with Cycles'
                # camera space z pointing forward (cameratoworld = matrix_world * scale(1, 1, -1)).
                pcx = F(r2c[0, 0] * rx + r2c[0, 3])
                pcy = F(r2c[1, 1] * ry + r2c[1, 3])
                near = F(facts["camera_clip_start"])
                rot = np.array(c2w[:3, :3], dtype=np.float32) * np.array(
                    [1, 1, -1], dtype=np.float32
                )
                t = np.array(c2w[:3, 3], dtype=np.float32)
                p = t.copy()
                p = (near * rot[:, 2]).astype(F) + p
                p = (pcy * rot[:, 1]).astype(F) + p
                p = (pcx * rot[:, 0]).astype(F) + p
                d = rot[:, 2]
                d = (d / np.sqrt((d * d).sum(dtype=F))).astype(F)
                out[row_b, col] = np.array([*p, *d], dtype=np.float32)
    return out


def world_vertices(facts: dict) -> np.ndarray:
    """Cycles' Mesh::apply_transform: transform_point's madd chain in binary32."""
    m = np.array(facts["object_matrix_world"], dtype=np.float32)
    v = np.array(facts["vertices"], dtype=np.float32)
    out = np.empty_like(v)
    for i, (x, y, z) in enumerate(v):
        p = m[:3, 3].copy()
        p = (z * m[:3, 2]).astype(F) + p
        p = (y * m[:3, 1]).astype(F) + p
        p = (x * m[:3, 0]).astype(F) + p
        out[i] = p
    return out


def run_embree(
    library: str, instance: bool, quality: str, verts, tris, xfm, ray_grid, query="plain"
):
    lines = [f"{int(instance)} {QUALITY[quality]} {int(query == 'filter')}", str(len(verts))]
    lines += [" ".join(hexf(c) for c in v) for v in verts]
    lines += [str(len(tris))] + [" ".join(str(int(i)) for i in t) for t in tris]
    lines += [" ".join(hexf(c) for c in xfm)]
    flat = ray_grid.reshape(-1, 6)
    lines += [str(len(flat))] + [" ".join(hexf(c) for c in r) for r in flat]
    proc = subprocess.run(
        [str(LIBRARIES[library])],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        check=True,
    )
    prim, u, v, t = [], [], [], []
    for line in proc.stdout.split("\n"):
        if not line:
            continue
        a, b, c, d = line.split()
        prim.append(int(a))
        u.append(float.fromhex(b))
        v.append(float.fromhex(c))
        t.append(float.fromhex(d))
    shape = (SIZE, SIZE)
    return (
        np.array(prim).reshape(shape),
        np.array(u, dtype=F).reshape(shape),
        np.array(v, dtype=F).reshape(shape),
        np.array(t, dtype=F).reshape(shape),
    )


def interpolate(prim, u, v, tris, values) -> np.ndarray:
    """triangle_interpolate in binary32, per pixel; values (V, 3)."""
    f = np.asarray(values, dtype=F)
    tri = np.asarray(tris)[prim]
    f0, f1, f2 = f[tri[..., 0]], f[tri[..., 1]], f[tri[..., 2]]
    w = (F(1) - u) - v
    return ((w[..., None] * f0).astype(F) + (u[..., None] * f1).astype(F)).astype(F) + (
        v[..., None] * f2
    ).astype(F)


def cycles_point(prim, u, v, tris, verts) -> np.ndarray:
    """triangle_point_from_uv: a + u (b - a) + v (c - a), binary32."""
    p = np.asarray(verts, dtype=F)
    tri = np.asarray(tris)[prim]
    a, b, c = p[tri[..., 0]], p[tri[..., 1]], p[tri[..., 2]]
    return (
        (a + (u[..., None] * (b - a)).astype(F)).astype(F) + (v[..., None] * (c - a)).astype(F)
    ).astype(F)


def object_coords(p: np.ndarray, facts: dict) -> np.ndarray:
    """|transform_point(object inverse, P)|: the inverse of a translation is its negation; the
    madd chain t + z*0 + y*0 + x*1 rounds once. ABSOLUTE is exact."""
    m = np.array(facts["object_matrix_world"], dtype=np.float64)
    inv_t = (-m[:3, 3]).astype(F)
    return np.abs((p + inv_t).astype(F))


def count(a, b) -> dict[str, object]:
    diff = a.view(np.int32) != b.view(np.int32)
    return {
        "differing_values_per_channel": diff.sum(axis=(0, 1)).tolist(),
        "max_ulps": int(np.abs(a.view(np.int32).astype(np.int64) - b.view(np.int32)).max()),
    }


def main() -> int:
    facts_all = json.loads((OUT / "P-r1" / "facts.json").read_text(encoding="utf-8"))["scenes"]
    result: dict[str, object] = {}
    for scene in ("gen", "gen_baked", "pos", "pos_baked"):
        facts = facts_all[scene]
        tris = np.array(facts["triangles"])
        obj_verts = np.array(facts["vertices"], dtype=F)
        wverts = world_vertices(facts)
        xfm = np.array(facts["object_matrix_world"], dtype=F)[:3].reshape(-1)
        renders = {
            r: np.load(OUT / f"{r}-r1" / f"{scene}.npy")[..., :3] for r in ("P", "C", "C_centre")
        }
        grids = {k: rays(facts, k) for k in ("painterly", "cycles")}
        rows = {}
        for ray, geometry, library, quality, query in itertools.product(
            ("painterly", "cycles"),
            ("instance", "world"),
            ("ours", "blender"),
            ("high", "medium"),
            ("plain", "filter"),
        ):
            instance = geometry == "instance"
            verts = obj_verts if instance else wverts
            prim, u, v, t = run_embree(
                library, instance, quality, verts, tris, xfm, grids[ray], query
            )
            if (prim < 0).any():
                raise SystemExit(f"emulate: a miss in {scene} {ray} {geometry}")
            key = f"ray={ray} geometry={geometry} library={library} quality={quality} query={query}"
            row: dict[str, object] = {
                "uv_bits": hex(hash((u.tobytes(), v.tobytes(), prim.tobytes())) & 0xFFFFFFFF)
            }
            if scene.startswith("gen"):
                g = interpolate(prim, u, v, tris, facts["generated"])
                emulated = {"generated": g}
            else:
                # Cycles' P from (u, v) on the world-space vertices; Painterly's P is the ray
                # origin moved along the vertical ray to the plane (x, y of the binary32 origin of
                # Painterly's binary64 ray; shader_data.h:62-63).
                pc = cycles_point(prim, u, v, tris, wverts)
                emulated = {"P_cycles_formula": object_coords(pc, facts)}
            for name, image in emulated.items():
                for render, img in renders.items():
                    row[f"{name} vs {render}"] = count(image, img)
            rows[key] = row
        if scene.startswith("pos"):
            o = grids["painterly"][..., :3].copy()
            o[..., 2] = F(facts["vertices"][0][2]) + F(facts["object_matrix_world"][2][3])
            pp = object_coords(o, facts)
            rows["P_painterly_formula (ray origin x, y; plane z)"] = {
                f"vs {r}": count(pp, img) for r, img in renders.items()
            }
        result[scene] = rows
        print(f"== {scene}")
        for key, row in rows.items():
            print(
                " ",
                key,
                {
                    k: v["differing_values_per_channel"]
                    for k, v in row.items()
                    if isinstance(v, dict)
                },
            )
    (OUT / "emulation.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
