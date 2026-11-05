# V1X-VIEWPORT: interactive viewport rendering (`view_update` / `view_draw`)

Written 2026-11-05 by a burst worker for Opus's review (BACKLOG.md `V1X-VIEWPORT`). `docs/plan.md:19` and `:324` put the
interactive viewport after v1; this card is that item.

## Goal

Rendered shading in the 3D viewport. The engine renders the visible region progressively, one sample pass after another,
and draws the running mean through Blender's `gpu` module. An edit or a view change cancels the running render and starts
it again. The image after N passes is the image a final render of the same camera, size and knobs has after N passes:
SPEC §3 makes the output bit-identical for any thread count and batch, and the viewport uses the same core `Session`.

## What governs it

- SPEC §0: a viewport *pass* is a sample pass; the viewport's total is the `passes` knob, as for F12.
- SPEC §3: output bit-identical for any `threads`/`batch`, so the viewport's batch only sets how often it redraws.
- SPEC §7, camera: the viewport camera is perspective or orthographic, built from a projection matrix and a camera →
  world transform as the scene camera is. Jitter is a fraction of the fitted image side; the viewport's fit is Blender's
  `AUTO` rule on the region (the larger side), since the region is the image (see "Camera" below).
- SPEC §7, film: the film is the sum over completed passes in pass order; the viewport draws `sum / passes_done`.
- SPEC §8 and §6: the drawn pixels are the Combined pass's mapping (`display_referred`, `scene_linear`, or the `blender`
  units' `L / emission_gain · exposure`), scene linear, and the scene's view transform is applied by Blender's display
  space shader (`RenderEngine.bind_display_space_shader`), as for the Render Result. A non-positive `emission_gain` in
  `blender` units has no image, as in F12.
- SPEC §9: the reference scene needs a square image with smallpaint's camera, so it is an F12 feature. In the viewport
  `reference_scene` draws nothing and says so in the viewport's status text.

## Design

The add-on mirrors Cycles' split (`intern/cycles/blender/addon/__init__.py:86-106`, `blender/session.cpp:902-972`):
`view_update` takes the depsgraph's updates and syncs, `view_draw` checks the view (camera and size), restarts when it
changed, and draws.

### A persistent core scene (`viewport.ViewportSession`)

One `_painterly.Scene` and one `_painterly.Session` live as long as the viewport engine instance (`engine.viewport`), so
the session's thread pool is kept. M6b-FIX-TQ7a (commit 3b545fd) is what makes this safe:

- `Session.start` snapshots the scene into the session's own device scene, and the device scene owns copies of the
  image arrays (CORE-1). A mutation of the persistent scene while the previous render is still finishing its pass does
  not change what that render reads.
- every mutator (`add_*`, `set_*`, `clear`) and `device_update` take the scene's mutex (CORE-2), so a mutation and a
  snapshot never interleave.

`_painterly.pyi` has no remove or update method: the scene is append-only between `clear()` calls. So with the existing
binding surface an edit has three costs:

| Change | Detected in | Action |
|---|---|---|
| geometry, transform or shading of any datablock (a depsgraph update with `is_updated_geometry`, `_transform` or `_shading`), or a change of a setting the sync reads (`units`, `emission_scale`, `ghost_lights`, `area_light_segments`, `spiral_frame`, `spiral_object`) | `view_update` | rebuild: `clear()`, the scene content (`sync.sync_content`), the camera, the integrator; restart |
| an integrator knob (every `PainterlyIntegrator` socket, and `seed` with `seed_per_frame`) | `view_update` | `set_integrator`; restart |
| the view: region size, `window_matrix`, `view_matrix` | `view_draw` (Blender sends no update for navigation; Cycles checks it in `view_draw` too, `session.cpp:913-953`) | `set_camera_*` (and `set_spiral_object`); restart |
| a depsgraph update with no flag (selection) | `view_update` | nothing |
| `threads` | `view_update` | a new core `Session` (its pool size is fixed at construction); restart |

The flags were probed with bpy 5.2.2 headless: a selection gives a `Scene` update with no flag, a move gives
`Object` with `is_updated_transform`, a material colour gives `Material`/`Object`/`Mesh` with `is_updated_shading`,
a deletion gives `Scene` with geometry and transform flags. A settings change made from Python sets no flag at all, so
settings are compared by value (a sync key and the knob dict) on every `view_update`, not trusted to a flag.

### Cancellation and restart

`restart()` is `cancel()`, `wait()` until the worker has stopped (it observes the request between passes,
`session.h`), then `start(passes, batch)` with the scene's new snapshot. The drawn pass count goes back to 0 and the
viewport keeps showing the last image until the first pass of the new render is published (Cycles keeps the old
texture the same way). Mutations made before `restart()` may overlap the old render's last pass (safe by TQ7a above).

### Pass accumulation (`ViewportSession.poll`)

`poll()` reads `progress()`; when `passes_done` grew it takes `progress()`, `combined()`, `progress()` and uses the sums
only when both pass counts agree, exactly as the F12 loop does (`session.py`, T3.14 publishes the count with the
buffers). The sums go through `session.film_rgba` (the F12 mapping, factored out of `_write_result`) and
`film.to_blender_rows`, and the result is kept as the `pixels` to draw. A `state == "error"` keeps the message for the
status text. `view_draw` calls `engine.tag_redraw()` while the session is rendering, which is how Cycles asks for the
next draw (`session.cpp:1074-1090`).

### Camera from the viewport (`camera_math.view_camera`, `sync.camera.sync_view_camera`)

Cycles rebuilds a `BlenderCamera` from the view's lens, zoom and offset (`blender/camera.cpp:920-1000`). Painterly's
core takes the projection matrix itself, so the add-on hands it the matrix Blender draws the viewport with:

- `raster_to_camera = camera_math.raster_to_camera(rv3d.window_matrix, width, height)`, the same composition the F12
  camera uses with `calc_matrix_camera`. In camera view (`view_perspective == "CAMERA"`) the window matrix already holds
  the camera's frame, the zoom and the offset, so the render lines up with the overlays without Cycles' zoom formula.
- `camera_to_world = inverse(rv3d.view_matrix)`.
- the type is read from the matrix, not from `is_perspective`: a projection matrix is orthographic exactly when its last
  row is `(0, 0, 0, 1)` (perspective has `(0, 0, -1, 0)`); this is the definition of the two projections.
- orthographic: Blender's orthographic viewport clips at `[-clip_end/2, clip_end/2]` around the view point, which
  Cycles copies (`camera.cpp:977-980`, `nearclip = -farclip`). The core's orthographic ray starts at camera z = 0
  (`kernel/camera/camera.h:125-129`), so the add-on moves `camera_to_world`'s origin back along the view axis to the
  near plane, `inverse(P) · (0, 0, -1, 1)`. A shift along the view direction does not change an orthographic image, only
  where rays start. In camera view of an orthographic camera the near plane is `clip_start`, so rays start there: the
  viewport then clips like Blender's viewport, while F12 starts at z = 0 (an existing difference of F12 from Cycles,
  not introduced here).
- `fit = camera_math.camera_fit("AUTO", width, height, 1, 1)`: the region is the image and has square pixels.
- the size is the region's `width` × `height` in pixels.

Not covered: the perspective near clip (the core has none; F12 has the same gap), panoramic cameras in camera view (the
window matrix is a plain perspective one, so they draw as perspective), viewport border render, Cycles' 0.2 s resize
debounce, and a viewport resolution divider (Cycles' "pixel size"). Each would need a named knob.

### Drawing (`display.py`)

Blender's documented engine template and Cycles' display driver (`blender/display_driver.cpp:66-75, 145-159`) draw one
RGBA half-float texture over the region with Blender's builtin image shader inside
`bind_display_space_shader(scene)` / `unbind_display_space_shader()`, premultiplied alpha blending. `display.py` does
exactly that with `gpu.types.Buffer('FLOAT', ...)`, `gpu.types.GPUTexture(format="RGBA16F")` and
`gpu_extras.presets.draw_texture_2d`. The texture is rebuilt only when `poll()` produced new pixels.

`view_draw` cannot run headless: bpy's `gpu` module raises `SystemError: ... requires the gpu module to be initialized`
outside a window. So `display.py` holds only the GPU calls and is imported lazily inside `view_draw`; every decision
(what to rebuild, when to restart, what to draw) lives in `viewport.py`, which the tests drive directly.

### Proposed steward changes (binding surface; not implemented here)

The existing API is enough for a correct viewport. These would make it cheaper, and each is a `_painterly.pyi` change
for Opus:

1. Incremental edits: `Scene.set_object_transform(object, object_to_world)` and `Scene.remove_object(object)`, so a move
   does not rebuild every mesh and shader. With them `view_update` maps the depsgraph's `is_updated_transform` on an
   instance to one call.
2. `Session.film(out, mode, ...)` or `combined(out=...)`: the mapping into a caller-owned float32 buffer, so a draw does
   not copy an (H, W, 3) float64 array and map it in numpy.
3. An asynchronous snapshot: `start()` takes `device_update` (and the Embree build) on the caller's thread, which is
   Blender's UI thread here. A heavy scene stalls the UI for one build per edit.
4. A camera near clip (`set_camera_*(..., clip=(start, end))`): would replace the orthographic origin shift and add the
   perspective `clip_start`, for F12 and the viewport alike. This also needs a SPEC §7 amendment.

TQ.7's CORE-5 (the `ShaderData{}` zeroing per hit, `hit_material.h:60`, `background_shader.h:33`) is filed here for a
measurement. Proposed method: render one node-material scene at a viewport size (1280 × 720, 16 passes) with and without
the zeroing, five runs each, and compare the per-pass time. Not done in this card.

## Create / Modify

- Create: `src/blender/addon/viewport.py` (`ViewportSession`, update classification, sync key), `src/blender/addon/display.py`
  (GPU drawing), `tests/blender/test_viewport.py`, this card.
- Modify: `src/blender/addon/__init__.py` (`view_update`, `view_draw`), `src/blender/addon/engine.py` (the facades,
  `free` drops the viewport session), `src/blender/addon/session.py` (`film_rgba` and `film_error` factored out of the
  F12 loop, behaviour unchanged), `src/blender/addon/sync/__init__.py` (`sync_content`: `build_scene` without the
  camera; `build_scene` unchanged in behaviour), `src/blender/addon/sync/camera.py` (`sync_view_camera`),
  `src/blender/addon/sync/camera_math.py` (`view_camera`), `tests/core/test_camera_math.py`.
- Do not touch: `_painterly.pyi`, `src/blender/python.cpp`, the core, `docs/spec.md`.

## Tests

Headless (`tests/blender/test_viewport.py`, `tests/core/test_camera_math.py`):

1. `view_camera`: a perspective window matrix gives `raster_to_camera` equal to `raster_to_camera(P, w, h)` and
   `camera_to_world = inverse(view_matrix)`; an orthographic one is detected as orthographic and its origin is on the
   near plane (the near-plane point maps to camera z = 0 after the shift); an invalid last row raises.
2. Classification: a selection-only update (no flags) does not rebuild; a transform, geometry or shading update does;
   a settings change in the sync key rebuilds; a knob change sets the integrator without rebuilding.
3. Restart: after an edit, the session restarts (generation increases) and `poll()` starts again from 0 passes.
4. Pass accumulation: `poll()` reports new pixels only when `passes_done` grew, and the final pixels equal
   `film_rgba` of the sums of a fresh `Session` on a scene built by `sync.build_scene`-equivalent calls with the same
   camera (bit equality, SPEC §3).
5. A view change (size or matrix) sets the camera and restarts without rebuilding.
6. `reference_scene` and `emission_gain <= 0` in `blender` units start no render and give a status message.
7. The engine registers `view_update` and `view_draw` (`tests/blender/test_registration.py` or the new file).

Not headless: the GPU draw. Manual check in Blender: Rendered shading on the default cube scene converges, navigation
restarts it, moving the cube restarts it, and Material Preview still uses EEVEE (`bl_use_eevee_viewport`).

## Acceptance

`make.sh check test-blender vendor-check audit` exit 0; the new tests pass; F12 tests unchanged.

## Commit

`V1X-VIEWPORT: interactive viewport rendering (view_update, view_draw)`.
