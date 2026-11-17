# V1X-NODES batch 26: Geometry's True Normal, Pointiness and Random Per Island

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 4 hours, about 300 lines.

## Scope

The three entries of `UNPROVIDED_OUTPUTS` (`node_table.py:1025-1043`), for `ShaderNodeNewGeometry`:

| output | today's reason | Cycles |
|---|---|---|
| `True Normal` | `ShaderData.Ng` is the shading normal N (`shader_data.h`, `painterly_svm_shader_setup`) | `NODE_GEOM_Ng`: `sd->Ng` is the geometric normal (`kernel/svm/geometry.h`, `geometry_node`); a smooth triangle's N is the interpolated normal |
| `Pointiness` | `ATTR_STD_POINTINESS` not in the object's attribute map | `blender/mesh.cpp:389-535`: per-vertex curvature from one-ring edges, an attribute built only when `need_attribute(ATTR_STD_POINTINESS)` (`:825`) |
| `Random Per Island` | `ATTR_STD_RANDOM_PER_ISLAND` not in the map | `blender/mesh.cpp:573-600`: connected-face islands, a hash per island |

## Prerequisites

`smoothflag` (the per-triangle smooth flag, so `Ng` is the true geometric normal of a flat triangle and, with
R4, of a smooth one) for True Normal; `meshattr` (named mesh attributes and `std` attribute names through
`add_mesh`) for the two attributes. Without `meshattr`, do True Normal only and say so.

## Steps

1. Probe: how `shader_data.h` sets `Ng` and `N`; whether Painterly's `Ng` is the unflipped face normal (R3 back-face
   convention flips both; quote `BACKFACE-cycles-back-face-convention.md`).
2. True Normal: set `Ng` from the triangle's vertices as `triangle_normal` does (`kernel/geom/triangle.h`), not N; the
   Geometry node's True Normal output leaves `UNPROVIDED_OUTPUTS`. Analytic hits keep Ng = N (the surface is smooth), as
   they were `Ng`'s one source.
3. Pointiness and Random Per Island: compute host-side in `src/blender/addon/sync/geometry.py` as `mesh.cpp:413-531` and
   `:573-600` (port the algorithm; cite each step), pass them as the std attributes through the `meshattr` binding, and
   take them out of `UNPROVIDED_OUTPUTS`. The attribute is requested only when a Geometry node's output is linked
   (`requested_attributes`, as the colour attribute is).
4. No vendoring (the node's row exists).

## Tests, goldens, mutations

- Export: the three outputs are no longer in `UNPROVIDED_OUTPUTS` and not warned; the attributes are requested only
  when linked; a group-contained node requests them too.
- Core test: a smooth sphere's True Normal differs from N at a triangle's interior; a flat cube's agrees.
- Host test for Pointiness on a cube and a subdivided plane (against numbers computed by the ported algorithm and
  checked once by hand against Cycles' `bpy` mesh export).
- Goldens (`golden_batch_26_scenes.py`): `true_normal_sphere` (Separate XYZ Z through a ramp), `pointiness_bumpy`
  (a low-poly sphere, subdivided twice), `random_per_island` (a mesh of three disconnected quads). Random hash
  functions are exact in the doctests; a band miss is a gap.
- Mutations: return N for True Normal; drop the island hash seed; change the pointiness ring weight; each fails.
