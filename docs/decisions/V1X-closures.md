# V1X closure decisions: memos for R1's ten SPEC decisions

Drafted 2026-11-05 for Opus and Micah. Status: **proposed**. Nothing here is normative until Opus copies an amendment
into `docs/spec.md`. Each memo gives the question, the options, R1's evidence, Cycles' behaviour, a recommendation,
and the exact amendment text proposed for SPEC.

Sources and citation conventions:
- R1 means `docs/research/R1-shader-analogs.md`. Its per-family reports, scripts and outputs are git-ignored and live in
  MAIN under `.cache/research/R1-shader-analogs/<family>/`, abbreviated here to `R1/<family>/`. Each `REPORT.md` has a
  report followed by a `# Verification` section, and where the two differ the verifier's verdict is quoted.
  (The reports name `/tmp/.../scratchpad/analogs/<family>/` as the script location. The same files were copied to
  `.cache/research/`.)
- Cycles paths are relative to `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`. The same kernel headers are
  vendored verbatim under `third_party/cycles/kernel/` (`third_party/cycles/VENDORED.toml:907-1060` lists every
  `kernel/closure/*.h`).
- Painterly paths are relative to the repository root, at commit `2904f6b`.

## Findings that change R1's framing

These came up while checking R1 against the code, and several memos depend on them.

1. **Every Cycles closure sampler is already vendored and its tables are already loaded.** The microfacet, sheen,
   toon, velvet, Oren-Nayar, translucent, hair and volume closures are all in `third_party/cycles/kernel/closure/`.
   `src/cycles/shim/scene/shader.cpp:202-208` loads `ggx_E`, `ggx_Eavg`, the glass E tables and `sheen_ltc`. So a
   "native lobe" means calling vendored code with Painterly's random numbers, not porting it.
2. **Multiscatter GGX costs nothing more.** The vendored SVM's setup already computes `energy_scale` from the `ggx_E`
   tables (`kernel/closure/bsdf_microfacet.h:432-483`), and `bsdf_microfacet_ggx_sample` applies it
   (`bsdf_microfacet.h:1116-1129`). Calling Cycles' sampler therefore includes multiscatter compensation. R1 had listed
   it as untested later scope (R1 decision 10; `R1/glossy/REPORT.md`, "SPEC decisions needed" item 6).
3. **Node materials already use Cycles' Principled layering.** R1's cross-cutting result 5 says the specular layer "is
   added on top". For node materials that is not so. The vendored SVM runs `closure_layering_weight`
   (`kernel/svm/closure.h:466-470`, `kernel/closure/bsdf_util.h:440-444`) before `painterly_svm_collect` reads the
   weights, so the diffuse lobe is already `Base Color · (1 − F)`. The doctest
   `src/test/test_cycles_svm_closures.cpp:645-660` checks exactly that. The additive mixture survives only in the
   constant fallback (`src/blender/addon/sync/material.py:171-201`, which has no specular lobe at all). What is wrong
   on the node path is the specular lobe's own weight: a mirror tinted by F0 (`src/painterly/kernel/svm/collect.h:96-127`)
   instead of Cycles' angle-dependent Fresnel. Memo D3 follows from this.
4. **Painterly evaluates closures front-facing only.** `src/painterly/kernel/svm/shader_data.h:79-83` keeps the authored
   normal and leaves `SD_BACKFACING` clear, so the glass lobe can make its own inside/outside test (SPEC §6). Cycles
   flips N and Ng and sets `SD_BACKFACING` on a back-face hit (`kernel/geom/shader_data.h:116-121`), and the SVM then
   inverts the IOR (`kernel/svm/closure.h:760`, `:816`). Cycles' samplers reject `cos_NI ≤ 0`
   (`bsdf_microfacet.h:793-797`). Any memo that calls a Cycles sampler therefore needs Cycles' back-face convention in
   `bounce = cycles` mode.
5. **SPEC §4 already settles decision 1 for Lambert.** Micah decided it on 2026-11-04, and §2 already defines
   `PURPOSE_BOUNCE_SHIFT = 5`. R1/transmission's proposal to take purpose id 5 for the glass choice
   (`R1/transmission/REPORT.md`, "SPEC decisions needed" item 4) therefore collides with it. Memo D1 uses a third shift
   dimension instead.

## D1. A second sample dimension in the Cycles-consistent mode

**Question.** How do non-diffuse lobes get their two (or three) uniforms in `bounce = cycles`, given that `u1 = u2` is
biased?

**Options.**
- (a) SPEC §4's construction for every lobe: `u_i = frac(vdc(k_f) + a_i)`, with independent shifts `a_i` per (pass,
  depth, dimension) and the fixed stride `k_f`. Add dimension 2 where a lobe needs a third number.
- (b) A base-3 radical inverse for u2, and base 5 for a third number (R1/transmission GL-B, R1/hair analog A).
- (c) A hashed u2 (`u2_mode = independent`, `PURPOSE_U2`).

**R1's evidence.**
- Option (a) is unbiased for every family R1 tested:
  - glossy GGX, metallic and Principled: ratios 0.9994–1.0015 over 36 cells (`R1/glossy/glossy_analogs.py expect`,
    `results_expect.json`; rerun identical in `verify/rerun_expect_stdout.txt`);
  - glass: 0.99984–1.00091, |z| ≤ 1.56 (`R1/transmission/transmission_tests.py expectation`);
  - sheen, velvet and toon: G1/G2 rows within |z| ≤ 2.61 (`R1/sheen_toon/test_expectation.py`).
- One shared shift, or `u1 = u2`, is biased:
  - translucent χ² ≈ 1.7·10⁵ (`R1/transmission/shared_shift_control.py`);
  - glossy ratio up to 1.22 with |z| in the thousands (`R1/special/glossy_ggx_test.py`);
  - Lambert −4.3% on a direction-dependent integrand (`R1/special/verify/diffuse_helix.py`);
  - fourth-order moments wrong by z = +30 and −84 (`R1/subsurface/diffuse_moments.py`).
- Option (b) is also unbiased (transmission GL-B), but SPEC §2 defines only base 2, and option (a) already exists in
  SPEC §4.

**Cycles.** Cycles draws a `float3 rand_bsdf` per bounce (`kernel/integrator/surface_shader.h:973-991`). Microfacet
glass uses `rand.z` to choose reflection or refraction (`kernel/closure/bsdf_microfacet.h:849-851`). Chiang hair uses
all three components (`bsdf_principled_hair_chiang.h:338-454`).

**Recommendation.** Option (a), with dimension index 2 of `PURPOSE_BOUNCE_SHIFT` as the third uniform. No new purpose id
and no new radical-inverse base are needed. With independent uniform shifts and k_f fixed, `(frac(x+a_0), frac(x+a_1),
frac(x+a_2))` is uniform on the 3-torus. This is the same argument SPEC §4 makes for two dimensions.

**Proposed amendment** (SPEC §2, replacing the `PURPOSE_BOUNCE_SHIFT` bullet; and SPEC §4, a new paragraph after "Why
it is Cycles' estimator"):

> - `PURPOSE_BOUNCE_SHIFT = 5`: only when `bounce = cycles` (§4). (a,b,c) = (dimension, 0, pass), with dimension 0 for u1,
>   1 for u2 and 2 for u3; depth = bounce depth. Every pixel of a pass shares it.

> **The cycles-mode draw for every lobe.** Any lobe sampled in `bounce = cycles` (§4, §6) takes its uniforms from the
> same draw: `u_i = frac(vdc(k_f) + a_i)` for i = 0, 1, 2, with `k_f` and `a_i` as above. A lobe that needs two numbers
> uses u1, u2. A lobe that needs a third (microfacet glass's reflect/refract choice) uses u3 = `frac(vdc(k_f) + a_2)`.
> One shift shared by two dimensions, or `u1 = u2`, is not allowed in this mode (R1: biased for every family tested).

## D2. A microfacet lobe kind, and Fresnel per direction

**Question.** In the Cycles-consistent mode, should glossy-family closures stop being perfect mirrors tinted by F0
(`collect.h:90-93`, `:196-199`)? If so, how are they represented?

**Options.**
- (a) Keep `LOBE_MIRROR` with F0 (today's behaviour). Rough metal renders as chrome.
- (b) Add a new `PainterlyLobeKind` `LOBE_GLOSSY` with roughness and Fresnel fields in `KernelPainterlyLobe`. This
  changes `src/painterly/kernel/types.h` and the `LobeKind` literal in `src/blender/_painterly.pyi:41`, both CONTRACT
  files.
- (c) Keep the lobe kinds. In `bounce = cycles`, a node-material lobe remembers its `ShaderClosure` index, and the
  vertex calls the vendored Cycles sampler on that closure in the hit's `ShaderData`, with D1's uniforms. The weight is
  `sc->weight · eval/pdf`, so Fresnel, tint, roughness, anisotropy, Beckmann, Ashikhmin-Shirley and multiscatter are
  all Cycles'.
- (d) A Painterly "spiral-disk" VNDF (R1/glossy A′: `r = √u1, φ = 2πu2`), which is a reimplementation outside
  `third_party/`.

**R1's evidence.**
- Today's furnace ratios against Cycles (`R1/glossy/REPORT.md`, "Today's mirror"; reproduced by its verifier): Glossy
  GGX 1.000–1.448, Metallic 0.956–1.447, Principled specular 0.092–1.400, Ashikhmin 1.000–1.921.
- A (Cycles' disk map with shifted uniforms) is 0.9987–1.0006, and A′ (the spiral disk) is 0.9994–1.0015
  (`R1/glossy/results_expect.json`). Both are exact. They differ only in direction-level structure: lag-1 on wo.x is
  −0.099 for A against −0.347 for A′ at stride 1 (`R1/glossy/glossy_analogs.py stroke`, `stroke_wz.py`).
- R1/special's "option B first" (Cycles' VNDF fed by K) was **not tested with K-driven uniforms**. Its verifier found
  that the column labelled B is analog A (`R1/special/REPORT.md`, Verification, Math). R1/glossy's analog A is the
  tested form of option (c)'s sampler.
- Velvet and glossy toon render as chrome today (`R1/sheen_toon/REPORT.md`, Closures). D4 covers them.

**Cycles.** The indirect bounce weight is `eval/pdf` (`kernel/integrator/shade_surface.h:596-597`), and the closure
weight multiplies eval (`kernel/integrator/surface_shader.h:991-994`). `bsdf_microfacet_sample`
(`kernel/closure/bsdf_microfacet.h:778-924`) takes `float3 rand`, evaluates the Fresnel per microfacet normal
(`microfacet_fresnel`, `:335-430`, called at `:843`), and handles singular roughness itself (`:676-679`). The GGX entry
point multiplies by `energy_scale` (`:1116-1129`). `bsdf_sample` (`kernel/closure/bsdf.h:173-331`) also reads
`kernel_data_fetch(objects, ...)` for the shadow-terminator offset (`:316-320`), so Painterly should call the
per-closure samplers, not `bsdf_sample`.

**Recommendation.** Option (c), gated on `bounce = cycles`. It is exact by construction (Cycles' own sampler, D1's
uniforms), touches no CONTRACT file, and needs no near-specular threshold knob, because Cycles' sampler handles
singular roughness itself. `bounce = smallpaint` keeps the F0 mirror bit for bit. Defer (d) to an experiment that
measures radiance-level strokes (D9). Constant-fallback materials keep `LOBE_MIRROR`, since the constant mapping reads
no roughness.

**Proposed amendment** (SPEC §6, after "Materials are lobe mixtures", new paragraph):

> **Cycles-sampled lobes** (`bounce = cycles` only). A lobe collected from a node material's SVM closure keeps the index
> of its `ShaderClosure`. When that lobe is chosen and the closure type is in the cycles-sampled set of §6's closure
> table, the vertex calls the vendored Cycles sampler of that closure type (never `bsdf_sample`) on the hit's
> `ShaderData`, with the uniforms of §4's cycles-mode draw. The new direction is the sampler's `wo`. The vertex colour
> is `(sc->weight / p_k) · eval / pdf` per channel, where `p_k` is the lobe's selection probability. A sample with
> `pdf = 0` or `eval = 0` ends the path with the hit's emission. Fresnel, tint, roughness, anisotropy and multiscatter
> energy compensation are therefore Cycles'. The F0 tint of `collect.h` is not applied. Under `bounce = smallpaint`
> every lobe is as above in this section, unchanged. In `bounce = cycles` the shader is evaluated with Cycles'
> back-face convention (N and Ng flipped and `SD_BACKFACING` set when `dot(Ng, wi) < 0`,
> `kernel/geom/shader_data.h:116-121`), because Cycles' samplers reject `cos_NI ≤ 0`.
> The cycles-sampled set is: the microfacet family (GGX, Beckmann, multiscatter GGX, reflection, refraction, glass),
> Ashikhmin-Shirley, and the closures of D4. The lobe kinds (`LOBE_*`) do not change.

## D3. Principled layering: additive or Cycles' albedo layering

**Question.** Should the Principled diffuse be attenuated by the specular layer's albedo, as Cycles does, or added to
it?

**Options.**
- (a) Cycles' layering, which the node path already does (finding 3).
- (b) The additive mixture, by undoing the SVM's layering in `collect.h`.
- (c) Also change the constant fallback (`material.py:_principled`) to layer.

**R1's evidence.** R1/glossy measured the grazing-rim loss of the F0 mirror: Principled specular 0.092× at μ = 0.15,
r = 0.1 (`R1/glossy/REPORT.md`, closure 3, reproduced). It assumed the diffuse was not attenuated, which finding 3
corrects for node materials.

**Cycles.** `kernel/svm/closure.h:466-470`: `weight = closure_layering_weight(albedo, weight)`, with
`closure_layering_weight(a, w) = w · saturate(1 − max(a / w))` (`kernel/closure/bsdf_util.h:440-444`).

**Recommendation.** Option (a), in both modes, as built today. Write it into SPEC so that the behaviour is normative.
With D2, the specular lobe's energy in `bounce = cycles` becomes Cycles' F(μ), so diffuse plus specular equals
Cycles' total. Under `bounce = smallpaint`, the F0 mirror stays below Cycles' albedo at grazing angles, which is a
documented property of that mode. Do not do (c): the constant mapping is a fallback with its own warning, and changing
it moves existing renders.

**Proposed amendment** (SPEC §6, appended to "M6 evaluates Blender node graphs per hit into the same lobe list"):

> The lobe weights are the closure weights that Cycles' SVM writes, including Cycles' layering of the Principled
> BSDF's lower layers under its coat, sheen and specular albedo (`kernel/svm/closure.h:466-470`,
> `kernel/closure/bsdf_util.h:440-444`). Painterly does not undo or repeat that layering. The constant mapping of
> unsupported node graphs (`material.py`) keeps its own additive three-lobe split.

## D4. Native lobes for shaped closures (velvet, toon, sheen), and whether the spiral frame steers them

**Question.** In `bounce = cycles`, how are sheen, velvet, diffuse toon and glossy toon sampled? And must the spiral
frame F orient them?

**Options.**
- (a) Status quo: sheen, diffuse toon, Oren-Nayar and translucent are `LOBE_DIFFUSE`, and velvet and glossy toon are
  `LOBE_MIRROR`.
- (b) R1 analog A ("G1"): §4's cycles-mode direction `normalize(N + F·s)`, which has density cos/π, weighted by
  `eval / (cos_o / π)` with Cycles' eval. F steers the direction.
- (c) R1 analog B ("G2"): Cycles' own sampler with D1's uniforms (D2's mechanism). The lobe sits on the closure's N or
  reflection axis, so F does not steer it.
- (d) R1 analog C: a look-first LTC warp in the spiral frame.

**R1's evidence** (`R1/sheen_toon/REPORT.md`; all reproduced exactly by its verifier).
- G1 ratios 0.9897–1.0147 (max |z| 2.02), and G2 0.9982–1.0075 (max |z| 2.61), over 39 configurations.
- Smallpaint weighting is 1.498–3.099 (diffuse toon 3.10). The 1.5 holds only when F = N (verifier, Math).
- Analog C is biased +8% to +57%.
- Variance:
  - sheen G2 has zero weight variance, against G1's relative SD 0.71 (r 0.7) and 1.83 (r 0.3, verifier);
  - glossy toon G1's relative SD is 5.7–9.3, against G2's 0.94 (verifier `verify/rerun/check_relsd.py`).
- Strokes: G2 native z keeps lag-16 +0.962 at stride 1, and G1 weight +0.555 (`test_stroke_texture.py`).
- Today velvet and glossy toon render as perfect tinted mirrors (`collect.h:90-93`; velvet and glossy toon are in
  `CLOSURE_IS_BSDF_GLOSSY`, `kernel/svm/types.h:487`, `:489`).

**Cycles.**
- Sheen: LTC sampler, eval = pdf, weight pre-multiplied by albedo (`kernel/closure/bsdf_sheen.h:27-54`, `:77-110`).
- Velvet: uniform hemisphere (`bsdf_ashikhmin_velvet.h:79-132`).
- Toon: uniform cone about N (diffuse) or about R (glossy) (`bsdf_toon.h:90-115`, `:154-187`).
- Oren-Nayar: cosine sampler (`bsdf_oren_nayar.h:129-152`).
- Translucent: cosine about −N (`bsdf_diffuse.h:103-125`).
- Every sampler takes `float2 rand` (dispatch at `kernel/closure/bsdf.h:173-301`).

**Recommendation.** Split by Cycles' own closure category:
- `CLOSURE_IS_BSDF_DIFFUSE` closures other than plain Lambert (Oren-Nayar, sheen, diffuse toon, translucent, rough
  translucent) use (b). The spiral frame keeps steering the diffuse family, as §4 does for Lambert, and the expectation
  is exact. The axis is the closure's N, or −N for translucent. Lambert (`CLOSURE_BSDF_DIFFUSE_ID`) stays on §4
  unchanged.
- Glossy-category shaped closures (velvet, glossy toon) use (c), with Cycles' own sampler. Their lobes are peaked or
  reflection-axis, and (b)'s variance there is 6–10× higher.

Reject (d) as a default. Inherit Cycles' skip of a near-zero-albedo sheen (`bsdf_sheen.h:44`): it is in the SVM setup
and already vendored.

The variance cost of (b) for low-roughness sheen (relative SD 1.83) is the price of keeping F's steering. If Opus
prefers zero variance, the alternative is (c) for sheen too. The memo marks this as the one open sub-choice.

**Proposed amendment** (SPEC §4, new paragraph at the end of "Cycles-consistent bounce"):

> **Shaped diffuse closures** (`bounce = cycles`). A lobe from a node-material closure in Cycles' diffuse category
> other than `CLOSURE_BSDF_DIFFUSE_ID` (Oren-Nayar, sheen, diffuse toon, translucent, rough translucent) uses the same
> draw and direction as above, with the closure's own normal `N_c` as the axis (`−N_c` for translucent and rough
> translucent): `d = N_c + F·s`, `wo = normalize(d)`. Its vertex colour is `(sc->weight / p_k) · eval(wo) · π /
> dot(N_c, wo)` per channel, where `eval` is the vendored Cycles eval of that closure type (which includes the cosine),
> and `cost = 1`. When `dot(N_c, wo) ≤ 0` the colour is 0. K advances as in smallpaint mode (these lobes are
> `LOBE_DIFFUSE` there), so `k_consumed` does not depend on `bounce`.

And in SPEC §6, with D2's cycles-sampled set:

> Velvet (`CLOSURE_BSDF_ASHIKHMIN_VELVET_ID`) and glossy toon (`CLOSURE_BSDF_GLOSSY_TOON_ID`) are cycles-sampled
> (D2's rule): Cycles' own sampler, uniforms u1 and u2. They do not advance K, as their smallpaint-mode lobe
> (`LOBE_MIRROR`) does not. Cycles' integrands are reproduced as they are, including toon's missing cosine and
> velvet's `1/cos_NI`.

## D5. Transparent bounces counted separately from `max_depth`

**Question.** Should transparent (and ray-portal) continuations stop consuming the `max_depth` budget?

**Options.**
- (a) Status quo: every transparent hit uses one iteration of the depth loop (`src/painterly/kernel/integrator/path.h:85`,
  `:155-158`).
- (b) A separate budget `transparent_max_depth`, as Cycles does, in `bounce = cycles` only.
- (c) Option (b) in both modes.

**R1's evidence.** Code-derived, not rendered: `R1/transmission/REPORT.md` (Transparent; verifier "stands").
R1/special adds that ray portals count as transparent in Cycles (`R1/special/REPORT.md`, Ray Portal BSDF).

**Cycles.**
- A transparent or portal label increments `transparent_bounce`, not `bounce`, and does not count against
  `max_bounces` (`kernel/integrator/path_state.h:118-140`).
- `transparent_max_bounces` defaults to 8 (`blender/addon/properties.py:784-789`), and `max_bounces` to 12 (`:752-757`).
- Cycles also advances the RNG offset per transparent bounce (`path_state.h:139`), so a transparent hit does not reuse
  the next surface's random numbers.

**A hazard option (b) must avoid.** Painterly's closure-selection hash uses the depth (`lobe.h:56-57`, SPEC §6). If a
transparent vertex did not advance that hash argument, two stacked sheets of a material that is 50% transparent and
50% diffuse would draw the same u at the same depth: P(both transparent) = 0.5 instead of 0.25, which is biased.

**Recommendation.** Option (b). Separate the counters:
- `depth`, the non-transparent bounce count, drives termination against `max_depth`, `k_f` and `PURPOSE_BOUNCE_SHIFT`.
  Transparent vertices draw nothing from them, so §4's stride `max_depth` is unchanged.
- `transparent_depth` terminates against the new knob `transparent_max_depth` (default 8, Cycles' default).
- The vertex index `v = depth + transparent_depth` replaces depth in the `PURPOSE_CLOSURE` hash.
- The scratch buffer grows to `max_depth + transparent_max_depth` vertices.

`bounce = smallpaint` keeps option (a) bit for bit. A volume-only material (D6) and a ray portal count as transparent.

**Proposed amendment** (SPEC §6, "Termination and hits", new bullet; and SPEC §8, Path row, new knob):

> - In `bounce = cycles`, a vertex whose lobe is `transparent` (including volume-only materials and ray portals) does
>   not count against `max_depth`. It counts against `transparent_max_depth` (knob, default 8: Cycles'
>   `transparent_max_bounces`, `intern/cycles/blender/addon/properties.py:784-789`). The path ends with 0 when either
>   budget is exhausted before intersecting. `depth` in §2, §4 and §6 means the non-transparent bounce count, except
>   that the `PURPOSE_CLOSURE` hash takes the vertex index `depth + transparent_depth`. In `bounce = smallpaint` every
>   vertex counts against `max_depth`, as before.

> | Path | … `transparent_max_depth` (8; `bounce = cycles` only, §6) … |

## D6. A volume-only material passes through instead of rendering black

**Question.** A material with Volume linked and Surface unlinked renders black today. Should it pass through?

**Options.**
- (a) Black (today: `material.py`'s `_black()` for an unlinked Surface; `collect.h:205-210`'s zero-weight fallback on
  the SVM path).
- (b) Pass-through: one `transparent` lobe of weight 1, which draws no K.
- (c) Real volumes (D10).

**R1's evidence.** R1/volume's report claimed that black matches Cycles. Its verifier **refuted** that claim, from
code: Cycles sets `SD_HAS_ONLY_VOLUME` and passes the ray through (`R1/volume/REPORT.md`, Verification, Citations).
R1's summary records the verdict as "weakened (pass-through, not black)".

**Cycles.**
- `scene/shader.cpp:656-658` sets `SD_HAS_ONLY_VOLUME` when a volume is connected and no surface is.
- `kernel/integrator/surface_shader.h:1048-1050` gives transparency 1.
- `kernel/integrator/shade_surface.h:779` skips the surface shader, and `:637-648`'s
  `integrate_surface_volume_only_bounce` continues the ray with `LABEL_TRANSMIT | LABEL_TRANSPARENT`.
- `path_state.h:245-259`: volume-bounds crossings are counted separately and are not transparent bounces.
- Volume closures on a surface are ignored (`kernel/svm/closure.h:1311-1312`), which Painterly already matches.

**Recommendation.** Option (b), in both modes. This is a sync correctness fix, not an estimator change: smallpaint has no
volumes, so oracle and T5.4 parity are untouched. Implement it in the add-on: when the Cycles output's Surface is
unlinked and its Volume is linked, the material is `[("transparent", (1, 1, 1), 0.0)]`, with one warning that volumes
are not rendered. The absorption and scattering of the medium are lost (D10). Cycles' separate volume-bounds counter
is approximated by D5's transparent budget in `bounce = cycles`.

**Proposed amendment** (SPEC §6, "Blender extras", new bullet):

> - A material whose Cycles output has its Volume input linked and its Surface input unlinked is a volume boundary, as
>   in Cycles (`SD_HAS_ONLY_VOLUME`, `intern/cycles/scene/shader.cpp:656-658`): it becomes one `transparent` lobe of
>   weight (1, 1, 1), and the sync warns once that the volume itself is not rendered. A material with neither input
>   linked stays black.

## D7. Holdout and alpha in the film (and the EEVEE-only nodes)

**Question.** Painterly writes alpha 1 everywhere (`src/blender/addon/film.py:67-79`). A Holdout node has no row, so
its material falls back to grey diffuse with a warning. Should holdout produce film alpha? And how should the EEVEE-only
nodes render?

**Options.**
- (a) Status quo: grey, with a warning.
- (b) Cycles' holdout: when the scene's Film → Transparent is on, a holdout hit on a camera or transparent-chain ray
  writes transparency and stops. When it is off, the holdout surface is black (no BSDF). Background misses under
  transparent film also write alpha 0. This needs a per-pixel transparency accumulator in the core, and therefore a
  `_painterly.pyi` change.
- (c) Holdout only as black, with no alpha.

**R1's evidence.** `R1/special/REPORT.md` (Holdout; EEVEE-only nodes; verifier "stands"). A headless Cycles probe
(`R1/special/blender/eevee_nodes_under_cycles.py`; rerun `verify/probe_rerun.log`) measured: Diffuse 0.8, EEVEE
Specular BSDF 0.0, Shader to RGB into an Emission colour 1.0 (link dropped, default white), unlinked surface 0.0.
Painterly renders 0.8 grey for both EEVEE nodes.

**Cycles.**
- The holdout closure sets `SD_HOLDOUT` and allocates no BSDF (`kernel/svm/closure.h:1453-1473`).
- `integrate_surface_holdout` writes transparency only under `PATH_RAY_TRANSPARENT_BACKGROUND`, and stops the path
  when the holdout weight is 1 (`kernel/integrator/shade_surface.h:98-118`).
- Unmapped EEVEE nodes give `node == nullptr`, and their links are dropped (`blender/shader.cpp:1449-1452`).

**Recommendation.**
- Now: (c) plus Cycles parity for the EEVEE nodes. Add Holdout, Specular BSDF (EEVEE) and Shader to RGB rows whose
  result is what Cycles renders: holdout black, EEVEE Specular black, and a dropped Shader to RGB link (so the
  consumer's default applies). Each warns that it is EEVEE-only or holdout-only.
- Later: (b), together with V1X-PASSES (it needs the film alpha and the `film_transparent` read, which are the same
  plumbing as render passes). (b) matches Cycles exactly and draws no K.

**Proposed amendment** (SPEC §6, "Blender extras", new bullets; and SPEC §7 "Film", deferred bullet):

> - A Holdout shader has no lobe. Its surface ends the path with its emission only (black), as Cycles renders it with
>   Film → Transparent off. Nodes that Cycles does not sync (EEVEE's Specular BSDF, Shader to RGB) are treated as Cycles
>   treats them: the node is absent and its links are dropped (`intern/cycles/blender/shader.cpp:1449-1452`), with one
>   warning per node.

> - (Deferred to V1X-PASSES.) With the scene's Film → Transparent on, the film keeps a transparency per pixel. A
>   camera-ray miss adds 1. A holdout hit on a camera ray, or on a ray that has crossed only transparent lobes, adds its
>   holdout weight times throughput and ends the path, as `integrate_surface_holdout` does
>   (`kernel/integrator/shade_surface.h:98-118`). Alpha = 1 − transparency / passes.

## D8. Bump: implement with a filter-width knob, or warn

**Question.** Bump is a silent no-op: `sd->dP = 0`, so `Rx = Ry = 0` and `svm_node_set_bump` returns N
(`src/painterly/kernel/svm/shader_data.h:47-53`; `kernel/svm/displace.h:49-82`). Should it be fixed, and how?

**Options.**
- (a) A Painterly knob `bump_filter_width` used as a world-space dP.
- (b) Cycles' compact ray differentials: the camera's `dD` (`kernel/camera/camera.h:115-118`), carried to the hit
  (`differential_transfer_compact`, `kernel/util/differential.h:138`) and widened at each bounce by roughness
  (`bsdf_widen_dD`, `kernel/closure/bsdf.h:77`, used at `shade_surface.h:588-591`). Then `sd->dP` is what Cycles
  computes, and the Bump node's own Filter Width (`node.bump_filter_width`, `displace.h:79`) applies unchanged.
- (c) A warning whenever a material contains Bump.

**R1's evidence.** `R1/textures/REPORT.md` (Bump; verifier "stands; verified by reading, not run in Blender"). R1
proposed (a) or (c).

**Cycles.** `svm_node_set_bump` builds tangents from `differential_from_compact(Ng, sd->dP)` (`displace.h:31-50`). The
bump's height samples are offset by `dP · bump_filter_width` (`kernel/svm/attribute.h:183-186`). Everything is gated
on `__RAY_DIFFERENTIALS__` (`kernel/features.h:145`).

**Recommendation.** (c) immediately, then (b). Option (a) would be a non-Cycles knob that duplicates the node's own
Filter Width. Option (b) makes bump match Cycles with no new knob. It moves no smallpaint parity value (the reference
scene has no node materials), and it can only bring the golden scenes closer to Cycles. Its acceptance is a golden
scene with a Bump node under the existing band. `dP` is a camera-geometry quantity, independent of the jitter knob.

**Proposed amendment** (SPEC §6, "Blender extras", new bullet):

> - Ray differentials are Cycles' compact ones: the camera ray's `dD` from the camera's pixel spacing
>   (`intern/cycles/kernel/camera/camera.h:115-118`), transferred to each hit (`differential_transfer_compact`) and
>   widened at each bounce as Cycles widens it (`bsdf_widen_dD`). `ShaderData::dP` is set from them, so the Bump node
>   and the derivative outputs of the SVM behave as in Cycles. They do not depend on `jitter` or on K. Until this is
>   implemented, a material containing a Bump node warns once that bump has no effect.

## D9. A radiance-level stroke statistic as the look's acceptance criterion

**Question.** Which statistic decides that a mode or analog "keeps the strokes"?

**Options.**
- (a) Direction-level lag-1, as R1 measured it. Its sign is negative for every variant, so it cannot show strokes.
- (b) Experiment 015's H4: the row lag-1 autocorrelation of the residual (render minus the variant's ensemble mean)
  over eroded surface masks, as a one-sided permutation test against an iid control.
- (c) Option (b) extended to a lag profile ℓ ∈ {1, 2, 4, 8, 16}, because the look is a lag-2^k structure.
- (d) Experiment 003's pattern correlation against the reference image. It applies only to the reference scene in
  smallpaint mode.

**R1's evidence.**
- Direction-level lag-1 is negative for every variant: −0.78 for smallpaint's curve, −0.28 to −0.55 with shifts,
  about 0 for iid (R1 summary, cross-cutting 4).
- The shift weakens the smallpaint stroke from lag-16 0.99 to 0.82 (`R1/sheen_toon/control_common_shift.py`).
- The helix row chain's lag profile is: odd lags −0.71 to −0.77, lag 4 +0.89, lag 8 +0.97, lag 16 +0.99
  (`R1/textures/verify/stroke_lags.py`).
- Experiment 015's H4: V3 +0.035 against V1 −0.0001, supported (`experiments/015-2026-11-04-cycles-bounce/README.md:88-90`,
  `:320`).

**Cycles.** Not applicable: Cycles has no stroke structure. Its iid sampler is the null.

**Recommendation.** (c) for any claim of stroke structure in `bounce = cycles`, and (d) unchanged for smallpaint-mode
fidelity. Expectation against Cycles (`compare_ensembles`) stays the correctness gate. The stroke statistic is the
look gate, and a look claim is only made through a pre-registered one-sided permutation test against the iid control.
Use `analysis/painterly_analysis/metrics.py:noise_corrected_lag` (which takes a lag) or `lag1_autocorrelation`
generalised to a lag. Do not set a numeric threshold in SPEC: the test is against the iid control.

**Proposed amendment** (SPEC §3, new note at the end):

> **Stroke statistic.** A claim that a mode keeps stroke structure is tested on radiance, never on directions. For each
> render, the residual is the render minus the ensemble mean of its own variant. Over each eroded surface mask, `S(ℓ)` is
> the Pearson correlation of residual luminance pairs ℓ pixels apart along rows, for ℓ ∈ {1, 2, 4, 8, 16} (the look is a
> lag-2^k structure, R1). The claim holds for a lag ℓ if `S(ℓ)` exceeds the iid control's (the same mode with every
> uniform from `rng_unit`), by a one-sided permutation test at the pre-registered alpha (`ensemble.py`). Experiment 003's
> pattern correlation remains the fidelity measure for the reference scene in `bounce = smallpaint`.

## D10. Later scope: hair curves, slab volumes, the subsurface probe, multiscatter GGX tables

**Question.** Which of R1's remaining families are in v1.x scope, and what do they render until then?

**Options and R1's evidence, per item.**
- **Multiscatter GGX.** No longer a separate item (finding 2): D2's mechanism includes it.
- **Hair.**
  - Curves are skipped at sync (`src/blender/addon/sync/geometry.py:64-67`).
  - On meshes, R1's analog A with Cycles' sampler is exact against Cycles' masked estimator
    (`R1/hair/hair_tests.py`; verifier "stands").
  - About 10% of hair-reflection samples at r = 0.7 fall below the surface (`R1/hair/REPORT.md`, Verification).
  - Hair needs `dPdv` tangents, which `shader_data.h:57-59` zeroes.
  - Chiang needs 3 uniforms, which D1's u3 gives.
- **Subsurface.**
  - The diffuse fallback preserves the mean in the Cycles-consistent mode and loses only blur
    (`R1/subsurface/REPORT.md`, verifier "stands").
  - The Burley disk probe needs a teleporting vertex and a probe ray. Its per-hit weight is 2 under Cycles' 3-axis MIS
    (verifier `verify/check_flat_weight.py`).
- **Slab volumes.**
  - R1/volume's Cycles-consistent HG estimator validated the wrong integrand. Volume phase functions carry no cosine,
    so the correct weight is 1 (verifier, Math; `R1/volume/verify/extra_checks.py`).
  - Volumes need distance sampling: a new event type that SPEC §2 does not have.

**Cycles.**
- Hair: `kernel/closure/bsdf_hair.h`, `bsdf_principled_hair_chiang.h:338-454`; Huang draws from `lcg_state`
  (`bsdf_principled_hair_huang.h:620-836`).
- Subsurface: `kernel/integrator/subsurface_disk.h`, `subsurface_random_walk.h`.
- Volumes: `kernel/integrator/shade_volume.h:905-976`.

**Recommendation.**
- **Hair.** Out of v1.x scope until curves render. The hair node rows may land earlier with D2's mechanism on meshes,
  because Chiang and the hair BSDF are ordinary cycles-sampled closures once the tangent is available. Huang stays
  unsupported: its draw count is open-ended.
- **Subsurface.** Keep the diffuse fallback in both modes, documented. The probe is a v2 item.
- **Volumes.** Keep D6's pass-through. Slab volumes are a v2 item with their own SPEC section.

**Proposed amendment** (SPEC §6, "Blender extras", new bullet):

> - Not rendered in v1.x, each with one warning: hair curves (skipped at sync), volumes (a volume-only material is a
>   transparent boundary, D6; volume closures on a surface are ignored, as in Cycles), and subsurface transport (every
>   BSSRDF is its diffuse limit; in `bounce = cycles` this preserves the mean on flat surfaces and loses only the blur).
>   Hair closures on meshes are cycles-sampled (§6) once their node rows exist. The Principled Hair Huang model is
>   unsupported.

## Implementation cards

Cards that follow from these memos, each conditional on its decision:
- `docs/tasks/V1X/CLOSURES-glossy.md` (D1, D2; D3 is documentation only).
- `docs/tasks/V1X/CLOSURES-transmission.md` (D1, D2, D5, D6).
- `docs/tasks/V1X/CLOSURES-sheen-toon.md` (D1, D2, D4).

All three depend on V1X-BOUNCE-CORE landing first (`k_f`, `PURPOSE_BOUNCE_SHIFT`, the `bounce` socket). Glossy lands
first, because it creates the shared machinery: the closure index on lobes, the back-face convention in `bounce = cycles`,
and the cycles-mode draw helper. D7 and D8 become node-batch cards under V1X-NODES (the rows) and V1X-PASSES (film
alpha). D9 is a SPEC note used by the cards' look checks. D10 needs no card.
