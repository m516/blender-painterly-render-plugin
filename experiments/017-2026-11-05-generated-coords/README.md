# Experiment 017: why do Generated texture coordinates differ between Painterly and Blender's Cycles? (EXP-017)

Status: results recorded (2026-11-05). Background, Hypothesis and Method were committed before any render of this
experiment (3091754) and are unchanged. Paths without a prefix are this repository's; `cycles/` is Blender v5.2.2's `intern/cycles`
(`.cache/vendor/blender-v5.2.2/intern/cycles`). An exploratory addendum of 2026-11-16 is in Results.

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

Run on 2026-11-05 on 3091754 (product code = 46ea3d6), Blender 5.2.2, this host (AMD Ryzen AI Max+ 395), GCC 16.
All numbers are in `results.json` (written by `analyse.py`; its `emulation` key is `emulate.py`'s output). 1 band unit
= 2^-30 in output space, i.e. after `/255`; "values" counts pixel × channel, 4096 per channel.

**Checks.** Every Cycles process logged `Using default CPU kernels.` (the SSE4.2 kernel). Repetition 2 equals
repetition 1 bit for bit for every scene and render (`results.json:determinism`). The extension zip's sha256 is in
`out/sha256.txt`; Painterly ran with `units = "blender"`, so its Render Result is the emission value itself.

**Renders** (values differing, per channel R/G/B = Generated or |Object| x/y/z; max |difference|; band units after `/255`):

| scene | C vs C_centre | P vs C | P vs C_centre |
|---|---|---|---|
| gen | 3976/4096/151; 1.788e-7 (0.753) | 4096/4096/681; 2.086e-7 (0.878) | 1226/1773/530; 5.96e-8 (0.251) |
| gen_baked | 3991/4096/151; 1.788e-7 (0.753) | 3991/4096/151; 1.788e-7 (0.753) | 0/10/0; 2.98e-8 (0.125), each 1 ulp |
| pos (Object) | 4096/3925/0; 3.58e-7 (1.506) | 3372/3657/0; 3.58e-7 (1.506) | 2762/2688/0; 2.38e-7 (1.004) |
| pos_baked | 4096/3925/0; 3.58e-7 (1.506) | 3372/3742/0; 3.58e-7 (1.506) | 3235/2688/0; 2.38e-7 (1.004) |
| magic (exploratory) | 3975/3620/3834; 5.29e-6 (22.27) | 3988/3649/3840; 6.20e-6 (26.10) | 1528/1425/1486; 2.74e-6 (11.55) |

`gen`'s P vs C reproduces B9's 0.875-band result (0.878 here, from `max |P - C|` on Generated / 255). The ulp
histograms are in `results.json`.

**Emulation** (`emulate.py`; 2 rays × 2 geometries × 2 libraries × 2 build qualities × 2 queries = 32 configurations
per scene). Values differing from each render:
- **Validation, Painterly**: (any ray, instance, plain query, either library and quality) gives Painterly's render bit
  for bit on `gen` and `gen_baked` (0/0/0). On `pos` and `pos_baked`, Painterly's P rebuilt as the binary32 ray origin's
  x, y on the plane gives Painterly's render bit for bit (0/0/0).
- **Validation, Cycles**: (any ray, world-space vertices, filter query, either library and quality) gives `C_centre`
  bit for bit on all four scenes (0/0/0), with Cycles' P = `triangle_point_from_uv` on `pos` and `pos_baked`.
- **Factors**: Embree's `(prim, u, v)` per pixel take exactly one value for each (geometry, query) pair on every scene:
  the ray (H2), the library (H4) and the build quality change no pixel. The geometry changes `gen`: (world, plain)
  against `C_centre` 10/10/0 values, against (instance, plain) 1226/1773/530. The query changes 10 pixels on every
  scene: the pixel centres on the quad's shared diagonal at rows 22-31 (col = row), where the plain query reports
  triangle 0 with `u = -1.490116e-8` and Generated `(r, r)` with `r` dyadic, and Cycles reports the other triangle with
  Generated one ulp lower in each of x and y on `gen` (in y only on `gen_baked`).

**Decisions** (as stated in advance):
- **H1 supported**: `C_centre` differs from `C` on 3976/4096/151 values and differs from Painterly on fewer
  (1226/1773/530 against 4096/4096/681). The filter-table offset alone is up to 0.753 band units of Generated.
- **H2 refuted**: Cycles' ray (origin moved by the near clip, 6.0 → 5.9 in z) and Painterly's give the same `(u, v)` on
  every pixel of every scene. On this scene both rays have the same binary32 x and y; a rotated camera is not tested.
- **H3 supported**: the instance changes Generated on 1236/1783/530 values of `gen` in the emulation; in the renders,
  `baked` (identity instance) brings P vs C_centre from 1226/1773/530 to 0/10/0.
- **H4 refuted**: the two Embree 4.4.1 builds give bit-identical hits in all 16 paired configurations.
- **H5** (exploratory): on `gen_baked`, whose corner Generated values are inexact (x = 2.98e-8 on the low side), the
  emulation with the add-on's corner values equals `C_centre` bit for bit, so `geometry.py`'s numpy values equal
  Cycles' on this mesh.
- **Joint claim**: supported only with a factor that was not pre-registered (the query, Deviation 2): Cycles' choices
  (exact centre for the comparison, world-space vertices, filter query) reproduce `C_centre` bit for bit, and
  Painterly's reproduce Painterly's.

**Exploratory: the hit point.** With the same `(u, v)` (`pos_baked`, where the instance is the identity), Painterly's
Object coordinate still differs from `C_centre` on 3235/2688/0 values, up to 1.004 band units: Painterly's `sd->P` is
the ray origin moved to the plane in binary64 (`shader_data.h:62-63`), which on this vertical ray is the binary32
origin exactly; Cycles' is `a + u (b - a) + v (c - a)` in binary32 (`triangle_intersect.h:137`). Generated does not
read P, so this does not enter `gen`; it enters every node that reads P (Texture Coordinate Object, Camera and Window, and the Geometry node once it
is in the node table).

**Exploratory: magic.** With the sample at the centre, Magic's gap falls from 26.10 to 11.55 band units; the remaining
difference is the instance's Generated difference amplified (not measured separately: Magic was not rendered baked).

**Deviations.**
1. `pos` uses Texture Coordinate Object → Vector Math ABSOLUTE, not Geometry Position: Geometry is not in Painterly's
   node table, and the first run rendered a constant 1.0 with a sync warning (`out/logs`). Object is
   `transform_point(object inverse, P)`, a function of P alone. All renders were deleted and repeated after the change.
2. The query factor (Cycles' `RTC_SCENE_FLAG_FILTER_FUNCTION_IN_ARGUMENTS` and an intersect filter in the arguments,
   `cycles/bvh/embree.cpp:130-133`, `kernel/device/cpu/bvh.h:503-508`) was added after the first emulation left 10
   values against `C_centre` on every scene. It is not pre-registered: the joint claim's support rests on it. The
   emulator's filter accepts every hit, which is what Cycles' filter does here (no self hit, no shadow linking).
3. The emulated Cycles ray takes `Pcamera = (x, y, 0)` exactly from the power-of-two `raster_to_camera` of this scene
   rather than rebuilding `scene/camera.cpp:246-278`'s matrix chain; the bit-for-bit validation covers this scene only.
4. The host restarted (~14:17) before any render; nothing was lost (the pre-registration was committed after it).

**Added after the results, 2026-11-16 (exploratory).** The Results above are unchanged. This addition came from the
`extra` stage (`render.py extra`: `magic_baked`, `wave_bands`, `wave_bands_baked`, `wave_rings`, `wave_rings_baked`,
`noise`, `noise_baked`, each rendered by Cycles `C` and `C_centre` and by Painterly, twice, into `out/*-extra-r{1,2}`),
`analyse.py` (`results.json:extra`) and `wave_check.py` (`results.json:wave_check`). Magic's main-stage renders are
reused. Determinism holds for every scene and render. Re-running all three scripts on 2026-11-16 gave the same `.npy`
renders bit for bit and the same `results.json`.

"Identical" means the pixels whose Generated (all three channels) is bit-identical between Painterly and `C_centre` in
the matching main-stage scene: 2323 of 4096 pixels for the unbaked scenes, 4086 for the baked ones. Values are per
channel; the Wave scenes are grey, so their three channels are equal.

| scene | P vs C_centre, all pixels | identical Generated | different Generated |
|---|---|---|---|
| magic | 1528/1425/1486; 11.55 band | 0/0/0 | 1528/1425/1486; 11.55 |
| magic_baked | 0/0/0 | 0/0/0 | 0/0/0 |
| wave_bands | 1372 each; 3.012 | 346 each; 1.004 | 1026 each; 3.012 |
| wave_bands_baked | 614 each; 1.004 | 611 each; 1.004 | 3 each; 1.004 |
| wave_rings | 1294 each; 1.506 | 373 each; 1.004 | 921 each; 1.506 |
| wave_rings_baked | 638 each; 1.004 | 637 each; 1.004 | 1 each; 0.502 |
| noise | 1380/0/0; 1.631 | 0/0/0 | 1380/0/0; 1.631 |
| noise_baked | 7/0/0; 0.188 | 0/0/0 | 7/0/0; 0.188 |

1. **Magic and Noise are explained by Generated alone.** Where Generated agrees bit for bit, Painterly and `C_centre`
   agree on every value (Magic and Noise, baked or not). This measures the case the "Exploratory: magic" paragraph
   above left unattributed: the remaining 11.55 band units of Magic are all on pixels whose Generated differs.
2. **Wave has a second difference on identical input.** `wave_check.py` evaluates `svm_wave` (`cycles/kernel/svm/wave.h:15-77`)
   in binary32 on each engine's own rendered Generated, in two forms: `n /= M_2PI_F` as written (`wave.h:71`, `:75`),
   and `n * (1 / M_2PI_F)` with the reciprocal rounded to binary32. Against each engine's own Wave render:
   - Painterly's render matches the division form on 0 pixels differing, in all four Wave scenes; the reciprocal form
     differs on 612-649 pixels.
   - Cycles' render (`C` and `C_centre`) matches the reciprocal form on 0 pixels differing, in all four scenes; the
     division form differs on 606-695 pixels.

   On the identical-Generated pixels, the number of pixels where the two forms differ is 346 (bands) and 373 (rings),
   equal to the Painterly-vs-`C_centre` counts above. The residual on identical input is therefore the division versus
   reciprocal choice. The data show this and nothing more. That `-freciprocal-math` produces the reciprocal form in
   the Cycles build is the suspected cause (experiment 016's review); it was not checked by compiling the kernel with
   and without the flag.
3. **Packed normals do not arise here.** `render.py` now records each mesh's polygon and smooth-polygon counts in
   `out/*/facts.json`. Every Painterly extra-stage scene has 2 polygons and 0 smooth polygons (`out/P-extra-r1/facts.json`),
   so Cycles reads no vertex normal in these scenes. The 16-bit packing of smooth normals is not tested here and is
   not in these results.

The effect of the Wave findings on the Conclusion is in the Conclusion's addendum below. The pre-registered Hypothesis
H1-H5 and the Method are not changed by this addition.

**Addendum, 2026-11-17: acceptance of meshbake (670df8f) and svmp (c46fb7b) (exploratory; the Results above are
unchanged).** Prediction: with Cycles' choices (single-user mesh baked into world space, Cycles' intersect filter, and
P from (u, v) by `triangle_point_from_uv`), Painterly equals `C_centre` bit for bit on `gen`, `gen_baked`, `pos` and
`pos_baked`. Measured on the branch `task/svmp` at c46fb7b, the 017 scripts unchanged (`render.py prepare cycles`,
`render.py painterly`, `render.py extra`, `wave_check.py`, `analyse.py`).

- Build: `make.sh extension` at c46fb7b; `dist/painterly-1.0.0-linux_x64.zip`, sha256 `22cc2925…ae93d9`
  (`out/sha256.txt`), installed into a new profile `out/profile` with `extension install-file -r user_default -e`.
- Cycles: unchanged scenes and variants; SSE4.2 kernel (`Using default CPU kernels.`). Painterly: this build, units
  "blender". Every render done twice; both repetitions bit-identical (`results.json:determinism`).

Painterly vs `C_centre` (values differing per channel R/G/B; max |difference| in band units, BAND = 2^-30). The 017
column is the Results table above, unchanged; the 2026-11-17 column is this build:

| scene | 017 (46ea3d6) | 2026-11-17 (c46fb7b) |
|---|---|---|
| gen | 1226/1773/530; 0.251 | 0/0/0; 0 |
| gen_baked | 0/10/0; 0.125 (1 ulp) | 0/0/0; 0 |
| pos (Object) | 2762/2688/0; 1.004 | 0/0/0; 0 |
| pos_baked (Object) | 3235/2688/0; 1.004 | 0/0/0; 0 |
| magic | 1528/1425/1486; 11.55 | 0/0/0; 0 |

All four predicted comparisons hold: Painterly is bit-identical to `C_centre` on `gen`, `gen_baked`, `pos` and
`pos_baked`, so Painterly's `P` from `(u, v)` (`pos`, `pos_baked`) and its Generated (`gen`, `gen_baked`) are Cycles'.
`P` vs `C` (default sample) now has exactly the counts of `C` vs `C_centre` (`gen` 3976/4096/151, 0.753; `pos`
4096/3925/0, 1.506): the whole Painterly-vs-Cycles difference is the sample position, which the reference's `C` keeps.
Magic (main stage, and `magic_baked` in the extra stage) also matches `C_centre` bit for bit.

Extra stage (the Wave and Noise scenes, same Generated as their main-stage scenes, now bit-identical for all 4096
pixels):

| scene | 017 (46ea3d6) P vs C_centre | 2026-11-17 P vs C_centre |
|---|---|---|
| noise | 1380/0/0; 1.631 | 0/0/0; 0 |
| noise_baked | 7/0/0; 0.188 | 0/0/0; 0 |
| wave_bands | 1372 each; 3.012 | 632 each; 1.004 |
| wave_bands_baked | 614 each; 1.004 | 612 each; 1.004 |
| wave_rings | 1294 each; 1.506 | 636 each; 1.004 |
| wave_rings_baked | 638 each; 1.004 | 637 each; 1.004 |

Noise is now exact. Wave is not: `wave_check.py` puts the residual on the division-versus-reciprocal form again.
Painterly's Wave render matches the division form on 0 pixels and the reciprocal form differs on 612-637 pixels, the
same counts as the P vs `C_centre` row, while Cycles' `C_centre` shows the reciprocal pattern (division differs on
612-637). The Wave residual (1.004 band units) is therefore untouched by meshbake and svmp, and remains Opus's ruling
from the 2026-11-16 addendum.

Not run: `emulate.py` and `build_emulate.sh` (the emulation in Results is not re-measured on this build).
No product code was changed; `out/` (renders, profile, logs) is git-ignored.

## Conclusion

Painterly's Generated differs from Cycles' for two reasons, and the vendored evaluation is not one of them.
1. **Sample position (H1)**: Cycles' 1-sample render is not at the pixel centre; the filter table moves it by about
   3e-6 px at `filter_width` 0.01, which is up to 0.753 band units of Generated. Painterly samples the exact centre.
   This is a property of the reference, not of Painterly.
2. **Geometry (H3, plus the query)**: Cycles writes a single-user mesh's transform into its vertices and intersects
   world-space triangles, with its filter in the intersect arguments; Painterly intersects an object-space instance
   with a plain query. Different Generated on 1236-1783 values of 4096 per channel, up to 0.251 band units of Generated, and on the
   shared edge a different triangle.
The ray construction (H2), the Embree build (H4), the build quality and the vertex Generated values (H5) contribute
nothing here. With Cycles' choices the emulation equals Cycles bit for bit; with Painterly's, Painterly.

A third difference is separate: Painterly's hit point P is not Cycles' (`triangle_point_from_uv`), up to 1.004 band
units on Object coordinates even with identical `(u, v)`.

**Proposed card section (not implemented; no product code was changed):**

> *V1X-GEOM-PARITY: Cycles' hit for Cycles' nodes.*
> 1. Golden references sample the pixel centre: `tests/blender_it/render_golden.py` sets
>    `scene.cycles.use_pixel_jitter = True` and `scene["override_pixel_jitter_sample"] = (-0.5, -0.5)` before the Cycles
>    render (`camera.h:466-467`), as `render.py` does here. This needs Opus's ruling: experiment 012's band was measured
>    with the default sample position, so the band must be re-measured with `measure_levers.py` on centred
>    references, not reused.
> 2. `src/painterly/bvh/embree.cpp`: an object whose mesh has one user gets its transform written into the vertices in
>    binary32 with Cycles' `transform_point` order (`util/transform.h:86-99`) and its triangles go into the top-level
>    scene directly, as Cycles' `apply_static_transforms` (`scene/object.cpp:1172-1235`) and `BVHEmbree::add_object`
>    (`bvh/embree.cpp:160-171`) do; shared meshes stay instances (Cycles instances them too). `refine_triangle_t` then
>    reads the world-space vertices. Scene flags add `RTC_SCENE_FLAG_FILTER_FUNCTION_IN_ARGUMENTS`, and
>    `painterly_embree_intersect_closest` passes an intersect filter in `RTCIntersectArguments`.
> 3. `src/painterly/kernel/svm/shader_data.h`: `sd->P` of a triangle hit from `(u, v)` by `triangle_point_from_uv`'s
>    formula on the world-space vertices (Cycles' `triangle_intersect.h:124-145`), for the SVM only; the smallpaint path
>    keeps its binary64 P.
> Acceptance: this experiment's `gen`, `gen_baked`, `pos`, `pos_baked` give P = C_centre bit for bit, and the golden
> scenes (including Magic, Wave and Noise against SSE4.2 references) are re-measured. Risk: triangle scenes' hits
> change (T3.17's statistical checks, not oracle bit parity, which covers analytic scenes only).

Steps 1 and 2 are what this experiment measured; step 3 is the P difference, measured on Object coordinates only.
Whether Magic, Wave and Noise then meet the band is inferred from experiment 016 (their constant-input evaluation is
bit for bit), not measured.

**Added after the results, 2026-11-16 (exploratory; see Results).** The sentence above, that whether Magic, Wave and
Noise meet the band "is inferred from experiment 016 ... not measured", still stands for the Painterly-vs-Cycles
evaluation as a whole. The addition measured two things about it:
- Magic and Noise: no evaluation difference is measured. Their whole residual against `C_centre` lies on pixels with
  different Generated (Results, addendum item 1). Fixing the Generated and instance differences (the card section
  above, steps 1-2) is what those two scenes need.
- Wave: a separate, measured evaluation difference exists on pixels with identical Generated (346 and 373 values
  per channel on the unbaked scenes, up to 1.004 band units). Painterly divides by `M_2PI_F` where the Cycles reference
  effectively multiplies by its binary32 reciprocal (Results, addendum item 2). The proposed card section does not cover
  this. Opus must rule on whether Painterly's Wave should use the reciprocal form to match the reference, and on whether
  that choice is correct in general or only for this reference build.
