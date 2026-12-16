"""The language of a whole voice talk: kept from turn to turn, changed only when the customer really changes it.

2026-12-16 owner: "Neha sometimes automatically switches to English". Every turn was judged alone, on captions that are often
wrong: the spoken "Service cost kitni hogi?" came back from the transcriber as "Service cost, get MiHoBi." = English, and the
model's own English wording of a question was judged before the customer's words. Now all the customer's turns are replayed:
  * an explicit request ("in English please", "Hindi mein boliye") changes it at once and holds;
  * Hinglish -> English needs two clear English sentences in a row; one English word, a car name or a number never does it;
  * English -> Hinglish: one clear Hindi sentence (the transcriber does not invent Hindi), three after an explicit request.
"""
from __future__ import annotations

import re

from llm.language import _DEVANAGARI, _WORD, ENGLISH, HINDI

_EN = r"english|inglish|angre[zj]i|अंग्रे[ज़ज]ी|इंग्लिश"
_HI = r"hindi|हिंदी|हिन्दी"
_IN = r"(?:mein|me|main|mai|में)"


def _ask(names: str) -> re.Pattern:
    return re.compile(rf"\b(?:in|into|speak|talk|use|switch\s+to|only)\s+(?:simple\s+|proper\s+)?(?:{names})\b|(?:{names})\s+{_IN}(?:\s|$|[^\w])|(?:{names})\s*(?:please|only|plz)\b|\b(?:please|only)\s+(?:{names})\b", re.I)


ASK_EN, ASK_HI, ASK_HG = _ask(_EN), _ask(_HI), _ask("hinglish|हिंग्लिश")
NOT_EN = re.compile(rf"(?:don'?t|do\s+not|not?|stop)\s+(?:\w+\s+)?(?:in\s+)?(?:{_EN})|(?:{_EN})(?:\s+{_IN})?\s+(?:mat|nahi+n?|na|kyu+n?|kyo+n?|samajh|मत|नहीं|क्यों)", re.I)


def wish(text: str) -> str | None:
    """The language asked for in so many words, else None."""
    t = text or ""
    if NOT_EN.search(t):
        return "hindi"
    if ASK_HG.search(t):
        return "hinglish"
    return "english" if ASK_EN.search(t) else "hindi" if ASK_HI.search(t) else None


def _weigh(text: str) -> tuple[str, bool] | None:
    """(language, clear?) of one caption, None when it says nothing about the language."""
    words = [w.lower() for w in _WORD.findall(text or "")]
    deva = len(_DEVANAGARI.findall(text or ""))
    h, e = sum(w in HINDI for w in words), sum(w in ENGLISH for w in words)
    if deva >= 4 or (h and not (h == 1 and e >= 4)):
        return "hinglish", deva >= 4 or h >= 2
    if e and len(words) >= 3:
        return "english", e >= 2 and len(words) >= 4
    return None


def language(turns: list[str], start: str = "hinglish") -> str:
    """'english' | 'hinglish' | 'hindi' after all the customer's turns so far, oldest first."""
    cur, held, run, first = start, False, 0, True
    for t in turns:
        w = wish(t)
        if w:
            cur, held, run, first = w, True, 0, False
            continue
        g = _weigh(t)
        if not g:
            continue
        lang, clear = g
        if (lang == "english") == (cur == "english"):
            run, first = 0, False
            continue
        run += 1 if clear or first else 0
        need = 3 if held else 1 if lang == "hinglish" or first else 2
        if clear and run >= need or first and run >= 2:
            cur, held, run, first = lang, False, 0, False
    return cur


RULE = {
    "english": "The customer's language in this call is ENGLISH. Keep speaking Indian English, no Hindi sentence, until they ask for another language or clearly change it themselves.",
    "hinglish": "The customer's language in this call is HINDI / HINGLISH. Keep speaking natural everyday Hinglish (aap, gaadi, kitna, English car words as people say them). Never an English sentence, "
                "also when a tool result, a page or a caption is in English: say its meaning in Hinglish. English words, car names and numbers from the customer change nothing.",
    "hindi": "The customer asked for HINDI. Keep speaking simple everyday Hindi, not textbook Hindi; common car words (service, engine, showroom) stay. Never an English sentence, also when a tool result is in English: say its meaning in Hindi.",
}
