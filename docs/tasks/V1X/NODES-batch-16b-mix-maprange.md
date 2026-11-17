# V1X-N16b: Mix and Map Range (batch 16's two class-picking nodes)

Batch 16 (`NODES-batches-13-15.md`, "Batch 16") landed nine converter rows in 9d45583 and left Mix and Map Range out:
their Cycles class depends on the node's settings, and `export._node_spec` takes the type from the row alone
(`export.py:84-96`). Opus ruled (2026-11-05) that `export.py` joins this card's paths for one change: an optional
`NodeRow` field that picks the Cycles type per node, used by `_node_spec` when present. Rows without it export exactly as
before, which the existing export tests, unchanged, prove. Everything else follows "The pattern every batch follows".

## Blender → Cycles (Blender 5.2.2, `intern/cycles/blender/shader.cpp`)

| Blender node | setting | Cycles class (type name) | members set | cite |
|---|---|---|---|---|
| `ShaderNodeMix` | `data_type` VECTOR, `factor_mode` UNIFORM | `MixVectorNode` (`mix_vector`) | `use_clamp` = `clamp_factor` | `:468-473` |
| `ShaderNodeMix` | `data_type` VECTOR, `factor_mode` NON_UNIFORM | `MixVectorNonUniformNode` (`mix_vector_non_uniform`) | `use_clamp` = `clamp_factor` | `:474-478` |
| `ShaderNodeMix` | `data_type` RGBA | `MixColorNode` (`mix_color`) | `blend_type`, `use_clamp` = `clamp_factor`, `use_clamp_result` = `clamp_result` | `:480-485` |
| `ShaderNodeMix` | `data_type` FLOAT (and ROTATION, which bpy 5.2.2 refuses in a shader tree: "enum ROTATION not found in ('FLOAT', 'VECTOR', 'RGBA')") | `MixFloatNode` (`mix_float`) | `use_clamp` = `clamp_factor` | `:487-491` (the `else`) |
| `ShaderNodeMapRange` | `data_type` FLOAT_VECTOR (`CD_PROP_FLOAT3`) | `VectorMapRangeNode` (`vector_map_range`) | `use_clamp` = `clamp`, `range_type` = `interpolation_type` | `:520-525` |
| `ShaderNodeMapRange` | `data_type` FLOAT | `MapRangeNode` (`map_range`) | `clamp` = `clamp`, `range_type` = `interpolation_type` | `:526-531` |
| `ShaderNodeMixRGB` (legacy, still registered in bpy 5.2.2) | — | `MixNode` (`mix`) | `mix_type` = `blend_type`, `use_clamp` = `use_clamp` | `:461-466` |

Enums: every `blend_type` RNA identifier lowercases onto `MixColorNode.inc`'s and upstream `MixNode`'s NodeEnum names
(`MIX` → `mix`, ..., `SOFT_LIGHT` → `soft_light`), and every `interpolation_type` onto `MapRangeNode.inc`'s
(`LINEAR`, `STEPPED`, `SMOOTHSTEP`, `SMOOTHERSTEP`). Cycles maps them by number (`(NodeMix)storage.blend_type`); the guard
test pins name and number together.

## The export change (the one change Opus allowed in `export.py`)

`NodeRow` gains `cycles_class: Callable[[bpy.types.Node], CyclesClass] | None = None`, where `CyclesClass` is
`(cycles_type, internal_defaults)`. When it is set, `_node_spec` exports its `cycles_type` and appends its
`internal_defaults` to the node's defaults; when it is `None` (every existing row), nothing changes.

`internal_defaults` is needed because of one member, `MapRangeNode`'s `clamp`: it is a `SOCKET_IN_BOOLEAN`
(`MapRangeNode.inc`, "Clamp"), so B6's `add_shader` refuses it as a parameter (`python.cpp:1007-1010`, "is a linkable
input, so it belongs in the defaults"), and Blender has no socket for it (it is the node's `clamp` property), so no
default comes from a socket either. Upstream sets it with `set_clamp(storage.clamp)` (`shader.cpp:528`), and
`MapRangeNode::expand` adds a Clamp node only when it is true (`shader_nodes.cpp:6630-6653`). Blender's default is
`clamp = True` and Cycles' is `false`, so without it every default Map Range would export unclamped. The field stays one
field; the pair is the Opus ruling's `cycles_type_for` with this one extra output. **Open for Opus**: confirm this shape.

Socket names: the row's `inputs`/`outputs` are the union of the classes' sockets (Mix: `Factor`, `A`, `B` → `Result`
for all four classes through the existing `MIX_*` ladder; Map Range: the six float and six vector inputs, `Result` and
`Vector` out). Only available sockets reach the export (`export.py` skips unavailable inputs; `flatten.py:258-261`
drops links of unavailable sockets, as `shader.cpp:1460-1463`, `:1495-1499` do), so each node only ever names its own
class's sockets.

## Vendoring (legacy Mix RGB only)

`MixNode` has 0 entries in `VENDORED.toml`; the other six classes have 6 each (798196d). Through `tools/vendor_sync.py
add-fragment scene/shader_nodes.cpp` only: `node_define MixNode`; `member MixNode::MixNode MixNode::constant_fold
MixNode::is_linear_operation`; `MixNode::compile` with `--params SVMCompiler` and `--params OSLCompiler`. If the unit
does not compile with them, the legacy row is dropped and reported.

`painterly_svm_has_case` (generated `svm_eval_nodes.h:514-528`) is true for `NODE_MIX`, `NODE_MAP_RANGE`,
`NODE_VECTOR_MAP_RANGE`, `NODE_MIX_COLOR`, `NODE_MIX_FLOAT`, `NODE_MIX_VECTOR`, `NODE_MIX_VECTOR_NON_UNIFORM`, and
`src/test/test_cycles_svm_stack_nodes.cpp:254-359` already reaches every one, so no doctest is added.

## Paths

Create: this card; `tests/blender/test_sync_shader_batch_16b.py`; `tests/blender_it/golden_batch_16b_scenes.py`;
`tests/blender_it/test_golden_batch_16b.py`. Modify: `src/blender/addon/sync/shader/node_table.py`,
`src/blender/addon/sync/shader/export.py` (the one change), `tests/blender/test_sync_shader_node_table.py` (guard),
`tests/blender_it/golden_scenes.py` (registration); `third_party/cycles/` and `VENDORED.toml` through `vendor_sync.py`
only.

## Probe findings (bpy 5.2.2)

- `node.inputs[name]` finds only available sockets (a KeyError for Map Range's `Steps` outside STEPPED), so the golden
  scenes look sockets up by identifier.
- A fresh Mix stores `Factor_Float` = 1.0 and `Factor_Vector` = (0.5, 0.5, 0.5); a fresh Map Range `clamp` = True.
- The core's `add_shader` accepts every class's export, legacy `mix` included (MixNode compiles after the vendoring).

## Tests

- Export: every `data_type` × `factor_mode` of Mix, every `blend_type`, `clamp_factor` and `clamp_result` on and off;
  every Map Range `data_type` × `interpolation_type` (STEPPED exports `Steps`/`Steps_FLOAT3`, the others do not), `clamp`
  on and off; Mix RGB's every `blend_type` and `use_clamp`. Exact literals.
- Golden scenes (emission plane, Generated-driven, radiance ≤ 0.9921875, every channel varying, band 2^-30): Mix float,
  vector uniform, vector non-uniform, a colour scene per blend family that stays in the domain; Map Range float per
  interpolation and clamp, vector per interpolation; Mix RGB. Misses go to the commit's golden-gap table.
- Mutations, in scratch copies only: per row a type-picking mutant, a getter mutant, an enum mutant, a socket mutant.

## Commit

`V1X-N16b: Mix and Map Range`.
