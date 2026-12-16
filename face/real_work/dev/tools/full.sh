cd /d/galaxy_toyota_bot/face/real_work/dev/tools; export PYTHONIOENCODING=utf-8
until grep -q "sw_h pict" dev_sw6.scan.log 2>/dev/null; do read -t 5 < <(sleep 5); done
bash wait_free.sh; cd ../../test; node run.mjs dev_full2 --dev > ../dev/tools/full2.log 2>&1; venv/Scripts/python.exe ../dev/tools/turnstat.py runs/dev_full2 2>&1 | grep "film\|LIVE\|Err" > ../dev/tools/full2.turn.log; echo d > ../dev/tools/full2.done
