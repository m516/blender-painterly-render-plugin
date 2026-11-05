# Experiment 017: why do Generated texture coordinates differ between Painterly and Blender's Cycles? (EXP-017)

Status: pre-registered (2026-11-05). Background, Hypothesis and Method are committed before any render of this
experiment. Paths without a prefix are this repository's; `cycles/` is Blender v5.2.2's `intern/cycles`
(`.cache/vendor/blender-v5.2.2/intern/cycles`).

## Background

Experiment 016 (`experiments/016-2026-11-04-svm-flags/README.md`, Results) showed that the vendored SVM evaluates
Noise, Magic, Wave and Voronoi bit for bit like Blender's SSE4.2 kernel on a constant input, yet the same nodes driven by
Generated miss the band `2^-30` in output space (Magic 26.06, Wave 4.125 and 2.125, Noise 2.0-12.1 band units against
`C_sse42`), and B9's own `texcoord_generated` scene sits at 0.875 band units. The remaining difference is therefore the
node's input, Generated.

What each engine does between the camera and the Generated value, read from the code:

**Cycles (Blender 5.2.2, final render).**
- Raster position: `cycles/kernel/camera/camera.h:458-468`: `raster = (x, y) + filter_table(filter_uv)`. Experiment 012
  measured the one sample at `(2.44e-6, 3.42e-6)` px from the pixel centre at `filter_width` 0.01 (012 Results,
  "Pixel centre"). With `use_pixel_jitter` and the custom property `override_pixel_jitter_sample`, the raster is
  `(x, y) - pixel_jitter` instead (`camera.h:466-467`; `blender/sync.cpp:387-405`; `scene/integrator.cpp:391-395`),
  so `(-0.5, -0.5)` puts the sample exactly at the pixel centre.
- Ray: `camera_sample_orthographic` (`camera.h:176-221`), all binary32: `Pcamera = transform_perspective(rastertocamera,
  raster)`, `P = Pcamera + (0, 0, nearclip)`, `ray.P = transform_point(cameratoworld, P)` (`util/transform.h:86-99`,
  `madd`), `ray.D = normalize(transform_direction(cameratoworld, (0, 0, 1)))`. `rastertocamera` is a product of
  projection matrices made in `scene/camera.cpp:246-278`.
- Geometry: a final render builds a static BVH (`scene/geometry.cpp:970-980`), and `apply_static_transforms`
  (`scene/object.cpp:1172-1235`) writes a single-user mesh's object transform into its vertices (`scene/mesh.cpp:552-562`,
  binary32 `transform_point`) and marks the object `SD_OBJECT_TRANSFORM_APPLIED`. The golden plane is single-user, so
  Cycles intersects world-space triangles with no instance.
- Intersection: Blender's bundled Embree 4.4.1 (`.cache/blender/blender-5.2.2-linux-x64/lib/libembree4.so.4`; its
  strings name 4.4.1 and no AVX-512 kernels), scene flags `RTC_SCENE_FLAG_ROBUST` (`cycles/bvh/embree.cpp:130-134`),
  build quality MEDIUM (`:135-137`). The hit's `u`, `v` are Embree's unchanged (`kernel/device/cpu/bvh.h:154-176`).
- Generated: per vertex at sync, `generated = co * size - loc` with `size = 0.5 / texspace_size`, `loc =
  texspace_location * size - 0.5` (`blender/mesh.cpp:682-707`, `blender/util.h:532-555`), from object-space `co`. The
  Texture Coordinate node compiles Generated into `NODE_ATTR` of `ATTR_STD_GENERATED` (`scene/shader_nodes.cpp:4123-4135`),
  which interpolates `(1 - u - v) * f0 + u * f1 + v * f2` (`kernel/geom/triangle.h:24-27`, `:296-330`).
- Position: `sd->P = triangle_point_from_uv` (`kernel/geom/triangle_intersect.h:124-145`, `:172`):
  `a + u (b - a) + v (c - a)` on the world-space vertices; it is not `ray.P + t ray.D`.

**Painterly (this branch, 46ea3d6).**
- Raster position: exactly the pixel centre, `col + 0.5`, `row + 0.5`, with `jitter` 0
  (`src/painterly/kernel/camera/camera.h:113-118`; the golden knobs, `tests/blender_it/render_golden.py:PAINTERLY_KNOBS`).
- Ray: binary64 throughout (`camera.h:119-133`): origin `(Pc.x, Pc.y, 0)` mapped by `camera_to_world`, no near-clip
  offset, direction normalized; rounded once to binary32 for Embree (`src/painterly/bvh/embree.cpp:360-365`).
- Geometry: every object is an Embree instance of its object-space mesh, with the object transform
  (`embree.cpp:223-260`), so Embree maps the ray into object space in binary32 before the triangle test.
- Intersection: our prebuilt Embree 4.4.1 (`.cache/embree-prebuilt-gcc16`, max ISA AVX2, built with
  `cmake/painterly_embree_config.cmake`'s `-ffp-contract=off`), `RTC_SCENE_FLAG_ROBUST`, build quality HIGH; `u`, `v`
  are Embree's (`embree.cpp:416-417`).
- Generated: the same formula per vertex in numpy binary32 (`src/blender/addon/sync/geometry.py:175-228`), the same
  vendored `NODE_ATTR` and `triangle_interpolate` (`src/painterly/kernel/svm/shader_data.h:77-78`,
  `src/painterly/scene/device_scene.cpp:262-300`).
- Position: `sd->P = float(ray.o + ray.d * t)` in binary64 (`shader_data.h:62-63`), with `t` refined in binary64.

On the golden plane (corners `(±1, ±1, 0)`, object at `(0.3, -0.7, 0.5)`) the texture space is centre 0, half-size 1 in
x and y, so `size = 0.5` and `loc = -0.5` there, and every corner's Generated x and y is exactly 0 or 1 in both
engines. Generated x and y at a hit are then a binary32 function of `(u, v)` alone, through the same vendored formula.
A difference in Generated x or y on this scene is a difference in `(u, v)` (or in the triangle hit).

## Hypothesis

Each hypothesis is one place where the two code paths above differ before `(u, v)`; they were derived by reading them.
- **H1 (raster position).** Cycles' sample is off the pixel centre by the filter table's `~3e-6` px, Painterly's is
  on it. At `1/64` Generated per pixel that is `~5e-8` in Generated (about one binary32 ulp at 0.5), `~0.2` band units
  in output space. H1: Cycles with the sample forced to the exact pixel centre (`override_pixel_jitter_sample`
  `(-0.5, -0.5)`) changes Cycles' Generated on some pixels, and reduces the number of pixels where Painterly and Cycles
  differ.
- **H2 (ray construction).** Cycles builds the ray in binary32 with a near-clip offset; Painterly in binary64, rounded
  once, with no offset. H2: in an emulation (Method) with everything else fixed, the Cycles-built ray and the
  Painterly-built ray of the same pixel centre give different `(u, v)` on some pixels.
- **H3 (instance against applied transform).** Cycles intersects world-space vertices; Painterly an object-space
  instance through a binary32 ray transform. H3: with the object transform written into the vertices (B9's `baked`
  lever, object at the origin, an identity instance in Painterly), the number of differing pixels falls; and in the
  emulation, instance and world-space intersection of the same ray differ on some pixels.
- **H4 (Embree build).** The two Embree 4.4.1 libraries were built by different compilers and flags. H4: the same
  scene and the same binary32 rays through both libraries give different `(u, v)` on some pixels.
- **H5 (vertex Generated).** Excluded on the default scene by the derivation above (exact corner values). On the baked
  scene the corner values are inexact; H5 is reported there only (exploratory): whether `geometry.py`'s numpy values
  equal Cycles' (inferred from the emulation's agreement with Cycles' render).
- **Joint claim.** The supported factors together account for every difference: the emulation built with Cycles'
  choices for each reproduces Cycles' Generated bit for bit, and the emulation built with Painterly's choices
  reproduces Painterly's.

## Method

**Renders** (Blender 5.2.2 at `.cache/blender/blender-5.2.2-linux-x64`, one process at a time, as experiment 016's
`render_matrix.py` runs it). Each scene is built once with `tests/blender_it/golden_scenes.py:build` and saved; both
engines render that file at 64×64, 1 sample.
- Scenes: `gen` (B9's `texcoord_generated`: Generated → Emission); `pos` (Geometry Position → Vector Math ABSOLUTE →
  Emission; the absolute value is exact, so `|P|` keeps every bit of the hit point); each also `baked`
  (`build(baked=True)`).
- Cycles: the SSE4.2 kernel (`debug_use_cpu_avx2 = False`, as experiment 016 switched references), checked by its log
  line; two variants: `C` (the default sample position) and `C_centre` (`use_pixel_jitter = True`,
  `scene["override_pixel_jitter_sample"] = (-0.5, -0.5)`).
- Painterly: this branch's extension built through the host wrapper (`make.sh extension`), installed into a fresh
  profile under `out/`; `render_golden.PAINTERLY_KNOBS` except `units = "blender"`, so the Render Result is
  `L / emission_gain` with `emission_gain` 1 (`src/blender/addon/film.py:115-135`, `session.py:106-107`): the binary32
  emission value itself, comparable bit for bit with Cycles' radiance.
- Every render is done twice; the two must be bit-identical (else stop).

**Per-pixel measurement.** For each (scene, variant) pair: the number of differing values per channel, max |P − C| in
Generated (or position) units and in band units after the `/255` of `golden_rule.scene_linear`, and the difference
in binary32 ulps (`int32` bit patterns subtracted) with its histogram; the pixels' layout (which triangle, which
rows/columns).

**Emulation** (`emulate.cpp`, compiled twice by `build_emulate.sh` with `g++ -O2 -ffp-contract=off`: against our
prebuilt Embree's static libraries, and against Blender's `libembree4.so.4` with the same 4.4.1 headers minus the API
namespace). Input: binary32 rays, one per pixel; the plane as Painterly builds it (an instance with the object
transform) or as Cycles builds it (world-space vertices from Cycles' `transform_point`, one scene, no instance),
`RTC_SCENE_FLAG_ROBUST`, build quality as each engine sets it. Output per pixel: `primID`, `u`, `v`, `t`, and Generated
by `triangle_interpolate` on the corner values. Rays (`emulate.py`, numpy):
- `ray_painterly`: `camera.h`'s orthographic ray in binary64 from the camera data the add-on passes to the core, rounded
  to binary32;
- `ray_cycles`: `camera_sample_orthographic` in binary32 at the exact pixel centre, from `rastertocamera` and
  `cameratoworld` as `scene/camera.cpp:246-278` builds them.
- Validation: (Painterly ray, our Embree, instance) must equal Painterly's render bit for bit, and (Cycles ray,
  Blender's Embree, world space) must equal `C_centre` bit for bit. If either fails, the emulation does not stand in for
  that engine and the factor tests that rely on it are reported as not decided.
- Factor tests: switch one factor at a time from Painterly's choice to Cycles' (ray: H2; instance → world space: H3;
  library: H4) and count the pixels whose Generated changes and those still differing from `C_centre`.

**Decisions, stated in advance.**
- H1 is supported if `C_centre` differs from `C` on at least one value and has fewer values differing from
  Painterly than `C` has; H2-H4 each if its factor alone changes `(u, v)` on at least one pixel in the validated
  emulation (H3 also from the baked renders).
- If one factor is the whole difference and the fix is small, the Conclusion proposes a card section; no product
  code changes in this experiment.

**Scripts**: `render.py` (host + Blender halves), `emulate.cpp`, `build_emulate.sh`, `emulate.py`, `analyse.py`.
Outputs: `results.json`; renders and binaries under `out/` (git-ignored).

## Results

Pending.

## Conclusion

Pending.
