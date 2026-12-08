"""Lip cues for a clip WITHOUT word timing (OpenAI speech), from the known text and the clip's loudness envelope.

The card decodes the clip it is about to play, computes its 10 ms RMS and sends it to /tts_cues (&env=, one character
per frame, see decode_env). Here the text is aligned to that envelope at the SYLLABLE level:

  1. text -> syllables: each word's phones (llm/visemes.phones: the same grapheme -> mouth-class rules the Edge path
     uses, Devanagari and Roman); every vowel is a nucleus, the consonants before it its onset, a word's last
     consonants the coda of its last syllable.
  2. envelope -> syllable nuclei: the peaks of the smoothed loudness (prominence over the dips on either side),
     plus the voiced stretches and the pauses between them.
  3. a monotonic dynamic-programming match of text syllables to peaks: cost = distance from the syllable's expected
     time (its share of the voiced time) + a penalty for a peak left unused (a consonant burst) or a syllable without
     its own peak (a reduced vowel), + pause rules (a word may not be split by a pause; a pause wants a word break,
     better one with punctuation).
  4. cues: each vowel spans the loud part around its peak (>= 45 % of the peak), its onset consonants the rise before
     it (a p/b/m closure sits in the dip right before the vowel, where the lips really shut), the coda the fall after;
     silence (envelope under the gate) is a rest X.

Measured on the live card (2026-12-02, 6 lines Hinglish / Devanagari / English, OpenAI marin): see the agent report.
No audio decoding happens on the server; the alignment is pure Python and takes ~5-20 ms for a sentence.
"""
from __future__ import annotations

import re

try:
    from llm import visemes
except ImportError:  # imported as a top-level module (tools run from human_bot/llm)
    import visemes  # type: ignore[no-redef]

HOP = 0.01
GATE = 0.08            # loudness (x the clip's p95) under which a frame is silent (same as the card's tlWordCues)
PAUSE_S = 0.12         # a silent stretch this long between voiced stretches is a pause (word break)
_ALPHA = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_VOWEL_MIN = 0.07     # s: a vowel shape is never shorter than this
_SCALE = 40.0          # env char value / _SCALE = loudness relative to p95 (0 .. 1.55)


def decode_env(s: str) -> list[float]:
    """The card's &env= string: one char of _ALPHA per 10 ms frame, value / 40 = RMS / clip p95."""
    out = []
    for ch in s:
        k = _ALPHA.find(ch)
        if k < 0:
            raise ValueError("bad env char")
        out.append(k / _SCALE)
    return out


def _smooth(x: list[float], r: int = 1) -> list[float]:
    n = len(x)
    return [sum(x[max(0, k - r):min(n, k + r + 1)]) / (min(n, k + r + 1) - max(0, k - r)) for k in range(n)]


def _segments(e: list[float]) -> list[list[int]]:
    """voiced stretches [a, b) in frames; gaps shorter than PAUSE_S are inside speech"""
    segs: list[list[int]] = []
    k, n = 0, len(e)
    while k < n:
        if e[k] <= GATE:
            k += 1
            continue
        j = k
        while j < n and e[j] > GATE:
            j += 1
        if segs and k - segs[-1][1] < round(PAUSE_S / HOP):
            segs[-1][1] = j
        else:
            segs.append([k, j])
        k = j
    return [s for s in segs if s[1] - s[0] >= 4]


def _peaks(e: list[float], segs: list[list[int]]) -> list[tuple[int, float]]:
    """(frame, prominence) of each loudness peak inside the voiced stretches, >= 70 ms apart"""
    out: list[tuple[int, float]] = []
    for a, b in segs:
        cand = [k for k in range(a, b) if e[k] > GATE * 1.5 and (k == a or e[k] >= e[k - 1]) and (k == b - 1 or e[k] > e[k + 1])]
        for k in cand:
            lo_l = min(e[max(a, k - 25):k + 1])
            lo_r = min(e[k:min(b, k + 26)])
            prom = e[k] - max(lo_l, lo_r)
            if prom < 0.06 and not (k == cand[0] or k == cand[-1]):
                continue
            if out and k - out[-1][0] < 7 and out[-1][0] >= a:
                if e[k] > e[out[-1][0]]:
                    out[-1] = (k, max(prom, out[-1][1]))
                continue
            out.append((k, max(prom, 0.02)))
    return out


def _syllables(tokens: list[str]) -> list[dict]:
    """[{w: word index, onset: [(cls, wt)], v: (cls, wt), coda: [...], punct: bool (word ends with , . ? !)}]"""
    out: list[dict] = []
    for wi, tok in enumerate(tokens):
        ph = visemes.phones(tok)
        syl: list[dict] = []
        onset: list = []
        for cls, wt in ph:
            if wt >= 0.8:
                syl.append({"w": wi, "onset": onset, "v": (cls, wt), "coda": []})
                onset = []
            else:
                onset.append((cls, wt))
        if not syl:                                   # no vowel letter ("hmm", "Mr"): one syllable on its consonants
            syl.append({"w": wi, "onset": onset[:-1], "v": onset[-1] if onset else ("C", 1.0), "coda": []})
        elif onset:
            syl[-1]["coda"] = onset
        syl[-1]["punct"] = bool(re.search(r"[,.;:!?।]$", tok))
        out.extend(syl)
    for s in out:
        s.setdefault("punct", False)
        s["wt"] = s["v"][1] + 0.5 * sum(w for _, w in s["onset"] + s["coda"])
    return out


def _expected(syl: list[dict], segs: list[list[int]]) -> list[float]:
    """each syllable's nucleus time if the voiced time were shared out by syllable weight (frames)"""
    V = sum(b - a for a, b in segs)
    W = sum(s["wt"] for s in syl) or 1.0
    out, acc = [], 0.0
    for s in syl:
        mid = (acc + s["wt"] / 2) / W * V
        acc += s["wt"]
        v = mid
        for a, b in segs:
            if v <= b - a:
                out.append(a + v)
                break
            v -= b - a
        else:
            out.append(float(segs[-1][1]))
    return out


def _align(syl: list[dict], peaks: list[tuple[int, float]], exp: list[float], gaps: list[tuple[int, int]]) -> list[int | None]:
    """syllable i -> index of its peak (or None), monotonic, minimum total cost"""
    n, m = len(syl), len(peaks)
    INF = 1e18
    SIG = 30.0                         # frames: how far a syllable may sit from its expected time at unit cost
    SKIP_SYL = 0.9                     # a syllable with no peak of its own
    def skip_peak(j: int) -> float:    # a peak no syllable takes (burst / breath): cheap when it is weak
        return 0.25 + 2.0 * min(1.0, peaks[j][1])
    seg_of = [sum(1 for g0, _g1 in gaps if g0 <= f) for f, _p in peaks]   # voiced stretch of each peak

    def gap_between(j1: int, j2: int) -> bool:
        return seg_of[j1] != seg_of[j2]
    # dp[i][j]: syllables 0..i done, syllable i on peak j
    dp = [[INF] * m for _ in range(n)]
    bk: list[list[tuple[int, int] | None]] = [[None] * m for _ in range(n)]
    pre_skip = [0.0] * (m + 1)
    for j in range(m):
        pre_skip[j + 1] = pre_skip[j] + skip_peak(j)
    MAXSK_S, MAXSK_P = 3, 6
    punct_cum = [0] * (n + 1)          # punctuation among syllables pi..i-1 = punct_cum[i] - punct_cum[pi]
    for q in range(n):
        punct_cum[q + 1] = punct_cum[q] + int(syl[q]["punct"])
    for i in range(n):
        for j in range(m):
            here = abs(peaks[j][0] - exp[i]) / SIG
            best, arg = INF, None
            if i < MAXSK_S:                                   # first matched syllable (earlier ones unmatched)
                c = i * SKIP_SYL + pre_skip[j]
                if c < best:
                    best, arg = c, None
            for k in range(1, MAXSK_S + 1):                   # previous matched syllable i-k (k-1 skipped)
                pi = i - k
                if pi < 0:
                    break
                for pj in range(max(0, j - MAXSK_P), j):
                    if dp[pi][pj] >= INF:
                        continue
                    c = dp[pi][pj] + (k - 1) * SKIP_SYL + (pre_skip[j] - pre_skip[pj + 1])
                    if gap_between(pj, j):
                        if syl[i]["w"] == syl[pi]["w"]:
                            c += 4.0                          # a pause never splits a word
                        elif not syl[i - 1]["punct"]:
                            c += 0.4
                    elif gaps and punct_cum[i] - punct_cum[pi] > 0:
                        c += 0.3                              # punctuation, but the voice ran on
                    if c < best:
                        best, arg = c, (pi, pj)
            if best < INF:
                dp[i][j] = best + here
                bk[i][j] = arg
    # end: last matched syllable i (the rest skipped), remaining peaks skipped
    best, end = INF, None
    for i in range(max(0, n - MAXSK_S), n):
        for j in range(m):
            if dp[i][j] < INF:
                c = dp[i][j] + (n - 1 - i) * SKIP_SYL + (pre_skip[m] - pre_skip[j + 1])
                if c < best:
                    best, end = c, (i, j)
    match: list[int | None] = [None] * n
    cur = end
    while cur is not None:
        i, j = cur
        match[i] = j
        cur = bk[i][j]
    return match


def word_times(tokens: list[str], env: list[float]) -> list[tuple[float, float, str]]:
    """[(start_s, dur_s, token)] per token, from the syllable alignment (for callers that want word timing)"""
    c = _syllable_spans(tokens, env)
    if not c:
        return []
    out = []
    for wi, tok in enumerate(tokens):
        sp = [s for s in c if s["w"] == wi]
        a, b = sp[0]["a"], sp[-1]["b"]
        out.append((round(a, 3), round(max(0.04, b - a), 3), tok))
    return out


def _syllable_spans(tokens: list[str], env: list[float]) -> list[dict]:
    if not tokens or len(env) < 10:
        return []
    e = _smooth([max(0.0, float(x)) for x in env], 1)
    segs = _segments(e)
    if not segs:
        return []
    syl = _syllables(tokens)
    peaks = _peaks(e, segs)
    gaps = [(segs[q][1], segs[q + 1][0]) for q in range(len(segs) - 1)]
    exp = _expected(syl, segs)
    match = _align(syl, peaks, exp, gaps) if peaks else [None] * len(syl)
    # nucleus frame per syllable: its peak, else interpolated by weight between the matched neighbours
    t: list[float | None] = [float(peaks[j][0]) if j is not None else None for j in match]
    known = [i for i, x in enumerate(t) if x is not None]
    for i in range(len(t)):
        if t[i] is not None:
            continue
        l = max((k for k in known if k < i), default=None)
        r = min((k for k in known if k > i), default=None)
        if l is not None and r is not None:
            wl = sum(syl[q]["wt"] for q in range(l, i)) + syl[i]["wt"] / 2
            wt = sum(syl[q]["wt"] for q in range(l, r))
            t[i] = t[l] + (t[r] - t[l]) * wl / max(1e-6, wt)
        else:
            t[i] = exp[i]
    for i in range(1, len(t)):                     # strictly increasing, >= 40 ms apart
        t[i] = max(t[i], t[i - 1] + 4)
    # span boundaries between neighbouring nuclei: the quietest frame between them; silence splits as a gap
    def voiced_at(k: int) -> bool:
        return 0 <= k < len(e) and e[k] > GATE
    spans = []
    for i, s in enumerate(syl):
        p = int(round(t[i]))
        if i == 0:
            seg = next((sg for sg in segs if sg[0] <= p < sg[1]), None) or min(segs, key=lambda sg: abs(sg[0] - p))
            a = min(seg[0], p)
        else:
            a = spans[-1]["_b"]
        if i == len(syl) - 1:
            seg = next((sg for sg in segs if sg[0] <= p < sg[1]), None) or min(segs, key=lambda sg: abs(sg[1] - p))
            b = max(seg[1], p + 2)
        else:
            q = int(round(t[i + 1]))
            lo, hi = p + 1, max(p + 2, q)
            k = min(range(lo, hi), key=lambda k: e[k] if 0 <= k < len(e) else 0.0)
            b = k
        spans.append({"_a": a, "_b": b, "p": p})
    out = []
    for i, (s, sp) in enumerate(zip(syl, spans)):
        a, b, p = sp["_a"], sp["_b"], sp["p"]
        # inside the span: voiced part only (a pause at either end stays silent)
        while a < p and not voiced_at(a):
            a += 1
        while b > p + 1 and not voiced_at(b - 1):
            b -= 1
        out.append({**s, "a": a * HOP, "b": b * HOP, "p": p * HOP, "_a": a, "_b": b, "_p": p})
    return out


def cues(text: str, env: list[float], tail: float = 0.3) -> list[dict]:
    """Viseme cues [{"s","e","v"}] in clip time (same letters as llm/visemes.cues) for `text` spoken in a clip whose
    10 ms loudness (x p95) is `env`. [] when the envelope has no speech."""
    tokens = text.split()
    spans = _syllable_spans(tokens, env)
    if not spans:
        return []
    e = _smooth([max(0.0, float(x)) for x in env], 1)
    out: list[dict] = []
    t_prev = 0.0
    for s in spans:
        a, b, pk = s["_a"], s["_b"], s["_p"]
        thr = 0.45 * e[min(pk, len(e) - 1)]
        v0 = pk
        while v0 > a and e[v0 - 1] >= thr:
            v0 -= 1
        v1 = pk + 1
        while v1 < b and e[v1] >= thr:
            v1 += 1
        A, B, V0, V1 = a * HOP, b * HOP, v0 * HOP, v1 * HOP
        # onset consonants: the rise before the vowel (>= 40 ms each when there is room; a closure >= 60 ms)
        P = pk * HOP
        need = sum(0.06 if visemes._protected(c) else 0.04 for c, _ in s["onset"])
        if s["onset"] and V0 - A < need:                  # room for the consonants, at most 60 % of the rise
            V0 = max(V0, A + min(need, 0.6 * max(0.0, P - A)))
        need_c = sum(0.04 for _ in s["coda"])
        if s["coda"] and B - V1 < need_c:
            V1 = min(V1, B - min(need_c, 0.6 * max(0.0, B - P)))
        if V1 - V0 < _VOWEL_MIN:                          # the vowel stays visible (else the merge folds it away)
            V0 = max(A, min(V0, P - _VOWEL_MIN / 2))
            V1 = min(B, max(V1, V0 + _VOWEL_MIN))
        if A - t_prev > PAUSE_S:
            out.append({"s": round(t_prev, 3), "e": round(A, 3), "v": "X"})
        segs = []
        if s["onset"]:
            tw = sum(w for _, w in s["onset"])
            t = A
            for c, w in s["onset"]:
                d = (V0 - A) * w / tw
                segs.append((c, t, t + d)); t += d
        segs.append((s["v"][0], V0 if s["onset"] else A, V1 if s["coda"] else B))
        if s["coda"]:
            tw = sum(w for _, w in s["coda"])
            t = V1
            for c, w in s["coda"]:
                d = (B - V1) * w / tw
                segs.append((c, t, t + d)); t += d
        for c, s0, e0 in segs:
            if e0 > s0:
                out.append({"s": round(s0, 3), "e": round(e0, 3), "v": c})
        t_prev = B
    out.append({"s": round(t_prev, 3), "e": round(t_prev + tail, 3), "v": "X"})
    # same coarticulation rule as llm/visemes.cues: short unprotected shapes fold into a neighbour, repeats merge
    merged: list[dict] = []
    for c in out:
        short = (c["e"] - c["s"]) < visemes._MIN_SHAPE and not visemes._protected(c["v"])
        if merged and (merged[-1]["v"] == c["v"] or short):
            merged[-1]["e"] = c["e"]
        elif merged and (merged[-1]["e"] - merged[-1]["s"]) < visemes._MIN_SHAPE and not visemes._protected(merged[-1]["v"]) and merged[-1]["v"] != "X":
            merged[-1].update(v=c["v"], e=c["e"])
        else:
            merged.append(dict(c))
    return merged
