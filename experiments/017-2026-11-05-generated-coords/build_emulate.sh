#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# EXP-017: build emulate.cpp twice, into out/:
#   emulate_ours     against our prebuilt static Embree 4.4.1 (.cache/embree-prebuilt-gcc16), namespace painterly_embree;
#   emulate_blender  against Blender 5.2.2's libembree4.so.4, with the same headers and the API namespace switched off
#                    (a copy of rtcore_config.h in out/, never the install's own file).
# Both with -O2 -ffp-contract=off; the emulator's own arithmetic is only I/O, the hits are Embree's.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN=/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin
EMBREE="$MAIN/.cache/embree-prebuilt-gcc16/install"
BLENDER_LIB="$MAIN/.cache/blender/blender-5.2.2-linux-x64/lib"
OUT="$HERE/out"
mkdir -p "$OUT"
FLAGS=(-std=c++17 -O2 -ffp-contract=off)

L="$EMBREE/lib64"
g++ "${FLAGS[@]}" -I"$EMBREE/include" "$HERE/emulate.cpp" -o "$OUT/emulate_ours" \
  "$L/libpainterly_embree.a" "$L/libembree_avx2.a" "$L/libembree_avx.a" "$L/libembree_sse42.a" \
  "$L/liblexers.a" "$L/libmath.a" "$L/libsimd.a" "$L/libsys.a" "$L/libtasking.a" \
  "$L/libpainterly_embree.a" "$L/libembree_avx2.a" "$L/libembree_avx.a" "$L/libembree_sse42.a" \
  "$L/libsys.a" "$L/libtasking.a" -lpthread -ldl

INC="$OUT/embree-include-blender"
rm -rf "$INC"
mkdir -p "$INC"
cp -r "$EMBREE/include/embree4" "$INC/"
sed -i -e 's/^#define EMBREE_API_NAMESPACE$/\/* EXP-017: no API namespace (Blender'"'"'s library) *\//' \
  -e 's/^#define EMBREE_STATIC_LIB$/\/* EXP-017: shared library *\//' "$INC/embree4/rtcore_config.h"
g++ "${FLAGS[@]}" -I"$INC" "$HERE/emulate.cpp" -o "$OUT/emulate_blender" \
  -L"$BLENDER_LIB" -l:libembree4.so.4 -Wl,-rpath,"$BLENDER_LIB"
echo "build_emulate: built $OUT/emulate_ours and $OUT/emulate_blender"
