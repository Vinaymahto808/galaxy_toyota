"""Re-register the LivePortrait lip atlas (grid_lp.jpg) to the photo's own mouth (jitter pass 2026-12-03).

Why: the atlas cells at open -0.6..0 ARE the photo's lips, every other cell is a LivePortrait render whose mouth sits
~4 px higher (DIS flow vs the photo: upper lip -4.3..-4.6 px at open 0.07-0.47, -2.8 above; the press cells -0.8 / -1.0
move the whole mouth -3.5..-4.5 px). The card's jaw goes to a photo-lip cell at every pause / quiet gap and to an LP
cell on every syllable, so the mouth snapped ~4 px up and down ~5 times a second while she spoke: the "shivering".

What: per cell (all 7 rows), dense flow photo -> cell; the cell is warped back so that everything ABOVE its mouth
opening (philtrum, upper lip, upper teeth, the cheeks beside them) lands where the photo has it. Below the upper lip the
same correction fades out (smoothstep) to zero above the chin, so the cell's own opening / lower lip / jaw drop stay
LivePortrait's, only without the global lift. Cells that already match the photo (max correction < 0.4 px) are copied.

    tran_moment/liveportrait/.venv/Scripts/python.exe -I align_lip_atlas.py SRC.jpg OUT.jpg [--sheet PNG]

SRC is the original atlas (backup: face/work/jitter_backup/grid_lp.orig.jpg); the box / opens / widths come from
assets/path_b/mouths/mouths_lp.json, the photo from assets/path_b/mouths/base.png, landmarks from prepared/face.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

GT = Path(r"D:\galaxy_toyota_bot\face\assets")
MOUTHS = GT / "path_b" / "mouths"


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def main() -> int:
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        return 2
    src, out = Path(a[0]), Path(a[1])
    sheet = Path(a[a.index("--sheet") + 1]) if "--sheet" in a else None
    cfg = json.loads((MOUTHS / "mouths_lp.json").read_text(encoding="utf-8"))["grid"]
    bx, by, bw, bh = cfg["box"]
    P = json.loads((GT / "prepared" / "face.json").read_text(encoding="utf-8"))["points"]
    atlas = cv2.imread(str(src), cv2.IMREAD_COLOR)
    base = cv2.imread(str(MOUTHS / "base.png"), cv2.IMREAD_COLOR)[by:by + bh, bx:bx + bw]
    assert atlas.shape[0] == bh * len(cfg["widths"]) and atlas.shape[1] == bw * len(cfg["opens"]), atlas.shape
    refg = np.ascontiguousarray(cv2.cvtColor(base, cv2.COLOR_BGR2GRAY))
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(0)
    # cell coordinates of the photo's landmarks
    lip_top = P["lip_top"][1] - by                    # top of the upper lip (cupid's bow)
    lip_in = P["lip_upper_inner"][1] - by             # the photo's lip line
    chin = P["chin"][1] - by
    y_u0, y_u1 = lip_top + 1, lip_in - 6              # upper-lip band: the reference shift U(x) is read here
    y_end = chin - 15                                 # the correction is gone above the chin's edge
    yy, xx = np.mgrid[0:bh, 0:bw].astype(np.float32)
    above = (yy <= y_u1).astype(np.float32)
    ramp = 1.0 - smoothstep((yy - y_u1) / (y_end - y_u1))       # 1 at the upper lip -> 0 above the chin
    blend = smoothstep((yy - (y_u1 - 7)) / 7.0)                  # flow field -> U(x) over the last 7 px of the band
    new = atlas.copy()
    report = []
    for ri, w in enumerate(cfg["widths"]):
        for ci, o in enumerate(cfg["opens"]):
            cell = np.ascontiguousarray(atlas[ri * bh:(ri + 1) * bh, ci * bw:(ci + 1) * bw])
            cg = np.ascontiguousarray(cv2.cvtColor(cell, cv2.COLOR_BGR2GRAY))
            F = dis.calc(refg, cg, None)                         # photo(p) ~ cell(p + F(p))
            # U(x): the upper lip's shift per column (median over the band), smoothed along x
            band = F[int(y_u0):int(y_u1) + 1]
            U = np.median(band, axis=0)                          # (bw, 2)
            U = cv2.GaussianBlur(U.reshape(1, bw, 2), (0, 0), sigmaX=6, sigmaY=0).reshape(bw, 2)
            # above the band: the flow itself (normalised blur over rows <= the band only; the opening's garbage flow
            # below never leaks in)
            Fa = np.dstack([cv2.GaussianBlur(F[..., k] * above, (0, 0), 4) for k in range(2)])
            Ma = cv2.GaussianBlur(above, (0, 0), 4)[..., None]
            Fa = Fa / np.maximum(Ma, 1e-3)
            D = np.where((yy <= y_u1)[..., None], Fa * (1 - blend[..., None]) + U[None, :, :] * blend[..., None],
                         U[None, :, :] * ramp[..., None])
            D = np.clip(D, -7.0, 7.0).astype(np.float32)
            umax = float(np.abs(U).max())
            if umax < 0.4:
                report.append((w, o, round(umax, 2), "kept"))
                continue
            fixed = cv2.remap(cell, xx + D[..., 0], yy + D[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            new[ri * bh:(ri + 1) * bh, ci * bw:(ci + 1) * bw] = fixed
            ux, uy = np.median(U[int(P["mouth_left"][0] - bx) + 10:int(P["mouth_right"][0] - bx) - 10], axis=0)
            report.append((w, o, round(umax, 2), f"U=({ux:+.2f},{uy:+.2f})"))
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), new, [cv2.IMWRITE_JPEG_QUALITY, 95])
    for r in report:
        print(*r)
    if sheet is not None:   # spread row (0.62) + pucker row (-0.95), before / after, mouth crops
        tiles = []
        for wv in (0.62, -0.95):
            ri = min(range(len(cfg["widths"])), key=lambda i: abs(cfg["widths"][i] - wv))
            for img in (atlas, new):
                row = []
                for o in (-0.8, 0.0, 0.07, 0.22, 0.47, 0.88):
                    ci = cfg["opens"].index(o)
                    c = img[ri * bh + 50:ri * bh + 150, ci * bw + 70:ci * bw + 210].copy()
                    cv2.line(c, (0, int(lip_top) - 50), (139, int(lip_top) - 50), (255, 255, 0), 1)
                    cv2.line(c, (0, int(lip_in) - 50), (139, int(lip_in) - 50), (0, 255, 255), 1)
                    row.append(cv2.resize(c, (280, 200), interpolation=cv2.INTER_LANCZOS4))
                tiles.append(np.hstack(row))
        cv2.imwrite(str(sheet), np.vstack(tiles))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
