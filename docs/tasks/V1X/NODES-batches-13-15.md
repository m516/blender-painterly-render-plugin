# V1X-NODES batches 13-15: textures and geometry inputs whose Cycles code is already vendored

Approved by Opus on 2026-11-04. Micah's priority (2026-11-04): "support for all shaders and textures". R1
(`docs/research/R1-shader-analogs.md`) found that texture evaluation should stay Cycles' exact SVM evaluation: the SVM
draws no random numbers, so a texture has no painterly analog to add.

## The pattern every batch follows

Each batch is one card run, done exactly as M6b's N1 and N5 were. Their cards, `docs/tasks/M6b/N1-batch-01-value-rgb-math.md`
and `N5-batch-05-ramp-curves.md`, are the worked examples: read their Steps and both Opus rulings sections. Their landed
commits are in `git log --grep 'M6b-N1\|M6b-N5'`.
- **Rows.** One `NodeRow` per node in `src/blender/addon/sync/shader/node_table.py`: the Cycles type name from the
  vendored `NODE_DEFINE` (the fragment under `third_party/cycles/fragments/scene/shader_nodes_cpp/node_define/<Class>.inc`),
  the linkable inputs and outputs by Cycles UI name, and a parameter getter reading Blender's RNA. Every enum goes through
  `enum_name` with its Blender → Cycles mapping, and every socket rename is cited (`intern/cycles/blender/shader.cpp`).
- **Guard.** Add the batch's idnames and Cycles types to `tests/blender/test_sync_shader_node_table.py`'s guard sets,
  and update its count docstring.
- **Export tests** (`tests/blender/test_sync_shader_batch_NN.py`): for each node, a material exported to exact node and
  link lists, with every literal re-derived from a quoted probe (N1 ruling); one test per enum value and per non-default
  parameter, so that a getter mutant dies (TQ.7 TESTS-2 is the lesson).
- **Golden scenes** (`tests/blender_it/golden_batch_NN_scenes.py`, `test_golden_batch_NN.py`, registered through B9's
  lazy `_batch_builder` in `golden_scenes.py`): an emission plane whose colour is the node's output, driven by Generated
  coordinates. Each scene must:
  - keep Cycles' radiance ≤ 0.9921875 (B9's domain): scale with a Math node, or Emission strength, and derive the bound;
  - vary in every channel (per-channel non-degeneracy);
  - meet the band `max |P − C| ≤ 2^-30` under the golden rule.
  If a node's output exceeds the band inside the domain, stop and report with the numbers. Do not change the band.
- **Doctests** are needed only if a node's SVM case is not yet reached by an existing doctest. Check with
  `painterly_svm_has_case`, and quote it.
- **Mutations.** For each node: one parameter getter mutant, one enum mapping mutant and one socket-name mutant. Each must
  fail an export test or the golden test; report the first failing check.
- **A new row can break earlier tests** that used this node as their "unsupported" example (N11 and N12's lesson). If a
  test outside your paths breaks that way, stop and report it.

## Batch 13: Noise, White Noise, Voronoi

- `ShaderNodeTexNoise` (`NoiseTextureNode`), `ShaderNodeTexWhiteNoise` (`WhiteNoiseTextureNode`), `ShaderNodeTexVoronoi`
  (`VoronoiTextureNode`).
- Cover every `noise_dimensions` (1D-4D), Noise `noise_type` (fBM, multifractal, hybrid, ridged, hetero terrain) and
  `normalize`. Cover Voronoi's `feature` (F1, F2, smooth F1, distance to edge, N-sphere radius), `distance` (euclidean,
  manhattan, chebychev, minkowski) and `normalize`.
- Golden scenes: one per node at defaults, plus one per enum family. Voronoi's Distance output exceeds 1, so scale it.

## Batch 14: Gradient, Checker, Brick, Magic, Wave

- `ShaderNodeTexGradient`, `ShaderNodeTexChecker`, `ShaderNodeTexBrick`, `ShaderNodeTexMagic`, `ShaderNodeTexWave`.
- Cover every `gradient_type`, Wave's `wave_type`, `bands_direction`, `rings_direction` and `wave_profile`, Brick's
  offset and squash frequencies, and Magic's `turbulence_depth`.
- Checker's and Brick's discontinuities: the golden rule compares pixel centres, so a centre lying exactly on an edge
  can differ by Generated's float32 round-off. If that happens, move the pattern by a derived offset so no pixel centre
  lies within one float32 ulp of an edge, and say so. Never widen the band.

## Batch 15: Geometry and Environment Texture

- `ShaderNodeNewGeometry` (`GeometryNode`), `ShaderNodeTexEnvironment` (`EnvironmentTextureNode`, used in a material
  with its Vector input linked, so the B9 harness can render it on the plane; Equirectangular and Mirror Ball).
- Geometry: probe every output in a Painterly render (Position, Normal, Tangent, True Normal, Incoming, Parametric,
  Backfacing, Pointiness, Random Per Island). Each output Painterly's ShaderData provides gets a golden scene. For an
  output it does not provide (quote the ShaderData field that is missing), the export warns once per material and the
  card's report lists it. A constant-output scene, such as Normal on a flat plane, is not a golden scene: it fails
  non-degeneracy. Use a sphere or a tilted plane, or test that output by export only.
- The Environment Texture reuses N10's image export. Its golden scene uses Closest interpolation, as N10's did, with
  the reason cited.
- The Attribute node is **not** in this batch: the geometry sync passes only Generated and the active UV map
  (M6b-FIX-SYNCATTR). It needs its own card.

## Acceptance (every batch)

1. `make.sh check test-blender blender-it vendor-check` exits 0; audit RESULT: PASS; T5.4 parity and every earlier golden
   test unchanged.
2. Each golden scene: its max |P − C|, ratio to the band, Cycles' maximum radiance and distinct values per channel,
   reported.
3. The mutation table (each mutant fails a test).
4. `git diff --stat HEAD~1` lists only the batch's allowedPaths.

## Commit

`V1X-N13: node batch 13: Noise, White Noise and Voronoi` (and likewise N14, N15).
