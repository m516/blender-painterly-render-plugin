# Binding revision 1: the `_painterly.pyi` diff for the v1.x wave (for Opus's steward commit)

Drafted 2026-11-16 by Sonnet from `docs/decisions/V1X-rulings-2026-11-16.md` (R6, R8, R10) and
`docs/tasks/V1X/NODES-batch-21.md` ("Results", deviation 1). `src/blender/_painterly.pyi` is a CONTRACT file and is
**not edited here**. The diff below applies to the unedited file with `git apply` (checked against this branch's base
`187f85a`), parses with `ast`, and passes `ruff check` and `ruff format --check` at the repository's settings.

## What the diff does, by ruling

| Ruling | Change | Cycles source of each default |
|---|---|---|
| R10, mesh attributes (A20-1, NODES-batch-20) | `add_mesh(..., attributes=None)`; the types `AttributeDomain`, `AttributeStd`, `MeshAttribute`; std `"uv"`, `"vertex_color"`, `"uv_tangent"`, `"uv_tangent_sign"` | `blender/mesh.cpp:90-318` (attributes); `scene/attribute.cpp:700-716`, `:820-845` (the tangent attributes are corner `float3` and corner `float`) |
| R10, Object Info | `add_object(..., color=(0.0, 0.0, 0.0), alpha=0.0, pass_index=0, random_id=0)`, `add_shader(..., pass_index=0)` | `scene/object.cpp:82-85` (`SOCKET_COLOR color` zero, `SOCKET_FLOAT alpha` 0.0f, `SOCKET_UINT random_id` 0, `SOCKET_INT pass_id` 0), `scene/shader.cpp:79` (`pass_id = 0`) |
| R10, viewport | `set_object_transform(object, object_to_world)`, `remove_object(object)` | none (the viewport card, `VIEWPORT-interactive-viewport.md`, "Proposed steward changes" 1) |
| R6 | `set_colour_rows(xyz_to_rgb, rec709_to_rgb)` | `scene/shader.cpp:995-1023`, `util/colorspace.cpp:737-793` |
| R8 | `clip=(0.0, 1e30)` on `set_camera_perspective` and `set_camera_orthographic` | `scene/camera.cpp:136-137` (Cycles' own defaults are 1e-5 and 1e5; see "Choices" below) |
| Node batch 21 (Vector Curves) | the comment on array parameters names VECTOR_ARRAY as a third array type | `VectorCurvesNode.inc:5` |

Deferred by the ruling and absent from the diff: `Session.film(out, ...)` (film into a caller buffer) and the
asynchronous snapshot.

## Choices the diff makes (for Opus to overrule)

1. **Defaults keep every existing caller bit-identical.** `color`, `alpha`, `pass_index` and `random_id` (and `add_shader`'s `pass_index`)
   take Cycles' socket defaults, which are the zero-initialised values the core already has
   (`device_scene.cpp:348`, the `cycles_object{}`), so no existing render changes. The clip default is `(0.0, 1e30)`
   (no clipping), **not** Cycles' `(1e-5, 1e5)`: a nearclip of 1e-5 would move every camera ray's origin by `1e-5 / z`
   and change the bits of existing core tests. The add-on always passes Blender's `clip_start` and `clip_end`
   (defaults 0.1 and 1000 in Blender).
2. **`corner_uvs` stays.** It remains the active render UV map's fast path. A `std = "uv"` entry is an alternative to it,
   and giving both is a `ValueError`, so a mesh has one `ATTR_STD_UV` source. The add-on keeps passing `corner_uvs` for
   the active render map and passes every other UV map as a named entry. (A20-1 asked whether `corner_uvs` folds into
   `attributes`; this keeps it separate, because folding changes every existing call.)
3. **Tangent names.** A named tangent follows Cycles' naming (`scene/shader_nodes.cpp:7737-7799`): the entries are
   named `<uv map>.tangent` and `<uv map>.tangent_sign`, and the core registers the `.undisplaced_tangent` and
   `.undisplaced_tangent_sign` twins from the same data (Painterly has no true displacement, so they are equal), as it
   registers `ATTR_STD_UV_TANGENT_UNDISPLACED` and `ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED` for the std entries.
4. **`remove_object` is a tombstone.** The index is never reused and no other index moves, so `object_id` maps and
   the add-on's per-object tables stay valid. The alternative (compacting indices) would force the viewport to remap.
5. **`set_colour_rows` is per scene and reset by `clear()`.** The viewport clears and rebuilds the scene, and the sync
   calls it every time; a scene that never calls it keeps today's Linear Rec.709 rows.
6. **Signed `pass_index`.** Blender's `pass_index` is a signed int property; Cycles' `pass_id` is `int` too. Only
   `random_id` is unsigned.

## The `python.cpp` side (the steward commit, as in `fcc428a`)

`src/blender/python.cpp` is not CONTRACT, but `tests/core/test_api_contract.py` compares every pyi name, parameter
and default with the built module, so the steward commit must carry stubs that make it pass, and the cards below fill
them in. The minimum for the contract test:

- `add_mesh`: `nb::arg("attributes") = nb::none()`; accept and validate the sequence (the card MESHATTR implements
  storage).
- `add_object`: `nb::arg("color") = std::make_tuple(0.0, 0.0, 0.0)`, `nb::arg("alpha") = 0.0`,
  `nb::arg("pass_index") = 0`, `nb::arg("random_id") = 0`. (nanobind reports the default's Python value, and
  `_defaults_match` compares tuples element by element.)
- `add_shader`: `nb::arg("pass_index") = 0`.
- `set_object_transform`, `remove_object`, `set_colour_rows`: bound, raising `NotImplementedError` until their cards
  land (OBJINFO, VIEWPORT-EDITS, COLOUR-ROWS).
- `set_camera_perspective`, `set_camera_orthographic`: `nb::arg("clip") = std::make_tuple(0.0, 1.0e30)`; accept and
  ignore until the CAMERA-CLIP card.

## Tests that read the pyi

- `tests/core/test_api_contract.py` (names, parameter names, defaults, `**kwargs`): passes with the steward stubs.
- Nothing else enumerates `Scene` methods. `tests/blender/test_viewport.py` and `tests/blender/test_sync_geometry.py`
  call `add_mesh` and `add_object` positionally and by keyword with the old parameters, which the new ones follow.

## Cards that depend on this commit ("steward: binding")

MESHATTR, OBJINFO, VIEWPORT-EDITS, COLOUR-ROWS, CAMERA-CLIP, NODES-vector-curves, and (through MESHATTR) NORMALMAP and
ATTRS (`docs/tasks/V1X/NETWORK.md`).

## The diff

```diff
--- a/src/blender/_painterly.pyi
+++ b/src/blender/_painterly.pyi
@@ -7,6 +7,7 @@
 # world space unless noted. Indices returned by add_* are dense, starting at 0.
 """Native core of the Painterly render engine (mirrors Cycles' _cycles)."""
 
+from collections.abc import Sequence
 from typing import Literal, TypedDict
 
 import numpy as np
@@ -49,6 +50,22 @@
 ImageInterpolation = Literal["linear", "closest", "cubic", "smart"]  # types_image.h:23-29
 ImageExtension = Literal["repeat", "extend", "clip", "mirror"]  # types_image.h:79-91
 
+# Named mesh attributes (V1X binding revision 1, R10; Cycles' blender/mesh.cpp:90-318). The domain
+# is the attribute's element: "vertex" (V, k), "face" (T, k), "corner" (T, 3, k), where T indexes
+# the triangles of add_mesh and k is the number of components (1 to 4).
+AttributeDomain = Literal["vertex", "face", "corner"]
+# What the attribute is also known as. "uv": the active render UV map (ATTR_STD_UV), corner, k = 2.
+# "vertex_color": the default colour attribute (ATTR_STD_VERTEX_COLOR), corner, k = 4.
+# "uv_tangent" and "uv_tangent_sign": the tangent of the active render UV map, corner, k = 3 and
+# k = 1 (ATTR_STD_UV_TANGENT, ATTR_STD_UV_TANGENT_SIGN, and their undisplaced twins, which are
+# equal because Painterly has no true displacement).
+AttributeStd = Literal["", "uv", "vertex_color", "uv_tangent", "uv_tangent_sign"]
+# (name, domain, std, data). data is float32, or uint8 (T, 3, 4) for a byte colour on "corner"
+# (ATTR_ELEMENT_CORNER_BYTE: the kernel converts sRGB to linear, as Cycles' does).
+MeshAttribute = tuple[
+    str, AttributeDomain, AttributeStd, npt.NDArray[np.float32] | npt.NDArray[np.uint8]
+]
+
 class Scene:
     def __init__(self) -> None: ...
     def clear(self) -> None: ...
@@ -64,16 +81,20 @@
     # graph's output. Unknown type, parameter, socket or enum names raise ValueError naming them;
     # a wrong value type raises TypeError. Returns the shader index.
     # A parameter's value is a bool, an int, a float, a 3-sequence of reals (COLOR, VECTOR, POINT),
-    # three or four rows of four reals (TRANSFORM), a str, or, for the two array parameter types of
-    # Cycles' node definitions, a sequence of those scalar values: a sequence of floats for
-    # FLOAT_ARRAY and a sequence of 3-sequences for COLOR_ARRAY (RGBRampNode.inc:5-6,
-    # RGBCurvesNode.inc:5). A table parameter is passed by member name, like every other parameter.
+    # three or four rows of four reals (TRANSFORM), a str, or, for the three array parameter types
+    # of Cycles' node definitions, a sequence of those scalar values: a sequence of floats for
+    # FLOAT_ARRAY and a sequence of 3-sequences for COLOR_ARRAY and VECTOR_ARRAY
+    # (RGBRampNode.inc:5-6, RGBCurvesNode.inc:5, VectorCurvesNode.inc:5). A table parameter is
+    # passed by member name, like every other parameter.
     # An image node's (`image_texture`, `environment_texture`) reserved parameter `image` is a
-    # `Scene.add_image` index: the node samples that image.
+    # `Scene.add_image` index: the node samples that image. `pass_index` is the Material Index
+    # output of Object Info (KernelShader.pass_id; Cycles' Shader::pass_id, scene/shader.cpp:79,
+    # default 0). It is stored as a signed int, as Blender's Material.pass_index is.
     def add_shader(
         self,
         nodes: list[tuple[str, dict[str, object], dict[str, object]]],
         links: list[tuple[int, str, int, str]],
+        pass_index: int = 0,
     ) -> int: ...
     # A material whose lobes and emission come from `shader` (BRIEF.md:35). Returns the material
     # index.
@@ -109,6 +130,11 @@
         corner_normals: npt.NDArray[np.float32] | None = None,  # (T, 3, 3) object space
         corner_uvs: npt.NDArray[np.float32] | None = None,  # (T, 3, 2) the active render UV map
         generated: npt.NDArray[np.float32] | None = None,  # (V, 3) Blender's texture space
+        # Named attributes. A name is unique per mesh, and so is each non-empty std. A std "uv"
+        # entry and `corner_uvs` are alternatives (giving both is a ValueError), and a std fixes
+        # its domain, component count and dtype (a mismatch is a ValueError). Shapes and dtypes are
+        # validated as `corner_uvs` is: TypeError for a wrong dtype or rank, ValueError otherwise.
+        attributes: Sequence[MeshAttribute] | None = None,
     ) -> int: ...
     # --- images for shader graphs (BRIEF.md:259-262) ---
     # `pixels` is (H, W, 4): uint8 for a byte image, float32 for a float image, row 0 at v = 0,
@@ -127,16 +153,52 @@
         extension: ImageExtension = "clip",
         converted: npt.NDArray[np.float32] | None = None,
     ) -> int: ...
+    # The defaults of color, alpha, pass_index and random_id are Cycles' socket defaults
+    # (scene/object.cpp:82-85). They are what Object Info reads (Color, Alpha, Object Index,
+    # Random). `random_id` is Cycles' unsigned Random ID (a negative one raises ValueError);
+    # `pass_index` is signed, as Blender's Object.pass_index is.
     def add_object(
         self,
         mesh: int,
         object_to_world: npt.NDArray[np.float32],  # (3, 4) or (4, 4) row-major
         object_id: int = -1,
-    ) -> int: ...
+        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
+        alpha: float = 0.0,
+        pass_index: int = 0,
+        random_id: int = 0,
+    ) -> int: ...
+    # Incremental edits for the viewport. Both take an index that add_object returned; an unknown
+    # or removed index raises ValueError. set_object_transform replaces the object's
+    # object_to_world (the shapes of add_object). remove_object stops the object being intersected.
+    # Neither changes any other index: a removed index is not reused, so add_object keeps
+    # returning one more than the largest index so far.
+    def set_object_transform(
+        self,
+        object: int,
+        object_to_world: npt.NDArray[np.float32],  # (3, 4) or (4, 4) row-major
+    ) -> None: ...
+    def remove_object(self, object: int) -> None: ...
+    # --- colour management (V1X-COLOUR, R6) ---
+    # The scene-linear working space's rows, which Cycles derives from OCIO at start-up
+    # (scene/shader.cpp:995-1023; util/colorspace.cpp:737-793): xyz_to_rgb[i] is Cycles'
+    # xyz_to_r, xyz_to_g, xyz_to_b (i = 0, 1, 2) and rec709_to_rgb[i] its rec709_to_r,
+    # rec709_to_g, rec709_to_b. Both are (3, 3) float32, row-major. The core derives rgb_to_y,
+    # white_xyz and the thin-film table from them exactly as Cycles' init_xyz_transforms does.
+    # Without a call, and after clear(), the rows are Linear Rec.709's: the oracle and the C++
+    # tests rely on that.
+    def set_colour_rows(
+        self,
+        xyz_to_rgb: npt.NDArray[np.float32],  # (3, 3)
+        rec709_to_rgb: npt.NDArray[np.float32],  # (3, 3)
+    ) -> None: ...
 
     # --- camera, world, integrator ---
     # Cameras take no jitter: the integrator socket `jitter` (a fraction of the fitted image side,
-    # SPEC §7) is the only jitter knob, converted per camera type in the core.
+    # SPEC §7) is the only jitter knob, converted per camera type in the core. The perspective and
+    # orthographic cameras also take the clip (clip_start, clip_end) of SPEC §7 (R8), in scene
+    # units. The default (0.0, 1e30) clips nothing, so a call without it renders as before; the
+    # add-on passes Blender's Camera.clip_start and clip_end. ValueError unless
+    # 0 <= clip_start < clip_end.
     def set_camera_smallpaint(self, width: int, height: int) -> None: ...
     def set_camera_perspective(
         self,
@@ -146,6 +208,7 @@
         camera_to_world: npt.NDArray[np.float64],  # (3, 4) or (4, 4) row-major
         # the fitted image side (Blender sensor_fit, resolved by the add-on)
         fit: Literal["horizontal", "vertical"],
+        clip: tuple[float, float] = (0.0, 1.0e30),
     ) -> None: ...
     def set_camera_orthographic(
         self,
@@ -154,6 +217,7 @@
         raster_to_camera: npt.NDArray[np.float64],
         camera_to_world: npt.NDArray[np.float64],
         fit: Literal["horizontal", "vertical"],
+        clip: tuple[float, float] = (0.0, 1.0e30),
     ) -> None: ...
     def set_background(self, radiance: tuple[float, float, float]) -> None: ...
     # The world's node material: `shader` is a `Scene.add_shader` index whose graph is evaluated on
```
