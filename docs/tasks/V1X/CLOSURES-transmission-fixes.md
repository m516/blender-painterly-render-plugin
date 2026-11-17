# V1X-TRANSMISSION-FIXES: the glass furnace bias, analytic inside hits, the rough-cube pin

Planned 2026-11-17 by Sonnet (transplan) for a Haiku worker, on `task/transmission` at f0d8f39
(`docs/tasks/V1X/CLOSURES-transmission.md`). Estimate: 3 hours, about 200 lines changed (tests, one kernel change).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Do not edit `docs/spec.md` (the SPEC text below goes into
your Results section for Opus), `third_party/`, `src/blender/_painterly.pyi`, `src/painterly/kernel/types.h`.

Every number below was measured on f0d8f39 with throwaway probes (a scratch script that imports
`tests/blender_it/test_cycles_glass.py`, overrides its module constants, and renders with the same helpers; nothing
committed). To repeat one: build, run `make.sh extension`, and render glass.r0.3 on both sides with the settings named.

## Diagnosis

### 1. The bias is Cycles' Filter Glossy, which Painterly does not implement (hypothesis 5, not 1 to 4)

The test's Cycles side runs the Blender add-on default `blur_glossy = 1.0` (`intern/cycles/blender/addon/properties.py:656-663`,
default 1.0; `scene/integrator.cpp:269` turns it into `kintegrator->filter_glossy = 1.0`). The embedded Cycles script
(`tests/blender_it/test_cycles_select.py:193-290`) never sets it. In Cycles, `surface_shader_prepare_closures`
(`kernel/integrator/surface_shader.h:189-213`) widens every BSDF on later bounces: `blur_pdf = filter_glossy * min_ray_pdf`
(`min_ray_pdf` is the smallest pdf of the path so far, `shade_surface.h:610-613`), and when `blur_pdf < 1` it calls
`bsdf_blur(sc, sqrt(1 - blur_pdf) * 0.5)` (`kernel/closure/bsdf.h:666`), which raises the closure's roughness. A rough
glass sphere is entered with a pdf well below 1, so its inner bounces are rougher in Cycles. Rougher single-scatter
microfacets lose more energy, so Cycles' furnace value is lower than the same scene without the blur. Painterly has no
such filter (`grep -rn "blur_glossy\|filter_glossy\|min_ray_pdf" src` finds nothing), so it keeps the sharper roughness
and is brighter. Smooth glass (roughness 0, `min_ray_pdf` stays at the singular value) and r0.7 (alpha 0.49, already
near the blur's 0.5 cap) are not changed, which is exactly the set of keys that passed.

Measurement (glass.r0.3, 16 seeds, Painterly 256 passes, Cycles 512 samples, Clamp 0; mean of the mask mean, standard
error in brackets):

| Side | Setting | Mean |
|---|---|---|
| Cycles | Max Bounces 7, blur_glossy 1.0 | 0.92706 (2e-5) |
| Cycles | Max Bounces 32, blur_glossy 1.0 | 0.92958 (2e-5) |
| Painterly cycles | max_depth 8 | 0.94045 (3.5e-4) |
| Painterly cycles | max_depth 33 | 0.96192 (1.0e-4) |
| Cycles | Max Bounces 7, **blur_glossy 0** | 0.94049 (2e-5) |
| Cycles | Max Bounces 32, **blur_glossy 0** | 0.96174 (2e-5) |

With the blur off, Painterly at depth 8 equals Cycles at 7 (0.94045 against 0.94049) and depth 33 equals 32 (0.96192
against 0.96174, 1.8 standard errors of the Painterly side). Same table for the other keys, blur_glossy 0,
Painterly depth 8 against Cycles 7: glass.r0.0 0.9999999 against 0.9999996; glass.r0.7 0.60250 against 0.60232
(2e-3 of the Painterly side's standard error 8e-4); refraction.r0.3 0.91736 against 0.91718 (0.8 standard errors);
principled.transmission.r0.2 0.98090 against 0.98082 (0.4 standard errors).

The full slow test with only the Cycles script changed (`c.blur_glossy = 0.0` inserted before `c.sample_clamp_direct`,
72 s total), same alpha 0.01, same 16 seeds, n unchanged:

| Key | Ratio of means | p (Holm family of 5) |
|---|---|---|
| glass.r0.0 | 1.0000002 | 0.0287 |
| glass.r0.3 | 0.9999648 | 0.927 |
| glass.r0.7 | 1.0002987 | 0.834 |
| refraction.r0.3 | 1.0002012 | 0.465 |
| principled.transmission.r0.2 | 1.0000848 | 0.666 |

No key is rejected, and `bounce = smallpaint` is rejected on all five (ratios 1.0000004, 1.0633, 1.6602, 1.0903,
1.0196; p 3.05e-5). Runtimes: Cycles 21.0 s, Painterly cycles 25.9 s, Painterly smallpaint 19.8 s.

### 2. The other hypotheses, each refuted by the measurement above or a read

1. **Bounce budget**: refuted. Painterly 8 against Cycles 7 matches to the standard error with the blur off (table above), so
   the S6-1c mapping is right on this scene. With the blur on, even Painterly 8 against Cycles 8 is not close (0.94045
   against 0.92785), so a one-bounce shift would not explain it. All five scenes set Cycles' Glossy, Transmission and
   Total bounces together (`test_cycles_select.py:240-245`), so no per-type limit ends a Cycles path early. The refraction key
   is the same at 7 and 32 bounces (0.91718), so depth does not matter to it.
2. **Back-face eta**: refuted for triangles. The SVM hands the sampler the inverted IOR on a back face
   (`kernel/svm/closure.h:760`, `:816`) and `painterly_sample_cycles_closure` reads `sd->closure` directly
   (`cycles_sampled.h:78-106`); only the collector's lobe copy is un-inverted (`collect.h:384`), and mutant 3 of f0d8f39 shows the
   test sees a wrong eta. A wrong eta could not give 1.00003 on r0.3.
3. **u3 independence**: not a bias. `painterly_cycles_uniform` (`sampler.h:94-101`) is `frac(vdc(k_f) + a_i)` with a hash
   shift per (depth, dimension, pass), so within one pass the three uniforms lie on one line of the unit cube. That
   couples the draws and makes the variance ratio large (205 to 719) but cannot move the mean, which matches (ratios within
   3e-4). It is a variance cost of the design (SPEC §4), not part of this card.
4. **Specular/transmission selection in Principled**: the Principled key matches at 1.00008 with the blur off, so selection
   by `sample_weight` is unbiased on this scene.

### 3. Two consequences for Opus (do not act on them in this card)

- Painterly has no Filter Glossy. The test must switch Cycles' filter off, because the reference has no such feature. SPEC
  should say once that Cycles' Filter Glossy is not reproduced (a documented departure), and state the Cycles setting the
  statistical tests use. Proposed text goes in your Results.
- `test_cycles_glossy.py`, `test_cycles_select.py` and the other furnace tests run the same Cycles script with
  `blur_glossy = 1.0`. The open residual E of `CLOSURES-glossy-fixes.md` (Painterly 2e-5 to 4e-5 above Cycles on Beckmann and
  GGX r0.3) is the same kind of effect and is probably this. Do NOT change those tests here; report the one-line probe
  (`c.blur_glossy = 0.0`, rerun `test_cycles_glossy.py`) so Opus can decide.

### 4. The analytic hazard (from f0d8f39's report), and why Opus's ruling A fixes it

An analytic sphere keeps its outward `N` and `Ng` on an inside hit and never sets `SD_BACKFACING`
(`shader_data.h:127-139`), so the sampler sees `cos_NI <= 0` and rejects (`bsdf_microfacet.h:791-792`); that is why
`path.h:291-325` restricts the cycles-sampled glass to `triangle`. Ruling A makes the analytic inside hit look like a
triangle back face to the SVM.

## Steps

1. Preconditions: `git log --oneline -3` shows f0d8f39 on top; `git status` is clean; quote the SPEC §6 "Back faces" paragraph
   (`docs/spec.md:322-326`) and §4 "Cycles-sampled lobes" (`:170-182`) verbatim in your Results.
2. **Test fix (the whole furnace bias)**. In `tests/blender_it/test_cycles_glass.py` build the Cycles script from
   `select.CYCLES_RENDER_SCRIPT` with one replacement, so the shared script and every other test stay untouched:
   ```python
   marker = "    c.sample_clamp_direct"
   assert select.CYCLES_RENDER_SCRIPT.count(marker) == 1
   cycles_script.write_text(
       select.CYCLES_RENDER_SCRIPT.replace(marker, "    c.blur_glossy = 0.0\n" + marker),
       encoding="utf-8",
   )
   ```
   (the one line at `test_cycles_glass.py:375`). Rewrite the module docstring's Depth paragraph to add: "Filter Glossy is 0:
   Painterly does not implement Cycles' adaptive roughness blur (`surface_shader.h:189-213`)." Alpha 0.01, 16 seeds, 256
   passes, 512 samples, the 5 keys and `ensemble.decide` stay as they are. Add one non-slow test in the same file that
   asserts the generated script contains `c.blur_glossy = 0.0` before `c.sample_clamp_direct` (the replacement ran), so a
   later edit of the shared script cannot silently drop it.
3. **Ruling A, kernel** (`src/painterly/kernel/svm/shader_data.h`, analytic branch at :127-139). After setting `sd->N` and
   `sd->Ng` to the outward analytic normal, add what the triangle branch does (:116-121): if `dot(sd->Ng, sd->wi) < 0.0f`,
   `sd->flag |= SD_BACKFACING; sd->Ng = -sd->Ng; sd->N = -sd->N;`. Rewrite the comment above it. Then, in
   `src/painterly/kernel/integrator/path.h` (the `LOBE_GLASS` case, `:291-325`), drop `triangle &&` from `cycles_sampled`
   and fix the comment (analytic node glass is Cycles-sampled too). The lobes keep smallpaint's normals: `collect.h` still
   starts the lobe normal from `painterly_svm_is_default_normal` and `painterly_glass_bounce` still gets the outward `N`
   (`path.h:332-338`), so `bounce = smallpaint` and constant materials are unchanged.
   - `collect.h:384` already un-inverts the SVM's IOR when `SD_BACKFACING` is set; an analytic inside hit now takes that
     branch. For a float authored IOR the helper returns the identical float, so the smallpaint glass bounce on an
     analytic inside hit is bit-identical (Step 5 pins it).
   - Update the stale comments that say analytic primitives never set `SD_BACKFACING`: `collect.h:26`, `:208-210`,
     `shader_data.h:127`, `path.h:296-301`. `grep -rn "never set" src/painterly | grep -i backfac`.
   - **If your branch contains task/izassert** (commit 1a6ed02, "inside hits skip Cycles' valid-reflection correction"; it is
     not an ancestor of f0d8f39, so it arrives with batch 6): delete its `SD_USE_BUMP_MAP_CORRECTION` clearing in
     `shader_data.h` (the `Ng` now faces `wi`, so the correction's `Iz >= 0` precondition,
     `bsdf_util.h:327`, holds) and change its doctest "analytic primitives: an inside hit of a node glass keeps the closure
     normal it was given" (`src/test/test_svm_path.cpp`) so it expects what a triangle back face of an equivalent mesh
     gives for the same graph (compute both in the test and compare; do not copy a literal). If it fails for any other
     reason, stop and report. On this branch the workaround is absent, so only add the comment line "task/izassert's
     workaround is replaced by this change" to your Results.
4. **Ruling B** (no code change expected; it makes the existing behaviour a rule). In `bounce = cycles` a Cycles-sampled closure
   is sampled with the closure's own `N` exactly as the SVM wrote it, with no Painterly re-orientation (`path.h` reads
   `sd.closure[...]`, never `N_lobe`, at the mirror and glass cycles-sampled branches). Add a doctest in
   `src/test/test_cycles_glass.cpp`: a node glossy and a node glass whose Normal input is linked to a constant that
   points away from the hit normal, hit from the outside and the inside of the analytic sphere and the mesh cube; the vertex
   colour and `ray.d` equal what the Cycles sampler returns when the test calls it on a copy of `sd` with the same rand
   (exact `==` on the float results). That is the proof that `N_lobe` is unused. If the doctest fails, the vertex reads
   `N_lobe` somewhere: fix it to read the closure.
5. **Doctests for A** (`src/test/test_cycles_glass.cpp`, analytic scene helpers as `render_cube_furnace` at :168):
   - Analytic node-glass sphere, smooth, white furnace, `bounce = cycles`: every pixel within `1e-4` of 1 (before the change
     the minimum pixel was 0, the mean 0.910156). This is the reproduction; check it fails on f0d8f39 without Step 3
     (record that in your Results) and passes with it.
   - `bounce = smallpaint` on an analytic node-glass sphere (rays hit it from outside and inside) is bit-identical: render it
     on f0d8f39 first (before Step 3) with a throwaway driver, print the film hash with `%016llx`, pin that literal, and
     check it is unchanged after Step 3. No tolerance.
   - A direct state test: the `ShaderData` of an inside analytic hit has `SD_BACKFACING`, `Ng = -outward`, `N = -outward`,
     and the glass closure's IOR in `sd` is the inverted one (`1/ior` as a float); an outside hit has none of these.
6. **Ruling C: the rough-cube pin is exact.** In `test_cycles_glass.cpp:499` replace
   `std::fabs(mean - PINNED_ROUGH_CUBE_MEAN) <= 1e-9 * PINNED_ROUGH_CUBE_MEAN` by `mean == PINNED_ROUGH_CUBE_MEAN`
   (`CHECK` on the double; print `%.17g` of the value when it fails). The render is deterministic (fixed seed, fixed
   passes, same summation order), so a tolerance only hides a change. Recompute the literal after Steps 3 and 5 only if
   the cube changed (it must not: triangles are unaffected; if the literal moves, stop and report why). Also add the
   direct doctest the ruling allows: on a mesh back-face hit the closure's IOR in `sd` handed to the sampler is `1/ior`,
   and the sampler's eval/pdf/wo equals the same sampler called with that stored IOR (exact); with the authored IOR
   the label or the pdf differs (so the test sees the mutation).
7. **Run** (foreground, each on its own file): `make.sh build lint`; the painterly_tests subsets `*glass*`, `*analytic*`,
   `*svm path*`, `*backface*`, `*lobe normal*`, `*cycles*sampled*`; then `make.sh extension reference-blend` and
   `pytest -m slow tests/blender_it/test_cycles_glass.py -q -s` once (about 75 s). Print the ratios and p-values.
8. **Mutants** (scratch copies or apply-and-revert in one shell command; touch restored files, never `cp -p`). Each must make
   a named check fail; quote the first failing check:
   | # | Mutant | Expected failure |
   |---|---|---|
   | 1 | the Cycles script without `c.blur_glossy = 0.0` | the non-slow script test, and the slow test (glass.r0.3 rejected, 3.05e-5) |
   | 2 | analytic branch sets `SD_BACKFACING` but does not negate `Ng` and `N` | analytic furnace and state doctest |
   | 3 | analytic branch negates but does not set `SD_BACKFACING` | the state doctest (IOR not inverted), analytic furnace if the eta matters |
   | 4 | `triangle &&` restored in `path.h` | analytic furnace (mean 0.91) |
   | 5 | the cycles-sampled mirror or glass branch passes `N_lobe` (a copy of `sd` with `sc->N` overwritten) | Ruling B doctest |
   | 6 | the sampler gets `lobe.ior` (authored) on a back face | the direct eta doctest and the exact cube pin |
   | 7 | smallpaint glass weight `* 0.9999999999` | the pinned film hash (as f0d8f39 mutant 4) |
   | 8 | cube pin back to a 1e-9 tolerance and `u3` shift 0 | the pin is exact; `u3` as f0d8f39 mutant 1 |
9. **Not to be done**: no tolerance or alpha change, no change to n, no loosening of the pin, no Filter Glossy
   implementation in the engine, no edits of other tests' Cycles scripts. A key that still fails after Step 2 for a reason
   inside vendored Cycles goes into a strict-xfail test with its numbers (none is expected: all five pass).

## SPEC text for Opus to apply (put it in your Results verbatim; do not edit `docs/spec.md`)

Replace the §6 "Back faces (both modes)" paragraph with:

> **Back faces (both modes).** The SVM sees Cycles' convention: on a hit with `dot(Ng, wi) < 0`, `N` and `Ng` are negated and
> `SD_BACKFACING` is set (`kernel/geom/shader_data.h:116-121`). A triangle's `Ng` is its geometric normal. An analytic
> primitive's `Ng` and `N` are its outward normal, so an analytic hit from inside (a ray inside a sphere) is a back face, as
> a triangle's is: the SVM sees `N` and `Ng` negated and `SD_BACKFACING` set, and a glass or refraction closure's IOR is
> inverted (`kernel/svm/closure.h:760`, `:816`). The lobes keep smallpaint's normals: the bounce re-orients the lobe normal as
> "Triangles" says, and a glass lobe takes the authored IOR and normal (the collector undoes the SVM's back-face IOR inversion).
> In `bounce = cycles` a closure of the cycles-sampled set is sampled with its closure's `N` exactly as the SVM left it
> (negated on a back face, and an authored Normal input unchanged), with no Painterly re-orientation, as Cycles' sampler reads it
> (`kernel/closure/bsdf.h:173-331`); a sample from the wrong side is rejected as Cycles rejects it.

Add to §4 or §10 (Cycles-consistency departures): "Cycles' Filter Glossy (`blur_glossy`, `kernel/integrator/surface_shader.h:189-213`)
is not reproduced. A statistical comparison against Cycles sets `blur_glossy = 0`."

## Acceptance

1. `make.sh build lint` clean; the named doctest subsets pass; every mutant fails at its named check.
2. `pytest -m slow tests/blender_it/test_cycles_glass.py`: no key rejected for `bounce = cycles`, at least one rejected for
   `bounce = smallpaint`, with `ALPHA = 0.01` and `ENSEMBLE_SIZE = 16` unchanged (expect the table in Diagnosis 1).
3. The analytic smooth-glass furnace is within `1e-4` of 1; the rough-cube pin is an exact `==`; `bounce = smallpaint` film
   hashes (reference scene, analytic glass) are unchanged; oracle 52/52, T5.4 and goldens unchanged.
4. No CONTRACT file or `docs/spec.md` changed. Gate green for the committed HEAD (the coordinator runs it).

## Commit

`V1X-TRANSMISSION-FIXES: Filter Glossy off in the glass furnace test, analytic inside hits as back faces, exact cube pin`, with the
mutant table, the slow test's ratios, p and runtimes, and the SPEC text above.
