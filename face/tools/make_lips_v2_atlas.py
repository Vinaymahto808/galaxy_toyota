"""?face=v2 lips: the 12 full-frame v2 mouth stills (face/assets/path_b_v2/mouths/*.png, ~10 MB) cut to their mouth/jaw
box and packed into ONE small atlas (lips_v2.webp + lips_v2.json, same folder, served by /avatar_puppet_v2/). Alpha =
where any still differs from base.png (dilated, feathered): outside it every still is bit-identical to base, so the
card pastes only changed pixels, through the take's lip transform, as one drawImage per frame."""
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

D = Path(r"D:\galaxy_toyota_bot\face\assets\path_b_v2\mouths")
man = json.loads((D / "mouths.json").read_text(encoding="utf-8"))
x0, y0, x1, y1 = man["mouth_alpha_box"]
base = np.asarray(Image.open(D / "base.png").convert("RGB")).astype(np.int16)[y0:y1, x0:x1]
names = list(man["shapes"])
crops, diff = [], np.zeros(base.shape[:2], bool)
for n in names:
    im = np.asarray(Image.open(D / man["shapes"][n]).convert("RGB")).astype(np.int16)[y0:y1, x0:x1]
    diff |= np.abs(im - base).max(-1) > 2
    crops.append(im.astype(np.uint8))
m = Image.fromarray((diff * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(4))
a = np.asarray(m).astype(np.float32) / 255
h, w = a.shape
e = 4  # the box edge itself is always transparent
yy, xx = np.mgrid[0:h, 0:w]
edge = np.clip(np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy]) / e, 0, 1)
alpha = (np.clip(a * 1.3, 0, 1) * edge * 255 + 0.5).astype(np.uint8)
atlas = np.concatenate([np.dstack([c, alpha]) for c in crops], 1)
Image.fromarray(atlas, "RGBA").save(D / "lips_v2.webp", lossless=True, quality=100, method=6)
json.dump({"box": [x0, y0, w, h], "cells": names, "open": man["open"], "width": man["width"], "version": man.get("version", ""),
           "note": "face/tools/make_lips_v2_atlas.py: one cell per shape, left to right in `cells` order"},
          open(D / "lips_v2.json", "w", encoding="utf-8"), indent=1)
print(atlas.shape, (D / "lips_v2.webp").stat().st_size, "alpha px", int((alpha > 0).sum()), "of", w * h)
