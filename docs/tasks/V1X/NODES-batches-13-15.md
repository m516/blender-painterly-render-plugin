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

## Batch 16: converters (vendoring first)

- `ShaderNodeMapRange` (`MapRangeNode`, `VectorMapRangeNode`), `ShaderNodeClamp` (`ClampNode`, already vendored), `ShaderNodeMix`
  (`MixColorNode`, `MixFloatNode`, `MixVectorNode`, `MixVectorNonUniformNode`; the `data_type` and `factor_mode` decide
  the class, as `intern/cycles/blender/shader.cpp` does; the socket-name ladder in `node_table.py` (`MIX_*`) exists for this),
  `ShaderNodeInvert`, `ShaderNodeGamma`, `ShaderNodeBrightContrast`, `ShaderNodeHueSaturation`, `ShaderNodeSeparateColor` and
  `ShaderNodeCombineColor` (every `mode`: RGB, HSV, HSL), `ShaderNodeSeparateXYZ` and `ShaderNodeCombineXYZ`.
- **Vendoring first**, through `tools/vendor_sync.py` only: each class's `NODE_DEFINE` and members are added with
  `add-fragment` as N10's step 3 shows (`docs/tasks/M6b/N10-batch-10-image-texture.md`, step 3, and its anchors from
  `list-anchors`). The kernel files (`kernel/svm/map_range.h`, `mix.h`, `invert.h`, `gamma.h`, `brightness.h`, `hsv.h`,
  `sepcomb_color.h`, `sepcomb_vector.h`) are already vendored. If `painterly_svm_has_case` lacks a node's case, add
  the case through `vendor_sync.py` and `src/cycles/svm_nodes.toml`, as N10 did. Standing ruling (N5, N6): a header in
  `[unit.shader_nodes]`'s includes (`src/cycles/fragment_units.toml`) or an `OSLCompiler` member stub
  (`src/cycles/shim/scene/osl.h`, no-op with upstream's signature) may be added, with a comment naming the caller, and
  nothing else in those files.
- Quote step 1's preconditions: for each class, the count of `VENDORED.toml` entries naming it before you start (0
  expected for all except Clamp), and `has_case` for each SVM node type.
- `make vendor-check` must pass, and `git diff --stat` of `third_party/` must contain only what `vendor_sync.py` wrote.

## Opus rulings (2026-11-04, after the first runs of batches 13-15)

The first runs stopped correctly on band misses, and their diagnostics settle the cause. Each batch now lands its rows,
its export tests and the golden scenes that meet the band. Every scene that misses is recorded, not committed as a
failing test.
1. **Hash inputs.** White Noise matched bit for bit on a constant input, and missed by 1.96e-3 on Generated, because a
   one-ulp change of the input changes the hash completely. A hash node's golden scene therefore takes an input that is
   exactly equal in both engines: Generated quantized by `Math FLOOR` of `Generated × k` (k a power of two, derived
   from the resolution), with the edge rule of batch 14 applied to the floor boundaries (no pixel centre within one
   float32 ulp of a boundary; the offset derived and written in a comment).
2. **Steep smooth nodes.** For Noise, Magic and Wave, Cycles' own output moves more than the band under B9's one-ulp
   levers (N13 measured Noise at 1.6 band units). B9's domain ruling applies: such a scene needs its own band from
   `measure_levers.py`, in an experiment, before its golden test may decide. Noise also differs on a constant input
   (8.8e-9, 9.4 band units), so its evaluation differs, not only its input. That is experiment 016's question:
   floating-point contraction and compile flags of the vendored SVM in our build against Blender's. Until then:
   - export tests and rows land;
   - the golden scenes for these nodes are **not committed**. Their measured max |P − C|, the band ratio, and Cycles'
     own lever spread on that scene go into a "Golden gaps" table in the commit message, for experiment 016;
   - one golden scene per such node at the smallest Scale that still varies every channel is still measured and
     reported.
3. **Geometry.** Normal and Tangent miss at triangle edges, where the two engines' hit points select different facets.
   Use a smooth-shaded, subdivided surface that fills the frame (no silhouette), so the outputs are continuous across
   edges, and re-measure. Parametric is discontinuous at every triangle edge by definition, so it is tested by export
   only. The Environment Texture's equirectangular miss is one texel step at `atan2`/`acos` boundaries: apply the edge
   rule (offset the mapping so no pixel centre's lookup lies within one float32 ulp of a texel boundary), or record it
   in the gaps table if no derivable offset exists.
4. A scene that misses after these rules is recorded in the gaps table with its numbers. It is never committed red, and
   the band is never widened.
5. **Commit discipline** (all three first runs ended uncommitted): when the tree is green, commit. Partial work that is
   red is not committed; report it.

## Acceptance (every batch)

1. `make.sh check test-blender blender-it vendor-check` exits 0; audit RESULT: PASS; T5.4 parity and every earlier golden
   test unchanged.
2. Each golden scene: its max |P − C|, ratio to the band, Cycles' maximum radiance and distinct values per channel,
   reported.
3. The mutation table (each mutant fails a test).
4. `git diff --stat HEAD~1` lists only the batch's allowedPaths.

## Commit

`V1X-N13: node batch 13: Noise, White Noise and Voronoi` (and likewise N14, N15).
