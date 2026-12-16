"""Neutral-cut check for the motion-3D takes (talk-clip cut points, 2026-12-05).

Pose distance of a frame from the photo pose, in portrait px, from the clip's own track (the same per-frame
photo->frame affines the card draws the lips / lids through):
  pose_px = max over the lip box + eye-lid box corners of |A q + t - q|   (m = lips, e = lids)
plus, from the decoded MP4, the mean |grey(frame) - grey(frame 0)| over the face crop (200..440 x 110..430, the
crop measure_speech.mjs samples) and over the shoulder band (rows 560..852); frame 0 is the photo through the codec.

    python -I cut_check.py <clip dir> [clip ...] [--pixels] [--json out.json]

Per clip: min pose_px in the middle 70 % (the audit number: old talk takes 0.3-4.7 px), and per listed cut point the
pose_px / grey distance at that frame. A cut passes when pose_px <= 0.5 and (with --pixels) face grey <= 1.0.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

GT = Path(r"D:\galaxy_toyota_bot\face\assets")
LIPBOX = json.loads((GT / "path_b" / "mouths" / "mouths_lp.json").read_text(encoding="utf-8"))["grid"]["box"]
PX_OK, GREY_OK = 0.5, 1.0


def corners(box):
    x, y, w, h = box
    return np.array([[x, y], [x + w, y], [x, y + h], [x + w, y + h]], float)


def aff_px(m, pts):
    a, b, c, d, e, f = m
    X = a * pts[:, 0] + c * pts[:, 1] + e
    Y = b * pts[:, 0] + d * pts[:, 1] + f
    return float(np.hypot(X - pts[:, 0], Y - pts[:, 1]).max())


def pose_series(tr, lidbox):
    pl, pe = corners(LIPBOX), corners(lidbox)
    return np.array([max(aff_px(m, pl), aff_px(e, pe)) for m, e in zip(tr["m"], tr["e"])])


def grey_series(mp4: Path):
    import cv2
    base = cv2.cvtColor(cv2.imread(str(GT / "path_b" / "mouths" / "base.png")), cv2.COLOR_BGR2GRAY).astype(np.float32)
    H, W = base.shape
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    v = np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(np.float32)
    # vs the clip's own decoded frame 0 (= the photo through the same codec: base.png vs any decoded frame is
    # already ~1.9-2.7 grey of codec / backdrop floor, so that is not the switch-relevant number)
    ref = v[0]
    face = np.abs(v[:, 110:430, 200:440] - ref[None, 110:430, 200:440]).mean((1, 2))
    body = np.abs(v[:, 560:, :] - ref[None, 560:, :]).mean((1, 2))
    return face, body


def check(d: Path, names, pixels=False):
    man = json.loads((d / "motion3d.json").read_text(encoding="utf-8")) if (d / "motion3d.json").exists() else \
        json.loads((d / "reactions.json").read_text(encoding="utf-8"))
    lidbox = (man.get("lids") or {}).get("box") or [235, 201, 172, 41]
    out = {}
    for n in names or list(man["clips"]):
        c = man["clips"][n]
        tr = json.loads((d / c["track"]).read_text(encoding="utf-8"))
        fps = tr["fps"]
        ps = pose_series(tr, lidbox)
        N = len(ps)
        mid = ps[int(0.15 * N):int(0.85 * N) + 1]
        r = {"cat": c["cat"], "dur": c["dur"], "frames": N, "mid70_min_px": round(float(mid.min()), 3),
             "mid70_median_px": round(float(np.median(mid)), 3), "peak_px": round(float(ps.max()), 3),
             "end_px": [round(float(ps[0]), 3), round(float(ps[-1]), 3)]}
        if pixels:
            fg, bg = grey_series(d / c["file"])
            r["end_grey"] = [round(float(fg[0]), 2), round(float(fg[-1]), 2)]
            r["peak_grey"] = round(float(fg.max()), 2)
        cps = []
        for t in c.get("cuts", []):
            i = int(round(t * fps))
            e = {"t": t, "px": round(float(ps[i]), 3)}
            if pixels:
                e["face_grey"] = round(float(fg[i]), 2); e["body_grey"] = round(float(bg[i]), 2)
            # pixels: no further from frame 0 than the clip's own last frame (= the photo, the switch point every take
            # already has; GOP 240 single-keyframe drift makes that ~2.5 grey) + 0.3, or <= GREY_OK
            e["ok"] = e["px"] <= PX_OK and (not pixels or e["face_grey"] <= max(GREY_OK, float(fg[-1]) + 0.3))
            cps.append(e)
        r["cuts"] = cps
        r["cuts_ok"] = all(e["ok"] for e in cps) if cps else None
        if cps:
            ts = [0.0] + [e["t"] for e in cps] + [c["dur"]]
            r["max_gap_s"] = round(float(np.diff(ts).max()), 3)
        out[n] = r
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    pix = "--pixels" in a
    if pix:
        a.remove("--pixels")
    jo = None
    if "--json" in a:
        i = a.index("--json"); jo = a[i + 1]; del a[i:i + 2]
    res = check(Path(a[0]), a[1:], pix)
    if jo:
        Path(jo).write_text(json.dumps(res, indent=1), encoding="utf-8")
    for n, r in res.items():
        print(n, json.dumps({k: v for k, v in r.items() if k != "cuts"}), "cuts:", json.dumps(r["cuts"]))
