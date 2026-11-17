# V1X-SMOOTHFLAG: a per-triangle smooth flag, so smooth triangles pack and flat ones use Ng (R4 follow-up)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 3 hours, about 250 lines changed (core 90, add-on 40,
tests 120).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/proposals/binding-revision-2.md` (the contract
diff and the choices), commit `1aab4a3` ("V1X-NORMALS: smooth-mesh normals packed as Cycles packs them (R4)", its
"Known gap" paragraph).

## Goal

`Scene.add_mesh(..., tri_smooth=...)` carries Cycles' per-triangle smooth flag. At device update a smooth triangle's
corner normals go through the packed round trip (`painterly_packed_corner_normal`, task `packed`) whatever their
values, and a flat triangle shades with the geometric normal `Ng`, as Cycles does (`kernel/geom/primitive.h:69-75`;
`kernel/geom/shader_data.h:197`). The sync passes Blender's smooth flag. After this card a smooth plane matches
Cycles' packed normal bit for bit, which `packed` left one quantum (2 / 65535) off. With `tri_smooth=None` nothing
changes: every existing caller is bit-identical.

## Read first

- `docs/proposals/binding-revision-2.md`, and `git show 1aab4a3` (the rule this card replaces for callers that pass the
  flag).
- Cycles: `blender/mesh.cpp:631` and `:719-772` (`sharp_faces`, the `smooth` array, `use_corner_normals`),
  `kernel/geom/shader_data.h:190-200`, `kernel/geom/primitive.h:66-80`, `util/types_normal.h:26-40`.
- Painterly (line numbers are those of task `packed`, whose device update this card extends): `src/painterly/scene/mesh.{h,cpp}`,
  `src/painterly/scene/scene.{h,cpp}` (`add_mesh`), `src/painterly/scene/device_scene.cpp` (the corner-normal copy:
  `painterly_packed_corner_normal`, the `std::equal` flat test), `src/painterly/kernel/globals.h` (`KernelPainterlyMesh`,
  `tri_corner_normals`), `src/painterly/kernel/geom/triangle.h` (`painterly_triangle_shading_normal`),
  `src/blender/python.cpp` (`add_mesh`), `src/blender/addon/sync/geometry.py` (`_mesh_arrays`, the corner-normal gather),
  `src/test/test_scene.cpp` (the `packed` doctest).

## Create / Modify

- Modify: `src/painterly/scene/mesh.{h,cpp}` (`tri_smooth`, one byte per triangle, empty means "infer"; `validate()`
  checks its length and that it is empty when `corner_normals` is), `src/painterly/scene/scene.{h,cpp}`
  (`add_mesh` takes it, last, defaulted so C++ callers are unchanged), `src/painterly/scene/device_scene.{h,cpp}` and
  `src/painterly/kernel/globals.h` and `src/painterly/kernel/geom/triangle.h` (a per-triangle smooth array, below),
  `src/blender/python.cpp`, `src/blender/addon/sync/geometry.py`, `src/test/test_scene.cpp`,
  `tests/blender/test_sync_geometry.py`.
- Create: only if a test file is the cleaner home, `src/test/test_mesh_smooth.cpp` (register it in
  `src/test/CMakeLists.txt`).
- Do not touch: `_painterly.pyi` (the steward commit `binding-2` has the signature and the stub), `third_party/`,
  `docs/spec.md`.

## Steps

1. Preconditions (quote): the `tri_smooth` stub in `python.cpp` from the steward commit; the `std::equal` flat test of
   `packed` in `device_scene.cpp`; how `painterly_triangle_shading_normal` chooses between corner normals and
   `isect.Ng`; and every other reader of `tri_corner_normals` (`grep -rn "tri_corner_normals\|has_corner_normals" src`):
   if the SVM's N comes from another function, that one needs the flat branch too.
2. Core storage. `PainterlyMesh::tri_smooth` (`std::vector<uint8_t>`, 0 flat, 1 smooth); `add_mesh` converts the Python
   bool or uint8 array (nonzero is smooth), with the validation of the pyi: `TypeError` for a wrong dtype or rank,
   `ValueError` for a length other than T or a flag given without `corner_normals`.
3. Device update. When `tri_smooth` is given: a smooth triangle runs `painterly_packed_corner_normal` on each of its three
   corners (also when the three are equal); a flat triangle's corner normals are stored unchanged and unused. Write a
   per-triangle flat array into the device scene (`tri_flat`, one byte per triangle of every mesh, 0 for a mesh
   without corner normals or without a flag), and in `painterly_triangle_shading_normal` (the one reader of the corner
   block, used by the path, the passes and the SVM's `shader_data.h:107`) take `isect.Ng` when the triangle's
   `tri_flat` is 1. When `tri_smooth` is empty: the `packed` rule exactly as today and `tri_flat` all 0, so every
   existing caller is bit-identical (the doctests and goldens of step 8 must not move).
4. Add-on. In `geometry.py`, export the smooth flag per loop triangle and pass it as `tri_smooth`. Cycles takes a face
   as smooth when `sharp_face` is false or absent (`blender/mesh.cpp:742-752`). First check which Python spelling the
   bundled Blender 5.2 has, with a throwaway assertion in a test run through `make.sh test-blender`, not by running
   Blender directly: `MeshLoopTriangle.use_smooth`, else `mesh.polygons[...]use_smooth` gathered through
   `loop_triangles.polygon_index` (the existing reference-blend helper reads `polygons.foreach_get("use_smooth")`,
   `tests/blender_it/test_reference_blend.py:488`), else the `sharp_face` attribute
   (`mesh.attributes["sharp_face"]`, boolean on the face domain; absent means all smooth). Use the first that exists
   and quote it in the commit message. Fill a preallocated bool array with `foreach_get`, as the other arrays are
   (the module's `_foreach_get`), no per-triangle loop. A mesh whose normals domain is Face
   (`mesh.normals_domain == 'FACE'` if the Python API has it) is all flat, as `mesh.cpp:752`.
5. Doctests (`src/test/test_scene.cpp` or `test_mesh_smooth.cpp`):
   a. a smooth plane (two triangles, `tri_smooth` all 1, all six corner normals (0, 0, 1)): the shading normal the
      kernel returns equals `packed_normal(make_float3(0, 0, 1)).decode()` bit for bit, transformed as the other
      packed tests do; compare with the same call without `tri_smooth` and show they differ by the one quantum, so the
      test would fail on `packed` alone;
   b. a flat triangle with three distinct corner normals and `tri_smooth` 0: the normal equals the geometric normal
      `(v1 - v0) x (v2 - v0)`, normalized, not the interpolation;
   c. a smooth triangle with distinct corner normals and flag 1: the same as today's unflagged result;
   d. a mixed mesh (one smooth and one flat triangle) reads each as flagged;
   e. validation: wrong length, wrong dtype, flag without `corner_normals`.
6. Add-on tests (`tests/blender/test_sync_geometry.py`): a mesh with a flat-shaded and a smooth-shaded face exports a
   `tri_smooth` of the right per-triangle values (a quad face gives two triangles with the same value); an all-smooth
   mesh exports all ones; the array is the contract's dtype and shape (T,).
7. Mutations (scratch copies; each fails at least one test): the flag inverted in the sync; `packed` applied to flat
   triangles; the flag ignored in the kernel (interpolation for a flat triangle); the `tri_smooth` empty path
   changed to treat every triangle as smooth.
8. `make.sh check test-blender vendor-check audit`, then `blender-it` for the golden scenes that read N on a smooth
   mesh (`smooth_sphere_*` in `tests/blender_it/golden_batch_18_scenes.py`: their numbers must not get worse: a flat
   plane in other scenes must still be exact) and, if a new golden is cheap, a smooth plane under the Fresnel node.

## Acceptance

1. All targets exit 0; the oracle, T5.4 and every golden unchanged or better (state each smooth-sphere number
   before and after in the commit message).
2. The doctests and Python tests of steps 5 and 6 pass; every mutant fails at least one.
3. A smooth plane's N matches Cycles' packed normal bit for bit; a flat triangle uses `Ng`.
4. Gate green for the committed HEAD.

## Prerequisites

`steward: binding-2` and the task `packed` landed (`1aab4a3`). Independent of MESHATTR.

## Commit

`V1X-SMOOTHFLAG: per-triangle smooth flag; smooth planes packed, flat triangles use Ng`, with the before and after
table.
