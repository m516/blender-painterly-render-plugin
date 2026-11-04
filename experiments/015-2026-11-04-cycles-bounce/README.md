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

Pending.

## Conclusion

Pending.
