# NODES batch 31, step 4: blocked at the Raycast svm_case (proposal for a ruling)

Written by the step-4 worker on 2026-11-17 on branch task/nb31 (base `b2c891e`, the step-3 shim commit). Step 4 is
"If GO: vendor raycast.h and the RaycastNode, add the case and the row". No vendored file, case or row is committed
here: the step stopped at its first vendoring command that the tool refuses, and the partial `add` was reverted.

## What happened

- `tools/vendor_sync.py add kernel/svm/raycast.h` succeeds (sync added it). `closure kernel/svm/raycast.h` lists two
  missing includes that are pre-existing (`guardedalloc/MEM_guardedalloc.h` in util/guarded_allocator.h, `atomic_ops.h`
  in util/atomic.h). Not caused by this card.
- `tools/vendor_sync.py add-fragment kernel/svm/svm.h svm_case NODE_RAYCAST` is refused:
  `svm_case NODE_RAYCAST lies inside a preprocessor conditional`.
- Cause, verified: upstream `kernel/svm/svm.h:566` opens `#ifdef __SHADER_RAYTRACE__`, which holds
  `NODE_BEVEL` (:567), `NODE_AMBIENT_OCCLUSION` (:571), `NODE_RAYCAST` (:575-580) and closes at `#endif` (:581).
  `_fragment` (`tools/vendor_sync.py:1069-1072`) refuses any fragment whose first line or the line after its last is
  inside a conditional. Batch 21's `NODE_HAIR_INFO` worked only because its own `#if defined(__HAIR__)` wraps that one
  case (`svm.h:406-410`, `upstream_lines` [406, 410]).
- The only span the tool accepts over this block is `svm.h:566-581`. It would also put `NODE_BEVEL` and
  `NODE_AMBIENT_OCCLUSION` (card 30) into the generated switch, and their evaluators (`svm_node_bevel`, `svm_node_ao`)
  are not vendored. That is not a usable fragment.
- Hand-editing `third_party/cycles` is forbidden, so there is no sanctioned way to get the `NODE_RAYCAST` case into
  the switch today.

## Corrections to the probe `.tmp/haiku/plan/nb31-probe.txt`

- Section (c), "Storage": `ShaderDataTinyStorage` is present in the vendored `kernel/types.h:1101-1116`. On the CPU it
  is `using ShaderDataTinyStorage = ShaderData;` and `AS_SHADER_DATA(x)` is a cast. The probe read the upstream
  comment lines, not the vendored code. The shim does not need a replacement type.

## Still open from the step-3 shim (b2c891e)

- `raycast.h` includes `kernel/bvh/bvh.h`, `kernel/geom/shader_data.h` and `kernel/integrator/path_state.h`. None is
  in the vendored tree, and `src/cycles/shim/` (which precedes `third_party/cycles` on the include path,
  `src/cycles/CMakeLists.txt`) has no such files. The vendored `raycast.h` cannot compile until shims exist: a
  `kernel/bvh/bvh.h` that includes `painterly/kernel/bvh/raytrace_shim.h`, a `kernel/geom/shader_data.h` that includes
  `painterly/kernel/svm/shader_data.h`, and a `kernel/integrator/path_state.h` that includes
  `painterly/kernel/integrator/path_state.h`. `kernel/sample/mapping.h` is vendored.
- `bvh_layout` is still `BVH_LAYOUT_NONE`, so `raycast.h:40` returns no hit for every ray. The shim commit's message
  records this. It has to be set in `src/painterly/scene/device_scene.cpp` (next to `cycles_.data.max_closures`).

## Planned vendoring, not run (for the step once a ruling lands)

- `function get_socket_type` and `function get_node_attribute_output_type` (`scene/shader_nodes.cpp:8176-8204`,
  `--params "const RaycastNode::AttributeOutputType attribute_output_type"`). `RaycastNode` uses both.
- `node_define RaycastNode` (`:8206-8223`).
- `member RaycastNode::RaycastNode` (`:8225`, `--params ""`), `member RaycastNode::RaycastNode` (`:8227`,
  `--params "const RaycastNode &other"`), `member RaycastNode::global_attributes` (`:8244`),
  `member RaycastNode::add_output_attribute_socket` (`:8253`), `member RaycastNode::compile` (`:8281`,
  `--params "SVMCompiler &compiler"`) and (`:8328`, `--params "OSLCompiler &compiler"`).
- Already vendored and needed: `AttributeNode::add_named_attribute_request` (VENDORED.toml:2366) and
  `ShaderNode::global_attributes` (`scene/shader_graph.cpp:172`, vendored file). `RaycastNode` is in `scene/shader_nodes.h:1848`.
- `src/cycles/svm_nodes.toml`: add `"painterly/kernel/bvh/raytrace_shim.h"` and then `"kernel/svm/raycast.h"` to
  `includes` after `kernel/svm/normal.h`, and `"NODE_RAYCAST"` to `cases`. Then `tools/gen_svm_switch.py`.
- `node_table.py` row and `test_sync_shader_node_table.py` (74 rows): as the card's step 4.

## Ruling requested (Opus)

Pick one:

1. **Tool rule (recommended).** Let `add-fragment ... svm_case` take a case whose only enclosing conditional is a
   feature macro that Painterly defines unconditionally (`kernel/features.h:131`, `__SHADER_RAYTRACE__`), and emit the
   case without its guard. `NODE_BEVEL`, `NODE_AMBIENT_OCCLUSION` (card 30) and `NODE_RAYCAST` share that block, so card
   30 meets the same refusal.
2. **Card 30 first.** Vendor `NODE_BEVEL` and `NODE_AMBIENT_OCCLUSION` with their evaluators, then the span `svm.h:566-581`
   covers all three.

Until one is chosen, batch 31 stays blocked at step 4 and nothing in `third_party/` changes.
