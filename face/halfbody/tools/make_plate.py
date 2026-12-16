"""Card body plate from a chosen half-body candidate: RGBA (her matte), so the card's own animated backdrop shows around
her as it does around the alpha clips.

- new area (outside the original 640x852 rectangle): matte from a smooth background model (quadratic per channel,
  fitted on the cream backdrop) + colour distance; specks removed; colour un-mixed against the background model;
- original rectangle: the portrait's own matte (prepared/face.png, straight colour), but only in an "underlap" band
  along the bottom / side edges (where the card feathers the clip into the plate); transparent elsewhere, so a head
  that turns never uncovers a static copy of itself.

    python -I make_plate.py <k> [--install]
writes halfbody/plates/body_half_<k>.webp + .json + a preview on a flat tone; --install copies them to
face/assets/path_b/mouths/body_half.webp / body_half.json (served at /avatar_puppet/body_half.*)."""
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

F = Path(r"D:\galaxy_toyota_bot\face")
HB = F / "halfbody"
MOUTHS = F / "assets" / "path_b" / "mouths"
CW, CH, OX, OY, OW, OH = 800, 1425, 80, 0, 640, 852
FEATHER_B, FEATHER_S = 48, 24          # the card's CSS feather on the clip (portrait px): bottom, sides
UNDER = 40                             # (under mode only) the plate's underlap beyond the feather (px), ramped
OVERLAY = "--under" not in sys.argv     # default: the plate is drawn over the clips and carries the edge feather


def bg_model(img, known):
    ys, xs = np.where(known)
    sel = np.random.default_rng(0).choice(len(ys), min(40000, len(ys)), replace=False)
    ys, xs = ys[sel], xs[sel]
    u, v = xs / CW, ys / CH
    A = np.stack([np.ones_like(u), u, v, u * u, u * v, v * v], 1)
    yy, xx = np.mgrid[0:CH, 0:CW]
    U, V = xx / CW, yy / CH
    Afull = np.stack([np.ones_like(U), U, V, U * U, U * V, V * V], -1)
    B = np.zeros((CH, CW, 3), np.float32)
    for c in range(3):
        coef, *_ = np.linalg.lstsq(A, img[ys, xs, c].astype(np.float64), rcond=None)
        B[..., c] = (Afull @ coef).astype(np.float32)
    return B


def main():
    k = sys.argv[1]
    install = "--install" in sys.argv
    img = cv2.imread(str(HB / f"cand_{k}.png")).astype(np.float32)
    fp = cv2.imread(str(F / "assets" / "prepared" / "face.png"), cv2.IMREAD_UNCHANGED)
    a0 = fp[..., 3].astype(np.float32) / 255
    inside = np.zeros((CH, CW), bool); inside[OY:OY + OH, OX:OX + OW] = True
    # background samples: the portrait's own backdrop (matte ~0) + bright, low-chroma cream pixels in the new area
    known = np.zeros((CH, CW), bool)
    known[OY:OY + OH, OX:OX + OW] = a0 < 0.01
    med = np.median(img[known], 0)
    near = (np.abs(img - med).max(2) < 40) & (img.mean(2) > 175) & ~inside
    known |= cv2.erode(near.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    B = bg_model(img, known)
    dist = np.sqrt(((img - B) ** 2).sum(2))
    an = np.clip((dist - 10) / 26.0, 0, 1)
    # specks: foreground islands < 400 px and background pockets < 150 px inside the body
    fg = (an > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < 400:
            an[lab == i] = 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(1 - fg, connectivity=8)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < 150:
            an[lab == i] = 1
    an = cv2.GaussianBlur(an, (0, 0), 0.7)
    Fn = B + (img - B) / np.maximum(an, 0.08)[..., None]
    Fn = np.clip(Fn, 0, 255)
    # original rectangle: own matte, underlap band only
    yy, xx = np.mgrid[0:OH, 0:OW].astype(np.float32)
    if OVERLAY:
        # v2 (2026-12-04, render cost): the plate lies ABOVE the clips; inside the frame it is the feather itself:
        # weight 0 inside, rising linearly to 1 over the bottom 48 / side 24 px (= the CSS mask it replaces: a mask on
        # every <video> cost ~25 % of the frame rate in Chromium)
        # the ramp ends GUARD px inside the frame edge: the plate follows the clip's body shift (up to ~10 px down /
        # 5 px sideways, listen_a), and a ramp ending exactly at the edge then left a strip of see-through plate below
        # the clip (seam_sim: a 40-grey line)
        GB, GS = 14, 8
        rb = np.clip((yy - (OH - GB - FEATHER_B)) / FEATHER_B, 0, 1)
        rs = np.maximum(np.clip((FEATHER_S + GS - xx) / FEATHER_S, 0, 1), np.clip((xx - (OW - 1 - GS - FEATHER_S)) / FEATHER_S, 0, 1))
        ramp = 1 - (1 - rb) * (1 - rs)
    else:
        rb = np.clip((yy - (OH - FEATHER_B - UNDER)) / (UNDER * 0.6), 0, 1)
        rl = np.clip(((FEATHER_S + UNDER) - xx) / (UNDER * 0.6), 0, 1)
        rr = np.clip((xx - (OW - FEATHER_S - UNDER)) / (UNDER * 0.6), 0, 1)
        ramp = np.maximum(rb, np.maximum(rl, rr))
    alpha = an.copy(); col = Fn.copy()
    alpha[OY:OY + OH, OX:OX + OW] = a0 * ramp
    col[OY:OY + OH, OX:OX + OW] = fp[..., :3].astype(np.float32)
    # the seam between the two mattes (rectangle border): the new-area matte meets the portrait's along the edge
    out = np.dstack([np.clip(col + 0.5, 0, 255).astype(np.uint8), np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)])
    (HB / "plates").mkdir(exist_ok=True)
    webp = HB / "plates" / f"body_half_{k}.webp"
    Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGRA2RGBA)).save(webp, "WEBP", quality=90, alpha_quality=90, method=6)
    meta = {"cand": k, "w": CW, "h": CH, "ox": OX, "oy": OY, "ow": OW, "oh": OH, "feather": {"b": FEATHER_B, "s": FEATHER_S},
            "rows": {"show_to": 960}, "mode": "overlay" if OVERLAY else "under", "note": "half-body plate (face/halfbody/tools/make_plate.py); the clip frame sits at (ox, oy)"}
    (HB / "plates" / f"body_half_{k}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    # previews: on a flat warm tone and on black (matte check)
    for nm, tone in (("warm", (200, 229, 248)), ("black", (0, 0, 0))):
        al = alpha[..., None]
        pv = col * al + np.array(tone, np.float32) * (1 - al)
        cv2.imwrite(str(HB / "work" / f"plate_{k}_{nm}.jpg"), cv2.resize(np.clip(pv, 0, 255).astype(np.uint8), (400, 712)))
    print(k, webp, webp.stat().st_size // 1024, "KB")
    # the opaque version (the candidate as it is: portrait + outpainted body + its own cream backdrop): the card lays it
    # UNDER the clips where they carry no alpha (MP4 set: Safari / iOS) and while the first still shows, so the clip
    # frame's baked backdrop continues into the plate's instead of meeting the CSS backdrop at a visible rectangle edge
    bgjpg = HB / "plates" / f"body_half_{k}_bg.jpg"
    # (half size: only its backdrop shows - the body is covered by the full-resolution RGBA plate above the clips)
    cv2.imwrite(str(bgjpg), cv2.resize(img.astype(np.uint8), (CW // 2, (CH + 1) // 2), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(bgjpg, bgjpg.stat().st_size // 1024, "KB")
    if install:
        shutil.copy2(bgjpg, MOUTHS / "body_half_bg.jpg")
        shutil.copy2(webp, MOUTHS / "body_half.webp")
        shutil.copy2(HB / "plates" / f"body_half_{k}.json", MOUTHS / "body_half.json")
        print("installed ->", MOUTHS / "body_half.webp")


if __name__ == "__main__":
    main()
