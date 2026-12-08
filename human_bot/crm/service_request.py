"""Service request flow: what Neha has collected, what she still needs, when to submit.

Pure functions (no network), unit-tested. The server (server/app.py) calls:

    slots = collect(transcript)                      # facts from the customer's own words
    block = prompt_block(slots, persona)              # instructions for the model this turn
    if is_confirmation(user_text) and pending: ...    # the server submits, never the model

Rules: ask one missing thing at a time; never invent a field; the request is sent only after the customer
says yes to the read-back; the customer hears the real reference from the backend or an honest "could
not send, the team will call" (never a fabricated confirmation).
"""
from __future__ import annotations

import re

# 2026-11-24 owner: which service first (problem), then the mobile number, then the name. Car model / number and area
# are optional: never asked before the service is confirmed, used when the customer says them.
REQUIRED = ("problem", "phone", "name")
OPTIONAL = ("registration", "when", "pickup")
LABEL_HI = {"name": "aapka naam", "phone": "mobile number (ask exactly: \"Aapka mobile number bata dijiye, servicing ke liye aapko call aa jayega.\")", "car": "car ka model aur number (ask both in the one question: \"Aapki car ka model aur number kya hai?\"; if only the model comes back, do not insist on the number)",
            "problem": "kis cheez ki servicing karwani hai (engine, battery, tyres, AC, brakes, denting...)", "area": "aap kis area mein hain", "registration": "gaadi ka registration number", "when": "kab convenient rahega", "pickup": "pickup chahiye ya workshop aayenge"}

# spoken service -> ACR website service category (lookups/service-categories, 2026-11-03)
SERVICE_SLUG = {
    "AC repair": "car-ac-service-repair", "battery and tyre service": "car-battery", "brakes and clutch work": "car-brake-wheel-maintenance",
    "detailing": "car-care-detailing", "denting and painting": "car-denting-painting", "insurance claim repair": "car-insurance-claim",
    "lights and glass work": "car-lights-and-glass-work", "suspension check": "car-suspension-work", "engine and gearbox diagnosis": "car-repairs-inspection",
    "periodic service": "car-repairs-inspection",
}

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)")
REG_RE = re.compile(r"\b([A-Z]{2}[\s-]?\d{1,2}[\s-]?(?:[A-Z]{1,2}[\s-]?)?[A-Z]{1,3}[\s-]?\d{3,4})\b", re.I)   # also DL 2C AB 3456
# "nam vina hai" / "naam Veena hai": STT often writes "naam" as "nam" (2026-11-28 screenshot: the name was asked again)
_NW = r"[A-Za-z][a-z]{1,15}"
# "main X" is a name only when X ends the clause or is followed by "bol raha / hoon": "main khud aa jaunga",
# "main phone number share nahi karunga" and "main service karwana chahta hoon" are not names (2026-11-28 QA).
# "mera naam hai ji Ramesh Kumar": fillers between the phrase and the name are skipped; "naam Sunita" / "name is Arjun"
# as the whole turn also count (2026-11-28 QA r3: the name was asked again after the booking form opened)
NAME_RE = re.compile(r"(?:mera\s+na+m|my name is|my name's|\bname\s+is|na+m\s+hai|name hai|na+m\s+(?:toh?|bhi)|i am|i'm|this is|myself|call me|"
                     r"bol raha hoon|bol rahi hoon|"
                     r"^\W*(?:na+m|name)(?=(?:\s+[A-Za-z]+){1,2}\W*$)|"
                     r"^\W*na+m(?=\s+[A-Za-z]+\s+(?:hai|h)\b)|[.,!]\s*na+m(?=\s+[A-Za-z]+\s+(?:hai|h)\b))"
                     r"(?:\s+(?:hai|he|h|ji|toh?|is)(?=\s+[A-Za-z]))*\s+"
                     rf"({_NW}(?:\s+{_NW})?)"
                     rf"|\bmain\s+({_NW}(?:\s+{_NW})?)(?=\s*(?:$|[.,!?]|bol\b|hoon\b|hu\b|hun\b|baat\b|here\b))", re.I)
# the name before the phrase: "Pooja bol rahi hoon", "Suresh naam hai mera", "Neeraj here"
NAME_BEFORE_RE = re.compile(rf"(?:^|[.,!]\s*|\b(?:ji|haan|main)\s+)({_NW}(?:\s+{_NW})?)\s+"
                            r"(?:bol\s+rah[ai]\s+h(?:oo|u)n?|na+m\s+hai|name\s+hai|here\b)", re.I)
# Devanagari as STT writes it: "मेरा नाम पूजा है" / "नाम राहुल है" (kept as said: the voice reads Devanagari fine)
DEV_NAME_RE = re.compile(r"नाम\s+(?:तो\s+)?([ऀ-ॿ]+(?:\s+[ऀ-ॿ]+)?)\s+(?:है|हैं)")
DEV_STOP = {"है", "हैं", "मेरा", "मेरी", "नाम", "क्या", "गलत", "ग़लत", "सही", "तो", "जी", "हाँ", "हां", "नहीं", "नही", "आपका", "मैं"}
NAME_STOP = {"neha", "auto", "car", "gurgaon", "delhi", "noida", "bol", "baat", "kar", "ek", "the", "ok", "haan", "nahi", "service", "sir", "madam",
             "hai", "hoon", "hu", "ji", "se", "raha", "rahi", "bolta", "bolti", "and", "aur", "mera", "meri",
             "naam", "nam", "name", "h",
             # fillers around a bare answer ("ji, Amit", "theek hai", "main Gurgaon se hoon", "it's Simran", "myself Rakesh")
             "main", "myself", "its", "it's", "call", "me", "here", "theek", "thik", "accha", "achha", "acha", "haa", "han",
             "hmm", "yes", "no", "okay", "hello", "hi", "namaste", "hun", "hain", "ha", "haanji", "hanji"}
# English after "I am / I'm / this is" is usually not a name ("I am in Gurgaon", "I'm looking for", "this is urgent"):
# when the first word after the phrase is one of these, there is no name in the sentence (2026-11-14: name "In").
NOT_A_NAME = {"in", "at", "from", "looking", "calling", "trying", "going", "coming", "interested", "not", "very", "fine",
              "good", "okay", "ok", "sure", "a", "an", "the", "here", "there", "near", "around", "with", "on", "for",
              "just", "also", "still", "so", "really", "free", "available", "busy", "urgent", "about", "asking",
              "planning", "waiting", "new", "having", "facing", "getting", "sorry", "done", "ready", "happy", "living",
              "staying", "based", "out", "into", "your", "my", "is", "it", "this", "that", "regarding",
              "kya", "galat", "sahi", "toh", "to", "bhi", "nahi", "change", "wrong", "correct",   # "naam kya/galat hai"
              # "main phone number share nahi karunga" became the name "Phone Number" (2026-11-28 QA)
              "phone", "number", "mobile", "contact", "share", "khud", "aa", "aaunga", "aaungi", "jaunga", "jaungi",
              "abhi", "kal", "aaj", "workshop", "gaadi", "gadi", "chahta", "chahti", "soch", "puch", "pooch", "bata",
              "bataunga", "bataungi", "batana", "batata", "batati", "walk", "will", "want", "need", "car's", "baad",
              "cancel", "karo", "karna", "karni", "kariye", "ruko", "wait", "bhejo", "bhej", "bhejna", "mat", "chahiye", "hold",
              "likha", "likhiye", "likho", "bola", "boli", "suna", "spelling", "sorry", "please", "kya", "batao",
              "stop", "later", "theek", "thik", "sab", "kuch", "aur", "ek", "minute", "doon", "dijiye", "send", "book"}


def _vehicle_words() -> set[str]:
    """Car models / makes / areas: "meri car swift hai" is never the name Swift."""
    global _VEHICLE  # noqa: PLW0603
    if _VEHICLE is not None:
        return _VEHICLE
    try:
        from llm.client import OfflineServiceBrain  # noqa: PLC0415
        words = {w for n in (*OfflineServiceBrain._MODELS, *OfflineServiceBrain._MAKES, *OfflineServiceBrain._AREAS)
                 for w in re.split(r"[\s-]+", n) if len(w) >= 3}
    except Exception:  # noqa: BLE001
        words = set()
    _VEHICLE = words | {w for n in EXTRA_MODELS for w in re.split(r"[\s-]+", n) if len(w) >= 3} | {
        "ac", "brake", "brakes", "battery", "tyre", "engine", "denting", "painting", "insurance", "claim", "pickup"}
    _VEHICLE -= {"mini", "aura", "kia"}   # real first names, never only a car
    return _VEHICLE


_VEHICLE: set[str] | None = None


def _clean_name(words: list[str]) -> str | None:
    words = [w.strip(".,!?;:()'\"") for w in words]
    words = [w for w in words if w and w.lower() not in NAME_STOP and w not in DEV_STOP]
    if not words or any(w.lower() in NOT_A_NAME or w.lower() in _NOT_NAME_BARE or w.lower() in _vehicle_words() for w in words):
        return None
    return " ".join(w.title() if w.isascii() else w for w in words)


def name_from(text: str) -> str | None:
    """'mera naam Rahul hai' / 'my name is Rahul' / 'Pooja bol rahi hoon' / 'मेरा नाम पूजा है' -> the name;
    None when the phrase is not followed by a name."""
    text = text or ""
    m = NAME_RE.search(text)
    if m:
        got = m.group(1) or m.group(2)
        if got.split()[0].lower() not in NOT_A_NAME:
            name = _clean_name(got.split())
            if name:
                return name
    m = NAME_BEFORE_RE.search(text)
    if m:
        name = _clean_name(m.group(1).split())
        if name:
            return name
    m = DEV_NAME_RE.search(text)
    if m:
        return _clean_name(m.group(1).split())
    return None


# "naam galat hai, Rahul hai, Rohit nahi" / "my name is Rahul, not Rohit" / "nahi, Rahul hai": the corrected name
# replaces the stored one (2026-11-28 QA: it was filed as "Rahul Rohit").
CORRECTION_RE = re.compile(r"\b(galat|wrong|not|nahi|nahin|sahi|correct|actually|change)\b|गलत|ग़लत|नहीं|सही", re.I)


def corrected_name(text: str) -> str:
    """The name in a correction turn, without the wrong one ("" when no name is said)."""
    t = text or ""
    if not CORRECTION_RE.search(t):
        return ""
    # "Neeraj nahi Niraj" / "Neeraj nahi, Niraj hai": the word after "nahi" is the right one (2026-11-28 QA r3: it was
    # dropped as "nahi Niraj" = "not Niraj")
    m = re.search(r"\b([A-Za-z]{3,16})\s+(?:nahi|nahin)[\s,]+([A-Za-z]{3,16})(?:\s+(?:hai|h|he))?\W*$", t, re.I)
    if m and _clean_name([m.group(1)]) and _clean_name([m.group(2)]):
        return _clean_name([m.group(2)]) or ""
    t = re.sub(r"\b(?:not|nahi|nahin)\s+(?!hai\b|h\b|hoon\b)([A-Za-z]+)(?=\s*(?:$|[.,!;]))", " ", t, flags=re.I)  # "not Rohit", "nahi Rohit."
    t = re.sub(r"\b[A-Za-z]+\s+(?:nahi|nahin)\b(?=\s*(?:$|[.,!;]))", " ", t, flags=re.I)                        # "Rohit nahi"
    t = re.sub(r"[ऀ-ॿ]+\s+(?:नहीं|नही)", " ", t)
    for part in reversed([p for p in re.split(r"[.!,;]+", t) if p.strip()]):
        name = name_from(part)
        if name:
            return name
        words = [w.strip(".,!?'\"") for w in part.split()]
        words = [w for w in words if w and not CORRECTION_RE.fullmatch(w)]
        if any(not re.fullmatch(r"[A-Za-zऀ-ॿ]{2,16}", w) for w in words):
            continue          # digits or symbols: not a name clause
        name = _clean_name(words)
        if name and len(name.split()) <= 2:
            return name
    return ""
# A one/two-word reply that is only a name shape (letters, no verb/noise words) can be the name itself:
# the question "Aapka naam kya hai?" asked just before makes "vinay" a name, not noise (2026-11-04).
NAME_HINT = re.compile(r"\b(naam|name)\b", re.I)
# Refusals and hedges are not names. Checked on the RAW user turn, not the filtered words: "nahi"
# itself is a NAME_STOP fill, so "nahi batana" would otherwise leave only "batana" and slip through.
NAME_DECLINE = re.compile(r"\b(nahi|nahin|nahi bataunga|nahi batana|nahi bataungi|mat\b|pata nahi|baad mein|skip)\b", re.I)
# Spoken yes as STT writes it: haa / haan / haaan / ha ji / hanji / ji haan / हाँ / जी (2026-11-05: "haa" was missed,
# so the read-back was never confirmed and the customer heard an apology).
YES_RE = re.compile(r"^\W*(?:(?:h+a+n*|ha+n+ji|hn+|hnji)(?:\s*ji)?\b|ji(?:\s*h+a+n*)?\b|हाँ|हां|हा|जी|"
                    r"(?:yes|yeah|yep|ok|okay|theek|thik|sahi|bilkul|kar\s*do|kardo|karo|bhej\s*do|bhejo|bhej\s*dijiye|bhej\s*dena|"
                    r"send|confirm|done|sure|go ahead|chalega)\b)", re.I)
NO_RE = re.compile(r"^\W*(nahi|nahin|na|no|mat|ruko|wait|cancel|galat|wrong|change)\b|\b(nahi|nahin|galat|wrong|cancel|mat karo)\b|नहीं|नही", re.I)
_DAY = (r"aaj|today|abhi|kal|tomorrow|parso|day after tomorrow|weekend|this weekend|next week|"
        r"saturday|sunday|monday|tuesday|wednesday|thursday|friday|shanivar|ravivar|somvar")
_PART = r"subah|morning|dopahar|afternoon|shaam|sham|evening|raat|night|noon"
_CLOCK = r"\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje|bje|o'?clock)|\d{1,2}\s*(?:se|-|to)\s*\d{1,2}\s*(?:am|pm|baje)?"
_WHEN_ONE = rf"(?:\b(?:{_DAY}|{_PART})\b|(?<!\d){_CLOCK}(?![a-z]))"
WHEN_RE = re.compile(rf"({_WHEN_ONE}(?:\s+(?:ko\s+|ke\s+|at\s+|around\s+|by\s+)?{_WHEN_ONE})*)", re.I)


_NOT_NAME_BARE = {"aapka", "aapki", "aap", "kaun", "kaise", "kab", "kahan", "gaadi", "gadi", "wala", "wali"}


def _bare_answer(src: str, phone_ok: bool = False) -> str:
    """The name in a short answer to the name question: "vinay", "ji, Amit", "Rahul, 9876500011", "पूजा".
    phone_ok: the turn may carry the mobile number as well (the number is dropped, the name kept)."""
    src = (src or "").strip()
    if not src or "?" in src or NAME_DECLINE.search(src) or re.search(r"नहीं|नही|बाद में", src):
        return ""
    if len(re.findall(r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ek|do|teen|char|paanch|panch|chhah|cheh|saat|aath|nau)\b", src, re.I)) >= 3:
        return ""  # spoken digits = the phone number, never a name
    if phone_ok:
        src = PHONE_RE.sub(" , ", src)
    # STT noise and repeats around the name ("A beh, vina hai. Nam vina hai."): try each sentence, last first,
    # and count a word said twice once (2026-11-28: the whole turn was 3+ words, so the name was asked again)
    for part in [src] + [p for p in reversed(re.split(r"[.!,;।]+", src)) if p.strip()]:
        words = [w.strip(".,!?;:()'\"।") for w in part.split()]
        words = [w for w in words if w and w.lower() not in NAME_STOP and w not in DEV_STOP]
        words = [w for i, w in enumerate(words) if w.lower() not in {x.lower() for x in words[:i]}]
        if any(w.lower() in NOT_A_NAME or w.lower() in _NOT_NAME_BARE or w.lower() in _vehicle_words() for w in words):
            continue   # "naam galat hai, Rahul hai": the whole turn is not a name, its last sentence is
        if not words or len(words) > 2:
            continue
        if any(not re.fullmatch(r"[A-Za-z]{3,16}|[ऀ-ॿ]{2,16}", w) for w in words):
            continue
        return " ".join(w.title() if w.isascii() else w for w in words)
    return ""


def _asks_name(text: str) -> bool:
    return bool((NAME_HINT.search(text or "") or "नाम" in (text or "")) and not asked_confirmation(text or ""))


def _bare_name(transcript: list[dict]) -> str:
    """The name from a short turn that is only a name: "vinay", "vinay kumar", "vinay hai".

    Used when NAME_RE found nothing: the bot asked "Aapka naam kya hai?" and the customer answered
    with the name alone (STT also returns "VInay"/"VINAY" — the check is case-insensitive). Fills
    ("hai", "ji", "sir"...) are dropped, at most two letters-only words of 3-16 chars count, and a
    question mark anywhere disqualifies the turn ("kya charges hain?" is never a name)."""
    turns = transcript or []
    # find the assistant turn that asked for the name, then take the user turn that answered it
    name_asked_at = None
    for i, t in enumerate(turns):
        if t.get("role") == "assistant" and _asks_name(t.get("text", "")):   # a read-back ("...naam Rahul. bhej doon?") is not the question
            name_asked_at = i
    if name_asked_at is None:
        return ""  # the name was never asked: a bare word stays noise
    # the customer's answer is the first user turn after the name question
    for t in turns[name_asked_at + 1:]:
        if t.get("role") == "user" and t.get("text", "").strip():
            return _bare_answer(t["text"], phone_ok=True)
    return ""


# How speech-to-text spells the popular models (Whisper / Deepgram, Roman and Devanagari): "Meri kreta ka AC" must
# count as a Creta, or Neha asks for the car the customer just named (2026-11-13 mic test).
CAR_SPELLINGS = {
    "kreta": "creta", "creata": "creta", "क्रेटा": "creta", "क्रेता": "creta",
    "swif": "swift", "suift": "swift", "स्विफ्ट": "swift", "dezire": "dzire", "dizire": "dzire", "डिजायर": "dzire",
    "baleeno": "baleno", "balino": "baleno", "बलेनो": "baleno", "breeza": "brezza", "brezaa": "brezza", "ब्रेज़ा": "brezza",
    "ertica": "ertiga", "artiga": "ertiga", "अर्टिगा": "ertiga", "inova": "innova", "inowa": "innova", "इनोवा": "innova",
    "fortunar": "fortuner", "फॉर्च्यूनर": "fortuner", "nexan": "nexon", "nekson": "nexon", "नेक्सॉन": "nexon", "नेक्सन": "nexon",
    "seltose": "seltos", "सेल्टोस": "seltos", "scorpion": "scorpio", "स्कॉर्पियो": "scorpio", "thaar": "thar", "थार": "thar",
    "i 20": "i20", "i 10": "i10", "वेन्यू": "venue", "वरना": "verna", "सिटी": "city", "आल्टो": "alto", "अल्टो": "alto",
}


# models the offline brain's list lacks, or that it shortens ("Mahindra XUV500" was saved as "Mahindra", "i20 N Line"
# as "I20"; 2026-11-28 QA). Matched longest first, so "scorpio n" wins over "scorpio".
EXTRA_MODELS = (
    "xuv500", "xuv 500", "xuv 700", "xuv 300", "xuv 400", "xuv3xo", "scorpio n", "scorpio classic", "thar roxx", "bolero neo",
    "i20 n line", "venue n line", "creta n line", "n line", "grand vitara", "alto k10", "k10", "s cross", "s-cross",
    "nexon ev", "tiago ev", "punch ev", "tigor ev", "harrier ev", "hector plus", "city hybrid", "kwid", "kicks",
    "fortuner legender", "innova crysta", "innova hycross", "hycross", "crysta", "glanza", "taisor", "rumion", "carnival",
    "ev6", "zs ev", "windsor", "xl6", "e2o", "kuv100", "tuv300", "marazzo", "xylo", "quanto", "duster", "terrano",
    "go plus", "redi go", "verito", "ameo", "vento", "rapid", "octavia", "superb", "a4", "a6", "q3", "q5", "q7",
    "3 series", "5 series", "x1", "x3", "x5", "c class", "e class", "gla", "glc", "gle", "xc40", "xc60", "s90",
)


def _model_display(name: str) -> str:
    """'xuv500' -> 'XUV500', 'i20 n line' -> 'i20 N Line', 'grand vitara' -> 'Grand Vitara'."""
    out = []
    for w in re.split(r"(\s+|-)", name):
        if re.fullmatch(r"i\d+", w):
            out.append(w)
        elif re.search(r"\d", w) or w in ("ev", "zs", "xl6", "gla", "glc", "gle"):
            out.append(w.upper())
        else:
            out.append(w.title())
    return "".join(out)


def _find_car(low: str) -> str:
    """The model said first (the longest name at one spot: "i20 n line" over "i20"), else make + model code
    ("mahindra xuv900"), else the make alone."""
    from llm.client import OfflineServiceBrain  # noqa: PLC0415
    models = sorted({*OfflineServiceBrain._MODELS, *EXTRA_MODELS}, key=len, reverse=True)
    best = None   # ((-start, len), name): the earliest-said model wins; at one spot the longest
    for name in models:
        pat = r"(?<![a-z0-9])" + r"[\s-]?".join(re.escape(p) for p in re.split(r"[\s-]+", name)) + r"(?![a-z0-9])"
        for m in re.finditer(pat, low):
            key = (-m.start(), len(name))
            if best is None or key > best[0]:
                best = (key, m.group(0))
    if best:
        return _model_display(best[1])
    for make in OfflineServiceBrain._MAKES:
        m = re.search(r"(?<![a-z0-9])" + re.escape(make) + r"(?![a-z0-9])(?:\s+([a-z]{0,5}\d{2,4}[a-z]{0,3}))?", low)
        if m:
            return _model_display(make + (" " + m.group(1) if m.group(1) else ""))
    return ""


_SPELL_RES: dict = {"items": None, "res": []}


def _spellfix(low: str) -> str:
    # LATENCY 2026-12-05: compiled once (rebuilt if CAR_SPELLINGS changes); re's own cache thrashed (bench/latency/prof_model.py)
    items = tuple(CAR_SPELLINGS.items())
    if _SPELL_RES["items"] != items:
        _SPELL_RES["res"] = [(re.compile(r"(?<![\wऀ-ॿ])" + re.escape(k) + r"(?![\wऀ-ॿ])"), v) for k, v in items]
        _SPELL_RES["items"] = items
    for rx, v in _SPELL_RES["res"]:
        low = rx.sub(v, low)
    return low


# general / periodic service said together with a problem: both are kept ("general service book karni hai...
# brakes se awaaz bhi aa rahi hai" was booked as brakes only; 2026-11-28 QA)
GENERAL_RE = re.compile(r"\b(general|periodic|regular|routine|annual|yearly|full|normal|basic|complete)\s+(car\s+)?servic\w*|"
                        r"\bperiodic\b|\boil\s+change\b|\bengine\s+oil\b", re.I)
PICKUP_NO_RE = re.compile(r"\b(walk[\s-]?in|i('ll| will) (come|bring|drop|visit)|khud\s+(aa|le|la|chala|drop)\w*|"
                          r"(main|hum)\s+(hi\s+)?aa\s+jaung[ae]|workshop\s+(pe\s+|par\s+)?(aa|aaunga|aaungi|aa\s+jaung[ae]|visit|aake|le\s+aa\w*)|"
                          r"le\s+aaung[ae]|drop\s+kar\s+dung[ae]|no\s+pickup|pickup\s+(nahi|nahin|ki\s+zaroorat\s+nahi|not\s+needed)|"
                          r"don'?t\s+need\s+(a\s+)?pickup)", re.I)
PICKUP_YES_RE = re.compile(r"\b(pickup|pick\s+up|uthwa|ghar\s+se|doorstep)\b", re.I)


_DIGIT_WORDS = {"zero": "0", "shunya": "0", "sunya": "0", "sifar": "0", "oh": "0", "one": "1", "ek": "1", "two": "2", "do": "2",
                "three": "3", "teen": "3", "tin": "3", "four": "4", "char": "4", "chaar": "4", "five": "5", "paanch": "5",
                "panch": "5", "paach": "5", "six": "6", "chhah": "6", "chhe": "6", "che": "6", "cheh": "6", "chah": "6", "chhay": "6",
                "seven": "7", "saat": "7", "sat": "7", "eight": "8", "aath": "8", "aat": "8", "nine": "9", "nau": "9",
                "शून्य": "0", "जीरो": "0", "ज़ीरो": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5",
                "छह": "6", "छः": "6", "छे": "6", "छै": "6", "सात": "7", "आठ": "8", "नौ": "9",
                # English number words in Devanagari (STT, and Urdu-script text converted by llm/urdu_deva.py)
                "वन": "1", "टू": "2", "थ्री": "3", "फ़ोर": "4", "फोर": "4", "फ़ाइव": "5", "फाइव": "5", "सिक्स": "6", "सेवन": "7",
                "एट": "8", "नाइन": "9", "ज़ेरो": "0", "जेरो": "0"}
_REPEAT = {"double": 2, "dubble": 2, "dabal": 2, "dable": 2, "डबल": 2, "triple": 3, "tripple": 3, "tripal": 3, "ट्रिपल": 3}
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _num_tokens(text: str) -> list[list[tuple[str, bool]]]:
    """Runs of number tokens in one turn: [(digits, is_word), ...] per run; any other word ends a run."""
    runs: list[list[tuple[str, bool]]] = [[]]
    repeat = 1
    for raw in (text or "").translate(_DEV_DIGITS).replace(",", " ").split():
        tok = raw.strip(".!?;:()\"'।").lower()
        if re.fullmatch(r"\+?\d+(?:[-.]\d+)*", tok):              # 98765 / 9-8-7-6 / +91 / 98.76
            runs[-1].append((re.sub(r"\D", "", tok) * repeat, False)); repeat = 1
        elif tok in _DIGIT_WORDS:
            runs[-1].append((_DIGIT_WORDS[tok] * repeat, True)); repeat = 1
        elif tok in _REPEAT:
            repeat = _REPEAT[tok]
        elif tok == "-":
            continue
        else:
            repeat = 1
            if runs[-1]:
                runs.append([])
    return [r for r in runs if r]


def _valid_mobile(digits: str) -> str:
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else ""


def _phone_in(text: str) -> str:
    """The last mobile number in one turn, or "": numerals with spaces/dashes ("98765 43210", "+91 98765 43210",
    "9-8-7-6-5-4-3-2-1-0"), spoken words in Roman Hindi / English / Devanagari ("nau aath double saat ..."),
    Devanagari digits, or a mix ("98 76 five four 3210"). "do" is also "give" ("number de do"), so a stretch made
    only of number words counts when it has 7+ of them."""
    best = ""
    for run in _num_tokens(text):
        found = ""
        for j in range(len(run), 0, -1):                # the stretch ending latest wins (a repeat corrects)
            for i in range(j):
                part = run[i:j]
                if all(w for _, w in part) and len(part) < 7:
                    continue
                got = _valid_mobile("".join(d for d, _ in part))
                if got:
                    found = got
                    break
            if found:
                break
        best = found or best
    return best


phone_in = _phone_in   # public: app.py can use it in place of site_form.mobile() for spoken numbers


def turn_name(text: str, last_asked: str = "", known: str = "") -> str:
    """The name one customer turn gives ("" if none): a correction of the known name, a phrase ("mera naam Rahul
    hai", "naam Sunita"), or a bare word as the answer to the name question (last_asked = Neha's turn before it)."""
    text = text or ""
    name = ""
    if known and (NAME_HINT.search(text) or "नाम" in text or known.lower() in text.lower()
                  or asked_confirmation(last_asked)):      # "nahi, Rahul hai" right after the read-back
        name = corrected_name(text)
    name = name or name_from(text) or ""
    if not name and last_asked and _asks_name(last_asked):
        name = _bare_answer(text, phone_ok=True)
    elif not name and last_asked and re.search(r"\b(mobile|number|phone)\b", last_asked, re.I) and _phone_in(text):
        m = re.match(r"^\W*([A-Za-zऀ-ॿ]+(?:\s+[A-Za-zऀ-ॿ]+)?)\s*[,.]", text)   # "Rahul, 9876500011"
        name = _bare_answer(m.group(1)) if m else ""
    return name


def turn_slots(text: str, last_asked: str = "", known_name: str = "") -> dict[str, str]:
    """The booking details ONE customer turn gives, in any order (2026-11-28 QA r3: a number, a time or a name said
    before the step that asks for it was ignored): phone (numerals or spoken words), name, when, pickup."""
    out: dict[str, str] = {}
    ph = _phone_in(text)
    if ph:
        out["phone"] = ph
    name = turn_name(text, last_asked, known_name)
    if name and not (ph and name.lower() in {w for w in _DIGIT_WORDS}):
        out["name"] = name
    found = [m.group(1) for m in WHEN_RE.finditer(text or "")]
    found = [f for f in found if not re.fullmatch(r"(?:abhi|aaj)", f.strip(), re.I)]   # "abhi nahi" is no slot
    if found:
        out["when"] = re.sub(r"\s+", " ", max(found, key=len)).lower().strip()
    tl = _spellfix(" " + (text or "").lower() + " ")
    if PICKUP_NO_RE.search(tl):
        out["pickup"] = "no"
    elif PICKUP_YES_RE.search(tl):
        out["pickup"] = "yes"
    return out


def collect(transcript: list[dict]) -> dict[str, str]:
    """Facts from user turns only. Uses the same car/service/area tables as the offline script.

    The customer's LATEST word wins for phone, registration, name, when and pickup: a correction
    ("nahi, number galat bola, 9876500002 hai", "naam galat hai, Rahul hai, Rohit nahi") replaces the old value."""
    from llm.client import OfflineServiceBrain  # noqa: PLC0415
    out: dict[str, str] = {}
    turns = transcript or []
    user_turns = [t.get("text", "") for t in turns if t.get("role") == "user"]
    user = " ".join(user_turns)
    low = _spellfix(" " + user.lower() + " ")
    phone = ""
    for t in user_turns:                       # the latest number said wins (a correction replaces the first)
        phone = _phone_in(t) or phone
    if not phone:
        phone = _phone_in(user)                # spoken digits split over two turns
    if phone:
        out["phone"] = phone
    regs = REG_RE.findall(user)
    if regs:
        out["registration"] = re.sub(r"[\s-]", "", regs[-1]).upper()
    # name: per user turn in order, the latest one said wins. A correction turn gives the corrected name only; a
    # phrase ("mera naam Rahul hai") anywhere; a bare word ("vinay", "ji, Amit") only as the answer to the name question.
    last_asked = ""
    for t in turns:
        text = t.get("text", "") or ""
        if t.get("role") == "assistant":
            last_asked = text
            continue
        if t.get("role") != "user" or not text.strip():
            continue
        name = turn_name(text, last_asked, out.get("name", ""))
        if name:
            out["name"] = name
        last_asked = ""                        # only the first answer after a question counts as its answer
    car = _find_car(low)
    if car:
        out["car"] = car
    for pat, label in OfflineServiceBrain._SERVICES:
        if re.search(pat, low):
            out["problem"] = label; break
    if GENERAL_RE.search(low) and out.get("problem") != "periodic service":
        if out.get("problem"):
            out["also"] = out["problem"]       # read back + filed as "periodic service" with the other job noted
        out["problem"] = "periodic service"
    for key, label in OfflineServiceBrain._AREAS.items():
        if key in low:
            out["area"] = label; break
    for t in user_turns:                       # day + part of day + clock time, as said; the latest mention wins
        found = [m.group(1) for m in WHEN_RE.finditer(t)]
        if found:
            out["when"] = re.sub(r"\s+", " ", max(found, key=len)).lower().strip()
    for t in user_turns:
        tl = _spellfix(" " + t.lower() + " ")
        if PICKUP_NO_RE.search(tl):
            out["pickup"] = "no"
        elif PICKUP_YES_RE.search(tl):
            out["pickup"] = "yes"
    return out


def missing(slots: dict) -> list[str]:
    return [k for k in REQUIRED if not slots.get(k)]


def wants_request(transcript: list[dict], slots: dict) -> bool:
    """A service/repair/booking conversation, not a price or timing enquiry only."""
    user = " ".join(t.get("text", "") for t in transcript if t.get("role") == "user").lower()
    if slots.get("problem") or slots.get("car"):
        return True
    return bool(re.search(r"\b(service|servicing|repair|book|booking|appointment|pickup|karwana|karwani|karwa|request|problem|dikkat)\b", user))


# --------------------------------------------------------------- on-screen request form (card overlay)
# The card opens a small form once a request is real: an insurance claim, or the customer asking to get work
# done / book. A price or timing question alone does not open it ("AC service kitne ka hai?").
INSURANCE_RE = re.compile(r"\b(insurance|insurence|insurans|bima|beema|claim|clam|claime|clame|cashless)\b", re.I)
BOOK_RE = re.compile(r"\b(book|booking|appointment|slot|pickup|pick up|karwana|karwani|karwane|karana|karani|karwa\s*(do|dena|dijiye)|"
                     r"repair\s+(karna|karwa|chahiye)|theek\s+karwa|thik\s+karwa|service\s+chahiye|request)\b", re.I)
FORM_FIELDS = ("name", "phone", "registration", "car", "service", "area")
# 2026-11-24 owner: a booking form opens only when the customer asks to BOOK ("book karna hai", "booking kar do",
# "appointment chahiye", "slot book karo", or asks for the form). "Service karwani hai" / "brake se awaaz" / "insurance
# claim karana hai" first get an explanation and the service's page; the form follows the explicit booking request.
BOOK_NOW_RE = re.compile(r"\b(book\w*|bookin\w*|appointment|apointment|slot)\b|बुक|बुकिंग|अपॉइंटमेंट", re.I)


def wants_booking(text: str) -> bool:
    """This turn asks to book (or for the form itself)."""
    t = text or ""
    if re.search(r"\b(kya|can|could|how)\b.*\bbook", t, re.I) and "?" in t and not re.search(r"\b(karna|karni|karo|kar do|kardo|chahiye|chahte|want|please)\b", t, re.I):
        return False          # "kya online book kar sakte hain?" is a question about booking: answered, not a form
    if re.search(r"\b(zaroori|zaruri|jaruri|jaroori|compulsory|necessary|required|mandatory|need\s+(?:an?\s+)?(?:appointment|booking))\b", t, re.I) \
            and is_question(t):
        return False          # "walk-in karna hai, appointment zaroori hai kya?" asks about booking (2026-11-28 QA r3)
    return bool(BOOK_NOW_RE.search(t) or form_asked(t))


SERVICE_GUIDE = (
    "## The customer is talking about a service (no booking yet)\n"
    "Like a good service advisor: in 1-2 short sentences explain what fits their need, using ONLY the knowledge passages "
    "(what the service includes, how it is done, pickup/time if the passages say so). If it is not clear which service they "
    "need, name the 2-3 relevant options from the passages and ask which one. Do not ask for name or phone yet. End by "
    "offering the booking in one short line, e.g. \"Book karna ho to bataiye, main website ka booking form khol deti hoon.\" "
    "(to a customer speaking English: \"If you'd like to book, just say so and I'll open the booking form.\")")
# the customer asks for the form itself ("form open kar dijiye", "form fill kara lijiye", "फॉर्म खोल दो"): it opens
# again even after an earlier one was closed (found live 2026-11-13: Neha said "form khul gaya" and nothing opened)
FORM_ASK = re.compile(r"(\bform\b|\bfarm\b|फ़?ॉर्म|फार्म|फ़ॉर्म)", re.I)


def form_asked(text: str) -> bool:
    return bool(FORM_ASK.search(text or ""))


# A question about the request ("pickup free hai kya?", "kal ka slot milega?") must get its answer first; the form
# then opens on the customer's next turn (form_reason reads the whole transcript). Found 2026-11-14 in a scripted
# customer test: the form line replaced the answer, so "is pickup free?" was never answered.
QUESTION_RE = re.compile(r"\?|\b(kya|kitna|kitne|kitni|kaise|kab|kahan|kaha|kyun|kyon|kaun|konsa|kaunsa|milega|milegi|"
                         r"milenge|hoga|hogi|honge|jayega|jayegi|jaega|jaegi|sakte|sakta|sakti|do you|can you|can i|is it|is there|are you|how|what|"
                         r"when|where|which|why)\b|क्या|कितना|कितने|कैसे|कब|कहाँ|मिलेगा|मिलेगी|होगा", re.I)


def is_question(text: str) -> bool:
    return bool(QUESTION_RE.search(text or ""))


# "ruko ruko", "ek minute", "hold on": the customer asks her to wait (often a voice barge-in). That is no booking.
HOLD_RE = re.compile(r"\b(ruk(o|iye|ye|ie|iyega|na|en|ein)|ek (minute|min|second|sec)|wait|hold on|one (minute|second|sec))\b|रुक|एक मिनट", re.I)


def is_hold(text: str) -> bool:
    return bool(HOLD_RE.search(text or ""))
NAME_FORM_RE = re.compile(r"^[A-Za-zऀ-ॿ][A-Za-zऀ-ॿ .'-]{1,39}$")


def form_reason(transcript: list[dict]) -> str | None:
    """"insurance" | "service" | None, from the customer's own words so far."""
    user = " ".join(t.get("text", "") for t in transcript if t.get("role") == "user")
    if INSURANCE_RE.search(user):
        return "insurance"
    if BOOK_RE.search(user):
        return "service"
    return None


def form_prefill(slots: dict, reason: str | None) -> dict[str, str]:
    """What the form starts with: only facts the customer said (never a guess)."""
    # a claim is a claim even when an earlier question mentioned the AC or a dent
    service = "insurance claim repair" if reason == "insurance" else slots.get("problem", "")
    return {k: v for k, v in {"name": slots.get("name", ""), "phone": slots.get("phone", ""),
                              "registration": slots.get("registration", ""), "car": slots.get("car", ""),
                              "service": service, "area": slots.get("area", "")}.items() if v}


def validate_form(data: dict) -> tuple[dict[str, str], dict[str, str]]:
    """Form values -> (slots, errors by field). Server-side: the card's checks are only a convenience."""
    v = {k: re.sub(r"\s+", " ", str(data.get(k) or "")).strip()[:60] for k in FORM_FIELDS}
    errors: dict[str, str] = {}
    if not NAME_FORM_RE.match(v["name"]):
        errors["name"] = "Naam likhiye"
    digits = re.sub(r"\D", "", v["phone"])
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        errors["phone"] = "10 digit mobile number likhiye"
    reg = re.sub(r"[\s-]", "", v["registration"]).upper()
    if reg and not REG_RE.fullmatch(reg):
        errors["registration"] = "Number aise likhiye: DL01AB1234"
    if not (2 <= len(v["car"]) <= 40):
        errors["car"] = "Car ka model likhiye"
    if v["service"] not in SERVICE_SLUG:
        errors["service"] = "Service chuniye"
    slots = {"name": v["name"].title(), "phone": digits, "car": v["car"], "problem": v["service"],
             "registration": reg, "area": v["area"]}
    return {k: s for k, s in slots.items() if s}, errors


def summary_line(slots: dict, english: bool = False) -> str:
    area = slots.get("area") and (f"from {slots['area']}" if english else f"{slots['area']} se")
    problem = slots.get("problem") and (slots["problem"] + (f" + {slots['also']}" if slots.get("also") else ""))
    bits = [slots.get("name"), slots.get("car"), slots.get("registration"), problem, area, slots.get("when"), "free pickup" if slots.get("pickup") == "yes" else None]
    return ", ".join(b for b in bits if b)


def prompt_block(slots: dict, pending_confirm: bool, form_open: bool = False) -> str:
    """System-prompt section: what is known, what to ask next, when to read back and ask for a yes.
    form_open: the card is showing the short request form, so pointing at it is allowed (and only at it)."""
    need = missing(slots)
    known = "; ".join(f"{k}: {v}" for k, v in slots.items() if v) or "nothing yet"
    rule = ("A short request form was shown on the customer's screen. They can fill it and press Submit, or tell you the "
            "details; both work. Only the system opens the form: never say on your own that a form has opened or is open. "
            "If they ask for the form, just ask them to say \"form kholiye\"." if form_open else
            "You CAN take the request on this call. Never send the customer to the website form or ask them to fill anything.")
    lines = ["## Service request (you file it yourself; the system sends it to the workshop after the customer says yes)",
             rule, f"Known so far: {known}."]
    if need:
        # 2026-11-14 customer test: "AC thanda nahi kar raha" got "naam aur number bataiye" and nothing else
        lines.append("First reply to what the customer just said, like a person would: answer their question from the "
                     "passages, or acknowledge the problem in one short sentence. Then ask for the next detail.")
        lines.append(f"Still needed, ask ONLY the first one now, in one short question: {', '.join(LABEL_HI[k] for k in need)}.")
        lines.append("Do not invent any of these. A phone number must be read back digit by digit once you have it.")
    elif not pending_confirm:
        lines.append("Everything is known. Read it back in one sentence and ask exactly: \"Main yeh request bhej doon?\" "
                     "(to a customer speaking English: \"Shall I send this request?\") Then wait.")
    else:
        lines.append("You already asked for confirmation. If the customer agrees, say nothing about sending (the system does it); if they correct something, update it and read back again.")
    return "\n".join(lines)


def is_yes(text: str) -> bool:
    return bool(YES_RE.search(text or "")) and not NO_RE.search(text or "")


def is_no(text: str) -> bool:
    return bool(NO_RE.search(text or ""))


def asked_confirmation(assistant_text: str) -> bool:
    return bool(re.search(r"bhej\s*d(oo|u)n|request (bhej|send)|confirm kar|send (this|the|your) request|shall i (send|book)",
                          assistant_text or "", re.I))
