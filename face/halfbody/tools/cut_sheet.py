"""Contact sheet + motion stats for the cut-point takes vs the live takes of the same name (2026-12-05).

Per clip: a row of frames of the NEW take (cut-point frames framed green, mid-segment peaks framed grey), then a strip
with the pose distance from the photo over time (cut_check.pose_series: old = grey, new = green, cut points = green
ticks). Stats per clip, old vs new: mean / peak pose px, p95 per-frame pose speed (px / frame), share of frames
within 1 px of the photo pose.

    python -I cut_sheet.py <out.png> <stats.json> clip [clip ...]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cut_check import pose_series  # noqa: E402

P = Path(r"D:\galaxy_toyota_bot\face\assets\prepared")
OLD, NEW = P / "clips_neha_lp", P / "clips_neha_lp_cuts"
TW, TH = 150, 200          # tile (crop 60..700 x 60..913? -> face + shoulders 100..540 x 40..626)


def frames(mp4):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 852, 640, 3)


def stats(ps):
    v = np.abs(np.diff(ps))
    return {"mean_px": round(float(ps.mean()), 2), "peak_px": round(float(ps.max()), 2),
            "speed_p95_px_per_frame": round(float(np.percentile(v, 95)), 3),
            "near_photo_share": round(float((ps < 1.0).mean()), 3)}


def main():
    out, sj, names = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    mo = json.loads((OLD / "motion3d.json").read_text(encoding="utf-8"))
    mn = json.loads((NEW / "motion3d.json").read_text(encoding="utf-8"))
    lid = mo["lids"]["box"]
    rows, st = [], {}
    for n in names:
        co, cn = mo["clips"][n], mn["clips"][n]
        po = pose_series(json.loads((OLD / co["track"]).read_text(encoding="utf-8")), lid)
        pn = pose_series(json.loads((NEW / cn["track"]).read_text(encoding="utf-8")), lid)
        fps = 24
        cuts = [int(round(c * fps)) for c in cn["cuts"]]
        st[n] = {"old": stats(po), "new": stats(pn), "cuts": cn["cuts"]}
        # tiles: each cut frame + the pose peak of each segment
        bounds = [0] + cuts + [len(pn) - 1]
        pick = []
        for a, b in zip(bounds, bounds[1:]):
            pick.append((a + int(np.argmax(pn[a:b + 1])), False))
            if b in cuts:
                pick.append((b, True))
        fr = frames(NEW / cn["file"])
        tiles = []
        for i, is_cut in pick[:10]:
            im = cv2.resize(fr[i][40:626, 100:540], (TW, TH), interpolation=cv2.INTER_AREA)
            col = (40, 200, 40) if is_cut else (150, 150, 150)
            im = cv2.copyMakeBorder(im, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=col)
            cv2.putText(im, f"{i / fps:.2f}s{' CUT' if is_cut else ''}", (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1, cv2.LINE_AA)
            tiles.append(im)
        row = np.hstack(tiles)
        Wd = 10 * (TW + 6)
        row = np.hstack([row, np.full((row.shape[0], Wd - row.shape[1], 3), 255, np.uint8)]) if row.shape[1] < Wd else row[:, :Wd]
        # pose strip
        sh = 90
        strip = np.full((sh, Wd, 3), 255, np.uint8)
        top = max(po.max(), pn.max(), 1.0)
        for ser, col in ((po, (160, 160, 160)), (pn, (40, 170, 40))):
            pts = np.array([[int(8 + (Wd - 16) * i / (len(ser) - 1)), int(sh - 8 - (sh - 20) * ser[i] / top)] for i in range(len(ser))], np.int32)
            cv2.polylines(strip, [pts], False, col, 2, cv2.LINE_AA)
        for c in cuts:
            x = int(8 + (Wd - 16) * c / (len(pn) - 1))
            cv2.line(strip, (x, 4), (x, sh - 4), (40, 200, 40), 1)
        y0 = int(sh - 8 - (sh - 20) * 0.5 / top)
        cv2.line(strip, (8, y0), (Wd - 8, y0), (200, 200, 255), 1)
        cv2.putText(strip, f"{n}: pose px vs photo  old (grey) mean {st[n]['old']['mean_px']} / new (green) mean {st[n]['new']['mean_px']}; "
                    f"cuts {cn['cuts']}  (blue line = 0.5 px)", (10, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1, cv2.LINE_AA)
        rows += [row, strip, np.full((8, Wd, 3), 255, np.uint8)]
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), np.vstack(rows))
    sj.write_text(json.dumps(st, indent=1), encoding="utf-8")
    for n, s in st.items():
        print(n, json.dumps(s))


if __name__ == "__main__":
    main()
