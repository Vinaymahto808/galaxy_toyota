# sw.sh <name> [cases]
cd /d/galaxy_toyota_bot/face/real_work/test; export PYTHONIOENCODING=utf-8; bash ../dev/tools/wait_free.sh; node run.mjs $1 --only ${2:-switch} --dev > ../dev/tools/$1.log 2>&1; venv/Scripts/python.exe ../dev/tools/scan.py runs/$1 > ../dev/tools/$1.scan.log 2>&1
