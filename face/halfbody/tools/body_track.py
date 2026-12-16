"""Per-frame body shift of every m3 clip at the frame's lower edge (the band where the half-body plate meets the clip).

LivePortrait moves the shoulders a little with the head (listen_a lean, urg_*, surprise: up to ~10 px at the bottom
rows); the card shifts the static plate with the clip so the seam does not open. For each frame: ECC (translation) of the bottom band (rows 700..852, all columns) against the portrait -> (dx, dy) px in portrait
space, then a 3-tap temporal median + 0.1 px rounding. Also reports the band residual before / after the shift.

    python -I body_track.py [out.json]      (default: face/assets/path_b/mouths/body_track_lp.json)
"""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

D = Path(r"D:\galaxy_toyota_bot\face\assets\prepared\clips_neha_lp")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"D:\galaxy_toyota_bot\face\assets\path_b\mouths\body_track_lp.json")
base = cv2.imread(r"D:\galaxy_toyota_bot\face\assets\path_b\mouths\base.png")
H, W = base.shape[:2]
Y0 = 700
g0 = cv2.cvtColor(base[Y0:], cv2.COLOR_BGR2GRAY).astype(np.float32)
win = cv2.createHanningWindow((W, H - Y0), cv2.CV_32F)


def frames(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)


def resid(f, dx, dy):
    """mean |frame band - portrait band shifted by (dx, dy)| on the inner part of the band (no border effects)"""
    M = np.float32([[1, 0, dx], [0, 1, dy]])
    sh = cv2.warpAffine(base, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return float(np.abs(f[Y0 + 12:H - 12, 16:W - 16].astype(np.float32) - sh[Y0 + 12:H - 12, 16:W - 16]).mean())


out = {"version": 1, "band": [Y0, H], "note": "per-frame (dx, dy) px, portrait space, of the clip's lower body vs the "
       "photo (face/halfbody/tools/body_track.py); embed.html ?body=half shifts the plate with it", "clips": {}}
stats = {}
for p in sorted(D.glob("m3_*.mp4")):
    nm = p.stem[3:]
    v = frames(p)
    sh = []
    for f in v:
        g1 = cv2.cvtColor(np.ascontiguousarray(f[Y0:]), cv2.COLOR_BGR2GRAY).astype(np.float32)
        warp = np.eye(2, 3, dtype=np.float32)
        try:   # ECC, translation only: robust on the dark, low-texture shirt (phase correlation was not: spurious 15 px)
            _, warp = cv2.findTransformECC(g0, g1, warp, cv2.MOTION_TRANSLATION,
                                           (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4), None, 5)
            dx, dy = float(warp[0, 2]), float(warp[1, 2])
        except cv2.error:
            dx = dy = 0.0
        sh.append((dx, dy) if abs(dx) < 20 and abs(dy) < 20 else (0.0, 0.0))
    a = np.array(sh, np.float32)
    if len(a) >= 3:   # 3-tap median: one bad correlation never jumps the plate
        a = np.stack([np.median(np.stack([np.roll(a[:, i], 1), a[:, i], np.roll(a[:, i], -1)]), 0) for i in range(2)], 1)
        a[0] = sh[0]; a[-1] = sh[-1]
    a = np.round(a, 1)
    out["clips"][nm] = {"n": int(len(a)), "b": a.tolist()}
    idx = np.argsort(-np.abs(a).max(1))[:6]
    r0 = [resid(v[i], 0, 0) for i in idx]; r1 = [resid(v[i], float(a[i, 0]), float(a[i, 1])) for i in idx]
    stats[nm] = {"max_shift": round(float(np.abs(a).max()), 1), "resid_noshift": round(max(r0), 2), "resid_shift": round(max(r1), 2)}
    print(nm, stats[nm], flush=True)
OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
Path(r"D:\galaxy_toyota_bot\face\halfbody\body_track_stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
print("worst resid no-shift", max(s["resid_noshift"] for s in stats.values()), "with shift", max(s["resid_shift"] for s in stats.values()))
