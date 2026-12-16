"""Blink numbers from a measure_speech.mjs probe.json, counting BOTH sources (blink pass 2026-12-05):
  - the card's runtime lids: EYES.log entries "ev" (planned on her speech) / "free" (free-running) / "fill"
  - the blinks baked into the clip on screen: the probe's (clip, frame) per rAF against blinks_lp.json
    (face/halfbody/tools/baked_blinks.py); a baked blink the card held open (probe col 10 == -1) is not counted.
Rates use the whole speaking / quiet time (analyze_probe.py's per_min_speaking leaves the screenshot bursts out of the
time but not out of the count, which inflates it).
    python -I analyze_blinks.py <probe.json> [...]
"""
import json
import sys
from pathlib import Path

import numpy as np

IDX = Path(__file__).resolve().parents[2] / "assets" / "path_b" / "mouths" / "blinks_lp.json"
# closed time (closure >= 0.5) per event kind, seconds: runtime shapes (embed.html eyesShape) and baked (blink(): 75 / 140 ms)
CLOSED_S = {"emph": 0.31, "blink": 0.14, "baked": 0.11}


def analyze(p):
    J = json.load(open(p, encoding="utf-8"))
    idx = json.load(open(IDX, encoding="utf-8"))["clips"]
    f = J["f"]
    t = np.array([r[0] for r in f], float)
    spk = np.array([r[7] for r in f], bool)
    dt = np.diff(t, prepend=t[0])
    dt[dt > 500] = 0   # a stalled tab is not time on screen
    sp_s, q_s = float(dt[spk].sum()) / 1000, float(dt[~spk].sum()) / 1000
    at = lambda tt: bool(spk[min(len(spk) - 1, max(0, int(np.searchsorted(t, tt))))])   # noqa: E731
    ev = []   # (t_ms, source, kind)
    for e in J["eyes"]:
        if len(e) > 2 and e[1] in ("ev", "free", "fill"):
            ev.append((e[0], "rt", e[2]))
    # baked: consecutive rows on the same clip event
    cur = None
    for r in f:
        name, fi = r[3], r[4]
        held = len(r) > 10 and r[10] is not None and r[10] < 0
        hit = None
        if name in idx and fi is not None and fi >= 0:
            ts = fi / 24.0
            for k, b in enumerate(idx[name]["b"]):
                if b[0] - 0.01 <= ts <= b[2] + 0.01:
                    hit = (name, k)
                    break
        if hit and hit != (cur[0] if cur else None):
            cur = (hit, r[0], held, (idx[name]["b"][hit[1]][2] - idx[name]["b"][hit[1]][0]))
            ev.append((r[0], "baked_held" if held else "baked", "slow" if cur[3] > 0.2 else "blink"))
        elif hit and held and ev and ev[-1][1] == "baked":
            # the probe's rAF callback runs before the card's in the same frame: the first row can predate the decision
            ev[-1] = (ev[-1][0], "baked_held", ev[-1][2])
        elif not hit:
            cur = None
    shown = sorted([e for e in ev if e[1] != "baked_held"])
    held = [e for e in ev if e[1] == "baked_held"]
    ts = np.array([e[0] for e in shown], float)
    gaps = np.diff(ts) / 1000 if len(ts) > 1 else np.array([])
    gq = gaps[gaps > 0.6]   # the second blink of a double blink (~0.3-0.45 s) is not a separate gap
    nsp = sum(1 for e in shown if at(e[0]))
    slow = sum(1 for e in shown if e[2] in ("emph", "slow"))
    after_baked = sum(1 for a, b in zip(shown, shown[1:]) if a[1] == "baked" and (b[0] - a[0]) < 1500)
    closed = sum(CLOSED_S["emph"] if e[2] == "emph" else CLOSED_S["baked"] * (1.6 if e[2] == "slow" else 1) if e[1] == "baked"
                 else CLOSED_S["blink"] for e in shown)
    pct = lambda q: round(float(np.percentile(gq, q)), 2) if len(gq) else None   # noqa: E731
    return {"file": p, "speaking_s": round(sp_s, 1), "quiet_s": round(q_s, 1), "n": len(shown),
            "runtime": sum(1 for e in shown if e[1] == "rt"), "baked": sum(1 for e in shown if e[1] == "baked"), "baked_held_open": len(held),
            "per_min_speaking": round(nsp / max(0.1, sp_s / 60), 1), "per_min_quiet": round((len(shown) - nsp) / max(0.1, q_s / 60), 1),
            "gap_s": {"min": round(float(gq.min()), 2) if len(gq) else None, "p10": pct(10), "median": pct(50), "p90": pct(90),
                      "under_2_5": int((gq < 2.5).sum()), "under_1_5": int((gq < 1.5).sum()), "n": int(len(gq))},
            "short_gaps": [[round((b[0] - J["t0"]) / 1000, 2), a[1], b[1], round((b[0] - a[0]) / 1000, 2)]
                           for a, b in zip(shown, shown[1:]) if 600 < b[0] - a[0] < 2500],
            "double_blinks":int(((gaps > 0) & (gaps <= 0.6)).sum()),
            "within_1_5s_after_baked": after_baked,
            "slow_share": round(slow / max(1, len(shown)), 2),
            "kinds": {k: sum(1 for e in shown if (e[1], e[2]) == k) for k in set((e[1], e[2]) for e in shown)},
            "eyes_closed_pct_of_time": round(100 * closed / max(0.1, sp_s + q_s), 2)}


if __name__ == "__main__":
    for a in sys.argv[1:]:
        r = analyze(a)
        r["kinds"] = {f"{s}:{k}": v for (s, k), v in r["kinds"].items()}
        print(json.dumps(r, indent=1))
