# Binding revision 2: a per-triangle smooth flag on `add_mesh` (for Opus's steward commit)

Drafted 2026-11-17 by Sonnet. `src/blender/_painterly.pyi` is a CONTRACT file and is **not edited here**. The diff
below applies to this branch's `_painterly.pyi` (the file with binding revision 1 applied) with `git apply`, and
`ruff check` and `ruff format --check` pass on the result. Steward step name: `steward: binding-2`.

## Why

Task `packed` (commit `1aab4a3`, "V1X-NORMALS") packs a smooth mesh's corner normals as Cycles does. Cycles decides per
triangle from the mesh's smooth flag: `Mesh::smooth` is filled from Blender's `sharp_face` attribute
(`intern/cycles/blender/mesh.cpp:719-752`), a smooth triangle reads its packed corner normals, and a flat triangle
uses the geometric normal (`intern/cycles/kernel/geom/shader_data.h:197`, `kernel/geom/primitive.h:69-75`, the
`SHADER_SMOOTH_NORMAL` bit). The `add_mesh` contract has no such flag, so `packed` takes a triangle whose three corner
normals are bitwise equal as flat (`device_scene.cpp`, `painterly_packed_corner_normal` and the `std::equal` test at the
corner-normal copy). Known gap, named in that commit: a smooth triangle with three equal corner normals (a smooth
plane) is left unpacked and differs from Cycles by one quantum, 2 / 65535. The converse also exists: a flat triangle
whose corner normals differ cannot occur from Blender, but nothing in the contract forbids it.

## What the diff does

`add_mesh` gains one trailing keyword, `tri_smooth`, after `attributes`, so every positional caller still works.

| Item | Value |
|---|---|
| Type | `(T,)` `bool` or `uint8` array; nonzero is smooth |
| Default | `None`: the rule of `1aab4a3` (bitwise-equal corner normals are flat, any other triangle is smooth), so every existing caller is bit-identical |
| Needs | `corner_normals`; a flag without them is a `ValueError` (there is nothing to flag) |
| Rule when given | smooth: the packed corner normals interpolated (`primitive.h` smooth branch); flat: the geometric normal `Ng` (`primitive.h:69-75`), whatever the corner normals hold |
| Errors | `TypeError` for a wrong dtype or rank, `ValueError` for a wrong length, as `tri_material` is validated |
| Cycles source | `blender/mesh.cpp:719-752` (the `smooth` array), `kernel/geom/shader_data.h:197`, `kernel/geom/primitive.h:69-75` |

## The python.cpp stub (the steward commit must carry it)

`tests/core/test_api_contract.py` compares every pyi name, parameter and default with what nanobind reports
(`test_every_public_name_and_parameter_matches_the_pyi`, `test_every_public_default_matches_the_pyi`: parameter names
in order, and each default by `ast.literal_eval`). `None` is the only default, so the stub is:

- in `src/blender/python.cpp`, `add_mesh`'s lambda takes one more `nb::object tri_smooth` after `attributes`, and the
  registration ends `nb::arg("attributes") = nb::none(), nb::arg("tri_smooth") = nb::none()`;
- the lambda accepts and ignores it until the card SMOOTHFLAG lands. Optionally, like the `attributes` stub, it may
  check `tri_smooth.is_none()` or that it is an array, but it must not change what a call without it does.

No other binding changes. Nothing else enumerates `Scene` methods.

## Choices for Opus

1. **Trailing keyword, not a mandatory array.** `None` keeps the heuristic, so the 1aab4a3 behaviour and all existing
   tests (`src/test/test_scene.cpp`, the goldens) stay bit-identical. The add-on always passes the flag. The alternative,
   making the flag required whenever `corner_normals` is given, breaks every C++ and Python caller that builds a mesh
   by hand.
2. **bool or uint8.** `foreach_get` on a Blender boolean property fills a bool array, and numpy tests pass `uint8`
   easily; accepting both costs one cast. Nonzero is smooth.
3. **Flag without normals is an error.** The alternative, ignoring it, hides a mistake. Cycles' own smooth meshes always
   have normals (`use_corner_normals`, `mesh.cpp:631`, `:755`).
4. **Flat triangles use `Ng`, not stored normals.** The card stores the flag in the device scene and has the kernel
   take `isect.Ng` for a flat triangle (`kernel/geom/triangle.h`), as Cycles does. The alternative is to write the
   host-computed unit geometric normal into the corner block, which needs a host-side cross product that must equal
   the BVH's float `Ng` bit for bit; it is rejected for that reason.
5. **The `sharp_face` convention.** Cycles takes a face as smooth when `sharp_face` is false or absent
   (`mesh.cpp:742-752`); the add-on mirrors that (card step 5), so a mesh with no `sharp_face` attribute is all smooth
   unless its normals domain is Face.

## Cards that depend on this commit

`docs/tasks/V1X/SMOOTHFLAG-per-triangle-smooth.md` (also needs task `packed`).

## The diff

```diff
--- a/src/blender/_painterly.pyi
+++ b/src/blender/_painterly.pyi
@@ -135,6 +135,13 @@
         # its domain, component count and dtype (a mismatch is a ValueError). Shapes and dtypes are
         # validated as `corner_uvs` is: TypeError for a wrong dtype or rank, ValueError otherwise.
         attributes: Sequence[MeshAttribute] | None = None,
+        # Per-triangle smooth flag (Cycles' Mesh::smooth, blender/mesh.cpp:719-752): a (T,) bool or
+        # uint8 array, nonzero = smooth. Needs `corner_normals` (a ValueError without them). A
+        # smooth triangle shades with its corner normals as Cycles packs them; a flat one with its
+        # geometric normal (kernel/geom/primitive.h:69-75), whatever its corner normals say. None
+        # (the default) infers the flag per triangle: a triangle whose three corner normals are
+        # bitwise equal is flat, any other is smooth.
+        tri_smooth: npt.NDArray[np.bool_] | npt.NDArray[np.uint8] | None = None,
     ) -> int: ...
     # --- images for shader graphs (BRIEF.md:259-262) ---
     # `pixels` is (H, W, 4): uint8 for a byte image, float32 for a float image, row 0 at v = 0,
```
