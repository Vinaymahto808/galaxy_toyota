"""Retrieval client for the kb/ service (website knowledge base).

Stdlib only, fail-soft: if the service is down or slow the call returns [] and the agent
answers from the persona rules with the strict "cannot verify" line instead of inventing.

    KB_URL=http://127.0.0.1:4100   (default)
    KB_TIMEOUT_S=2.5
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

KB_URL = os.environ.get("KB_URL", "http://127.0.0.1:4100").rstrip("/")
KB_TIMEOUT_S = float(os.environ.get("KB_TIMEOUT_S", "2.5"))
_STATUS: dict[str, object] = {"last_ok": None, "last_error": None, "fails": 0}
# A stuck kb (2026-11-30: searches took 20-100 s on a saturated box) cost every model turn the full 2.5 s before the
# model even started. After KB_TRIP_AFTER failures in a row the next lookups wait only KB_DEGRADED_TIMEOUT_S (a
# cached or healthy kb answers well inside it); the first success restores the normal timeout.
KB_TRIP_AFTER = int(os.environ.get("KB_TRIP_AFTER", "2"))
KB_DEGRADED_TIMEOUT_S = float(os.environ.get("KB_DEGRADED_TIMEOUT_S", "0.8"))


KB_SLOW_LOG_MS = int(os.environ.get("KB_SLOW_LOG_MS", "250"))
KB_PROBE_EVERY_S = 30.0    # while degraded, one lookup this often still gets the full timeout (a slow-but-alive kb recovers)


def current_timeout() -> float:
    if int(_STATUS.get("fails") or 0) < KB_TRIP_AFTER:
        return KB_TIMEOUT_S
    now = time.monotonic()
    if now - float(_STATUS.get("probe_at") or 0.0) >= KB_PROBE_EVERY_S:
        _STATUS["probe_at"] = now
        return KB_TIMEOUT_S
    return min(KB_TIMEOUT_S, KB_DEGRADED_TIMEOUT_S)


def retrieve(website_id: str, query: str, k: int = 5, min_score: float | None = None,
             page_type: str | None = None, department: str | None = None) -> list[dict]:
    """Return [{score,url,title,page_type,heading,text}] or [] on any failure."""
    if not website_id or not query.strip():
        return []
    params = {"website": website_id, "q": query.strip()[:1000], "k": str(k)}
    if min_score is not None:
        params["min_score"] = str(min_score)
    if page_type:
        params["page_type"] = page_type
    if department:
        params["department"] = department
    url = f"{KB_URL}/api/knowledge/search?{urllib.parse.urlencode(params)}"
    t0 = time.perf_counter()
    try:
        # the kb key goes with every search: a kb with a public URL can require it (KB_SEARCH_REQUIRES_KEY=1)
        key = os.getenv("KB_ADMIN_KEY", "")
        req = urllib.request.Request(url, headers={"x-api-key": key} if key else {})
        with urllib.request.urlopen(req, timeout=current_timeout()) as r:
            data = json.loads(r.read().decode("utf-8"))
        _STATUS["last_ok"] = time.time()
        _STATUS["last_error"] = None
        _STATUS["fails"] = 0
        ms = int((time.perf_counter() - t0) * 1000)
        _STATUS["last_ms"], _STATUS["last_server_ms"] = ms, data.get("latency_ms")
        if ms >= KB_SLOW_LOG_MS:    # where a slow lookup spent its time: the kb itself (server ms) or the way to it
            sys.stderr.write(f"[kb] slow lookup {ms} ms (kb server {data.get('latency_ms')} ms, "
                             f"{data.get('mode')}, cached={bool(data.get('cached'))})\n")
        return data.get("results") or []
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as ex:
        _STATUS["last_error"] = f"{type(ex).__name__}: {ex}"[:200]
        _STATUS["fails"] = int(_STATUS.get("fails") or 0) + 1
        sys.stderr.write(f"[kb] retrieval failed in {int((time.perf_counter()-t0)*1000)} ms: {_STATUS['last_error']}\n")
        return []


def knowledge_block(hits: list[dict], website_name: str, max_chars: int = 3500) -> str:
    """System-prompt block: verified website facts + the strict-KB rule. Empty hits still
    return the rule so the model knows there is nothing verified for this turn."""
    lines = [
        "## Verified website information (retrieved for this turn)",
        f"These passages come from {website_name}'s own website. For services, prices, locations, "
        "timings, offers and contact details, answer ONLY from them. Say which page it is from when "
        "the customer asks for detail.",
        "If the answer is not in these passages, say in the customer's language that you cannot verify "
        "it right now, and offer to connect them to the team or take a call-back — never guess, never "
        "invent a price, discount, EMI or availability.",
        "Every number you say (price, months of warranty, days, timings) must be in a passage. Keep its range and "
        "who it applies to: if parts and labour differ (e.g. parts 6-12 months, labour 3 months), say both, never "
        "one bigger promise.",
    ]
    used = 0
    for i, h in enumerate(hits, 1):
        text = " ".join((h.get("text") or "").split())
        tag = (" (customer-call notes: what our team actually told callers; 'Call note' is the raw note)"
               if (h.get("page_type") or "") == "qa" else "")
        entry = f"[{i}] {h.get('title') or ''} — {h.get('url') or ''}{tag}\n{text}"
        if used + len(entry) > max_chars:
            entry = entry[: max(0, max_chars - used)]
        if not entry.strip():
            break
        lines.append(entry)
        used += len(entry)
        if used >= max_chars:
            break
    if not hits:
        if _STATUS.get("last_error"):
            lines.append("(nothing could be retrieved this turn: treat every price, timing, location and offer as "
                         "unverified. Say in the customer's language that you will confirm that detail with the team; "
                         "never mention a knowledge base, a system or being unavailable)")
        else:
            lines.append("(nothing relevant was found on the website for this question)")
    return "\n".join(lines)


def status() -> dict:
    return {"url": KB_URL, **_STATUS}
