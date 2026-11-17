# Experiment 021: why does a small emitter seen through a specular lobe differ between Painterly (bounce = cycles) and Cycles? (EXP-021)

Status: exploratory, results recorded (2026-11-17). The explanation was found in unrecorded probe renders (96 and 192 px, 6 seeds)
before the recorded runs; the hypotheses below were written with that knowledge. The recorded runs' variant sets
(`jobs.py`) were fixed before they ran, and every number below is from them (`results.json`). Paths without a prefix are this
repository's; `cycles/` is Blender v5.2.2's `intern/cycles` (`.cache/vendor/blender-v5.2.2/intern/cycles`).

## Background

Task causticsgap (branch ec88a0a, Filter Glossy + transmission + Cycles-sampled glossy, `bounce = cycles`) measured that a small
emissive plate seen through a specular lobe renders differently in Painterly and Cycles. A Principled or Glossy metal sphere
(r 0.1 to 0.5) reflecting the plate gave Painterly/Cycles 0.902-0.906 (plate only, no floor: 0.9023; with an emissive floor
instead: 0.945-0.972). A glass sphere refracting the plate gave 1.50-1.59, unchanged when the plate was flipped. Glass with a
large emissive floor gave 1.001 and a rough glossy (r 0.5) with the plate 1.0009. Flat against smooth shading of the sphere moved Cycles by about 23% (0.3483 to
0.2694) and Painterly by about 5% (0.3137 to 0.2983). The bounce budget, Filter Glossy, the caustics toggles and Cycles' own pixel filter
(under 1%) were ruled out. Painterly finds emitters only by BSDF sampling. Cycles uses light sampling with MIS for mesh lights.

Candidates: (1) the evaluation of an emitter hit by a BSDF-sampled ray (strength, two-sidedness, the material's Emission Sampling,
MIS weights); (2) the shading normal of the specular closure on a smooth triangle mesh; (3) refraction through a smooth sphere
(N interpolation, IOR on entry and exit, TIR); (4) anything else.

A fact that none of the causticsgap probes varied is Painterly's own pixel footprint. SPEC §7: the `jitter` knob defaults to
1/1400 of the fitted image side (`src/painterly/scene/integrator.cpp:103`), the camera adds a uniform offset in
`[-jitter*F, +jitter*F]` pixels to the primary ray (`src/painterly/kernel/camera/camera.h:161-162`, `scene/camera.cpp:115`), so at 200 px
the footprint is +-0.14 px: Painterly nearly point-samples the pixel centre. Cycles' default filter is Gaussian-like with
width 1.5 px (the tests set GAUSSIAN 1.5; `cycles/scene/film.cpp:26-52`), and its BOX filter of width 1.0 integrates the pixel
area. A reflection or refraction of a small plate is a feature a few pixels wide, so a lattice of centre samples and a pixel
integral can disagree on its total flux by tens of percent, in either direction, depending on where the feature falls on the lattice.

## Hypothesis

All hypotheses are about the ratio P/C of ensemble means of the whole-image mean, with the plate outside the frame.

- **H1 (pixel footprint).** With Painterly's `jitter` = 0.5/N (a uniform one-pixel footprint) and Cycles' BOX filter of width 1.0, P/C is
  1 within 2% on every lobe, radius, shading and plate position, with no key rejected. With the defaults (jitter 1/1400, Gaussian 1.5),
  P/C departs from 1 by tens of percent, with a sign and size that change with the plate position and the radius. Derived from the
  lattice argument in Background.
- **H2 (dose).** The departure falls to the noise floor once Painterly's half-width reaches 0.5 px (jitter = 0.5/N), and it does not
  depend on whether the jitter is 0 or 1/1400.
- **H3 (the emitter's evaluation is not the cause).** Cycles' Emission Sampling NONE gives the same image as AUTO on specular lobes
  (a delta lobe is never light-sampled, so the MIS weight of the BSDF sample is 1), and plate orientation does not change
  either engine's value.
- **H4 (shading normal and refraction are not the cause).** With H1's footprint, flat and smooth spheres agree between the engines,
  and glass agrees on r 0.1, 0.25 and 0.5, with N interpolation (64 and 256 segments) and flat. A perfect analytic mirror
  sphere is the unbiased reference for the Glossy BSDF: both engines should be within the tessellation error of it.

## Method

Scene (`probe.py`): an orthographic camera 8 units above a sphere on the z axis (frame 1.0 unit wide, 200 px, so one pixel is 0.005),
a square emissive plate (Emission, strength 20) at z = 3, face-down, outside the frame, black world, no floor unless stated. The sphere is a
bmesh UV sphere of 64 x 32 segments, smooth-shaded, with Principled (Metallic 1, Roughness 0), Glossy BSDF (GGX, roughness 0, colour
0.8), Glass BSDF (GGX, roughness 0, IOR 1.45), or Principled metal at roughness 0.5 (`rough`). Cycles' Light Paths: Max Bounces 7, Clamp 0,
`blur_glossy` 0, caustics on. Painterly: `bounce = cycles`, `max_depth` 8 (SPEC §6), `units = blender`, chain row, camera spiral
frame. Cycles: 1024 samples (256 in the main run), Gaussian 1.5 or BOX 1.0, no adaptive sampling, no denoising. Painterly: 512
passes (128 in the main run). Ensembles of 12 seeds on each side. The statistic is the whole-image mean of each render, since the flux
is what the filter conserves. The decision is `ensemble.decide` (alpha 0.01, Holm over a group's variants, Painterly's seeds against
Cycles' mean; the smallest attainable p is 0.00049 at n = 12), as the existing slow tests. Group-wise runs:

- `lobes_default`, `lobes_box`: 4 lobes x r {0.1, 0.25, 0.5}, plate 0.5 at (1, 0, 3); 512 passes, 1024 samples ("lobes" run).
- `shading_*`: Glossy r 0.25 smooth and flat; `dose`: Glossy r 0.25, Painterly jitter {0, 1/1400, 0.125/N, 0.25/N, 0.5/N, 1/N} against
  Cycles BOX 1.0; `emitter`: Emission Sampling {AUTO, NONE} x plate {down, up}; `emitter_size`: plate 0.1, 0.5, 1.0; `emitter_floor`: an emissive
  floor with Glossy and Glass (all "main" run, 128 passes, 256 samples, box footprint except the first two).
- `glass_followup`: glass r 0.1, 0.25, 0.5, 256 segments, flat, Max Bounces 2, emissive floor, plate facing away, Emission Sampling NONE, box footprint.
- `scan_*`: Glossy and Glass r 0.15, plate 0.3 at x in {0.8, 1.0, 1.2, 1.5}, default against box footprint.
- `check`: a diffuse sphere with the plate beside it, 16 passes and samples, Emission Sampling AUTO against NONE in Cycles: is the setting effective?
- The analytic mirror (`analytic.py`): a perfect sphere, 8 x 8 sub-samples per pixel, the Glossy colour 0.8.

Reproduce: `python probe.py install`, then for each file `EXP021_RES=200 [EXP021_PASSES=512 EXP021_SAMPLES=1024] python probe.py
variants_<run>.json <run>`, then `PYTHONPATH=analysis python analyze.py` (Blender 5.2.2, extension built by `make.sh extension`). Renders go to `out/`.
About 2.5 minutes for main, glass and scan and 6.7 minutes for lobes, with no limits on the threads.

## Results

**H1 (supported).** With the default footprint, 8 of 12 lobe variants are rejected and P/C runs from 0.846 to 1.073; with the box footprint none of 12
is rejected and P/C is 0.996 to 1.006 (`results.json`, groups `lobes_default`, `lobes_box`).

| lobe, r | default P/C | box P/C |
|---|---|---|
| Principled metal and Glossy, 0.1 | 1.0731 (rejected) | 0.9974 |
| Principled metal and Glossy, 0.25 | 0.8695 (rejected) | 0.9990 |
| Principled metal and Glossy, 0.5 | 0.9462 (rejected) | 1.0002 |
| Glass, 0.1 / 0.25 / 0.5 | 0.8461 (rej.) / 0.9665 (rej.) / 0.9843 | 0.9982 / 1.0026 / 1.0023 |
| rough (0.5), 0.1 / 0.25 / 0.5 | 1.0063 / 0.9959 / 1.0013 | 1.0065 / 0.9959 / 1.0012 |

Position scan (r 0.15, plate 0.3, eight cases each): the default footprint's P/C is 1.555, 1.646, 1.827, 1.059 (Glossy at x 0.8 to 1.5) and
0.729, 0.977, 1.091, 1.025 (Glass), 6 of 8 rejected; the box footprint's is 0.984 to 1.015, none rejected. The causticsgap figures
(0.90 metal, 1.50-1.59 glass) lie inside the default footprint's range for a plate of this size.

**H2 (supported).** Dose (Glossy r 0.25, Cycles BOX 1.0): jitter 0, 0.125/N, 1/1400 all give 0.8589 (identical to four digits: 1/1400 is
below the lattice's resolution here), 0.25/N gives 0.8664, 0.5/N gives 0.9980 and 1.0/N gives 0.9984. The first four are rejected, the last two are not.

**H3 (supported).** Cycles with Emission Sampling NONE gives the same mean image as AUTO to the bit on specular lobes (max difference 0.0, plate down and
up; Glass r 0.25 mean 0.0052025 both). The setting is effective: on a diffuse sphere, per-pixel noise over seeds goes from 0.0140 (AUTO)
to 0.0601 (NONE) at equal means (0.04780 and 0.04773). Plate facing toward or away from the sphere changes neither engine
(`emitter`: P/C 0.998 in all four; both sides are two-sided emitters when hit by a BSDF ray). Plate size 0.1, 0.5, 1.0: P/C 1.016, 0.998, 1.001 (box footprint, none rejected). An emissive floor
with Glossy and Glass r 0.25: P/C 1.0000 and 1.0002.

**H4 (supported).** With the box footprint, smooth and flat Glossy r 0.25: P/C 0.998 and 1.003 (not rejected); the shading sensitivity itself is the same in both
engines (smooth to flat +12.9% in Painterly, +12.4% in Cycles with the box footprint; with the default footprint +36.7% in Painterly, +13.9% in Cycles). The glass follow-up (512 passes): r 0.1, 0.25, 0.5: P/C
0.998, 1.003, 1.002; 256 segments 1.002; flat 0.997; Max Bounces 2 (max_depth 3) 0.997; floor 1.0001; none of 9 rejected. (At 128 passes
the box-footprint glass ratios were 1.016-1.040, Painterly noise: the follow-up needs the 512.) Against the analytic mirror (Glossy), the box footprint gives P 0.964, 1.008, 1.013 and C 0.966, 1.009, 1.013 of it at r 0.1, 0.25, 0.5 (the
common 3.4% at r 0.1 is the UV sphere's tessellation, shared by both engines); the default footprint gives P 1.050, 0.866, 0.953 and C 0.978, 0.996, 1.007.

## Conclusion

The cause is the pixel footprint, not the emitter's or the lobe's evaluation. Painterly's default `jitter` (1/1400 of the fitted side, +-0.14 px at 200 px)
almost point-samples pixel centres; Cycles averages over a 1.5 px Gaussian. For a feature a few pixels wide (the image of a small
emitter in a mirror or through a glass sphere), the total over the lattice differs from the area integral by -27% to +83% in these scenes, with
the sign set by where the feature falls on the lattice. This explains the radius, plate and shading dependence and why large-plate scenes and emissive floors
agree (1.000). Cycles' Emission Sampling and the plate's orientation do nothing on specular lobes in either engine (H3). With Painterly's
jitter = 0.5/N and Cycles' BOX filter of width 1.0, every lobe, radius, shading, plate size and position agrees (ratios 0.984 to 1.016 over every box-footprint variant of the lobes, shading, emitter, glass and scan groups, none
rejected), and the Glossy results match an analytic mirror to 1.3%. The mesh normal (smooth against flat) and the glass refraction
are not defective. No engine defect was found, so no fix card (`docs/tasks/V1X/SPECULAR-small-emitter-fix.md`) is written.

What follows for the tests: a Painterly-against-Cycles comparison of a sub-pixel specular feature must give both engines the same footprint
(Painterly `jitter` = 0.5/N, Cycles BOX 1.0), or it measures lattice aliasing. The Filter Glossy card's configuration C (a
2 x 2 plate, 200 px) is not such a feature, and its keys need no change. The stroke-softness role of `jitter` (SPEC §7) is unchanged. Open for Opus: whether SPEC §7 or the
Cycles-consistency note of §6 should say that `bounce = cycles` against Cycles is only an area-integral match at jitter = 0.5/N, which is a documentation decision. Limits: one scene family (orthographic, top-down,
one sphere), 12 seeds, one resolution (200 px; the exploratory 96 and 192 px probes show the same sign of effect and are not recorded); the analytic reference covers the Glossy mirror only.
