"""rx2d pass (2026-12-07, owner: "Anam jaisa photo jaisa asli, body reaction ke saath"): more takes for the 2D Neha card
so the same head motion does not repeat and she visibly reacts while the customer talks. Same renderer as every other
take: m3_clips_gt.py (flow fields from the cached LivePortrait keys of the Toyota portrait, face/work/m3_keys, made by
m3_keys_gt.py from assets/path_b/mouths/base.png == portrait/neha_toyota_card_640x852.png, pixel-identical) + the cut
points of m3_cuts_gt.py (talk / listen / idle takes return EXACTLY to the photo every ~1-1.9 s). No new keys, no driving
video: every move is a scripted curve (yaw / pitch / roll / brow / gaze / eye-smile / blink / lean / breath / sway).

New takes (card category in brackets; the calm pass and its per-family limits apply unchanged):
  listening  listen_d, listen_g [listen_s: soft eye smile, only after a smile line]; listen_e, listen_f [listen]
  acks       nod_c (tiny "mm-hm"), nod_d (double nod), ack_brow (brow flash + nod) [nod]
  thinking   think_c (glance down-aside, brows in), think_d (look up-aside) [think]
  smile      warm_b, warm_c [warm];  concern_b [concern]
  speaking   talk_h, talk_i, talk_j, talk_k [talk], talk_w2 [talk_w], talk_x3 [talk_x], book_c [talk_book]
  idle       idle_e, idle_f [idle]
Every new manifest entry carries "rx2d": 1 (the card ignores them unless its rx2d switch is on).

Output: face/assets/prepared/clips_neha_rx2d/ = an M3 overlay folder (human_bot/llm/reaction_clips.py):
  hard links of every clips_neha_lp_cuts take (same bytes, no extra disk) + the new takes, reactions.json (the cut takes
  + the new takes), motion3d.json (info), eyelids_lp.png (a copy: the live path_b one is never rewritten), ACTIVE.
Resumable: a take already in reactions.json with its 3 files is skipped (--force re-renders).

    <acr>/tran_moment/liveportrait/.venv/Scripts/python.exe -I -B face/tools/m3_rx2d_gt.py [--force] [--sheet DIR] [clip ...]
Runs at BELOW_NORMAL priority (ffmpeg children inherit it); one clip in memory at a time.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

T_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(T_DIR))
import m3_clips_gt as B  # noqa: E402
import m3_cuts_gt as C   # noqa: E402  (installs its cut-point curves into B.curves)

from m3_clips_gt import env, bump, hold, wander, nod, blink, breath, _talk  # noqa: E402

GT = B.GT
CUTS = GT / "assets" / "prepared" / "clips_neha_lp_cuts"
RX = GT / "assets" / "prepared" / "clips_neha_rx2d"
B.DEST = RX
FPS = B.FPS

# name -> (seconds, RENDER category (calm-pass family + smile cap), card category, eye-smile cap or None, f(t, T))
NEW = {
    # ---- listening (rest cuts). listen_s = a soft eye smile while she listens (card: only after a smile line)
    "listen_d": (5.5, "listen", "listen_s", 0.3, lambda t, T: dict(
        pitch=nod(t, 1.3, 1.8) + nod(t, 3.6, 2.2) + 0.5 * env(t, T), roll=1.8 * hold(t, 0.3, T, 1.0),
        yaw=env(t, T) * wander(t, [(0.9, 5.5, 2.4)]), brow=1.5 * bump(t, 1.0, 0.6),
        esmile=0.3 * hold(t, 0.4, T - 0.3, 0.9), blink=blink(t, [2.5, 4.7]), breath=breath(t, T, 3.8, 1.2),
        sway=0.4 * hold(t, 0.3, T, 1.0))),
    "listen_e": (5.0, "listen", "listen", None, lambda t, T: dict(          # interested: brow raises + nods
        pitch=nod(t, 1.6, 1.6) + nod(t, 3.5, 2.0) + 0.4 * env(t, T), roll=-1.6 * hold(t, 0.3, T, 1.0),
        yaw=env(t, T) * wander(t, [(-0.8, 5.0, 1.1)]) + 1.0 * hold(t, 2.2, 3.1, 0.4),
        brow=3.0 * bump(t, 0.8, 0.5) + 2.0 * bump(t, 3.2, 0.5), blink=blink(t, [2.1, 4.3]),
        breath=breath(t, T, 3.8, 1.2), sway=-0.4 * hold(t, 0.3, T, 1.0))),
    "listen_f": (5.0, "listen", "listen", None, lambda t, T: dict(          # "mm-hm": small quick nods
        pitch=nod(t, 0.9, 1.4, 0.24) + nod(t, 1.4, 1.0, 0.22) + nod(t, 2.8, 1.6, 0.26) + nod(t, 3.9, 1.2, 0.24),
        roll=1.2 * hold(t, 0.3, T, 1.0), yaw=env(t, T) * wander(t, [(0.7, 5.0, 0.3)]),
        brow=1.2 * bump(t, 2.7, 0.5), blink=blink(t, [2.3]), breath=breath(t, T, 3.8, 1.2),   # one blink: two left no cut plan
        sway=0.3 * hold(t, 0.3, T, 1.0))),
    "listen_g": (6.0, "listen", "listen_s", 0.3, lambda t, T: dict(
        lean=0.012 * hold(t, 0.2, T, 1.0), roll=-2.0 * hold(t, 0.3, T, 1.0),
        pitch=nod(t, 2.0, 2.0) + nod(t, 4.2, 1.6) + 0.4 * env(t, T), yaw=env(t, T) * wander(t, [(-1.0, 6.0, 0.8)]),
        brow=1.2 * bump(t, 1.2, 0.6), esmile=0.3 * hold(t, 0.5, T - 0.3, 1.0), blink=blink(t, [1.2, 3.3, 5.2]),
        breath=breath(t, T, 4.0, 1.3), sway=-0.4 * hold(t, 0.3, T, 1.0))),
    # ---- acknowledgements while the customer talks (one-shots, played at the listening take's next cut point)
    "nod_c": (1.3, "nod", "nod", None, lambda t, T: dict(
        pitch=nod(t, 0.45, 2.0, 0.24), brow=1.0 * bump(t, 0.4, 0.35), breath=breath(t, T, 1.3, 0.6))),
    "nod_d": (1.9, "nod", "nod", None, lambda t, T: dict(
        pitch=nod(t, 0.5, 2.2, 0.26) + nod(t, 1.05, 1.6, 0.24), roll=-1.0 * hold(t, 0.1, 1.8, 0.4),
        brow=1.0 * bump(t, 0.5, 0.4), breath=breath(t, T, 1.9, 0.7))),
    "ack_brow": (1.6, "nod", "nod", None, lambda t, T: dict(
        brow=4.0 * bump(t, 0.45, 0.35), pitch=-0.6 * bump(t, 0.4, 0.3) + nod(t, 0.8, 1.6, 0.26),
        roll=0.8 * hold(t, 0.1, 1.5, 0.4), breath=breath(t, T, 1.6, 0.6))),
    # ---- thinking
    "think_c": (3.8, "think", "think", None, lambda t, T: dict(
        gx=-4.0 * hold(t, 0.35, 2.8, 0.4), gy=-4.0 * hold(t, 0.35, 2.8, 0.4), pitch=1.8 * hold(t, 0.4, 2.9, 0.5),
        yaw=-2.0 * hold(t, 0.4, 2.9, 0.55), roll=1.2 * hold(t, 0.5, 2.9, 0.5), brow=-2.5 * hold(t, 0.5, 2.6, 0.4),
        blink=blink(t, [3.2]), breath=breath(t, T, 3.8, 1.2))),
    "think_d": (3.6, "think", "think", None, lambda t, T: dict(
        gx=6.0 * hold(t, 0.3, 2.5, 0.4), gy=5.0 * hold(t, 0.3, 2.5, 0.4), pitch=-2.0 * hold(t, 0.4, 2.6, 0.5),
        roll=-2.0 * hold(t, 0.4, 2.6, 0.5), yaw=2.4 * hold(t, 0.4, 2.7, 0.55), brow=3.5 * hold(t, 0.35, 2.5, 0.4),
        blink=blink(t, [3.0]), breath=breath(t, T, 3.6, 1.2))),
    # ---- smile / concern reactions
    "warm_b": (2.8, "warm", "warm", None, lambda t, T: dict(
        esmile=0.6 * hold(t, 0.1, 2.7, 0.5), pitch=nod(t, 1.1, 2.2, 0.32), roll=-2.0 * hold(t, 0.2, 2.7, 0.6),
        brow=1.8 * bump(t, 0.7, 0.5), blink=blink(t, [2.05]), breath=breath(t, T, 2.8, 1.0))),
    "warm_c": (3.2, "warm", "warm", None, lambda t, T: dict(
        esmile=0.6 * hold(t, 0.15, 3.0, 0.5), pitch=nod(t, 0.9, 2.4, 0.3) + nod(t, 2.0, 1.6, 0.28),
        roll=1.6 * hold(t, 0.2, 3.0, 0.6), yaw=1.0 * hold(t, 0.3, 2.9, 0.6), blink=blink(t, [1.55]),
        breath=breath(t, T, 3.2, 1.0))),
    "concern_b": (3.4, "concern", "concern", None, lambda t, T: dict(
        brow=-8.0 * hold(t, 0.1, 3.2, 0.45), roll=2.4 * hold(t, 0.2, 3.2, 0.6),
        pitch=1.2 * hold(t, 0.2, 3.2, 0.6) + nod(t, 1.6, 2.0, 0.4) + nod(t, 2.6, 1.4, 0.35),
        blink=blink(t, [(1.05, 1.6)]), breath=breath(t, T, 3.4, 1.2))),
    # ---- speaking (talk cuts; the card draws the live lips; no baked blinks)
    "talk_h": (5.0, "talk", "talk", None, lambda t, T: _talk(T, t, nods=[(0.8, 2.0), (2.1, 2.6), (3.6, 2.0)], brows=[(2.0, 2.8, 0.45)],
                                                         turns=[(2.6, 3.8, 2.4)], tilts=[(0.5, 2.4, -1.6)], seed=33.1)),
    "talk_i": (4.5, "talk", "talk", None, lambda t, T: _talk(T, t, nods=[(1.0, 2.4), (2.0, 1.6), (3.2, 2.2)], brows=[(0.9, 2.2, 0.4), (3.1, 2.4, 0.4)],
                                                         gaze=[(1.5, 1.9, 2.2)], tilts=[(2.0, 4.0, 1.8)], seed=34.7, drift=0.9)),
    "talk_j": (5.5, "talk", "talk", None, lambda t, T: _talk(T, t, nods=[(0.7, 1.8), (1.6, 2.4), (2.9, 1.6), (4.2, 2.6)], brows=[(1.5, 3.0, 0.5)],
                                                         turns=[(1.2, 2.4, -2.8)], tilts=[(3.0, 5.0, -1.6)], seed=35.9)),
    "talk_k": (4.5, "talk", "talk", None, lambda t, T: _talk(T, t, nods=[(0.9, 2.8), (2.5, 2.2), (3.5, 1.6)], brows=[(0.8, 2.6, 0.45), (2.4, 2.2, 0.4)],
                                                         turns=[(1.6, 2.8, 2.0)], seed=37.3, base_roll=-0.6)),
    "talk_w2": (4.5, "talk_w", "talk_w", None, lambda t, T: _talk(T, t, nods=[(0.8, 2.0), (2.3, 2.4)], brows=[(0.7, 2.2, 0.5)],
                                                              tilts=[(0.4, 4.1, -1.8)], blinks=[], es=0.8, seed=38.4)),
    "talk_x3": (4.5, "talk_x", "talk_x", None, lambda t, T: _talk(T, t, nods=[(0.6, 3.0), (1.8, 2.6), (3.0, 3.2)], brows=[(0.5, 4.0, 0.45), (2.9, 3.6, 0.45)],
                                                              turns=[(1.2, 2.3, 2.6)], es=0.6, seed=39.6)),
    "book_c": (4.5, "talk_book", "talk_book", None, lambda t, T: _talk(T, t, nods=[(0.8, 2.6), (1.25, 1.8), (2.6, 2.8), (3.05, 1.6)],
                                                                    brows=[(0.7, 3.0, 0.45)], tilts=[(1.5, 3.9, -1.8)], es=0.6, seed=40.2)),
    # ---- idle (rest cuts)
    "idle_e": (6.0, "idle", "idle", None, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(-1.7, 6.0, 0.9), (0.5, 2.5, 1.9)]) - 1.2 * hold(t, 3.4, 4.6, 0.5),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(0.8, 4.1, 1.6)]), roll=env(t, T, 1.0, 1.0) * wander(t, [(-1.3, 6.0, 0.4)]),
        gx=-3.0 * hold(t, 3.4, 4.4, 0.12), gy=-1.0 * hold(t, 3.4, 4.4, 0.12), brow=1.2 * bump(t, 1.5, 0.6),
        blink=blink(t, [1.0, 5.1]), breath=breath(t, T, 4.0, 1.5), sway=0.3 * env(t, T, 1, 1) * wander(t, [(-2.0, 6.0, 0.9)]))),
    "idle_f": (6.5, "idle", "idle", None, lambda t, T: dict(
        yaw=env(t, T, 1.0, 1.0) * wander(t, [(1.5, 6.5, 2.6)]) + 1.2 * hold(t, 4.2, 5.4, 0.5),
        pitch=env(t, T, 1.0, 1.0) * wander(t, [(-0.9, 4.6, 0.8)]) + 0.9 * bump(t, 2.2, 0.6),
        roll=env(t, T, 1.0, 1.0) * wander(t, [(1.4, 6.5, 1.3)]), gx=2.5 * hold(t, 4.3, 5.2, 0.12), gy=1.2 * hold(t, 4.3, 5.2, 0.12),
        blink=blink(t, [2.0, 3.9]), breath=breath(t, T, 4.2, 1.5), sway=0.3 * env(t, T, 1, 1) * wander(t, [(2.0, 6.5, 2.6)]))),
}

for _n, (_T, _cat, _card, _cap, _fn) in NEW.items():
    B.CLIPS[_n] = (_T, _cat, {"mouth": "smile"} if _cat == "warm" else {}, _fn)   # warm: as the old warm take
    if _cat in ("idle", "listen"):
        C.REST_CUT.add(_n)                    # rest cut points (talk takes get theirs from their category)


def done(nm, ov):
    c = ov.get("clips", {}).get(nm)
    return bool(c) and all((RX / c[k]).exists() and (RX / c[k]).stat().st_size > 0 for k in ("file", "track", "alpha"))


def link_cut_takes(ov):
    """the cut overlay's takes as hard links (same volume) so this folder is a complete overlay on its own"""
    src = json.loads((CUTS / "reactions.json").read_text(encoding="utf-8"))
    for nm, c in src["clips"].items():
        for k in ("file", "alpha", "track"):
            s, d = CUTS / c[k], RX / c[k]
            if not d.exists():
                try:
                    os.link(s, d)
                except OSError:
                    shutil.copy2(s, d)
        ov["clips"].setdefault(nm, c)
    return src


def main() -> int:
    args = sys.argv[1:]
    sheet = None
    if "--sheet" in args:
        i = args.index("--sheet"); sheet = Path(args[i + 1]); del args[i:i + 2]
    force = "--force" in args
    if force:
        args.remove("--force")
    C.below_normal()
    mpath = B.MOUTHS / "grid_lp_m3mask.png"
    assert mpath.stat().st_mtime > (B.MOUTHS / "grid_lp.jpg").stat().st_mtime, "lip mask stale: B.grid_mask would rewrite a live file"
    RX.mkdir(parents=True, exist_ok=True)
    ov_p = RX / "reactions.json"
    ov = json.loads(ov_p.read_text(encoding="utf-8")) if ov_p.exists() else {"version": "", "replace_cats": [], "clips": {}}
    src = link_cut_takes(ov)
    names = args or list(NEW)
    todo = [n for n in names if force or not done(n, ov)]
    print(len(todo), "to render:", " ".join(todo), flush=True)
    t0 = time.time()
    if todo:
        F = B.Fields()
        print(f"fields {time.time() - t0:.1f}s", flush=True)
        M = B.MouthFit(F.H, F.W)
        F.efit = B.EyeFit(F.lids)
        F.lids.sprite(F.fg, RX / "eyelids_lp.png")          # never the live path_b copy
        for nm in todo:
            T, rcat, card, cap, _ = NEW[nm]
            old_cap = B.SMILE_CAP.get(rcat)
            if cap is not None:
                B.SMILE_CAP[rcat] = cap
            t1 = time.time()
            try:
                info = B.render(nm, F, M, sheet)
            finally:
                if cap is not None:
                    if old_cap is None:
                        B.SMILE_CAP.pop(rcat, None)
                    else:
                        B.SMILE_CAP[rcat] = old_cap
            L = getattr(C.curves_cut, "last", None)
            if C.kind(nm, rcat) is not None and L:
                info["cuts"] = [round(i / FPS, 4) for i in L["idx"]]
                info["cutv"] = C.CUTV; info["cut_r"] = L["r"]; info["cut_wide"] = L["R"]; info["cut_kind"] = L["kind"]
            C.curves_cut.last = None
            info["render_s"] = round(time.time() - t1, 1)
            trp = RX / info["track"]
            tr = json.loads(trp.read_text(encoding="utf-8"))
            tb = time.time()
            tr["b"] = C.body_track(RX / info["file"])
            trp.write_text(json.dumps(tr, separators=(",", ":")), encoding="utf-8")
            info["body_s"] = round(time.time() - tb, 1)
            info["cat"] = card
            info["rx2d"] = 1
            ov["clips"][nm] = info
            ov["version"] = "r" + time.strftime("%Y%m%d%H%M%S")
            ov_p.write_text(json.dumps(ov, indent=1), encoding="utf-8")       # after every take: resumable
            print(nm, json.dumps({k: info.get(k) for k in ("cat", "dur", "cuts", "kb", "alpha_kb", "render_s", "body_s", "reg_max_px", "peak")}), flush=True)
    # order: the cut overlay's takes, then the new ones
    ov["clips"] = {**{k: ov["clips"][k] for k in src["clips"] if k in ov["clips"]},
                   **{k: ov["clips"][k] for k in NEW if k in ov["clips"]}}
    ov["version"] = ov.get("version") or "r" + time.strftime("%Y%m%d%H%M%S")
    ov_p.write_text(json.dumps(ov, indent=1), encoding="utf-8")
    man = json.loads((CUTS / "motion3d.json").read_text(encoding="utf-8"))
    man["clips"].update({k: v for k, v in ov["clips"].items() if v.get("rx2d")})
    man["version"] = ov["version"]
    man["note"] = man.get("note", "") + " | clips_neha_rx2d (m3_rx2d_gt.py 2026-12-07): + rx2d takes (listening smiles / acks, think, warm, concern, talk variety)"
    (RX / "motion3d.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    (RX / "ACTIVE").write_text("rx2d overlay (face/tools/m3_rx2d_gt.py)\n", encoding="utf-8")
    nn = sum(1 for v in ov["clips"].values() if v.get("rx2d"))
    print("done", nn, "rx2d takes,", len(ov["clips"]), "overlay takes", f"{time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
