"""Copy of ACR tran_moment/liveportrait/scripts/m3_keys.py with Galaxy Toyota paths: the LivePortrait pose /
expression keys of the Toyota portrait (puppet/base.png). Keys -> D:/galaxy_toyota_bot/face/work/m3_keys/<key>.png.
Imports LP / helpers read-only from the ACR repo; run with -I -B (no __pycache__ written there).

    <acr>/tran_moment/liveportrait/.venv/Scripts/python.exe -I -B m3_keys_gt.py [--threads 2] [key ...]
"""
from __future__ import annotations

import gc
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

TM = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment")
GT = Path(r"D:\galaxy_toyota_bot\face")
sys.path.insert(0, str(TM / "liveportrait" / "scripts"))
from lp_clips import feather_mask  # noqa: E402
from lp_core import LP, face_crop_box, load_rgb  # noqa: E402

OUT = GT / "work" / "m3_keys"
KEYS = {
    "yaw_p": dict(yaw=6.0), "yaw_n": dict(yaw=-6.0),
    "pitch_p": dict(pitch=5.0), "pitch_n": dict(pitch=-5.0),
    "roll_p": dict(roll=4.0), "roll_n": dict(roll=-4.0),
    "brow_up": dict(eyebrow=8.0), "brow_in": dict(eyebrow=-10.0),
    "smile": dict(smile=1.0),
    "gaze_r": dict(gaze_x=8.0), "gaze_l": dict(gaze_x=-8.0), "gaze_u": dict(gaze_y=8.0), "gaze_d": dict(gaze_y=-6.0),
}


def main() -> int:
    args = sys.argv[1:]
    threads = 2
    if "--threads" in args:
        i = args.index("--threads"); threads = int(args[i + 1]); del args[i:i + 2]
    names = (args or list(KEYS)) + ["neutral"]
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [n for n in names if not (OUT / f"{n}.png").exists()]
    if not todo:
        print("all keys cached"); return 0
    base = load_rgb(GT / "assets" / "path_b" / "mouths" / "base.png")
    box = face_crop_box(GT / "assets" / "prepared" / "face.json")
    lp = LP(TM / "liveportrait" / "repo", threads=threads)
    lp.prepare(np.asarray(Image.fromarray(base).crop(box)))
    mask = feather_mask(box[2] - box[0], box[3] - box[1], 28)
    base_im = Image.fromarray(base)
    for n in todo:
        kw = dict(KEYS.get(n, {}))
        t0 = time.time()
        for attempt in range(4):
            try:
                rgb = lp.render(**kw)
                break
            except (MemoryError, RuntimeError) as e:
                print(n, "retry", attempt + 1, type(e).__name__, flush=True); gc.collect(); time.sleep(20)
        else:
            raise MemoryError(n)
        face = Image.fromarray(rgb).resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
        im = base_im.copy(); im.paste(face, (box[0], box[1]), mask)
        im.save(OUT / f"{n}.png")
        print(f"{n} {time.time() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
