# bash install_live.sh : puts the "real" Neha (face/real_work/dev) live. Undo: copy the two *.bak_20261216_real files back.
set -e
R=/d/galaxy_toyota_bot; D=$R/face/real_work/dev; W=$R/human_bot/web
CL=$R/face/assets_red/prepared/clips_neha_lp; M=$R/face/assets_red/path_b/mouths
cp -n $W/split_hg.js $W/split_hg.js.bak_20261216_real
cp -n $W/split_expr.js $W/split_expr.js.bak_20261216_real
# her looks: the dev copy (with the WebGL hooks) plus today's insurance words
cp $D/split_expr.js $D/tools/split_expr.merged.js
node $D/tools/ins_patch.mjs $D/tools/split_expr.merged.js
node --check $D/tools/split_expr.merged.js
for f in split_hg.js split_real.js lips.js lips_adapter.js; do node --check $D/$f; done
grep -q "const NOD" $D/split_hg.js
# data first, split_hg.js last: it asks for the others
cp $D/hg_real.json $D/hg_heads.json $CL/
cp $D/hg_blink.webp $D/neha_lips.json $D/neha_mouths_hd.webp $D/neha_mouths_lo.webp $M/
cp $D/lips.js $D/lips_adapter.js $D/split_real.js $W/
cp $D/tools/split_expr.merged.js $W/split_expr.js
cp $D/split_hg.js $W/split_hg.js
echo installed $(date +%H:%M:%S)
