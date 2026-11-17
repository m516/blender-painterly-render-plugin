# Proposal: the Painterly test render, recreated exactly through Blender's interface

Planned 2026-11-17 by Sonnet, for Opus (SPEC and CONTRACT owner) and Micah. Worktree `t-exactref`, `v1x` at `3853af9`.
Request (Micah, 2026-11-17): "All I wanted out of Cycles was Blender integration. Please make it possible to recreate the
Painterly test render exactly through the Blender interface. The look and feel should match Painterly and not Cycles."
Four readers (scene, knobs, geometry, materials) reported; every claim used below was re-read at the cited lines.

## 1. The target, stated testably

**T1 (exact).** Let `S` be a scene built only through Blender's interface (standard operators and properties, plus Painterly
properties that a panel draws) after choosing the render preset "Smallpaint Reference". Rendered with the PAINTERLY engine
(400x400, 50 passes, chain `image`, seed 0), `S`'s float32 Combined buffer in `scene_linear` mode equals, bit for bit,
the oracle's `smallpaint_oracle --scene gui --halton exact --size 400 --passes 50 --chain image --seed 0 --ghost all`
(`--jitter` and the float32 knobs as `tests/blender_it/test_extension_it.py:115-143` passes them), after the same
`film.scene_linear` and `to_blender_rows` mapping the existing test uses (`test_extension_it.py:197-213`). The K counter and
object-id buffers also match (`tests/core/test_oracle_parity.py:360-362`).

Why `--halton exact` and not the oracle's default: SPEC §2 says the incremental generator misfires from K = 2^23, and a
reference-mode image chain runs almost entirely past it, so a bit-parity test always uses the exact generator. The core has
only `vdc`. Bit identity with `--halton incremental` is therefore impossible, and is not claimed.

**T2 (the picture).** The seed ensemble of `S` (16 seeds, the oracle at the same seeds with the default `--halton
incremental`) agrees with the oracle ensemble by `analysis/painterly_analysis/ensemble.py` (`compare_ensembles`, `decide`,
alpha 0.01) on every region r0..r9 and the `all.*` keys, and the reference image
`tests/data/reference/smallpaint_painterly.ppm` is measured with `metrics.measure` and reported against the same
prediction intervals. **Bit identity with the PPM itself is impossible**: it was rendered by the 2018 program with its own
random numbers, and Painterly's draws are `vdc(K)` (SPEC §2, §0 "reference image"). If the oracle's own ensemble rejects the
PPM on some key, that is an existing oracle-versus-2018 fact, recorded in the report and not a failure of this work.

**Why T1 is reachable and why the current `.blend` cannot reach it.** Three specific reasons, each a gap below:
(a) Blender objects reach the core only as triangle meshes (UV spheres, quads), so geometry differs from the oracle's
analytic ghost spheres and planes; (b) Blender stores locations, radii and light settings in float32, so `-1.9` becomes
`-1.899999976...`, which the oracle's double `-1.9` is not; (c) a Blender perspective camera is not the smallpaint camera
(`tan` of the float-rounded pi/4 is `1 + 4.4e-8`, pixel centres versus integer corners, float32 matrices;
`docs/spec.md` §7). Everything else (nodes, gains, light, knobs) is already reachable.

The closest testable target if any gap is rejected: the checkbox path (Film > Smallpaint Reference Scene) already meets T1 at
64 px and 4 passes (`tests/blender_it/test_extension_it.py:144-213`); it just is not built from Blender objects.

## 2. The gap list

Today's state is in `tools/make_reference_scene.py` and `tests/blender_it/test_reference_blend.py`.

| id | gap | evidence |
|---|---|---|
| G1 | No Blender-side analytic sphere. Geometry sync takes MESH/CURVE/SURFACE/META/FONT as triangles only; the only `add_sphere` calls are the lamp ghost and the checkbox scene | `src/blender/addon/sync/geometry.py:66,72,831-851`; `sync/light.py:270`; `sync/reference.py:132-135`; `docs/plan.md:171,321` |
| G2 | No Blender-side analytic plane (`add_plane` is called only by the checkbox scene); quads are float32 Embree triangles and the quad look is refuted at fresh seeds | `sync/reference.py:136-138`; `tests/core/test_triangle_path.py:17-34` |
| G3 | Float32 reading: locations, radii and plane offsets arrive as float32, so no value like 1.45, -4.4, 0.6 or -1.9 equals the oracle's double | `sync/light.py:267` (`float(matrix[:3,3])`); `tools/make_reference_scene.py:381-414`; `smallpaint_oracle.cpp` double table; SPEC §9 |
| G4 | No smallpaint camera for Blender scenes. `set_camera_smallpaint` is reached only with `reference_scene` on; a Blender camera with lens 18, shift -1/800, +1/800 differs by `tan` and float32 | `session.py:257-269`; `sync/camera.py:119-167`; `tools/make_reference_scene.py:42-69`; SPEC §7 |
| G5 | The preset "Smallpaint Reference" sets the checkbox and unsets `passes` (so 1024, not 50), and does not set resolution, `diffuse_gain` 0.1 or `spiral_frame` (they are pinned only in checkbox mode) | `presets/painterly/render/smallpaint_reference.py:20-51`; `sync/reference.py:72-83`; `ui.py:81-84` |
| G6 | Colour: `diffuse_gain` 1.0 and the script's albedo `cl*0.1` give a float32 product that is not the oracle's `cl*0.1`-in-the-kernel bits. Exactness needs Color = `cl` (4, 10, 12 are exact in float32) and gain 0.1 | `tools/make_reference_scene.py:435-455`; `smallpaint_oracle.cpp:42,300-302` |
| G7 | Unverified, so a probe: that mirror (Glossy white or Principled Metallic 1), glass (Glass white or Principled Transmission 1) and Diffuse nodes reach the core with weights bit-equal to `material_of` (`(1,1,1)`, `(1,1,1)` + IOR 1.5, `cl`), and that the colour-row conversion of V1X-COLOUR-ROWS is the identity on those weights | `reference.py:86-110`; `collect.h:141-177,387-403`; `sync/__init__.py:84-90` |
| G8 | Light ghost flag has no panel (`light.painterly.ghost`, default True). The target needs it True, which is the default, but "a panel draws" must hold | `properties.py:271-298`; `ui.py` (none) |
| G9 | No test builds the scene from UI-reachable operations or compares Blender with the oracle bit for bit at 400 px / 50 passes; `test_reference_blend.py` is statistical, 32 passes, `--ghost lights --chain row`, asserts r3-r7 only | `test_reference_blend.py:90-115,280-387` |

Checked and found NOT to be gaps: engine, resolution, units, display settings (operator or the Film button), world unlinked,
point light 120 W radius 0.5 (units `smallpaint`), ghost policy `all` for the lamp, `emission_gain` 2, `ray_epsilon`,
`max_depth` 20, `alpha`, `u2_mode`, `continue_after_emitter`, `jitter` 1/1400 (equals the oracle's 1/700 image-plane, SPEC §7).
Object ids do not influence pixels.

## 3. The design, per gap

All changes are add-on Python (`src/blender/addon/`). **No CONTRACT file needs a change**: `Scene.add_sphere(centre, radius,
material, intersection, object_id)`, `Scene.add_plane(normal, d, material, object_id)` and `set_camera_smallpaint(width,
height)` already exist in `src/blender/_painterly.pyi:104-120,209`; the kernel and the five CONTRACT files
(`_painterly.pyi`, `kernel/globals.h`, `kernel/types.h`, `util/types_double3.h`, `util/math_double3.h`) stay untouched. The
changes Opus owns are SPEC text (below).

**G3, decimal reading (EXACT-01).** A helper `decimal_value(x)` returns `float(str(np.float32(x)))`: the double nearest the
shortest decimal that names the float32. A float32 that the artist typed as `-1.9` reads back as the double `-1.9`; any
float32 with no short name reads as itself (the shortest repr round-trips, so it is never wrong). Used for analytic
primitives and, under units `smallpaint`, for lamp ghosts. This keeps Blender's float32 storage and makes the typed
decimal the truth, which is what "recreate exactly" means for an artist.

**G1, analytic sphere (EXACT-02).** Object properties group `object.painterly` (`PainterlyObjectSettings`): `shape` enum
{`MESH` (default), `SPHERE`, `PLANE`}, `sphere_radius` (float, default 1, unit length), `ghost` (bool, default True).
A new Object-properties panel "Painterly" (shown for our engine, mesh objects). For `SPHERE`, the sync adds no triangles for
the object, and calls `add_sphere(decimal(location), decimal(sphere_radius), material_of_slot0, "ghost"|"exact", id)`;
centre is the unparented object's world location (a parent or constraint gives a sync error naming the object, because the
decimal reading is only defined for a stored location). The object's mesh is for the viewport and the material slot.

**G2, analytic plane (EXACT-03).** `shape = PLANE` adds `plane_normal` (float vector, default (0,0,1)) and `plane_offset`
(float, default 0), SPEC §9's `n.p + d = 0`, read with `decimal_value` and normalised only when the artist's vector is
not already unit (an exact unit vector like (-1,0,0) is passed unchanged). The plane is explicit, not derived from the
object transform, because an Euler rotation of 90 degrees stores `cos = 6e-17`, which is not exactly 0. The mesh is the
viewport quad and the material carrier.

**G4, smallpaint camera (EXACT-05).** `camera.painterly.smallpaint_camera` (bool, default False), drawn in a Camera-data
"Painterly" panel. When on, `sync_camera` calls `set_camera_smallpaint(width, height)` and reports an ERROR unless the image
is square (the same message as `session.py:259-268`). Lens, sensor, shift and clip are ignored (the panel says so), and the
camera object's transform is ignored, because the smallpaint camera sits at the world origin in smallpaint axes (SPEC §1,
§7); a camera object away from the origin gets a WARNING. The viewport keeps the Blender camera.

**G5, the preset (EXACT-06).** "Smallpaint Reference" becomes the object-scene preset: `chain image`, `passes 50`,
`seed 0`, `units smallpaint`, `output_mode scene_linear`, the Raw view and pins as today, `diffuse_gain 0.1`,
`spiral_frame smallpaint`, resolution 400x400 at 100 %, and **no** `reference_scene`. The old checkbox preset moves to
"Smallpaint Reference Scene (built-in)". Also sets `render.dither_intensity 0`.

**G6/G7, materials (EXACT-07 probe).** Authoring rule: diffuse Color = `cl` (typed as 4, 4, 12 and so on) with Path > Diffuse
Gain 0.1 (the preset); mirror = Glossy BSDF, GGX, Roughness 0, Color white; glass = Glass BSDF, GGX, Roughness 0, Color white,
IOR 1.5. The probe compares the weights the sync hands the core with those of `reference.material_of`. If a node form is not
bit-equal, the probe reports which and the fix is a sync change decided by Opus (not guessed).

**G8, ghost flag panel (EXACT-04).** A Light-data "Painterly" panel draws `light.painterly.ghost`; the same card applies
`decimal_value` to the lamp ghost's centre and radius when `units == smallpaint` (SPEC §6: smallpaint units "keep the
reference look"); in Blender units a lamp keeps its float32 reading, so no existing golden moves.

**G9, tests (EXACT-08).** See §4.

### SPEC text Opus must write (nothing is edited here)

**§5 Ghost spheres, append:** "A Blender mesh object whose `painterly.shape` is `SPHERE` is added as an analytic sphere,
ghost when `painterly.ghost` is on and exact otherwise; centre is its world location and radius is `painterly.sphere_radius`.
A mesh object whose `painterly.shape` is `PLANE` is added as an analytic plane `n.p + d = 0` with `n = plane_normal`,
`d = plane_offset`. Neither contributes triangles. Both take the material of their first slot."

**§6 Path, append to the unit/colour paragraph:** "Analytic primitives and, under units `smallpaint`, lamp ghosts read
their float32 Blender values as the shortest decimal that names them (`decimal_value`: `float(str(float32))`), so a value
typed as 1.45 or -1.9 is the double 1.45 or -1.9."

**§7 Camera, append after the smallpaint camera block:** "`Camera.painterly.smallpaint_camera` selects the smallpaint
camera for a Blender scene. The image must be square. The camera object's transform, lens, sensor, shift and clip are
ignored: the camera is at the origin looking down -z in smallpaint axes (§1)."

**§8 knob table, Film or a new "Preset" line:** "The preset 'Smallpaint Reference' sets `chain image`, `passes 50`, `seed 0`,
`units smallpaint`, `output_mode scene_linear`, `diffuse_gain 0.1`, `spiral_frame smallpaint`, a 400x400 image, the Raw view
and the display pins, and leaves `reference_scene` off. 'Smallpaint Reference Scene (built-in)' is the former preset
(`reference_scene` on)."

**§9, append "Authoring §9 through Blender":** a table, one row per id 0..9: object kind (UV sphere with
`shape SPHERE`, `ghost` on; Plane with `shape PLANE`; Point light), the typed values (`sphere_radius`, location,
`plane_normal`, `plane_offset`, light Power 120 W, Radius 0.5, location (-1.9, 0, -3)), and the material (Glossy white;
Glass white IOR 1.5; Diffuse Color `cl`). Plus: "bit parity with the oracle holds at `--halton exact` (§2)". Also the two
bit-parity statements T1 and T2 of this proposal.

## 4. Acceptance

**Exact test** `tests/blender_it/test_exact_reference_blend.py` (slow, `blender-it`): builds `exact_reference.blend` with
`tools/make_exact_reference.py` (below), loads it in Blender with the installed extension, applies the preset, renders 400x400
at 50 passes, and asserts `np.array_equal` and `tobytes()` equality with the oracle as T1 states, plus the K counter and
object-id buffers (id mapping by name). A 64 px / 4 pass fast variant runs with `blender-it` by default.

**Ensemble test** in the same file: 16 seeds each, `compare_ensembles` + `decide` on r0..r9 and `all.*`, and the PPM's
measurement against the oracle prediction intervals, printed and asserted per T2.

**Builder restricted to UI-reachable calls.** `tools/make_exact_reference.py` uses only `bpy.ops` (`object.delete`,
`mesh.primitive_uv_sphere_add`, `mesh.primitive_plane_add`, `object.light_add`, `object.camera_add`, `material.new`,
`object.shade_smooth`, `render.painterly_apply_display_settings`, `script.execute_preset` for the preset), node edits that
the Shader Editor offers (add node, link, set socket default), and assignment to RNA properties that a panel draws. It uses
no `bpy.data.meshes.new` / `from_pydata`, no `matrix_world` assignment, no custom properties.

**Checker test** `tests/blender/test_exact_reference_is_ui_only.py`: (1) draws every Painterly panel against a recording
layout stub and collects the `(struct, property)` pairs drawn; (2) loads the `.blend` and asserts every Painterly-owned
property (`scene.painterly`, `object.painterly`, `light.painterly`, `camera.painterly`) that differs from its default is in
that set; (3) asserts no datablock has custom properties; (4) asserts the builder source contains no `from_pydata`,
`bpy.data.meshes.new`, `matrix_world =`. A mutant that sets an undrawn property must fail it.

**Artist guide** (new section in `docs/install.md`, steps): 1) Render engine PAINTERLY; 2) Render > "Smallpaint Reference"
preset; 3) delete the default objects; 4) Add > Mesh > UV Sphere, Object > Painterly > Shape Sphere, set Radius and
Location (list from §9); Add > Mesh > Plane, Shape Plane, Normal and Offset; 5) Add > Light > Point, Power 120 W, Radius 0.5,
Location (-1.9, 0, -3); 6) Materials: Glossy white (mirror), Glass white IOR 1.5, Diffuse Color `cl` for the rest; 7) Add >
Camera, Camera data > Painterly > Smallpaint Camera; 8) World: unlink; 9) F12. The table of values is SPEC §9's.

## 5. Open questions for Micah

1. Keep the Film checkbox "Smallpaint Reference Scene" after this lands? Proposed: yes, as a diagnostic, under the renamed
   preset. It is the only exact route today.
2. The smallpaint camera ignores the camera object's transform (a Blender camera that moves does nothing). Accept, or would
   you rather the camera honour a transform and be exact only at the SPEC §1 pose? The second costs a binding change
   (`set_camera_smallpaint` takes a matrix), which means a CONTRACT edit.

No other choice is his: the rest follows from the target.

## 6. Cards and order

`docs/tasks/V1X/EXACT-network.md`. Opus applies the SPEC text above first (cards 02, 03, 05, 06 are written against it).
