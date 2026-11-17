#!/usr/bin/env bash
# usage: [PASSES=n] [SEEDS=list] run_job.sh <scene> <variant> <bounce> <chain> [ENV=val ...]   (seeds 1-8, 64 passes)
D=/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221/diag
BL=/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin/.cache/blender/blender-5.2.2-linux-x64/blender
scene=$1; var=$2; bounce=$3; chain=$4; shift 4
out=$D/out/$scene/$var; mkdir -p $out
prof=$D/profiles/$scene-$var; [ -d $prof ] || { mkdir -p $D/profiles; cp -a $D/profile0 $prof; }
env "$@" BLENDER_USER_RESOURCES=$prof $BL -b --factory-startup --disable-autoexec --python-exit-code 1 --python $D/work/render_painterly.py -- \
  --blend $D/scenes/$scene.blend --out-dir $out --seeds ${SEEDS:-1,2,3,4,5,6,7,8} --passes ${PASSES:-64} --threads 8 --chain $chain --bounce $bounce > $D/out/$scene-$var.log 2>&1
rm -rf $prof
echo "done $scene $var"
