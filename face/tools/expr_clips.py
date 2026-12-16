"""Silent expression clips for Neha (red polo), made from her own photo. CPU only, no credits.

    D:/musetalk/.venv/Scripts/python.exe face/tools/expr_clips.py --stills OUT.png     peak pose of every expression
    D:/musetalk/.venv/Scripts/python.exe face/tools/expr_clips.py [name ...]           render WebM (VP9 + alpha, no audio)

Uses the motion fields of m3_clips_gt.py but not its "calm pass" (which flattens every expression), and adds channels that
file does not have: mouth corners, lip press, inner brows, one brow, eyelids. Every clip starts and ends on the photo pose.
Output: face/expressions_silent/<name>.webm. Never writes into the live clip folders.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m3_clips_gt as m3  # noqa: E402
from m3_clips_gt import blink, breath, bump, env, hold, nod, wander, _shake  # noqa: E402

OUT = m3.GT / "expressions_silent"
FPS = 24
BASE = ("yaw", "pitch", "roll", "brow", "gx", "gy", "esmile", "breath", "sway", "lean")


class Face(m3.Fields):
    """adds local warps. Units: px on the 1x photo at value 1. Sign: + = the skin moves up / outwards."""

    def __init__(self):
        super().__init__()
        P = m3.FACE
        ml, mr = P["mouth_left"], P["mouth_right"]
        self.mw = mr[0] - ml[0]
        u = self.mw / 60.0                                  # scale with the face
        cx = 0.5 * (ml[0] + mr[0]); my = 0.5 * (ml[1] + mr[1])
        g = lambda x, y, sx, sy: np.exp(-((self.xx - x) / sx) ** 2 - ((self.yy - y) / sy) ** 2)   # noqa: E731
        z = np.zeros((self.H, self.W, 2), np.float32)
        s = self.mw
        cl, cr = g(ml[0], ml[1], .34 * s, .34 * s), g(mr[0], mr[1], .34 * s, .34 * s)
        ckl, ckr = g(ml[0] - .25 * s, ml[1] - .45 * s, .45 * s, .45 * s), g(mr[0] + .25 * s, mr[1] - .45 * s, .45 * s, .45 * s)
        up, dn = z.copy(), z.copy()
        # smile: corners up and out, cheeks follow. backward map: content up = +dy, content left = +dx
        up[..., 1] = 4.0 * u * (cl + cr) + 1.8 * u * (ckl + ckr)
        up[..., 0] = 3.4 * u * (cl - cr) + 0.8 * u * (ckl - ckr)
        dn[..., 1] = -3.4 * u * (cl + cr)                   # corners down
        dn[..., 1] += 1.1 * u * g(cx, my, .3 * s, .3 * s)   # centre pushed up a touch
        one = z.copy()
        one[..., 1], one[..., 0] = 3.6 * u * cr, -3.0 * u * cr
        press = z.copy()                                    # lips pressed: thinner, same line
        press[..., 1] = (self.yy - my) * 0.42 * g(cx, my, .62 * s, .26 * s)
        purse = z.copy()                                    # lips narrower
        purse[..., 0] = (self.xx - cx) * 0.22 * g(cx, my, .62 * s, .4 * s)
        bl, br = P["brow_l"], P["brow_r"]
        d = br[0] - bl[0]
        il, ir = bl[0] + .25 * d, br[0] - .25 * d           # inner ends
        by = 0.5 * (bl[1] + br[1])
        inner = z.copy()                                    # sad / caring brows: inner ends up, outer a little down
        inner[..., 1] = 4.6 * u * (g(il, by, .17 * d, .22 * d) + g(ir, by, .17 * d, .22 * d)) \
            - 1.6 * u * (g(bl[0] - .12 * d, by, .18 * d, .16 * d) + g(br[0] + .12 * d, by, .18 * d, .16 * d))
        b1 = z.copy()
        b1[..., 1] = 5.0 * u * g(br[0], br[1], .30 * d, .20 * d)
        wide = z.copy()                                     # eyes wider: upper lid up, lower lid down a little
        for k in "lr":
            t, b = P[f"eye_{k}_top"], P[f"eye_{k}_bottom"]
            ew = abs(P[f"eye_{k}_outer"][0] - P[f"eye_{k}_inner"][0])
            wide[..., 1] += 2.4 * u * g(t[0], t[1] - 1, .42 * ew, .22 * ew) - 0.7 * u * g(b[0], b[1] + 1, .42 * ew, .2 * ew)
        look = z.copy()                                     # both irises slide sideways inside the lids (+ = image right)
        for k in "lr":
            o, i, t, b = (P[f"eye_{k}_{q}"] for q in ("outer", "inner", "top", "bottom"))
            look[..., 0] -= 7.5 * u / 1.6 * g(.5 * (o[0] + i[0]), .5 * (t[1] + b[1]) + 1, 17, 8.5)
        self.X = {"look": look, "corner_up": up, "corner_dn": dn, "smirk": one, "press": press, "purse": purse, "inner": inner, "brow1": b1, "wide": wide}

    def field(self, p):
        fl = super().field(p)
        loc = None
        for k, f in self.X.items():
            v = float(p.get(k, 0.0))
            if abs(v) > 1e-3:
                loc = f * v if loc is None else loc + f * v
        if loc is None:
            return fl
        # local warps live on the photo, so they ride the moving head
        mx, my = self.xx + fl[..., 0], self.yy + fl[..., 1]
        return fl + cv2.remap(loc.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def drift(t, T, s, a=1.0):
    """small living motion under every expression, zero at both ends"""
    e = env(t, T, .8, .8)
    return dict(yaw=a * e * wander(t, [(.8, 3.7, s), (.3, 1.6, s * 2)]), pitch=a * e * wander(t, [(.5, 2.9, s + 1)]),
                roll=a * e * wander(t, [(.5, 4.3, s + 2)]), breath=breath(t, T, 3.8, 1.3), sway=.4 * e * wander(t, [(1., 5., s)]))


def mix(t, T, s, a=1.0, **kw):
    p = drift(t, T, s, a)
    for k, v in kw.items():
        p[k] = p.get(k, 0) + v
    return p


# name: (seconds, time of the peak pose, curves)
E = {
    "empathy": (4.5, 2.2, lambda t, T: mix(t, T, .3, .7, inner=1.0 * hold(t, .3, 4.1, .7), corner_dn=.35 * hold(t, .4, 4., .7),
        roll=-3.6 * hold(t, .3, 4.2, .9), pitch=1.8 * hold(t, .3, 4.2, .8) + nod(t, 2.5, 2.2, .5), blink=np.maximum(blink(t, [(1.3, 1.6), 3.7]), .10 * hold(t, .4, 4., .6)))),
    "concern": (4.0, 1.9, lambda t, T: mix(t, T, 1.2, .7, brow=-9 * hold(t, .2, 3.6, .5), inner=.7 * hold(t, .3, 3.6, .5), corner_dn=.55 * hold(t, .3, 3.6, .5),
        pitch=1.8 * hold(t, .3, 3.6, .7), lean=.018 * hold(t, .2, 3.8, .9), blink=blink(t, [1.2, 3.1]))),
    "sorry": (4.5, 2.0, lambda t, T: mix(t, T, 2.1, .5, inner=1.1 * hold(t, .2, 4., .6), corner_dn=.45 * hold(t, .3, 3.6, .6), press=.5 * hold(t, .5, 2.6, .5),
        pitch=4.2 * hold(t, .4, 3.3, .8), roll=2.2 * hold(t, .4, 4., .9), gy=-7 * hold(t, .7, 2.6, .3), blink=blink(t, [(.7, 1.5), (2.75, 1.4)]))),
    "surprise": (3.0, .9, lambda t, T: mix(t, T, 3.0, .6, brow=16 * hold(t, .1, 2.2, .25), wide=1.0 * hold(t, .1, 2.0, .22), pitch=-3.0 * hold(t, .1, 2.2, .35),
        lean=-.014 * hold(t, .1, 2.3, .4), corner_up=.45 * hold(t, 1.1, 2.8, .5), esmile=.3 * hold(t, 1.1, 2.8, .5), blink=blink(t, [2.15]))),
    "curious": (4.0, 2.0, lambda t, T: mix(t, T, 4.4, .7, brow1=1.0 * hold(t, .4, 3.4, .4), brow=3 * hold(t, .4, 3.4, .4), roll=4.0 * hold(t, .3, 3.6, .7),
        yaw=2.0 * hold(t, .3, 3.6, .8), wide=.35 * hold(t, .4, 3.3, .4), smirk=.35 * hold(t, .6, 3.4, .5), lean=.014 * hold(t, .3, 3.7, .9), blink=blink(t, [1.1, 3.5]))),
    "agree_yes": (3.0, .65, lambda t, T: mix(t, T, 5.1, .5, pitch=nod(t, .65, 5.0, .34) + nod(t, 1.35, 4.0, .32) + nod(t, 2.0, 2.2, .3),
        corner_up=.6 * hold(t, .3, 2.8, .5), esmile=.45 * hold(t, .3, 2.8, .5), brow=3 * bump(t, .5, .4), blink=blink(t, [1.7]))),
    "gentle_no": (3.4, 1.0, lambda t, T: mix(t, T, 6.0, .4, yaw=_shake(t, .4, 7.5, 2.0), inner=.6 * hold(t, .2, 3., .5), press=.7 * hold(t, .3, 2.8, .4),
        corner_dn=.25 * hold(t, .3, 2.8, .4), pitch=1.2 * hold(t, .3, 3., .5), blink=blink(t, [2.6]))),
    "think_aside": (4.2, 1.9, lambda t, T: mix(t, T, 7.3, .6, look=1.5 * hold(t, .4, 3., .16), gx=8 * hold(t, .4, 3., .2), gy=7 * hold(t, .4, 3., .2), yaw=3.5 * hold(t, .5, 3.2, .6),
        roll=-2.2 * hold(t, .5, 3.2, .7), purse=.7 * hold(t, .6, 2.9, .4), smirk=.3 * hold(t, .6, 2.9, .4), brow=-3 * hold(t, .5, 2.8, .4), blink=blink(t, [.38, 3.05]))),
    "warm_smile": (4.0, 2.0, lambda t, T: mix(t, T, 8.2, .8, corner_up=1.0 * hold(t, .2, 3.8, .8), esmile=.7 * hold(t, .3, 3.8, .8), roll=2.6 * hold(t, .3, 3.7, .9),
        brow=2 * bump(t, .7, .6), pitch=nod(t, 1.5, 2.4, .45), blink=blink(t, [(1.6, 1.3), 3.2]))),
    "proud_confident": (3.8, 1.9, lambda t, T: mix(t, T, 9.4, .6, pitch=-2.6 * hold(t, .3, 3.5, .7), corner_up=.65 * hold(t, .3, 3.5, .6), esmile=.4 * hold(t, .3, 3.5, .6),
        press=.3 * hold(t, .4, 3.3, .5), brow=2.5 * bump(t, .8, .6), blink=blink(t, [1.4, 3.1]))),
    "playful": (3.4, 1.6, lambda t, T: mix(t, T, 10.1, .7, smirk=1.0 * hold(t, .2, 3.1, .4), corner_up=.3 * hold(t, .3, 3.1, .5), brow1=.8 * hold(t, .5, 2.4, .3),
        roll=-3.2 * hold(t, .2, 3.1, .6), esmile=.35 * hold(t, .3, 3.1, .5), blink=blink(t, [2.6]))),
    "relief": (4.0, 2.5, lambda t, T: mix(t, T, 11.5, .5, brow=4 * bump(t, .7, .6), blink=blink(t, [(1.5, 1.5), 3.4]), pitch=-2.0 * bump(t, .8, .7) + 2.8 * bump(t, 1.9, .9),
        corner_up=.75 * hold(t, 1.3, 3.8, .7), esmile=.45 * hold(t, 1.4, 3.8, .7), breath=2.2 * bump(t, .9, .9))),
    "focus_listen": (5.0, 2.4, lambda t, T: mix(t, T, 12.2, .7, lean=.024 * hold(t, .2, 4.8, 1.), brow=-7 * hold(t, .4, 4.4, .7), roll=2.4 * hold(t, .3, 4.6, 1.),
        pitch=1. * hold(t, .3, 4.6, .9) + nod(t, 1.7, 2.6, .36) + nod(t, 3.6, 2.2, .36), press=.3 * hold(t, .6, 4.2, .6), blink=blink(t, [1.1, 2.9, 4.3]))),
    "confused": (3.8, 1.8, lambda t, T: mix(t, T, 13.6, .6, brow=-15 * hold(t, .3, 3.2, .4), brow1=.9 * hold(t, .4, 3.2, .4), roll=-4.0 * hold(t, .3, 3.4, .6),
        purse=.5 * hold(t, .5, 3., .4), corner_dn=.35 * hold(t, .4, 3.1, .4), yaw=-1.6 * hold(t, .3, 3.4, .7), blink=blink(t, [1.0, 1.35, 3.3]))),
    "excited": (3.2, 1.0, lambda t, T: mix(t, T, 14.4, .8, brow=12 * hold(t, .1, 2.4, .3), wide=.5 * hold(t, .1, 2., .3), corner_up=1.15 * hold(t, .1, 3., .45), esmile=.5 * hold(t, .2, 3., .5),
        pitch=nod(t, .8, 3.6, .3) + nod(t, 1.5, 2.8, .3), lean=.012 * hold(t, .1, 2.9, .5), blink=blink(t, [2.3]))),
}


GAIN = {"corner_up": 1.75, "corner_dn": 1.5, "smirk": 1.8, "purse": 1.5, "brow1": 1.5, "wide": 1.5}   # tuned by eye on --stills


def curves(name):
    T, pk, fn = E[name]
    n = int(round(T * FPS)) + 1
    t = np.arange(n) / FPS
    p = {k: np.asarray(v, float) * np.ones(n) * GAIN.get(k, 1.0) for k, v in fn(t, T).items()}
    e = env(t, T, .25, .3)
    return n, int(round(pk * FPS)), {k: (v if k == "breath" else v * e) for k, v in p.items()}


def at(p, i):
    return {k: float(v[i]) for k, v in p.items()}


def stills(F, dst):
    x0, y0, x1, y1 = m3.BOX
    cells = [("photo", {})] + [(k, None) for k in E]
    tiles = []
    for k, p in cells:
        if p is None:
            _, i, c = curves(k); p = at(c, i)
        im = F.frame(p)[0][max(0, y0 - 20):y1 + 20, x0:x1]
        im = cv2.resize(im, (330, int(330 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA)
        tiles.append(cv2.putText(im.copy(), k, (8, 24), 0, .7, (200, 0, 0), 2))
    rows = [np.hstack((tiles + [np.zeros_like(tiles[0])] * 8)[r:r + 4]) for r in range(0, len(tiles), 4)]
    cv2.imwrite(dst, cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR))


def render(F, name):
    n, _, p = curves(name)
    tmp, out = OUT / f"_{name}.webm", OUT / f"{name}.webm"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{F.W}x{F.H}", "-r", str(FPS), "-i", "-",
                           "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "24", "-deadline", "good", "-cpu-used", "3",
                           "-threads", "2", "-g", "240", "-auto-alt-ref", "0", str(tmp)], stdin=subprocess.PIPE)
    for i in range(n):
        F.frame(at(p, i))
        ff.stdin.write(F.rgba.tobytes())
    ff.stdin.close()
    if ff.wait():
        raise RuntimeError(f"ffmpeg failed on {name}")
    tmp.replace(out)
    print(f"{out.name} {n} frames {out.stat().st_size // 1024} KB", flush=True)


if __name__ == "__main__":
    cv2.setNumThreads(2)
    a = sys.argv[1:]
    F = Face()
    if a[:1] == ["--stills"]:
        stills(F, a[1])
    else:
        for k in (a or list(E)):
            render(F, k)
