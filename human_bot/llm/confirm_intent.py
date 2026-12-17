"""What the customer means in answer to her read-back ("Kya ye details sahi hain?" / "Main yeh request bhej doon?"), owner 2026-12-17.

The fixed word lists (crm/service_request.YES_RE, llm/popup.YES_RE) catch the usual "haan" / "sahi hai" / "bhej do" at once. A reply they
cannot place ("shi h", "send kro do", "yes correct", "pickup drop milega?") is asked of the chat model in one short call: yes / no / change /
question / other. The backend still decides (popup.confirmed): the model only reads the meaning, it never files anything itself.
Any failure (no key, slow line) = "" and the word lists decide, as before."""
from __future__ import annotations

import json
import re
import threading
import time

_CACHE: dict = {}
_LK = threading.Lock()
LABELS = ("yes", "no", "change", "question", "other")
TIMEOUT_S = 2.5

PROMPT = ("You classify a car dealership customer's reply to the assistant's read-back of a booking request. The customer may write Hindi, "
          "Hinglish (Roman Hindi with typos and short forms like 'shi h' = 'sahi hai', 'kro' = 'karo', 'h' = 'hai') or English.\n"
          "Labels:\n"
          "yes = they confirm the details and/or ask to send/submit/book it (e.g. haa, shi h, yes correct, send kro do, bhej do, go ahead).\n"
          "no = they say it is wrong or they do not want it sent, without giving the new value.\n"
          "change = they give or ask to change a detail (another date, centre, number, name, car).\n"
          "question = they ask something else (price, pickup and drop, timing, documents...) and do not confirm.\n"
          "other = anything else.\n"
          "A yes together with a new detail is change. A yes together with a question is question.\n"
          'Answer only JSON: {"label": "..."}')


# the short forms people type ("shi h", "kro do", "snd"): read as the full words before the word lists look at it
_SHORT = ((r"\bshi\b", "sahi"), (r"\bsai\b", "sahi"), (r"\bh\b", "hai"), (r"\bhe\b", "hai"), (r"\bkro\b", "karo"), (r"\bkr\b", "kar"),
          (r"\bkrdo\b", "kar do"), (r"\bsnd\b", "send"), (r"\bthik\b", "theek"), (r"\bok+\b", "ok"), (r"\bha+\b", "haan"), (r"\bhn\b", "haan"),
          (r"\bbhjo\b", "bhejo"), (r"\bbhj\b", "bhej"), (r"\bplz\b", "please"), (r"\bcrct\b", "correct"))


def expand(text: str) -> str:
    t = " " + (text or "").lower() + " "
    for a, b in _SHORT:
        t = re.sub(a, b, t)
    return re.sub(r"\s+", " ", t).strip()


def _key(asked: str, reply: str) -> str:
    return re.sub(r"\s+", " ", f"{asked[-300:]}||{reply}".lower()).strip()


def classify(asked: str, reply: str) -> str:
    """'yes' | 'no' | 'change' | 'question' | 'other', or '' when the model could not be asked."""
    reply = (reply or "").strip()
    if not reply or len(reply) > 300:
        return ""
    k = _key(asked or "", reply)
    with _LK:
        if k in _CACHE:
            return _CACHE[k]
    try:
        from llm import client  # noqa: PLC0415
        if not client.OPENAI_KEY or not client.OPENAI_BASE.startswith("https://api.openai.com"):
            return ""
        t0 = time.perf_counter()
        body = {"model": "gpt-4o-mini", "temperature": 0, "max_tokens": 12, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": PROMPT},
                             {"role": "user", "content": f"Assistant said: {asked[-500:]}\nCustomer replied: {reply}"}]}
        with client._post(client.OPENAI_BASE + "/chat/completions", body, client.OPENAI_KEY, TIMEOUT_S) as r:
            out = json.loads(r.read().decode())
        lab = str(json.loads(out["choices"][0]["message"]["content"]).get("label", "")).strip().lower()
        lab = lab if lab in LABELS else ""
        print(f"[confirm] {lab or '?'} {int((time.perf_counter() - t0) * 1000)} ms", flush=True)
    except Exception as ex:  # noqa: BLE001
        print(f"[confirm] model not asked: {type(ex).__name__}", flush=True)
        return ""
    with _LK:
        if len(_CACHE) > 500:
            _CACHE.clear()
        _CACHE[k] = lab
    return lab
