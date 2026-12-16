"""Talk takes with built-in neutral CUT POINTS (2026-12-05). Wraps m3_clips_gt.py (imported read-only, unchanged):
same keys, same curves, same calm pass, same encoder settings - plus a cut window.

Why: the 49 takes had no neutral mid-clip frame (talk takes: pose >= 0.6-5 px from the photo in the middle 70 %), so
the card had to play a take to its end after she stopped (0.6-1.9 s of head motion with silent lips) and speech start
waited 0-3.2 s on an idle / listen take.

How: after m3_clips_gt.curves() (gains, drift, calm pass, smile caps), every channel is multiplied by
    W(t) = prod_c (1 - bump(t, c, r))          (raised-cosine dips, zero value AND zero slope at each cut c)
so at a cut frame every channel is exactly 0 = the frame IS the photo (same as frame 0 / the last frame), and the
head arrives there at rest (the incoming take starts at rest too: no velocity jump). The cut times are chosen per
clip by dynamic programming on the frame grid: gaps in [lo, hi] s (talk 0.95-1.30, sustained-expression takes
1.15-1.50, idle / listen 1.30-1.70), minimising the motion the dips remove (sum of the clip's neutral_dist under each
dip), never within a blink. Sustained leans are scaled to 0.35 (a lean pumping in / out every second reads badly).

Output (never the live set): face/assets/prepared/clips_neha_lp_cuts/
  m3_<clip>.mp4 / .webm / .track.json (+ "b": per-frame lower-body (dx, dy), the body_track.py ECC measure, so the
  half-body plate follows THIS take, not the old take of the same name)
  motion3d.json  = the live manifest with the re-rendered entries replaced (cuts, "cutv": 2, "cut_r", "cut_px")
  reactions.json = overlay form (human_bot/llm/reaction_clips.py, HUMAN_BOT_M3_OVERLAY=<this folder> + ACTIVE)
Untouched takes (reactions, think, listen_a onset) are copied byte for byte when --all is given.

    <acr>/tran_moment/liveportrait/.venv/Scripts/python.exe -I -B m3_cuts_gt.py [--sheet DIR] [--all] [clip ...]
Runs itself at BELOW_NORMAL priority (ffmpeg children inherit it).
"""
from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

T_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(T_DIR))
import m3_clips_gt as B  # noqa: E402

GT = B.GT
LIVE = GT / "assets" / "prepared" / "clips_neha_lp"
NEW = GT / "assets" / "prepared" / "clips_neha_lp_cuts"
B.DEST = NEW                                     # B.render writes here (module global)
FPS = B.FPS
CUTV = 2

HOLD_CATS = {"talk_s", "talk_sorry", "talk_urg", "talk_ins", "talk_check"}
REST_CUT = {"idle_a", "idle_b", "idle_c", "idle_d", "listen_b", "listen_c"}   # listen_a = the lean-in onset: unchanged
SKIP = {"listen_a", "think_a", "think_b", "nod", "nod_b", "nod_slow", "tilt", "shake", "surprise", "concern", "warm"}


def kind(name, cat):
    if name in REST_CUT:
        return "rest"
    if cat.startswith("talk"):
        return "hold" if cat in HOLD_CATS else "talk"
    return None


SPACING = {"talk": (0.95, 1.30, 0.28), "hold": (1.15, 1.50, 0.32), "rest": (1.30, 1.70, 0.42)}
# v2 (after the pilot sheet: the plain dips pulled 6-8 px back in 0.28 s, p95 head speed 2-3x the live takes):
# (lo, hi, R, r): the clip's offset at each cut is subtracted under a WIDE raised-cosine bump (half-width R: the head
# drifts back over ~1 s and keeps its own micro-motion on the way), then a NARROW dip (half-width r) zeroes what is left
# and the velocity, so the cut frame is still exactly the photo, at rest
SPACING2 = {"talk": (1.05, 1.40, 0.50, 0.16), "hold": (1.15, 1.50, 0.55, 0.18), "rest": (1.30, 1.90, 0.60, 0.20)}
MODE = 2
_orig_curves = B.curves


def plan_cuts(T, n, t, p, lo, hi, r):
    """cut frame indices: DP over the frame grid, gaps in [lo, hi] (first one from 0 in [0.8 lo, hi]), last gap to
    the end in [0.6, hi]; cost = the clip's motion under each dip; no cut within r + 0.1 s of a blink"""
    d = np.array([B.neutral_dist(p, i) for i in range(n)])
    bl = p.get("blink", np.zeros(n))
    cost = np.full(n, np.inf)
    for i in range(1, n - 1):
        if np.any(np.abs(bl[np.abs(t - t[i]) <= r + 0.1]) > 0.01):
            continue
        cost[i] = float((d * B.bump(t, t[i], r)).sum())
    glo, ghi = int(round(lo * FPS)), int(round(hi * FPS))
    best = np.full(n, np.inf); prev = np.full(n, -1)
    for i in range(1, n - 1):
        if not np.isfinite(cost[i]):
            continue
        if int(round(0.8 * lo * FPS)) <= i <= ghi:
            best[i] = cost[i]; prev[i] = 0
        for k in range(max(1, i - ghi), i - glo + 1):
            if np.isfinite(best[k]) and best[k] + cost[i] < best[i]:
                best[i] = best[k] + cost[i]; prev[i] = k
    ends = [i for i in range(1, n - 1) if np.isfinite(best[i]) and int(round(0.6 * FPS)) <= (n - 1 - i) <= ghi]
    if not ends:
        raise RuntimeError("no cut plan fits")
    i = min(ends, key=lambda j: best[j])
    out = []
    while i > 0:
        out.append(int(i)); i = int(prev[i])
    return sorted(out)


def curves_cut(name):
    T, cat, flags, n, t, p = _orig_curves(name)
    k = kind(name, cat)
    if k is None:
        return T, cat, flags, n, t, p
    if MODE == 2:
        lo, hi, R, r = SPACING2[k]
    else:
        lo, hi, r = SPACING[k]; R = r
    for widen in (0.0, 0.2, 0.4, 0.6):       # baked blinks (idle / listen) can block every plan: widen the max gap
        try:
            idx = plan_cuts(T, n, t, p, lo, hi + widen, R if MODE == 2 else r)
            break
        except RuntimeError:
            continue
    else:
        raise RuntimeError(f"{name}: no cut plan fits")
    W = np.ones(n)
    for i in idx:
        W = W * (1 - B.bump(t, t[i], r))
    W[idx] = 0.0
    q = {}
    for ch, v in p.items():
        if ch == "blink":
            q[ch] = v                            # blinks are kept whole (no cut is placed near one)
            continue
        v = np.asarray(v, np.float64) * (0.35 if ch == "lean" else 1.0)
        if MODE == 2:                            # wide offset removal (bumps never overlap: gaps >= 2 R)
            v = v - sum(v[i] * B.bump(t, t[i], R) for i in idx)
        q[ch] = v * W
    curves_cut.last = {"idx": idx, "r": r, "R": R, "kind": k}
    return T, cat, flags, n, t, q


B.curves = curves_cut


# ------------------------------------------------------------------------------- lower-body track (body_track.py ECC)
_BASE = cv2.imread(str(B.MOUTHS / "base.png"))
Y0 = 700
_G0 = cv2.cvtColor(_BASE[Y0:], cv2.COLOR_BGR2GRAY).astype(np.float32)


def body_track(mp4: Path):
    H, W = _BASE.shape[:2]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, check=True).stdout
    v = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    sh = []
    for f in v:
        g1 = cv2.cvtColor(np.ascontiguousarray(f[Y0:]), cv2.COLOR_BGR2GRAY).astype(np.float32)
        warp = np.eye(2, 3, dtype=np.float32)
        try:
            _, warp = cv2.findTransformECC(_G0, g1, warp, cv2.MOTION_TRANSLATION,
                                           (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4), None, 5)
            dx, dy = float(warp[0, 2]), float(warp[1, 2])
        except cv2.error:
            dx = dy = 0.0
        sh.append((dx, dy) if abs(dx) < 20 and abs(dy) < 20 else (0.0, 0.0))
    a = np.array(sh, np.float32)
    if len(a) >= 3:
        a = np.stack([np.median(np.stack([np.roll(a[:, i], 1), a[:, i], np.roll(a[:, i], -1)]), 0) for i in range(2)], 1)
        a[0] = sh[0]; a[-1] = sh[-1]
    return np.round(a, 1).tolist()


def below_normal():
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass.restype = ctypes.c_int
        ok = k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
        print("priority below-normal", "ok" if ok else f"failed {ctypes.get_last_error()}", flush=True)
    except Exception as e:
        print("priority unchanged:", e, flush=True)


def main() -> int:
    args = sys.argv[1:]
    sheet = None
    if "--sheet" in args:
        i = args.index("--sheet"); sheet = Path(args[i + 1]); del args[i:i + 2]
    copy_rest = "--all" in args
    if copy_rest:
        args.remove("--all")
    below_normal()
    mpath = B.MOUTHS / "grid_lp_m3mask.png"
    assert mpath.stat().st_mtime > (B.MOUTHS / "grid_lp.jpg").stat().st_mtime, "lip mask stale: B.grid_mask would rewrite a live file"
    NEW.mkdir(parents=True, exist_ok=True)
    live = json.loads((LIVE / "motion3d.json").read_text(encoding="utf-8"))
    man_p = NEW / "motion3d.json"
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else json.loads(json.dumps(live))
    t0 = time.time()
    F = B.Fields()
    print(f"fields {time.time() - t0:.1f}s", flush=True)
    M = B.MouthFit(F.H, F.W)
    F.efit = B.EyeFit(F.lids)
    # the lid sprite is NOT rewritten in path_b/mouths (live); a copy here, to prove it is the same
    lids = F.lids.sprite(F.fg, NEW / "eyelids_lp.png")
    names = args or [n for n in B.CLIPS if kind(n, B.CLIPS[n][1]) is not None]
    for nm in names:
        if kind(nm, B.CLIPS[nm][1]) is None:
            print(nm, "has no cut plan (reaction / think / onset take): skipped", flush=True); continue
        t1 = time.time()
        info = B.render(nm, F, M, sheet)
        L = curves_cut.last
        info["cuts"] = [round(i / FPS, 4) for i in L["idx"]]
        info["cutv"] = CUTV; info["cut_r"] = L["r"]; info["cut_wide"] = L["R"]; info["cut_kind"] = L["kind"]
        info["render_s"] = round(time.time() - t1, 1)
        trp = NEW / info["track"]
        tr = json.loads(trp.read_text(encoding="utf-8"))
        tb = time.time()
        tr["b"] = body_track(NEW / info["file"])
        trp.write_text(json.dumps(tr, separators=(",", ":")), encoding="utf-8")
        info["body_s"] = round(time.time() - tb, 1)
        man["clips"][nm] = info
        man["version"] = "c" + time.strftime("%Y%m%d%H%M%S")
        man_p.write_text(json.dumps(man, indent=1), encoding="utf-8")
        print(nm, json.dumps({k: info[k] for k in ("dur", "cuts", "render_s", "body_s", "reg_max_px", "peak")}), flush=True)
    if copy_rest:
        for nm, c in live["clips"].items():
            if nm in man["clips"] and man["clips"][nm].get("cutv") == CUTV:
                continue
            for k in ("file", "alpha", "track"):
                src, dst = LIVE / c[k], NEW / c[k]
                if not dst.exists():
                    shutil.copy2(src, dst)
            man["clips"][nm] = c
        print("copied untouched takes", flush=True)
    man["clips"] = {k: man["clips"][k] for k in live["clips"] if k in man["clips"]}
    man["lids"] = live.get("lids", lids)
    man["note"] = (live.get("note", "") + " | clips_neha_lp_cuts (m3_cuts_gt.py 2026-12-05): talk / idle / listen takes with "
                   "neutral cut points every ~1-1.7 s (cutv 2: the frame at each cut IS the photo)")
    man_p.write_text(json.dumps(man, indent=1), encoding="utf-8")
    ov = {"version": man["version"], "replace_cats": [],
          "clips": {k: v for k, v in man["clips"].items() if v.get("cutv") == CUTV}}
    (NEW / "reactions.json").write_text(json.dumps(ov, indent=1), encoding="utf-8")
    print("done", len(ov["clips"]), "cut takes", f"{time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
