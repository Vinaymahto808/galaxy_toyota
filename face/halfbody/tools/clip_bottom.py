"""Bottom / side band of the m3 clips vs the static portrait: is it static (only codec noise) or does the body move?
Per clip: frame-0 (neutral) band diff = codec noise floor, worst frame band diff, and the band's vertical / horizontal
shift (phase correlation) at the worst frame."""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

D = Path(r"D:\galaxy_toyota_bot\face\assets\prepared\clips_neha_lp")
base = cv2.imread(r"D:\galaxy_toyota_bot\face\assets\path_b\mouths\base.png")
H, W = base.shape[:2]


def frames(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)


BANDS = {"bottom_40": (slice(812, 852), slice(0, 640)), "left_30": (slice(450, 852), slice(0, 30)),
         "right_30": (slice(450, 852), slice(610, 640)), "bottom_center": (slice(812, 852), slice(200, 440))}
names = sys.argv[1:] or [p.stem[3:] for p in sorted(D.glob("m3_*.mp4"))]
res = {}
for nm in names:
    v = frames(D / f"m3_{nm}.mp4")
    r = {}
    for b, (ys, xs) in BANDS.items():
        ref = base[ys, xs].astype(np.float32)
        md = [float(np.abs(f[ys, xs].astype(np.float32) - ref).mean()) for f in v]
        k = int(np.argmax(md))
        g0 = cv2.cvtColor(base[ys, xs], cv2.COLOR_BGR2GRAY).astype(np.float32)
        g1 = cv2.cvtColor(np.ascontiguousarray(v[k][ys, xs]), cv2.COLOR_BGR2GRAY).astype(np.float32)
        (dx, dy), _ = cv2.phaseCorrelate(g0, g1)
        r[b] = {"f0": round(md[0], 2), "worst": round(md[k], 2), "worst_frame": k, "shift_px": [round(dx, 2), round(dy, 2)]}
    res[nm] = r
summary = {b: {"max_worst": max(res[n][b]["worst"] for n in res), "max_shift": max(max(abs(res[n][b]["shift_px"][0]), abs(res[n][b]["shift_px"][1])) for n in res),
               "mean_f0": round(float(np.mean([res[n][b]["f0"] for n in res])), 2)} for b in BANDS}
Path(__file__).parent.parent.joinpath("clip_bottom_band.json").write_text(json.dumps({"summary": summary, "clips": res}, indent=1))
print(json.dumps(summary, indent=1))
worst = sorted(res, key=lambda n: -res[n]["bottom_40"]["worst"])[:8]
for n in worst:
    print(n, res[n]["bottom_40"], res[n]["left_30"])
