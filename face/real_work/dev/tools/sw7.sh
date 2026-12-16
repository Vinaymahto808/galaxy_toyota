cd /d/galaxy_toyota_bot/face/real_work/dev/tools; export PYTHONIOENCODING=utf-8
bash sw.sh ${1}; bash wait_free.sh; cd ../../test; node run.mjs ${2} --dev > ../dev/tools/${2}.log 2>&1; venv/Scripts/python.exe ../dev/tools/turnstat.py runs/${2} 2>&1 | grep "film\|LIVE\|Err" > ../dev/tools/${2}.turn.log; echo d > ../dev/tools/${2}.done
