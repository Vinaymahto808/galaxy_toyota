"""Crash-safe driver: LivePortrait keys (m3_keys_gt.py), then every motion-3D clip in its OWN process
(m3_clips_gt.py <clip>), skipping clips already in motion3d.json with their mp4/webm/track on disk. A line per clip
goes to PROGRESS.md. Re-run any time; it resumes.

    <acr venv python> -I -B run_clips.py
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PY = r"c:\Users\Galaxy\Desktop\acr\tran_moment\liveportrait\.venv\Scripts\python.exe"
GT = Path(r"D:\galaxy_toyota_bot\face")
T = GT / "tools"
DEST = GT / "assets" / "prepared" / "clips_neha_lp"
PROG = GT / "PROGRESS.md"


def log(s):
    with PROG.open("a", encoding="utf-8") as f:
        f.write(s + "\n")
    print(s, flush=True)


def clip_names():
    src = (T / "m3_clips_gt.py").read_text(encoding="utf-8")
    body = src[src.index("CLIPS = {"):src.index("# ----------------------------------------------------------------------------------------------- fields")]
    return re.findall(r'^\s{4}"([a-z0-9_]+)": \(', body, re.M)


def done(nm):
    p = DEST / "motion3d.json"
    if not p.exists():
        return False
    man = json.loads(p.read_text(encoding="utf-8"))
    c = man.get("clips", {}).get(nm)
    return bool(c) and all((DEST / c[k]).exists() and (DEST / c[k]).stat().st_size > 0 for k in ("file", "track", "alpha"))


def run(args, tries=4):
    for a in range(tries):
        r = subprocess.run([PY, "-I", "-B", *args], cwd=str(T))
        if r.returncode == 0:
            return True
        print("exit", r.returncode, "retry", a + 1, flush=True)
        time.sleep(30)
    return False


def main():
    if not run([str(T / "m3_keys_gt.py"), "--threads", "2"]):
        log("- keys FAILED"); return 1
    names = clip_names()
    print(len(names), "clips", flush=True)
    for nm in names:
        if done(nm):
            continue
        t0 = time.time()
        ok = run([str(T / "m3_clips_gt.py"), nm])
        if ok and done(nm):
            c = json.loads((DEST / "motion3d.json").read_text(encoding="utf-8"))["clips"][nm]
            log(f"- clip {nm} ok ({c['kb']} KB mp4, {c['alpha_kb']} KB webm, {time.time() - t0:.0f}s)")
        else:
            log(f"- clip {nm} FAILED")
    n = sum(done(nm) for nm in names)
    log(f"- clips done: {n}/{len(names)}")
    return 0 if n == len(names) else 2


if __name__ == "__main__":
    sys.exit(main())
