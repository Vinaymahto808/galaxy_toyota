"""Paste-back: each edited candidate -> card frame (640x852); only the clothing (+ the new collar in the neck zone)
comes from the edit, every other pixel is ACR base.png bit for bit (face, hair above the shoulders, earrings, bindi,
background). The ACR matte (prepared/face.png alpha) is kept, so the silhouette and the light backdrop are unchanged.
Writes work/comp_<k>.png, work/compmask_<k>.png, work/fg_<k>.png and work/candidates_sheet.png + identity numbers
(work/identity.json)."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

T = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment")
W = Path(r"D:\galaxy_toyota_bot\face\work")
FACE = json.loads((T / "prepared" / "face.json").read_text(encoding="utf-8"))["points"]

base = cv2.imread(str(T / "path_b" / "mouths" / "base.png")).astype(np.float32)
bg = cv2.imread(str(T / "path_b" / "mouths" / "bg_light.png")).astype(np.float32)
A = cv2.imread(str(T / "prepared" / "face.png"), cv2.IMREAD_UNCHANGED)[..., 3].astype(np.float32) / 255
a3 = A[..., None]
Fold = np.where(a3 > 0.02, np.clip((base - (1 - a3) * bg) / np.maximum(a3, 0.02), 0, 255), base)
cloth = cv2.imread(str(W / "cloth_mask.png"), cv2.IMREAD_GRAYSCALE) > 127
H, Wd = base.shape[:2]
yy, xx = np.mgrid[0:H, 0:Wd]
chin_y = FACE["chin"][1]
NECK_ZONE = (242, 448, 498)      # x0, x1, y start (card px)

# the protected face zone: never taken from the edit (eyes .. chin, ears / earrings, forehead, hair top)
protect = np.zeros((H, Wd), np.uint8)
cx = 0.5 * (FACE["eye_l_outer"][0] + FACE["eye_r_outer"][0])
cv2.ellipse(protect, (int(cx), int((FACE["brow_l"][1] + chin_y) / 2)), (150, int((chin_y - FACE["brow_l"][1]) / 2 + 70)), 0, 0, 360, 1, -1)
protect[: int(chin_y) + 12] = 1


def face_box():
    x0 = int(FACE["eye_l_outer"][0] - 40); x1 = int(FACE["eye_r_outer"][0] + 40)
    y0 = int(FACE["brow_l"][1] - 40); y1 = int(chin_y + 10)
    return x0, y0, x1, y1


def ncc(a, b):
    a = a.astype(np.float64).ravel(); b = b.astype(np.float64).ravel()
    a -= a.mean(); b -= b.mean()
    return float((a @ b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


HOG = cv2.HOGDescriptor((192, 224), (32, 32), (16, 16), (16, 16), 9)


def hog_sim(a, b):
    g = lambda x: HOG.compute(cv2.resize(cv2.cvtColor(x.astype(np.uint8), cv2.COLOR_BGR2GRAY), (192, 224))).ravel()  # noqa: E731
    u, v = g(a), g(b)
    return float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9))


def landmark_err(a, b):
    """feature-point drift: ORB keypoints of the original face crop tracked into the candidate (LK), median px error"""
    ga = cv2.cvtColor(a.astype(np.uint8), cv2.COLOR_BGR2GRAY); gb = cv2.cvtColor(b.astype(np.uint8), cv2.COLOR_BGR2GRAY)
    pts = cv2.goodFeaturesToTrack(ga, 200, 0.01, 6)
    p2, st, _ = cv2.calcOpticalFlowPyrLK(ga, gb, pts, None, winSize=(21, 21), maxLevel=3)
    d = np.linalg.norm((p2 - pts).reshape(-1, 2)[st.ravel() == 1], axis=1)
    return float(np.median(d)), float(np.percentile(d, 90))


def build(k):
    E = cv2.imread(str(W / f"cand_{k}.png"))
    E = cv2.resize(E, (Wd, H), interpolation=cv2.INTER_AREA).astype(np.float32)
    diff = np.abs(E - base).max(2)
    # the new garment where the old one was + the new collar / lapels in the neck zone (skin -> fabric only)
    neck = (yy > chin_y + 12) & (xx > 200) & (xx < 470) & (A > 0.5)
    skin_old = (base[..., 2] > 150) & (base[..., 2] - base[..., 0] > 25)          # BGR: R high, R-B > 25
    collar = neck & skin_old & (diff > 45)
    collar = cv2.morphologyEx(collar.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(collar)
    keep = np.zeros_like(collar)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] > 60:
            keep[lab == i] = 1
    keep = cv2.dilate(keep, np.ones((3, 3), np.uint8))
    m = (cloth | (keep > 0)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    m[protect > 0] = 0
    mf = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 1.2)
    # the open neckline itself is taken wholesale from the edit (no seam along the old polo V, no collar notches):
    # below the jaw shadow, between the two hair curtains; soft ramp in from y 452 to 470
    zx0, zx1, zy = NECK_ZONE
    zone = (np.clip((yy - zy) / 18.0, 0, 1) * np.clip((xx - zx0) / 8.0, 0, 1) * np.clip((zx1 - xx) / 8.0, 0, 1)).astype(np.float32)
    zone *= (A > 0.6)
    mf = np.maximum(mf, zone)
    mf = np.minimum(mf, 1 - cv2.GaussianBlur(protect.astype(np.float32), (0, 0), 2.0))   # never into the face zone
    # the edit's own background showing inside the (kept) silhouette: fill from the garment around it
    Fe = E.copy()
    bgish = (np.abs(E - bg).max(2) < 22) & (A > 0.05) & (mf > 0.01)
    if bgish.any():
        Fe = cv2.inpaint(np.clip(E, 0, 255).astype(np.uint8), cv2.dilate(bgish.astype(np.uint8), np.ones((3, 3), np.uint8)), 4,
                         cv2.INPAINT_TELEA).astype(np.float32)
    F = Fold * (1 - mf[..., None]) + Fe * mf[..., None]
    out = a3 * F + (1 - a3) * bg
    out = np.where((mf[..., None] > 0) | (a3 < 1), out, base)          # untouched pixels: base bit for bit
    out[mf <= 0] = base[mf <= 0]
    out8 = np.clip(out + 0.5, 0, 255).astype(np.uint8)
    cv2.imwrite(str(W / f"comp_{k}.png"), out8)
    cv2.imwrite(str(W / f"compmask_{k}.png"), (mf * 255).astype(np.uint8))
    cv2.imwrite(str(W / f"fg_{k}.png"), np.dstack([np.clip(F + 0.5, 0, 255).astype(np.uint8), (A * 255 + 0.5).astype(np.uint8)]))
    x0, y0, x1, y1 = face_box()
    raw = E[y0:y1, x0:x1]; ref = base[y0:y1, x0:x1]; fin = out8[y0:y1, x0:x1].astype(np.float32)
    le = landmark_err(ref, raw)
    return {"raw_edit_face": {"ncc": round(ncc(ref, raw), 4), "hog_cos": round(hog_sim(ref, raw), 4),
                              "mean_abs": round(float(np.abs(ref - raw).mean()), 2), "feat_drift_med_px": round(le[0], 2),
                              "feat_drift_p90_px": round(le[1], 2)},
            "final_face": {"ncc": round(ncc(ref, fin), 6), "max_abs_diff": int(np.abs(ref - fin).max()),
                           "identical_px_frac": round(float((np.abs(ref - fin).max(2) == 0).mean()), 6)},
            "bg_fill_px": int(bgish.sum()), "edited_px": int((mf > 0.01).sum())}


def main():
    ks = sys.argv[1:] or sorted(p.stem[5:] for p in W.glob("cand_*.png"))
    rep = {k: build(k) for k in ks}
    (W / "identity.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps(rep, indent=1))
    tiles = [cv2.imread(str(T / "path_b" / "mouths" / "base.png"))] + [cv2.imread(str(W / f"comp_{k}.png")) for k in ks]
    labels = ["ACR (source)"] + [f"cand {k}" for k in ks]
    row = []
    for im, lb in zip(tiles, labels):
        im = cv2.resize(im, (384, 511), interpolation=cv2.INTER_AREA)
        cv2.rectangle(im, (0, 0), (383, 30), (255, 255, 255), -1)
        cv2.putText(im, lb, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
        row.append(im)
    cv2.imwrite(str(W.parent / "candidates_sheet.png"), np.hstack(row))
    # logo close-ups at the edit's full resolution
    crops = []
    for k in ks:
        E = cv2.imread(str(W / f"cand_{k}.png"))
        c = cv2.resize(E[920:1360, 560:1024], (464, 440))
        cv2.putText(c, k, (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)
        crops.append(c)
    cv2.imwrite(str(W.parent / "candidates_logos.png"), np.hstack(crops))


if __name__ == "__main__":
    main()
