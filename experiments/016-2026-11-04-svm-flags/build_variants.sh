#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# EXP-016: build the extension variants P0, P1 and P2 and install each into its own fresh Blender profile.
#
# Usage, from the repository root (the worktree the experiment runs in):
#   bash experiments/016-2026-11-04-svm-flags/build_variants.sh [P0 P1 P2]
#
# For each variant <v>:
#   1. apply build-<v>.patch to the checkout (P0's patch is empty: today's flags);
#   2. build the extension zip through the host wrapper (`make extension`), with the wheel's CMake build in the
#      throwaway directory build/exp016-<v> (BUILD_DIR, and SKBUILD_BUILD_DIR for scikit-build-core, which otherwise
#      reuses build/{wheel_tag} across variants); the directory is removed first, so nothing is reused;
#   3. revert the patch;
#   4. copy the zip to out/<v>/, record the compile flags of the SVM's translation unit (path_trace.cpp) from the
#      build's compile_commands.json or build.ninja, and the sha256 of the zip and of the built _painterly module;
#   5. install the zip into a new, empty Blender profile out/<v>/profile (BLENDER_USER_RESOURCES), under the same
#      build-slot loop as the host wrapper.
#
# Knobs (environment): MAKE_WRAPPER (the host wrapper), BLENDER (the executable), PAINTERLY_SLOTS (slot count, as
# the wrapper reads it).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(git -C "$HERE" rev-parse --show-toplevel)"
MAIN=/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin
MAKE_WRAPPER="${MAKE_WRAPPER:-$MAIN/.tmp/haiku/make.sh}"
BLENDER="${BLENDER:-$MAIN/.cache/blender/blender-5.2.2-linux-x64/blender}"
OUT="$HERE/out"
VARIANTS=("$@")
[ ${#VARIANTS[@]} -gt 0 ] || VARIANTS=(P0 P1 P2)
# The one file the patches change; reverted after each build.
PATCHED=cmake/painterly_embree_config.cmake

# The host wrapper's slot loop (make.sh), for the Blender calls that do not go through make.
with_slot() {
  local slots="${PAINTERLY_SLOTS:-2}" slotdir=/home/ai/.cache/painterly-slots i
  mkdir -p "$slotdir"
  while :; do
    for i in $(seq 0 $((slots - 1))); do
      exec 9>"$slotdir/slot$i"
      if flock -n 9; then break 2; fi
      exec 9>&-
    done
    sleep 5
  done
  nice -n 10 ionice -c3 flock -s /home/ai/.cache/adp/gpu.lock "$@"
  local status=$?
  exec 9>&-
  return $status
}

cd "$ROOT"
git diff --quiet -- "$PATCHED" || { echo "build_variants: $PATCHED has local changes" >&2; exit 1; }

for v in "${VARIANTS[@]}"; do
  patch="$HERE/build-$v.patch"
  build_dir="build/exp016-$v"
  dest="$OUT/$v"
  echo "== $v: patch $(basename "$patch") ($(wc -l <"$patch") lines), build dir $build_dir" >&2
  rm -rf "$build_dir" "$dest"
  mkdir -p "$dest"
  [ -s "$patch" ] && git apply "$patch"
  set +e
  BUILD_DIR="$build_dir" SKBUILD_BUILD_DIR="$build_dir" bash "$MAKE_WRAPPER" extension >"$dest/build.log" 2>&1
  status=$?
  set -e
  git checkout -- "$PATCHED"
  if [ $status -ne 0 ]; then
    echo "build_variants: $v's build failed (status $status); see $dest/build.log" >&2
    exit $status
  fi
  zip="$(cat build/extension/zip_path.txt)"
  cp "$zip" "$dest/"
  # The flags of the translation unit that header-includes the vendored SVM.
  if [ -f "$build_dir/compile_commands.json" ]; then
    grep -o '"command": "[^"]*path_trace.cpp[^"]*"' "$build_dir/compile_commands.json" >"$dest/flags.txt" || true
  fi
  if [ ! -s "$dest/flags.txt" ]; then
    grep -A3 'build [^:]*path_trace.cpp.o:' "$build_dir/build.ninja" >"$dest/flags.txt" || true
  fi
  so="$(find "$build_dir" -name '_painterly*.so' -print -quit)"
  sha256sum "$dest"/*.zip "$so" >"$dest/sha256.txt"
  profile="$dest/profile"
  mkdir -p "$profile"
  BLENDER_USER_RESOURCES="$profile" with_slot "$BLENDER" --command extension install-file -r user_default \
    -e "$dest/$(basename "$zip")" >"$dest/install.log" 2>&1
  echo "== $v: installed into $profile" >&2
done
