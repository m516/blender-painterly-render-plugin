# V1X-PASSES: Cycles-named render passes (Depth, Normal, Position, Diffuse Color, Emission, Object/Material Index)

Status: card written 2026-11-05 by a burst worker (Claude), before any code. The binding part (Section 6) needs an Opus
steward commit to `_painterly.pyi` (CONTRACT); everything else is implementable without it.

## Goal

Painterly registers and writes the data passes a Cycles user enables in View Layer > Passes, under Cycles' names, so the
compositor's Render Layers node and the multilayer OpenEXR output carry them as with Cycles. The beauty (Combined) is
untouched: every parity and golden test stays bit-identical.

"Pass" here is a **render pass** (an output layer), never the sample pass of SPEC §0:12.

## Read first

- Cycles 5.2.2 (`.cache/vendor/blender-v5.2.2/intern/cycles`):
  - `blender/addon/engine.py:177-214` (`list_render_passes`: names, channel ids, types), `:275-277` (`register_passes`),
    `blender/addon/__init__.py:122-123` (`update_render_passes`);
  - `kernel/film/data_passes.h:53-95` (Depth, Object/Material Index, Position, Normal), `:123-127` (Diffuse Color);
  - `kernel/film/light_passes.h:429-432` (Emission: only directly visible emission goes to `pass_emission`);
  - `kernel/film/read.h:104-117` (Depth read: a buffer value of 0 reads as 1e10);
  - `kernel/camera/camera.h:549-558` (`camera_z_depth`);
  - `scene/pass.cpp:181-226` (filter and exposure flags per pass);
  - `kernel/integrator/surface_shader.h:1112-1124` (`surface_shader_average_normal`);
  - `blender/object.cpp:332` (object pass id = `Object.pass_index`), `blender/shader.cpp:1694` (material pass id =
    `Material.pass_index`).
- Painterly: `src/painterly/kernel/integrator/path.h` (`painterly_trace_pixel`, `painterly_primary_object_id`),
  `src/painterly/integrator/{buffers,path_trace}.{h,cpp}`, `src/painterly/session/session.{h,cpp}`,
  `src/blender/addon/{engine,session,film}.py`, `src/blender/_painterly.pyi` (Session).

## 1. The passes and their Cycles definitions

| Blender pass name | View-layer property | Channels | Cycles definition | Cycles sample rule | Cycles miss value |
|---|---|---|---|---|---|
| `Depth` | `use_pass_z` | 1, `"Z"`, VALUE | `camera_z_depth(P)`: camera-space z of the hit for perspective/orthographic, distance to the camera position otherwise (camera.h:549-558) | sample 0 only, overwritten, no filter (data_passes.h:54-58, pass.cpp:181-184) | buffer 0, read as `1e10` (read.h:116) |
| `Position` | `use_pass_position` | 3, `"XYZ"`, VECTOR | world-space `sd->P` | sample 0 only, no filter (data_passes.h:67-70, pass.cpp:188-191) | 0 |
| `Normal` | `use_pass_normal` | 3, `"XYZ"`, VECTOR | world-space closure-weighted average of the BSDF normals, `sd->N` when there are none (surface_shader.h:1112-1124) | averaged over samples (data_passes.h:77-80) | 0 |
| `Object Index` | `use_pass_object_index` | 1, `"X"`, VALUE | `Object.pass_index` of the hit object (object.cpp:332) | sample 0 only, no filter (data_passes.h:59-62) | 0 |
| `Material Index` | `use_pass_material_index` | 1, `"X"`, VALUE | `Material.pass_index` of the hit shader (shader.cpp:1694) | sample 0 only, no filter (data_passes.h:63-66) | 0 |
| `Diffuse Color` | `use_pass_diffuse_color` | 3, `"RGB"`, COLOR | sum of the diffuse closures' weights at the first non-transparent camera hit, times throughput (data_passes.h:123-127) | averaged | 0 |
| `Emission` | `use_pass_emit` | 3, `"RGB"`, COLOR | emission seen directly by a camera path before any scattering (light_passes.h:429-432); exposure applies (pass.cpp:214-218) | averaged | 0 (the background goes to `Environment`, not here) |

All data passes are written only while `PATH_RAY_TRANSPARENT_BACKGROUND` is set (data_passes.h:34-36), i.e. at the
first hit of a camera ray and of its straight transparent continuations.

`Alpha`: Cycles has no separate Alpha pass; alpha is the A channel of `Combined` (engine.py:184). Painterly's Combined
already has 4 channels with A = 1 (`film._rgba`). Film transparency is a separate feature and not in this card.

Not covered (no Painterly counterpart yet, listed so nobody assumes they work): Mist, Vector, UV, Roughness, the
light-component passes (Diffuse/Glossy/Transmission Direct/Indirect), Environment, AO, Shadow Catcher, Cryptomatte.

## 2. What Painterly can write at the first hit

Painterly's primary ray is jittered by up to `jitter` of the fitted image side (SPEC §7), which is the painterly look,
not a pixel filter. Averaging Normal/Diffuse Color over those rays would blur them by the brush size. The data passes
therefore come from the **unjittered primary ray**, the same ray as the existing object_id buffer
(`painterly_primary_object_id`, path.h; SPEC §0's "object_id buffer"). They are computed once per pixel before the
sample passes, like `render_object_id`, and never touch `combined` or `k_consumed`. Where the first hit is the same
over the pixel footprint (a flat surface filling the pixel), this equals Cycles' value exactly: Cycles' sample-0 value
and its average agree there.

| Pass | Painterly value at the unjittered first hit | Miss |
|---|---|---|
| Depth | perspective/orthographic: `dot(P - t, normalize(R·(0,0,-1)))` with `camera_to_world = [R|t]` (rigid: the add-on divides the scale out, `sync/camera.py:85-86`), which is Cycles' camera-space z; smallpaint camera: `len(P - ray.o)` (Cycles' "otherwise" branch) | 0 in the core; the add-on writes `1e10` for 0 as read.h:116 does |
| Position | `P = ray.o + ray.d * t` | 0 |
| Normal | the shading normal `N` that `painterly_trace_pixel` uses at depth 0 (triangles flipped to face the ray when `two_sided`, SPEC §6; analytic: smallpaint's normal) | 0 |
| Object Index | the core `object_id` (existing buffer), mapped by the add-on to `Object.pass_index` | 0 |
| Material Index | the core material index of the hit, mapped by the add-on to `Material.pass_index` | 0 (core: -1) |
| Diffuse Color | sum of the weights of the hit's `LOBE_DIFFUSE` lobes (constant or SVM material) | 0 |
| Emission | the hit's emission term `0.0 + E·emission_gain` (spot falloff applied), i.e. what the Combined gets from a directly seen emitter; the add-on maps it with the Combined pass's own film function at one pass | 0 |

Known differences from Cycles, by design or deferred:
- Normal is the geometric/interpolated shading normal; Painterly's lobes carry no per-closure normal (Bump and Normal
  Map are not yet in the node table), so `surface_shader_average_normal`'s weighting has nothing to weight.
- Transparent first hits: Cycles continues through `SD_TRANSPARENT` surfaces below the alpha threshold; Painterly
  records the first hit whatever its lobes are.
- Lights: Cycles writes no data pass where a camera ray hits a light; Painterly's ghost spheres and area-light meshes
  are geometry, so they get depth/normal/position. Their object and material indices map to 0 (they are not in the
  add-on's pass-index maps).

## 3. Core (no CONTRACT change)

- `src/painterly/kernel/film/data_passes.h` (new, Cycles' file name): `PainterlyDataPassSample` and
  `painterly_primary_data_passes(kg, row, col)`, built from the same calls as `painterly_trace_pixel`'s depth 0.
- `src/painterly/integrator/buffers.{h,cpp}`: the `PainterlyDataPass` bit flags; `data_passes` (flags) and one float32
  (`material_index`: int32) vector per flag, sized by `reset(width, height, data_passes)` only when the flag is set, so
  a render without data passes allocates and computes nothing new.
- `src/painterly/integrator/path_trace.{h,cpp}`: `render_data_passes()`, parallel over rows like `render_object_id`.
- `src/painterly/session/session.{h,cpp}`: `start(passes, batch, data_passes = 0)`; the worker calls
  `render_data_passes()` after `render_object_id()`.
- `combined`, `k_consumed`, the sample loop and `painterly_trace_pixel` are not modified.

## 4. Add-on

- `engine.list_render_passes(scene, view_layer)` yields `("Combined", "RGBA", "COLOR")` and then the enabled data
  passes of Section 1 in Cycles' order, with Cycles' names, channel ids and types; `register_passes` registers them
  (Cycles' engine.py:275-277). Only passes the native module can deliver are listed (see Section 6).
- `film.py`: pure numpy mappings: Depth miss to 1e10, index lookup to pass_index (miss 0), Emission through the
  Combined pass's mapping at one pass, and the row flip.
- `session.py`: writes each registered data pass with `rect.foreach_set` at the final write (the data passes are
  complete after the first batch, so the final write is enough).
- `sync`: `SyncStats` records the `pass_index` of every synced object id and of every core material index, so the
  index passes need no second walk of the depsgraph.
- `ui.py`: a View Layer > Passes > Data panel for the PAINTERLY engine with the supported toggles.

## 5. Tests

- C++ (`src/test/test_data_passes.cpp`): `render_data_passes` equals `painterly_primary_data_passes` per pixel; flags
  0 allocates nothing; a fronto-parallel plane gives depth = distance, normal = (0,0,1), position on the plane; a miss
  gives zeros and material -1; `combined` and `k_consumed` after `render_passes` are identical with and without the
  data passes (beauty untouched).
- Python unit (`tests/core/test_film_data_passes.py`): the film mappings, no bpy.
- Blender (`tests/blender/test_render_passes.py`): registered pass names match Cycles' for the same view-layer flags;
  a rendered multilayer EXR has those layers; on a plane filling the frame, facing a perspective camera, Painterly's
  Depth and Normal equal Cycles' within float32 round-off (Cycles' arithmetic there is float32).

## 6. Proposed binding amendment (needs Opus: `_painterly.pyi` is CONTRACT)

The add-on can only read what `Session` exposes: today `combined()`, `k_consumed()` and `object_id()`. Object Index
works with that. Depth, Position, Normal, Diffuse Color, Emission and Material Index need this addition to the
`Session` class of `_painterly.pyi`:

```python
DataPass = Literal["depth", "position", "normal", "diffuse_color", "emission", "material_index"]


class Session:
    def start(self, passes: int, batch: int = 1, data_passes: list[DataPass] = []) -> None:
        """Begin rendering asynchronously. `data_passes` names the first-hit data passes to compute
        (from the unjittered primary ray, like object_id); unknown names raise ValueError.

        Output is bit-identical for any threads/batch (SPEC §3); data passes never change combined().
        """

    def data_pass(self, name: DataPass) -> npt.NDArray[np.float32] | npt.NDArray[np.int32]:
        """The data pass `name` of the unjittered primary hit, row 0 = top (SPEC §0): (H, W) float32
        for "depth" (0 on a miss), (H, W, 3) float32 for "position", "normal", "diffuse_color" and
        "emission" (the emission term E·emission_gain, 0 on a miss), (H, W) int32 core material
        index for "material_index" (-1 on a miss). Raises ValueError for a name that was not
        requested in start()."""
```

Opus makes the amendment (coordinator, 2026-11-05); this branch holds no binding change. The add-on is written
against it: `passes.native_has_data_passes()` checks for `Session.data_pass`, and until it exists the add-on registers
and writes Object Index only, starts the session exactly as before, and the Blender tests that need the amendment skip
with the reason "needs the V1X-PASSES binding amendment". The python.cpp side is small: `start` maps the names to
`PainterlyDataPass` flags for `PainterlySession::start(passes, batch, flags)`, and `data_pass` copies the matching
`buffers_copy()` vector with the existing `numpy_copy` helper (python.cpp:1142), shaped as above.

SPEC wording, if Opus wants it in SPEC §0 next to the object_id buffer: "The data passes (Depth, Position, Normal,
Diffuse Color, Emission, Material Index) are taken, like the object_id buffer, from the unjittered primary hit; they
never change the combined sums."
