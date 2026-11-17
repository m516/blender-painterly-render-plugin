# V1X-NODES inventory at `6a1a221` (v1x, batch 9): every shader node Blender 5.2.2 offers Cycles, and what Painterly does with it

Planned 2026-11-17 by Sonnet (docs only), for Micah's top wish: Painterly supports every Blender shader and texture as
Cycles does. It supersedes the status columns of `NODES-inventory.md` (2026-11-05, base `2904f6b`); that file's
Cycles-class and SVM columns still stand. The cards for what is left are `NODES-batch-22-*.md` to `NODES-batch-33-*.md`.

## How the list was made

1. **Blender itself.** `.cache/blender/blender-5.2.2-linux-x64/blender -b --factory-startup --python <file>` listing every
   `bpy.types` attribute that is a strict subclass of `bpy.types.ShaderNode`: **100 classes**. (`ShaderNodeCustomGroup` is
   an abstract base.) bpy has no per-engine poll, so which of them Cycles accepts comes from step 2. Scene Time
   (`GeometryNodeInputSceneTime`) is not a `ShaderNode` subclass but Cycles syncs it, so the total is 101 names.
2. **Cycles' own list.** `intern/cycles/blender/shader.cpp` (v5.2.2), `add_node` (`:356-1200`) creates a Cycles class for
   each node type it names; a node it does not name returns `nullptr` (`:1449-1455`) and is dropped with its links. The
   groups are flattened by `add_nodes_inlined` (`:1360-1418`). Nodes in no branch of `add_node`: Eevee Specular, Shader
   to RGB, Squeeze Value, Line Style Output, UV Along Stroke, Light Output (only `add_nodes` on a light's tree, `:1959`,
   reads that output) and Script (its branch, `:878-893`, needs `WITH_OSL` and `use_osl()`; the SVM does not).
3. **Painterly's status at this base**, from `src/blender/addon/sync/shader/node_table.py` (`NODE_TABLE`: 73 rows;
   `EEVEE_ONLY_NODES`, `:61`; `UNPROVIDED_OUTPUTS`, `:1025`), `export.py` (the warnings), `flatten.py`, and
   `src/cycles/svm_nodes.toml` (`unsupported`, `:186-191`). A node with no row raises `PainterlyUnknownNode`
   (`node_table.py:1659-1664`) and the whole material or world takes the constant fallback with one warning
   (`material.py:330-346`, `world.py:133`): that is the "unknown" status below, and it is a larger loss than Cycles'
   own (Cycles drops only the node).

Status codes: **P** a row, every output and setting provided. **P-part** a row with a named gap (outputs in
`UNPROVIDED_OUTPUTS`, or a warned lookup). **F** a fallback with a warning (named). **E** dropped as Cycles drops it, with
a warning (`EEVEE_ONLY_NODES`). **U** unknown: no row, whole-material constant fallback. **v2** deferred by Micah's M2.
**card** names the card of this wave that closes the gap.

## Counts

| status | nodes |
|---|---|
| rows: P, every output and setting | 64 |
| rows: the two graph outputs | 2 |
| rows: P-part | 4 (Geometry, Attribute, UV Map; Principled under v2) |
| rows: F | 3 (Holdout, Displacement, Vector Displacement) |
| no row, E (dropped as Cycles drops them, warned) | 2 |
| no row, group | 2 (Group is flattened; Custom Group is an abstract base) |
| no row, v2 | 7 (two hair, subsurface, four volume) |
| no row, U, with a card of this wave | 17 (including Scene Time) |
| total | 101 (73 rows) |

Check: `grep -c ': NodeRow(' node_table.py` is 73 (the `grep -c '^    "ShaderNode'` of the file also counts the two
`EEVEE_ONLY_NODES` keys). Besides the 73, the v2 closures' diffuse limits and the Displacement output's DISPLACEMENT and BOTH methods
are v2 deferrals inside rows.

## Outputs and groups

| idname | Cycles | Painterly | card |
|---|---|---|---|
| `ShaderNodeOutputMaterial`, `ShaderNodeOutputWorld` | `OutputNode` | P (row `output`) | none |
| `ShaderNodeGroup` | flattened `:1360-1418` | P (`flatten.py`) | none |
| `ShaderNodeCustomGroup` | abstract | n/a | none |
| `ShaderNodeOutputAOV` | `OutputAOVNode` (`shader_nodes.cpp:6804`), `NODE_AOV_START` in `unsupported` | U | 22 (dropped with a warning: Painterly writes no AOV pass) |
| `ShaderNodeOutputLight` | none in a material tree | U | 22 (dropped) |
| `ShaderNodeOutputLineStyle`, `ShaderNodeUVAlongStroke` | none (Freestyle) | U | 22 (dropped) |
| `ShaderNodeScript` | `OSLNode` only with OSL on (`:878-893`) | U | 22 (dropped; the SVM has no OSL) |
| `ShaderNodeSqueeze` | none | U | 22 (dropped) |
| `ShaderNodeEeveeSpecular`, `ShaderNodeShaderToRGB` | none | E | none (done: V1X-HOLDOUT) |

## Closures

| idname | Painterly | note / card |
|---|---|---|
| `ShaderNodeBsdfPrincipled` | P-part under v2 | Subsurface Weight renders as its diffuse limit with a warning (`SUBSURFACE_WEIGHT_DEFERRED_MESSAGE`; v2) |
| `ShaderNodeBsdfDiffuse`, `Anisotropic` (Glossy), `Glass`, `Refraction`, `Transparent`, `Sheen`, `Toon`, `Translucent` | P | none |
| `ShaderNodeEmission`, `Background`, `MixShader`, `AddShader` | P | none |
| `ShaderNodeHoldout` | F | renders black (D7); film alpha belongs to the passes work (`PASSES-render-passes.md`); no card here |
| `ShaderNodeBsdfMetallic` | U | **card 23**; the kernel already evaluates its Fresnel kinds (`collect.h:139-140`) |
| `ShaderNodeBsdfRayPortal` | U | **card 33** (needs a ruling) |
| `ShaderNodeBsdfHair`, `ShaderNodeBsdfHairPrincipled` | v2, U | warned once (`HAIR_DEFERRED_MESSAGE`) |
| `ShaderNodeSubsurfaceScattering` | v2, U | warned (`SUBSURFACE_DEFERRED_MESSAGE`) |
| `ShaderNodeVolumeAbsorption`, `VolumeScatter`, `VolumeCoefficients`, `VolumePrincipled` | v2, U | warned (`VOLUME_DEFERRED_MESSAGE`); a volume-only material is a transparent boundary (D6) |

## Textures

| idname | Painterly | note / card |
|---|---|---|
| `ShaderNodeTexImage` | P | tiled and animated images warn when the export takes a frame (`export.py:306`, `:345`) |
| `ShaderNodeTexEnvironment`, `TexNoise`, `TexWhiteNoise`, `TexVoronoi`, `TexGradient`, `TexChecker`, `TexBrick`, `TexMagic`, `TexWave`, `TexGabor` | P | Gabor, Radial Tiling and Light Falloff have golden gaps (`NODES-batch-21.md`) |
| `ShaderNodeTexSky` | P (batch 28) | row, NODE_TEX_SKY and SkyTextureNode landed with **card 28**: single and multiple scattering are exported and tested (export, doctests, goldens); Preetham and Hosek-Wilkie export and compile through the same vendored compile, and **card 27** adds their doctests and goldens |
| `ShaderNodeTexIES` | P (batch 29) | row, NODE_TEX_IES and IESLightNode landed with **card 29** (EXTERNAL and INTERNAL profiles, shared slots, the invalid table; goldens `ies_plane_text` and `ies_plane_file` meet the band) |

## Converters, vectors and inputs

| idname | Painterly | note / card |
|---|---|---|
| `ShaderNodeMath`, `VectorMath`, `ValToRGB`, `RGBCurve`, `FloatCurve`, `Mapping`, `Clamp`, `Invert`, `Gamma`, `BrightContrast`, `HueSaturation`, `SeparateColor`, `CombineColor`, `SeparateXYZ`, `CombineXYZ`, `Mix`, `MapRange`, `MixRGB`, `RGBToBW`, `Blackbody`, `Wavelength`, `VectorRotate`, `Normal`, `RadialTiling` | P | |
| `ShaderNodeVectorCurve` | P | row landed with the binding (`NODES-vector-curves.md`) |
| `ShaderNodeVectorTransform` | U | **card 24**; `NODE_VECTOR_TRANSFORM` is the "unsupported" example of three doctests |
| `ShaderNodeBump`, `NormalMap`, `Tangent` | P | tangent-space modes read the mesh's UV tangents (MESHATTR) |
| `ShaderNodeDisplacement`, `ShaderNodeVectorDisplacement` | F | Material Output Displacement is a bump; DISPLACEMENT and BOTH methods warn (v2, true displacement); Vector Displacement in tangent space warns (`export.py:491`) |
| `ShaderNodeValue`, `RGB`, `TexCoord`, `Fresnel`, `LayerWeight`, `ObjectInfo`, `CameraData`, `LightPath`, `VertexColor`, `LightFalloff`, `HairInfo`, `PointInfo`, `VolumeInfo` | P | Curves, Point and Volume Info are constant on meshes, as in Cycles |
| `ShaderNodeNewGeometry` | P-part | outputs True Normal, Pointiness, Random Per Island are in `UNPROVIDED_OUTPUTS`: **card 26** |
| `ShaderNodeAttribute` | P-part | OBJECT, INSTANCER and VIEW_LAYER lookups warn and read zero (`export.py:380-433`). Cycles reads object, instancer and view-layer attributes (`blender/shader.cpp:127-143`); that needs a binding for custom properties (see "Not carded") |
| `ShaderNodeUVMap` | P-part | `from_instancer` warns (`export.py:439`; `dupli_uv` is 0) |
| `ShaderNodeWireframe`, `ShaderNodeParticleInfo` | U | **card 25** |
| `ShaderNodeAmbientOcclusion`, `ShaderNodeBevel` | U | **card 30** |
| `ShaderNodeRaycast` | U | **card 31** |
| `GeometryNodeInputSceneTime` | U | **card 32** |

Not carded, and why: the Attribute node's OBJECT, INSTANCER and VIEW_LAYER lookups need custom-property sync (a binding
revision and SPEC text; a ruling first, so the table records it and does not invent a card); Holdout's film alpha
(passes); true displacement, hair, subsurface and volumes (v2).

## Cards of this wave

| card | file | nodes | needs |
|---|---|---|---|
| 22 | `NODES-batch-22-dropped.md` | Script, Squeeze, Line Style Output, UV Along Stroke, Light Output (dropped as Cycles drops them); AOV Output (dropped with a warning) | nothing |
| 23 | `NODES-batch-23-metallic.md` | Metallic BSDF | nothing |
| 24 | `NODES-batch-24-vector-transform.md` | Vector Transform | a ruling on the refusal example |
| 25 | `NODES-batch-25-wireframe-particle.md` | Wireframe, Particle Info | nothing |
| 26 | `NODES-batch-26-geometry-outputs.md` | Geometry's True Normal, Pointiness, Random Per Island | smoothflag, meshattr |
| 27 | `NODES-batch-27-sky-analytic.md` | Sky Texture: Preetham, Hosek-Wilkie | nothing |
| 28 | `NODES-batch-28-sky-nishita.md` | Sky Texture: single and multiple scattering | 27 |
| 29 | `NODES-batch-29-ies.md` | IES Texture | steward: binding (an IES slot); landed |
| 30 | `NODES-batch-30-ao-bevel.md` | Ambient Occlusion, Bevel | nothing (a probe first) |
| 31 | `NODES-batch-31-raycast.md` | Raycast | 30 |
| 32 | `NODES-batch-32-scene-time.md` | Scene Time | steward: binding (time and frame) |
| 33 | `NODES-batch-33-ray-portal.md` | Ray Portal BSDF | a ruling and a SPEC step |

## Common steps every card carries

Cards cite this section instead of repeating it. The worked examples are `NODES-batch-21.md` (rows, vendoring) and
`NODES-batches-13-15.md` ("The pattern every batch follows").

1. **Preconditions**, quoted in the card's results: `grep -c 'shader_nodes_cpp/[a-z_]*/<Class>[".]' third_party/cycles/VENDORED.toml`
   per class (all the new classes are 0 at this base; Vector Transform is 4), the `cases` of `src/cycles/svm_nodes.toml`,
   and the bpy 5.2.2 probe of each node's inputs, outputs, defaults and enum identifiers (the project's `.venv/bin/python -I`).
2. **Vendoring through `tools/vendor_sync.py` only** (never hand-edit `third_party/`): `add` for kernel headers,
   `add-fragment kernel/svm/svm.h svm_case <NODE_...>`, `add-fragment scene/shader_nodes.cpp node_define <Class>` and
   `member <Class>::<member>`; then `bash .tmp/haiku/make.sh vendor-check`.
3. **Rows** in `node_table.py` (one `NodeRow` per node, a comment citing the vendored `NODE_DEFINE`), the guard
   `tests/blender/test_sync_shader_node_table.py` extended, and the cases in `src/cycles/svm_nodes.toml`
   (`tools/gen_svm_switch.py` regenerates the switch; a case needs its evaluator header in `includes`).
4. **Export tests** `tests/blender/test_sync_shader_batch_NN.py`: one per row against the vendored definition, one per
   enum value and per non-default parameter.
5. **Doctests** `src/test/test_cycles_svm_batch_NN.cpp` where a new case is added: each case against the vendored function on
   the same inputs, exact.
6. **Golden scenes** `tests/blender_it/golden_batch_NN_scenes.py` and `test_golden_batch_NN.py`, registered in
   `golden_scenes.py`: max |P - C| <= 2^-30 under `golden_rule.py`, Cycles radiance <= 0.9921875, never widening the band; a
   scene that misses goes in a "Golden gaps" table in the commit message with its numbers, not in a committed red test.
   A constant output fails the rule's non-degeneracy, so it is tested by export and doctest only.
7. **Mutations** in scratch copies (or applied and reverted in one shell command, `touch` after restoring): a getter
   mutant, an enum mutant and a socket-name mutant per row, each named with the test that must fail.
8. **Acceptance**: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` when goldens change),
   then the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>`, whose JSON goes in the report. Standing rules:
   `.tmp/haiku/burst-brief.md` and CLAUDE.md. SPEC and CONTRACT files are Opus's: a card that needs one proposes the
   amendment in its own doc and stops that part.
