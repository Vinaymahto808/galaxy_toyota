cd /d/galaxy_toyota_bot/face/real_work/dev/tools; bash wait_free.sh || exit 1
for a in 0.06 0.2 0.35 0.5 0.65 0.75; do AT=$a node bow.mjs bw_$a 390 760; done
