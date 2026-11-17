# V1X-VIEWPORTEDITS: incremental viewport edits with `set_object_transform` and `remove_object` (R10)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 4 hours, about 330 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R10;
`docs/tasks/V1X/VIEWPORT-interactive-viewport.md` ("A persistent core scene", "Proposed steward changes" 1);
`docs/proposals/binding-revision-1.md`.

## Goal

Today a depsgraph update with `is_updated_transform` rebuilds the whole scene (`clear()`, every mesh and shader). With
`Scene.set_object_transform(object, object_to_world)` and `Scene.remove_object(object)` the viewport maps a move of an
instance to one call and a deletion to one call. A rebuild remains for geometry and shading changes. The image after an
incremental edit equals the image after a full rebuild (bit equality, SPEC §3).

## Read first

- `src/blender/addon/viewport.py` (`ViewportSession.update`, `_rebuild`, `needs_rebuild`, `sync_key`),
  `src/blender/addon/sync/__init__.py` (`sync_content`, and which tables map a Blender object to a core object index),
  `src/blender/addon/sync/geometry.py`, `tests/blender/test_viewport.py`.
- `src/painterly/scene/scene.{h,cpp}` (`add_object`, the object list, mutex), `src/painterly/scene/device_scene.cpp`
  (the object arrays and BVH: how a transform change reaches Embree), `src/painterly/bvh/embree.{h,cpp}` (instances),
  `src/blender/python.cpp` (the stubs).

## Create / Modify

- Modify: `src/painterly/scene/scene.{h,cpp}`, `src/painterly/scene/object.h` (a `removed` flag), `src/painterly/scene/device_scene.cpp`
  (skip removed objects in the object arrays and the BVH; keep their index slots so no other index moves),
  `src/painterly/bvh/embree.cpp` only if instances cannot skip a removed object without it, `src/blender/python.cpp`
  (implement both stubs: `ValueError` for an unknown or removed index, the add_object matrix shapes),
  `src/blender/addon/viewport.py`, `src/blender/addon/sync/__init__.py` (record the per-object core index table and
  object-instance keys), `src/test/test_scene.cpp`, `tests/blender/test_viewport.py`.
- Create: `src/test/test_scene_edit.cpp` (registered in `src/test/CMakeLists.txt`).
- Do not touch: `_painterly.pyi`, `third_party/`, the oracle, `docs/spec.md`.

## Steps

1. Preconditions (quote): how `device_update` builds the BVH from the object list; how the viewport classifies an
   update (`needs_rebuild`); the mutex rule (SPEC card CORE-2: every mutator takes the scene's mutex).
2. Core: `set_object_transform` replaces `object_to_world` (3x4 or 4x4, validated like `add_object`) and marks the scene
   dirty for the next `device_update`; `remove_object` sets `removed` (an object removed twice is a `ValueError`). A removed
   object is not intersected, not counted in `object_id` buffers, and its index is never reused: `add_object` after a
   removal returns the next unused index. Both take the scene mutex.
3. Viewport: a depsgraph update that has `is_updated_transform` only, on object instances already synced, calls
   `set_object_transform` for each (and recomputes nothing else); a deleted instance calls `remove_object`; geometry,
   shading and settings changes still rebuild. A new object still rebuilds (the table has no key for it). The restart
   rule is unchanged (cancel, wait, start).
4. Doctests (`test_scene_edit.cpp`): a render after `set_object_transform` equals a render of a scene built with that
   transform from the start (bit equality); after `remove_object` it equals a scene built without the object; indices of
   the remaining objects and `object_id` are unchanged; the error cases; `clear()` resets the removed list.
5. Python tests (`test_viewport.py`): a transform-only update does not call `clear()` (count the calls with a spy on the
   scene) and the drawn pixels equal a fresh `film_rgba` of the moved scene; a deletion likewise; a geometry update
   still rebuilds; a selection-only update changes nothing.
6. Mutations (scratch copies; each fails): the transform applied to the wrong index; a removed object still intersected;
   a removed index reused; the viewport calling `clear()` on a transform update.
7. `make.sh check test-blender vendor-check audit`.

## Acceptance

1. All targets exit 0; F12 tests unchanged. 2. Doctests and Python tests pass; mutants fail. 3. Gate green for the
committed HEAD.

## Prerequisites

`steward: binding`. Order hint: after V1X-CAMCLIP (both edit `viewport.py`).

## Commit

`V1X-VIEWPORTEDITS: incremental viewport edits with set_object_transform and remove_object (R10)`.
