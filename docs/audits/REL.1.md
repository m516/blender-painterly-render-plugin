# REL.1 — The v1.0 release review, part 1: licences, release automation, user documentation

Auditors: three read-only Claude Haiku readers (licences and notices, the release automation, the user documentation),
each in its own detached checkout of `99553f2`. Three more Haiku agents verified each reader's findings and re-ran
their evidence where they could (13 confirmed, 7 partly, 1 refuted). This is part 1 of PLAN M8.9, run on 2026-11-04,
in parallel with the M6b review fixes. Part 2 (every milestone's blocking fix-ups landed, the dry-run tag's workflow
run) follows when those land.

## Verdict

The extension installs, validates (`blender --command extension validate`) and renders from a fresh profile. The release
tooling works end to end on fake inputs:
- `release.py plan` classifies tags correctly;
- `release.py package` builds and verifies all five assets;
- `repo_index` generate, verify and check-urls pass against Blender 5.2.2's own server-generate output.

No finding makes the release uninstallable. The licence findings must be closed before the tag: v1.0 ships compiled
Embree and the GCC runtime, and copies smallpaint expressions into the kernel, and the notices do not cover all of it.
One question needs Micah: the licence of the smallpaint GUI port (LICENCES-5).

## Findings

| ID | Severity | Finding | Where |
|---|---|---|---|
| LICENCES-1 | Medium | The GPL source tarball is `git archive HEAD`; the Embree source statically linked into `_painterly` is fetched at build time and not in it. The release notes name the pin; `docs/install.md:6` says "complete source". | tools/release.py:345-422 |
| LICENCES-2, WORKFLOWS-1 | Medium | Embree is pinned by the tag `v4.4.1` (commit `f590db83ef6559387df7f6d8725c34fb7acf851d` locally), not a commit; the CI cache key hashes only the cmake file. | cmake/painterly_embree.cmake:42-43, wheels.yml:47,52, ci.yml:59,64 |
| LICENCES-3 | Medium | smallpaint-derived expressions in the shipped kernel (camera.h, sampler.h, bounce.h, smallpaint.h) are not in the smallpaint MIT notice row. | THIRD_PARTY_NOTICES.md row 1 |
| LICENCES-4 | Medium | libstdc++ and libgcc are statically linked (`-static-libstdc++ -static-libgcc`); no notice names them or ships the GCC Runtime Library Exception. | src/blender/CMakeLists.txt:27 |
| LICENCES-5 | Medium | The GUI port (Michael Oppitz) has no licence statement in its sources. `LICENSES/MIT-smallpaint.txt` asserts "Copyright (c) Michael Oppitz (GUI port)" under MIT with no source; the GUI archive came from the project owner without an upstream URL. | third_party/smallpaint/README.md:12-18 |
| LICENCES-6 | Low | `src/cycles/shim/util/colorspace.h` (Apache-2.0, modified) is the one modified shim file missing from the Cycles row's list. | THIRD_PARTY_NOTICES.md |
| LICENCES-7 | Low | 10 source files (9 tools, `src/app/smallpaint_oracle.cpp`) and 14 CMake/TOML files have no SPDX header; the header test covers only src/test and src/blender. | tests/core/test_cpp_file_headers.py:19-27 |
| LICENCES-8 | Low | README names `VENDORED.md` (it is `VENDORED.toml`); the notices row does not say that `third_party/cycles/fragments/` are slices of the Apache-2.0 files. | README.md:31 |
| WORKFLOWS-2 | Low | The zips are staged from the working tree, the source tarball from `git archive HEAD`; a dirty tree passes both checks. | tools/build_extension.py:305-306 |
| WORKFLOWS-3 | Low | release.yml's header says a dry run skips only publish; pages-check and pages skip too. | release.yml:3-4 |
| WORKFLOWS-4 | Low | publish makes the Release Latest before check-urls runs; the recovery (re-run the failed pages-check job) is undocumented. | release.yml:228-276 |
| WORKFLOWS-5 | Low | Blender's download is checked only against a checksum file from the same origin; no digest is pinned. | tools/fetch_blender.py:9-13 |
| WORKFLOWS-6 | Low | The 0.1.0 → 1.0.0 bump is documented in T8.1 but scheduled nowhere; `release.py plan --tag v1.0.0` rejects the tag until it lands. | pyproject.toml:7, blender_manifest.toml:10, CMakeLists.txt:2 |
| WORKFLOWS-7, DOCS-4 | Medium | README says "pre-alpha" and links `docs/artist-guide.md` (T7.4, deferred past v1.0 by D8) and `tools/gen_node_registry.py`, neither of which exists. | README.md:7, :31-34 |
| WORKFLOWS-8 | Low | A comment about the archive prefix sits above `PAX_COMMENT`. | tools/release.py:86-88 |
| DOCS-1 | Medium | The Smallpaint Reference preset fails on Blender's default 1920×1080 scene ("needs a square image") without saying how to fix it; install.md never mentions the preset. | session.py:143-151 |
| DOCS-2 | Low | The preset's name does not say that it replaces the Blender scene with smallpaint's built-in one (only a checkbox tooltip does). | presets/.../smallpaint_reference.py |
| DOCS-3 | Medium | Warnings say nodes are "not supported before M6", an internal milestone, and give no remedy. | material.py:145-146, :199-201; world.py:58 |
| DOCS-5 | — | Refuted: the release wheel's glibc floor is enforced by manylinux_2_28 and symbol_audit; the host build is not the release. | — |

## Opus's rulings

- LICENCES-1: ship the Embree source at the pinned commit as a sixth release asset
  (`embree-<commit>-source.tar.gz`, verified by sha256 in `release.py verify`). install.md and the release notes say
  exactly what the source assets contain. This is the conservative reading; it costs one asset.
- LICENCES-5: resolved (2026-11-04). Micah named the source: https://users.cg.tuwien.ac.at/zsolnai/gfx/smallpaint/. That page
  offers "Code (with GUI)" (`smallpaint.zip`), records Michael Oppitz's GUI in its changelog, and states "License: The
  source code is under the permissive MIT license". The official download's sha256 (`263e8a5d…6fe68`, fetched
  2026-11-04) equals the GUI archive pinned in `third_party/smallpaint/README.md`, so the vendored GUI files are the
  official MIT download. `LICENSES/MIT-smallpaint.txt` now records this. `third_party/smallpaint/README.md`'s "no upstream
  URL" is stale, but third_party/ is never hand-edited: the notices row carries the URL (M8-FIX-REL1b).

## Filed

- `M8-FIX-REL1a`: LICENCES-1 to -4, -6 to -8, WORKFLOWS-1, -2, -5.
- `M8-FIX-REL1b`: WORKFLOWS-3, -4, -7, -8, DOCS-1 to -4.
- `M8-VERSION`: the 1.0.0 bump (WORKFLOWS-6), one commit, run last before the dry-run tag.
- LICENCES-5: resolved (see Opus's rulings).
