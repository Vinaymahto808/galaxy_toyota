cd /d/galaxy_toyota_bot/face/real_work/dev/tools; export PYTHONIOENCODING=utf-8; P=D:/musetalk/.venv/Scripts/python.exe
bash wait_free.sh; { node long.mjs L390 390 760; $P long.py L390; } > L390.log 2>&1
bash wait_free.sh; { MINI=1 node long.mjs L231 231 285; $P long.py L231; } > L231.log 2>&1
node sound.mjs s3 > s3.log 2>&1
node casehh.mjs live 4 > hh.log 2>&1; node casehh.mjs dev 4 >> hh.log 2>&1
bash sw.sh dev_sw3
bash wait_free.sh; cd ../../test; node run.mjs dev_full1 --dev > ../dev/tools/full1.log 2>&1; venv/Scripts/python.exe ../dev/tools/turnstat.py runs/dev_full1 2>&1 | grep "film\|LIVE\|Err" > ../dev/tools/full1.turn.log
echo done > ../dev/tools/all.done
