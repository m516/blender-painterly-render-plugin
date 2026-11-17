# V1X-LIGHTPATHS: Filter Glossy and the Caustics toggles in `bounce = cycles`

Planned 2026-11-17 by Sonnet for a Haiku worker (docs only; no code was written). Base `cb53ee7` (v1x before task glossy), so
glossy's functions are named "after task glossy lands" and may be spelled differently: read the landed code and use its names.
Estimate: 5 hours, about 250 lines of code and 450 of tests. Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

Micah's principle: Painterly in `bounce = cycles` behaves as a painterly Cycles, and a render setting left at Blender's
default gives Cycles' result. Two Light Paths settings are not reproduced:

- **Filter Glossy** (`scene.cycles.blur_glossy`, default 1.0): after a blurry bounce Cycles widens the roughness of every
  later hit's microfacet closures. A user who leaves it at 1.0 gets that widening in Cycles and not in Painterly.
- **Caustics** (`scene.cycles.caustics_reflective`, `caustics_refractive`, default true): Painterly hard-codes both true
  (`src/painterly/scene/svm/shader_manager.h:454-460`). At the defaults that is Cycles' behaviour, but a user who turns
  one off gets Cycles' behaviour in Cycles and not in Painterly.

Done means: in `bounce = cycles`, the three settings are read from the scene, reach the kernel, and act as in Cycles;
`bounce = smallpaint` is bit-identical (oracle, T5.4, goldens unchanged); and the glass furnace passes with
`blur_glossy` 1.0 on both sides.

## Cycles' rules (Blender 5.2.2, `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles`)

All paths below are relative to that directory.

**Filter Glossy**

1. Sync: `blender/sync.cpp:385` `integrator->set_filter_glossy(get_float(cscene, "blur_glossy"))`; the add-on property is
   `blender/addon/properties.py:656-663` (min 0, max 10, default 1.0). The socket default 0.0 (`scene/integrator.cpp:121`)
   is never seen from Blender.
2. Kernel data (`scene/integrator.cpp:269-270`): `kintegrator->filter_glossy = (filter_glossy == 0.0f) ? FLT_MAX : 1.0f /
   filter_glossy;` and `differential_widen_scale = min(1.0f, filter_glossy)`. A user value of 0 therefore turns the blur off
   (FLT_MAX is the "off" sentinel), and a value above 1 makes the blur stronger but leaves the widening scale at 1.
3. Path state: `min_ray_pdf` starts at FLT_MAX (`kernel/integrator/path_state.h:62`). After each non-transparent bounce
   (`kernel/integrator/shade_surface.h:609-613`) it becomes `fminf(unguided_bsdf_pdf, min_ray_pdf)`; a transparent bounce
   (`LABEL_TRANSPARENT`) does not update it. `unguided_bsdf_pdf` is `bsdf_pdf` with path guiding off (`:567-570`), and
   `bsdf_pdf` is the pdf the sampled closure returns, replaced by the mixture pdf over all the hit's closures when the hit
   has more than one (`kernel/integrator/surface_shader.h:996-1010`, `_surface_shader_bsdf_eval_mis`). A singular sample has
   pdf `1e6` (`kernel/closure/bsdf_microfacet.h:879-882`, glass `:1348-1351`), so it never lowers `min_ray_pdf`.
4. The blur (`kernel/integrator/surface_shader.h:185-213`, the last step of `surface_shader_eval`, after the closure sample
   weights are final): if `filter_glossy != FLT_MAX` then `blur_pdf = filter_glossy * min_ray_pdf`; if `blur_pdf < 1`,
   `blur_roughness = sqrtf(1 - blur_pdf) * 0.5` and `bsdf_blur(sc, blur_roughness)` runs on every BSDF closure of the hit.
   `sd->flag |= SD_BSDF_HAS_EVAL` is set if `blur_roughness` is not almost specular. The first hit of a camera path has
   `min_ray_pdf` = FLT_MAX, so it is never blurred. The MNEE exception (`:189-191`) does not apply (no MNEE in Painterly).
5. What `bsdf_blur` does (`kernel/closure/bsdf.h:666-697`, a switch on the closure type): GGX, GGX refraction, GGX glass,
   thin-glass transmission, Beckmann, Beckmann refraction and Beckmann glass call `bsdf_microfacet_blur`
   (`kernel/closure/bsdf_microfacet.h:1098-1104`: `alpha_x = max(roughness, alpha_x)`, same for `alpha_y`, so a mirror or smooth
   glass becomes rough); Ashikhmin-Shirley calls `bsdf_ashikhmin_shirley_blur`; hair closures blur too (v2, ignored). Diffuse,
   Oren-Nayar, sheen, toon, translucent and the other closures are not blurred. Sample weights, Fresnel and
   the multiscatter energy scale are not recomputed (the source has a TODO at `:672`).
6. The differential widening scale (`kernel/closure/bsdf.h:77-87`, `bsdf_widen_dD`) is `differential_widen_scale`. Painterly
   hard-codes it as 1.0 (`src/painterly/kernel/integrator/path.h:79-84`, `PAINTERLY_DIFFERENTIAL_WIDEN_SCALE`).

**Caustics** (`__CAUSTICS_TRICKS__` is defined, `kernel/features.h:138`)

1. Sync: `blender/sync.cpp:383-384` (`set_caustics_reflective`, `set_caustics_refractive`); kernel data
   `scene/integrator.cpp:267-268` into `KernelIntegrator.caustics_reflective` and `caustics_refractive`
   (`kernel/data_template.h:194-195`). The toggles are read in the SVM, never in the path loop.
2. The rule (`kernel/svm/closure.h`): a closure is dropped or reduced only on a ray whose visibility has the
   DIFFUSE bit (`ray_visibility & PATH_RAY_VISIBILITY_DIFFUSE`), that is, on a ray that left a diffuse reflection. Camera
   rays, and rays after a glossy or transmission bounce, are never affected. The unmasked visibility that Painterly already
   passes to `svm_eval_nodes` (`path_state.h` header comment, `collect.h:12-30`) is the argument Cycles uses.
   - Principled: `reflective_caustics = caustics_reflective || !(DIFFUSE)` (`:257-259`, `:280-282`); when false the coat
     layer (`:323`), the metallic layer (`:438` region) and the specular layer (`:438`) are not allocated (the base
     diffuse and the transmission/sheen/emission layers stay). `refractive_caustics` likewise (`:354-356`); the transmission
     branch is skipped when `reflective_caustics || refractive_caustics` is false (`:365`) and each side's Fresnel tint is
     zeroed through `generalized_schlick_setup` (`kernel/closure/bsdf_microfacet.h:109-125`).
   - Glossy, anisotropic and metallic conductors: dropped when `!caustics_reflective` on a DIFFUSE ray (`:565-571`,
     `:669-675`); glossy toon likewise (`:881-886`).
   - Refraction BSDF: dropped when `!caustics_refractive` on a DIFFUSE ray (`:742-748`).
   - Glass BSDF: dropped when both sides are off for the ray; if only one is off, that side's tint is zero
     (`:785-796`, `:816-824`).
3. Not in scope: `use_caustics` (shadow caustics, MNEE) is a different feature: lights and objects carry it
   (`kernel/types.h:1000-1009`, `:1520`), and Painterly has no MNEE.

## What Painterly has today

- Both knobs' values are set once in `PainterlyShaderManager::device_update_common`
  (`src/painterly/scene/svm/shader_manager.h:450-460`) into the vendored `KernelIntegrator`
  (`dscene->data.integrator`), which the SVM reads through `kg`. `test_cycles_svm_closures.cpp:346-348` pins the two values.
  So **the caustics rule needs no port**: the vendored SVM already implements it; only the values come from a socket instead
  of the literal `true`.
- Filter Glossy has no value anywhere (the `KernelIntegrator.filter_glossy` field exists in the vendored struct and the
  manager never writes it) and `min_ray_pdf` is not tracked. `PainterlyPathState` (`src/painterly/kernel/integrator/path_state.h:40-48`)
  has the bounce counters only.
- The add-on's integrator sync is one function: `session.integrator_knobs(settings, scene)` (`src/blender/addon/session.py:55-76`),
  used by F12 (`session._set_integrator`, `:79-89`) and by the viewport (`viewport.py:210`; tests
  `tests/blender/test_viewport.py:157`, `:214`). It reads one value per core socket from `scene.painterly`. The core's knobs
  are `PainterlyIntegrator` sockets (`src/painterly/scene/integrator.cpp`, e.g. `transparent_max_depth` at `:72`, filled into
  `KernelPainterlyIntegrator` at `:112-118`, UI table at `:254-261`); the Blender properties are generated from them
  (`properties.py`), and `_painterly.integrator_sockets()` lists them.

## Design

**Three new sockets on `PainterlyIntegrator`**, with Blender's defaults: `filter_glossy` (float, 1.0, UI limits 0 to 10,
UI name "Filter Glossy"), `caustics_reflective` and `caustics_refractive` (bool, true). They are Painterly's record of
Cycles' settings, in the Path group. They hold the user value as Cycles does (`blur_glossy`, not the inverse).

**The add-on sync** (in `integrator_knobs`, so F12 and the viewport share it):

- `bounce == "cycles"`: the three values are read from `scene.cycles` (`blur_glossy`, `caustics_reflective`,
  `caustics_refractive`) and override the `scene.painterly` values, as `apply_reference_knobs` overrides in reference mode.
  If `scene.cycles` is absent (the Cycles add-on disabled) or an attribute is missing, the Blender default is used.
- `bounce == "smallpaint"` (and reference mode): the three are passed at their defaults (1.0, true, true), whatever the
  scene says, so smallpaint mode renders exactly as today (the widening scale stays 1.0, no closure is dropped).
- The `scene.painterly` copies of the three are hidden in the UI (`ui.py` visibility table): they are written by the
  sync, and showing them would suggest two places to set the same thing. The UI shows nothing new; the user changes the
  settings in Cycles' Light Paths panel, or the engine's panel if it shows Cycles' (read `ui.py` and say which in the
  commit message).

**The kernel data.**

- Caustics: `shader_manager.h` writes `caustics_reflective` and `caustics_refractive` from the scene's integrator values
  instead of `true`. The manager runs at device update; the worker reads how it reaches scene state (it takes `Scene`),
  and fills them from `scene->integrator`'s sockets. If the manager cannot reach the integrator, fall back to the
  kernel-parameter route below and say so.
- Filter Glossy: the path loop needs `filter_glossy` (the kernel form, `scene/integrator.cpp:269`, FLT_MAX when off) and the
  widening scale `min(1, filter_glossy)` (`:270`). Write both into `dscene->data.integrator.filter_glossy` and
  `.differential_widen_scale` in the same place, and have `path.h` read them through `kg` in place of
  `PAINTERLY_DIFFERENTIAL_WIDEN_SCALE`. If the path loop cannot read the vendored struct, add the fields to
  `KernelPainterlyIntegrator` (the CONTRACT item below).
- The kernel parameters `KernelPainterlyIntegrator` (CONTRACT `types.h`) need no change if both routes above work. If they
  do not, the proposal is the fields `float filter_glossy; int caustics_reflective; int caustics_refractive;`, filled in
  `integrator.cpp` next to `:113`.

**The path state and the blur** (the hooks):

- `PainterlyPathState` (`path_state.h`) gains `float min_ray_pdf`, `FLT_MAX` in `painterly_path_state_camera()`
  (Cycles `path_state.h:62`). It is a path-local field, like the counters, and the Light Path node does not read it.
- After a non-transparent bounce in `path.h` (the lobe cases, next to `painterly_path_state_next`), set `min_ray_pdf =
  min(pdf_mix, min_ray_pdf)` (rule 3). `pdf_mix` is the pdf Cycles would assign the direction `wo` under the hit's closure
  mixture, evaluated by Cycles' `bsdf_eval` of each closure of `sd` and combined as `_surface_shader_bsdf_eval_mis` does
  (`sum(sample_weight_i * pdf_i) / sum(sample_weight_i)` over the closures that have eval). It is not Painterly's own draw
  density: Painterly's diffuse draw in `bounce = cycles` need not have Cycles' pdf, and the blur follows Cycles' model.
  A diffuse lobe has pdf `cos(theta) / pi` (`kernel/closure/bsdf_diffuse.h`); a singular mirror or glass lobe has `1e6`
  (no change). A transparent lobe changes nothing. The glossy and transmission cards, once landed, keep the closure
  index on each lobe (SPEC §4 "Cycles-sampled lobes") so `sd` is still alive at the bounce: use it. A constant-material lobe (no
  closure in `sd`) uses the formulas above for its kind and is never blurred.
- The blur is one function, `painterly_filter_glossy(sd, filter_glossy, min_ray_pdf)`, in a new header
  `src/painterly/kernel/closure/filter_glossy.h`: rule 4 over `sd->closure[]`, calling Cycles' `bsdf_blur` (vendored,
  `kernel/closure/bsdf.h`; it is part of the closure code the SVM already includes: if not, include it as `cycles_sampled.h`
  includes the samplers, after task glossy lands). It runs in `hit_material.h` after `svm_eval_nodes` and before
  `painterly_svm_collect`, on every hit when `p.bounce == BOUNCE_CYCLES`, because the collector classifies a lobe by its
  roughness (a smooth closure becomes `LOBE_MIRROR`/singular glass; after blurring it is a rough microfacet lobe sampled by the
  Cycles sampler of task glossy or task transmission). Doing it after the collector would leave a blurred mirror
  singular.
- `painterly_widen_dD` reads the widening scale from the kernel data (Cycles rule 6) in place of the constant.
  `test_ray_differentials.cpp:157` pins scale 1: keep it, passing the default.

**What does not change.** `bounce = smallpaint` (every gate that exists), the oracle and T5.4 parity, the reference
scene, constant-material lobes' blur, and anything for `use_caustics` shadow caustics. The vendored `third_party/` is not touched.

## Create / Modify

- Create: `src/painterly/kernel/closure/filter_glossy.h`, `src/test/test_light_paths.cpp` (register in
  `src/test/CMakeLists.txt`), `tests/blender/test_sync_light_paths.py`, `tests/blender_it/test_cycles_light_paths.py` (slow).
- Modify: `src/painterly/scene/integrator.{h,cpp}` (three sockets, the fill, the UI table rows),
  `src/painterly/scene/svm/shader_manager.h` (the three values), `src/painterly/kernel/integrator/path_state.h` and `path.h`
  (`min_ray_pdf`, its update, the widening scale), `src/painterly/kernel/svm/hit_material.h` (the call),
  `src/blender/addon/session.py` (`integrator_knobs`), `src/blender/addon/ui.py` (hide the three),
  `src/test/test_cycles_svm_closures.cpp:346-348` (the defaults still true), `src/test/test_ray_differentials.cpp`.
- Opus steward revisions (name them in the commit; do not edit): see the next section.
- Do not touch: `third_party/`, `types.h`, `globals.h`, `_painterly.pyi`, `docs/spec.md`, `tests/*.blend`.
  `tests/core/test_api_contract.py` lists the sockets (`:739`, `:790`): the new sockets change its expected list, so that edit
  is a steward revision too until Opus approves it; the worker writes the proposed lines in the card and leaves the
  test failing only if the steward has not landed (the card's prerequisite makes sure it has).

## Binding and CONTRACT fields for an Opus steward revision

1. `_painterly.pyi`: no change needed (`set_integrator(**knobs)` and `integrator_sockets()` are generic: `grep -n
   transparent_max_depth src/blender/_painterly.pyi` finds nothing). Opus confirms.
2. `tests/core/test_api_contract.py`: the three sockets in the expected socket list (`:739` area), the three defaults
   (`:790` area: `filter_glossy == 1.0`, both caustics `True`), and the round trip in the `set_integrator` test (`:823`, `:848`).
3. SPEC §8 knobs table, Path row: add `filter_glossy` (1.0; `bounce = cycles`), `caustics_reflective`, `caustics_refractive`
   (true; `bounce = cycles`), "written by the add-on from `scene.cycles` in `bounce = cycles`".
4. `types.h` `KernelPainterlyIntegrator`: only if the vendored `KernelIntegrator` route fails (above): `float filter_glossy;
   int caustics_reflective; int caustics_refractive;`.

## SPEC §6 text (replaces "Filter Glossy is not reproduced yet" for Opus)

At the base `cb53ee7` that sentence is not in `docs/spec.md` (`grep -n -i "filter glossy" docs/spec.md` finds nothing); where
the amended SPEC has it, replace it with this, otherwise add it as a bullet after the ray-differentials bullet of "Termination
and hits":

> - **Filter Glossy and Caustics** (`bounce = cycles` only). The add-on passes Cycles' `blur_glossy`, `caustics_reflective`
>   and `caustics_refractive` (defaults 1.0, true, true) from `scene.cycles`; `bounce = smallpaint` always uses the defaults.
>   The path keeps Cycles' `min_ray_pdf`: FLT_MAX at the camera ray, then after each non-transparent bounce the minimum of
>   itself and the pdf Cycles assigns the bounce direction under the hit's closure mixture (singular bounces `1e6`,
>   transparent bounces no change; `kernel/integrator/shade_surface.h:609-613`). At each hit, before lobes are collected,
>   when `blur_glossy != 0` and `blur_pdf = min_ray_pdf / blur_glossy < 1`, every microfacet and Ashikhmin-Shirley closure of the hit
>   has its roughness raised to at least `0.5 * sqrt(1 - blur_pdf)`, as `surface_shader_eval` does
>   (`kernel/integrator/surface_shader.h:185-213`, `kernel/closure/bsdf.h:666-697`). The ray differentials' widening scale is
>   `min(1, blur_glossy)` (`scene/integrator.cpp:270`). Caustics: the vendored SVM drops a reflective (or refractive) closure
>   on a ray that left a diffuse reflection when the matching toggle is off (`kernel/svm/closure.h`, as listed in the card),
>   and the values are the scene's. Shadow caustics (MNEE, `use_caustics`) are not reproduced.

## Steps

1. Preconditions (quote the output): `git log --oneline --grep 'V1X-GLOSSY\|V1X-TRANSMISSION\|V1X-LOBENORMAL'`; the adopted SPEC
   text of the steward revision; `grep -n "caustics\|filter_glossy\|min_ray_pdf" -r src`; the landed names of the glossy
   card's closure index, sampler dispatch and `p_k`. If glossy or transmission has not landed, stop with status blocked.
2. Sockets and sync: the three sockets and their fill, UI rows, and the manager's values; then the add-on's
   `integrator_knobs`. Run `make.sh build` and the sync test below.
3. `min_ray_pdf` and `painterly_filter_glossy`, then the hook in `hit_material.h` and the widening scale. Doctests below.
4. Doctests (`src/test/test_light_paths.cpp`; exact comparisons against Cycles functions called in the test):
   - `painterly_filter_glossy` on a hit with a GGX closure (alpha 0.1) and with a mirror (alpha 0): `min_ray_pdf` FLT_MAX leaves
     both unchanged; `min_ray_pdf = 0.3`, `filter_glossy 1.0` gives `alpha = max(0.5 * sqrt(0.7), alpha)` on both axes (exact, the
     expression of `surface_shader.h:197-199`); `min_ray_pdf = 0.3` with `blur_glossy 0.5` (`blur_pdf` 0.6) gives
     `0.5 * sqrt(0.4)`; `blur_glossy 0` leaves it unchanged; `blur_pdf >= 1` unchanged; a diffuse closure and a sheen
     closure are unchanged; GGX glass and refraction gain the same alpha; Beckmann and Ashikhmin-Shirley too.
   - The kernel form: `blur_glossy 0` stores FLT_MAX, 2.0 stores 0.5, and the widening scale is `min(1, v)` (0.5 for 0.5, 1
     for 2.0), checked by the manager's `device_update` result.
   - `min_ray_pdf` update: a diffuse bounce at cos 0.5 lowers FLT_MAX to `0.5 / pi`; a second, higher-pdf bounce does not raise
     it; a singular mirror bounce does not lower it; a transparent bounce leaves it; a hit with a diffuse and a glossy closure
     takes the mixture pdf (`sum(sw_i * pdf_i) / sum(sw_i)`, equal to `_surface_shader_bsdf_eval_mis`'s on the sampled direction).
   - Caustics through the real SVM (build a scene as `test_cycles_svm_closures.cpp` does, a Principled, a Glossy, a Refraction and
     a Glass material): with `caustics_reflective` false, a DIFFUSE-visibility ray loses the glossy, metallic, specular and
     coat closures and a camera-visibility ray keeps them; `caustics_refractive` false drops Refraction and zeroes
     the Glass transmission tint on a DIFFUSE ray only; both false drops Glass. Compare the closure counts and weights
     with a direct call of the vendored `svm_eval_nodes` for the same `kg` values.
   - `bounce = smallpaint`: a fixed table of paths on a scene with a glossy and a diffuse material, with `blur_glossy 0`,
     caustics false and the default, is bit-identical in `k_consumed` and radiance (the sockets are ignored).
   - `bounce = cycles` with the defaults: a two-bounce path on a diffuse then a rough glossy surface has the second hit's alpha
     raised exactly as above; with `blur_glossy 0` it is not.
5. Add-on sync test (`tests/blender/test_sync_light_paths.py`, patterned on the `integrator_knobs` use in
   `test_viewport.py`): `bounce = cycles` reads `scene.cycles.blur_glossy` 0.3 and caustics false into the knobs;
   `bounce = smallpaint` passes 1.0/true/true with the same scene; a scene without `cycles` gives the defaults; reference mode
   gives the defaults; the viewport's knobs equal F12's (the same function).
6. Statistical test (`tests/blender_it/test_cycles_light_paths.py`, `@pytest.mark.slow`). Same decision as
   `tests/blender_it/test_cycles_glass.py` (task transmission) and `test_cycles_bounce.py`: `painterly_analysis.ensemble.compare_ensembles` at
   alpha 0.01, Holm-corrected over the keys, ensembles of 8 and 8 (seeds 1 to 8), eroded masks. Reuse that file's scene
   builders and render scripts (import its helpers; do not copy them). Fix the scene before the first run. Three
   configurations; Cycles' Light Paths at Blender's defaults except Max Bounces 8, Clamp 0, and Painterly `max_depth` 8:
   - **A, the glass furnace**: exactly the scene of `test_cycles_glass.py` (white furnace, one sphere per Glass r in
     {0, 0.3, 0.7} at IOR 1.45, Refraction r 0.3, Principled transmission 1 at r 0.2), with `blur_glossy` **1.0 on both
     sides** (Cycles' default; Painterly reads it from `scene.cycles` through the sync, so set it on the scene, not on a
     Painterly knob). No key may be rejected for `bounce = cycles`. If the transmission card set `blur_glossy` 0 in its Cycles
     scene to avoid this gap, this card removes that line and the comment; say so. Power check: Painterly with the sync
     bypassed (filter 0 forced) against Cycles at 1.0 must reject at least one key, or the test cannot see the feature.
   - **B, filter off**: scene A with `blur_glossy` 0.0 on both sides: no key rejected (the sentinel path).
   - **C, caustics**: a white box (diffuse floor and walls, an area light) with a Principled metallic sphere (r 0.25) and a
     Glass sphere (r 0.1, IOR 1.45) on the floor, `caustics_reflective` and `caustics_refractive` **off on both sides**: no
     key rejected for `bounce = cycles` (keys: floor, wall, each sphere); power check: Painterly with both on against Cycles
     off rejects at least one key.
   Quote the runtime and every ratio. Run the file once in the foreground; if it cannot finish in 10 minutes report its
   timing and the scenes it did finish.
7. Mutations (scratch copies; each must fail the named test): the blur skipped (the doctest and A's power); `blur_pdf =
   min_ray_pdf * blur_glossy` (the inverted form); `sqrtf(1 - blur_pdf)` without `* 0.5`; `alpha = min(...)` instead of
   `max`; `min_ray_pdf` updated by a transparent bounce; `min_ray_pdf` set to the last pdf instead of the minimum; the blur applied
   after the collector; the widening scale left at 1.0 for `blur_glossy` 0.5; the sync reading `scene.cycles` in
   `bounce = smallpaint`; both caustics values left hard-coded true in the manager; any bit of the smallpaint branch changed.
8. Run the checks below; oracle, T5.4 and goldens unchanged.

## Acceptance

1. `make.sh check test-blender blender-it vendor-check audit` exit 0; oracle, T5.4 and every golden unchanged.
2. The doctests and the sync test pass and each mutant fails. 3. The slow test passes: A, B and C reject no key for
   `bounce = cycles`, and each power check rejects one. 4. Gate green for the committed HEAD.

## Prerequisites

Task glossy and task transmission landed (the blur is observable only through the Cycles-sampled rough lobes, and the
closure index on each lobe is how `sd` stays alive at the bounce); the steward revision of the SPEC and of
`tests/core/test_api_contract.py` listed above. Order hint: `path.h` and `hit_material.h` are shared with glossy,
transmission, sheentoon, transpdepth and holdout: this card lands after them; if sheentoon has not landed, skip nothing:
sheen is not blurred.

## Open questions for Opus

1. Thin-glass transmission is in `bsdf_blur`'s list (rule 5) but Painterly maps it to a transparent lobe off camera
   (`collect.h:12-30`): blurring changes nothing there; confirm that is accepted.
2. Whether the three Blender-side values come from `scene.cycles` (this card) or whether the engine panel should show its own
   copies; the card's choice follows "defaults give Cycles' result".
3. Hair closures are v2 and are not blurred; subsurface (diffuse limit) is not in the blur list.

## Commit

`V1X-LIGHTPATHS: Filter Glossy and Caustics in bounce = cycles`, with the mutant table, the slow test's ratios and runtime.
