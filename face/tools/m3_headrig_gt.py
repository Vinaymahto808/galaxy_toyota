"""Whole-head rig for the Neha motion-3D takes (?face=v2, 2026-12-09, owner: "pura head ka hair move krna chaiye but esme
half head ho rha h or body bhi").

Why: LivePortrait (m3_clips_gt.py) warps only its face crop and pastes it back into the photo through a soft crop mask.
Measured on m3_tilt (phase correlation per region vs frame 0): the face and the hair beside the temples move with the
head (up to -8 / -11 px and 1.4 deg roll), but the crown (y < 80) and the long hair below the jaw (y > 420) move 0 px,
so the head looks cut in half, and the shoulders only move sub-pixel.

What this does, per frame (offline, the browser keeps playing one compositor-driven <video>):
  1. the WHOLE photo is resampled (bicubic: the logo keeps its sharpness under sub-pixel shifts) through a smooth displacement field: head weight W = 1 over the head (crown, side hair,
     ears + earrings, forehead) -> the take's own photo->frame affine `m` (the same transform the lip grid uses); the neck
     fades out to the collar, the long side hair fades out from the jaw (y 430) to y 650 so the hair tips ride the
     shoulders; the black shirt (incl. the TOYOTA logo) has W = 0 and moves by a pure translation only (no warp);
  2. the shoulders / torso move by the take's own lower-body track (x3 for talk takes, which were sub-pixel) plus a
     small, 3-frame-lagged follow of the head (22 % x, 15 % y), faded to 0 at every cut point and at both ends, so the
     cut grammar (cut frames == the photo) is unchanged;
  3. LivePortrait's own pixels are kept only INSIDE the face (brows, eyes, nose, mouth, cheeks: blinks, gaze, brow and
     smile animation) through a feathered mask that is itself moved by `m`; inside that region the LP face already moves
     by `m`, so the feather shows no seam.
  The backdrop moves with the head where W > 0 (a plain gradient: invisible), so nothing behind the head is revealed.

Output: hv2_<file> next to the source (mp4 + VP9-alpha webm) and hv2_<track> (same `m`, `b` = the body shift baked in),
in prepared/clips_neha_lp (served by /avatar_clips/ for set=neha_lp through the base-folder fallback). The old takes are
not touched.  Usage: python m3_headrig_gt.py [names...] [--only-preview]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
PREP = ROOT / "face" / "assets" / "prepared"
LP, RX = PREP / "clips_neha_lp", PREP / "clips_neha_rx2d"
OUT = LP
BODY_TRACK = ROOT / "face" / "assets" / "path_b" / "mouths" / "body_track_lp.json"
H, W = 852, 640
# takes not served under ?face=v2 (QA 2026-12-09: ghosted eyelids, jitter); recall is never used
SKIP = {"tilt", "concern", "nod_b", "nod_slow", "talk_x2", "thanks_a", "urg_b"}
FOLLOW_X, FOLLOW_Y, LAG = 0.22, 0.15, 3
NECK = (318.0, 430.0)


def _blur(a: np.ndarray, s: float) -> np.ndarray:
    im = Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(s))).astype(np.float32) / 255


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def face_mask() -> np.ndarray:
    """LP's pixels are kept here (photo coords): brows + eyes band and the cheeks-to-chin oval, feathered"""
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    d.ellipse([320 - 74, 300 - 128, 320 + 74, 300 + 120], fill=255)
    d.rounded_rectangle([226, 160, 414, 252], radius=30, fill=255)
    return _blur(np.asarray(im).astype(np.float32) / 255, 9)


def head_weight(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    y = np.arange(H, dtype=np.float32)[:, None] * np.ones((1, W), np.float32)
    x = np.ones((H, 1), np.float32) * np.arange(W, dtype=np.float32)[None, :]
    r, b = rgb[..., 0].astype(np.float32), rgb[..., 2].astype(np.float32)
    lum = rgb.astype(np.float32).mean(-1)
    shirt = ((r - b) < 4) & (lum < 95)                       # the black shirt is neutral / bluish; hair is warm brown
    shirt = _blur(shirt.astype(np.float32), 2.0) > 0.5
    person = alpha > 127
    centre = _smooth(205, 245, x) * (1 - _smooth(395, 435, x))   # neck column vs side hair
    r_neck = 1 - _smooth(425, 485, y)
    r_hair = 1 - _smooth(430, 650, y)
    R = centre * r_neck + (1 - centre) * r_hair
    hc = np.where(y < 430, 1.0, (person & ~shirt).astype(np.float32))
    return _blur(R * hc, 6)


def _bilinear(img: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    px = np.clip(px, 0, W - 1.001)
    py = np.clip(py, 0, H - 1.001)
    x0 = px.astype(np.int32)
    y0 = py.astype(np.int32)
    fx = (px - x0)[..., None] if img.ndim == 3 else px - x0
    fy = (py - y0)[..., None] if img.ndim == 3 else py - y0
    a = img[y0, x0]
    b = img[y0, x0 + 1]
    c = img[y0 + 1, x0]
    d = img[y0 + 1, x0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def _decode(path: Path, rgba: bool) -> np.ndarray:
    args = ["ffmpeg", "-v", "error"] + (["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []) + [
        "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgba" if rgba else "rgb24", "-"]
    raw = subprocess.run(args, capture_output=True, check=True).stdout
    ch = 4 if rgba else 3
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, ch)


def _src(name: str) -> Path:
    return RX / name if (RX / name).is_file() else LP / name


# head patches (photo px: centre x, y, half-width, half-height) for the per-frame head fit. The take's `m` is fitted on
# the lips only and is a poor head transform (m3_tilt frame 18: m says the eyes move -6.6 px in x, they move -1; the
# forehead +3): LivePortrait's head turns about the neck, so the head rig fits its own similarity transform to these
# (no eyes / mouth: blinks, gaze and lips would bias it)
PATCHES = [(320, 128, 40, 28), (320, 252, 20, 20), (320, 292, 24, 20), (178, 312, 20, 32), (460, 312, 20, 32),
           (238, 384, 24, 24), (400, 384, 24, 24), (318, 428, 32, 18), (204, 176, 24, 32), (438, 176, 24, 32)]


def _gray(f: np.ndarray) -> np.ndarray:
    return f[..., :3].astype(np.float64) @ np.array([0.299, 0.587, 0.114])


def _pc(a: np.ndarray, b: np.ndarray):
    """sub-pixel shift of b against a (phase correlation + parabola)"""
    a = a - a.mean()
    b = b - b.mean()
    w = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    F = np.fft.fft2(a * w)
    G = np.fft.fft2(b * w)
    R = np.conj(F) * G
    R /= np.abs(R) + 1e-9
    r = np.real(np.fft.ifft2(R))
    y, x = np.unravel_index(np.argmax(r), r.shape)
    hh, ww = r.shape

    def sub(c0, cm, cp):
        d = cm - 2 * c0 + cp
        return 0.0 if abs(d) < 1e-12 else 0.5 * (cm - cp) / d
    dx = x + sub(r[y, x], r[y, (x - 1) % ww], r[y, (x + 1) % ww])
    dy = y + sub(r[y, x], r[(y - 1) % hh, x], r[(y + 1) % hh, x])
    if dx > ww / 2:
        dx -= ww
    if dy > hh / 2:
        dy -= hh
    return dx, dy, float(r.max())


def head_track(frames: np.ndarray) -> np.ndarray:
    """per frame [a, b, c, d, e, f] (canvas setTransform order) of the head: a similarity fit, two passes (the second
    re-centres each patch on the first estimate so large moves stay inside the window), temporally smoothed"""
    g0 = _gray(frames[0])
    N = len(frames)
    out = np.zeros((N, 4))
    est = np.zeros(4)                                         # (s cos - 1, s sin, tx, ty)
    for i in range(N):
        g = _gray(frames[i])
        for _ in range(2):
            A, Y, Wt = [], [], []
            ca, sb, tx, ty = 1 + est[0], est[1], est[2], est[3]
            for (cx, cy, hx, hy) in PATCHES:
                px, py = ca * cx - sb * cy + tx, sb * cx + ca * cy + ty   # where the patch is now (estimate)
                ox, oy = int(round(px - cx)), int(round(py - cy))
                y0, x0 = cy - hy, cx - hx
                if y0 + oy < 0 or x0 + ox < 0 or cy + hy + oy > H or cx + hx + ox > W:
                    continue
                dx, dy, q = _pc(g0[y0:cy + hy, x0:cx + hx], g[y0 + oy:cy + hy + oy, x0 + ox:cx + hx + ox])
                mx, my = ox + dx, oy + dy
                A += [[cx, -cy, 1, 0], [cy, cx, 0, 1]]
                Y += [cx + mx, cy + my]
                Wt += [q, q]
            A, Y, Wt = np.array(A, float), np.array(Y, float), np.array(Wt, float)
            for _k in range(3):                               # reweighted: drop the worst patch residuals
                sw = np.sqrt(Wt)
                sol, *_ = np.linalg.lstsq(A * sw[:, None], Y * sw, rcond=None)
                res = np.abs(A @ sol - Y).reshape(-1, 2).max(1)
                lim = max(1.0, 2.5 * np.median(res))
                Wt = Wt * np.repeat(res <= lim, 2)
            est = np.array([sol[0] - 1, sol[1], sol[2], sol[3]])
        out[i] = est
    k = np.array([1, 2, 3, 2, 1], float)
    k /= k.sum()
    sm = np.stack([np.convolve(np.pad(out[:, j], 2, mode="edge"), k, mode="valid") for j in range(4)], 1)
    sm[0] = 0
    ca, sb = 1 + sm[:, 0], sm[:, 1]
    return np.stack([ca, sb, -sb, ca, sm[:, 2], sm[:, 3]], 1)


PAD, STEP = 32, 12


class Rig:
    def __init__(self):
        self.fm = Image.fromarray(np.clip(face_mask() * 255 + 0.5, 0, 255).astype(np.uint8))
        # mesh corners (output px); the last row/column is always the frame edge (640 is not a multiple of STEP)
        xs = np.array(sorted(set(range(0, W, STEP)) | {W}), np.float64)
        ys = np.array(sorted(set(range(0, H, STEP)) | {H}), np.float64)
        gx, gy = np.meshgrid(xs, ys)
        self.gx, self.gy = gx, gy
        self._hw = None
        self.cls = None

    @property
    def hw(self):
        return self._hw

    @hw.setter
    def hw(self, v):
        """Also classify every mesh cell: 0 = pure body shift, 1 = pure head affine, -1 = blend.
        Runs of 0/1 cells are linear maps, so they merge into one quad (exact, ~10x fewer PIL calls)."""
        self._hw = v
        self.cls = None
        if v is None:
            return
        M = 16                                                  # > max displacement, so source px stay in class
        ny, nx = self.gx.shape
        cls = np.full((ny - 1, nx - 1), -1, np.int8)
        for j in range(ny - 1):
            y0, y1 = int(self.gy[j, 0]), int(self.gy[j + 1, 0])
            for i in range(nx - 1):
                x0, x1 = int(self.gx[0, i]), int(self.gx[0, i + 1])
                blk = v[max(0, y0 - M):min(H, y1 + M), max(0, x0 - M):min(W, x1 + M)]
                lo, hi = float(blk.min()), float(blk.max())
                cls[j, i] = 0 if hi <= 0 else 1 if lo >= 1 else -1
        self.cls = cls

    def body_shift(self, n, c, tr, bt, h):
        m = np.asarray(h, np.float64)
        N = len(m)
        b = np.array(tr.get("b") or (bt.get(n) or {}).get("b") or [[0, 0]] * N, np.float64)[:N]
        if len(b) < N:
            b = np.concatenate([b, np.repeat(b[-1:], N - len(b), 0)])
        gain = 3.0 if c.get("cat", "").startswith("talk") else 1.0
        nx, ny = NECK
        hx = m[:, 0] * nx + m[:, 2] * ny + m[:, 4] - nx
        hy = m[:, 1] * nx + m[:, 3] * ny + m[:, 5] - ny
        lag = np.concatenate([np.zeros(LAG), np.arange(N - LAG)]).astype(int) if N > LAG else np.zeros(N, int)
        s = b * gain + np.stack([FOLLOW_X * hx[lag], FOLLOW_Y * hy[lag]], 1)
        fps = tr.get("fps", 24)
        t = np.arange(N) / fps
        stops = [0.0, (N - 1) / fps] + [float(x) for x in (c.get("cuts") or [])]
        dist = np.min(np.abs(t[:, None] - np.array(stops)[None, :]), 1)
        env = _smooth(0.0, 0.25, dist)
        return s * env[:, None]

    def mesh(self, m, s):
        """PIL MESH data: every STEP x STEP output cell -> its source quad (inverse of the displacement field)"""
        a, b_, c, d, e, f = m
        qx, qy = self.gx, self.gy
        px, py = qx.copy(), qy.copy()
        hw = self.hw
        for _ in range(4):                                    # p = q - D(p), D = W*(m(p)-p) + (1-W)*s
            xi = np.clip(np.rint(px).astype(int), 0, W - 1)
            yi = np.clip(np.rint(py).astype(int), 0, H - 1)
            w = hw[yi, xi]
            mx = a * px + c * py + e - px
            my = b_ * px + d * py + f - py
            px = qx - (w * mx + (1 - w) * s[0])
            py = qy - (w * my + (1 - w) * s[1])
        px, py = px + PAD, py + PAD
        data = []
        ny, nx = qx.shape
        cls = self.cls
        for j in range(ny - 1):
            i = 0
            while i < nx - 1:
                k = i + 1
                if cls is not None and cls[j, i] >= 0:
                    while k < nx - 1 and cls[j, k] == cls[j, i]:
                        k += 1
                box = (int(qx[j, i]), int(qy[j, i]), int(qx[j, k]), int(qy[j + 1, i]))
                quad = (px[j, i], py[j, i], px[j + 1, i], py[j + 1, i], px[j + 1, k], py[j + 1, k], px[j, k], py[j, k])
                data.append((box, quad))
                i = k
        return data

    def face_k(self, m):
        a, b_, c, d, e, f = m
        det = a * d - b_ * c
        inv = (d / det, -c / det, (c * f - d * e) / det, -b_ / det, a / det, (b_ * e - a * f) / det)
        return np.asarray(self.fm.transform((W, H), Image.AFFINE, inv, resample=Image.BILINEAR)).astype(np.float32)[..., None] / 255

    def frame(self, Ppad: Image.Image, clip: np.ndarray, mesh, k) -> np.ndarray:
        """Ppad: padded photo (RGBa premultiplied or RGB); clip: this frame, float premultiplied"""
        warped = np.asarray(Ppad.transform((W, H), Image.MESH, mesh, resample=Image.BICUBIC)).astype(np.float32)
        return clip * k + warped * (1 - k)


def premul(fr: np.ndarray) -> np.ndarray:
    x = fr.astype(np.float32)
    if x.shape[-1] == 4:
        x[..., :3] *= x[..., 3:4] / 255
    return x


def padded(fr0: np.ndarray) -> Image.Image:
    p = np.pad(fr0, ((PAD, PAD), (PAD, PAD), (0, 0)), mode="edge")
    if p.shape[-1] == 4:
        return Image.fromarray(p, "RGBA").convert("RGBa")
    return Image.fromarray(p, "RGB")


def unpremul(x: np.ndarray, bg: np.ndarray | None) -> np.ndarray:
    if x.shape[-1] == 4:
        a = x[..., 3:4]
        rgb = np.where(a > 0.5, x[..., :3] * 255 / np.maximum(a, 1e-3), bg if bg is not None else 0)
        x = np.concatenate([rgb, a], -1)
    return np.clip(x + 0.5, 0, 255).astype(np.uint8)


def _encode(frames: np.ndarray, out: Path, alpha: bool, fps: int, tmpdir: Path | None = None):
    # encoded off D: (little free space there), then moved in
    tmp = (tmpdir or out.parent) / ("tmp_" + out.name)
    if alpha:
        enc = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "37", "-b:v", "0", "-row-mt", "1",
               "-deadline", "good", "-cpu-used", "5", "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1"]
        pf = "rgba"
    else:
        enc = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-preset", "medium", "-movflags", "+faststart"]
        pf = "rgb24"
    args = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pf, "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
            "-an", *enc, str(tmp)]
    subprocess.run(args, input=frames.tobytes(), check=True)
    import shutil
    shutil.move(str(tmp), str(out))


def bake(rig: Rig, n: str, c: dict, bt: dict, preview_only=False, tmpdir: Path | None = None):
    tr = json.loads(_src(c["track"]).read_text(encoding="utf-8"))
    fps = int(tr.get("fps", 24))
    files = {k: f for k, f in (("webm", c.get("alpha")), ("mp4", c["file"])) if f}
    fr = {k: _decode(_src(f), k == "webm") for k, f in files.items()}
    hsrc = fr.get("webm", fr.get("mp4"))
    N0 = min(len(tr["m"]), len(hsrc))
    h = head_track(hsrc[:N0])
    s_all = rig.body_shift(n, c, {**tr, "m": tr["m"][:N0]}, bt, h)
    if rig.hw is None and "webm" in fr:
        rig.hw = head_weight(fr["webm"][0][..., :3], fr["webm"][0][..., 3])
    N = min([len(tr["m"])] + [len(v) for v in fr.values()])
    pads = {k: padded(v[0]) for k, v in fr.items()}
    res = {k: np.empty((N,) + v.shape[1:], np.uint8) for k, v in fr.items()}
    bg = fr["webm"][0][..., :3].astype(np.float32) if "webm" in fr else None
    for i in range(N):
        mesh, k = rig.mesh(h[i], s_all[i]), rig.face_k(h[i])
        for kind in fr:
            res[kind][i] = unpremul(rig.frame(pads[kind], premul(fr[kind][i]), mesh, k), bg if kind == "webm" else None)
    del fr
    if not preview_only:
        for kind, fname in files.items():
            _encode(res[kind], OUT / ("hv2_" + fname), kind == "webm", fps, tmpdir)
        t2 = dict(tr)
        t2["b"] = [[round(float(x), 2), round(float(y), 2)] for x, y in s_all]
        t2["h"] = [[round(float(v), 5) for v in r] for r in h]   # the head rig's own per-frame transform (m stays the lips')
        t2["headrig"] = {"tool": "face/tools/m3_headrig_gt.py", "follow": [FOLLOW_X, FOLLOW_Y], "lag": LAG}
        (OUT / ("hv2_" + c["track"])).write_text(json.dumps(t2, separators=(",", ":")), encoding="utf-8")
    return res, s_all, h


def manifest() -> dict:
    base = json.loads((LP / "motion3d.json").read_text(encoding="utf-8"))
    ov = RX / "reactions.json"
    if (RX / "ACTIVE").is_file() and ov.is_file():
        o = json.loads(ov.read_text(encoding="utf-8"))
        rep = set(o.get("replace_cats") or [])
        clips = {k: v for k, v in base["clips"].items() if v.get("cat") not in rep}
        clips.update({k: v for k, v in o["clips"].items() if isinstance(v, dict) and v.get("cat")})
        base["clips"] = clips
    return base


def main(argv):
    preview = "--only-preview" in argv
    names = [a for a in argv if not a.startswith("--")]
    man = manifest()
    bt = (json.loads(BODY_TRACK.read_text(encoding="utf-8")).get("clips") or {}) if BODY_TRACK.is_file() else {}
    rig = Rig()
    todo = names or [n for n in man["clips"] if n not in SKIP]
    for n in todo:
        c = man["clips"][n]
        if not names and (OUT / ("hv2_" + (c.get("alpha") or c["file"]))).is_file() and (OUT / ("hv2_" + c["track"])).is_file() \
                and (OUT / ("hv2_" + c["file"])).is_file():
            continue
        t0 = time.time()
        bake(rig, n, c, bt, preview, Path(os.environ.get("TEMP") or OUT))
        print(f"{n}: {time.time() - t0:.1f} s", flush=True)
    if not preview:
        write_index(man)


def write_index(man=None):
    """hv2_index.json: the takes that have all three hv2_ files (embed.html fv2Clips serves only these under ?face=v2)"""
    man = man or manifest()
    done = [n for n, c in man["clips"].items() if n not in SKIP and all((OUT / ("hv2_" + f)).is_file()
            for f in (c["file"], c["track"]) + ((c["alpha"],) if c.get("alpha") else ()))]
    ver = "hv2-%x" % max((OUT / ("hv2_" + man["clips"][n]["file"])).stat().st_mtime_ns for n in done) if done else "hv2"
    (OUT / "hv2_index.json").write_text(json.dumps({"version": ver, "clips": done, "skip": sorted(SKIP),
                                                    "tool": "face/tools/m3_headrig_gt.py"}, indent=1), encoding="utf-8")
    print("index:", len(done), "takes")


if __name__ == "__main__":
    if sys.argv[1:] == ["--index"]:
        write_index()
    else:
        main(sys.argv[1:])
