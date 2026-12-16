"""Layout-aware page text for digital PDFs.

* Spans are grouped into visual lines, so a table row (SN | phrase | word | Hindi | #R)
  stays on one line and cells are separated by " | ".
* Pages laid out as 2-3 independent text columns (synonym lists, MCQ practice sets) are
  read column by column instead of straight across.
"""
import itertools
import re

import pymupdf

_NUMBERED = re.compile(r"^\(?(\d{1,4}|[a-dA-D])[.)*]?(\s|$)")


def _spans(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            # Skip rotated text (diagonal "Blackbook" watermark): its tall box would pull
            # a dozen table rows into one visual line.
            if abs(line["dir"][1]) > 0.05:
                continue
            for s in line["spans"]:
                if s["text"].strip() and s.get("alpha", 255) > 60:
                    out.append(s)
    return out


def _two_column_blocks(page):
    """Two-column check from text blocks: wide-ish blocks sit wholly left or right of the
    middle and almost none straddle it."""
    W = page.rect.width
    mid = W / 2
    left = right = straddle = 0
    for x0, y0, x1, y1, txt, *_ in page.get_text("blocks"):
        n = len(txt.strip())
        if not n or (x1 - x0) < 0.25 * W:
            continue
        if x0 < mid - 15 and x1 > mid + 15:
            straddle += n
        elif x0 >= mid - 15:
            right += n
        else:
            left += n
    total = left + right + straddle
    return total > 0 and right > 0.25 * total and left > 0.25 * total and straddle < 0.12 * total


def _columns(page, spans):
    """Return x-boundaries if the page body is 2-3 independent text columns, else None.

    Tables are not split: every column must be of similar width and contain its own
    numbered items at its left edge (a table's "Hindi | #R" side has none)."""
    W, H = page.rect.width, page.rect.height
    body = [s for s in spans if (s["bbox"][2] - s["bbox"][0]) < 0.45 * W
            and 0.06 * H < s["bbox"][1] < 0.95 * H]
    if _two_column_blocks(page):
        return [-1, W / 2 - 15, W + 1]
    if len(body) < 20:
        return None
    # Occupancy from tight word boxes (span boxes include trailing spaces that hide gutters).
    words = [w for w in page.get_text("words")
             if 0.06 * H < w[1] < 0.95 * H and (w[3] - w[1]) < 40]  # no watermark
    occ = [0] * (int(W) + 2)
    for w in words:
        for x in range(max(0, int(w[0])), min(int(W) + 1, int(w[2]))):
            occ[x] += 1
    n_lines = len({round(w[1]) for w in words}) or 1
    allowed = max(2, int(0.08 * n_lines))  # a few centred titles may cross the gutter
    gaps, run = [], None
    for x in range(int(0.15 * W), int(0.85 * W)):
        if occ[x] <= allowed:
            run = x if run is None else run
        elif run is not None:
            if x - run >= 3:
                gaps.append(((run + x) / 2, x - run))  # (centre, width)
            run = None
    if not gaps:
        return None
    left_edge = min(s["bbox"][0] for s in body)
    right_edge = max(s["bbox"][2] for s in body)
    span_w = right_edge - left_edge
    # Among layouts that pass, prefer the one whose gutters are widest: the space between
    # "122." and "Disorderly" is a gap too, but a narrow one.
    best = None
    for k in (2, 1):  # k gutters -> k + 1 columns
        for combo in itertools.combinations(gaps, k):
            bounds = [left_edge, *(g for g, _ in combo), right_edge]
            widths = [b - a for a, b in zip(bounds, bounds[1:])]
            if min(widths) < 0.22 * span_w or max(widths) / min(widths) > 1.8:
                continue
            ok = True
            for a, b in zip(bounds, bounds[1:]):
                starts = [s for s in body if a - 1 <= s["bbox"][0] < min(b, a + 25)
                          and _NUMBERED.match(s["text"].strip())]
                if len(starts) < 2:
                    ok = False
                    break
            score = min(w for _, w in combo)
            if ok and (best is None or score > best[0]):
                best = (score, [-1, *(g for g, _ in combo), W + 1])
    if best:
        return best[1]
    return None


def _lines(spans, span_text):
    """Group spans into visual lines by vertical overlap, then order left to right."""
    spans = sorted(spans, key=lambda s: ((s["bbox"][1] + s["bbox"][3]) / 2, s["bbox"][0]))
    lines = []
    for s in spans:
        y0, y1 = s["bbox"][1], s["bbox"][3]
        cy = (y0 + y1) / 2
        if lines and lines[-1]["y0"] - 1 <= cy <= lines[-1]["y1"] + 1:
            ln = lines[-1]
            ln["spans"].append(s)
            ln["y0"], ln["y1"] = min(ln["y0"], y0), max(ln["y1"], y1)
        else:
            lines.append({"y0": y0, "y1": y1, "spans": [s]})
    out, prev_y1 = [], None
    for ln in lines:
        parts, last_x1 = [], None
        for s in sorted(ln["spans"], key=lambda s: s["bbox"][0]):
            t = span_text(s).strip()
            if not t:
                continue
            if last_x1 is not None:
                parts.append(" | " if s["bbox"][0] - last_x1 > 18 else " ")
            parts.append(t)
            last_x1 = s["bbox"][2]
        if not parts:
            continue
        if prev_y1 is not None and ln["y0"] - prev_y1 > 0.9 * (ln["y1"] - ln["y0"]):
            out.append("")
        out.append("".join(parts))
        prev_y1 = ln["y1"]
    return out


def page_text(page: pymupdf.Page, span_text=lambda s: s["text"]) -> str:
    spans = _spans(page)
    cols = _columns(page, spans)
    if not cols:
        return "\n".join(_lines(spans, span_text))
    inner = cols[1:-1]

    def crosses(s):
        x0, x1 = s["bbox"][0], s["bbox"][2]
        return any(x0 < g - 20 and x1 > g + 20 for g in inner)

    def x_of(s):
        # A bare item number ("122.") printed just left of a gutter belongs to the column
        # on the right of it.
        x0, x1 = s["bbox"][0], s["bbox"][2]
        if re.fullmatch(r"\d{1,4}[.)]?", s["text"].strip()):
            for g in inner:
                if 0 <= g - x1 < 25:
                    return g + 1
        return (x0 + x1) / 2

    wide = [s for s in spans if crosses(s)]
    out = _lines(wide, span_text)  # running header / titles first
    for a, b in zip(cols, cols[1:]):
        col = [s for s in spans if not crosses(s) and a <= x_of(s) < b]
        out += [""] + _lines(col, span_text)
    return "\n".join(out)
