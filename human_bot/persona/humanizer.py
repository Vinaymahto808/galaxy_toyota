"""Post-processing that turns an LLM reply into something a human would actually say.

Everything here is deterministic and cheap (no model call), so it runs in the 20 ms
between token stream end and TTS start. This is where most "robotic" tells die:
markdown, written numbers, 90-word monologues, stacked questions.

Conversation-state-aware gesture tracking (2026-12-14): tracks gesture usage per
conversation phase so the avatar's body doesn't repeat the same move in the same
phase (e.g., no "question" tilt_head 5 times in a row during a service call).
"""

from __future__ import annotations

import re
import random

_MARKUP = [
    (re.compile(r"```[\s\S]*?```"), ""),
    (re.compile(r"^\s*#{1,6}\s*", re.M), ""),
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"\*(.+?)\*"), r"\1"),
    (re.compile(r"^\s*[-*•]\s+", re.M), ""),
    (re.compile(r"^\s*\d+[.)]\s+", re.M), ""),
    (re.compile(r"\[(.*?)\]\((.*?)\)"), r"\1"),
    (re.compile(r"[`~>|]"), ""),
    (re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]"), ""),
]

# Conversation-state-aware gesture tracking (2026-12-14):
# Per-phase gesture counters prevent the avatar from repeating the same move
# in the same conversation phase (e.g., question tilt_head during a service call).
_GESTURE_STATE: dict[str, int] = {}


def reset_gesture_state(phase: str = "default") -> None:
    """Reset the gesture counters for a new conversation phase."""
    _GESTURE_STATE[phase] = 0


def get_gesture_state(phase: str = "default") -> int:
    """Return the current gesture counter for the given phase."""
    return _GESTURE_STATE.get(phase, 0)

_BANNED_OPENERS = re.compile(
    r"^(certainly|sure thing|of course|absolutely|great question|that'?s a great question|"
    r"as an ai( language model)?|i'?d be happy to|i am happy to help)[!,.\s]*",
    re.I,
)

# Call rhythm (2026-11-29): signs-off no advisor says on the phone, and the "haan haan" / "ji ji" stutter
# that LLM transcripts pick up. Removed as a trailing sentence only, so a real next step/question survives.
_CANNED_TAILS = re.compile(
    r"\s*(?:and\s+)?(?:(?:i\s+)?hope\s+(?:this|that)\s+helps|feel free to ask|happy to help(?:\s+you)?|"
    r"thanks for (?:reaching out|calling)|thank you for (?:reaching out|calling)|have a (?:great|nice|good) day|"
    # 2026-12-01 speech QA: "Aapka din shubh rahe" is a dubbed "have a nice day"; nobody in Gurgaon says it on a call
    r"(?:aapka\s+)?din\s+shubh\s+(?:ho|rahe))"
    r"[!.]?\s*$",
    re.I,
)
_STUTTER = re.compile(r"\b(haan|ji|acha|achha|accha|okay|ok|yes|no|right|theek)\s+\1\b", re.I)
# English turns: full forms read like a help-centre article, contractions like a person on a call.
_CONTRACTIONS = (
    (re.compile(r"\bI am\b"), "I'm"),
    (re.compile(r"\bI will\b"), "I'll"),
    (re.compile(r"\bdo not\b", re.I), "don't"),
    (re.compile(r"\bcannot\b", re.I), "can't"),
    (re.compile(r"\bwill not\b", re.I), "won't"),
    (re.compile(r"\bit is\b", re.I), "it's"),
    (re.compile(r"\bthat is\b", re.I), "that's"),
    (re.compile(r"\bthere is\b", re.I), "there's"),
    (re.compile(r"\byou will\b", re.I), "you'll"),
)

# 16,46,000 / 1,23,45,678 -> Indian spoken form
_INDIAN_GROUP = re.compile(r"\b(\d{1,2}(?:,\d{2})*,\d{3})\b")
# boundary before "rs" so "filters, brakes" is not money; the amount must start with a digit; the
# optional unit owns its leading space so a following word keeps its own ("rupees lagega")
_CURRENCY = re.compile(r"(?<![A-Za-z])(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(lakh|lac|cr|crore|k|thousand)\b)?", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")

# Hindi verbs agree with the speaker. Neha is female, but LLMs drift into masculine first person
# ("kar deta hoon", "bataunga", "samajh gaya"). Only first-person-only shapes are rewritten, so a third-person
# "brake pad ghis gaya tha" is left alone.
_M_TA_HOON = re.compile(r"\b(\w+?)ta\s+(hoon|hun|hu)\b", re.I)          # karta hoon -> karti hoon
_M_RAHA_HOON = re.compile(r"\braha\s+(hoon|hun|hu)\b", re.I)             # raha hoon  -> rahi hoon
_M_UNGA = re.compile(r"\b(\w+?)(u|oo)nga\b", re.I)                        # bataunga   -> bataungi
_M_SAMAJH = re.compile(r"\b(samajh|samjh)\s+gaya\b", re.I)               # samajh gaya -> samajh gayi
_M_MAIN_GAYA = re.compile(r"\b(main|mai|mein)\s+(\w+\s+)?gaya\b", re.I)  # main bhool gaya -> gayi
# "main theek se samajh nahi paya" / "main samjha nahi" -> paayi / samjhi (2026-12-01): the subject is her, a few
# words back; without "main" ("gaadi kahan paya") nothing changes
_M_MAIN_PAYA = re.compile(r"\b(main|mai)\s+((?:\w+\s+){0,4}?)(samjha|paya|paaya)\b", re.I)

# Spoken Delhi NCR Hinglish uses the English word where textbook Hindi has a Sanskrit one. Nobody in
# Gurgaon says "dhanyavaad" to a customer on a call; they say "thank you".
_DELHI = [
    (re.compile(r"\bdhanya?[vw]a+d\b", re.I), "thank you"),          # dhanyavaad / dhanyawad / dhanywad
    (re.compile(r"\bkripa?ya\b", re.I), "please"),                   # kripya / kripaya
    (re.compile(r"\bavashyakta\b", re.I), "zaroorat"),
    (re.compile(r"\bavashyak\b", re.I), "zaroori"),
    (re.compile(r"\bavashya\b", re.I), "zaroor"),
    (re.compile(r"\bsahaa?ya?ta\b", re.I), "help"),                  # sahayata / sahayta
    (re.compile(r"\bsamay\b", re.I), "time"),                        # persona "avoid": samay
    (re.compile(r"\bsamasya\b", re.I), "problem"),
    (re.compile(r"\bsampark\b", re.I), "contact"),
    (re.compile(r"\bkshama\s+(kijiye|karein|karen|kare)\b", re.I), "sorry"),
    (re.compile(r"\bkshama\b", re.I), "maaf"),
    (re.compile(r"\bprateeksha\b", re.I), "wait"),
    (re.compile(r"\bupa?labdh\b", re.I), "available"),
    (re.compile(r"\bnishulk\b", re.I), "free"),
    (re.compile(r"\bshulk\b", re.I), "charge"),
    (re.compile(r"\bmulya\b", re.I), "price"),
    (re.compile(r"\bvaa?han\s+(ki|ka|ke|mein|me)\b", re.I), r"gaadi \1"),
    (re.compile(r"\batirikt\b", re.I), "extra"),
    (re.compile(r"\bsuchna\b", re.I), "information"),
    (re.compile(r"\bnamaskar\b", re.I), "namaste"),
]


def _keep_case(src: str, out: str) -> str:
    return out[:1].upper() + out[1:] if src[:1].isupper() else out


def fix_gender(text: str, female: bool = True) -> str:
    """Rewrite masculine first-person verb endings to feminine (no-op for a male persona)."""
    if not female:
        return text
    t = _M_TA_HOON.sub(lambda m: f"{m.group(1)}ti {m.group(2)}", text)
    t = _M_RAHA_HOON.sub(lambda m: f"rahi {m.group(1)}", t)
    t = _M_UNGA.sub(lambda m: f"{m.group(1)}{m.group(2)}ngi", t)
    t = _M_SAMAJH.sub(lambda m: f"{m.group(1)} gayi", t)
    t = _M_MAIN_GAYA.sub(lambda m: f"{m.group(1)} {m.group(2) or ''}gayi", t)
    t = _M_MAIN_PAYA.sub(lambda m: f"{m.group(1)} {m.group(2)}"
                         + ("samjhi" if m.group(3).lower() == "samjha" else "paayi"), t)
    return t


def delhi_register(text: str) -> str:
    """Textbook Hindi -> the English loanwords Delhi NCR actually speaks."""
    t = text
    for pat, out in _DELHI:
        t = pat.sub(lambda m, out=out: _keep_case(m.group(0), m.expand(out) if "\\" in out else out), t)
    return t


def strip_markup(text: str) -> str:
    out = text
    for pat, rep in _MARKUP:
        out = pat.sub(rep, out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{2,}", "\n", out)
    return out.strip()


def _indian_words(n: int) -> str:
    """12345678 -> '1 crore 23 lakh 45 thousand 678'."""
    if n == 0:
        return "zero"
    units = [(10_000_000, "crore"), (100_000, "lakh"), (1_000, "thousand")]
    parts: list[str] = []
    rest = n
    for size, name in units:
        if rest >= size:
            q, rest = divmod(rest, size)
            parts.append(f"{q} {name}")
    if rest:
        parts.append(str(rest))
    return " ".join(parts)


def spoken_numbers(text: str) -> str:
    def _curr(m: re.Match) -> str:
        num, unit = m.group(1), (m.group(2) or "").lower()
        num = num.replace(",", "")
        if unit in ("k", "thousand"):
            return f"{num} thousand rupees"
        if unit in ("lakh", "lac"):
            return f"{num} lakh rupees"
        if unit in ("cr", "crore"):
            return f"{num} crore rupees"
        try:
            return f"{_indian_words(int(float(num)))} rupees"
        except ValueError:
            return f"{num} rupees"

    text = _CURRENCY.sub(_curr, text)

    def _grp(m: re.Match) -> str:
        try:
            return _indian_words(int(m.group(1).replace(",", "")))
        except ValueError:
            return m.group(1)

    text = _INDIAN_GROUP.sub(_grp, text)
    text = _PERCENT.sub(r"\1 percent", text)
    text = re.sub(r"\bkmpl\b", "km per litre", text, flags=re.I)
    text = re.sub(r"\bkm/h\b", "km per hour", text, flags=re.I)
    return text


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


# "…hota hai aur washing…": the joiner starts the next clause, so the head can end before it.
_CLAUSE_JOINERS = ("aur", "to", "lekin", "magar", "kyunki", "isliye", "phir", "jab", "agar", "ya")


LONG_FIRST_WORDS = 12   # a complete first sentence longer than this is still cut at its first clause

# 2026-12-01 speech QA: the first clip was cut inside a list or a noun pair, so the voice paused mid-phrase and the
# rest started a new clip: "hum primary, | standard aur comprehensive service", "Moti Nagar (59, | Najafgarh Road",
# "yeh gaadi | aur kaam par depend karta hai", "Towing ka charge doori | aur equipment ke hisaab se".
_LIST_JOINERS = frozenset({"aur", "and", "ya", "or"})
# a clause can end before a joiner only on a verb-ish word ("hota hai | aur", "dekh lijiye | phir"), not on a noun
_CLAUSE_END = re.compile(r"(?:hai|hain|hoon|hun|hu|tha|thi|the|ho|chahiye|iye|ega|egi|enge|engi|ein|ta|ti|te|ya|yi|ye|"
                         r"ga|gi|ge|ke|kar)$", re.I)
_REST_MIN_WORDS = 4     # a comma cut waits until this much of the rest is known, so a list is recognised while streaming


def _list_comma(rest: str) -> bool:
    """The comma before `rest` separates list items ("primary, standard aur comprehensive", "Okhla, Noida aur ...")."""
    words = rest.split()
    if words and words[0].endswith(","):
        return True
    return any(w.strip(",.").lower() in _LIST_JOINERS for w in words[1:3])


def split_first_phrase(text: str, min_words: int = 3, max_words: int = 10) -> tuple[str, str] | None:
    """First speakable clause of the first sentence, for TTS to start before the reply is finished.

    Returns (head, rest) once the buffer holds a natural break: the last comma/semicolon that still
    leaves >= min_words in the head, else the first conjunction inside the window. Returns None while
    there is nothing safe to say yet (too short, no break, or the first sentence is already complete
    and the normal sentence flush will handle it). Never cuts mid-phrase just to hit max_words: a
    wrong pause is worse than a later first clip.
    """
    if not text:
        return None
    sents = split_sentences(text)
    if len(sents) > 1:
        # A complete first sentence normally goes out whole, but a long one (a fast-path or cached answer
        # arrives as one block) is one long fresh Edge clip: 3.0 s to the first byte for an 11 s sentence
        # (2026-11-24, "Periodic service mein air filter, oil filter badalte hain, ..."). Cut its first clause.
        if len(sents[0].split()) <= LONG_FIRST_WORDS:
            return None
        cut = split_first_phrase(sents[0], min_words, max_words)
        if not cut:
            return None
        return cut[0], (cut[1] + " " + " ".join(sents[1:])).strip()
    # last punctuation break inside the window
    cut = None
    pending = False     # a break whose kind (clause or list) is not known yet: wait for more words
    for m in re.finditer(r"[,;:]\s+", text):
        head = text[: m.end()].strip()
        if not min_words <= len(head.split()) <= max_words:
            continue
        if head.count("(") > head.count(")"):       # inside brackets: "Moti Nagar (59, Najafgarh Road ...)"
            continue
        rest = text[m.end():]
        if len(rest.split()) < _REST_MIN_WORDS and not re.search(r"[.!?।]", rest):
            pending = True
            continue
        if m.group(0)[0] == "," and _list_comma(rest):
            continue
        cut, pending = m.end(), False
    if pending:         # the last break in the window is still undecided: same answer streamed or whole
        return None
    if cut:
        head, rest = text[:cut].strip(), text[cut:].strip()
        return (head, rest) if rest else None
    # no punctuation: a joiner may start the rest ("… hota hai aur washing …")
    cut = None
    for m in re.finditer(r"\b(" + "|".join(_CLAUSE_JOINERS) + r")\b", text, re.I):
        head = text[: m.start()].strip()
        if min_words <= len(head.split()) <= max_words and _CLAUSE_END.search(head.rstrip(",;: ")):
            cut = m.start()
    if cut is not None:
        head, rest = text[:cut].strip(), text[cut:].strip()
        if head and rest:
            return head, rest
    return None


def enforce_budget(text: str, max_words: int = 40) -> str:
    """Trim to the word budget without cutting mid-sentence and without losing the ask."""
    sents = split_sentences(text)
    if not sents:
        return text
    kept: list[str] = []
    words = 0
    for s in sents:
        n = len(s.split())
        if kept and words + n > max_words:
            break
        kept.append(s)
        words += n
    if len(kept) < len(sents) and not any("?" in s for s in kept):
        q = next((s for s in sents[len(kept):] if "?" in s), None)
        if q:
            kept.append(q)
    return " ".join(kept)


_DETAIL = re.compile(
    r"\b(in detail|detail mein|detail me|details?|explain|elaborate|step by step|poora batao|pura batao|poori baat|"
    r"sab kuch batao|samjhao|samjha do|samjha dijiye|kaise hota hai|kaise karte ho|process kya hai|vistaar)\b",
    re.I,
)


def wants_detail(user_text: str) -> bool:
    """True when the customer asked for an explanation, so the turn may use the larger word budget
    (persona.conversation.max_words_detail) instead of the normal cap."""
    return bool(user_text) and bool(_DETAIL.search(user_text))


# "haan ji bataiye gaadi mein kya problem hai?" (2026-12-01 speech QA): an opening interjection glued to the next
# word is read in one breath. A comma gives the voice its natural beat ("Haan ji, bataiye ..."). Not before a word
# that makes the interjection part of the clause ("acha laga", "haan ji" itself), and never "bilkul" ("bilkul sahi").
_LEAD_INTERJECTION = re.compile(
    r"^(haan ji|ji haan|haan|acha|achha|accha|arre|dekhiye|hmm)\s+"
    r"(?!(?:ji|hai|hain|laga|lagta|lagega|raha|rahi|hua|hoga|hogi|nahi|tha|thi)\b)(?=[a-z])", re.I)


def spoken_punctuation(text: str, language: str = "hinglish") -> str:
    """Punctuation the voice can say. Brackets are read straight through ("Moti Nagar 59 Najafgarh Road"), so an
    aside in brackets becomes an aside between commas; an opening interjection gets its comma."""
    t = re.sub(r"\s*\(\s*([^()]+?)\s*\)", r", \1,", text)
    t = re.sub(r",\s*([,.!?;:])", r"\1", t)
    t = re.sub(r"[()]", "", t)
    if language in ("hinglish", "hindi"):
        t = _LEAD_INTERJECTION.sub(lambda m: m.group(1) + ", ", t)
        # a reply's opening interjection that arrives as its own clip ("haan ji" / "acha") starts the turn: capital
        if re.fullmatch(r"(?:haan ji|ji haan|haan|acha|achha|accha|arre|dekhiye)[,!]?", t.strip(), re.I):
            t = t.strip()
            t = t[:1].upper() + t[1:]
    return t


def humanize(reply: str, max_words: int = 40, language: str = "hinglish", female: bool = True) -> str:
    t = strip_markup(reply)
    t = _BANNED_OPENERS.sub("", t).strip()
    t = spoken_numbers(t)
    if language in ("hinglish", "hindi"):
        t = fix_gender(t, female)
    if language == "hinglish":
        t = delhi_register(t)
    if language == "english":
        for pat, rep in _CONTRACTIONS:
            t = pat.sub(lambda m, rep=rep: _keep_case(m.group(0), rep), t)
    t = _STUTTER.sub(lambda m: m.group(1), t)
    t = _CANNED_TAILS.sub("", t).strip()
    t = spoken_punctuation(t, language)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    # "confirm karegi.Har kaam" (2026-11-25 loop): a lost space between two sentences; lower-case before the dot
    # so "3.5", "OEM/OES" and initials stay as they are
    t = re.sub(r"(?<=[a-z])([.!?])(?=[A-Z][a-z])", r"\1 ", t)
    t = enforce_budget(t, max_words)
    # one question max: keep the first, demote the rest
    if t.count("?") > 1:
        first = t.index("?")
        t = t[: first + 1] + t[first + 1 :].replace("?", ".")
    if language == "hinglish":
        t = re.sub(r"\bOkay\b", "Theek hai", t)
        t = re.sub(r"\bYes\b", "Haan", t)
    return t.strip()


_CONCERN_CUES = ("problem", "issue", "expensive", "mehnga", "mehenga", "nahi", "dikkat", "kharab", "awaaz",
                 "noise", "leak", "garam", "overheat", "band ho", "accident", "complaint", "shikayat", "pareshan")
_FEMALE_BACKCHANNELS = ["haan ji", "hmm", "right", "samajh gayi", "acha", "okay"]


def pick_backchannel(user_text: str, index: int = 0, options: list[str] | None = None) -> str | None:
    """Short acknowledgment to play while the customer is still talking.

    `options` comes from persona.conversation.backchannels so the words match the speaker (female Delhi
    NCR by default: "samajh gayi", never "samajh gaya")."""
    t = (user_text or "").lower()
    if len(t.split()) < 4:
        return None
    opts = [o for o in (options or _FEMALE_BACKCHANNELS) if o]
    if not opts:
        return None
    # An accident / breakdown gets the human "arre" before the answer, not the flat "hmm". The caller
    # offers it in the option list (warm clip from start-up); an English call keeps its English options.
    if any(o.lower() == "arre" for o in opts) and _RE_S_CONCERN.search(t):
        return next(o for o in opts if o.lower() == "arre")
    # A long story gets understanding, not the next item on a rotation.
    if len(t.split()) >= 12:
        for wanted in ("samajh gayi", "got it", "i see"):
            match = next((o for o in opts if o.lower() == wanted), None)
            if match:
                return match
    if any(w in t for w in _CONCERN_CUES):
        return "hmm"
    return opts[index % len(opts)]


_QUESTION_GESTURE_EMOTIONS = ("thinking", "neutral", "warm")


def pick_gesture(gestures: dict, emotion: str, index: int = 0, text: str = "", phase: str = "default") -> str:
    """Rotate through the persona's gestures for an emotion so consecutive sentences don't repeat one move.

    A question she ASKS the customer ("Aapki gaadi kaunsi hai?") is tagged "thinking" for the voice (slower), but
    the body should not look up at the ceiling while asking: it gets persona.avatar.gestures.question (a head tilt,
    eyes on the customer) when the persona has one. A concerned / empathetic question keeps its own moves.

    Conversation-state-aware: the gesture index advances per phase so the same
    gesture doesn't repeat in the same phase (e.g., "question" tilt_head won't fire
    5 times in a row during a service call).

    Args:
        gestures: persona avatar gesture dict
        emotion: emotion tag (neutral, warm, concerned, etc.)
        index: base index for gesture selection
        text: original user text (used to detect question marks)
        phase: conversation phase key (e.g., "service", "sales", "greeting")
    """
    _reset = False
    # Reset state when phase changes
    state = get_gesture_state(phase)
    # If we detect a phase shift (simple heuristic: if text contains phase keywords),
    # reset the counter. In practice the caller will call reset_gesture_state(phase).
    opts = None
    if text and text.rstrip().endswith("?") and emotion in _QUESTION_GESTURE_EMOTIONS:
        opts = gestures.get("question")
    opts = opts or gestures.get(emotion) or gestures.get("neutral") or ["idle"]
    # Rotate index: always advance by 1 per call in this phase (deterministic cycle)
    # rather than random, so the avatar cycles through its gestures naturally.
    index = (index + 1) % len(opts) if opts and len(opts) > 1 else 0
    # Store the updated state
    _GESTURE_STATE[phase] = (state + 1) % (len(opts) if opts and len(opts) > 0 else 1)
    return opts[index % len(opts)] if opts else "idle"


_E_REASSURE = ("koi dikkat nahi", "koi baat nahi", "tension mat", "no problem", "ho jayega", "fikar mat", "don't worry",
               "chinta mat", "chinta na")
_E_THINK = ("ek second", "ek minute", "check karti", "dekhti hoon", "confirm karke", "let me check")
_E_CONCERN = ("problem", "issue", "delay", "nahi ho paya", "dikkat", "kharab", "awaaz", "noise", "leak",
              "overheat", "garam", "accident", "complaint", "shikayat", "arre", "oh no", "band ho",
              "start nahi", "nahi chal", "atak", "jhatka", "smoke", "dhuan", "warning light", "chot", "injur")
# Avatar face table (owner spec 2026-11-25): an apology / "I understand" line to an upset customer is EMPATHETIC (soft
# concerned brows, gentle mouth), the accident / breakdown itself is CONCERNED. Concern cues win when both appear.
_E_EMPATHY = ("sorry", "maaf", "afsos", "samajh sakti", "samajh sakta", "samajh gayi ji", "samajh gaya ji",
              "i understand", "i can understand", "apologi", "pareshani ke liye", "bura laga", "chinta", "jayaz",
              "naraz", "naraaz", "frustrat", "galti", "regret")
# booking / request confirmed (face: smile). Never with a negation ("booking confirm nahi hui").
_E_BOOKED = ("booking ho gayi", "booking ho gaya", "booking confirm", "book ho gayi", "book ho gaya", "booking pakki",
             "request file", "file kar di", "file ho gayi", "confirm ho gayi", "confirm ho gaya", "confirm kar di",
             "booked", "is confirmed", "has been confirmed", "request note ho gayi", "registered",
             # 2026-11-26 face check: the site-form submit line ("...form bhar ke submit kar rahi hoon") had no smile
             "submit kar rahi", "submit kar di", "submit ho gaya", "submit ho gayi", "request bhej di", "submitting")
_E_NEG = ("nahi", "nahin", "not", "couldn't", "could not", "failed", "na ho")
_E_PRICE = ("kharcha", "price", "prices", "cost", "costs", "rupaye", "rupees", "rs", "charges", "charge", "estimate",
            "quotation", "rate", "rates", "fees")
_E_ENTHUS = ("congrat", "great", "badhiya", "perfect", "best", "zaroor", "bilkul", "done", "book kar d", "mubarak",
             "wah", "mast", "shandaar", "excellent", "sahi")
_E_WARM = ("welcome", "namaste", "dhanyavaad", "thank", "shukriya", "hello", "hi ", "haan ji", "ji haan", "acha",
           "achha", "accha", "theek hai", "good", "nice",
           # service / insurance enquiries get the friendly face
           "insurance", "claim", "cashless", "service", "servicing", "pickup", "pick-up", "madad", "help")


_E_WH = ("kaise", "kya", "kaun", "kab", "kitna", "kitni", "kahan", "kyun", "kaunsi", "how", "why", "which", "when", "where")

# The CUSTOMER's situation in a turn (situation_of): an angry customer gets the empathetic face, an accident /
# breakdown the concerned one, while she listens, thinks and answers, even when her answer itself is upbeat
# ("Ji zaroor, insurance claim ..."). A plain service problem ("brake se awaaz") is an enquiry: no override.
_S_ANGRY = ("bekaar", "bekar", "bakwas", "bakwaas", "ghatiya", "worst", "pathetic", "useless", "fraud", "cheat", "loot",
            "chor", "gussa", "naraz", "naraaz", "angry", "frustrat", "disgust", "kharab kar d", "bigaad", "bigad",
            "disappointed", "never again", "consumer court", "bewakoof", "pagal", "shame", "rubbish", "nonsense",
            "kya mazaak", "dhokha", "terrible", "horrible")
_S_CONCERN = ("accident", "takkar", "thok di", "thok diya", "crash", "collision", "breakdown", "break down",
              "band pad", "beech raste", "smoke", "dhuan", "aag", "fire", "brake fail", "tow", "towing", "stuck",
              "phas gay", "phans gay", "chot", "injur", "hurt", "complaint", "shikayat", "stolen", "chori")


_PREFIX_CUES = {"book kar d", "apologi", "frustrat", "kharab kar d", "injur", "phas gay", "phans gay", "disgust"}   # stems that continue ("book kar deti / dungi"); everything else is a whole word


def _cue_re(cues: tuple[str, ...]) -> re.Pattern:
    """Whole-word cues, so "namaste" never hits "mast" and "achanak" never hits "acha"."""
    parts = [re.escape(c.strip()) + ("" if c in _PREFIX_CUES else r"\b") for c in cues]
    return re.compile(r"\b(?:" + "|".join(parts) + r")", re.I)


_RE_REASSURE, _RE_THINK, _RE_CONCERN = _cue_re(_E_REASSURE), _cue_re(_E_THINK), _cue_re(_E_CONCERN)
_RE_ENTHUS, _RE_WARM, _RE_WH = _cue_re(_E_ENTHUS), _cue_re(_E_WARM), _cue_re(_E_WH)
_RE_EMPATHY, _RE_BOOKED, _RE_NEG, _RE_PRICE = _cue_re(_E_EMPATHY), _cue_re(_E_BOOKED), _cue_re(_E_NEG), _cue_re(_E_PRICE)
_RE_S_ANGRY, _RE_S_CONCERN = _cue_re(_S_ANGRY), _cue_re(_S_CONCERN)
# Hindi script (2026-11-26 face check: "एक्सीडेंट हो गया है" kept a neutral face). No : Devanagari vowel signs are
# not word characters to `re`, so a word boundary would split the words; these stems are long enough to stand alone.
_DEVA_S_ANGRY = re.compile("बेकार|बकवास|घटिया|फ्रॉड|फ्राड|धोखा|लूट|गुस्सा|नाराज़|नाराज")
_DEVA_S_CONCERN = re.compile("एक्सीडेंट|ऐक्सीडेंट|टक्कर|दुर्घटना|ब्रेकडाउन|धुआं|धुआँ|शिकायत|फंस गई|फंस गया|चोट|"
                             "फँस गई|फँस गया|ब्रेक डाउन|चोरी|आग लग|टोइंग")
# Her OWN sentences in Hindi script (face QA 2026-12-01: hindi_script turns many reply words into Devanagari - "starter
# motor की दिक्कत", "मुझे अफ़सोस है" - and emotion_of read every such line as neutral: no concern brows, no booked smile).
# The same cue groups as the Hinglish lists above, as plain substrings (see the note above).
_DEVA_E_REASSURE = re.compile("कोई बात नहीं|कोई दिक्कत नहीं|कोई दिक़्क़त नहीं|चिंता मत|चिंता ना|फ़िक्र मत|फिक्र मत|टेंशन मत|हो जाएगा|हो जायेगा")
_DEVA_E_CONCERN = re.compile("दिक्कत|दिक़्क़त|समस्या|प्रॉब्लम|ख़राब|खराब|एक्सीडेंट|ऐक्सीडेंट|आवाज़|आवाज|लीक|ओवरहीट|गरम|गर्म|"
                             "धुआं|धुआँ|चोट|शिकायत|स्टार्ट नहीं|बंद हो|अटक|झटका|वार्निंग लाइट")
_DEVA_E_EMPATHY = re.compile("माफ़|माफ|अफ़सोस|अफसोस|सॉरी|समझ सकती|समझ सकता|बुरा लगा|परेशानी के लिए|नाराज़|नाराज|ग़लती|गलती")
_DEVA_E_THINK = re.compile("एक सेकंड|एक मिनट|चेक करती|चेक करके|देखती हूँ|देखती हूं|कन्फर्म करके|कन्फ़र्म करके")
_DEVA_E_BOOKED = re.compile("बुकिंग हो गई|बुकिंग हो गयी|बुकिंग हो गया|बुकिंग कन्फर्म|बुकिंग कन्फ़र्म|बुकिंग पक्की|बुक हो गई|"
                            "बुक हो गयी|बुक हो गया|कन्फर्म हो गई|कन्फ़र्म हो गई|रिक्वेस्ट नोट हो गई|सबमिट कर")
_DEVA_E_NEG = re.compile("नहीं|नही|ना हो")
_DEVA_E_PRICE = re.compile("रुपये|रुपए|रूपए|कीमत|दाम|ख़र्च|खर्च|चार्ज|एस्टिमेट")   # no "रेट": a substring of "क्रेटा" (Creta)
_DEVA_E_WH = re.compile("कैसे|क्या|कौन|कब|कितना|कितनी|कितने|कहाँ|कहां|क्यों|कौनसी|कौन सी")
_DEVA_E_ENTHUS = re.compile("बढ़िया|बढ़िया|बधाई|ज़रूर|जरूर|बिलकुल|बिल्कुल|बहुत अच्छा|शानदार")
_DEVA_E_WARM = re.compile("नमस्ते|स्वागत|धन्यवाद|शुक्रिया|थैंक|हाँ जी|जी हाँ|अच्छा|ठीक है|इंश्योरेंस|बीमा|क्लेम|कैशलेस|"
                          "सर्विस|पिकअप|मदद")


def _cue(t: str, latin: re.Pattern, deva: re.Pattern) -> bool:
    """a Hinglish / English cue (whole words) or the same cue in Hindi script"""
    return bool(latin.search(t) or deva.search(t))


def emotion_of(text: str) -> str:
    """Emotion tag per sentence -> persona.avatar.gestures, TTS prosody and the card's face. Hinglish and English
    cues, reassurance before concern so "koi dikkat nahi" reads as warm, not worried.

    Face table (2026-11-25): booking confirmed -> enthusiastic (smile); accident / breakdown / complaint -> concerned;
    an apology or "samajh sakti hoon" -> empathetic; a price line -> neutral; service / insurance -> warm (friendly)."""
    t = text.lower()
    if _cue(t, _RE_REASSURE, _DEVA_E_REASSURE):
        return "warm"
    # Concern before empathy: "Sorry, delay ho gaya" is about the breakdown, not her feelings. Empathy before
    # thinking: "Sorry ji, main check karti hoon" opens with an apology, so it gets the soft face, not the
    # blank checking face; "Ek second, main check karti hoon" has no apology and stays thinking.
    if _cue(t, _RE_CONCERN, _DEVA_E_CONCERN):
        return "concerned"
    if _cue(t, _RE_EMPATHY, _DEVA_E_EMPATHY):
        return "empathetic"
    if _cue(t, _RE_THINK, _DEVA_E_THINK):
        return "thinking"
    if _cue(t, _RE_BOOKED, _DEVA_E_BOOKED) and not _cue(t, _RE_NEG, _DEVA_E_NEG):
        return "enthusiastic"
    if "?" in t and _cue(t, _RE_WH, _DEVA_E_WH):
        return "thinking"
    if _cue(t, _RE_PRICE, _DEVA_E_PRICE) or "₹" in t:
        return "neutral"
    if _cue(t, _RE_ENTHUS, _DEVA_E_ENTHUS):
        return "enthusiastic"
    if _cue(t, _RE_WARM, _DEVA_E_WARM):
        return "warm"
    if "?" in t:
        return "warm"
    return "neutral"


def situation_of(user_text: str) -> str | None:
    """The customer's situation for one turn, for the card's face while she listens, thinks and answers:
    "empathetic" for an angry / upset customer, "concerned" for an accident, breakdown or complaint, else None
    (her own sentences then pick the face). Anger wins: "accident ke baad bhi bakwas service" is empathetic."""
    t = (user_text or "").lower()
    if _RE_S_ANGRY.search(t) or _DEVA_S_ANGRY.search(t):
        return "empathetic"
    if _RE_S_CONCERN.search(t) or _DEVA_S_CONCERN.search(t):
        return "concerned"
    return None


def delivery_chunks(text: str, max_words: int = 14) -> list[str]:
    """Chunks of ~14 words at clause boundaries -> TTS starts sooner, sounds less read."""
    chunks: list[str] = []
    for s in split_sentences(text):
        if len(s.split()) <= max_words:
            chunks.append(s)
            continue
        parts = re.split(r"(?<=[,;:])\s+", s)
        buf = ""
        for p in parts:
            if buf and len((buf + " " + p).split()) > max_words:
                chunks.append(buf.strip())
                buf = p
            else:
                buf = f"{buf} {p}".strip()
        if buf:
            chunks.append(buf)
    return [c for c in chunks if c]
