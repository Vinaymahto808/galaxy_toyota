"""Clothing mask of the card portrait (ACR base.png, 640x852): the black ACR polo incl. logo + red trims.
Writes work/cloth_mask.png (uint8 0..255, hard) and work/cloth_overlay.png for a visual check.
Read-only on the ACR repo."""
import cv2
import numpy as np
from pathlib import Path

ACR = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment")
W = Path(r"D:\galaxy_toyota_bot\face\work")
b = cv2.imread(str(ACR / "path_b" / "mouths" / "base.png"))[..., ::-1].astype(np.int32)
a = cv2.imread(str(ACR / "prepared" / "face.png"), cv2.IMREAD_UNCHANGED)[..., 3].astype(np.float32) / 255
H, Wd = b.shape[:2]
R, G, B = b[..., 0], b[..., 1], b[..., 2]
mx = b.max(2)
yy, xx = np.mgrid[0:H, 0:Wd]
fabric = (mx < 85) & ((R - B) < 8)
# logo (ACR wordmark + car swoosh) and red collar / logo trims
logo = (xx > 415) & (xx < 640) & (yy > 665) & (yy < 765)
red = (R > 110) & (G < 90) & (B < 100) & (yy > 470) & (xx > 380)
m = (fabric | red | logo) & (yy > 440) & (a > 0.2)
m = m.astype(np.uint8)
m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
n, lab, st, _ = cv2.connectedComponentsWithStats(m)
keep = np.zeros_like(m)
for i in range(1, n):
    if st[i, cv2.CC_STAT_AREA] > 1500:
        keep[lab == i] = 1
# fill small holes (buttons, logo letters, specular)
inv = 1 - keep
n, lab, st, _ = cv2.connectedComponentsWithStats(inv)
for i in range(1, n):
    if st[i, cv2.CC_STAT_AREA] < 400:
        keep[lab == i] = 1
keep[(logo) & (a > 0.5)] = 1
cv2.imwrite(str(W / "cloth_mask.png"), keep * 255)
ov = b[..., ::-1].astype(np.float32).copy()
ov[keep > 0] = ov[keep > 0] * 0.4 + np.array([0, 255, 0]) * 0.6
cv2.imwrite(str(W / "cloth_overlay.png"), ov.astype(np.uint8))
print("mask px", int(keep.sum()))
