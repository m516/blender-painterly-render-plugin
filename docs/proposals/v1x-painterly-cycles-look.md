# The painterly look in `bounce = cycles` (for Micah)

Status: proposal, not applied. No engine change is committed. SPEC §4 is untouched (Opus applies any change).
Contact sheet: `test-builds/look-6a1a221/look_contact_sheet.png` (seed 1; rows: materials, suzanne, reference,
textures, Cornell box; columns: smallpaint, current cycles, GEO, DRIFT, ROT, Cycles).

## What broke, and since when

Nothing broke. `bounce = cycles` has had no strokes since the commit that added it, `3b68e29` (V1X-BOUNCE,
2026-11-05). It draws `u = frac(vdc(k) + a)` with a per-pass shift `a` and a fixed stride
`k = K0 + col*max_depth + depth + 1`. The glossy lobes took the same draw in `1692160`. There is no regression to
bisect.

Experiment 015 (`experiments/015-2026-11-04-cycles-bounce/`) already shows it: its V3 preview has horizontal
streaks. 015 chose V3 because it is unbiased, and read the row lag-1 autocorrelation of V3 as "stroke structure".
Experiment 022 shows that reading was wrong: for smallpaint that number is negative on 3 of 4 scenes (-0.18)
and its structure is not horizontal; for V3 it is positive and 91-99% horizontal.

## The look metric (experiment 022)

Residual of each render against its own local scale, then a fingerprint of 8 numbers (row autocorrelation,
row-vs-column anisotropy `aniso`, coherence, orientation, horizontal fraction, stroke length, elongation,
edge alignment). A draw is "stroke-like" if the mean of every statistic lies in smallpaint's interval on the
same scene (alpha 0.01/8 each). It is "row-locked" if `aniso` exceeds smallpaint's and Cycles' upper bounds.
No number is hand-picked. Self-check: smallpaint split 6 vs 6 is stroke-like and not row-locked on 4 of 4 scenes.
Limit: it sees seed-to-seed residual only. Smallpaint's strokes are mostly in the mean image, which it cannot see.

Current cycles mode: row-locked on 4 of 4 scenes (`aniso` 3.3-6.9, smallpaint -0.2-3.0, grain 0), and on 015's Cornell.

## Why strokes and Cycles-consistency pull apart (experiment 022, 28 Cornell variants)

- Streaks come from the fixed stride. 20 = 4 x 5, so the low bits of `k` are constant along a row. Stride 16 or 32
  is worse (`aniso` 5.3, 7.1); odd stride 19 or 21 gives pure grain (`aniso` -0.13) and is unbiased (0/8 keys rejected).
- Smallpaint strokes need three things together: variable stride (K advances by the draws the path used),
  no shift, and u1 = u2 (bounce directions on one spiral curve). Remove any one and you get grain or streaks.
- But each of those three is a bias. No shift ties the draws of different depths (ratio to Cycles 0.84-1.50 even with a
  fixed stride); u1 = u2 makes the pass average a line integral along one curve; variable stride with shifts makes K
  depend on the shifts (1.002-1.188, 2 of 8 keys rejected). Smallpaint itself is 0.00-1.93.

## Candidates (all behind an environment switch, default off; none is a recommendation to merge)

Bias = 015's 8 Cornell keys vs Cycles, n = m = 8, Holm 0.01 (power floor 1.6e-4 below the first threshold 1.25e-3).
Cornell, 64 passes, 8 seeds. "Inside" = statistics inside smallpaint's interval, of 8. I re-read the numbers in
`diagnosis.json`, the judge files and the test logs; they match what the workers reported.

| draw | inside | row-locked | bias: rejected / ratio | verdict |
|---|---|---|---|---|
| smallpaint (S0) | 8 | no | 8/8, 0.00-1.93 | strokes, biased |
| current cycles (C0) | 2 | yes, `aniso` 1.49 | 0/8, 0.97-1.01 | streaks, unbiased |
| odd stride 19/21 (022) | 3 | no | 0/8, 0.98-1.03 | grain, unbiased |
| GEO: tile-coupled index (`1e384f4`) | 1-2 | some | 0/8, 0.98-1.09 | not stroke-like |
| DRIFT: pilot-path stride (`73bac1b`) | 3 | no | 0/8, 0.96-1.01 | grain, unbiased |
| ROT: rotated spiral (`7ebe48a`) | 2 | no | 4/8, 1.015-1.253 | biased, not stroke-like |

- **GEO** (hash a tile key at the first hit, share or step the draw index in the tile). Unbiased by construction
  (the index never depends on a shift). Neighbours become positively correlated: `rho_row` +0.19 to +0.73 where
  smallpaint is -0.135; strokes 10-14 px against 3.5; `edge_align` +0.2-0.5 against -0.8. Axis-aligned tiles lock rows or
  columns; 45 degree tiles still read as row-locked on the showcase (materials 0.71 vs bound 0.355; suzanne 0.036 vs 0.012).
  Parity: oracle 52 passed; cycles bounce, glossy, shaped tests ran with the switch unset, so they cover the default only.
- **DRIFT** (unshifted smallpaint pilot path supplies `k`; shifts kept). Unbiased: the pilot never reads this pass's shifts.
  Showcase 256 passes: suzanne 4/8 inside, materials 2/8, not row-locked on either. The image is Cycles-like grain.
  Costs a second path per pixel (Cornell about 37 s per seed). Its bounce, glossy, shaped tests passed with the switch ON.
  Honest caveat: the shift is what removes the strokes, so a fixed per-pixel curve (the strokes) cannot coexist with an
  exact per-pass shift.
- **ROT** (smallpaint's draw turned by a per-pass random rotation). Fails Cycles-consistency: the committed test
  `test_cycles_bounce.py` FAILED with the switch on (984 s; boxes.r/g/b, red.r, green.g rejected at p = 1.55e-4).
  Strokes: 7 of 8 statistics outside on suzanne, 6 materials, 8 reference. Streaks are gone, nothing replaces them.
  Glossy and shaped "passed" only because those draws are untouched (vacuous).
- Parity everywhere: smallpaint mode untouched; `tests/core/test_oracle_parity.py` 52 passed on each branch.

## Recommendation

Do not chase strokes in `bounce = cycles`: three independent attempts to get stroke structure with an unbiased
per-pixel draw gave grain, streaks, or bias, and the diagnosis says why (strokes are a fixed per-pixel pattern, which is
bias). Instead fix the streaks with the cheap, already-measured cure (an odd stride, e.g. `max_depth | 1`), keep
the draw unbiased, and let `bounce = smallpaint` remain the painterly look.

Not yet verified for that cure: only Cornell, 8 seeds, 64 passes, no showcase scenes, no glossy lobes, and the full
slow tests have not been run with it. That check comes before any default changes.

## What you need to decide

1. Is "Cycles-consistent and stroke-like" a requirement, or is "Cycles-consistent and free of artefacts" enough for
   `bounce = cycles`? If strokes are required, they need a deliberately biased draw (for example a strength knob that
   blends in smallpaint's draw); no unbiased one exists in these experiments.
2. If grain-only is acceptable: may the odd-stride draw replace the current one as the default in `bounce = cycles`?
   It changes SPEC §4 "The cycles-mode draw for every lobe" (the stride formula) and the bit-identical expectations of any
   test that pins the current draw; Opus applies the SPEC change, I do not edit it.
3. Whether to keep the look metric (022 `judge.py`) as a regression test for "no row-locking", using the statistical
   criteria of `ensemble.py`.
4. Whether to retire the three prototypes. They are scratch (`1e384f4`, `73bac1b`, `7ebe48a`) and should not merge.

## Limits

64-256 passes, 8-12 seeds; leave-one-out residuals are not independent; Cornell smallpaint look intervals come from
6% of the frame; the metric does not see mean-image strokes; the rotated-GEO and odd-stride results are one scene.
