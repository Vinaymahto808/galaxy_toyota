"""Where do the m3 clips differ from the static portrait? (to know where a body plate under the clip may show a seam)
Decodes the mp4 (rgb) and the webm alpha (libvpx-vp9) of a few clips, reports per-frame max |clip - base| by region
and the alpha coverage."""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

D = Path(r"D:\galaxy_toyota_bot\face\assets\prepared\clips_neha_lp")
base = cv2.imread(r"D:\galaxy_toyota_bot\face\assets\path_b\mouths\base.png").astype(np.int16)
H, W = base.shape[:2]
FF = "ffmpeg"


def frames(path, rgba=False):
    args = [FF, "-v", "error"]
    if rgba:
        args += ["-c:v", "libvpx-vp9"]
    args += ["-i", str(path), "-f", "rawvideo", "-pix_fmt", "bgra" if rgba else "bgr24", "-"]
    raw = subprocess.run(args, capture_output=True, check=True).stdout
    c = 4 if rgba else 3
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, c)


out = {}
for name in sys.argv[1:] or ["talk_x", "nod", "idle_a", "surprise", "shake"]:
    v = frames(D / f"m3_{name}.mp4").astype(np.int16)
    d = np.abs(v - base[None]).max(3)                     # n,H,W
    moving = (d > 12).any(0)
    ys, xs = np.where(moving)
    a = frames(D / f"m3_{name}.webm", rgba=True)[..., 3]
    amin = a.min(0)
    ay, ax = np.where(a.max(0) > 8)
    out[name] = {
        "n": int(len(v)),
        "moving_bbox_xyxy": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None,
        "max_diff_rows_800_852": int(d[:, 800:].max()),
        "max_diff_rows_700_800": int(d[:, 700:800].max()),
        "max_diff_left_cols_0_40": int(d[:, :, :40].max()),
        "max_diff_right_cols_600_640": int(d[:, :, 600:].max()),
        "alpha_any_bbox_xyxy": [int(ax.min()), int(ay.min()), int(ax.max()), int(ay.max())] if len(ax) else None,
        "alpha_min_bottom_row": int(amin[-1].min()), "alpha_min_overall": int(amin.min()),
        "alpha_full_frac": round(float((amin > 250).mean()), 3),
    }
    cv2.imwrite(str(Path(__file__).parent.parent / f"work_alpha_{name}.png"), a[len(a) // 2])
print(json.dumps(out, indent=1))
