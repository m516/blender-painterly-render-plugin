#!/usr/bin/env bash
# Renders the showcase scenes x 3 modes x seeds 1..N at 64 passes/samples into $OUT (default out/showcase).
# usage: run_showcase.sh <scene> [nseeds]
PY=/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin/.venv/bin/python
OUT=${OUT:-/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221/showcase}
mkdir -p "$OUT"; cd "$(dirname "$0")"
for mode in painterly-smallpaint painterly-cycles cycles; do
  for s in $(seq 1 ${2:-12}); do
    f=$(printf "%s/%s__%s__s%02d.png" "$OUT" "$1" "$mode" "$s")
    [ -f "${f%.png}.npy" ] || $PY -I showcase_seeded.py "$1" "$mode" --passes 64 --samples 64 --seed "$s" --out "$f" | grep -v '^showcase: stats'
  done
done
