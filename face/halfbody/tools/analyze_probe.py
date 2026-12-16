"""Numbers from measure_speech.mjs probe.json: frame timing, visible jumps at clip switches, freezes, lip steps,
blinks, take variety.   python -I analyze_probe.py <probe.json> [...]  (prints one JSON per file)"""
import json
import sys

import numpy as np


def runs(mask):
    out, s = [], None
    for i, m in enumerate(mask):
        if m and s is None:
            s = i
        if not m and s is not None:
            out.append((s, i)); s = None
    if s is not None:
        out.append((s, len(mask)))
    return out


def analyze(p):
    J = json.load(open(p, encoding="utf-8"))
    f = J["f"]
    t = np.array([r[0] for r in f], float); dt = np.array([r[1] for r in f], float); d = np.array([r[2] for r in f], float)
    name = [r[3] for r in f]; o = np.array([r[5] if r[5] is not None else np.nan for r in f], float)
    spk = np.array([r[7] for r in f], bool)
    burst = np.zeros(len(t), bool)
    for tr in J["turns"]:
        burst |= (t >= tr["tSpeak"] - 50) & (t <= tr["tBurstEnd"] + 300)
    sel = spk & ~burst & (dt > 0)
    dts = dt[sel]
    res = {"file": p, "WxH": f'{J["W"]}x{J["H"]}', "qs": J["QS"], "errors": len(J["errors"]),
           "speaking_s": round(float(dts.sum()) / 1000, 1)}
    res["frame_ms"] = {"p50": round(float(np.percentile(dts, 50)), 1), "p95": round(float(np.percentile(dts, 95)), 1),
                       "p99": round(float(np.percentile(dts, 99)), 1), "max": round(float(dts.max()), 1),
                       "long_50ms_per_min": round(float((dts > 50).sum()) / (dts.sum() / 60000), 1),
                       "long_100ms_per_min": round(float((dts > 100).sum()) / (dts.sum() / 60000), 1),
                       "time_in_long_frames_pct": round(100 * float(dts[dts > 50].sum() / dts.sum()), 2)}
    # visible change per rAF (face crop): switches, outliers, freezes
    ok = d >= 0
    med = np.median(d[ok & spk]) if (ok & spk).any() else 0
    sw = [i for i in range(1, len(name)) if name[i] != name[i - 1] and name[i] and name[i - 1]]
    jumps = []
    for i in sw:
        w = d[max(0, i - 30):i + 30]; w = w[w >= 0]
        loc = float(np.median(w)) if len(w) else 0
        peak = float(max(d[i:i + 3].max(), 0))
        jumps.append({"t_s": round((t[i] - J["t0"]) / 1000, 2), "from": name[i - 1], "to": name[i], "speaking": bool(spk[i]),
                      "peak_diff": round(peak, 2), "local_median": round(loc, 2), "ratio": round(peak / max(loc, 0.05), 1)})
    res["switches"] = len(sw)
    pk = np.array([j["peak_diff"] for j in jumps]) if jumps else np.zeros(1)
    res["switch_peak_diff"] = {"median": round(float(np.median(pk)), 2), "max": round(float(pk.max()), 2),
                               "n_over_3": int((pk > 3).sum()), "n_over_6": int((pk > 6).sum())}
    res["worst_switches"] = sorted(jumps, key=lambda j: -j["peak_diff"])[:5]
    # outliers away from switches (pops): > 4 grey levels and > 5x the rolling median
    sws = set(k for i in sw for k in range(i - 1, i + 4))
    pops = []
    for i in range(len(d)):
        if d[i] < 0 or i in sws or burst[i]:
            continue
        w = d[max(0, i - 24):i + 24]; w = w[w >= 0]
        if d[i] > 4 and d[i] > 5 * max(np.median(w), 0.2):
            pops.append(round((t[i] - J["t0"]) / 1000, 2))
    res["pops_off_switch"] = len(pops); res["pops_t"] = pops[:12]
    # the same with the starved frames left out (a rAF gap > 60 ms: the video ran on while nothing was sampled) and split
    # by where on the face the change was (eyes band / mouth band / rest = head motion)
    bands = [r[9] if len(r) > 9 else None for r in f]
    cp, where = [], {"eyes": 0, "mouth": 0, "head": 0}
    for i in range(len(d)):
        if d[i] < 0 or i in sws or burst[i] or dt[i] > 60 or bands[i] is None:
            continue
        w = d[max(0, i - 24):i + 24]; w = w[w >= 0]
        if d[i] > 4 and d[i] > 5 * max(np.median(w), 0.2):
            cp.append(round((t[i] - J["t0"]) / 1000, 2)); where[["eyes", "mouth", "head"][int(np.argmax(bands[i]))]] += 1
    res["pops_clean"] = {"n": len(cp), "per_min_speaking_or_not": round(len(cp) / max(0.1, (t[-1] - t[0]) / 60000), 2), "where": where, "t": cp[:10]}
    clean_sw = [j for j, i in zip(jumps, sw) if dt[i] <= 60 and dt[min(i + 1, len(dt) - 1)] <= 60]
    pk2 = np.array([j["peak_diff"] for j in clean_sw]) if clean_sw else np.zeros(1)
    res["switch_clean"] = {"n": len(clean_sw), "median": round(float(np.median(pk2)), 2), "max": round(float(pk2.max()), 2),
                           "n_over_3": int((pk2 > 3).sum()), "worst": sorted(clean_sw, key=lambda j: -j["peak_diff"])[:3]}
    res["raf_gaps_over_250ms"] = int((dt > 250).sum())
    # video frame skips: the presented frame index jumped > 2 within one normal rAF (decoder starving)
    fi = np.array([r[4] for r in f]); same = np.array([name[i] == name[i - 1] for i in range(1, len(name))])
    jump = (np.diff(fi) > 2) & same & (dt[1:] <= 40)
    res["video_frame_skips"] = int(jump.sum())
    # freezes while speaking: no visible change (face crop incl. lips) for > 150 ms
    fr = [(a, b) for a, b in runs(list((d < 0.02) & (d >= 0) & spk & ~burst)) if t[min(b, len(t) - 1)] - t[a] > 150]
    res["freezes_speaking"] = {"n": len(fr), "longest_ms": round(max([t[min(b, len(t) - 1)] - t[a] for a, b in fr], default=0))}
    res["median_visible_change"] = round(float(med), 2)
    # lips: per-rAF step of the opening while speaking
    ol = o[spk & ~burst]; do = np.abs(np.diff(ol)); do = do[~np.isnan(do)]
    if len(do):
        res["lip_step"] = {"p95": round(float(np.percentile(do, 95)), 3), "max": round(float(do.max()), 3),
                           "big_steps_per_s(>0.25)": round(float((do > 0.25).sum()) / max(1, res["speaking_s"]), 2)}
    # eyes: blink events
    ev = [(e[0], e[2]) for e in J["eyes"] if len(e) > 2 and e[1] in ("ev", "free")]
    spk_t = lambda tt: bool(spk[min(len(spk) - 1, max(0, int(np.searchsorted(t, tt))))])   # noqa: E731
    ts_s = [a for a, _ in ev if spk_t(a)]; ts_q = [a for a, _ in ev if not spk_t(a)]
    gaps = np.diff(sorted(a for a, _ in ev)) / 1000 if len(ev) > 1 else np.array([0])
    res["blinks"] = {"n": len(ev), "while_speaking": len(ts_s), "while_quiet": len(ts_q),
                     "per_min_speaking": round(len(ts_s) / max(0.1, res["speaking_s"] / 60), 1),
                     "gap_s_median": round(float(np.median(gaps)), 2), "gap_s_max": round(float(gaps.max()), 2),
                     "kinds": {k: sum(1 for _, x in ev if x == k) for k in set(x for _, x in ev)}}
    # takes while speaking
    seq = []
    for i in range(len(name)):
        if spk[i] and name[i] and (not seq or seq[-1] != name[i]):
            seq.append(name[i])
    res["takes_speaking"] = {"n": len(seq), "distinct": len(set(seq)), "seq": seq[:40],
                             "immediate_repeat": sum(1 for a, b in zip(seq, seq[1:]) if a == b)}
    # speech start / end: how long she talks on a non-talk take, and how long a talk take runs on after she stopped
    talk = np.array([bool(n) and (n.startswith("talk") or n.split("_")[0] in ("price", "book", "explain", "sorry", "obj", "ins", "urg", "loc", "trust", "thanks", "check")) for n in name])
    st_lat, end_lat = [], []
    for i in range(1, len(spk)):
        if spk[i] and not spk[i - 1]:
            j = i
            while j < len(spk) and not talk[j]:
                j += 1
            st_lat.append(round((t[min(j, len(t) - 1)] - t[i]) / 1000, 2))
        if not spk[i] and spk[i - 1]:
            j = i
            while j < len(spk) and talk[j] and not spk[j]:
                j += 1
            end_lat.append(round((t[min(j, len(t) - 1)] - t[i]) / 1000, 2))
    res["speech_start_on_nontalk_take_s"] = st_lat
    res["talk_take_after_speech_end_s"] = end_lat
    m3 = J["m3log"]
    res["hurry"] = [e[2:] for e in m3 if len(e) > 2 and e[1] == "hurry"]
    inc = [e[1] for e in m3 if len(e) > 2 and e[2] in ("cut", "end")]   # incoming takes in order (repeats included)
    res["takes_all"] = {"n": len(inc), "distinct": len(set(inc)), "immediate_repeat": sum(1 for a, b in zip(inc, inc[1:]) if a == b),
                        "seq": inc[:60]}
    res["m3log"] = {k: sum(1 for e in m3 if len(e) > 2 and e[2] == k) for k in ("cut", "end", "hold", "stall", "resume")}
    res["m3log_events"] = {k: sum(1 for e in m3 if len(e) > 1 and e[1] == k) for k in ("cut-defer", "reseek")}
    return res


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(json.dumps(analyze(p), indent=1))
