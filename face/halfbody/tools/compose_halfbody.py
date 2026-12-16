"""Half-body plate paste-back: raw_<k>.png (edit size) -> cand_<k>.png (800x1425 plate).
1. resize to the plate canvas; register the edit's copy of the original region to the original (phase correlation,
   sub-pixel translation) so the new area lines up with the real portrait;
2. seam harmonisation (new pixels only): the residual (original - edit) along the rectangle border, smoothed along the
   border, is added to the new area with an exponential fall-off (tau px) from the nearest border point;
3. the original 640x852 region is pasted back bit for bit (asserted).
Writes cand_<k>.png, candidates_sheet.png, work/seam_<k>.png (border close-ups), compose.json (numbers)."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

F = Path(r"D:\galaxy_toyota_bot\face")
HB = F / "halfbody"
SRC = F / "portrait" / "neha_toyota_card_640x852.png"
CW, CH, OX, OY = 800, 1425, 80, 0
TAU = 28.0


def compose(k):
    orig = cv2.imread(str(SRC))
    E = cv2.resize(cv2.imread(str(HB / f"raw_{k}.png")), (CW, CH), interpolation=cv2.INTER_AREA).astype(np.float32)
    o = orig.astype(np.float32)
    # 1. registration on the upper body inside the rectangle (face + shirt), windowed
    g0 = cv2.cvtColor(orig, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g1 = cv2.cvtColor(E[OY:OY + 852, OX:OX + 640].astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)
    win = cv2.createHanningWindow((640, 852), cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(g0, g1, win)
    if abs(dx) > 0.25 or abs(dy) > 0.25:
        M = np.float32([[1, 0, -dx], [0, 1, -dy]])
        E = cv2.warpAffine(E, M, (CW, CH), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    # 1b. local geometric alignment: dense flow original -> edit inside the rectangle; the flow along the border
    #     (smoothed) is carried into the new area with a fall-off, so contours (shoulder line, hair strands) that the
    #     edit drew a few px off meet the original's contours at the border instead of making a step
    ge = cv2.cvtColor(E[OY:OY + 852, OX:OX + 640].astype(np.uint8), cv2.COLOR_BGR2GRAY)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow = dis.calc(cv2.cvtColor(orig, cv2.COLOR_BGR2GRAY), ge, None)          # orig p -> edit p + flow
    bandf = np.zeros((852, 640), np.float32)
    bandf[-10:] = 1; bandf[:, :10] = 1; bandf[:, -10:] = 1
    fn = cv2.GaussianBlur(flow * bandf[..., None], (0, 0), 9)
    fd = cv2.GaussianBlur(bandf, (0, 0), 9)[..., None]
    Fb = np.clip(fn / np.maximum(fd, 1e-3), -25, 25)
    yy0, xx0 = np.mgrid[0:CH, 0:CW]
    cy0 = np.clip(yy0 - OY, 0, 851); cx0 = np.clip(xx0 - OX, 0, 639)
    dist0 = np.hypot(np.maximum(0, np.maximum(OX - xx0, xx0 - (OX + 639))), np.maximum(0, np.maximum(OY - yy0, yy0 - (OY + 851))))
    fo = Fb[cy0, cx0] * np.exp(-dist0 / 60.0)[..., None]
    mapx = (xx0 + fo[..., 0]).astype(np.float32); mapy = (yy0 + fo[..., 1]).astype(np.float32)
    E = cv2.remap(E, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    flow_border_max = float(np.abs(Fb * bandf[..., None]).max())
    inner = E[OY:OY + 852, OX:OX + 640]   # (inside the rect the remap is not the identity, but the inside is pasted back)
    # residual taken against the *flow-warped* edit only on the border band (that is what meets the new area)
    before = {"bottom": float(np.abs(inner[-6:] - o[-6:]).mean()), "left": float(np.abs(inner[:, :6] - o[:, :6]).mean()),
              "right": float(np.abs(inner[:, -6:] - o[:, -6:]).mean())}
    # 2. border residual, smoothed along the border (band 6 px, normalised blur)
    diff = o - inner
    band = np.zeros((852, 640), np.float32)
    band[-6:] = 1; band[:, :6] = 1; band[:, -6:] = 1
    num = cv2.GaussianBlur(diff * band[..., None], (0, 0), 5)
    den = cv2.GaussianBlur(band, (0, 0), 5)[..., None]
    D = np.clip(num / np.maximum(den, 1e-3), -45, 45)
    yy, xx = np.mgrid[0:CH, 0:CW]
    cy = np.clip(yy - OY, 0, 851); cx = np.clip(xx - OX, 0, 639)
    dist = np.hypot(np.maximum(0, np.maximum(OX - xx, xx - (OX + 639))), np.maximum(0, np.maximum(OY - yy, yy - (OY + 851))))
    corr = D[cy, cx] * np.exp(-dist / TAU)[..., None]
    out = np.clip(E + corr + 0.5, 0, 255).astype(np.uint8)
    # 3. bit-for-bit paste-back
    out[OY:OY + 852, OX:OX + 640] = orig
    assert (out[OY:OY + 852, OX:OX + 640] == orig).all()
    cv2.imwrite(str(HB / f"cand_{k}.png"), out)
    # seam numbers after: first new row/col outside vs last original row/col (gradient jump vs typical gradient)
    of = out.astype(np.float32)
    jump_b = float(np.abs(of[OY + 852, OX:OX + 640] - of[OY + 851, OX:OX + 640]).mean())
    typ_b = float(np.abs(of[OY + 851, OX:OX + 640] - of[OY + 850, OX:OX + 640]).mean())
    jump_l = float(np.abs(of[0:852, OX - 1] - of[0:852, OX]).mean())
    jump_r = float(np.abs(of[0:852, OX + 640] - of[0:852, OX + 639]).mean())
    typ_l = float(np.abs(of[0:852, OX + 1] - of[0:852, OX]).mean())
    # seam close-ups (bottom edge centre, left edge at the shoulder) at 2x
    c1 = cv2.resize(out[OY + 852 - 60:OY + 852 + 60, OX + 200:OX + 440], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    c2 = cv2.resize(out[OY + 852 - 120:OY + 852 + 0, OX - 60:OX + 60], (240, 240), interpolation=cv2.INTER_NEAREST)
    cv2.imwrite(str(HB / "work" / f"seam_{k}.png"), np.hstack([c1, cv2.resize(c2, (240, 240))]))
    return {"reg_shift_px": [round(dx, 2), round(dy, 2)], "reg_resp": round(float(resp), 3),
            "edit_vs_orig_border_mae_before": {a: round(b, 2) for a, b in before.items()},
            "seam_jump_bottom": round(jump_b, 2), "typical_row_step_bottom": round(typ_b, 2),
            "seam_jump_left": round(jump_l, 2), "seam_jump_right": round(jump_r, 2), "typical_col_step": round(typ_l, 2),
            "orig_region_identical": True, "flow_border_max_px": round(flow_border_max, 2)}


def sheet(ks):
    tiles = []
    for k in ks:
        im = cv2.resize(cv2.imread(str(HB / f"cand_{k}.png")), (400, 712), interpolation=cv2.INTER_AREA)
        # thin dotted outline of the original 640x852 region (sheet only)
        x0, y0, x1, y1 = OX // 2, OY // 2, (OX + 640) // 2, (OY + 852) // 2
        for x in range(x0, x1, 8):
            im[y1 - 1, x:x + 3] = (0, 200, 255)
        for y in range(y0, y1, 8):
            im[y:y + 3, x0] = (0, 200, 255); im[y:y + 3, x1 - 1] = (0, 200, 255)
        cv2.rectangle(im, (0, 0), (399, 34), (255, 255, 255), -1)
        cv2.putText(im, f"cand {k}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
        tiles.append(im)
    sh = np.hstack(tiles)
    cv2.putText(sh, "dotted line = original portrait region (kept bit for bit; the moving clips sit there)", (10, 705),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 160), 1)
    cv2.imwrite(str(HB / "candidates_sheet.png"), sh)


def main():
    ks = sys.argv[1:] or sorted(p.stem[4:] for p in HB.glob("raw_*.png"))
    rep = {k: compose(k) for k in ks}
    (HB / "compose.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps(rep, indent=1))
    sheet(ks)


if __name__ == "__main__":
    main()
