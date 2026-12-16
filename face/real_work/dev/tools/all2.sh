cd /d/galaxy_toyota_bot/face/real_work/dev/tools; export PYTHONIOENCODING=utf-8; P=D:/musetalk/.venv/Scripts/python.exe
until grep -q "sw_h pict" dev_sw5.scan.log 2>/dev/null; do read -t 5 < <(sleep 5); done
for a in "c390 390 760" "c600 600 540" "c900 900 760" "c231 231 285 mini" "c150 150 190 mini"; do node cuts.mjs $a > ${a%% *}.log 2>&1; $P cuts.py ${a%% *} >> ${a%% *}.log 2>&1; done; echo d > cuts.done
