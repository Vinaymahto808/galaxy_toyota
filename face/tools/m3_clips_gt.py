"""Motion-3D clips for Neha's card: head ROTATION from LivePortrait geometry, body breathing / sway, blinks, brows, gaze,
mouth closed, all synthesised from the photo + a few LP keys (m3_keys.py), plus a per-frame mouth transform so the card
can draw the live LivePortrait lip-grid cell onto the moving head.

How a frame is made (all in numpy / OpenCV, ~50 ms):
  1. each key (one pure move: yaw +6, pitch -5, brows up, ...) gives a dense backward field  F_k(p): key(p) = neutral(p + F_k(p))
     (DIS optical flow key -> LP's neutral re-render, so only motion is measured, not LP's texture change)
  2. a clip is a set of curves over time (yaw, pitch, roll in degrees, brow, gaze, eye-smile, blink, lean, breath, sway)
  3. frame(t) = photo (+ the LP eyelid layer during a blink) warped by  sum_k  w_k(t) F_k  + body field(t)
     w_k = curve / key amplitude, the + or - key by sign (piecewise linear: LP's own asymmetry is kept)
  4. mouth transform: the affine that best maps photo coordinates to frame coordinates over the lip-grid mask
     (least squares on the warp field itself, residual reported), [a, b, c, d, e, f] = canvas setTransform order
Every clip starts and ends on the photo itself (all curves 0 with zero slope), so clips chain with hard cuts that
never jump; `cuts` lists further near-neutral frames where the card may switch takes mid-clip.

    tran_moment/liveportrait/.venv/Scripts/python.exe -I tran_moment/liveportrait/scripts/m3_clips.py [--check] [--sheet DIR] [clip ...]

Output: tran_moment/prepared/clips_neha_lp/m3_<clip>.mp4 + m3_<clip>.track.json, and motion3d.json (the card's manifest).
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

# ---- Galaxy Toyota copy (D:/galaxy_toyota_bot/face/tools): same renderer, Toyota portrait paths; ACR repo read-only
TM = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment")           # optional LP geometry helper
GT = Path(r"D:\galaxy_toyota_bot\face")
KEYS = GT / "work" / "m3_keys"
FACE_DIR = Path(os.environ.get("NEHA_FACE_DIR", str(GT / "assets_red")))
DEST = Path(os.environ.get("NEHA_M3_DEST", str(FACE_DIR / "prepared" / "clips_neha_lp")))
MOUTHS = FACE_DIR / "path_b" / "mouths"
PREP = FACE_DIR / "prepared"
FPS = 24
# calm pass (owner 2026-12-01 pm): per family (yaw, pitch, roll soft limits in deg, brow range, head gain, brow gain);
# speaking / idle / listening peak at ~3 / 2.5 / 2 deg, reactions and thinking a little more (a nod must still read)
CALM = {"talk": (3.0, 2.5, 2.0, (-5.0, 4.0), 0.6, 0.45), "idle": (3.0, 2.0, 2.0, (-3.0, 3.0), 0.5, 0.4),
        "listen": (3.0, 2.5, 2.0, (-3.0, 3.5), 0.5, 0.45), "think": (4.0, 3.0, 2.5, (-4.0, 5.0), 0.6, 0.6),
        "react": (3.5, 3.5, 2.5, (-6.0, 5.0), 0.8, 0.55)}
# the eye / cheek smile: only the greeting, a thank-you, a confirmed booking and the post-reply warm reaction
SMILE_CAP = {"talk_g": 0.35, "talk_thanks": 0.4, "talk_book": 0.25, "talk_x": 0.35, "talk_w": 0.28, "talk_trust": 0.18, "warm": 0.6}
GOP = 240              # >= every clip's frame count: one keyframe per clip, no 2 Hz soft/sharp pumping
WEBM_CRF = 36          # VP9 + alpha set (the card's default in Chrome / Edge / Firefox); the MP4 set is the Safari fallback
FACE = json.loads((PREP / "face.json").read_text(encoding="utf-8"))["points"]
sys.path.insert(0, str(TM / "liveportrait" / "scripts"))
try:
    from lp_core import face_crop_box  # noqa: E402
    BOX = face_crop_box(PREP / "face.json")
except ModuleNotFoundError:
    # The renderer only needs the LP crop bounds; key images are already cached and all synthesis below is 2D flow.
    neutral = cv2.imread(str(KEYS / "neutral.png"), cv2.IMREAD_COLOR)
    if neutral is None:
        raise FileNotFoundError(f"cached neutral key missing: {KEYS / 'neutral.png'}")
    hit = np.zeros(neutral.shape[:2], dtype=bool)
    for key in ("yaw_p", "yaw_n", "pitch_p", "pitch_n", "roll_p", "roll_n", "smile"):
        img = cv2.imread(str(KEYS / f"{key}.png"), cv2.IMREAD_COLOR)
        if img is not None:
            hit |= np.max(cv2.absdiff(img, neutral), axis=2) > 8
    yy, xx = np.where(hit)
    if not len(xx):
        raise RuntimeError("could not infer cached LivePortrait key bounds")
    pad = 20
    BOX = (max(0, int(xx.min()) - pad), max(0, int(yy.min()) - pad),
           min(neutral.shape[1], int(xx.max()) + 1 + pad), min(neutral.shape[0], int(yy.max()) + 1 + pad))
AMP = {"yaw": 6.0, "pitch": 5.0, "roll": 4.0, "brow_up": 8.0, "brow_in": 10.0, "gaze_x": 8.0, "gaze_u": 8.0, "gaze_d": 6.0}


# ----------------------------------------------------------------------------------------------- curve helpers
def ss(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)


def env(t, T, a=0.7, b=0.7):
    return ss(t / a) * ss((T - t) / b)


def bump(t, c, w):
    d = np.abs(t - c) / w
    return np.where(d >= 1, 0.0, 0.5 * (1 + np.cos(np.pi * np.minimum(d, 1))))


def hold(t, t0, t1, r=0.35):
    """0 -> 1 between t0 and t0+r, 1 until t1-r, back to 0 at t1 (smootherstep ramps)"""
    return ss((t - t0) / r) * ss((t1 - t) / r)


def wander(t, comps):
    return sum(a * np.sin(2 * np.pi * t / p + ph) for a, p, ph in comps)


def nod(t, c, a, w=0.32):
    """a nod: down (pitch +) then a small rebound up"""
    return a * bump(t, c, w) - 0.25 * a * bump(t, c + w * 0.9, w * 0.6)


def blink(t, times, slow=()):
    k = np.zeros_like(t)
    for c in list(times) + [(s, 1.7) for s in slow]:
        c, m = (c if isinstance(c, tuple) else (c, 1.0))
        close, opn = 0.075 * m, 0.14 * m
        k = np.maximum(k, np.where((t > c - close) & (t <= c), ss((t - (c - close)) / close), 0.0))
        k = np.maximum(k, np.where((t > c) & (t < c + opn), 1 - ss((t - c) / opn), 0.0))
    return k


def breath(t, T, period=4.2, amp=1.0):
    """whole breathing cycles that fit the clip: 0 at both ends (sin), so every cut lands on the same phase"""
    n = max(1, round(T / period))
    return amp * np.sin(2 * np.pi * n * t / T) * 0.5 * (1 - np.cos(2 * np.pi * n * t / T))


# ----------------------------------------------------------------------------------------------- clip library
# each: (seconds, category, flags, f(t, T) -> dict of arrays). Channels (all default 0):
#   yaw / pitch / roll (deg, LP convention: pitch + = chin down, roll + = tilt to her left), brow (+ up, - in),
#   gx / gy (gaze, LP units ~ +-8), esmile (0..1 eye/cheek smile, mouth untouched), smile (0..1 full smile: mouth too),
#   blink (0..1 closure), lean (scale +, e.g. 0.02), breath (px shoulder rise), sway (px torso x)
def _talk(T, t, nods=(), brows=(), turns=(), tilts=(), gaze=(), blinks=(), drift=1.0, base_roll=0.0, es=0.0, seed=0.0):
    e = env(t, T, 0.55, 0.6)
    yaw = e * drift * wander(t, [(1.6, 5.3, seed), (0.7, 2.3, seed * 2 + 1)])
    pitch = e * drift * wander(t, [(0.7, 3.7, seed + 2)])
    roll = e * (base_roll + drift * wander(t, [(0.9, 6.1, seed + 0.5), (0.35, 2.1, seed)]))
    for c, a in nods:
        pitch = pitch + nod(t, c, a)
    brow = sum(a * bump(t, c, w) for c, a, w in brows) if brows else 0 * t
    for t0, t1, a in turns:
        yaw = yaw + a * hold(t, t0, t1, 0.4)
        roll = roll + 0.3 * a * hold(t, t0 + 0.1, t1, 0.45)
    for t0, t1, a in tilts:
        roll = roll + a * hold(t, t0, t1, 0.45)
    gx = 0 * t
    for t0, t1, a in gaze:
        gx = gx + a * hold(t, t0, t1, 0.09)
    return dict(yaw=yaw, pitch=pitch, roll=roll, brow=brow, gx=gx, blink=blink(t, blinks),
                esmile=es * e, breath=breath(t, T, 3.6, 1.3), sway=0.18 * yaw + 0.35 * roll)


CLIPS = {
    # ---- idle: breathing, micro head drift, blinks, a glance aside (6 s)
    "idle_a": (6.0, "idle", {"dips": [0.5]}, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(2.4, 6.0, 0.3), (0.6, 2.6, 1.0)]),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(1.0, 4.0, 1.0)]),
        roll=env(t, T, 1.0, 1.0) * wander(t, [(1.4, 6.0, 2.0), (0.3, 2.9, 0.0)]),
        gx=3.5 * hold(t, 2.4, 3.3, 0.09), blink=blink(t, [1.3, 4.6]), esmile=0.25 * env(t, T, 1.5, 1.5),
        breath=breath(t, T, 4.0, 1.5), sway=0.25 * env(t, T, 1, 1) * wander(t, [(2.0, 6.0, 0.3)]))),
    "idle_b": (6.5, "idle", {"dips": [0.5]}, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(-2.0, 6.5, 0.0), (0.8, 3.1, 0.7)]),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(-0.9, 4.5, 0.5)]) + 1.2 * bump(t, 4.2, 0.6),
        roll=env(t, T, 1.0, 1.0) * wander(t, [(-1.6, 6.5, 0.9)]),
        gx=-3.0 * hold(t, 1.4, 2.0, 0.09), gy=1.5 * hold(t, 1.4, 2.0, 0.09), brow=1.5 * bump(t, 4.0, 0.7),
        blink=blink(t, [3.0, (5.3, 1.6)]), breath=breath(t, T, 4.2, 1.5), sway=-0.35 * env(t, T, 1, 1) * wander(t, [(2.0, 6.5, 0.0)]))),
    # ---- listening: lean in when the customer starts, attentive tilt, small nods (5 s)
    "listen_a": (5.0, "listen", {"onset": True}, lambda t, T: dict(
        lean=0.022 * hold(t, 0.0, T, 0.9), pitch=1.6 * hold(t, 0.0, T, 0.9) + nod(t, 2.4, 2.4) + nod(t, 3.6, 1.6),
        roll=2.2 * hold(t, 0.2, T, 1.0), yaw=env(t, T) * wander(t, [(1.0, 5.0, 0.0)]), brow=2.5 * bump(t, 0.9, 0.6),
        blink=blink(t, [1.6, 4.1]), esmile=0.2 * env(t, T), breath=breath(t, T, 3.8, 1.2), sway=0.5 * hold(t, 0.2, T, 1.0))),
    "listen_b": (5.5, "listen", {"dips": [0.5]}, lambda t, T: dict(
        pitch=nod(t, 1.6, 2.6) + nod(t, 3.8, 2.0) + 0.6 * env(t, T), roll=-1.8 * hold(t, 0.3, T, 1.0),
        yaw=env(t, T) * wander(t, [(-1.2, 5.5, 0.4)]), brow=1.5 * env(t, T, 1.2, 1.2),
        gx=1.8 * hold(t, 2.7, 3.2, 0.08), blink=blink(t, [0.9, 3.3]), breath=breath(t, T, 3.8, 1.2),
        sway=-0.5 * hold(t, 0.3, T, 1.0))),
    # ---- thinking: glance up / aside, head follows a little, brows up, back to the customer
    "think_a": (3.8, "think", {}, lambda t, T: dict(
        gx=-6.5 * hold(t, 0.35, 2.9, 0.42), gy=6.5 * hold(t, 0.35, 2.9, 0.42), pitch=-2.6 * hold(t, 0.45, 3.0, 0.5),
        roll=2.4 * hold(t, 0.45, 3.0, 0.5), yaw=-2.5 * hold(t, 0.45, 3.0, 0.55), brow=4.0 * hold(t, 0.4, 2.9, 0.4),
        blink=blink(t, [3.25]), breath=breath(t, T, 3.8, 1.2))),
    "think_b": (3.8, "think", {}, lambda t, T: dict(
        gx=6.0 * hold(t, 0.3, 2.8, 0.42), gy=-2.0 * hold(t, 0.3, 2.8, 0.42), pitch=1.6 * hold(t, 0.4, 2.9, 0.5),
        roll=-2.0 * hold(t, 0.4, 2.9, 0.5), yaw=3.0 * hold(t, 0.4, 3.0, 0.55), brow=-2.5 * hold(t, 0.5, 2.6, 0.4),
        blink=blink(t, [3.25]), breath=breath(t, T, 3.8, 1.2))),
    # ---- speaking takes (mouth neutral + closed: the card draws the live lips on them)
    "talk_a": (5.0, "talk", {}, lambda t, T: _talk(T, t, nods=[(0.9, 2.2), (2.6, 2.8), (3.9, 1.8)], brows=[(0.8, 3.0, 0.45), (2.5, 2.0, 0.4)],
                                                   turns=[(1.4, 2.4, 3.5)], blinks=[1.75, 4.3], seed=0.3)),
    "talk_b": (4.5, "talk", {}, lambda t, T: _talk(T, t, nods=[(1.2, 2.6), (2.2, 1.6), (3.4, 2.4)], brows=[(1.1, 2.6, 0.5)],
                                                   turns=[(2.5, 3.6, -3.8)], tilts=[(0.4, 2.2, 1.6)], blinks=[0.6, 2.9], seed=1.7)),
    "talk_c": (5.5, "talk", {}, lambda t, T: _talk(T, t, nods=[(0.8, 1.8), (1.9, 2.4), (3.3, 2.0), (4.5, 2.6)], brows=[(3.2, 3.2, 0.5)],
                                                   tilts=[(1.6, 3.9, -2.2)], gaze=[(2.6, 3.0, -2.5)], blinks=[1.3, 4.0], seed=2.9)),
    "talk_d": (4.0, "talk", {}, lambda t, T: _talk(T, t, nods=[(0.7, 2.0), (1.8, 2.8), (3.0, 1.7)], brows=[(1.7, 2.4, 0.45)],
                                                   turns=[(1.0, 2.6, 2.8)], blinks=[2.75], seed=4.1, drift=0.8)),
    "talk_e": (5.0, "talk", {}, lambda t, T: _talk(T, t, nods=[(1.0, 2.4), (2.4, 2.0), (3.7, 2.8)], brows=[(0.9, 2.0, 0.45), (3.6, 2.6, 0.45)],
                                                   turns=[(2.0, 3.2, -2.6)], tilts=[(2.0, 4.2, 1.8)], blinks=[1.6, 4.5], seed=5.3)),
    "talk_f": (4.5, "talk", {}, lambda t, T: _talk(T, t, nods=[(0.8, 1.6), (1.7, 2.2), (2.8, 2.6), (3.7, 1.6)], brows=[(2.7, 2.8, 0.5)],
                                                   blinks=[1.2, 3.25], seed=6.6, drift=1.2, base_roll=0.8)),
    # question: tilt + brows up towards the end (the question lands), eyes on the customer
    "talk_q": (4.5, "talk_q", {}, lambda t, T: _talk(T, t, nods=[(0.9, 2.0), (1.9, 1.6)], brows=[(3.0, 4.5, 0.75)],
                                                     tilts=[(2.3, 4.3, 3.2)], turns=[(2.4, 4.3, 1.6)], blinks=[1.4], seed=7.2)),
    # emphasis / enthusiasm: bigger nods with brow raises, a warm eye smile
    "talk_x": (4.5, "talk_x", {}, lambda t, T: _talk(T, t, nods=[(0.8, 3.2), (1.9, 2.4), (3.1, 3.4)], brows=[(0.7, 4.0, 0.45), (3.0, 4.0, 0.45)],
                                                     turns=[(1.4, 2.5, -3.0)], blinks=[2.4, 4.0], es=0.55, seed=8.4)),
    # concern / empathy: brows drawn in, a slower tilt, softer nods
    "talk_s": (5.0, "talk_s", {}, lambda t, T: {**_talk(T, t, nods=[(1.5, 1.8), (3.3, 2.2)], tilts=[(0.4, 4.6, -2.6)], blinks=[2.3, 4.3],
                                                         seed=9.1, drift=0.6),
                                                  "brow": -7.0 * hold(t, 0.2, T, 0.6) * env(t, T, 0.3, 0.3)}),
    # warm line: eye smile + soft nods
    "talk_w": (4.5, "talk_w", {}, lambda t, T: _talk(T, t, nods=[(1.0, 2.0), (2.6, 2.2)], brows=[(0.9, 2.0, 0.5)],
                                                     tilts=[(0.5, 4.1, 1.8)], blinks=[1.9, 3.9], es=0.8, seed=10.2)),
    # ---- one-shot reactions
    "nod": (1.8, "nod", {}, lambda t, T: dict(pitch=nod(t, 0.55, 3.4, 0.3) + nod(t, 1.15, 2.2, 0.26), brow=1.5 * bump(t, 0.5, 0.4),
                                              esmile=0.35 * env(t, T, 0.4, 0.5), breath=breath(t, T, 1.8, 0.8))),
    "tilt": (2.4, "tilt", {}, lambda t, T: dict(roll=3.8 * hold(t, 0.15, 2.2, 0.55), yaw=1.5 * hold(t, 0.2, 2.2, 0.6),
                                                brow=3.0 * hold(t, 0.2, 2.0, 0.4), blink=blink(t, [1.9]), breath=breath(t, T, 2.4, 0.9))),
    "concern": (3.2, "concern", {}, lambda t, T: dict(brow=-9.0 * hold(t, 0.1, 3.0, 0.45), roll=-2.6 * hold(t, 0.2, 3.0, 0.6),
                                                      pitch=1.5 * hold(t, 0.2, 3.0, 0.6) + nod(t, 1.8, 1.8, 0.35),
                                                      blink=blink(t, [(1.1, 1.6)]), breath=breath(t, T, 3.2, 1.2))),
    "warm": (2.6, "warm", {"mouth": "smile"}, lambda t, T: dict(smile=0.0 * t, esmile=0.6 * hold(t, 0.1, 2.5, 0.45),   # calm pass: eyes / cheeks only, lips closed (was 1.5: teeth; 0.4 ghosted a second lip line)
                                                               pitch=nod(t, 1.0, 2.6, 0.32), roll=2.0 * hold(t, 0.2, 2.5, 0.6),
                                                               brow=2.0 * bump(t, 0.8, 0.5), blink=blink(t, [1.9]),
                                                               breath=breath(t, T, 2.6, 1.0))),
}

# ---- 2026-12-01 owner: a body language for every kind of query (20 -> 49 clips). Category = what the card asks for
# (embed.html m3SpeakCat / m3React); 2-3 takes for the frequent ones so a take never repeats back to back.
def _shake(t, c, a, w=0.9):
    """a head shake: yaw left-right-left decaying over w seconds"""
    d = (t - c) / w
    return np.where((d > 0) & (d < 1), a * np.sin(2 * np.pi * 2 * d) * np.clip(1 - d, 0, 1) ** 1.5 * ss(d * 8), 0.0)


CLIPS.update({
    # ---- idle: 4 takes
    "idle_c": (6.0, "idle", {"dips": [0.5]}, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(1.8, 6.0, 1.4), (0.5, 2.4, 0.2)]),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(0.9, 3.8, 2.2)]) - 1.0 * bump(t, 4.6, 0.7),
        roll=env(t, T, 1.0, 1.0) * wander(t, [(1.2, 6.0, 0.6)]), gy=-2.0 * hold(t, 3.6, 4.3, 0.12),
        blink=blink(t, [0.9, 3.4]), esmile=0.2 * env(t, T, 1.5, 1.5), breath=breath(t, T, 4.0, 1.5),
        sway=0.3 * env(t, T, 1, 1) * wander(t, [(2.0, 6.0, 1.4)]))),
    "idle_d": (6.5, "idle", {"dips": [0.5]}, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(-1.6, 6.5, 2.0)]) + 1.6 * hold(t, 1.0, 2.4, 0.5),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(0.8, 4.4, 0.1)]), roll=env(t, T, 1.0, 1.0) * wander(t, [(1.5, 6.5, 2.7)]),
        gx=3.0 * hold(t, 1.1, 2.3, 0.12), brow=1.2 * bump(t, 5.0, 0.6), blink=blink(t, [2.8, 5.6]),
        breath=breath(t, T, 4.2, 1.5), sway=-0.3 * env(t, T, 1, 1) * wander(t, [(2.0, 6.5, 2.0)]))),
    # ---- listening: 3 takes (listen_a is the lean-in onset)
    "listen_c": (5.0, "listen", {"dips": [0.5]}, lambda t, T: dict(
        pitch=nod(t, 1.2, 1.8) + nod(t, 2.9, 2.4) + 0.5 * env(t, T), roll=1.6 * hold(t, 0.3, T, 1.0),
        yaw=env(t, T) * wander(t, [(0.9, 5.0, 1.8)]), brow=2.0 * bump(t, 2.2, 0.6) + 0.8 * env(t, T, 1.2, 1.2),
        blink=blink(t, [0.7, 3.8]), esmile=0.15 * env(t, T), breath=breath(t, T, 3.8, 1.2), sway=0.4 * hold(t, 0.3, T, 1.0))),
    # ---- greeting / welcome: open, warm, a little brow lift on the hello
    "talk_g1": (4.5, "talk_g", {}, lambda t, T: _talk(T, t, nods=[(0.7, 2.6), (2.2, 2.0), (3.4, 1.8)], brows=[(0.6, 4.0, 0.5), (2.9, 2.0, 0.5)],
                                                      tilts=[(0.3, 3.9, 2.4)], blinks=[1.6, 3.9], es=0.9, seed=11.3)),
    "talk_g2": (5.0, "talk_g", {}, lambda t, T: _talk(T, t, nods=[(0.9, 2.2), (2.5, 2.6), (3.9, 1.6)], brows=[(0.8, 3.6, 0.5)],
                                                      tilts=[(0.4, 4.4, -2.0)], turns=[(1.6, 3.0, 2.2)], blinks=[2.0, 4.4], es=0.8, seed=12.1)),
    # ---- price / quote: steady, matter-of-fact, firm nods on the number
    "price_a": (5.0, "talk_p", {}, lambda t, T: _talk(T, t, nods=[(1.1, 2.6), (1.6, 1.4), (3.2, 2.8)], brows=[(1.0, 2.6, 0.4), (3.0, 2.0, 0.4)],
                                                      turns=[(1.8, 3.0, -2.2)], blinks=[2.4, 4.4], seed=13.7, drift=0.8)),
    "price_b": (4.5, "talk_p", {}, lambda t, T: _talk(T, t, nods=[(0.8, 2.2), (2.0, 3.0), (3.4, 2.0)], brows=[(1.9, 3.0, 0.45)],
                                                      tilts=[(1.2, 3.6, 1.4)], gaze=[(1.0, 1.5, 2.0)], blinks=[0.6, 3.0], seed=14.2, drift=0.8)),
    # ---- booking / slot confirm: positive, decisive double nod, eye smile
    "book_a": (4.5, "talk_book", {}, lambda t, T: _talk(T, t, nods=[(0.9, 2.8), (1.35, 2.0), (2.8, 3.0), (3.25, 1.8)], brows=[(0.8, 3.0, 0.45)],
                                                        tilts=[(1.8, 4.0, 1.8)], blinks=[2.1, 4.0], es=0.6, seed=15.5)),
    "book_b": (5.0, "talk_book", {}, lambda t, T: _talk(T, t, nods=[(1.0, 2.4), (2.4, 3.0), (2.85, 1.8), (4.1, 1.8)], brows=[(2.3, 3.4, 0.5)],
                                                        turns=[(0.6, 1.8, -2.4)], blinks=[1.5, 4.5], es=0.55, seed=16.4)),
    # ---- explaining a process: a counting rhythm (small regular nods, the head stepping side to side per point)
    "explain_a": (5.5, "talk_explain", {}, lambda t, T: {**_talk(T, t, nods=[(0.8, 1.8), (1.9, 1.8), (3.0, 1.8), (4.1, 1.8)],
                                                                 brows=[(0.8, 2.0, 0.4), (3.0, 2.0, 0.4)], blinks=[1.4, 3.6], seed=17.0, drift=0.6),
                                                         "yaw": env(t, T, 0.6, 0.6) * (1.8 * np.sin(2 * np.pi * t / 2.2))}),
    "explain_b": (5.0, "talk_explain", {}, lambda t, T: {**_talk(T, t, nods=[(0.9, 1.6), (1.9, 2.0), (2.9, 1.6), (3.9, 2.0)],
                                                                 tilts=[(0.5, 4.5, 1.6)], gaze=[(2.3, 2.7, -2.0)], blinks=[1.2, 3.3], seed=18.6, drift=0.6),
                                                         "brow": 1.5 * env(t, T) * (0.5 + 0.5 * np.sin(2 * np.pi * t / 1.0))}),
    # ---- reassurance / empathy: a second soft take
    "talk_s2": (5.0, "talk_s", {}, lambda t, T: {**_talk(T, t, nods=[(1.2, 1.6), (2.6, 2.0), (4.0, 1.4)], tilts=[(0.4, 4.6, 2.4)], blinks=[1.9, 4.1],
                                                         seed=19.3, drift=0.5, es=0.25),
                                                  "brow": -5.0 * hold(t, 0.3, T, 0.7) * env(t, T, 0.3, 0.3)}),
    # ---- apology: head a little down, brows in, a slow nod, eyes back up at the end
    "sorry_a": (4.5, "talk_sorry", {}, lambda t, T: {**_talk(T, t, nods=[(1.4, 2.0), (3.0, 1.6)], tilts=[(0.4, 4.1, -1.8)], blinks=[(2.2, 1.5)],
                                                             seed=20.5, drift=0.4),
                                                      "pitch": 2.2 * hold(t, 0.3, 3.6, 0.7) + nod(t, 1.4, 2.0) + nod(t, 3.0, 1.6),
                                                      "brow": -6.0 * hold(t, 0.2, 4.0, 0.6), "gy": -1.5 * hold(t, 0.5, 2.6, 0.3)}),
    # ---- objection handling: calm, a slight head shake, then nods (agreeing on the way through)
    "obj_a": (5.0, "talk_obj", {}, lambda t, T: {**_talk(T, t, nods=[(2.4, 2.2), (3.4, 2.6)], brows=[(0.8, 2.4, 0.5)], tilts=[(2.0, 4.6, 1.6)],
                                                         blinks=[2.0, 4.3], seed=21.8, drift=0.6),
                                                  "yaw": env(t, T, 0.5, 0.6) * wander(t, [(0.8, 5.0, 0.1)]) + _shake(t, 0.5, 3.0, 1.2)}),
    # ---- insurance / claim: serious and attentive, still head, measured nods, brows a touch in
    "ins_a": (5.0, "talk_ins", {}, lambda t, T: {**_talk(T, t, nods=[(1.3, 1.8), (2.7, 2.2), (4.0, 1.6)], blinks=[1.9, 4.2], seed=22.6, drift=0.5),
                                                  "brow": -3.0 * hold(t, 0.4, 4.6, 0.6) + 2.0 * bump(t, 2.6, 0.5), "lean": 0.012 * hold(t, 0.2, T, 0.9)}),
    # ---- emergency / breakdown: concern and urgency, leaning in, quicker nods
    "urg_a": (4.5, "talk_urg", {}, lambda t, T: {**_talk(T, t, nods=[(0.7, 2.4), (1.4, 2.0), (2.1, 2.6), (3.0, 2.2), (3.7, 1.8)], blinks=[1.8, 3.4],
                                                          seed=23.4, drift=0.7),
                                                  "brow": -7.5 * hold(t, 0.2, 4.3, 0.5), "lean": 0.02 * hold(t, 0.1, T, 0.8)}),
    "urg_b": (4.5, "talk_urg", {}, lambda t, T: {**_talk(T, t, nods=[(0.9, 2.6), (1.8, 2.4), (2.9, 2.6), (3.7, 1.6)], tilts=[(0.4, 4.1, -2.4)],
                                                          blinks=[2.4], seed=24.2, drift=0.7),
                                                  "brow": -6.0 * hold(t, 0.3, 4.2, 0.5) + 2.5 * bump(t, 2.0, 0.4), "lean": 0.016 * hold(t, 0.2, T, 0.8)}),
    # ---- location / directions: a look and a head turn aside, as if pointing the way, then back to the customer
    "loc_a": (5.0, "talk_loc", {}, lambda t, T: _talk(T, t, nods=[(0.8, 1.8), (3.4, 2.2)], brows=[(1.3, 2.4, 0.5)], turns=[(1.0, 2.8, 4.2)],
                                                      gaze=[(1.0, 2.7, 6.0)], tilts=[(1.1, 2.8, 1.4)], blinks=[3.0, 4.5], seed=25.1)),
    "loc_b": (5.0, "talk_loc", {}, lambda t, T: _talk(T, t, nods=[(1.0, 1.8), (3.8, 2.4)], brows=[(2.1, 2.6, 0.5)], turns=[(1.6, 3.2, -5.0)],
                                                      gaze=[(1.6, 3.1, -6.0)], blinks=[0.8, 3.6], seed=26.9)),
    # ---- warranty / trust: confident, chin a little up, firm slow nods
    "trust_a": (5.0, "talk_trust", {}, lambda t, T: {**_talk(T, t, nods=[(1.0, 3.0), (2.6, 3.2), (4.0, 2.4)], brows=[(0.9, 2.4, 0.5)],
                                                             blinks=[1.8, 4.4], es=0.35, seed=27.7, drift=0.7),
                                                      "pitch": -1.6 * hold(t, 0.3, 4.6, 0.6) + nod(t, 1.0, 3.0) + nod(t, 2.6, 3.2) + nod(t, 4.0, 2.4)}),
    # ---- closing / thank you: the warmest take, a little bow
    "thanks_a": (4.0, "talk_thanks", {}, lambda t, T: _talk(T, t, nods=[(0.9, 3.4, ), (2.4, 2.2)], brows=[(0.8, 2.4, 0.5)], tilts=[(0.3, 3.7, 2.4)],
                                                            blinks=[1.8, 3.3], es=1.0, seed=28.3)),
    "thanks_b": (4.5, "talk_thanks", {}, lambda t, T: _talk(T, t, nods=[(1.1, 3.0), (2.9, 2.4)], brows=[(1.0, 2.8, 0.5)], tilts=[(0.4, 4.1, -2.0)],
                                                            blinks=[2.2, 4.0], es=0.95, seed=29.6)),
    # ---- follow-up question: a second take (tilt the other way)
    "talk_q2": (4.5, "talk_q", {}, lambda t, T: _talk(T, t, nods=[(0.8, 1.8), (2.0, 1.4)], brows=[(3.1, 4.5, 0.75)],
                                                      tilts=[(2.2, 4.3, -3.0)], turns=[(2.3, 4.3, -1.6)], blinks=[1.2], seed=30.4)),
    # ---- uncertain / "let me check": thoughtful, a glance down-aside, brows in a little
    "check_a": (4.5, "talk_check", {}, lambda t, T: {**_talk(T, t, nods=[(3.3, 1.8)], tilts=[(0.5, 3.0, -2.2)], blinks=[3.0], seed=31.2, drift=0.5),
                                                      "gx": -4.0 * hold(t, 0.5, 2.6, 0.35), "gy": -3.0 * hold(t, 0.5, 2.6, 0.35),
                                                      "brow": -3.5 * hold(t, 0.5, 2.8, 0.5) + 2.0 * bump(t, 3.3, 0.5),
                                                      "yaw": env(t, T) * wander(t, [(0.6, 4.5, 0.0)]) - 2.2 * hold(t, 0.6, 2.7, 0.5)}),
    # ---- enthusiastic offer: a second take
    "talk_x2": (4.5, "talk_x", {}, lambda t, T: _talk(T, t, nods=[(0.7, 3.0), (2.0, 3.0), (3.3, 2.6)], brows=[(0.6, 4.0, 0.45), (2.0, 3.6, 0.45)],
                                                      tilts=[(0.9, 3.9, 2.2)], blinks=[1.4, 3.9], es=0.7, seed=32.5)),
    # ---- reactions
    "nod_b": (1.7, "nod", {}, lambda t, T: dict(pitch=nod(t, 0.5, 2.8, 0.28) + nod(t, 1.05, 2.6, 0.26), roll=1.2 * hold(t, 0.1, 1.6, 0.4),
                                                brow=1.2 * bump(t, 0.45, 0.4), esmile=0.3 * env(t, T, 0.4, 0.5), breath=breath(t, T, 1.7, 0.8))),
    "nod_slow": (2.6, "nod_slow", {}, lambda t, T: dict(pitch=nod(t, 0.9, 3.6, 0.55) + 0.8 * hold(t, 0.2, 2.4, 0.5), roll=1.6 * hold(t, 0.2, 2.4, 0.6),
                                                        brow=2.0 * bump(t, 0.6, 0.5), blink=blink(t, [(1.7, 1.5)]), esmile=0.3 * env(t, T, 0.6, 0.6),
                                                        breath=breath(t, T, 2.6, 0.9))),
    "shake": (2.0, "shake", {}, lambda t, T: dict(yaw=_shake(t, 0.25, 2.4, 1.3), brow=-2.5 * hold(t, 0.2, 1.8, 0.4),
                                                  pitch=0.8 * hold(t, 0.2, 1.8, 0.4), blink=blink(t, [1.75]), breath=breath(t, T, 2.0, 0.8))),
    "surprise": (2.2, "surprise", {}, lambda t, T: dict(brow=9.0 * hold(t, 0.05, 1.8, 0.25), pitch=-2.4 * hold(t, 0.05, 1.8, 0.3),
                                                        lean=-0.012 * hold(t, 0.05, 1.8, 0.35), yaw=0.8 * hold(t, 0.1, 1.8, 0.4),
                                                        blink=blink(t, [1.95]), breath=breath(t, T, 2.2, 1.0))),
})


# ----------------------------------------------------------------------------------------------- fields
def _imread(p: Path) -> np.ndarray:
    return cv2.cvtColor(cv2.imread(str(p), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)


def _soft_box(h, w, box, f):
    x0, y0, x1, y1 = box
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    k = (ss((xx - x0) / f) * ss((x1 - xx) / f) * ss((yy - y0) / f) * ss((y1 - yy) / f))
    return k.astype(np.float32)


def _par(a, b, c):
    """the parabola y(x) through three (x, y) points"""
    A = np.array([[a[0] ** 2, a[0], 1.0], [b[0] ** 2, b[0], 1.0], [c[0] ** 2, c[0], 1.0]])
    return np.linalg.solve(A, [a[1], b[1], c[1]])


class LidWarp:
    """A blink made from the photo itself (lips-reference pass 2026-12-02; reference voice_clone/consent/lips.mp4: full,
    clean lid closures with no crease line and no blur). Per eye column the upper lid (lash line + liner + lashes) slides
    down to the lower lash line; the lid skin between the fold and the lash line stretches to follow it (rigid near the
    lash line, stretched near the fold), and the eyeball below the moving lid stays put, so the lid covers it from the
    top as a real lid does. The fold line itself fades (inpainted) as the lid closes: a closed lid is smooth.
    Lid curves: parabolas through the face.json corners / top / bottom; the fold is found per column (darkest row in a
    band above the lash line) and smoothed by a parabola fit."""

    LEVELS = 8   # closure levels in the card's runtime lid sprite (eyelids_lp.png)

    def __init__(self, img: np.ndarray):
        P = FACE
        H, W = img.shape[:2]
        lum = cv2.GaussianBlur(cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 0.8)
        self.eyes = []
        for s in "lr":
            o, i, t, b = (P[f"eye_{s}_{k}"] for k in ("outer", "inner", "top", "bottom"))
            cu, cl = _par(o, t, i), _par(o, b, i)
            xa, xb = min(o[0], i[0]), max(o[0], i[0])
            xs = np.arange(int(math.floor(xa)) - 3, int(math.ceil(xb)) + 4)
            yt, yb = np.polyval(cu, xs), np.polyval(cl, xs)
            inside = (xs > xa) & (xs < xb)
            yb = np.where(inside, np.maximum(yb, yt), yt)
            yt = np.where(inside, yt, np.polyval(cu, np.clip(xs, xa, xb)))
            yb = np.where(inside, yb, yt)
            # the fold: darkest row 4-15 px above the lash line, per column of the eye's middle 80 %
            fx, fy = [], []
            for k, x in enumerate(xs):
                if not (xa + 0.1 * (xb - xa) < x < xb - 0.1 * (xb - xa)):
                    continue
                r0, r1 = int(round(yt[k] - 15)), int(round(yt[k] - 4))
                col = lum[r0:r1, x]
                fx.append(x); fy.append(r0 + float(np.argmin(col)))
            cf = np.polyfit(fx, fy, 2)
            crease = np.minimum(np.polyval(cf, xs), yt - 4.0)
            self.eyes.append(dict(xs=xs, yt=yt, yb=yb, crease=crease, top=crease + 1.5))
        x0 = int(min(e["xs"][0] for e in self.eyes)) - 2
        x1 = int(max(e["xs"][-1] for e in self.eyes)) + 3
        y0 = int(math.floor(min(e["crease"].min() for e in self.eyes))) - 10
        y1 = int(math.ceil(max(e["yb"].max() for e in self.eyes))) + 5
        self.box = (x0, y0, x1, y1)
        h, w = y1 - y0, x1 - x0
        self.gy, self.gx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        # the fold line, inpainted (weight = how much of it is removed), and the sprite / fit zone
        band = np.zeros((h, w), np.float32)
        zone = np.zeros((h, w), np.float32)
        for e in self.eyes:
            for k, x in enumerate(e["xs"]):
                c = x - x0
                g = float(e["yb"][k] - e["yt"][k])
                taper = min(1.0, g / 4.0)
                band[:, c] = np.maximum(band[:, c], taper * np.clip(1.0 - np.abs(self.gy[:, c] - e["crease"][k]) / 2.2, 0, 1))
                zone[:, c] = np.maximum(zone[:, c], ((self.gy[:, c] >= e["crease"][k] - 5.5) & (self.gy[:, c] <= e["yb"][k] + 1.5)).astype(np.float32))
        crop = np.clip(img[y0:y1, x0:x1], 0, 255).astype(np.uint8)
        nc = cv2.inpaint(crop, (band > 0.15).astype(np.uint8), 3, cv2.INPAINT_TELEA).astype(np.float32)
        self.nocrease = nc
        self.band = cv2.GaussianBlur(band, (0, 0), 0.8)[..., None]
        # the lid skin without the upper lashes that curl up over it (a grey closing removes thin dark strands): stretched,
        # those lashes became long dark streaks over the closing lid. The rigid band at the lash line keeps its lashes.
        # (9 x 9 closing + a median: the thick outer-corner lashes / liner wing survived a 5 x 5 one as a dark smear)
        clean = cv2.morphologyEx(nc.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        clean = cv2.medianBlur(clean, 5)
        clean = cv2.GaussianBlur(clean.astype(np.float32), (0, 0), 1.0)
        # lead review 2026-12-02 (closed lid read as a dark grey / purple, bruise-like smudge): the lid takes the skin tone
        # of the brow bone just above the fold (per column, smoothed along x), with only ~20 % of the lid's own mauve
        # shadow and a faint (+-4 grey levels) trace of its texture, so a closed lid is mostly skin, as in lips.mp4
        bb = np.full((w, 3), np.nan, np.float32)
        for e in self.eyes:
            for k, x in enumerate(e["xs"]):
                r0, r1 = int(round(e["crease"][k] - 9)), int(round(e["crease"][k] - 4))
                bb[x - x0] = np.clip(img[r0:r1, x], 0, 255).reshape(-1, 3).astype(np.float32).mean(0)
        okc = ~np.isnan(bb[:, 0])
        for ch in range(3):
            bb[:, ch] = np.interp(np.arange(w), np.flatnonzero(okc), bb[okc, ch])
        bb = cv2.GaussianBlur(bb[None], (0, 0), 3.0)[0]
        hp = np.clip(clean - cv2.GaussianBlur(clean, (0, 0), 2.5), -4, 4)
        self.cleanlid = 0.8 * bb[None, :, :] + 0.2 * cv2.GaussianBlur(clean, (0, 0), 3.0) + hp
        # the skin replacement now reaches 1.2 px above the lash line: the upper lashes that curl UP are gone, the closed
        # lid ends in the liner line with the photo's lower lashes pointing down under it (lips.mp4 closed eyes)
        skin = np.zeros((h, w), np.float32)
        for e in self.eyes:
            for k, x in enumerate(e["xs"]):
                c = x - x0
                if e["yb"][k] - e["yt"][k] > 0.3:
                    # (from 3 px above the fold, so the fold line goes too; faded into the eye corners, no hard column edge)
                    tp = min(1.0, float(e["yb"][k] - e["yt"][k]) / 3.0)
                    skin[:, c] = np.maximum(skin[:, c], tp * ((self.gy[:, c] >= e["crease"][k] - 3.0) & (self.gy[:, c] <= e["yt"][k] - 1.2)).astype(np.float32))
        self.skin = cv2.GaussianBlur(skin, (0, 0), 1.4)[..., None]
        self.zone = np.clip(cv2.GaussianBlur(cv2.dilate(zone, np.ones((3, 5), np.uint8)), (0, 0), 1.6) * 1.15, 0, 1)

    def maps(self, f: float):
        """backward map (crop coordinates) for closure f in 0..1: output(x, y) = photo(x, src_y)"""
        x0, y0 = self.box[:2]
        my = self.gy.copy()
        self.edge = np.zeros_like(my)
        for e in self.eyes:
            c0 = int(e["xs"][0] - x0)
            sl = slice(c0, c0 + len(e["xs"]))
            Y = self.gy[:, sl]
            yt, yb, top = e["yt"][None, :], e["yb"][None, :], e["top"][None, :]
            tgt = yb + 0.5                                         # past the lower lid line: no white sliver under a closed lid
            yn = yt + f * np.maximum(0.0, tgt - yt)
            st = np.maximum(yt - top, 1.0)
            r = (yn - top) / st                                    # >= 1: how far the lid skin is stretched
            bq = np.clip(2.0 - r, 0.0, 1.0)                        # g(u) = a u^2 + bq u: slope 1 at the lash line where it can
            a = 1.0 - bq
            u = np.clip((Y - top) / np.maximum(yn - top, 1e-3), 0.0, 1.0)
            src = top + st * (a * u * u + bq * u)
            on = (Y >= top) & (Y <= yn) & (yb - yt > 0.3)
            my[:, sl] = np.where(on, src, my[:, sl])
            # the moving lash line, ~1.6 px thick, for a crisp dark closed-lid line (lips.mp4); tapers into the corners
            taper = np.clip((yb - yt) / 4.0, 0.0, 1.0)
            self.edge[:, sl] = taper * np.exp(-(((Y - (yn - 0.6)) / 0.9) ** 2))
        return self.gx - x0, my - y0

    def patch(self, img: np.ndarray, f: float) -> np.ndarray:
        """the eye crop with the lids at closure f (0..1)"""
        x0, y0, x1, y1 = self.box
        crop = img[y0:y1, x0:x1].astype(np.float32)
        kf = min(1.0, f * 1.4)
        crop = crop * (1 - self.band * kf) + self.nocrease * (self.band * kf)
        ks = self.skin * min(1.0, f * 2.5)
        crop = crop * (1 - ks) + self.cleanlid * ks
        mx, my = self.maps(min(1.0, max(0.0, f)))
        out = cv2.remap(crop, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        k = 0.55 * min(1.0, max(0.0, (f - 0.3) / 0.6))           # the darkening grows as the lid comes down
        return out * (1 - k * self.edge[..., None]) + (k * self.edge[..., None]) * 28.0

    def apply(self, img: np.ndarray, f: float) -> np.ndarray:
        x0, y0, x1, y1 = self.box
        out = img.copy()
        out[y0:y1, x0:x1] = self.patch(img, f)
        return out

    def sprite(self, img: np.ndarray, dst: Path) -> dict:
        """the card's runtime lid layer: LEVELS closures (1/L .. 1) stacked vertically, alpha = the lid zone"""
        x0, y0, x1, y1 = self.box
        rows = []
        for k in range(1, self.LEVELS + 1):
            rgb = np.clip(self.patch(img, k / self.LEVELS), 0, 255)
            rows.append(np.dstack([rgb, self.zone * 255.0]))
        atlas = np.clip(np.vstack(rows) + 0.5, 0, 255).astype(np.uint8)
        cv2.imwrite(str(dst), cv2.cvtColor(atlas, cv2.COLOR_RGBA2BGRA), [cv2.IMWRITE_PNG_COMPRESSION, 9])
        return {"file": dst.name, "box": [x0, y0, x1 - x0, y1 - y0], "levels": self.LEVELS}


class Fields:
    """backward displacement fields of every key (photo coordinates), restricted to the region the key changes"""

    def __init__(self):
        self.base = _imread(MOUTHS / "base.png").astype(np.float32)
        # fixed backdrop (2026-12-01 light background, path_b/set_background_light.py): the head and body warp, the
        # studio behind her does not. frame = warp(base) + (1 - warp(a)) * (bg - warp(bg)) = warped her over a still bg
        self.alpha = (cv2.imread(str(PREP / "face.png"), cv2.IMREAD_UNCHANGED)[..., 3].astype(np.float32) / 255.0)
        bgp = MOUTHS / "bg_light.png"
        self.bg = _imread(bgp).astype(np.float32) if bgp.exists() else None
        # 2026-12-01 pm (owner: warm sunlight that changes colour): her own colour without any backdrop, so a clip can carry
        # an alpha channel (WebM VP9) over the card's animated CSS background. base = a*F + (1-a)*bg exactly
        # (path_b/set_background_light.py), so F = (base - (1-a)*bg) / a: any backdrop composited back gives the same
        # hair edge as a straight recolour (no halo on any tone). Where a ~ 0 F is irrelevant (it is multiplied by a).
        if self.bg is not None:
            a3 = self.alpha[..., None]
            self.fg = np.where(a3 > 0.02, np.clip((self.base - (1 - a3) * self.bg) / np.maximum(a3, 0.02), 0, 255), self.base)
        else:
            self.fg = self.base
        self.neutral = _imread(KEYS / "neutral.png")
        H, W = self.base.shape[:2]
        self.H, self.W = H, W
        dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        dis.setFinestScale(0)
        g0 = cv2.cvtColor(self.neutral, cv2.COLOR_RGB2GRAY)
        face = _soft_box(H, W, [BOX[0] + 10, BOX[1] + 10, BOX[2] - 10, BOX[3] - 10], 30)
        P = FACE
        eye_y = 0.5 * (P["eye_l_top"][1] + P["eye_r_top"][1])
        upper = _soft_box(H, W, [0, 0, W, P["nose_tip"][1] + 4], 18)              # eye smile: cheeks / eyes only
        eyes = _soft_box(H, W, [P["eye_l_outer"][0] - 22, eye_y - 26, P["eye_r_outer"][0] + 22, eye_y + 34], 10)
        brows = _soft_box(H, W, [P["brow_l"][0] - 40, P["brow_l"][1] - 40, P["brow_r"][0] + 40, eye_y + 30], 14)
        self.F = {}
        for k in ["yaw_p", "yaw_n", "pitch_p", "pitch_n", "roll_p", "roll_n", "brow_up", "brow_in", "smile", "gaze_r", "gaze_l", "gaze_u", "gaze_d"]:
            g1 = cv2.cvtColor(_imread(KEYS / f"{k}.png"), cv2.COLOR_RGB2GRAY)
            fl = dis.calc(g1, g0, None)                                            # key(p) ~ neutral(p + fl(p))
            if k.startswith("gaze"):
                fl = cv2.GaussianBlur(fl, (0, 0), 1.2) * eyes[..., None]
            elif k.startswith("brow"):
                fl = cv2.GaussianBlur(fl, (0, 0), 2.5) * brows[..., None]
            else:
                fl = cv2.GaussianBlur(fl, (0, 0), 3.0) * face[..., None]
            self.F[k] = fl.astype(np.float32)
        self.F["esmile"] = self.F["smile"] * upper[..., None]
        # blinks (lips-reference pass 2026-12-02): the photo's own upper lid slides down over the eye (LidWarp), no LP
        # eyelid texture any more. The LP eyes_half render pasted at closure 0.25-0.66 showed a dark crease arc above a
        # soft, smeared lid (owner: "crease line on the eyelid"); eyes_closed was softer than the photo around it.
        self.lids = LidWarp(self.fg)
        # smile layer (full smile: mouth texture changes too): pixels + soft mask where it differs
        sm = _imread(KEYS / "smile.png").astype(np.float32)
        d = np.abs(sm - self.neutral.astype(np.float32)).max(2)
        m = cv2.GaussianBlur(cv2.dilate((cv2.GaussianBlur(d, (0, 0), 2) > 8).astype(np.float32), np.ones((11, 11), np.uint8)), (0, 0), 4)
        self.smile_tex = (sm, (m * face)[..., None])
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.xx, self.yy = xx, yy
        chin = P["chin"][1]
        # body weights: shoulders / chest follow breathing; torso sway grows from the neck down
        self.w_breath = (ss((yy - (chin + 30)) / 110) * (1 - 0.55 * ss((yy - 700) / 150))).astype(np.float32)
        self.w_sway = (0.35 + 0.65 * ss((yy - (chin - 40)) / 160)).astype(np.float32) * (1 - 0.5 * ss((yy - 720) / 130))
        self.lean_c = (W / 2, P["nose_tip"][1] + 40)

    def channel(self, name, v):
        if name == "yaw":
            return self.F["yaw_p"] * (v / AMP["yaw"]) if v >= 0 else self.F["yaw_n"] * (-v / AMP["yaw"])
        if name == "pitch":
            return self.F["pitch_p"] * (v / AMP["pitch"]) if v >= 0 else self.F["pitch_n"] * (-v / AMP["pitch"])
        if name == "roll":
            return self.F["roll_p"] * (v / AMP["roll"]) if v >= 0 else self.F["roll_n"] * (-v / AMP["roll"])
        if name == "brow":
            return self.F["brow_up"] * (v / AMP["brow_up"]) if v >= 0 else self.F["brow_in"] * (-v / AMP["brow_in"])
        if name == "gx":
            return self.F["gaze_r"] * (v / AMP["gaze_x"]) if v >= 0 else self.F["gaze_l"] * (-v / AMP["gaze_x"])
        if name == "gy":
            return self.F["gaze_u"] * (v / AMP["gaze_u"]) if v >= 0 else self.F["gaze_d"] * (-v / AMP["gaze_d"])
        if name == "esmile":
            return self.F["esmile"] * v
        if name == "smile":
            return self.F["smile"] * v
        raise KeyError(name)

    def field(self, p: dict) -> np.ndarray:
        """total backward map offset (H, W, 2) for one frame's channel values"""
        fl = np.zeros((self.H, self.W, 2), np.float32)
        for ch in ("yaw", "pitch", "roll", "brow", "gx", "gy", "esmile", "smile"):
            v = float(p.get(ch, 0.0))
            if abs(v) > 1e-4:
                fl += self.channel(ch, v)
        b, s, ln = float(p.get("breath", 0.0)), float(p.get("sway", 0.0)), float(p.get("lean", 0.0))
        if b:
            fl[..., 1] += b * self.w_breath                    # output(p) = photo(p + d): + d = content moves up
        if s:
            fl[..., 0] -= s * self.w_sway
        if ln:
            cx, cy = self.lean_c
            k = ln / (1 + ln)
            fl[..., 0] -= (self.xx - cx) * k
            fl[..., 1] -= (self.yy - cy) * k
        return fl

    def texture(self, p: dict) -> np.ndarray:
        bl = float(p.get("blink", 0.0))
        return self.lids.apply(self.fg, bl) if bl > 0.02 else self.fg

    def frame(self, p: dict) -> tuple[np.ndarray, np.ndarray]:
        fl = self.field(p)
        mapx, mapy = self.xx + fl[..., 0], self.yy + fl[..., 1]
        img = self.texture(p)
        out = cv2.remap(img, mapx, mapy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        sm = float(p.get("smile", 0.0))
        if sm > 0.02:                                       # full smile: LP's teeth / lip pixels faded in by amount
            im, m = self.smile_tex
            # bring the key texture along the non-smile part of the motion (head pose / body)
            q = dict(p); q["smile"] = 0.0
            fl2 = self.field(q)
            im2 = cv2.remap(im, self.xx + fl2[..., 0], self.yy + fl2[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            m2 = cv2.remap(m[..., 0], self.xx + fl2[..., 0], self.yy + fl2[..., 1], cv2.INTER_LINEAR)[..., None]
            a = m2 * min(1.0, sm)
            out = out * (1 - a) + im2 * a
        # the moving her (colour + warped matte) over the fixed backdrop; rgba = the same frame for the alpha clip
        aw = cv2.remap(self.alpha, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[..., None]
        bg = self.bg if self.bg is not None else out
        comp = out * aw + bg * (1 - aw)
        self.rgba = np.dstack([np.clip(out, 0, 255), np.clip(aw[..., 0] * 255 + 0.5, 0, 255)]).astype(np.uint8)
        return np.clip(comp, 0, 255).astype(np.uint8), fl


# ----------------------------------------------------------------------------------------------- mouth transform
def grid_mask() -> tuple[np.ndarray, list[int]]:
    """where any lip-grid cell differs from the photo (the only pixels the card's lips replace), feathered; photo coords"""
    dst = MOUTHS / "grid_lp_m3mask.png"
    cfg = json.loads((MOUTHS / "mouths_lp.json").read_text(encoding="utf-8"))["grid"]
    bx, by, bw, bh = cfg["box"]
    if dst.exists() and dst.stat().st_mtime > (MOUTHS / cfg["file"]).stat().st_mtime:
        return cv2.imread(str(dst), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255.0, cfg["box"]
    atlas = _imread(MOUTHS / cfg["file"]).astype(np.float32)
    base = _imread(MOUTHS / "base.png").astype(np.float32)[by:by + bh, bx:bx + bw]
    base_b = cv2.GaussianBlur(base, (0, 0), 1.5)
    d = np.zeros((bh, bw), np.float32)
    # only the cells the card draws on the lp set (embed.html lipW / LP_JAW): rows -0.95 (pucker) and 0.62, jaw <= 0.66
    rows = [i for i, w in enumerate(cfg["widths"]) if abs(w + 0.95) < 0.01 or abs(w - 0.62) < 0.01] or range(len(cfg["widths"]))
    for ri in rows:
        for ci in [i for i, o in enumerate(cfg["opens"]) if o <= 0.67]:
            cell = atlas[ri * bh:(ri + 1) * bh, ci * bw:(ci + 1) * bw]
            d = np.maximum(d, np.abs(cv2.GaussianBlur(cell, (0, 0), 1.5) - base_b).max(2))
    m = (d > 9).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)          # keep the big blob(s): no JPEG speckle islands
    keep = np.zeros_like(m)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] > 400:
            keep[lab == i] = 1
    keep = cv2.dilate(keep, np.ones((11, 11), np.uint8))
    a = cv2.GaussianBlur(keep.astype(np.float32), (0, 0), 4.0)
    a = np.clip(a * 1.4, 0, 1)
    f = cfg.get("feather", 10)                                     # never past the cell's own feather
    a *= _soft_box(bh, bw, [f, f, bw - f, bh - f], 6)
    # on a turning head the jaw sides move non-rigidly (yaw squeezes one side): keep the lips / chin core, where one
    # affine registers within ~1 px, and drop the jaw-outline "legs" (the video's own jaw shows there)
    P = FACE
    cx = 0.5 * (P["mouth_left"][0] + P["mouth_right"][0]) - bx
    cy = 0.5 * (P["lip_top"][1] + P["chin"][1]) - by
    rx = 0.95 * (P["mouth_right"][0] - P["mouth_left"][0])
    ry = 0.5 * (P["chin"][1] - P["lip_top"][1]) + 22
    yy, xx = np.mgrid[0:bh, 0:bw].astype(np.float32)
    r = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    a *= np.clip((1.0 - r) / 0.25, 0, 1) ** 1.5
    cv2.imwrite(str(dst), (a * 255).round().astype(np.uint8))
    return a, cfg["box"]


class MouthFit:
    def __init__(self, H, W):
        a, (bx, by, bw, bh) = grid_mask()
        ys, xs = np.mgrid[by:by + bh:3, bx:bx + bw:3]
        w = a[::3, ::3]
        sel = w > 0.15
        self.px, self.py, self.w = xs[sel].astype(np.float64), ys[sel].astype(np.float64), w[sel].astype(np.float64)

    def fit(self, fl: np.ndarray):
        """forward affine photo -> frame over the mask. fl is backward (frame p -> photo p + fl(p)); near the mask the
        offset is smooth, so the forward map of photo point q is q - fl(q) (one fixed-point step refines it)"""
        qx, qy = self.px, self.py
        fx = cv2.remap(fl[..., 0], qx.astype(np.float32).reshape(-1, 1), qy.astype(np.float32).reshape(-1, 1), cv2.INTER_LINEAR).ravel()
        fy = cv2.remap(fl[..., 1], qx.astype(np.float32).reshape(-1, 1), qy.astype(np.float32).reshape(-1, 1), cv2.INTER_LINEAR).ravel()
        X, Y = qx - fx, qy - fy
        for _ in range(2):   # p such that p + fl(p) = q
            fx = cv2.remap(fl[..., 0], X.astype(np.float32).reshape(-1, 1), Y.astype(np.float32).reshape(-1, 1), cv2.INTER_LINEAR).ravel()
            fy = cv2.remap(fl[..., 1], X.astype(np.float32).reshape(-1, 1), Y.astype(np.float32).reshape(-1, 1), cv2.INTER_LINEAR).ravel()
            X, Y = qx - fx, qy - fy
        A = np.stack([qx, qy, np.ones_like(qx)], 1) * np.sqrt(self.w)[:, None]
        cx, *_ = np.linalg.lstsq(A, X * np.sqrt(self.w), rcond=None)
        cy, *_ = np.linalg.lstsq(A, Y * np.sqrt(self.w), rcond=None)
        rx = np.stack([qx, qy, np.ones_like(qx)], 1) @ cx - X
        ry = np.stack([qx, qy, np.ones_like(qx)], 1) @ cy - Y
        res = np.sqrt(rx ** 2 + ry ** 2)
        # canvas setTransform(a, b, c, d, e, f): x' = a x + c y + e, y' = b x + d y + f
        m = [cx[0], cy[0], cx[1], cy[1], cx[2], cy[2]]
        return m, float(np.average(res, weights=self.w)), float(res[self.w > 0.5].max() if (self.w > 0.5).any() else res.max())


class EyeFit(MouthFit):
    """the same photo -> frame affine, fitted over the lid zone (the card draws its runtime lid sprite through it)"""

    def __init__(self, L: LidWarp):
        x0, y0, x1, y1 = L.box
        ys, xs = np.mgrid[y0:y1:2, x0:x1:2]
        w = L.zone[::2, ::2]
        sel = w > 0.15
        self.px, self.py, self.w = xs[sel].astype(np.float64), ys[sel].astype(np.float64), w[sel].astype(np.float64)


# speaking takes carry no blinks of their own (lips-reference pass 2026-12-02): the card closes the eyes on the stressed
# words / phrase ends of what she is saying (embed.html EYES), drawing eyelids_lp.png through the per-frame "e" affine
RT_BLINK = True


# ----------------------------------------------------------------------------------------------- render
def curves(name):
    T, cat, flags, fn = CLIPS[name]
    n = int(round(T * FPS)) + 1
    t = np.arange(n) / FPS
    p = fn(t, T)
    p = {k: (np.asarray(v, np.float64) * np.ones(n)) for k, v in p.items()}
    # amplitude / speed pass (QA 2026-11-30 vs real talking-head footage: rot3d real 1.7 idle / 3.3 listening / 5.1
    # speaking deg, angular speed 11 / 22 / 30 deg/s, brows 3x livelier): gains per family + a faster 0.7-1.6 Hz
    # component (nod-rate energy) under the clip's envelope; the LP keys (+-6 / 5 / 4 deg) are extrapolated <= 1.5x
    fam = "talk" if cat.startswith("talk") else cat
    # round 2 (QA 2026-12-01, MediaPipe on every frame): rot3d std 1.3-2.6 vs real median 3.3 - the peaks were big but
    # the head sat near neutral most of the clip, so a SUSTAINED slow (0.2-0.5 Hz) yaw / pitch drift is added; brow std
    # 0.035-0.07 vs target >= 0.08 (real 0.2-0.4): brow gains ~2x and more frequent lifts
    gp, gb, fast, drift = {"talk": (1.6, 3.2, 1.0, 1.0), "listen": (1.7, 3.0, 0.8, 0.8), "idle": (1.45, 2.6, 0.35, 0.7),
                           "think": (1.8, 2.0, 0.7, 0.8)}.get(fam, (2.4, 3.5, 0.65, 0.6))   # holds never sit dead still
    # round 3 (QA v3 offline): idle_b 1.55 / listen_a 1.43 / think_b 1.44 deg rot3d (target >= 2), reactions 0.8-1.3
    # (target >= 2.5) with brow std 0.04-0.06: per-clip pose boosts, reactions (default branch above) at 2.4x + drift
    gp *= {"idle_b": 1.4, "listen_a": 1.45}.get(name, 1.0)
    seed = (sum(map(ord, name)) % 97) / 9.7
    e = env(t, T, 0.5, 0.5)
    es = env(t, T, 0.9, 0.9)                  # slower ramps for the slow drift: no jerk out of / into the photo pose
    for ch in ("yaw", "pitch", "roll"):
        p.setdefault(ch, np.zeros(n))
    p["yaw"] = p["yaw"] * gp + fast * e * wander(t, [(0.9, 1.45, seed), (0.4, 0.83, seed * 1.7)]) \
        + drift * es * wander(t, [(3.0, 3.1, seed + 0.9), (1.4, 2.2, seed * 1.3)])
    p["pitch"] = p["pitch"] * gp + fast * e * wander(t, [(0.8, 1.1, seed + 1.1), (0.45, 0.62, seed * 0.6)]) \
        + drift * es * wander(t, [(1.8, 2.7, seed + 2.0)])
    p["roll"] = p["roll"] * gp + fast * e * wander(t, [(0.5, 1.7, seed + 2.3)]) + drift * es * wander(t, [(1.2, 3.4, seed + 0.2)])
    if "brow" in p:
        p["brow"] = p["brow"] * gb
    if fam != "think":                        # brows are never frozen: lifts riding the head's own beats
        k = 1.0 if fam in ("talk", "listen") else 1.4   # idle / reactions: QA brow std 0.04-0.07 -> stronger lifts
        if name == "concern":
            k = 0.6                                       # the furrow (-12) only eases a little: never reads as surprise
        p["brow"] = p.get("brow", np.zeros(n)) + k * e * np.maximum(0, wander(t, [(4.5, 1.9, seed), (2.5, 1.15, seed + 0.4)]))
    soft = lambda v, lim: lim * np.tanh(v / lim)   # noqa: E731  soft limit: no flat-topped stop at the key's reach
    p["yaw"] = soft(p["yaw"], 9.5); p["pitch"] = soft(p["pitch"], 7.5); p["roll"] = soft(p["roll"], 6.0)
    p["brow"] = np.clip(p.get("brow", np.zeros(n)), -12, 10)
    p["sway"] = p.get("sway", np.zeros(n)) * 1.3
    # ---- calm pass (owner 2026-12-01 pm: "very unnecessary head movement", smiles / laughs when not needed): a calm,
    # professional advisor. Every head channel is slowed (a 0.25 s low-pass: fewer direction changes, no quick jerks)
    # and scaled down to small peaks; brows calmer; the eye smile only where a smile belongs (the greeting, a thank-you,
    # a confirmed booking, the post-reply warm reaction), elsewhere next to none.
    calm = CALM.get(fam, CALM["react"])
    ek = env(t, T, 0.35, 0.35)
    sig = 0.25 * FPS
    k_ = np.exp(-0.5 * (np.arange(-int(3 * sig), int(3 * sig) + 1) / sig) ** 2); k_ /= k_.sum()
    lp = lambda v: np.convolve(np.pad(v, len(k_) // 2, mode="edge"), k_, mode="valid")   # noqa: E731
    for ch, lim in zip(("yaw", "pitch", "roll"), calm[:3]):
        v = lp(p[ch]) * calm[4]
        p[ch] = soft(v, lim) * ek
    bmin, bmax = calm[3]
    p["brow"] = np.clip(lp(p["brow"]) * calm[5], bmin, bmax) * ek
    p["sway"] = p["sway"] * 0.6
    cap = SMILE_CAP.get(cat, 0.05)
    if "esmile" in p:
        p["esmile"] = np.minimum(p["esmile"], cap)
    # a mid-clip return to the photo pose (breathing is at a zero crossing at T/2 by construction): a switch point, so a
    # new state (the customer starts talking) never waits for the whole clip
    for c in flags.get("dips", []):
        k = 1 - bump(t, c * T, 0.5)
        p = {ch: (v if ch == "breath" else v * k) for ch, v in p.items()}
    if RT_BLINK and fam == "talk":
        p["blink"] = np.zeros(n)
    return T, cat, flags, n, t, p


def neutral_dist(p: dict, i: int) -> float:
    """how far frame i is from the photo, in ~degrees of head motion (blink / lean / smile weighted to never pass)"""
    g = lambda k: abs(float(p[k][i])) if k in p else 0.0   # noqa: E731
    return (g("yaw") + g("pitch") + g("roll") + g("brow") / 3 + (g("gx") + g("gy")) / 3 + 12 * g("blink") + 120 * g("lean")
            + 6 * g("smile") + 2 * g("esmile") + 0.6 * g("breath") + 0.6 * g("sway"))


def render(name: str, F: Fields, M: MouthFit, sheet: Path | None = None) -> dict:
    T, cat, flags, n, t, p = curves(name)
    mp4 = DEST / f"m3_{name}.mp4"
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{F.W}x{F.H}",
                             "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "26",
                             # one keyframe per clip (2026-12-01 eye QA): -g 12 starved the P-frames, so the eyes went soft
                             # and snapped sharp every 0.5 s ("eye blowing"); the card only seeks to 0 (stall recovery aside)
                             "-pix_fmt", "yuv420p", "-g", str(GOP), "-sc_threshold", "0", "-movflags", "+faststart", str(mp4)],
                            stdin=subprocess.PIPE)
    # the same frames with her matte as alpha (Chrome / Firefox / Edge: the card's animated sunlight shows through)
    webm = DEST / f"m3_{name}.webm"
    proc_a = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{F.W}x{F.H}",
                               "-r", str(FPS), "-i", "-", "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0",
                               "-crf", str(WEBM_CRF), "-deadline", "good", "-cpu-used", "2", "-row-mt", "1", "-g", str(GOP),
                               "-auto-alt-ref", "0", str(webm)], stdin=subprocess.PIPE)
    track, res_mean, res_max, disp, etrack = [], [], [], [], []
    face_sel = (slice(BOX[1], BOX[3], 4), slice(BOX[0], BOX[2], 4))
    tiles = []
    for i in range(n):
        q = {k: float(v[i]) for k, v in p.items()}
        if i == 0 or i == n - 1:
            q = {}                                         # first / last frame ARE the photo
        try:
            img, fl = F.frame(q)
        except MemoryError:
            for pr in (proc, proc_a):
                pr.kill(); pr.wait()
            raise
        proc.stdin.write(img.tobytes())
        proc_a.stdin.write(F.rgba.tobytes())
        m, rm, rx = M.fit(fl)
        track.append([round(float(x), 5) if j < 4 else round(float(x), 2) for j, x in enumerate(m)])
        me, _, _ = F.efit.fit(fl)
        etrack.append([round(float(x), 5) if j < 4 else round(float(x), 2) for j, x in enumerate(me)])
        res_mean.append(rm); res_max.append(rx)
        disp.append(float(np.abs(fl[face_sel]).mean()) + 3 * float(q.get("blink", 0) > 0.05))
        if sheet is not None and i in set(np.linspace(0, n - 1, 8).round().astype(int)):
            tiles.append(cv2.resize(img[40:600, 100:540], (220, 280)))
    proc.stdin.close(); proc.wait()
    proc_a.stdin.close(); proc_a.wait()
    disp = np.array([neutral_dist(p, i) for i in range(n)])
    # cut points: near-neutral frames (< ~0.7 deg of total head motion, eyes open), at least 0.6 s from either end
    cuts = [round(i / FPS, 3) for i in range(1, n - 1) if disp[i] < 0.7 and disp[i] <= disp[i - 1] and disp[i] <= disp[i + 1]
            and 0.6 < i / FPS < T - 0.6]
    merged = []
    for c in cuts:
        if not merged or c - merged[-1] > 0.5:
            merged.append(c)
    # gaze aside (the runtime lid sprite has the eyes straight ahead): the card does not start a closure in these frames
    gz = np.abs(p.get("gx", np.zeros(n))) + np.abs(p.get("gy", np.zeros(n))) > 1.2
    gaze = []
    for i in range(n):
        if gz[i] and (not gaze or gaze[-1][1] != round((i - 1) / FPS, 3)):
            gaze.append([round(i / FPS, 3), round(i / FPS, 3)])
        elif gz[i]:
            gaze[-1][1] = round(i / FPS, 3)
    (DEST / f"m3_{name}.track.json").write_text(json.dumps({"fps": FPS, "frames": n, "m": track, "e": etrack}, separators=(",", ":")), encoding="utf-8")
    if sheet is not None and tiles:
        sheet.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(sheet / f"m3_{name}.png"), cv2.cvtColor(np.hstack(tiles), cv2.COLOR_RGB2BGR))
    peak = {k: round(float(np.abs(v).max()), 2) for k, v in p.items() if k in ("yaw", "pitch", "roll", "brow", "lean")}
    return {"file": f"m3_{name}.mp4", "track": f"m3_{name}.track.json", "cat": cat, "dur": round((n - 1) / FPS, 4),
            "cuts": merged, "rtblink": bool(RT_BLINK and float(np.abs(p.get("blink", np.zeros(1))).max()) == 0.0 and cat.startswith("talk")),
            "gaze": gaze, "lidv": 4, "mouth": flags.get("mouth", "neutral"), "onset": bool(flags.get("onset")), "kb": mp4.stat().st_size // 1024,
            "alpha": webm.name, "alpha_kb": webm.stat().st_size // 1024,
            "reg_mean_px": round(float(np.mean(res_mean)), 3), "reg_max_px": round(float(np.max(res_max)), 3), "peak": peak}


def check(F: Fields, out: Path):
    """synthesised vs real LivePortrait renders at poses the keys do not contain"""
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, p in [("chk_yaw3", dict(yaw=3.0)), ("chk_combo", dict(yaw=5.0, pitch=3.0, roll=2.0)), ("yaw_p", dict(yaw=6.0))]:
        real = _imread(KEYS / f"{key}.png")
        syn, _ = F.frame(p)
        y0, y1, x0, x1 = BOX[1], BOX[3], BOX[0], BOX[2]
        d = np.abs(real[y0:y1, x0:x1].astype(np.float32) - syn[y0:y1, x0:x1].astype(np.float32)).mean()
        dn = np.abs(real[y0:y1, x0:x1].astype(np.float32) - F.base[y0:y1, x0:x1]).mean()
        print(f"{key}: mean abs diff synth vs LP {d:.2f} (photo vs LP {dn:.2f})")
        rows.append(np.hstack([cv2.resize(x[40:600, 100:540], (330, 420)) for x in (real, syn)]))
    cv2.imwrite(str(out / "m3_check.png"), cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR))


def main() -> int:
    args = sys.argv[1:]
    sheet = None
    if "--sheet" in args:
        i = args.index("--sheet"); sheet = Path(args[i + 1]); del args[i:i + 2]
    t0 = time.time()
    F = Fields()
    print(f"fields {time.time() - t0:.1f}s", flush=True)
    if "--check" in args:
        check(F, sheet or Path("."))
        return 0
    M = MouthFit(F.H, F.W)
    F.efit = EyeFit(F.lids)
    lids = F.lids.sprite(F.fg, MOUTHS / "eyelids_lp.png")
    names = args or list(CLIPS)
    DEST.mkdir(parents=True, exist_ok=True)
    man_p = DEST / "motion3d.json"
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else {"clips": {}}
    def write_man():
        man.update({"version": time.strftime("%Y%m%d%H%M%S"), "fps": FPS, "width": F.W, "height": F.H,
                    "mask": "grid_lp_m3mask.png", "lids": lids})
        man_p.write_text(json.dumps(man, indent=1), encoding="utf-8")
    for nm in names:
        t1 = time.time()
        for attempt in range(4):   # a low-memory machine: a failed allocation retries the clip instead of losing the run
            try:
                info = render(nm, F, M, sheet)
                break
            except MemoryError:
                print(nm, "MemoryError, retry", attempt + 1, flush=True)
                time.sleep(20)
        else:
            raise MemoryError(nm)
        info["render_s"] = round(time.time() - t1, 1)
        man["clips"][nm] = info
        write_man()                 # after every clip: an interrupted run leaves a manifest that matches the files
        print(nm, json.dumps(info), flush=True)
    man.update({"version": time.strftime("%Y%m%d%H%M%S"), "fps": FPS, "width": F.W, "height": F.H,
                "note": "Galaxy Toyota Neha motion-3D clips (D:/galaxy_toyota_bot/face/tools/m3_clips_gt.py = ACR m3_clips.py): LP head rotation keys + flow synthesis; m = photo->frame affine per frame for the lip grid; cuts = near-neutral switch points",
                "mask": "grid_lp_m3mask.png", "lids": lids})
    man["clips"] = {k: man["clips"][k] for k in CLIPS if k in man["clips"]}
    man_p.write_text(json.dumps(man, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
