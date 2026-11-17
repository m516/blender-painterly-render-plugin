# V1X-NODES inventory: every shader node Blender 5.2.2 offers Cycles, and where each stands

Written by the batch-21 worker on 2026-11-05 at `v1x` = `2904f6b`, for Opus to review. It is the map the V1X-NODES
batches are planned from; batch 21 (`NODES-batch-21.md`) takes the rows marked **21** below.

Updated 2026-11-16, when batch 21 landed: the rows marked **21** are now "done (21)" (or blocked, for Vector Curves),
with their golden gaps and vendored counts; the "Branches in flight" note and the row counts are unchanged otherwise.

## How the list was made

1. **bpy probe.** `$MAIN/.venv/bin/python -I probe.py` (the bundled `bpy` 5.2.2 module; no Blender executable was run)
   with `bpy.context.scene.render.engine = 'CYCLES'` collected every `bpy.types` attribute that is a subclass of
   `bpy.types.ShaderNode` and created each one in a material's node tree. Result: 100 classes, 99 of them created
   (`ShaderNodeCustomGroup` is an abstract base: "Node type ShaderNodeCustomGroup undefined"). The class `poll(ntree)`
   returned `True` for all 99, including the EEVEE- and Freestyle-only nodes (`ShaderNodeEeveeSpecular`,
   `ShaderNodeShaderToRGB`, `ShaderNodeOutputLineStyle`, `ShaderNodeUVAlongStroke`): bpy exposes no per-engine poll,
   so "Cycles accepts it" is decided by step 2.
2. **Cycles' sync.** A node reaches Cycles only through `add_node` (`intern/cycles/blender/shader.cpp:355-1200`),
   the group proxies (`:1360-1445`) or the active output (`:1349`, `ntreeShaderOutputNode(..., SHD_OUTPUT_CYCLES)`).
   A node `add_node` does not name returns `nullptr` and is dropped with its links (`:1452-1458`). `add_node` also
   handles `GeometryNodeInputSceneTime` (`:1192-1194`), which is not a `ShaderNode` subclass (its `poll` on a shader
   tree returns `False`, but `nodes.new` creates it).
3. **Columns.**
   - *Cycles class (type)*: the class `add_node` creates and its `NodeType::add` name
     (`intern/cycles/scene/shader_nodes.cpp`, `NODE_DEFINE`).
   - *SVM*: the node types the class's `compile(SVMCompiler&)` emits (BSDFs: `BsdfNode::compile` emits
     `NODE_CLOSURE_BSDF`; Value and Color fold to `NODE_VALUE_F`/`_V`).
   - *vend.*: entries in `third_party/cycles/VENDORED.toml` naming the class
     (`grep -c 'shader_nodes_cpp/[a-z_]*/<Class>[".]'`) at `2904f6b`.
   - *row*: a `NODE_TABLE` row in `src/blender/addon/sync/shader/node_table.py` on `v1x`, by batch.
   - *in flight*: the branch whose card or rows claim the node (`git branch -a | grep -i v1x`; cards read with
     `git show <branch>:docs/tasks/V1X/...`, rows with `git diff v1x...<branch> -- node_table.py`).
   - *category*: **SVM** (texture, converter or input: no closure, reads only what Painterly's `ShaderData` and kernel
     data hold), **closure** (needs `docs/decisions/V1X-closures.md` on `burst/v1x-closures`), **kernel** (needs new
     ShaderData, scene data, ray tracing or a film change), **not Cycles** (dropped by Cycles itself).

Branches in flight at the time of writing:
`haiku/v1x-n13` (batch 13, `302cb0c`), `haiku/v1x-n14` (14, `8c9006f`), `haiku/v1x-n15` (15, `600b655`),
`haiku/v1x-n16` = `burst/v1x-mixmaprange` (16 rows `9d45583`; Mix and Map Range left over, called 16b here),
`burst/v1x-n17` (17, `ea102b9`), `burst/v1x-n18` (18, `3c7237b`), `burst/v1x-n19` (19, `b46696b`),
`burst/v1x-n20` (20, `05f19d5`), `burst/v1x-closures` (closure decisions and cards, `da0b92e`).

## The inventory

### Outputs, groups and nodes Cycles drops

| Blender idname | Cycles | row | category / note |
|---|---|---|---|
| `ShaderNodeOutputMaterial` | `OutputNode` (`output`), vend. 4 | B8 | the graph output |
| `ShaderNodeOutputWorld` | `OutputNode` | B8 | the graph output |
| `ShaderNodeOutputLight` | `OutputNode` of a light's shader | none | **kernel**: Painterly's lights have no shader graph (SPEC §6 samples no lights) |
| `ShaderNodeOutputAOV` | `OutputAOVNode` (`aov_output`): `NODE_AOV_COLOR`/`_VALUE`, vend. 0 | none | **kernel**: AOV film passes; `NODE_AOV_START` is in `svm_nodes.toml`'s `unsupported` (see `burst/v1x-passes`) |
| `ShaderNodeGroup` | flattened (`shader.cpp:1360-1418`) | flatten (`sync/shader/flatten.py`) | done |
| `ShaderNodeCustomGroup` | abstract base | n/a | not a node |
| `ShaderNodeScript` | `OSLNode` (`shader.cpp:878`) | none | **not Cycles SVM**: OSL only |
| `ShaderNodeEeveeSpecular`, `ShaderNodeShaderToRGB` | none | none | **not Cycles**: dropped by `add_node` |
| `ShaderNodeOutputLineStyle`, `ShaderNodeUVAlongStroke` | none | none | **not Cycles**: Freestyle line styles |
| `ShaderNodeSqueeze` | none | none | **not Cycles**: legacy, dropped by `add_node` |

### Closures (all need `docs/decisions/V1X-closures.md`)

| Blender idname | Cycles class (type) | vend. | row / in flight | note |
|---|---|---|---|---|
| `ShaderNodeBsdfPrincipled` | `PrincipledBsdfNode` (`principled_bsdf`) | 13 | N11 | done |
| `ShaderNodeBsdfDiffuse` | `DiffuseBsdfNode` (`diffuse_bsdf`) | 4 | N11 | done |
| `ShaderNodeBsdfAnisotropic` (Glossy) | `GlossyBsdfNode` (`glossy_bsdf`) | 7 | N11 | done; native lobe: `CLOSURES-glossy.md` |
| `ShaderNodeBsdfGlass` | `GlassBsdfNode` (`glass_bsdf`) | 4 | N11 | done; `CLOSURES-transmission.md` |
| `ShaderNodeBsdfRefraction` | `RefractionBsdfNode` (`refraction_bsdf`) | 4 | N11 | done |
| `ShaderNodeBsdfTransparent` | `TransparentBsdfNode` (`transparent_bsdf`) | 4 | N11 | done |
| `ShaderNodeEmission` | `EmissionNode` (`emission`) | 5 | B8 | done |
| `ShaderNodeBackground` | `BackgroundNode` (`background_shader`) | 5 | N12 | done |
| `ShaderNodeMixShader` | `MixClosureNode` (`mix_closure`) | 5 | N12 | done |
| `ShaderNodeAddShader` | `AddClosureNode` (`add_closure`) | 5 | N12 | done |
| `ShaderNodeBsdfMetallic` | `MetallicBsdfNode` (`metallic_bsdf`) | 0 | none | closure (D2) |
| `ShaderNodeBsdfToon` | `ToonBsdfNode` (`toon_bsdf`) | 0 | none | closure (D4, `CLOSURES-sheen-toon.md`) |
| `ShaderNodeBsdfSheen` | `SheenBsdfNode` (`sheen_bsdf`) | 0 | none | closure (D4); the "unsupported" example of N11's tests |
| `ShaderNodeBsdfTranslucent` | `TranslucentBsdfNode` (`translucent_bsdf`) | 0 | none | closure (`CLOSURES-transmission.md`) |
| `ShaderNodeBsdfRayPortal` | `RayPortalBsdfNode` (`ray_portal_bsdf`) | 0 | none | closure + kernel (re-traces the ray) |
| `ShaderNodeSubsurfaceScattering` | `SubsurfaceScatteringNode` (`subsurface_scattering`) | 0 | none | closure + kernel (random walk; D10) |
| `ShaderNodeBsdfHair` | `HairBsdfNode` (`hair_bsdf`) | 0 | none | closure + kernel (curves; D10) |
| `ShaderNodeBsdfHairPrincipled` | `PrincipledHairBsdfNode` (`principled_hair_bsdf`) | 0 | none | closure + kernel (curves; D10) |
| `ShaderNodeHoldout` | `HoldoutNode` (`holdout`): `NODE_CLOSURE_HOLDOUT` | 0 | none | closure + film alpha (D7) |
| `ShaderNodeVolumeAbsorption` | `AbsorptionVolumeNode` (`absorption_volume`) | 0 | none | closure + kernel volumes (D6, D10) |
| `ShaderNodeVolumeScatter` | `ScatterVolumeNode` (`scatter_volume`) | 0 | none | closure + kernel volumes |
| `ShaderNodeVolumeCoefficients` | `VolumeCoefficientsNode` (`volume_coefficients`) | 0 | none | closure + kernel volumes |
| `ShaderNodeVolumePrincipled` | `PrincipledVolumeNode` (`principled_volume`) | 0 | none | closure + kernel volumes |

### Textures

| Blender idname | Cycles class (type) | SVM | vend. | row / in flight | category |
|---|---|---|---|---|---|
| `ShaderNodeTexImage` | `ImageTextureNode` (`image_texture`) | `NODE_TEX_IMAGE`, `_BOX` | 7 | N10 | done |
| `ShaderNodeTexEnvironment` | `EnvironmentTextureNode` (`environment_texture`) | `NODE_TEX_ENVIRONMENT` | 6 | 15 (`haiku/v1x-n15`) | SVM |
| `ShaderNodeTexNoise` | `NoiseTextureNode` (`noise_texture`) | `NODE_TEX_NOISE` | 4 | 13 | SVM |
| `ShaderNodeTexWhiteNoise` | `WhiteNoiseTextureNode` (`white_noise_texture`) | `NODE_TEX_WHITE_NOISE` | 4 | 13 | SVM |
| `ShaderNodeTexVoronoi` | `VoronoiTextureNode` (`voronoi_texture`) | `NODE_TEX_VORONOI` | 4 | 13 | SVM |
| `ShaderNodeTexGradient` | `GradientTextureNode` (`gradient_texture`) | `NODE_TEX_GRADIENT` | 4 | 14 | SVM |
| `ShaderNodeTexChecker` | `CheckerTextureNode` (`checker_texture`) | `NODE_TEX_CHECKER` | 4 | 14 | SVM |
| `ShaderNodeTexBrick` | `BrickTextureNode` (`brick_texture`) | `NODE_TEX_BRICK` | 4 | 14 | SVM |
| `ShaderNodeTexMagic` | `MagicTextureNode` (`magic_texture`) | `NODE_TEX_MAGIC` | 4 | 14 | SVM |
| `ShaderNodeTexWave` | `WaveTextureNode` (`wave_texture`) | `NODE_TEX_WAVE` | 4 | 14 | SVM |
| `ShaderNodeTexGabor` | `GaborTextureNode` (`gabor_texture`) | `NODE_TEX_GABOR` (`kernel/svm/gabor.h`, vendored by 21) | 4 | 21 | done (21; golden gaps: 2D 12.25, 3D 14.00 band units) |
| `ShaderNodeTexSky` | `SkyTextureNode` (`sky_texture`) | `NODE_TEX_SKY` | 0 | none | **kernel**: host-side sky model (`scene/shader_nodes.cpp` `SkyTextureNode::simplified_sky_precompute` / `sky_model` in `intern/sky`), and the multiple-scattering type bakes an image through `ImageManager` with a `SkyLoader`; the Sun disc reads the sun light. Also the "unsupported" example of `tests/blender/test_sync_shader_export.py:204-212` and `test_sync_node_materials.py:314-326` |
| `ShaderNodeTexIES` | `IESLightNode` (`ies_light`) | `NODE_IES` | 0 | none | **kernel**: `kernel_data` IES tables written by the light manager |

### Converters and vector nodes

| Blender idname | Cycles class (type) | SVM | vend. | row / in flight | category |
|---|---|---|---|---|---|
| `ShaderNodeMath` | `MathNode` (`math`) | `NODE_MATH` | 7 | N1 | done |
| `ShaderNodeVectorMath` | `VectorMathNode` (`vector_math`) | `NODE_VECTOR_MATH` | 6 | N1 | done |
| `ShaderNodeValToRGB` | `RGBRampNode` (`rgb_ramp`) | `NODE_RGB_RAMP` | 5 | N5 | done |
| `ShaderNodeRGBCurve` | `RGBCurvesNode` (`rgb_curves`) | `NODE_CURVES` | 5 | N5 | done |
| `ShaderNodeVectorCurve` | `VectorCurvesNode` (`vector_curves`) | `NODE_CURVES` (case present) | 5 | none | SVM, but blocked (21 vendors 5): its `curves` is a `VECTOR_ARRAY`, which the `add_shader` contract (`_painterly.pyi:66-70`) does not accept; batch 21 proposes the amendment |
| `ShaderNodeFloatCurve` | `FloatCurveNode` (`float_curve`) | `NODE_FLOAT_CURVE` (case present) | 5 | 21 | done (21) |
| `ShaderNodeMapping` | `MappingNode` (`mapping`) | `NODE_MAPPING` | 5 | N6 | done |
| `ShaderNodeClamp` | `ClampNode` (`clamp`) | `NODE_CLAMP` | 5 | 16 | SVM |
| `ShaderNodeInvert` | `InvertNode` (`invert`) | `NODE_INVERT` | 5 | 16 | SVM |
| `ShaderNodeGamma` | `GammaNode` (`gamma`) | `NODE_GAMMA` | 5 | 16 | SVM |
| `ShaderNodeBrightContrast` | `BrightContrastNode` (`brightness_contrast`) | `NODE_BRIGHTCONTRAST` | 5 | 16 | SVM |
| `ShaderNodeHueSaturation` | `HSVNode` (`hsv`) | `NODE_HSV` | 4 | 16 | SVM |
| `ShaderNodeSeparateColor` / `CombineColor` | `SeparateColorNode` / `CombineColorNode` | `NODE_SEPARATE_COLOR` / `NODE_COMBINE_COLOR` | 5 / 5 | 16 | SVM |
| `ShaderNodeSeparateXYZ` / `CombineXYZ` | `SeparateXYZNode` / `CombineXYZNode` | `NODE_SEPARATE_VECTOR` / `NODE_COMBINE_VECTOR` | 5 / 5 | 16 | SVM |
| `ShaderNodeMix` | `MixColorNode`, `MixFloatNode`, `MixVectorNode`, `MixVectorNonUniformNode` by `data_type`/`factor_mode` (`shader.cpp:461-494`) | `NODE_MIX_COLOR`, `_FLOAT`, `_VECTOR`, `_VECTOR_NON_UNIFORM` | 6 each | 16b (`burst/v1x-mixmaprange`: needs `export._node_spec` to pick the type from parameters) | SVM |
| `ShaderNodeMapRange` | `MapRangeNode` / `VectorMapRangeNode` by `data_type` (`shader.cpp:518-532`) | `NODE_MAP_RANGE`, `NODE_VECTOR_MAP_RANGE` | 6 / 6 | 16b | SVM |
| `ShaderNodeMixRGB` (Mix (Legacy)) | `MixNode` (`mix`, `shader.cpp:461-466`) | `NODE_MIX` (case present) | 6 | 21 | done (21; golden gaps: Overlay 2.00, Add with Clamp 1.25 band units) |
| `ShaderNodeRGBToBW` | `RGBToBWNode` (`rgb_to_bw`) | `NODE_CONVERT` | 0 | 17 | SVM |
| `ShaderNodeBlackbody` | `BlackbodyNode` (`blackbody`) | `NODE_BLACKBODY` | 0 | 17 | SVM |
| `ShaderNodeWavelength` | `WavelengthNode` (`wavelength`) | `NODE_WAVELENGTH` | 0 | 17 | SVM |
| `ShaderNodeVectorRotate` | `VectorRotateNode` (`vector_rotate`) | `NODE_VECTOR_ROTATE` | 0 | 17 | SVM |
| `ShaderNodeVectorTransform` | `VectorTransformNode` (`vector_transform`) | `NODE_VECTOR_TRANSFORM` | 4 | 17 defers it | SVM, but blocked: the refusal example of `src/test/test_cycles_svm_unsupported.cpp:115`, `:241` and `test_cycles_shader_manager.cpp:664` (batch 17's card); needs a ruling |
| `ShaderNodeNormal` | `NormalNode` (`normal`) | `NODE_NORMAL` (`kernel/svm/normal.h`, vendored by 21) | 4 | 21 | done (21) |
| `ShaderNodeRadialTiling` | `RadialTilingNode` (`radial_tiling`) | `NODE_RADIAL_TILING` (`kernel/svm/radial_tiling.h`, vendored by 21) | 4 | 21 | done (21; golden gap: 1.50 band units) |
| `ShaderNodeBump` | `BumpNode` (`bump`) | `NODE_SET_BUMP` | 5 | 19 | kernel (`sd->dP`, D8) |
| `ShaderNodeNormalMap` | `NormalMapNode` (`normal_map`) | `NODE_NORMAL_MAP` | 0 | 19 | SVM (object/world spaces); tangent space needs UV tangents |
| `ShaderNodeDisplacement` | `DisplacementNode` (`displacement`) | `NODE_DISPLACEMENT` | 0 | 19 | SVM (as bump) |
| `ShaderNodeVectorDisplacement` | `VectorDisplacementNode` (`vector_displacement`) | `NODE_VECTOR_DISPLACEMENT` | 0 | 19 excludes it | **kernel**: the UV tangent attribute (batch 19's card) |

### Inputs

| Blender idname | Cycles class (type) | SVM | vend. | row / in flight | category |
|---|---|---|---|---|---|
| `ShaderNodeValue` | `ValueNode` (`value`) | `NODE_VALUE_F` | 5 | N1 | done |
| `ShaderNodeRGB` | `ColorNode` (`color`) | `NODE_VALUE_V` | 5 | N1 | done |
| `ShaderNodeTexCoord` | `TextureCoordinateNode` (`texture_coordinate`) | `NODE_TEX_COORD`, `NODE_GEOMETRY`, `NODE_ATTR` | 6 | B8/N6 | done |
| `ShaderNodeNewGeometry` | `GeometryNode` (`geometry`) | `NODE_GEOMETRY`, `NODE_ATTR`, `NODE_LIGHT_PATH` (Backfacing) | 6 | 15 | SVM (Backfacing: kernel, `NODE_LIGHT_PATH` unsupported) |
| `ShaderNodeFresnel` | `FresnelNode` (`fresnel`) | `NODE_FRESNEL` | 0 | 18 | SVM |
| `ShaderNodeLayerWeight` | `LayerWeightNode` (`layer_weight`) | `NODE_LAYER_WEIGHT` | 0 | 18 | SVM |
| `ShaderNodeObjectInfo` | `ObjectInfoNode` (`object_info`) | `NODE_OBJECT_INFO` | 0 | 18 | SVM (Location); the rest needs object data |
| `ShaderNodeCameraData` | `CameraNode` (`camera_info`) | `NODE_CAMERA` | 0 | 18 | SVM |
| `ShaderNodeLightPath` | `LightPathNode` (`light_path`) | `NODE_LIGHT_PATH` | 0 | 18 maps it and defers it | **kernel**: path state (ray type, depths); the "unsupported" example of several tests |
| `ShaderNodeAttribute` | `AttributeNode` (`attribute`) | `NODE_ATTR` | 7 | 20 | SVM for standard names; named attributes need a binding change (A20-1) |
| `ShaderNodeUVMap` | `UVMapNode` (`uvmap`) | `NODE_ATTR`, `NODE_TEX_COORD` | 0 | 20 | SVM |
| `ShaderNodeVertexColor` (Color Attribute) | `VertexColorNode` (`vertex_color`) | `NODE_VERTEX_COLOR` | 0 | 20 (card scope) | **kernel**: colour attributes are not synced |
| `ShaderNodeTangent` | `TangentNode` (`tangent`) | `NODE_TANGENT` | 0 | 19 | SVM (Radial); UV Map needs UV tangents |
| `ShaderNodeLightFalloff` | `LightFalloffNode` (`light_falloff`) | `NODE_LIGHT_FALLOFF` (`kernel/svm/light_path.h`, vendored by 21) | 4 | 21 | done (21; reads `sd->ray_length`, `src/painterly/kernel/svm/shader_data.h:66`; golden gap: Painterly measures it from the camera, Cycles from the near clip plane) |
| `ShaderNodeHairInfo` (Curves Info) | `HairInfoNode` (`hair_info`) | `NODE_HAIR_INFO`, `NODE_ATTR` | 5 | 21 | done (21; constant on meshes: `PRIMITIVE_CURVE` never set, curve attributes not found; export and doctest only) |
| `ShaderNodePointInfo` | `PointInfoNode` (`point_info`) | `NODE_POINT_INFO`, `NODE_ATTR` | 5 | 21 | done (21; constant on meshes; export and doctest only) |
| `ShaderNodeVolumeInfo` | `VolumeInfoNode` (`volume_info`): expands into `AttributeNode`s (`shader_nodes.cpp:5105-5134`), no SVM of its own | 6 | 21 | done (21; constant zero on meshes; export and doctest only) |
| `ShaderNodeParticleInfo` | `ParticleInfoNode` (`particle_info`) | `NODE_PARTICLE_INFO` | 0 | none | **kernel**: `kernel_data_fetch(particles, ...)`; Painterly syncs no particle table |
| `ShaderNodeWireframe` | `WireframeNode` (`wireframe`) | `NODE_WIREFRAME` | 0 | none | **kernel**: triangle vertices (`triangle_vertices`), and ray differentials for Pixel Size (`shader_data.h:46-49`; batch 18's card) |
| `ShaderNodeWavelength` | see converters | | | 17 | |
| `ShaderNodeAmbientOcclusion` | `AmbientOcclusionNode` (`ambient_occlusion`) | `NODE_AMBIENT_OCCLUSION` | 0 | none | **kernel**: ray tracing (`KERNEL_FEATURE_NODE_RAYTRACE`) |
| `ShaderNodeBevel` | `BevelNode` (`bevel`) | `NODE_BEVEL` | 0 | none | **kernel**: ray tracing |
| `ShaderNodeRaycast` | `RaycastNode` (`raycast`) | `NODE_RAYCAST`, `NODE_ATTR` | 0 | none | **kernel**: ray tracing |
| `GeometryNodeInputSceneTime` (Scene Time) | `SceneTimeNode` (`scene_time`) | `NODE_SCENE_TIME` (`kernel/svm/scene_time.h`) | 0 | none | **kernel**: `kernel_data.scene_time` (time, frame) is written by Cycles' scene update, which the shim has no equivalent of; and the node's `poll` refuses shader trees |

## Summary

- 99 creatable `ShaderNode` classes plus Scene Time. `v1x` has 21 rows (the two outputs and 19 nodes). Batches 13-20
  and 16b claim 35 more nodes as rows (13: 3, 14: 5, 15: 2, 16: 9, 16b: 2, 17: 4, 18: 4, 19: 4, 20: 2) and map three
  without a row (Vector Transform in 17, Light Path in 18, Color Attribute in 20). Batch 21 takes the 10 SVM nodes
  nobody claims (Float Curve, Vector Curves, Mix (Legacy), Normal, Radial Tiling, Gabor Texture, Light Falloff,
  Curves Info, Point Info, Volume Info), subject to what its preconditions find.
  It landed nine of them; Vector Curves waits for a contract amendment (`NODES-batch-21.md`, "Results").
- Kernel-needed and unclaimed: Sky Texture, IES Texture, Ambient Occlusion, Bevel, Raycast, Wireframe, Particle Info,
  Scene Time, Color Attribute (batch 20's open part), Vector Displacement, Light Path (batch 18 defers it), Vector
  Transform (batch 17 defers it), AOV Output, Light Output.
- Closures without rows (13): Metallic, Toon, Sheen, Translucent, Ray Portal, Subsurface Scattering, Hair, Principled
  Hair, Holdout and the four volume nodes; all wait for `V1X-closures.md`'s decisions.
- Not Cycles (5): Specular BSDF, Shader to RGB, Line Style Output, UV Along Stroke, Squeeze Value.
