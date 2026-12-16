"""Build the Toyota puppet set (what the card fetches from /avatar_puppet/) + portrait files from the chosen composite.

Every ACR face layer (lip grid cells, mouth shapes, blink / gaze / brow / smile layers) is a crop of ACR base.png with
the generated change pasted in only where the face moves. The Toyota portrait has the SAME face pixels (bit for bit);
it differs only in the clothing (y >= 439). So each layer is re-based exactly:
    new_layer = old_layer + (new_base - old_base)      (non-zero only where the clothing changed)
which equals a fresh lp_build.py paste-back onto the new base wherever the layer's own change does not reach the
clothing (the lips / chin / eyes / brows never do; counts are printed). Read-only on the ACR repo.

    python -I build_puppet.py <cand>
"""
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

T = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment")
PB = T / "path_b"
OUT = Path(r"D:\galaxy_toyota_bot\face")
W = OUT / "work"
PUP = OUT / "puppet"
POR = OUT / "portrait"

k = sys.argv[1] if len(sys.argv) > 1 else "b"
PUP.mkdir(parents=True, exist_ok=True); POR.mkdir(parents=True, exist_ok=True)
(PUP / "expressions").mkdir(exist_ok=True)

old = cv2.imread(str(PB / "mouths" / "base.png")).astype(np.int32)
new = cv2.imread(str(W / f"comp_{k}.png")).astype(np.int32)
delta = new - old
changed = np.abs(delta).max(2) > 0
print("changed px", int(changed.sum()))

# ---- portrait
cv2.imwrite(str(PUP / "base.png"), new.astype(np.uint8), [cv2.IMWRITE_PNG_COMPRESSION, 9])
cv2.imwrite(str(PUP / "base.webp"), new.astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 95])
shutil.copy2(PB / "mouths" / "bg_light.png", PUP / "bg_light.png")
fg = cv2.imread(str(W / f"fg_{k}.png"), cv2.IMREAD_UNCHANGED)
cv2.imwrite(str(POR / "face.png"), fg, [cv2.IMWRITE_PNG_COMPRESSION, 9])           # straight fg colour + ACR matte
a = fg[..., 3:].astype(np.float32) / 255
cv2.imwrite(str(POR / "face.jpg"), np.clip(a * fg[..., :3] + (1 - a) * 255 + 0.5, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])
cv2.imwrite(str(POR / "face_black.jpg"), np.clip(a * fg[..., :3] + 0.5, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])
cv2.imwrite(str(POR / "neha_toyota_card_640x852.png"), new.astype(np.uint8))
shutil.copy2(W / f"cand_{k}.png", POR / "neha_toyota_edit_raw_1024x1360.png")
fj = json.loads((T / "prepared" / "face.json").read_text(encoding="utf-8"))
fj["source"] = "D:/galaxy_toyota_bot/face/portrait/neha_toyota_card_640x852.png"
fj["note"] = ("Galaxy Toyota Neha: ACR face1 portrait (same face pixels, same landmarks), Toyota uniform by OpenAI image "
              "edit (candidate " + k + "), face pasted back bit for bit")
(PUP / "face.json").write_text(json.dumps(fj, indent=1), encoding="utf-8")
shutil.copy2(PUP / "face.json", POR / "face.json")


def rebase_full(src: Path, dst: Path):
    """full-canvas RGBA layer"""
    im = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
    hit = changed & (im[..., 3] > 0)
    if hit.any():
        im[..., :3] = np.clip(im[..., :3].astype(np.int32) + delta * hit[..., None], 0, 255).astype(np.uint8)
    if dst.suffix == ".webp":
        cv2.imwrite(str(dst), im, [cv2.IMWRITE_WEBP_QUALITY, 101])
    else:
        cv2.imwrite(str(dst), im, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    return int(hit.sum())


def rebase_crop(src: Path, dst: Path, x0, y0):
    im = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
    h, w = im.shape[:2]
    d = delta[y0:y0 + h, x0:x0 + w]; c = changed[y0:y0 + h, x0:x0 + w]
    if im.ndim == 3 and im.shape[2] == 4:
        c = c & (im[..., 3] > 0)
    if c.any():
        im[..., :3] = np.clip(im[..., :3].astype(np.int32) + d * c[..., None], 0, 255).astype(np.uint8)
    dst.parent.mkdir(parents=True, exist_ok=True)
    params = [cv2.IMWRITE_WEBP_QUALITY, 101] if dst.suffix == ".webp" else [cv2.IMWRITE_PNG_COMPRESSION, 9]
    cv2.imwrite(str(dst), im, params)
    return int(c.sum())


rep = {}
# ---- lip grid atlas (rows = widths, cols = opens; every cell = the grid box of the canvas)
mlp = json.loads((PB / "mouths" / "mouths_lp.json").read_text(encoding="utf-8"))
gx, gy, gw, gh = mlp["grid"]["box"]
atlas = cv2.imread(str(PB / "mouths" / mlp["grid"]["file"])).astype(np.int32)
nr, nc = atlas.shape[0] // gh, atlas.shape[1] // gw
d = delta[gy:gy + gh, gx:gx + gw]
c = changed[gy:gy + gh, gx:gx + gw]
for r in range(nr):
    for q in range(nc):
        cell = atlas[r * gh:(r + 1) * gh, q * gw:(q + 1) * gw]
        cell += d * c[..., None]
cv2.imwrite(str(PUP / "grid_lp.jpg"), np.clip(atlas, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 95])
rep["grid_cells_changed_px_each"] = int(c.sum())
# m3 mask: lips / chin core only (no clothing): copied, the clip renderer reuses it
shutil.copy2(PB / "mouths" / "grid_lp_m3mask.png", PUP / "grid_lp_m3mask.png")
m3m = cv2.imread(str(PUP / "grid_lp_m3mask.png"), 0)
rep["m3mask_over_changed_px"] = int((c & (m3m > 0)).sum())
# ---- mouth shapes + smile
for f in sorted(set(mlp["shapes"].values()) | {"smile.png"}):
    rep[f] = rebase_full(PB / "mouths" / f, PUP / f)
rep["smile.webp"] = rebase_full(PB / "mouths" / "smile.png", PUP / "smile.webp")
mlp["version"] = "gt" + mlp["version"]
mlp["note"] = "Galaxy Toyota Neha (D:/galaxy_toyota_bot/face): ACR lp set re-based onto the Toyota uniform portrait"
(PUP / "mouths_lp.json").write_text(json.dumps(mlp, indent=1), encoding="utf-8")
(PUP / "mouths.json").write_text(json.dumps(mlp, indent=1), encoding="utf-8")      # same set under the default name
# ---- reactions (blinks / gaze)
rx = json.loads((PB / "mouths" / "reactions_lp.json").read_text(encoding="utf-8"))
for nm, L in rx["layers"].items():
    f = L["file"]
    src = PB / "reactions" / f
    if not src.exists() and f.endswith(".webp"):
        src = PB / "reactions" / f.replace(".webp", ".png")
    rep[f] = rebase_full(src, PUP / f)
    png = PB / "reactions" / f.replace(".webp", ".png")
    if f.endswith(".png") and (PB / "reactions" / f.replace(".png", ".webp")).exists():
        rebase_full(png, PUP / f.replace(".png", ".webp"))
rx["version"] = "gt" + rx["version"]
(PUP / "reactions_lp.json").write_text(json.dumps(rx, indent=1), encoding="utf-8")
(PUP / "reactions.json").write_text(json.dumps(rx, indent=1), encoding="utf-8")
# ---- expressions (brows / smiles): crops at the layer box
ex = json.loads((PB / "mouths" / "expressions_lp.json").read_text(encoding="utf-8"))
for nm, L in ex["layers"].items():
    x0, y0 = L["box"]
    n = 0
    for fr in L["frames"]:
        n += rebase_crop(PB / "expressions" / fr, PUP / "expressions" / fr, x0, y0)
    rep["expr_" + nm] = n
ex["version"] = "gt" + ex["version"]
(PUP / "expressions_lp.json").write_text(json.dumps(ex, indent=1), encoding="utf-8")
(PUP / "expressions.json").write_text(json.dumps(ex, indent=1), encoding="utf-8")
print(json.dumps(rep, indent=1))
(W / "rebase_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
