"""Blinks baked into the LivePortrait clips (blink pass 2026-12-05).

The non-speaking takes (idle / listen / think / nod / warm / ...) carry their own blinks (m3_clips_gt.py CLIPS blink=...,
LidWarp on the photo); the speaking takes (rtblink) carry none and the card draws its own lids (embed.html EYES). The
card needs to know WHEN a take blinks by itself, to space its own blinks from them and to hold a baked blink open
(eyelids_lp_open.png drawn through the take's eye affine) when it would come too soon after another one.

Detection from the frames themselves (so it stays right after a re-render): every frame's eye box is pulled back to
photo space through the take's per-frame eye affine (track "e", the same one the card draws its lids through) and
compared with the 9 lid states of the photo (open = base.png, closures 1/8..8/8 = eyelids_lp.png), weighted by the lid
zone (the sprite's alpha). The closure is the best-matching level (sub-level by a parabola through the 3 best).

Writes:
  face/assets/path_b/mouths/blinks_lp.json   {"version", "fps", "clips": {name: {"kb", "frames", "b": [[t0, tp, t1, peak], ...]}}}
      t0 / t1 = first / last frame with closure >= 0.12, tp = peak frame (seconds of clip time), peak = 0..1.
      "kb" = the mp4 size the manifest lists: the card ignores an entry whose kb differs (a re-rendered take).
  face/assets/path_b/mouths/eyelids_lp_open.png   the photo's own open eyes in the lid box, alpha = the lid zone

  python -I face/halfbody/tools/baked_blinks.py [--check] [--no-overlay] [clip ...]     (numpy + Pillow + ffmpeg on PATH)

Overlay (2026-12-05, talk-clip cut points): the card plays the lp manifest MERGED with the overlay folder
(human_bot/llm/reaction_clips.py, HUMAN_BOT_M3_OVERLAY, default here face/assets/prepared/clips_neha_lp_cuts) while
its ACTIVE file exists, so a take the overlay replaces is measured from the overlay's own mp4 / track and keyed with the
overlay's kb. --no-overlay (or HUMAN_BOT_M3_OVERLAY=0) indexes the plain lp set: re-run it that way after a rollback.
--check measures and prints without writing, then verifies the written index against the merged manifest (every
clip present with the kb the card will see); exit 1 on a mismatch.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "face" / "assets"
CLIPS = ASSETS / "prepared" / "clips_neha_lp"
MOUTHS = ASSETS / "path_b" / "mouths"
THR = 0.12   # closure counted as part of a blink
OVERLAY = ASSETS / "prepared" / "clips_neha_lp_cuts"   # run_toyota.ps1 HUMAN_BOT_M3_OVERLAY (2026-12-05)


def overlay_dir(argv):
    """the overlay folder the bot serves (same rule as reaction_clips.overlay_dir), or None"""
    env = os.getenv("HUMAN_BOT_M3_OVERLAY", "").strip()
    if "--no-overlay" in argv or env == "0":
        return None
    d = Path(env) if env else OVERLAY
    return d if (d / "ACTIVE").is_file() and (d / "reactions.json").is_file() else None


def merged(man, ov):
    """{name: (folder, clip entry)} as the card sees them (reaction_clips.merge: same-named takes replaced, a replaced
    category's other base takes dropped)"""
    out = {k: (CLIPS, v) for k, v in man["clips"].items()}
    if ov is None:
        return out
    o = json.loads((ov / "reactions.json").read_text(encoding="utf-8"))
    oc = {k: v for k, v in (o.get("clips") or {}).items() if isinstance(v, dict) and v.get("cat")}
    rep = set(o.get("replace_cats") or []) & {v["cat"] for v in oc.values()}
    out = {k: fv for k, fv in out.items() if fv[1].get("cat") not in rep}
    out.update({k: (ov, v) for k, v in oc.items()})
    return out


def frames(mp4: Path, w: int, h: int):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    a = np.frombuffer(p.stdout, np.uint8)
    return a.reshape(-1, h, w, 3)


def main(argv):
    check = "--check" in argv
    only = [a for a in argv if not a.startswith("--")]
    man = json.loads((CLIPS / "motion3d.json").read_text(encoding="utf-8"))
    L = man["lids"]
    bx, by, bw, bh = L["box"]
    lv = L["levels"]
    atlas = np.asarray(Image.open(MOUTHS / L["file"]).convert("RGBA"), np.float32)
    base = np.asarray(Image.open(MOUTHS / "base.png").convert("RGB"), np.float32)
    zone = atlas[:bh, :, 3] / 255.0
    refs = [base[by:by + bh, bx:bx + bw]] + [atlas[k * bh:(k + 1) * bh, :, :3] for k in range(lv)]
    grey = lambda im: im @ np.array([0.299, 0.587, 0.114], np.float32)   # noqa: E731
    refg = np.stack([grey(r) for r in refs])                              # (lv + 1, bh, bw)
    wz = zone / zone.sum()
    # the open sprite: the photo's own eyes, alpha = the lid zone (the card draws it over a baked blink it holds open)
    if not check:
        op = np.dstack([refs[0], zone * 255.0])
        Image.fromarray(np.clip(op + 0.5, 0, 255).astype(np.uint8), "RGBA").save(MOUTHS / "eyelids_lp_open.png", optimize=True)
    ov = overlay_dir(argv)
    eff = merged(man, ov)
    out = {"version": man.get("version", ""), "fps": man.get("fps", 24), "thr": THR, "clips": {},
           "overlay": str(ov.name) if ov else None}
    print("overlay:", ov or "none (plain lp set)", flush=True)
    W, H = man.get("width", 640), man.get("height", 852)
    for name, (src, c) in eff.items():
        if only and name not in only:
            continue
        tr = json.loads((src / c["track"]).read_text(encoding="utf-8"))
        fps = tr.get("fps", 24)
        fr = frames(src / c["file"], W, H)
        E = tr["e"]
        n = min(len(fr), len(E))
        clo = np.zeros(n)
        for i in range(n):
            a, b, cc, d, e, f = E[i]
            # output (u, v) in the photo-space box -> input frame (X, Y) = e-affine(bx + u, by + v)
            data = (a, cc, a * bx + cc * by + e, b, d, b * bx + d * by + f)
            patch = np.asarray(Image.fromarray(fr[i]).transform((bw, bh), Image.Transform.AFFINE, data, Image.Resampling.BILINEAR), np.float32)
            g = grey(patch)
            err = np.array([(np.abs(g - r) * wz).sum() for r in refg])
            k = int(np.argmin(err))
            if 0 < k < lv:   # sub-level: parabola through the three best
                y0, y1, y2 = err[k - 1], err[k], err[k + 1]
                den = y0 - 2 * y1 + y2
                k = k + (0.5 * (y0 - y2) / den if den > 1e-6 else 0.0)
            clo[i] = max(0.0, min(1.0, k / lv))
        ev, i = [], 0
        while i < n:
            if clo[i] < THR:
                i += 1
                continue
            j = i
            while j < n and clo[j] >= THR:
                j += 1
            pk = i + int(np.argmax(clo[i:j]))
            if clo[pk] >= 0.3:   # a real closure, not a gaze / codec flicker
                ev.append([round(i / fps, 3), round(pk / fps, 3), round((j - 1) / fps, 3), round(float(clo[pk]), 2)])
            i = j
        out["clips"][name] = {"kb": c.get("kb"), "frames": n, "rtblink": bool(c.get("rtblink")), "b": ev}
        tag = "ov" if src != CLIPS else "lp"
        print(f"{name:10s} {tag} rt={int(bool(c.get('rtblink')))} n={n:3d} blinks={ev}  max={clo.max():.2f}", flush=True)
    if not check:
        if only:   # keep the other entries
            old = json.loads((MOUTHS / "blinks_lp.json").read_text(encoding="utf-8")) if (MOUTHS / "blinks_lp.json").is_file() else {"clips": {}}
            old["clips"].update(out["clips"])
            out["clips"] = old["clips"]
        (MOUTHS / "blinks_lp.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
        print("wrote", MOUTHS / "blinks_lp.json", "and eyelids_lp_open.png")
        return 0
    # --check: the written index against what the card will play (kb as the merged manifest lists it)
    idx = json.loads((MOUTHS / "blinks_lp.json").read_text(encoding="utf-8")).get("clips", {}) if (MOUTHS / "blinks_lp.json").is_file() else {}
    bad = []
    for name, (src, c) in eff.items():
        e = idx.get(name)
        if e is None:
            bad.append(f"{name}: missing")
        elif e.get("kb") != c.get("kb"):
            bad.append(f"{name}: index kb {e.get('kb')} != played kb {c.get('kb')} ({'overlay' if src != CLIPS else 'lp'})")
        elif name in out["clips"] and [x[:3] for x in e.get("b", [])] != [x[:3] for x in out["clips"][name]["b"]]:
            bad.append(f"{name}: index blinks {e.get('b')} != measured {out['clips'][name]['b']}")
    n_ov = sum(1 for s, _ in eff.values() if s != CLIPS)
    print(f"check: {len(eff)} clips played ({n_ov} from the overlay), {len(bad)} mismatch(es)")
    for b in bad:
        print("  ", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
