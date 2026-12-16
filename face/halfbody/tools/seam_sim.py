"""Offline check of the card's half-body compositing at the clip's frame edge: the alpha clip frame at (80, 0) on a
warm backdrop, the RGBA plate (overlay mode) on top, shifted by the body track (follow) or not. Writes
halfbody/work/seam_sim_<clip>_<frame>.png (rows: no follow / follow; crop around the bottom + left seams) and prints
the seam step (mean |row 851 - row 853| in the composite, vs a typical row step)."""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

F = Path(r"D:\galaxy_toyota_bot\face")
D = F / "assets" / "prepared" / "clips_neha_lp"
clip, fi = sys.argv[1], int(sys.argv[2])
raw = subprocess.run(["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(D / f"m3_{clip}.webm"), "-vf", f"select=eq(n\\,{fi})",
                      "-vframes", "1", "-f", "rawvideo", "-pix_fmt", "bgra", "-"], capture_output=True, check=True).stdout
fr = np.frombuffer(raw, np.uint8).reshape(852, 640, 4).astype(np.float32)
plate = cv2.cvtColor(np.array(Image.open(F / "assets" / "path_b" / "mouths" / "body_half.webp")), cv2.COLOR_RGBA2BGRA).astype(np.float32)
b = json.loads((F / "assets" / "path_b" / "mouths" / "body_track_lp.json").read_text())["clips"][clip]["b"][fi]
rows, steps = [], {}
for follow in (False, True):
    can = np.zeros((1425, 800, 3), np.float32); can[:] = (200, 229, 248)
    a = fr[..., 3:] / 255
    can[0:852, 80:720] = fr[..., :3] * a + can[0:852, 80:720] * (1 - a)
    dx, dy = (b if follow else (0, 0))
    M = np.float32([[1, 0, dx], [0, 1, dy]])
    pl = cv2.warpAffine(plate, M, (800, 1425), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    pa = pl[..., 3:] / 255
    can = pl[..., :3] * pa + can * (1 - pa)
    c8 = np.clip(can, 0, 255).astype(np.uint8)
    # seam step: the largest mean row step in the band 790..900 at the placket / hair (x 80..720) vs the median one
    g = cv2.cvtColor(c8, cv2.COLOR_BGR2GRAY).astype(np.float32)[780:910, 80:720]
    st = np.abs(np.diff(g, axis=0)).mean(1)
    steps["follow" if follow else "still"] = {"max_row_step": round(float(st.max()), 2), "median_row_step": round(float(np.median(st)), 2)}
    crop = np.hstack([c8[700:960, 200:600], c8[640:900, 20:160]])   # bottom seam (placket, hair) + left seam (shoulder)
    rows.append(cv2.resize(crop, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_NEAREST))
cv2.imwrite(str(F / "halfbody" / "work" / f"seam_sim_{clip}_{fi}.png"), np.vstack(rows))
print(clip, fi, "shift", b, json.dumps(steps))
