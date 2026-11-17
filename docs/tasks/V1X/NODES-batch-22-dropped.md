# V1X-NODES batch 22: nodes Cycles drops (Script, Squeeze Value, Line Style Output, UV Along Stroke, Light Output) and AOV Output

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 2 hours, about 150 lines.

## Why

A node with no row sends the whole material to the constant fallback (`node_table.py:1659-1664`, `material.py:330-346`).
Cycles instead drops only the node: `add_node` returns `nullptr` for it (`blender/shader.cpp:1449-1455`) and its links
go with it, so the consumer keeps its socket default. V1X-HOLDOUT did this for Eevee Specular and Shader to RGB
(`EEVEE_ONLY_NODES`, `node_table.py:61`; `export.py:150-160`, `:235-250`). Six more node types are in the same case:

| idname | Cycles |
|---|---|
| `ShaderNodeScript` | `blender/shader.cpp:878-893`: built only under `WITH_OSL` when `use_osl()`; the SVM has no OSL, so `nullptr` |
| `ShaderNodeSqueeze` | no branch in `add_node` |
| `ShaderNodeOutputLineStyle`, `ShaderNodeUVAlongStroke` | no branch (Freestyle only) |
| `ShaderNodeOutputLight` | no branch; only a light's tree reads it (`:1959`) |
| `ShaderNodeOutputAOV` | `:1180-1185` creates `OutputAOVNode`, which writes an AOV pass (`shader_nodes.cpp:6804-6856`); the surface itself is unchanged. Painterly writes no AOV pass, and `NODE_AOV_START` is in `unsupported` (`svm_nodes.toml:190`) |

## Steps

1. Probe (bpy 5.2.2, `.venv/bin/python -I`): each idname creates in a material tree; inputs and outputs of Script, Squeeze
   (inputs `Value`, `Width`, `Center`; output `Value`).
2. In `node_table.py` add `CYCLES_DROPPED_NODES: Final[Mapping[str, str]]` (idname to warning), like `EEVEE_ONLY_NODES`:
   five "not in Cycles' SVM" warnings (Script's names the OSL cause) and AOV Output's "its AOV pass is not written; the
   surface is unaffected". In `export.py` the three places that test `EEVEE_ONLY_NODES` (`:150`, `:159`, `:251`) test
   the union; `PainterlyUnknownNode` is then not raised for them. Do not touch the unknown-node path for anything else.
3. An AOV Output's inputs (`Color`, `Value`) end at the node, so no link leaves it; the node has no output. Check that
   `reached_nodes` and the deferred-closure messages (`export.py:591`) ignore it.
4. No vendoring, no SVM case, no kernel change.

## Tests

- `tests/blender/test_sync_shader_batch_22.py`: for each of the six: the material exports on the node path (not the
  constant fallback); the node is absent from the exported list; a link from it to a Principled input is dropped and the
  default is used; one warning per node; a node inside a group is dropped too; an unrelated unknown idname (Sky Texture, until
  its card lands) still falls back.
- Guard `test_sync_shader_node_table.py`: `CYCLES_DROPPED_NODES` and `NODE_TABLE` and `EEVEE_ONLY_NODES` are disjoint, and
  every key is a bpy 5.2.2 `ShaderNode` class.
- Golden scenes (`golden_batch_22_scenes.py`): `script_dropped`, `squeeze_dropped` (a Squeeze output linked to a
  Principled `Roughness`, a Color Ramp of Generated on `Base Color` for non-degeneracy), `aov_output_unaffected` (an AOV
  Output fed the ramp, the surface unchanged). Cycles in Blender 5.2.2 builds each without OSL.

## Mutations

Remove one idname from `CYCLES_DROPPED_NODES` (fails the batch test for that node); drop the group case (fails the
group test); let a dropped node export (fails the absent-node test); empty a warning (fails the one-warning test).
