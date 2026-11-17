# Experiments

Experiments are numbered and dated in the order they run. Each lives in `experiments/NNN-YYYY-MM-DD-slug/`.
The rules are in `CLAUDE.md`, section "Experiments".

## Index

| # | Date | Slug | Question | Status | Conclusion |
|---|------|------|----------|--------|------------|
| 001 | 2026-10-08 | oracle-reproduction | Does the compiled oracle reproduce the reference, and what doesn't matter? | final | Oracle reproduces the reference (means 18/18, texture ρ≈0.99); reference is effectively converged; loop order matters; per-thread restarts change texture slightly |
| 002 | 2026-10-08 | ingredient-ablation | Which smallpaint ingredients are necessary for the look? | final | All necessary: ghosts+unnormalized bounce light the back wall (144 vs 13/5.5); lockstep u1=u2 is the texture (amplitude 5.74→0.02); alpha nonlinear stylization knob; emitter continuation consumes 11 of 16 draws (stopping: +73% amplitude); lights-only ghosting is a distinct Blender look (back wall +33%, realization lost) → parity on realization-free keys |
| 003 | 2026-10-08 | lane-length | How long must a chain be? (artist-mode lane length) | final | row ≡ image (0/46 keys) → `chain=row` default; fidelity rises with L (0.13…0.57 at L=1…128 vs 0.59) but no lane matches row; lanes are a stroke-shape knob (anisotropy, seam columns) |
| 004 | 2026-10-08 | resolution-dependence | Is the texture pixel-locked (lag-1 across 200/400/800 px, downsampling, jitter units)? | final | H1/H1d refuted, H2 supported (jitter units matter), but fixed-pixel filters cannot separate pixel- from image-locking; region-mean trend is an erosion artefact; question answered by 006 |
| 005 | 2026-10-08 | native-coexistence | Do the native `_painterly` module and Blender 5.2.2's own Cycles coexist in one `blender -b` process, with no foreign bindings? | final | Linux: coexists (H1, H2 supported); H3 refuted as registered by 4 allocator bindings to Blender's process-wide TBB malloc proxy, shared coherently with libc; G1 not triggered on Linux; later CI runs (2026-10-10): coexists on Linux, macOS and Windows (20/20 each, Linux trace 0 violations under the coherence rule), G1 not triggered on any OS |
| 006 | 2026-10-09 | jitter-units | Which jitter unit (image-plane or pixel) makes the look independent of resolution, measured with scale-equivariant metrics? | final | Image-plane jitter: 400 ≡ 800 px on all 18 texture keys (both chains, also with zero jitter); pixel jitter changes 9 of 18; every H1/H4 rejection involves 200 px; H3 Δ 0.051 vs 0.158 confirms SPEC §7 (jitter = 1/1400 of the fitted side); the jitter footprint softens strokes (zero jitter: structure +34%) without locking them |
| 007 | 2026-10-15 | noise-locking | Is the seed-dependent texture pixel-locked, and how much does the low-pass look depend on resolution? | draft | pre-registered; analysis pending |
| 008 | 2026-10-15 | jitter-dose-response | How does the texture respond to the jitter dose f (knob range and scale for M7)? | draft | pre-registered; analysis pending |
| 009 | 2026-10-15 | scale-limits | Does image-locking hold above 800 px, and is the 200 px departure undersampling or a chain effect? | draft | pre-registered; analysis pending |
| 010 | 2026-10-22 | cpu-throughput | How many paths per second does the native core do, how does that depend on the scene size, and how long is a 1920×1080 × 1024-pass render? | final | H1 supported on a loaded machine (row throughput ×1.76 at 2 threads, ×1.69 at 4); scaling under heavier load not established (×1.14 in the audit's rerun); `image` does not grow; triangles in place of the analytic planes cost 42%, 81,920 more triangles 12%; 1920×1080 × 1024 passes ≈ 24 min at 4 threads, 42 min through the triangle path |
| 011 | 2026-10-23 | svm-probe | Do Cycles' stack-only SVM nodes run verbatim and give exactly the derived values through the generated svm_eval_nodes()? Part 2 (T6.5): does the verbatim SVMCompiler compile graphs into byte code that evaluates exactly (gate G2-svm)? | final | H1-H6 supported; gate G2-svm passed on `c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0`: the vendored route stands (Opus's G2 ruling); part 2 run on 2026-10-24; M5 is not T6.5's card time (52.8 min from the sprint's metrics); M6's closure not measured |
| 012 | 2026-11-03 | golden | Does the golden scene (Texture Coordinate Generated to Emission, Cycles 1 spp at the smallest filter width) meet the pre-registered rule `max \|P − C\| ≤ 2^-30`, a band measured from Cycles' own float32 spread? | supported | Band measured: 2^-30 (8881 of 12288 values with a spread; 10 levers); the Painterly render meets it at 0.875 band units (max \|P − C\| 8.149072527885437e-10) |
| 013 | 2026-11-03 | colour | Do Blender's bundled PyOpenColorIO, Blender's colour configuration and `Image.pixels` give the image export the colour-space classes and pixel semantics that the Cycles model needs (H1-H4, card T6.8)? | refuted (H3, H4) | Opus review: H1, H2 supported; H3, H4 refuted (Blender's float EXR round trip changes 13 of 24 channels' bits). The image export reads `Image.pixels` in memory and rests on H1, H2, H3(a) and H4(b)-(e) |
| 014 | 2026-11-03 | units | Do the light and emission units of Painterly's scene_linear output (255 / emission_gain on emitters and the world; point-light power against Cycles' P/(4π²r²)) match Cycles? | exploratory | Opus review: exploratory, not pre-registered (the frozen text was committed with the results). Emitters seen directly and the world: Cycles = 127.5 × Painterly scene_linear (= 255 / emission_gain), exact. One-bounce diffuse: 90-97 (R, G), 68 (B). Ghost point lights ignore radius and distance; ghost-off point lights are never hit |
| 015 | 2026-11-04 | cycles-bounce | Is a full-sphere painterly bounce with a shared per-pass shift (and a fixed per-pixel stride) Cycles-consistent on an open Cornell box, and does it keep stroke structure (H1-H4, V1X-BOUNCE)? | supported (H1-H4); Opus review | Opus review (2026-11-04): pre-registration evidenced (99553f2 precedes every render). Accepted with three caveats: the reference used GAUSSIAN, measured ≤ 1.4 Cycles SE per key on seeds 1-4; the H2/H3 decisions hold at 2-4 px erosion but not at 0 px, which is the filter's edge blur, and 3 px was pre-registered; H4's mask is the three cbox_Material faces. V3 keeps structure, but weakly: lag-1 +0.035 against V0's −0.216 in magnitude, so the stroke look is much weaker than smallpaint's. V2's bias is reported only. A likely cause: its K at depth d depends on earlier pixels' path lengths, which depend on the shared shifts; V3's fixed stride removes that. Decision: V3 is the design for the bounce option's card. | V0 biased on 8/8 keys (boxes 0.00005×, white 1.75-1.93×); V1 and V3 not distinguished from Cycles on any key (V3 ratios 0.995-1.007); V3 lag-1 0.035 vs V1 -0.0001 (p = 1e-5); V2 reported only (exploratory, 1.03-1.17×); reference rendered with GAUSSIAN, not the default filter (deviation 5) |
| 016 | 2026-11-04 | svm-flags | Does compiler math (Cycles' `-ffp-contract=on -freciprocal-math`, the AVX2 kernel's FMA) explain the vendored SVM's differences from Blender's Cycles on Noise, Magic, Wave and Voronoi (H1-H4, EXP-016)? | H1-H3 supported, H4 refuted | Run 2026-11-05 on the merge of V1X-N13/N14 (35288f8). Constant input: the kernels differ on Noise only (9.44 band units); P1 = C_sse42 and P2 = C_avx2 bit for bit on all five node scenes; today's P0 = C_sse42 too. Decision: golden references switch to the SSE4.2 kernel; no SVM translation unit. Generated-driven Magic (26.06), Wave (4.125, 2.125) and Noise (2.0-12.1 vs C_sse42) still miss the band in every combination: an input (Generated) difference, exploratory |
| 017 | 2026-11-05 | generated-coords | Why do Generated texture coordinates differ between Painterly and Cycles (raster position, ray construction, instance against applied transform, Embree build; H1-H5, EXP-017)? | H1, H3 supported; H2, H4 refuted; joint claim supported with a post-hoc factor | Two causes: Cycles' 1-sample position is off the pixel centre by the filter table (up to 0.753 band units of Generated; `override_pixel_jitter_sample` (-0.5, -0.5) removes it), and Painterly intersects an Embree instance with a plain query where Cycles intersects world-space vertices with a filter in the arguments (1236-1783 values, up to 0.251 band units; the filter decides the shared-edge triangle, not pre-registered). Ray construction, Embree build and quality change no hit. Emulation reproduces both engines bit for bit. Separate: Painterly's P is not Cycles' `triangle_point_from_uv` (1.004 band units on Object). Proposed card V1X-GEOM-PARITY in the Conclusion |
| 018 | 2026-11-16 | centred-references | Do centred Cycles references (the pixel centre, as Painterly samples) bring the Generated-driven scenes within the band, and what band do they then use? | final | Band stays 2^-30 on centred references; B9 texcoord_generated 0.875→0.25 band; within: gen, gen_baked, voronoi, voronoi_distance_scaled, magic_baked, noise_baked; outside: noise 1.63, magic 11.6, Wave 1.06–3, HSV 1.9, HSL 1.5. D1 not met (N5 filter BOX changes 0 centred values): no switch under the rule as written; Opus ruling needed |
| 019 | 2026-11-17 | centred-references-baked | With Painterly's baked geometry (670df8f), do centred Cycles references bring the Generated-driven scenes within the band, and does the corrected rule (N5 excluded from centred condition (b)) say to switch the golden references? | final | D1 holds: switch to centred sampling, band stays 2^-30 (no re-banding). On baked geometry 9 of 15 scenes are bit-identical to the centred reference; noise and magic close; HSV and HSL fall to 0.25/0.125 (H7 refuted); golden gaps: the four Wave scenes at 1.06-1.13 band |
| 020 | 2026-11-17 | ghost-lights-vs-cycles | How far are Painterly's ghost point and spot lights from Cycles' (SPEC §5, §6), and is a spot that lights nothing a bug or the SPEC's rule? | exploratory (H1-H7) | Point lights (units `blender`) are 18-3162x Cycles on the smallpaint bounce (6-900x cycles bounce), scaling as 1/r² (H1, H2 supported): the ghost quadratic's |d| != 1 intercepts 0.5-0.97 of rays against the true sphere's 0.03-0.5 %. With ghosts off the cycles bounce matches Cycles within 5 % on points (H6). Spot code follows SPEC §5 (falloff at normalize(P-c)); the SPEC rule darkens the square (H3, H4b), the receiver-direction counterfactual is 6-8x too large. Exact-sphere spots are 0.14-0.23 of Cycles (H7 refuted, open); brief's 254 and 13 not reproduced |
| 021 | 2026-11-17 | small-emitter-through-specular | Why does a small emitter seen through a specular lobe (mirror, glass) differ between Painterly (bounce = cycles) and Cycles? | exploratory | Pixel footprint: Painterly's default jitter (1/1400) point-samples pixel centres, Cycles' Gaussian 1.5 averages; P/C 0.73-1.83 on sub-pixel features, with jitter 0.5/N and Cycles BOX 1.0 every lobe agrees (0.984-1.016, none rejected, analytic mirror within 1.3%). Emission Sampling, plate orientation, shading normal and glass refraction are not causes; no engine defect, no fix card |
| 024 | 2026-11-17 | original-restart-semantics | Does the original render restart K per OpenMP thread each pass, and which thread count T reproduces its top-strip and left-column excess (EXP-024)? | final | Yes for the top strip: omp-restart:8 (flattest top/interior of T=1..16, 5/5 seeds) removes the 4096-pass band 0-4 excess (9.39 to 1.39) and the frozen column 0 reads 66; the left excess falls 1.71 to 1.29; the interior gets worse (1.54 vs 1.35); noise floor b 4.81 vs 6.78; no byte-identical match |
| 025 | 2026-11-17 | original-dynamic-schedule | Does an OpenMP schedule(dynamic) emulation (per-pass K = 0 restarts, rows to the first free thread) reproduce the original's interior and top strip (EXP-025)? | final | No: at 4096 passes (omp-dynamic:8, vertices cost) the interior floor b is 5.08 against the image chain's 1.47 and the top b is 26.3 against omp-restart:8's 17.2; the a values match (about 8000); the cost model 'vertices' beats 'k' at every T |
| 026 | 2026-11-17 | original-timing-noise | Do timing-noise row costs in the omp-dynamic emulation (rows to random threads after the first T, per pass) reproduce the original's interior and top strip, per the rule fixed in the README (EXP-026)? | final | Yes under the stopping rule: at 4096 passes (omp-dynamic:8, cost k, noise E=4) the interior floor b is 1.23 (image chain 1.47) and the top b is 10.4 (omp-restart:8 17.2); E is a free parameter at the grid edge, one seed |
| 027 | 2026-11-17 | timing-noise-robustness | Is the timing-noise model of 026 robust across seeds 0, 1, 2 and noise scales (grid E in 4, 8, 16, 64, uniform; E* by mean S at 1024 passes; floors at 4096 passes)? | final | Adopted with E* = 4 (omp-dynamic:8, cost k): interior b 1.193-1.236 (image 1.471), top b 10.18-10.40 (omp-restart:8 17.22) on every seed; H1 (optimum not at 4) refuted, H2 supported; E = 4 wins by 0.38 over E = 8 on mean S; E = 4 is an interior optimum over the wider range (E = 1 scored 31.7 in 026) |

## How to run

Experiments use their own oracle, built into `.cache/oracle-build`. `make clean` does not touch that directory, so the
renders in `.cache/renders` stay valid.
- The render cache is keyed by that binary's sha256. Rebuilding it orphans every cached render.
- Since 2026-10-09 the experiments run on the pre-T3.4 binary (sha256 `066bb5d4…828a`). The oracle source changed after
  that (T3.4, TQ.1) without changing default renders, so **do not run `make oracle`** unless an experiment's
  pre-registration needs a newer oracle feature and accepts re-rendering.
- On a fresh checkout with no `.cache/oracle-build`, build it once:

```
make oracle
```

An experiment declares its renders in `experiments/NNN-…/jobs.py` as `JOBS: list[Job]`, where `Job` comes from
`painterly_analysis.experiment`. For example, eight pairs of renders:

```python
from painterly_analysis.experiment import ensemble_jobs

JOBS = ensemble_jobs("positive", 8, chain="image", size=400, passes=64)
```

Renders are cached in `.cache/renders/<key>/` (or `$PAINTERLY_CACHE/renders/`), so a run can stop and resume. Run the
command below, and repeat it until its exit code is 0. Exit code 3 means jobs remain, and it is not an error.

```
PAINTERLY_BUILD_DIR=.cache/oracle-build python -m painterly_analysis.experiment run experiments/NNN-…/jobs.py --budget 540
```

Run it from the repository root with the project environment active (`make env`), or with `.venv/bin/python` in place of
`python`. `PAINTERLY_BUILD_DIR=.cache/oracle-build` makes the run use the experiment oracle. The budget is in seconds. No
new job starts after it has elapsed, so one command stays near nine minutes. The command prints `completed=… remaining=…`.

Cache keys include the oracle binary's sha256 (`job_key` in `analysis/painterly_analysis/experiment.py`). A deterministic
rebuild of the same source gives the same keys, which was verified when an M2 `make clean` interrupted the 002–004
renders.

## Layout rules

Each experiment directory has a `README.md` with exactly these sections: `## Background`, `## Hypothesis`,
`## Method`, `## Results`, `## Conclusion`. Scripts, `results.json` and PNG previews of at most 1 MB sit beside it.
Large outputs go to `out/`, which git ignores. Every experiment is listed in the index above.
