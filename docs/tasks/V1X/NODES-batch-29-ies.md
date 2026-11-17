# V1X-NODES batch 29: IES Texture

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 220 lines; prerequisite: a binding revision.

## Scope

`ShaderNodeTexIES`, Cycles `IESLightNode` (`ies_light`, `scene/shader_nodes.cpp:1406-1500`).

## What Cycles does

- `blender/shader.cpp:1115-1131`: `mode` EXTERNAL reads `filepath` (made absolute), INTERNAL takes a Text datablock's
  content. Inputs `Vector` (default: the normal), `Strength` (1); output `Fac`.
- `IESLightNode::compile` (`:1460-1478`) gets a slot from `LightManager::add_ies` / `add_ies_from_file`
  (`scene/light.cpp:1533-1560`), which parses the IES text and stores a table in `dscene->ies_lights`. `svm_node_ies`
  (`kernel/svm/ies.h:14-35`) reads it with `kernel_ies_interp` (`kernel/util/ies.h:58-`): `v_angle = acos(-v.z)`,
  `h_angle = atan2(v.x, v.y) + pi`.

## Prerequisite: steward binding

Painterly has no IES slot. The add-on must pass the IES text (or the parsed candela table) to the core and the
shim must hold `dscene->ies_lights`. That is a CONTRACT change (`_painterly.pyi`), so it is Opus's. **Proposed
amendment** (write it in `docs/proposals/binding-revision-ies.md`; Opus applies it): `Scene.add_ies(text: str) -> int`
returning the slot, parsed by the vendored `IESFile` (`util/ies.cpp`, `scene/light.cpp:1551-1600`); the node's `slot`
parameter is that int (the node table's getter calls `add_ies` through the export path as images do: `_export_images`).

## Steps (after the steward step)

1. Vendor `kernel/svm/ies.h`, `kernel/util/ies.h`, `util/ies.cpp` and the `IESLightNode` fragments through `vendor_sync.py`;
   `NODE_IES` case.
2. Row `ShaderNodeTexIES`: inputs `Vector`, `Strength`, output `Fac`; the getter reads the Text datablock or the file
   and calls the binding; two nodes with the same file share one slot.
3. Add-on: an unreadable external file warns once and the slot is the "empty" IES (Cycles logs a parsing error and uses
   a zero table: quote `light.cpp:1551-1600`).

## Tests, goldens, mutations

- Export: external and internal modes; a shared slot; a missing file.
- Doctest: `svm_node_ies` against `kernel_ies_interp` for a small IES table (a fixture text under `tests/data/`, licence
  free: write one by hand), 8 directions.
- Goldens: Strength 1 on a plane's Color from Generated as the `Vector`, with the fixture IES; compare under the band.
- Mutations: swap `h_angle` and `v_angle`; drop the `+ pi`; skip the Strength multiplication.
