"""Copy of ACR tran_moment/make_bubble.py for the Toyota portrait: writes face/assets/prepared/bubble.mp4 (200x200,
12 s, 24 fps, muted h264 loop). Blinks use the re-based LivePortrait lid layers (path_b/reactions/lp_eyes_*.png).
Imports radial() read-only from the ACR repo (run with -I -B)."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(r"D:\galaxy_toyota_bot\face\assets")
sys.path.insert(0, r"c:\Users\Galaxy\Desktop\acr\tran_moment\path_b")
from set_background_light import radial  # noqa: E402

FPS, SECONDS, SIZE = 24, 12, 200
BLINKS = (2.6, 8.1)
BLINK_LEN = 0.16


def main() -> int:
    base = Image.open(HERE / "path_b" / "mouths" / "base.png").convert("RGBA")
    b = np.asarray(base.convert("RGB"), np.float32)
    bg = np.asarray(Image.open(HERE / "path_b" / "mouths" / "bg_light.png").convert("RGB"), np.float32)
    a = np.asarray(Image.open(HERE / "prepared" / "face.png").convert("RGBA"))[..., 3].astype(np.float32)[..., None] / 255
    fg = np.where(a > 0.02, np.clip((b - (1 - a) * bg) / np.maximum(a, 0.02), 0, 255), b)
    H, W = a.shape[:2]
    glow = bg - radial(H, W, (255, 248, 234), (242, 211, 166))
    tones = [bg] + [radial(H, W, i, o) + glow for i, o in (((255, 243, 234), (241, 196, 162)), ((255, 249, 230), (239, 207, 135)),
                                                             ((255, 245, 239), (239, 201, 180)))]
    fg_a = (fg * a, 1 - a)
    react = HERE / "path_b" / "reactions"
    half = Image.open(react / "lp_eyes_half.png").convert("RGBA")
    closed = Image.open(react / "lp_eyes_closed.png").convert("RGBA")
    p = json.loads((HERE / "prepared" / "face.json").read_text(encoding="utf-8"))["points"]
    eye_y = (p["eye_l_outer"][1] + p["eye_r_outer"][1]) / 2
    cx = (p["eye_l_outer"][0] + p["eye_r_outer"][0]) / 2
    side = (p["chin"][1] - eye_y) * 3.0
    cy = eye_y + (p["chin"][1] - eye_y) * 0.42
    tmp = Path(tempfile.mkdtemp(prefix="bubble_gt_"))
    try:
        for i in range(FPS * SECONDS):
            t = i / FPS
            ph = 2 * math.pi * t / SECONDS
            w = [max(0.0, math.cos(ph - k * math.pi / 2)) ** 2 for k in range(4)]
            tone = sum(wi * tn for wi, tn in zip(w, tones)) / sum(w)
            im = Image.fromarray(np.clip(fg_a[0] + fg_a[1] * tone, 0, 255).astype(np.uint8)).convert("RGBA")
            for bl in BLINKS:
                d = t - bl
                if 0 <= d < BLINK_LEN:
                    k = math.sin(math.pi * d / BLINK_LEN)
                    im.alpha_composite(closed if k > 0.7 else half)
            breath = math.sin(2 * math.pi * t / 4.0)
            s = side * (1 - 0.005 * breath)
            y = cy - 1.0 * breath
            fr = im.convert("RGB").resize((SIZE, SIZE), Image.LANCZOS, box=(cx - s / 2, y - s / 2, cx + s / 2, y + s / 2))
            fr.save(tmp / f"{i:04d}.png")
        out = HERE / "prepared" / "bubble.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "%04d.png"),
                        "-c:v", "libx264", "-preset", "slow", "-crf", "28", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        "-an", str(out)], check=True)
        print("wrote", out, out.stat().st_size // 1024, "KB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
