# Experiment 015: a Cycles-consistent painterly diffuse bounce (V1X-BOUNCE)

Status: pre-registered. Background, Hypothesis and Method are committed before any render of this experiment. The
results go in a later commit.

## Background

Micah asked (2026-11-04) for Painterly to be "a painterly version of Cycles", and approved a selectable
Cycles-consistent bounce (BACKLOG `V1X-BOUNCE`). On Micah's Cornell box (an open-fronted box, a quad emitter of
strength 100, no world), smallpaint's bounce (SPEC §4) gives per-surface means from 0.01× (the boxes) to 1.63× (the
white walls) of Cycles. The reasons, from the code:
- `d = N + F s` with `s` on a hemisphere around the spiral frame's z (`src/painterly/kernel/closure/bounce.h`), so
  directions lean toward the camera and leave through the open front;
- the weight `cost = dot(d, N) = 1 + dot(F s, N)`, whose mean over a uniform hemisphere is 1.5, where Lambert
  importance sampling has weight 1;
- `u1 = u2 = vdc(K)` (SPEC §2), a one-dimensional set of directions;
- consecutive K within one path (SPEC §3), so a path's bounce directions are tied to each other.

Opus's throwaway prototype (`prototype.patch`, applied to `aba8995`; environment variables select the variants) changed
the bounce to:
- `s` on the full sphere (`z = 2u - 1`). Then `normalize(N + s)` has density `cos θ / π` about N for any rotation F,
  because a point uniform on the sphere maps to the half-vector of N and s, and that map's Jacobian gives
  `p(ω) = (1/4π) · 4 (ω·N)`. The Lambert weight `f cos / p` is then the albedo, and the bounce returns weight 1.
- **V2**: a Cranley-Patterson shift per (pass, depth, dimension), shared by all pixels: `u_dim = frac(vdc(K) + a)`, where `a`
  is `rng_unit(seed, purpose, depth, 0, 0, pass)`. For one pixel the shifts are independent and uniform across passes, so
  each pass is an unbiased sample. Neighbouring pixels share the shifts, so their errors stay correlated.
- **V3**: V2 plus a fixed stride. Pixel `col` of a row chain takes `vdc(K0 + col · max_depth + depth + 1)`, whatever its
  path length. This restores the regular spacing of K between pixels that smallpaint's closed scene gives by accident.
- **V1**: the full sphere with independent hashed `u1` and `u2` (plain Monte Carlo). This is the no-structure baseline.

Single-seed prototype ratios to Cycles (Cycles 512 samples, Painterly 1024 passes; the light's Blackbody makes Cycles'
light (1.04, 0.98, 1.03) of Painterly's white): V0 (today) 0.01-1.63; V1 0.93-1.02; V2 0.94-1.17; V3 0.92-1.02. Those
renders motivated this experiment. They are not its data: they used one seed, Cycles' default Clamp Indirect, and a
coloured light.

## Hypothesis

Derived from the prototype ratios above, and from the importance-sampling argument for V1-V3.
- **H1** (V0 is biased): on the scene below, V0's per-surface means differ from Cycles' on at least one key.
- **H2** (V1 is Cycles-consistent): no key differs between V1 and Cycles.
- **H3** (V3 is Cycles-consistent): no key differs between V3 and Cycles.
- **H4** (V3 keeps stroke structure): the row lag-1 autocorrelation of V3's residual is greater than V1's. The residual is
  one render minus the mean of its variant's ensemble, over the white back wall's mask, at 64 passes.
  Derivation: the prototype's V3 shows horizontal streaks at 64 passes and V1 shows grain (qualitative, one seed).
- **Exploratory** (no claim): V2's per-surface means, and the lag-1 statistic of V0 and V2. These are reported, not tested.

A "difference" is a Holm-rejected key under `analysis/painterly_analysis/ensemble.py` `compare_ensembles` at
`alpha = 0.01`. H4 is a one-sided `permutation_pvalue` at `alpha = 0.01`.

## Method

**Scene.** The geometry of Micah's `tests/CornellBox.blend` (uncommitted, Micah's file; its sha256 is recorded in
`results.json`) is exported once by `export_scene.py` to `scene.json`: world-space vertices, faces, the material per
face, and the camera. `make_scene.py` rebuilds the scene from `scene.json` in Blender 5.2.2 with the materials:
- Diffuse BSDF roughness 0: grey 0.4 (`cbox_Material`), red (0.5, 0, 0), green (0, 0.5, 0), boxes 0.5;
- the emitter: Emission, colour (1, 1, 1), strength 100, with the Blackbody node removed, so both engines see a
  white light (Painterly has no Blackbody row);
- no world (black), 500 × 500, the file's camera.

**Cycles.** Path tracing on the CPU: 512 samples, max bounces 128 (all types), Clamp Direct and Clamp Indirect 0 (the
default indirect clamp of 10 biases indirect light), denoising off, filter width 1.5 (the default), and a different seed
per ensemble member. Output: float32 EXR.

**Painterly.** The extension built from `aba8995` + `prototype.patch`, installed in a fresh profile.
- `units = blender`, `chain = row`, `max_depth = 20`, `ghost_lights` irrelevant (no lights), and the seed varied per
  ensemble member.
- Variants by environment:
  - V0: no variable;
  - V1: `PAINTERLY_PROTO=1 PAINTERLY_PROTO_U1=hash`;
  - V2: `PAINTERLY_PROTO=1 PAINTERLY_PROTO_U1=cp`;
  - V3: `PAINTERLY_PROTO=1 PAINTERLY_PROTO_U1=cs`.
- Spiral frame `camera` (the default) for all four. Passes: 256 for H1-H3, 64 for H4.

**Masks.** One Cycles render, with every material replaced by an Emission of a distinct integer, 1 sample, filter width
0.01 and max bounces 0, labels the pixels by material. Each label's mask is eroded by 3 pixels: the 1.5 px filter's
support, doubled. The emitter is excluded.

**Keys.**
- `boxes.{r,g,b}` and `white.{r,g,b}`;
- `red.r` and `green.g` (the other channels of the coloured walls are about 3e-4 in Cycles: noise only).

That is 8 keys. Each key is the mean of the channel over the mask in one render.

**Ensembles.** n = 16 renders per Painterly variant (seeds 1-16) and m = 16 Cycles renders (seeds 1-16). Before testing,
`min_attainable_pvalue(16, 16)` is checked against the first Holm threshold `0.01 / 8` (the power guard in
`compare_ensembles`).

**H4 statistic.** For each 64-pass render of V1 and V3, the residual is the render minus its variant's ensemble mean.
Over the white wall's eroded mask, take the Pearson correlation of horizontally adjacent residual pairs (luminance, Rec.709
weights), one value per render. The test is a one-sided permutation test, V3 > V1.

**Scripts.**
- `export_scene.py`, `make_scene.py`, `render_cycles.py`, `render_painterly.py`, `analyse.py`;
- outputs: `results.json`, and PNG previews ≤ 1 MB each of one seed per variant;
- EXRs go under `out/` (git-ignored).

## Results

Command (from this directory, with `<checkout>/analysis` on `PYTHONPATH`, the Method's `.venv` Python, `-P -s`):
`analyse.py` writes `results.json` and the four previews. It ran in about 16 s. The statistics below are read from
`results.json`. The render history and the determinism checks come from `out/logs` and from byte comparisons, and are
labelled as such.

**Inputs checked.**
- `out/cycles`: 16 renders (seeds 1-16, 512 samples), each with `.npy`, `.exr` and `.json`.
- `out/painterly/V{0..3}-p{256,64}`: 16 renders in each of the 8 groups, each with `.npy`, `.exr` and `.json`. Every `.json`
  records the variant's environment (V0: all three variables unset).
- Several groups contain renders that were made more than once, and one first attempt failed (below). Each committed
  `.npy` is the output of one attempt.

**Render history (from `out/logs`).** Some (variant, seed) pairs were rendered by two processes at the same time: the per-group
logs (`V*-p256.log`, `V*-p64.log`) and the lane logs (`lane1.log` to `lane4.log`) both wrote the same files.
`render_painterly.py` skips a seed only if its `.npy` exists when the process reaches it, so a process that reached a
seed before the other finished still rendered it, and the process that wrote last leaves its `.npy` in place. The table counts the logged
`render_painterly:` lines per group, and gives the log of the attempt whose `render_seconds` matches the group's
committed `.json`:

| group | logged render lines | seeds rendered twice | committed `.npy` from |
|---|---|---|---|
| V0-p256 | 26 | 7-16 | seed 7: `V0-p256.log`; seeds 8-16: `lane3.log` |
| V0-p64 | 16 | none | - |
| V1-p256 | 24 | 8-13, 15, 16 | `lane3.log` |
| V1-p64 | 16 | none | - |
| V2-p256 | 29 | 3-5, 7-16 | seeds 3, 4, 5, 7, 8, 11: `lane4.log`; seeds 9, 10, 12-16: `V2-p256.log` |
| V2-p64 | 20 | 13-16 | seeds 13, 14: `V2-p64.log`; seeds 15, 16: `lane1.log` |
| V3-p256 | 24 (plus 1 failed) | 3-6, 8-11 | seeds 3-6: `lane2.log`; seeds 8-11: `V3-p256.log`; seed 12: `lane2.log` |
| V3-p64 | 16 | none | - |
| Cycles | 16 | none | `out/cycles` is the first 16 lines of `lane1.log` |

V3-p256 seed 12 failed in its first attempt (`V3-p256.log`): `EXR_ERR_BAD_CHUNK_LEADER` on reading the EXR, then
`RuntimeError: render is (0, 0), not 500 square`, which ended that process. Its only successful render is in
`lane2.log`. The `.exr` files of the duplicated seeds were written by the same overlapping processes; `analyse.py`
reads only the `.npy` files.

**Determinism checks (this Results section).** Each row re-rendered one (variant, seed) pair with the same
`render_painterly.py`, profile and settings, into a scratch directory outside the repository, and compared the new
`.npy` with the committed one by `cmp`:

| re-render | committed file came from | threads | result (sha256, first 16 hex) |
|---|---|---|---|
| V0-p256 seed 8 | `lane3.log` (duplicated) | 8 | byte-identical (`a282349fdcfdfc44`) |
| V1-p256 seed 9 | `lane3.log` (duplicated) | 8 | byte-identical (`24487d7855914dd0`) |
| V2-p256 seed 3 | `lane4.log` (duplicated) | 8 | byte-identical (`5dedb5d41d1b8e9d`) |
| V2-p64 seed 15 | `lane1.log` (duplicated) | 8 | byte-identical (`4033a1cacd9e198b`) |
| V3-p256 seed 3 | `lane2.log` (duplicated) | 8 | byte-identical (`550b97703b04afd3`) |
| V3-p256 seed 12 | `lane2.log` (after the failed attempt) | 8 | byte-identical (`25029edea8d68714`) |
| V0-p64 seed 1 | `V0-p64.log` (8 threads) | 4 | byte-identical (`bd3e9b0318aa391e`) |

The last row is the thread-count check (deviation 1). Seven of seven pairs are identical. The other duplicated pairs
were not re-rendered: their determinism is not checked, only inferred from these seven.

**Scene check (original file vs rebuilt scene, Cycles, seeds 1-4, per-key means; ratio = original / rebuilt).** The
original has a Blackbody light; the rebuilt scene does not (Method). No pass rule was pre-registered for this check, so
it is reported as numbers.

| key | original | rebuilt | ratio |
|---|---|---|---|
| boxes.r | 0.157813 | 0.151365 | 1.0426 |
| boxes.g | 0.140739 | 0.143040 | 0.9839 |
| boxes.b | 0.125259 | 0.121006 | 1.0352 |
| white.r | 0.337233 | 0.323473 | 1.0425 |
| white.g | 0.328749 | 0.334090 | 0.9840 |
| white.b | 0.291356 | 0.281423 | 1.0353 |
| red.r | 0.513284 | 0.492355 | 1.0425 |
| green.g | 0.534175 | 0.542896 | 0.9839 |

The per-channel ratios (1.04, 0.98, 1.03) are the light tint the prototype's notes give. This check does not establish
that nothing else differs between the two scenes.

**Masks (mask render, seed 1; 500 × 500 = 250,000 px).** Raw pixel counts, then after the 3-iteration erosion:

| label | material | raw px | eroded px |
|---|---|---|---|
| 1 | cbox_Material (white) | 111,813 | 102,490 |
| 2 | cbox_red | 38,609 | 35,741 |
| 3 | cbox_green | 38,301 | 35,439 |
| 4 | box_Material | 44,542 | 41,655 |
| 5 | Emitter (excluded) | 1,444 | 868 |
| 0 | background | 15,291 | - |

Raw counts sum to 250,000. The labels equal the original file's labels (`labels_identical_to_original: true`); the
maximum deviation of the label image from an integer is 0.0. The label `cbox_Material` is the whole white set: in
`scene.json` it is three faces of `cornell_box`, the floor (z = 0.00004, i.e. 0), the ceiling (z = 548.8) and the back wall (y =
559.2). Its counts include all three (deviation 6).

**H1-H3: `compare_ensembles` per variant against Cycles (n = m = 16, 256 passes, two-sided, Holm at alpha = 0.01).**
The power guard passed for each variant: `min_attainable_p` = 1e-5 (Monte Carlo branch, 100,000 resamples, since
C(32,16) > 100,000), against the first Holm threshold 0.01 / 8 = 1.25e-3. The guard is evaluated inside
`compare_ensembles`, after the p-values and before the Holm decision (deviation 3). p = 1e-5 is the floor of the Monte
Carlo test: no resampled split was as extreme.

V0 (no variable):

| key | Cycles mean | V0 mean | ratio | p | Holm |
|---|---|---|---|---|---|
| boxes.r | 0.151356 | 0.0000078 | 0.00005 | 1e-5 | rejected |
| boxes.g | 0.143027 | 0.0000078 | 0.00005 | 1e-5 | rejected |
| boxes.b | 0.120991 | 0.0000078 | 0.00006 | 1e-5 | rejected |
| white.r | 0.323460 | 0.567166 | 1.7534 | 1e-5 | rejected |
| white.g | 0.334075 | 0.604114 | 1.8083 | 1e-5 | rejected |
| white.b | 0.281417 | 0.543440 | 1.9311 | 1e-5 | rejected |
| red.r | 0.492318 | 0.328697 | 0.6677 | 1e-5 | rejected |
| green.g | 0.542867 | 0.222505 | 0.4099 | 1e-5 | rejected |

V1 (full sphere, independent hashed u1, u2):

| key | Cycles mean | V1 mean | ratio | p | Holm |
|---|---|---|---|---|---|
| boxes.r | 0.151356 | 0.151595 | 1.0016 | 0.046 | not rejected |
| boxes.g | 0.143027 | 0.143332 | 1.0021 | 0.00883 | not rejected |
| boxes.b | 0.120991 | 0.121253 | 1.0022 | 0.0393 | not rejected |
| white.r | 0.323460 | 0.323557 | 1.0003 | 0.594 | not rejected |
| white.g | 0.334075 | 0.334203 | 1.0004 | 0.534 | not rejected |
| white.b | 0.281417 | 0.281499 | 1.0003 | 0.668 | not rejected |
| red.r | 0.492318 | 0.493244 | 1.0019 | 0.0346 | not rejected |
| green.g | 0.542867 | 0.543512 | 1.0012 | 0.111 | not rejected |

V3 (V2 plus fixed per-pixel stride):

| key | Cycles mean | V3 mean | ratio | p | Holm |
|---|---|---|---|---|---|
| boxes.r | 0.151356 | 0.151971 | 1.0041 | 0.833 | not rejected |
| boxes.g | 0.143027 | 0.142444 | 0.9959 | 0.798 | not rejected |
| boxes.b | 0.120991 | 0.121321 | 1.0027 | 0.890 | not rejected |
| white.r | 0.323460 | 0.325291 | 1.0057 | 0.282 | not rejected |
| white.g | 0.334075 | 0.336106 | 1.0061 | 0.161 | not rejected |
| white.b | 0.281417 | 0.283344 | 1.0068 | 0.248 | not rejected |
| red.r | 0.492318 | 0.489889 | 0.9951 | 0.489 | not rejected |
| green.g | 0.542867 | 0.542187 | 0.9987 | 0.840 | not rejected |

Holm-rejected keys: H1 (V0) 8 of 8; H2 (V1) 0 of 8; H3 (V3) 0 of 8.

**H4: lag-1 of the residual over the white mask, 64 passes, 16 renders per variant.** Statistic: Pearson correlation of
horizontally adjacent luminance residuals (Rec.709), each residual = render minus its variant's ensemble mean, over the
`cbox_Material` eroded mask (deviation 6).

- V1: mean -0.000148, sd 0.004154 (n = 16)
- V3: mean +0.035382, sd 0.020887 (n = 16)
- Difference of means V3 − V1 = +0.035530
- One-sided permutation test V3 > V1 (`permutation_pvalue`, Monte Carlo, 100,000 resamples): p = 1e-5, which is the
  minimum attainable (`min_attainable_p` = 1e-5 ≤ alpha = 0.01).

**Exploratory (no claim; reported, not tested).**
- V2 at 256 passes, per-surface means against Cycles (descriptive: means and ratios only, no p-value, no Holm decision):

| key | Cycles mean | V2 mean | ratio |
|---|---|---|---|
| boxes.r | 0.151356 | 0.169719 | 1.1213 |
| boxes.g | 0.143027 | 0.159785 | 1.1172 |
| boxes.b | 0.120991 | 0.135022 | 1.1160 |
| white.r | 0.323460 | 0.334958 | 1.0355 |
| white.g | 0.334075 | 0.344690 | 1.0318 |
| white.b | 0.281417 | 0.289027 | 1.0270 |
| red.r | 0.492318 | 0.577463 | 1.1729 |
| green.g | 0.542867 | 0.612257 | 1.1278 |

- Lag-1 at 64 passes (the H4 statistic, n = 16 each): V0 mean -0.215784 (sd 0.017575); V2 mean +0.019874 (sd 0.028745).

**Deviations from the Method.**
1. **Render threads.** `exp_config.PAINTERLY_THREADS` = 8 per process (`"threads": 8` in every Painterly `.json`), with
   four processes at once on the 32-thread host. The Method names no thread count. The `exp_config.py` comment said
   that output identity across thread counts had been checked before the runs; no record of such a check exists, so
   the comment now says it was checked after the runs, for one render (V0-p64 seed 1 at 4 threads, identical; see
   the determinism checks). Other groups were not checked.
2. **Extension hash.** `analyse.py` ran without its optional zip path, so `results.json` has no
   `extension_zip_sha256`. The Method names the build (`aba8995` + `prototype.patch`), not a hash.
3. **Power guard placement.** The guard is evaluated inside `compare_ensembles`, after the p-values and before the Holm
   decision; the Method's wording puts it before the test. The outcome is the same (min attainable p = 1e-5 against
   1.25e-3 for all three variants).
4. **Emitter gain.** Painterly's `emission_gain` stays at its default 2.0 (`painterly.json`); the Method names no value.
5. **Pixel filter type.** Every Cycles render (reference, scene check, masks) set `pixel_filter_type = GAUSSIAN`. The
   Method says "filter width 1.5 (the default)", and Cycles' default type is BLACKMAN_HARRIS
   (`intern/cycles/blender/addon/properties.py`). The choice was made in `render_cycles.py` and was not recorded
   before this section. Its effect was measured on seeds 1-4: the same seeds rendered with BLACKMAN_HARRIS
   (`out/filter/blackman-harris`, `render_cycles.py --filter-type BLACKMAN_HARRIS`, otherwise identical), against the
   GAUSSIAN seeds 1-4 of `out/cycles`:

| key | GAUSSIAN mean (seeds 1-4) | BLACKMAN_HARRIS mean | ratio BH / GAUSSIAN | mean paired difference | difference / Cycles SE (16 seeds) |
|---|---|---|---|---|---|
| boxes.r | 0.151365 | 0.151366 | 1.000003 | +5.2e-7 | +0.10 |
| boxes.g | 0.143040 | 0.143031 | 0.999942 | -8.4e-6 | -1.37 |
| boxes.b | 0.121006 | 0.120998 | 0.999934 | -8.0e-6 | -1.44 |
| white.r | 0.323473 | 0.323481 | 1.000024 | +7.9e-6 | +1.08 |
| white.g | 0.334090 | 0.334097 | 1.000022 | +7.4e-6 | +1.01 |
| white.b | 0.281423 | 0.281430 | 1.000024 | +6.8e-6 | +1.08 |
| red.r | 0.492355 | 0.492341 | 0.999972 | -1.4e-5 | -0.66 |
| green.g | 0.542896 | 0.542886 | 0.999981 | -1.0e-5 | -0.82 |

   On seeds 1-4 the filter type moves every key's mean by at most 0.0058% (boxes.g). The smallest V1 deviation from
   Cycles in magnitude is 0.029% (white.b, ratio 1.0003), so the measured shift is smaller than the V1 deviations. The
   shift is up to 1.4 Cycles standard errors per key, and the 4-seed sample cannot test it. The effect on the full
   16-seed reference is not measured. H1-H3 were decided on the GAUSSIAN reference, as run. The mask renders also used
   GAUSSIAN (filter width 0.01); their effect is not measured.
6. **H4 mask.** The Hypothesis says "over the white back wall's mask". The label the Method's H4 statistic uses for the
   white wall, `cbox_Material`, covers three faces: the floor, the ceiling and the back wall (Masks). The test was run on
   that label, and the pre-registered test is unchanged. A back-wall-only mask was not computed, and none is reported.
7. **Duplicated and failed renders.** See Render history. Seven pairs were re-rendered and matched byte for byte. The
   other duplicated pairs were not re-rendered. The analysis uses only the committed `.npy` files.
8. **Analysis changes during this Results section.** The first analysis pass also ran `compare_ensembles` for V2 (an
   exploratory item). That comparison is removed from `results.json`; V2 is reported only as descriptive means and
   ratios. `render_cycles.py` gained `--filter-type` (default GAUSSIAN, the value of every run) and `exp_config.py`
   gained `CYCLES_FILTER_TYPE`. `results.json` gained the filter check and the H4 mask planes.
9. **Cycles settings the Method does not name.** `use_adaptive_sampling` is off (Cycles' default is on, so every pixel
   gets exactly 512 samples), `use_animated_seed` is off, and denoising is off (named in the Method).
10. **Missing logs.** The scene-check renders of the original file and the mask renders have no lines in `out/logs`.
    Their `.json` files record the settings.

## Conclusion

H1 supported. V0 differs from Cycles on 8 of 8 keys, each Holm-rejected with p = 1e-5 (the test's floor). The boxes are
at 0.00005-0.00006 of Cycles, the white walls at 1.75-1.93, red.r at 0.67 and green.g at 0.41.

H2 supported under the pre-registered rule (no key of V1 is Holm-rejected). The largest ratio deviation is boxes.b
(1.0022). The smallest uncorrected p is 0.00883 (boxes.g), above the first Holm threshold 1.25e-3. This rule does not
establish equality; it states that the differences are not distinguished at n = 16.

H3 supported under the pre-registered rule (no key of V3 is Holm-rejected). V3's ratios lie in 0.9951-1.0068, and the
smallest uncorrected p is 0.161 (white.g). The same caveat applies: the differences are not distinguished at n = 16.

H4 supported. The lag-1 residual of V3 (+0.035382, sd 0.020887) exceeds V1 (-0.000148, sd 0.004154), a difference of
+0.035530, with one-sided p = 1e-5 at alpha = 0.01. The statistic is over the `cbox_Material` mask (the floor, ceiling
and back wall), not the back wall alone (deviation 6).

The results concern one scene (the Cornell box with a white emitter, rebuilt from the original file, not the original
file's Blackbody light), one camera, the `camera` spiral frame and the `row` chain, with 16 seeds per group. The
reference used the GAUSSIAN pixel filter (deviation 5). Its measured effect on seeds 1-4 is smaller than the V1
deviations, but the H1-H3 decisions were not re-run on a BLACKMAN_HARRIS reference.

Exploratory (no claim; reported, not tested): V2's per-surface means are 1.03-1.17 times Cycles (table above), and the
lag-1 at 64 passes is -0.216 for V0 and +0.020 for V2.
