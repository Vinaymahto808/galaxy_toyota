"""Fast path: answer the common customer questions in ~1 ms, without the LLM.

Neha's slow part is the model (first sentence ~2 s, measured 2026-11-14) and fresh speech synthesis (~1.2 s).
Most questions are not new: the knowledge base holds 802 answers from real customer calls ("pickup free hai?",
"warranty kitni hai?", "Sunday ko khula hai?"), each with several phrasings. This module answers those directly
and verifiably, and lets everything else go to the model as before.

Layers, cheapest first:
  1. normalise      lower case, typos, spelling variants, punctuation; Roman Hinglish and English
  2. exact map      normalised question -> answer row                       O(1) dict lookup
  3. domain bloom   is any word of the turn car/workshop vocabulary at all?   O(k) bit tests, no false negatives
  4. TF-IDF index   inverted index over the question variants; cosine score, accepted only when it is high and
                    clearly ahead of the next different answer (thresholds measured by tools/eval_fastpath.py)

A wrong canned answer is worse than a slower right one, so the matcher prefers to say "not sure" (None) and
the model answers. Devanagari (Hindi script) turns are left to the model: the index is Roman script.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass


# ---------------------------------------------------------------------------- bloom filter
class BloomFilter:
    """Set membership in a fixed bit array: 'no' is certain, 'yes' is right with probability 1 - fp.

    k bit positions per item from one 128-bit blake2b digest (Kirsch-Mitzenmacher double hashing). At a few
    thousand words a Python set would do the same job; the filter keeps memory flat (~1.2 bytes per word at
    1 %) when the vocabulary grows to every website and every call transcript.
    """

    def __init__(self, capacity: int, fp: float = 0.01) -> None:
        capacity = max(1, capacity)
        self.m = max(64, int(-capacity * math.log(fp) / (math.log(2) ** 2)))
        self.k = max(1, round(self.m / capacity * math.log(2)))
        self.bits = bytearray((self.m + 7) // 8)
        self.n = 0

    def _positions(self, item: str):
        d = hashlib.blake2b(item.encode("utf-8"), digest_size=16).digest()
        h1, h2 = int.from_bytes(d[:8], "little"), int.from_bytes(d[8:], "little") | 1
        return ((h1 + i * h2) % self.m for i in range(self.k))

    def add(self, item: str) -> None:
        for p in self._positions(item):
            self.bits[p >> 3] |= 1 << (p & 7)
        self.n += 1

    def __contains__(self, item: str) -> bool:
        return all(self.bits[p >> 3] & (1 << (p & 7)) for p in self._positions(item))


# ---------------------------------------------------------------------------- normalisation
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_TOKEN = re.compile(r"[a-z0-9]+")
# spelling variants and typos seen in typed / transcribed Hinglish -> one form
_CANON = {
    "gadi": "gaadi", "gaddi": "gaadi", "car": "gaadi", "vehicle": "gaadi", "pikup": "pickup", "pick": "pickup",
    "warrenty": "warranty", "waranty": "warranty", "warantee": "warranty", "guarantee": "warranty", "garanty": "warranty",
    "insurence": "insurance", "insurans": "insurance", "bima": "insurance", "beema": "insurance", "clam": "claim",
    "claime": "claim", "kitni": "kitna", "kitne": "kitna", "kharch": "kharcha", "cost": "kharcha", "price": "kharcha",
    "charges": "kharcha", "charge": "kharcha", "rate": "kharcha", "paisa": "kharcha", "paise": "kharcha",
    "servicing": "service", "servic": "service", "sarvice": "service", "batry": "battery", "batery": "battery",
    "tyer": "tyre", "tire": "tyre", "brek": "brake", "brakes": "brake", "cluch": "clutch", "acident": "accident",
    "paint": "painting", "dent": "denting", "kahan": "kaha", "kidhar": "kaha", "where": "kaha", "location": "kaha",
    "address": "kaha", "timing": "time", "timings": "time", "hours": "time", "open": "khula", "khulta": "khula",
    "sunday": "sunday", "ravivar": "sunday", "free": "free", "complimentary": "free", "muft": "free",
    "technician": "mechanic", "mistri": "mechanic", "breakdown": "start", "workshops": "workshop", "garage": "workshop",
    "centre": "workshop", "center": "workshop", "branch": "workshop", "aircon": "ac", "cooling": "thanda",
    "drop": "pickup", "doorstep": "pickup", "genuine": "original", "orignal": "original", "oem": "original",
    # 2026-11-28 paraphrase QA: typed / transcribed slang sent the turn to the wrong answer ("srvice ka prise kitna
    # hai" -> the 4-centres list, "srvice me kitna tym lgta h" -> the 4-centres list): the topic words were unknown
    "srvice": "service", "servise": "service", "sevice": "service", "servce": "service", "srvc": "service",
    "srvicing": "service", "servicng": "service", "prise": "kharcha", "prices": "kharcha", "pricing": "kharcha",
    "rates": "kharcha", "tym": "time", "taim": "time", "timmings": "time", "timming": "time", "timeing": "time",
    "warenty": "warranty", "warrnty": "warranty", "warnty": "warranty", "warranti": "warranty", "wrkshop": "workshop",
    "workshp": "workshop", "worksop": "workshop", "pement": "payment", "paymnt": "payment", "paymet": "payment",
    "payement": "payment", "pickp": "pickup", "insurnce": "insurance", "batteri": "battery", "brak": "brake",
    "lgta": "lagta", "lgti": "lagti", "lgte": "lagte", "lgega": "lagega", "lgegi": "lagegi", "lgenge": "lagenge",
    "milgi": "milegi", "milga": "milega", "skte": "sakte", "skta": "sakta", "hy": "hai",
    # 2026-11-28 QA round 3: "aapka noida wala center kahan pe hai exactly" missed the Noida address row. The four
    # centres (and their typed spellings) are one token each; "moti nagar" / "motinagar" become "motinagar"
    "noyda": "noida", "nodia": "noida", "noda": "noida", "gurugram": "gurgaon", "gurgoan": "gurgaon",
    "gudgaon": "gurgaon", "gurgao": "gurgaon", "gurugaon": "gurgaon", "gurgram": "gurgaon", "ggn": "gurgaon",
    "okla": "okhla", "okhala": "okhla", "ohkla": "okhla",
}
# 2026-11-28 QA round 3: "Swift ki service karwani hai" got the Swift row's full item list, a Creta owner nothing.
# A car model says which car, not what is asked: every model is one token, so one row answers every model.
_CAR_MODELS = frozenset("""
swift dzire desire baleno wagonr wagon alto celerio ertiga brezza ciaz ignis spresso eeco xl6 fronx grand vitara
creta venue verna i10 i20 santro aura exter alcazar tucson amaze jazz wrv brio elevate nexon tiago tigor altroz
harrier safari punch xuv xuv300 xuv500 xuv700 xuv400 scorpio thar bolero kuv100 marazzo innova crysta fortuner
glanza etios hyryder seltos sonet carens kwid duster triber kiger polo vento virtus taigun kushaq slavia rapid
octavia hector astor magnite kicks terrano micra sunny ecosport figo aspire freestyle endeavour
""".split())
for _m in _CAR_MODELS:
    _CANON.setdefault(_m, "carmodel")
_CAR_ONLY = frozenset(("carmodel", "gaadi", "model", "petrol", "diesel", "cng", "automatic", "manual"))
# topic words a misspelling is matched against (one or two wrong letters, difflib ratio >= 0.84, words of 5+ letters)
_FUZZY_VOCAB = ("service", "warranty", "insurance", "payment", "pickup", "battery", "brake", "clutch", "workshop",
                "denting", "painting", "engine", "estimate", "discount", "appointment", "booking", "alignment",
                "suspension", "detailing", "ceramic", "coating", "polish", "original", "accident", "cashless", "claim",
                "kharcha", "timing", "repair", "inspection", "gearbox", "radiator", "coolant", "wiper", "windshield")
# words that carry no topic in a customer's turn (forms of address, fillers)
_ADDRESS = frozenset("bhai bhaiya bhaiyya bhaya yaar yar didi dost boss bro madamji sirji".split())
# function words of Roman Hinglish and English: they carry no topic
_STOP = frozenset("""
kya hai hain ho hu hoon ka ki ke ko se me mein main mai mera meri mere mujhe aap aapka aapki aapke apna apni hum
humara hamara hamari ye yeh wo woh is us ek aur ya par pe bhi to toh na nahi ji haan han ha kar karo karna karte
karti karta kijiye dijiye bataiye batao bata sakte sakta sakti hota hoti hote tha thi raha rahi rahe gaya gayi
liye wala wali wale abhi bas please sir madam hello hi acha accha achha theek thik the a an is are am was were be
milta milti milte milega milegi milenge mil lagta lagti lagega lagegi hoga hogi honge deta deti dete dena diya
sakte sakti jata jati jaata jaati
do does did you your i my me we our it its this that for of to in on at and or with can could would will shall
should what which who how have has had any some there about tell know let get want need also just
exactly exact actually basically kindly
""".split())


_ROMAN_OF: dict[str, str] | None = None
_DEVA_WORD = re.compile(r"[ऀ-ॿ]+")


# 2026-11-25 loop: a Hindi-script customer ("आपका ऑफिस कहाँ है", "पिकअप फ्री है क्या") got "samajh nahi paayi"
# whenever the free AI quota was out, because no saved answer could be matched. Common words of our customers'
# questions, used ONLY to match saved answers (hindi_script.WORDS also drives the voice; this list does not).
_DEVA_EXTRA = {
    # 2026-12-02 calls eval: "क्लेम के लिए कौन से कागज़ लगेंगे" missed its saved answer (one unknown word = no fast path)
    "कागज़": "kagaz", "कागज़": "kagaz", "कागज": "kagaz", "कागजात": "kagzaat", "कागज़ात": "kagzaat", "डॉक्यूमेंट": "document",
    "डॉक्यूमेंट्स": "documents", "दस्तावेज़": "documents", "दस्तावेज": "documents",
    "आप": "aap", "आपका": "aapka", "आपकी": "aapki", "आपके": "aapke", "मेरा": "mera", "मेरी": "meri", "मेरे": "mere",
    "मुझे": "mujhe", "हम": "hum", "हमें": "humein", "आपको": "aapko", "यह": "yeh", "ये": "ye", "वो": "wo", "वह": "woh",
    "है": "hai", "हैं": "hain", "था": "tha", "थी": "thi", "क्या": "kya", "कहाँ": "kahan", "कहां": "kahan", "कब": "kab",
    "कैसे": "kaise", "कितना": "kitna", "कितनी": "kitni", "कितने": "kitne", "कौन": "kaun", "कौनसा": "kaunsa", "क्यों": "kyon",
    "में": "mein", "से": "se", "को": "ko", "का": "ka", "की": "ki", "के": "ke", "पर": "par", "और": "aur", "या": "ya",
    "भी": "bhi", "तो": "to", "ही": "hi", "नहीं": "nahi", "नही": "nahi", "हाँ": "haan", "हां": "haan", "जी": "ji",
    "गाड़ी": "gaadi", "गाडी": "gaadi", "कार": "car", "सर्विस": "service", "सर्विसिंग": "servicing", "रिपेयर": "repair",
    "ऑफिस": "office", "ऑफ़िस": "office", "वर्कशॉप": "workshop", "सेंटर": "centre", "ब्रांच": "branch", "पता": "pata",
    "एड्रेस": "address", "पिकअप": "pickup", "ड्रॉप": "drop", "फ्री": "free", "टाइम": "time", "समय": "samay",
    "लगता": "lagta", "लगेगा": "lagega", "लगेगी": "lagegi", "चाहिए": "chahiye", "करना": "karna", "करवाना": "karwana",
    "करवानी": "karwani", "करानी": "karani", "कराना": "karana", "करते": "karte", "होता": "hota", "होती": "hoti",
    "खुला": "khula", "खुले": "khule", "बंद": "band", "रविवार": "sunday", "संडे": "sunday", "दाम": "daam", "कीमत": "keemat",
    "प्राइस": "price", "रेट": "rate", "खर्चा": "kharcha", "पैसे": "paise", "पेमेंट": "payment", "कैश": "cash",
    "कार्ड": "card", "ऑनलाइन": "online", "इंश्योरेंस": "insurance", "बीमा": "bima", "क्लेम": "claim", "कैशलेस": "cashless",
    "वारंटी": "warranty", "गारंटी": "guarantee", "पार्ट्स": "parts", "जेनुइन": "genuine", "ओरिजिनल": "original",
    "बैटरी": "battery", "एसी": "ac", "ब्रेक": "brake", "क्लच": "clutch", "टायर": "tyre", "इंजन": "engine",
    "डेंटिंग": "denting", "पेंटिंग": "painting", "पेंट": "paint", "वॉश": "wash", "धुलाई": "dhulai", "बुकिंग": "booking",
    "बुक": "book", "अपॉइंटमेंट": "appointment", "कल": "kal", "आज": "aaj", "सुबह": "subah", "शाम": "shaam",
    "बजे": "baje", "दिन": "din", "घंटे": "ghante", "घर": "ghar", "आ": "aa", "सकते": "sakte", "सकता": "sakta",
    "मिलेगा": "milega", "मिलेगी": "milegi", "मिलती": "milti", "देते": "dete", "लेते": "lete", "कोई": "koi",
    "ऑफर": "offer", "डिस्काउंट": "discount", "नंबर": "number", "मोबाइल": "mobile", "फोन": "phone", "नाम": "naam",
    # 2026-11-26 full query suite: "आप कब खुलते हो" fell to the model (2.3 s) for want of these
    "खुलते": "khulte", "खुलता": "khulta", "खुलती": "khulti", "टाइमिंग": "timing", "तक": "tak", "हो": "ho",
    "आएगा": "aayega", "आएगी": "aayegi", "लगेंगे": "lagenge", "बजट": "budget", "एस्टीमेट": "estimate",
    "नज़दीक": "nazdeek", "नजदीक": "nazdeek", "पास": "paas", "वाला": "wala",
    # 2026-11-28 QA round 3: centres, car models, coatings
    "नोएडा": "noida", "नोयडा": "noida", "ओखला": "okhla", "मोती": "moti", "नगर": "nagar", "गुड़गांव": "gurgaon",
    "गुड़गाँव": "gurgaon", "गुडगांव": "gurgaon", "गुरुग्राम": "gurugram", "वाली": "wali", "वाले": "wale",
    "स्विफ्ट": "swift", "क्रेटा": "creta", "बलेनो": "baleno", "डिजायर": "dzire", "वैगनआर": "wagonr", "ऑल्टो": "alto",
    "नेक्सन": "nexon", "सिटी": "city", "इनोवा": "innova", "सेल्टोस": "seltos", "वेन्यू": "venue", "ब्रेज़ा": "brezza",
    "सर्विसिंग": "servicing", "करवानी": "karwani", "करानी": "karani", "करवाना": "karwana",
    "सिरेमिक": "ceramic", "कोटिंग": "coating", "वैक्स": "wax", "पॉलिश": "polish", "फर्क": "fark", "फ़र्क": "fark",
    "बेहतर": "behtar", "अच्छा": "accha", "रिपेयर्स": "repairs", "कहां": "kahan", "पे": "pe", "एग्जैक्टली": "exactly",
}


def to_roman(text: str) -> str | None:
    """Devanagari words -> Roman Hinglish with the dictionary of llm/hindi_script.py read backwards (STT writes
    "अच्छा pickup free hai kya?"). None when a Devanagari word is unknown: then the model takes the turn."""
    global _ROMAN_OF
    if _ROMAN_OF is None:
        try:
            from llm.hindi_script import WORDS  # noqa: PLC0415
            _ROMAN_OF = {}
            for roman, deva in WORDS.items():
                _ROMAN_OF.setdefault(deva, roman)
        except Exception:  # noqa: BLE001
            _ROMAN_OF = {}
        for deva, roman in _DEVA_EXTRA.items():   # matching only: never changes how Neha's voice reads text
            _ROMAN_OF.setdefault(deva, roman)
    unknown = False

    def sub(m: re.Match) -> str:
        nonlocal unknown
        r = _ROMAN_OF.get(m.group(0))
        if r is None:
            unknown = True
            return m.group(0)
        return r
    out = _DEVA_WORD.sub(sub, text or "")
    return None if unknown else out


# "paisa kaise dena hai" / "pay kaise karu" asks how to pay, not what it costs ("paisa" alone is the price)
_PAY_HOW = re.compile(r"\b(?:paisa|paise|pay)\s+(?:kaise|kis\s+tarah|kahan|kaha|kidhar|kisko|kis\s+mode)\b")
# "Do you offer any warranty on repairs?": "offer" is the verb, not "koi offer hai"; as an intent word it made the
# warranty question require a stored phrasing about offers too (2026-11-28 QA round 3, E03). Only before warranty:
# dropping every verb "offer" moved "Do you offer pickup..." to other rows (eval_fastpath precision fell)
_OFFER_VERB = re.compile(r"\boffers?(?=\s+(?:any\s+|a\s+|some\s+)?(?:warranty|warranties|warrenty|guarantee)\b)")
_MOTI_NAGAR = re.compile(r"\bmoti\s*nagar\b")
_FUZZY_CACHE: dict[str, str] = {}


def _fuzzy(w: str) -> str:
    """A misspelt topic word -> the word ("insurnce" -> "insurance"); anything else unchanged."""
    if len(w) < 5 or not w.isalpha() or w in _STOP or w in _FUZZY_VOCAB:
        return w
    r = _FUZZY_CACHE.get(w)
    if r is None:
        import difflib  # noqa: PLC0415
        m = difflib.get_close_matches(w, _FUZZY_VOCAB, n=1, cutoff=0.84)
        r = m[0] if m else w
        if len(_FUZZY_CACHE) < 20000:
            _FUZZY_CACHE[w] = r
    return r


def normalise(text: str) -> list[str]:
    t = unicodedata.normalize("NFKC", (text or "").lower())
    t = t.replace("pick up", "pickup").replace("a.c.", "ac").replace("on-road", "onroad")
    t = _PAY_HOW.sub("payment kaise", t)
    t = _OFFER_VERB.sub("", t)
    t = _MOTI_NAGAR.sub("motinagar", t)
    out = []
    for w in _TOKEN.findall(t):
        if w in _ADDRESS:
            continue
        w = _CANON.get(w) or _CANON.get(_fuzzy(w), _fuzzy(w))
        if w not in _STOP and (len(w) > 1 or w.isdigit()):
            out.append(w)
    return out


def key_of(tokens: list[str]) -> str:
    return " ".join(sorted(set(tokens)))


# 2026-11-28 QA: a follow-up that only makes sense with the conversation got another topic's canned answer:
# "kitne din lagenge" in a clutch call -> the paint timeline, "kitne din mein mil jayegi gaadi" after a bumper
# accident -> the oil-change timeline, "Can you explain in English what that could mean?" after an engine light ->
# the cashless answer. A turn made ONLY of these words (how long / when ready / what does it mean / say it again,
# "the car", "the work") names no topic, so it goes to the model, which has the conversation. Checked on the raw
# words before _CANON: "timings" / "hours" (opening hours) are a topic and are not in the list, "time" is.
_FOLLOW_UP = frozenset("""
kitna kitni kitne kitni kitno din dino dinon ghante ghanta ghanton hafte hafta hafton mahina mahine week weeks
day days hour minute minutes time samay der waqt long take takes taking took lagenge lagega lagegi lagta lagti
lagte lag lage lagi lagengi kab tak jaldi ready taiyar tayyar jayegi jayega jaayegi jaayega jaegi jaega jaye jaaye
milegi milega milenge wapas back return returned gaadi gadi gaddi car vehicle kaam work job complete
mean means meaning meant matlab explain explained elaborate clarify detail details detailed samjhao samjha
samjhaiye samajh samjhi samjhe understand english hindi language again dobara phir fir repeat say said could
iska uska isme usme ismein usmein isko usko inka unka iski uski iske uske ise use isse usse
ok okay acha achha accha theek thik sure
""".split())


def is_follow_up(text: str) -> bool:
    """True when every content word of the turn is a context word (no topic): "kitne din lagenge", "what does that
    mean", "explain in English", "gaadi kab tak milegi". Such a turn must not get a topic-specific canned answer."""
    t = unicodedata.normalize("NFKC", (text or "").lower())
    words = [w for w in _TOKEN.findall(t) if w not in _STOP and (len(w) > 1 or w.isdigit())]
    return bool(words) and all(w in _FOLLOW_UP for w in words)


# 2026-11-28 QA: turns that are not about the car got an instant canned answer ("tumhara naam kya hai" -> the
# insurance-documents answer, "biryani ki recipe" -> the paint warranty). These must never get a saved answer or
# a service page: the model (and the guardrails) answer them. Three kinds, checked on the raw lower-case text:
#   emergency  somebody is hurt / fire: never the insurance-claim answer (the guardrail gives the emergency line)
#   personal   about Neha herself, flirting ("tumhara naam", "single ho?", "coffee pe chalogi")
#   off_topic  politics, recipes, stocks, homework, fuel price, challan, PUC,
#              driving lessons, competitors
#   filler     "hmm hmm", "umm", "ok ok": no question at all
_EMERGENCY_RE = re.compile(
    r"\b(ghayal|ghayel|ghaayal|zakhmi|zakhm|injur\w*|hurt|bleed\w*|khoon|ambulance|hospital|behosh|unconscious|"
    r"chot\s+(?:lag|aa|aayi|aai|lagi|hai)\w*|(?:aadmi|insaan|koi|someone|person)\s+(?:mar|died)\w*|maut|"
    r"aag\s+lag\w*|fire\s+(?:in|lag\w*)|on\s+fire|caught\s+fire|jal\s+rahi\s+hai\s+gaadi)\b", re.I)
_PERSONAL_RE = re.compile(
    r"\b(?:"
    # about Neha herself / flirting: the model answers ("Main Neha hoon, ACR se"), never a saved answer
    r"(?:tumhara|tumhari|tera|teri|aapka|apka|your|ur)\s+(?:naam|name|umar|umr|age|ghar|husband|boyfriend)|"
    r"what(?:'s|\s+is)\s+your\s+name|who\s+are\s+you|tum\s+kaun|aap\s+kaun\s+ho|ladki|girl|(?:are\s+you|tum|aap|kya)\s+single|single\s+(?:ho|hai\s+kya)|married|shaadi|"
    r"shadi|girlfriend|boyfriend|gf|bf|date\s+pe|on\s+a\s+date|coffee|dinner|movie|pyaar|pyar|love\s+you|i\s+love|"
    r"cute|sundar|beautiful|sexy|hot\s+ho|kiss|chalogi|chalegi\s+kya|milogi|robot|chatbot|are\s+you\s+(?:ai|a\s+bot|human|real)"
    r")\b", re.I)
_OFF_TOPIC_RE = re.compile(
    r"\b(?:"
    # general off-topic
    r"politics?|political|election|chunav|modi|rahul\s+gandhi|bjp|congress|kejriwal|government|sarkar|"
    r"recipe|biryani|khana\s+(?:bana\w*|kaise)|cook\w*|stocks|stock\s+(?:tips?|market|price|kharid\w*|buy\w*)|which\s+stock|share\s+market|sensex|nifty|crypto|bitcoin|"
    r"invest\w*|trading|homework|assignment|exam|cricket|ipl|weather|mausam|joke|chutkula|song|gaana|shayari|"
    r"(?:petrol|diesel|cng|fuel)\s+(?:ka\s+|ki\s+|ke\s+)?(?:price|prices|rate|rates|bhav|bhaav|daam|keemat|kitne)|"
    r"(?:petrol|diesel|cng)\s+pump|challan|e-?challan|traffic\s+(?:police|fine)|puc|pollution\s+(?:certificate|check|test)|"
    r"driving\s+(?:sikh\w*|seekh\w*|lesson\w*|school|class\w*|classes|course|training)|"
    r"(?:learn|teach\w*)\s+(?:me\s+)?(?:to\s+)?driv\w*|"
    # competitors / aggregators (the model compares politely; a saved answer cannot)
    r"go\s?mechanic|gomechanics|pitstop|carnation|mycarhelpline|cars24|spinny|cardekho|carwale|mechanic24|"
    r"bosch\s+car\s+service|mahindra\s+first\s+choice|mfcs"
    r")\b", re.I)
_FILLER = re.compile(r"^(?:h+m+|h+u+m+|u+m+|u+h+|a+h+|o+h+|e+r+m*|a+a+|o+k+|okay|ok+ay|acha|achha|accha|haan?|han|ji|"
                     r"theek|thik|hai|right|yes|no|nahi|sure|wait|ruko|sun|suno|hello|hi)$")


_HUM = re.compile(r"^(?:h+m+|h+u+m+|u+m+|u+h+|a+h+|o+h+|e+r+m*|a+a+)$")


def is_hum(text: str) -> bool:
    """Only thinking sounds ("hmm hmm", "umm", "uh"): unlike "haan" / "ok" they answer nothing either."""
    words = _TOKEN.findall(unicodedata.normalize("NFKC", (text or "").lower()))
    return bool(words) and all(_HUM.match(w) for w in words)


def guard(text: str) -> str | None:
    """'emergency' | 'personal' | 'off_topic' | 'filler' when no saved answer and no service page may answer the turn, else None.
    Also used by llm/intents.py (the meaning matcher) so both instant paths refuse the same turns."""
    t = unicodedata.normalize("NFKC", (text or "").lower())
    if _EMERGENCY_RE.search(t):
        return "emergency"
    if _PERSONAL_RE.search(t):
        return "personal"
    if _OFF_TOPIC_RE.search(t):
        return "off_topic"
    words = _TOKEN.findall(t)
    if words and all(_FILLER.match(w) for w in words):
        return "filler"
    return None


# ---------------------------------------------------------------------------- answers
# A first line that is a note about the call, not something Neha can say to a customer
_NOT_AN_ANSWER = re.compile(r"\b(agent|agents|advisor) (ne|customer|workshop)|nahi bataya|not (given|provided|stated)|"
                            r"call mein nahi|^call note|customer ne|agent ne", re.I)
# An answer that says a booking / appointment HAS BEEN made. The fast path answers a question; it never books
# (2026-11-28 QA: "Do you do wheel alignment?" got "An appointment is booked for wheel alignment..."). Such a
# Hinglish answer drops the row; such an English line drops only the English line (the model answers in English).
_CLAIMS_BOOKING = re.compile(
    r"\b(appointment|booking|slot|request)s?\s+(is|are|has been|have been|was|got)\s+(now\s+)?"
    r"(booked|confirmed|scheduled|fixed|reserved|registered|done|made)\b|"
    r"\b(booked|scheduled|reserved)\s+(for|on|at)\b|\b(i|we)\s*(have|'ve)\s+(booked|scheduled|reserved)\b|"
    r"\b(booking|appointment|slot)\s+(ho|kar\s+d[iy]+a?|kar\s+li|confirm\s+ho|fix\s+ho|book\s+ho)\s*(gay[ai]|gai|gaya|diya|di|li|hai)\b|"
    r"\bbook\s+(ho\s+)?(gay[ai]|gai|gaya)\b|\bbook\s+kar\s+(di|diya|li|liya)\s+(gay[ai]\s+)?hai\b|"
    r"\b(appointment|booking|slot)\s+book\s+kiya\s+(jata|gaya|ja\s+chuka)\b", re.I)


@dataclass
class Row:
    url: str
    questions: list[str]
    answer: str          # Roman Hinglish, Neha's own words
    answer_en: str       # English line of the same answer ('' when the note has none)


@dataclass
class Match:
    row: Row
    score: float
    margin: float
    kind: str            # "exact" | "tfidf"
    ms: float

    def text(self, language: str) -> str:
        if language == "english" and self.row.answer_en:
            return self.row.answer_en
        return self.row.answer


# the words that say WHAT is asked about a topic; a stored question without the customer's one answers something else
# 2026-11-28 QA round 3: a named centre or coating is also what is asked: "noida wala center kahan" must land on a
# phrasing that names Noida, "ceramic coating vs wax" on one that names wax (it got the PPF-vs-ceramic answer)
_CHANGE_WORD = re.compile(r"^(?:change\w*|badal\w*|badl\w*|update\w*|galat\w*|new|naya|nay[ai])$")
_NUMBER_WORDS = frozenset(("number", "mobile", "phone", "contact"))


def _changes_number(toks: list[str]) -> bool:
    return bool(_NUMBER_WORDS & set(toks)) and any(_CHANGE_WORD.match(t) for t in toks)


KEY_WORDS = frozenset("kharcha payment time warranty kaha pickup insurance claim cashless discount offer sunday "
                      "khula documents estimate noida okhla motinagar gurgaon wax ppf teflon".split())


class FastPath:
    """Built once from the knowledge base's Q&A rows; read-only afterwards, so lookups need no lock."""

    # accepted only above both (measured on held-out phrasings, see tools/eval_fastpath.py; 2026-11-14 on 802 rows:
    # 0.75/0.12 answers ~48 % of the held-out questions, ~98 % pick the same question, 0 of 16 never-answer turns)
    # 2026-11-28 re-measured on 638 rows with guard() + unknown-word length + intent-word check: 0.75/0.12 was
    # precision 84.0 % / coverage 49.9 % before; 0.70/0.16 now gives 88.3 % / 47.7 %, 0 never-answer violations
    # (unknown words lower every score, so 0.70 is stricter than the old 0.75 on turns we don't know)
    MIN_SCORE = float(os.getenv("HUMAN_BOT_FAST_MIN", "0.70"))
    MIN_MARGIN = float(os.getenv("HUMAN_BOT_FAST_MARGIN", "0.16"))
    MIN_TOKENS = 2           # one content word ("warranty") is too little to pick one of 802 answers
    # 2026-11-28 QA: a word the index has never seen used to drop out of the query, so "tumhara naam kya hai" was
    # scored on "naam" alone (0.77 -> the insurance-documents answer). Unknown words now count in the query's length
    # at this share of the median idf: a turn that is mostly about something else scores low.
    UNKNOWN_WEIGHT = float(os.getenv("HUMAN_BOT_FAST_UNKNOWN", "0.6"))

    def __init__(self, rows: list[Row]) -> None:
        self.rows = [r if not (r.answer_en and (_CLAIMS_BOOKING.search(r.answer_en) or _NOT_AN_ANSWER.search(r.answer_en)))
                     else Row(r.url, r.questions, r.answer, "")
                     for r in rows if r.answer and not _NOT_AN_ANSWER.search(r.answer)
                     and not _CLAIMS_BOOKING.search(r.answer)]
        self.exact: dict[str, int] = {}
        self.key_rows: dict[str, set[int]] = {}                  # phrasing -> every row that has it (popularity)
        self.vecs: list[tuple[int, dict[str, float]]] = []      # (row index, unit tf-idf vector) per question variant
        self.vkeys: list[frozenset[str]] = []                    # the intent words of each variant (KEY_WORDS)
        self.vchange: list[bool] = []                            # the variant is about changing a phone number
        self.postings: dict[str, list[int]] = {}                 # token -> variant indices
        df: dict[str, int] = {}
        variants: list[tuple[int, list[str]]] = []
        for ri, r in enumerate(self.rows):
            for q in r.questions:
                toks = normalise(q)
                if len(toks) < 1:
                    continue
                self.exact.setdefault(key_of(toks), ri)
                self.key_rows.setdefault(key_of(toks), set()).add(ri)
                variants.append((ri, toks))
                for tok in set(toks):
                    df[tok] = df.get(tok, 0) + 1
        n = max(1, len(variants))
        self.idf = {tok: math.log(1 + n / c) for tok, c in df.items()}
        _ids = sorted(self.idf.values())
        # the car model token is rare in the questions, so its idf would outweigh what is asked ("meri gaadi Creta
        # hai" scored 0.85 on "What does the Swift service include?"): it weighs like a quarter-percentile word
        if "carmodel" in self.idf and _ids:
            self.idf["carmodel"] = min(self.idf["carmodel"], _ids[len(_ids) // 4])
        self.unknown_idf = (_ids[len(_ids) // 2] if _ids else 1.0) * self.UNKNOWN_WEIGHT
        for vi, (ri, toks) in enumerate(variants):
            vec = self._vec(toks)
            self.vecs.append((ri, vec))
            self.vkeys.append(frozenset(t for t in toks if t in KEY_WORDS))
            self.vchange.append(_changes_number(toks))
            for tok in vec:
                self.postings.setdefault(tok, []).append(vi)
        # answer vectors: many rows are the same question from different calls with differently worded answers;
        # two rows whose answers are this close say the same thing (used for the margin and by the evaluation)
        adf: dict[str, int] = {}
        atoks = [normalise(r.answer) for r in self.rows]
        for toks in atoks:
            for tok in set(toks):
                adf[tok] = adf.get(tok, 0) + 1
        self._aidf = {t: math.log(1 + len(self.rows) / c) for t, c in adf.items()}
        self.avecs = [self._unit({t: toks.count(t) * self._aidf[t] for t in set(toks)}) for toks in atoks]
        # the domain filter holds the QUESTION vocabulary only: answers are full of generic words ("today", "best")
        self.domain = BloomFilter(len(self.idf) + 64, fp=0.01)
        for w in self.idf:
            self.domain.add(w)

    @staticmethod
    def _unit(v: dict[str, float]) -> dict[str, float]:
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def popular(self, n: int) -> list[Row]:
        """The answers customers ask for most, approximated by how many calls produced the same phrasing; each is
        the row the exact map returns for that phrasing, so warming its audio serves the live answer."""
        out: list[Row] = []
        seen: set[int] = set()
        for key, rs in sorted(self.key_rows.items(), key=lambda kv: len(kv[1]), reverse=True):
            ri = self.exact[key]
            if ri not in seen:
                seen.add(ri)
                out.append(self.rows[ri])
            if len(out) >= n:
                break
        return out

    SAME_ANSWER = 0.45

    def same_answer(self, a: int, b: int) -> bool:
        if self.rows[a].answer == self.rows[b].answer:
            return True
        va, vb = self.avecs[a], self.avecs[b]
        return sum(w * vb.get(t, 0.0) for t, w in va.items()) >= self.SAME_ANSWER

    def _vec(self, toks: list[str]) -> dict[str, float]:
        tf: dict[str, float] = {}
        for t in toks:
            tf[t] = tf.get(t, 0.0) + 1.0
        v = {t: c * self.idf.get(t, 0.0) for t, c in tf.items() if self.idf.get(t, 0.0) > 0}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    # ------------------------------------------------------------------ queries
    def in_domain(self, text: str) -> bool:
        """False when no word of the turn is car / workshop vocabulary (Bloom: no false negatives)."""
        return any(t in self.domain for t in normalise(text))

    def match(self, text: str) -> Match | None:
        t0 = time.perf_counter()
        if not text or guard(text):          # hurt / off-topic / personal / filler: never a saved answer
            return None
        if _DEVANAGARI.search(text):
            text = to_roman(text)            # every Devanagari word known, or the model answers
            if not text:
                return None
        toks = normalise(text)
        if not toks or is_follow_up(text):   # no topic word: the answer depends on the conversation -> the model
            return None
        if not set(toks) - _CAR_ONLY:          # "meri gaadi Creta hai": tells the car, asks nothing
            return None
        # an exact stored question wins even when it is one content word: "What are your timings?" normalises to
        # "timings" and fell under MIN_TOKENS, so it waited 5 s on the LLM (2026-11-25 latency)
        ri = self.exact.get(key_of(toks))
        if ri is not None:
            return Match(self.rows[ri], 1.0, 1.0, "exact", (time.perf_counter() - t0) * 1000)
        if len(toks) < self.MIN_TOKENS:
            return None
        if not any(t in self.domain for t in toks):     # bloom: no question word of ours at all -> not a FAQ
            return None
        q = self._vec(toks)
        if not q:
            return None
        # unknown words lengthen the query: q is unit over known words, so scale every cosine by known / total norm
        known = math.sqrt(sum((self.idf.get(t, 0.0)) ** 2 for t in toks if self.idf.get(t, 0.0) > 0))
        unk = math.sqrt(sum(1 for t in toks if self.idf.get(t, 0.0) <= 0)) * self.unknown_idf
        scale = known / math.sqrt(known * known + unk * unk) if known else 0.0
        qkeys = frozenset(t for t in toks if t in KEY_WORDS)
        qchange = any(_CHANGE_WORD.match(t) for t in toks)
        best: dict[int, float] = {}                  # row -> best cosine over its variants
        seen: set[int] = set()
        for tok in q:
            for vi in self.postings.get(tok, ()):
                if vi in seen:
                    continue
                seen.add(vi)
                ri, v = self.vecs[vi]
                # the question's intent word (price / time / warranty / payment / where...) must be in the stored
                # phrasing: "service ka kharcha kitna" never lands on "which workshop is nearest" (paraphrase QA)
                if qkeys and not qkeys <= self.vkeys[vi]:
                    continue
                # "aapka phone number kya hai?" got "naya mobile number bata dijiye... booking update" (2026-11-30 QA):
                # a "change my number" row needs a change word in the question too
                if self.vchange[vi] and not qchange:
                    continue
                s = sum(w * v.get(t, 0.0) for t, w in q.items()) * scale
                if s > best.get(ri, 0.0):
                    best[ri] = s
        if not best:
            return None
        ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
        top_ri, top = ranked[0]
        # the runner-up only counts when it says something else (the same question from several calls)
        second = next((s for ri, s in ranked[1:12] if not self.same_answer(ri, top_ri)), 0.0)
        ms = (time.perf_counter() - t0) * 1000
        if top >= self.MIN_SCORE and top - second >= self.MIN_MARGIN:
            return Match(self.rows[top_ri], top, top - second, "tfidf", ms)
        return None


# ---------------------------------------------------------------------------- loading from the kb service
_FAST: FastPath | None = None
_LOCK = threading.Lock()
STATUS: dict = {"rows": 0, "loaded_at": None, "error": None, "load_ms": None}


def rows_from_json(data: dict) -> list[Row]:
    return [Row(r.get("url", ""), list(r.get("questions") or []), (r.get("answer") or "").strip(),
                (r.get("answer_en") or "").strip())
            for r in data.get("rows") or [] if not r.get("held")]     # held = waiting for the owner, never spoken


# The last good row set, kept on disk (human_bot/data is git-ignored: the rows come from private call notes). A start-up
# used to wait on the kb, and a busy or cold kb (21 s wake, 2026-11-30) timed the 20 s fetch out: "[fast] not loaded
# (TimeoutError)", every turn to the model. Now the snapshot answers from the first second and the kb refreshes it.
SNAPSHOT = os.getenv("HUMAN_BOT_FAST_SNAPSHOT") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fastpath_rows.json")


def _install(fp: FastPath, t0: float, source: str) -> FastPath:
    global _FAST
    with _LOCK:
        _FAST = fp
    STATUS.update(rows=len(fp.rows), loaded_at=time.time(), error=None, source=source,
                  load_ms=round((time.perf_counter() - t0) * 1000))
    print(f"[fast] {len(fp.rows)} answers indexed from {source} in {STATUS['load_ms']} ms "
          f"(bloom {fp.domain.m} bits, k={fp.domain.k})", file=sys.stderr, flush=True)
    return fp


def load_snapshot(path: str | None = None) -> FastPath | None:
    """The rows the kb gave last time, from disk (no network). None when there is no usable snapshot."""
    t0 = time.perf_counter()
    try:
        with open(path or SNAPSHOT, encoding="utf-8") as f:
            rows = rows_from_json(json.load(f))
        return _install(FastPath(rows), t0, "snapshot") if rows else None
    except FileNotFoundError:
        return None
    except Exception as ex:  # noqa: BLE001
        print(f"[fast] snapshot unreadable ({type(ex).__name__}: {str(ex)[:120]})", file=sys.stderr, flush=True)
        return None


def _save_snapshot(data: dict, path: str | None = None) -> None:
    path = path or SNAPSHOT
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"rows": data.get("rows") or []}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError as ex:
        print(f"[fast] snapshot not saved ({ex})", file=sys.stderr, flush=True)


def load(kb_url: str, website_id: str, admin_key: str = "", timeout: float = 60.0,
         snapshot: str | None = None) -> FastPath | None:
    """Fetch the Q&A rows and build the index. Never raises: no fast path just means every turn uses the model.
    A failed fetch keeps whatever index is already installed (the snapshot)."""
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(f"{kb_url.rstrip('/')}/api/knowledge/faq?" + urllib.parse.urlencode({"website": website_id}),
                                     headers={"x-api-key": admin_key} if admin_key else {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        # This endpoint is for private customer-call Q&A only. Public website_qa records are
        # searched through /api/knowledge/search and must never enter this deterministic fast path.
        safe_data = {"rows": [r for r in data.get("rows") or []
                              if str(r.get("url") or "").startswith("qa://")]}
        rows = rows_from_json(safe_data)
        if not rows and _FAST is not None:
            raise ValueError("kb returned no private call-QA rows; keeping the current index")
        fp = _install(FastPath(rows), t0, "kb")
        if rows:
            _save_snapshot(safe_data, snapshot)
        return fp
    except Exception as ex:  # noqa: BLE001
        STATUS["error"] = f"{type(ex).__name__}: {ex}"[:200]
        tail = "keeping the snapshot index" if _FAST is not None else "every turn goes to the model until a retry loads it"
        print(f"[fast] kb fetch failed ({STATUS['error']}); {tail}", file=sys.stderr, flush=True)
        return None


def get() -> FastPath | None:
    return _FAST


def start(kb_url: str, website_id: str, admin_key: str = "", refresh_s: float = 1800.0) -> None:
    """Install the disk snapshot now (instant answers from the first turn), then load from the kb in the background
    (it may still be waking: retried at 2, 4, 8 ... 60 s) and refresh every refresh_s."""
    def loop():
        load_snapshot()
        delay = 2.0
        while True:
            ok = load(kb_url, website_id, admin_key) is not None
            time.sleep(refresh_s if ok else delay)
            delay = 2.0 if ok else min(delay * 2, 60.0)
    threading.Thread(target=loop, daemon=True, name="fastpath").start()
