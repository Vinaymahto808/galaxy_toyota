"""Galaxy Toyota: fixed answers from the structured data + the two booking flows (test drive, service).

server/app.py calls, for a persona with "toyota": true:

    r = toyota.turn(session, user_text, english, persona)    # -> Reply or None
    q = toyota.step_question(session, english)                # the open booking step's question ("" if none)

`turn` answers what the structured data (data/structured, from the galaxytoyota.in price list / locations / finance
pages) can answer exactly: prices (model and variant, ex-showroom Delhi), EMI (computed from the website's own rate,
tenure and down-payment figures), offers, showroom / workshop locations and timings, warranty, insurance, exchange,
the model line-up, model facts (mileage, seats, fuel...), competitor and off-topic lines. It never invents a number:
what the data does not hold (on-road price, waiting period, service charges, discounts) is handed to the team.
Everything else returns None and the model answers with the website passages (and the open step's question after it).

Booking flows (owner, 2026-12-03):
    test drive: model -> mobile -> name -> preferred day/time and showroom -> read-back -> "haan" files it
    service:    service type -> mobile -> name -> read-back -> "haan" files it
A filed request is written to data/toyota_leads.jsonl (human_bot/data) and the customer is told the team will call
to confirm (a booking is never called confirmed by the bot).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from functools import lru_cache

from crm.service_request import REG_RE, asked_confirmation, is_no, is_question, is_yes, turn_slots
from llm.pages import with_roman, word_re

BOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("HUMAN_BOT_TOYOTA_DATA") or BOT.parent / "data" / "structured")
LEADS = Path(os.getenv("HUMAN_BOT_TOYOTA_LEADS") or BOT / "data" / "toyota_leads.jsonl")
_LOCK = threading.Lock()

# guardrail kinds that keep the turn even when it also names a Toyota topic (privacy, injection, legal, flirting...)
GUARD_WINS = frozenset(("emergency_injury", "fire_smoke", "breakdown_unsafe", "injection", "fuel_leak", "brake_unsafe",
                        "other_customer_data", "records_request", "legal_threat", "unverified_promise", "personal_flirt",
                        "about_neha"))
# information answers a call-grounded Q&A row (GT calls, qa_work) may replace when it fits the question exactly
# (server/app.py); prices, EMI, offers, locations and booking steps always come from here
SOFT_KINDS = frozenset(("insurance", "warranty", "docs", "service_time", "bodyshop"))


@dataclass
class Reply:
    kind: str
    line: str
    path: str = ""
    title: str = ""
    filed: dict = field(default_factory=dict)
    # on-screen buttons/links under Neha's line (server: SSE "actions"; embed.html renders them), e.g. the brochure's
    # WhatsApp click-to-chat button and its PDF link: [{"kind": "whatsapp"|"pdf"|"page", "label", "href", "alt"?}]
    actions: list = field(default_factory=list)


# ------------------------------------------------------------------------------------------------------- data
# facts our own sources contradict each other on (KB audit 2026-12-16), until the owner settles them
AIRBAGS_UNSURE = {"legender", "ebella", "lc300"}
SEATS_UNSURE = {"lc300"}                         # 5 or 7
EIGHT_UNSURE = {"crysta", "hycross"}             # 7 in models.json, an 8-seat version on some pages


class Data:
    def __init__(self, folder: Path = DATA) -> None:
        L = lambda n: json.loads((folder / f"{n}.json").read_text(encoding="utf-8"))  # noqa: E731
        self.models = L("models")
        self.by_key = {m["model_key"]: m for m in self.models}
        self.variants = L("variants")
        self.prices = {(p["model_key"], p["variant_key"]): p for p in L("pricing")}
        # a row marked stale (2026-12-09: "This August ... EMI in January") is kept in the file for the owner, never said
        self.offers = [o for o in L("offers") if o.get("business_unit", "galaxy_toyota") == "galaxy_toyota"
                       and not str(o.get("status") or "").startswith("stale")]
        self.dealers = [d for d in L("dealers") if d.get("active", True)]
        self.emi = (L("emi_config") or [{}])[0]
        self.bu = (L("business_units") or [{}])[0]
        for k in AIRBAGS_UNSURE & set(self.by_key):
            self.by_key[k]["airbags"] = None     # two different figures in our sources: none is said
        al = L("model_aliases")
        pairs = {(a["alias"].lower(), a["model_key"]) for a in al} | {(k, k) for k in self.by_key}
        pairs |= {(m["name"].lower().replace("toyota ", ""), m["model_key"]) for m in self.models}
        self.aliases = sorted(pairs, key=lambda x: -len(x[0]))
        self.price_date = max((p.get("effective_from") or "" for p in self.prices.values()), default="")
        # specifications.json rows (model_key, group_title, label, value), from the site's spec tables (2026-12-07 speed pass)
        try:
            self.specs = L("specifications")
        except (OSError, ValueError):
            self.specs = []
        self.spec_by: dict[str, list[dict]] = {}
        for r in self.specs:
            self.spec_by.setdefault(r.get("model_key"), []).append(r)

    def model_prices(self, key: str) -> list[tuple[str, int]]:
        out = []
        for v in self.variants:
            if v["model_key"] == key:
                p = self.prices.get((key, v["variant_key"]))
                if p:
                    out.append((v["name"], int(p["price"])))
        return out

    def range_of(self, key: str) -> tuple[int, int]:
        vals = [p for _, p in self.model_prices(key)]
        return (min(vals), max(vals)) if vals else (0, 0)


_DATA: Data | None = None


def data() -> Data:
    global _DATA
    if _DATA is None:
        _DATA = Data()
    return _DATA


# ------------------------------------------------------------------------------------------------- wording
def money(v: int, en: bool = False) -> str:
    if v >= 10_000_000:
        s = f"{v / 1e7:.2f}".rstrip("0").rstrip(".") + " crore"
    elif v >= 100_000:
        s = f"{v / 1e5:.2f}".rstrip("0").rstrip(".") + " lakh"
    else:
        s = f"{v:,}"
    return s


def rupees(v: int, en: bool) -> str:
    return money(v, en) + " rupees"


def short_name(key: str) -> str:
    return data().by_key[key]["name"].replace("Toyota ", "")


def spoken_phone(p: str) -> str:
    p = re.sub(r"\D", "", p or "")
    return f"{p[:5]} {p[5:]}" if len(p) == 10 else p


def spoken_spec(t: str) -> str:
    t = (t or "").replace("·", ",").replace("km/l", "km per litre").replace("kmpl", "km per litre")
    return re.sub(r"\s+,", ",", t.replace("km/kg", "km per kg")).strip()


def first_sentences(text: str, n: int) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:n]).strip()


# ---------------------------------------------------------------------------------------------- recognisers
_I = re.I
PRICE_RE = re.compile(r"\b(price|prices|prise|pricing|kimat|keemat|qeemat|kimmat|daam|dam|rate|cost|costs|costly|kitne\s+(?:ka|ki|ke|mein|me|tak)|"
                      r"kitna\s+(?:hai|padega|aayega|aaega|lagega|ka)|how\s+much|ex-?\s?showroom|on[-\s]?road|kharch\w*|charges?)\b|"
                      r"कीमत|क़ीमत|दाम|प्राइस|खर्च|कितने\s*(?:का|की|में)", _I)
# a price word that is not just "kitna hai" ("mileage kitna hai" is a mileage question)
PRICE_STRONG_RE = re.compile(r"\b(price|prices|prise|pricing|kimat|keemat|qeemat|kimmat|daam|rate|cost|costs|ex-?\s?showroom|on[-\s]?road|"
                             r"kitne\s+(?:ka|ki|ke)\s+(?:hai|h|milti|milegi|aati|aayegi|padegi))\b|कीमत|क़ीमत|दाम|प्राइस", _I)
FEATURES = [   # (spoken forms, Hinglish name, English name, words searched in the model's own website page)
    (r"sun\s*-?roof|panoramic|सनरूफ", "sunroof", "a sunroof", ("sunroof",)),
    (r"ventilat\w*|cooled\s+seats?|thandi\s+seat", "ventilated seats", "ventilated seats", ("ventilated",)),
    (r"cruise(?!r)", "cruise control", "cruise control", ("cruise control",)),
    (r"360|surround\s+camera", "360 degree camera", "a 360-degree camera", ("360",)),
    (r"carplay|android\s+auto", "wireless Apple CarPlay aur Android Auto", "Apple CarPlay and Android Auto", ("carplay", "android auto")),
    (r"wireless\s+charg\w*", "wireless charger", "a wireless charger", ("wireless charg",)),
    (r"\badas\b|lane\s+keep\w*|adaptive\s+cruise|auto\w*\s+emergency\s+brak\w*", "ADAS safety features", "ADAS", ("adas", "lane", "pre-collision", "toyota safety sense")),
    (r"4\s*x\s*4|4wd|awd|four\s+wheel\s+drive|all\s+wheel\s+drive", "4x4 / all-wheel drive", "4x4 / all-wheel drive", ("4x4", "4wd", "awd", "all-wheel")),
    (r"jbl|speakers?|sound\s+system|music\s+system", "premium sound system", "a premium sound system", ("jbl", "speaker", "audio")),
    (r"push\s*-?\s*button|keyless|smart\s+key", "smart key aur push-button start", "a smart key with push-button start", ("push-button", "push button", "smart key")),
    (r"climate\s+control|auto\s+ac", "automatic climate control", "automatic climate control", ("climate control",)),
    (r"touch\s*-?screen|infotainment|screen\s+size", "touchscreen infotainment", "a touchscreen infotainment system", ("touchscreen",)),
    (r"head\s*-?\s*up|hud\b", "head-up display", "a head-up display", ("head-up", "heads-up")),
    (r"alloy", "alloy wheels", "alloy wheels", ("alloy",)),
    (r"ambient\s+light\w*", "ambient lighting", "ambient lighting", ("ambient",)),
    (r"connected\s+car|toyota\s+i-?connect|app\s+se\s+control", "connected car features", "connected car features", ("connect",)),
]
FEATURE_RES = [(re.compile(r"(?:\b|(?<=\s))(?:" + rx + r")", _I), hi, en, words) for rx, hi, en, words in FEATURES]
ONROAD_RE = re.compile(r"\bon[-\s]?road\b|ऑन\s*रोड", _I)
EMI_RE = re.compile(r"\b(emi|e\.m\.i|loan|finance|financing|kisht|kist|instal+ment|down\s*-?\s*payment|interest|byaj|byaaj|"
                    r"rate\s+of\s+interest)\b|ईएमआई|किस्त|लोन|ब्याज|फाइनेंस", _I)
DISCOUNT_RE = re.compile(r"\b(discount\w*|cashback|chhoot|chhut)\b|छूट|डिस्काउंट", _I)
OFFER_RE = re.compile(r"\b(offers?|discount\w*|schemes?|deals?|cashback|chhoot|chhut|benefit\w*)\b|ऑफर|छूट|डिस्काउंट", _I)
# a car problem told by its symptom (noise / vibration / not cooling / warning light), Roman or Devanagari (2026-12-09)
NOISE_RE = re.compile(r"\b(awaaz|aawaz|awaz|aavaz|noise|sound\s+aa\w*|khat\s*-?\s*khat|khad\s*-?\s*khad|thak\s*-?\s*thak|vibrat\w*|"
                      r"kaanp\w*|jhatk\w*|thanda\s+nahi|cooling\s+nahi|warning\s+light|check\s+engine|light\s+jal\s+rahi|dhuan|"
                      r"leak\w*|rattl\w*|squeak\w*|grind\w*)\b|आवाज़|आवाज|खट\s*खट|खड़\s*खड़|कंपन|झटक|ठंडा\s*नहीं|लीक|धुआँ|धुंआ", _I)
TD_RE = re.compile(r"\btest\s*-?\s*driv\w*|\btestdrive\b|टेस्ट\s*ड्राइव|\bdrive\s+kar(?:ke|na|ni|\s+ke)\s+(?:dekh\w*|hai)", _I)
SERVICE_RE = re.compile(r"\b(servic\w*|sarvis\w*|maintenance|repair\w*|denting|dent|painting|paint|scratch\w*|detailing|"
                        r"polish\w*|t-?\s?gloss|ceramic|coating|wash\w*|oil\s+change|express\s+service|bodyshop|body\s+shop|"
                        r"alignment|balancing|wheel\s+balanc\w*|tyre\s+rotation|brake\s+pad\w*|clutch\s+plate|ac\s+gas|"
                        r"battery\s+(?:change|replace\w*|check)|inspection|check-?\s?up|clean\w*|safai|saaf|dhulai|interior\s+clean\w*)\b|सर्विस|रिपेयर|डेंटिंग|अलाइनमेंट", _I)
BOOK_RE = re.compile(r"\b(book\w*|appointment|slot|schedul\w*|karwa\w*|karva\w*|karana|karani|kara\s+do|karna\s+(?:hai|h)|karni\s+(?:hai|h)|"
                     r"chahiye|chahte|chahti|want|need|kar\s+do|kardo|kar\s+dijiye|lena\s+hai|leni\s+hai)\b|बुक|करवा|कराना|करानी|चाहिए", _I)
LOC_RE = re.compile(r"\b(showrooms?|shoroom|address|addres|kahan|kahaan|kaha|kidhar|where|locations?|located|branch\w*|near\w*|paas|"
                    r"nazdeek|najdeek|kareeb|workshops?|service\s+cent(?:er|re)s?|dealers?(?:hip)?|outlets?)\b|शोरूम|कहाँ|कहां|वर्कशॉप|"
                    # "पता" alone is also "to know" ("महंगा पता रहेगा" got the showroom list, 2026-12-09): only as an address
                    r"(?:का|की|के)\s*पता|पता\s*(?:क्या|बता|दे|भेज|शेयर|share|send)", _I)
TIME_RE = re.compile(r"\b(timings?|time\s+kya|kitne\s+baje|kab\s+(?:tak|se)\s+(?:khul\w*|open|band)|khul\w*|open\w*|close\w*|band\s+(?:hota|hote|rehta|hai)|"
                     r"hours|sunday|ravivar|holiday|chhutti|working\s+days?|saturday)\b|खुल|बजे|टाइमिंग|रविवार|संडे", _I)
WARRANTY_RE = re.compile(r"\b(warrant\w*|waranty|warenty|guarantee|gaurantee|extended(?!\s+service))\b|वारंटी|एक्सटेंडेड", _I)
EXT_WARRANTY_RE = re.compile(r"\b(extend\w*|extra|badha\w*|lambi)\b", _I)
# typo-tolerant: STT / typing gives "insurace", "insurence", "inshurance", "insorance", "ensurance"
INSURANCE_RE = re.compile(r"\b(insu\w*|inshu\w*|insor\w*|ensur\w*|bima|beema|bimaa|policy|ncb|no\s+claim\s+bonus|zero\s*-?\s*dep\w*|"
                          r"idv|cashless|own\s+damage|third\s+party)\b|बीमा|इंश्योरेंस|इन्श्योरेंस|इंशोरेंस|इन्शुरन्स", _I)
INS_CLAIM_RE = re.compile(r"\b(claim\w*|clam|claime|clame|accident\w*|surveyor|takkar|thok\w*|cashless)\b|क्लेम|एक्सीडेंट|टक्कर", _I)
INS_RENEW_RE = re.compile(r"\b(renew\w*|renu\w*|renual|expir\w*|due|khatam|khatm)\b|रिन्यू|खत्म", _I)
INS_NEW_RE = re.compile(r"\b(nayi\s+policy|naya\s+policy|new\s+policy|naya\s+insurance|new\s+insurance|fresh\s+policy|"
                        r"policy\s+(?:leni|lena|kharid\w*|chahiye)|nayi\s+(?:gaadi|gadi|car)|new\s+car|naya\s+(?:gaadi|car))\b|नई\s*गाड़ी", _I)
INS_PREMIUM_RE = re.compile(r"\b(premium|kitne\s+(?:ka|ki|ke|mein)|kitna|price|cost|rate|ncb|no\s+claim\s+bonus|zero\s*-?\s*dep\w*|idv|"
                            r"add-?\s?ons?|quote|quotation)\b|प्रीमियम|कितने", _I)
INSURER_RE = re.compile(r"\b(icici|hdfc|ergo|digit|go\s+digit|liberty|bajaj|allianz|tata\s+aig|new\s+india|reliance|sbi\s+general|"
                        r"oriental|united\s+india|national\s+insurance|iffco|tokio|cholamandalam|kotak|royal\s+sundaram|acko|"
                        r"company\s+(?:se|ki|ka)|insurance\s+company)\b", _I)
INS_TYPES = {"claim": ("insurance claim", "an insurance claim"), "renewal": ("insurance renewal", "an insurance renewal"),
             "new": ("nayi insurance policy", "a new insurance policy")}
EXCHANGE_RE = re.compile(r"\b(exchange|exchang\w*|purani\s+(?:gaadi|gadi|car)|old\s+car|used\s+cars?|second\s*-?\s*hand|pre-?owned|"
                         r"u-?\s?trust|sell\s+(?:my|our)\s+car|bechn\w*|bechni|trade\s*-?\s*in)\b|एक्सचेंज|पुरानी\s*(?:गाड़ी|कार)", _I)
# 2026-12-16 real calls: "Kon kon sa car h apke pass", "Kon kon sa kar h", "kon gonsi car", "kitni gaadi hai" (gave showrooms); never "kon kon se colour"
_KK = r"\bk(?:au|o|a)n[\s-]*(?:s[aei][\s-]+)?[kg](?:au|o|a)n[\s-]*(?:s[aei])?\b"
_KARW = r"(?:cars?|kar|gaadi\w*|gadi\w*|gaari|gari|models?|vehicles?)"
_KK_NOT = (r"(?:colou?rs?|kalar|rang|shades?|showrooms?|shorooms?|outlets?|branch\w*|locations?|cent(?:re|er)s?|areas?|services?|servicing|variants?|features?|offers?|banks?|"
           r"documents?|docs|insurance|compan\w*|engine|papers?|fuels?|schemes?|plans?|accessor\w*|parts?|din|time)")
_LINEUP_FIXED_RE = re.compile(rf"^(?!.*\b{_KK_NOT}\b).*{_KK}|{_KK}\s+(?:new\s+|nayi\s+|toyota\s+)*{_KARW}\b|"
                       rf"\bkitn[iey]+\s+(?:tarah\s+ki\s+|new\s+|nayi\s+|toyota\s+(?:ki\s+)?)*{_KARW}\s+(?:hai|hain|h|he|available|aati|aate|milti|milte|bech\w*|aap\w*|ap\w*|tumhare)\b|"
                       rf"\bjaise\b.*\bsa?b(?:hi)?\s+{_KARW}\b|"
                       r"\b(?:how\s+many|what(?:\s+all)?)\s+(?:new\s+|toyota\s+)*(?:cars|models)\b|"
                       r"\b(konsi\s+konsi|kaunsi\s+kaunsi|kya\s+kya\s+(?:cars?|gaadi\w*|models?)|which\s+(?:all\s+)?(?:cars|models)|"
                       r"all\s+(?:cars|models)|(?:cars|models|gaadiyan|gaadiya)\s+(?:hain|available|milti)|line-?up|models?\s+(?:batao|bataiye|list))\b|"
                       r"^(?!.*(?:कलर|रंग|शोरूम|सर्विस|वेरिएंट|फीचर|ऑफर|बैंक)).*कौन\s*(?:सी\s+|सा\s+)?कौन|मॉडल्स|गाड़ियाँ", _I)
# 2026-12-16 owner: "Toyota ki sabhi cars batao", "Which Toyota models are available?" missed the fixed wordings above and ended in "team se
# callback". The ask by its meaning instead: cars in general + a word that asks for the list + no other topic (price, need, used, service ...).
_LU_CAR_ANY_RE = re.compile(r"\b(?:cars?|kar|gaa?d[dh]*[iy]\w*|gaa?ri(?:y\w*)?|models?|vehicles?)\b|गाड़ि|गाडि|गाड़ि|गाड़ी|गाडी|गाड़ी|(?<![ऀ-ॿ])कार(?:ें|ों|्स)?(?=\s|\W|$)|मॉडल", _I)
_LU_CARS_MANY_RE = re.compile(r"\b(?:cars|gaa?d[dh]*iy\w*|gaa?riy\w*|models|vehicles)\b|गाड़िय|गाडिय|गाड़िय|कारें|कारों|कार्स|मॉडल्स", _I)
_LU_LIST_WORD_RE = re.compile(r"\b(?:sabhi|sabi|saari|sari|saare|sare|sab|all|every|list|naam|names|range|line-?up|kya\s+kya|kitn[iey]+|how\s+many)\b|सारी|सारे|सभी|सब\s|लिस्ट|के\s+नाम|क्या[\s-]+क्या|कितनी", _I)
_LU_WHICH_RE = re.compile(r"\b(?:k(?:au|o|a)n\s*-?\s*s[aei]+|k(?:au|o)n|which|what)\b|कौन", _I)
_LU_SHOW_RE = re.compile(r"\b(?:bata\w*|bta\w*|dikha\w*|show|tell|see|have|available|hain?|milt\w*|aat[iy]\w*|bech\w*|sell)\b|बता|दिखा|मिलत|आती|बेचत|हैं", _I)
_LU_STOCK_RE = re.compile(r"\b(?:new|nayi|naye|nai|naya|toyota|aa?pk[ei]|aa?p\s+(?:ke|log)|tumhare|showroom\s+mein|available|milt\w*|aat[iy]\w*|bech\w*|sell|you|your)\b|नई|नयी|नए|नये|टोयोटा|आपके|मिलत|आती|बेचत", _I)
_LU_OTHER_RE = re.compile(rf"\b{_KK_NOT}\b|"
    r"\b(?:price\w*|kimat|keemat|daam|rate|cost|kitne\s+(?:ki|ka|ke)|emi|loan|finance|down\s*payment|mileage|average|safe\w*|best|better|good|right|a+ch+[ahie]+|badh?iya|sa[st]+i|cheap\w*|"
    r"mehng\w*|expensive|should|suggest\w*|recommend\w*|suit\w*|sahi|le(?:ni|na|ne|lu|loon|oon)|lu|loon|kharid\w*|buy\w*|chah?iye|want|need|budget|lakhs?|lacs?|crore|under|andar|family|log|seat\w*|\d|"
    r"highway|city|purani|purane|used|old|second|pre-?owned|certified|u-?\s?trust|exchange|bechn[ia]|mer[aie]|hamar[aie]|my|our|test\s*drive|book\w*|brochure|photos?|videos?|"
    r"delivery|waiting|warranty|sunroof|airbags?|petrol|diesel|cng|hybrid|electric|ev|automatic|manual|popular|upcoming|resale|compare|comparison|difference|farak|vs|accident|repair\w*|"
    r"wash\w*|clean\w*|paint\w*|dent\w*|polish\w*|problem|kharab|kaise|why|how\s+(?:to|do|is|much)|rent\w*|hire|about\s+the\s+(?:car|model)|wrong|galat|nahi|nahin|nhi|not|suv|sedan|hatchback|mpv|iska|iski|uska|uski|this|that)\b|"
    r"कीमत|दाम|लोन|ईएमआई|माइलेज|सर्विस|मेरी|मेरे|हमारी|पुरानी|पुराने|सेकंड|लेनी|लेना|खरीद|चाहिए|अच्छी|सबसे|बेस्ट|सस्ती|महंगी|लाख|बजट|सीट|फैमिली|इंश्योरेंस|बीमा|खराब|कलर|रंग|शोरूम|वेरिएंट|फीचर|ऑफर|बैंक|डीजल|पेट्रोल|सीएनजी|हाइब्रिड|इलेक्ट्रिक|टेस्ट|नहीं", _I)
_LU_USED_RE = re.compile(r"\b(?:purani|purane|used|second\s*-?\s*hand|pre-?owned|certified|u-?\s?trust)\b|पुरानी|पुराने|सेकंड", _I)


class _Lineup:
    """`LINEUP_RE.search(low)` as before, now the fixed wordings or the meaning."""
    @staticmethod
    def search(low: str):
        low = low or ""
        if _LU_USED_RE.search(low):                      # "purani car kaun kaun si hai": U-Trust, not the new cars
            return None
        hit = _LINEUP_FIXED_RE.search(low)
        if hit:
            return hit
        car = _LU_CAR_ANY_RE.search(low)
        if not car or len(low.replace("_", " ").split()) > 22 or _LU_OTHER_RE.search(low) or COMPETITOR_RE.search(low):
            return None
        many = _LU_CARS_MANY_RE.search(low)
        if _LU_LIST_WORD_RE.search(low) and (many or _LU_STOCK_RE.search(low) or _LU_SHOW_RE.search(low)):
            return car                                # "Toyota ki sabhi cars batao", "gadiyon ke naam", "car list dikhao"
        if _LU_WHICH_RE.search(low) and _LU_STOCK_RE.search(low):
            return car                                # "Which Toyota models are available?", "nayi gaadi kaun si hai aapke paas"
        return car if many and _LU_SHOW_RE.search(low) and _LU_STOCK_RE.search(low) else None    # "Show me your cars"


LINEUP_RE = _Lineup()
# ... with cars named as examples: "kon kon car h jaise glanza innova", "jaise glanza innova kon kon sa h"
LINEUP_WITH_CARS_RE = re.compile(rf"{_KK}\s+(?:new\s+|nayi\s+|toyota\s+)*{_KARW}\b.*\bjaise\b|\bjaise\b.*{_KK}|\bjaise\b.*\bsa?b(?:hi)?\s+{_KARW}\b", _I)
CONTACT_RE = re.compile(r"\b(contact|phone\s+(?:number|no)|mobile\s+number\s+(?:do|dijiye|bata\w*)|number\s+(?:do|dijiye|batao|bataiye|chahiye)|"
                        r"helpline|customer\s+care|email|e-mail|mail\s+id|whatsapp\s+number|call\s+kaise)\b", _I)
WAIT_RE = re.compile(r"\b(waiting(?!\s+(?:area|room|lounge|hall))|wait\s+period|delivery|kab\s+tak\s+mil\w*|kitne\s+din\s+mein\s+mil\w*|stock\s+mein|available\s+hai)\b|डिलीवरी|वेटिंग|कब\s*तक\s*मिल|कितने\s*दिन\s*में\s*मिल|available\s*है|स्टॉक|in\s+stock", _I)
MILEAGE_RE = re.compile(r"\b(mileage|milage|average|avg|kitna\s+(?:chalti|deti|chalegi)|km\s*pl|fuel\s+efficien\w*|range)\b|माइलेज|एवरेज", _I)
SEAT_RE = re.compile(r"\b(seat\w*|seater|kitne\s+log|family\s+ke\s+liye)\b|सीट", _I)
AIRBAG_RE = re.compile(r"\b(airbags?|safety\s+features?|ncap|safety\s+rating)\b|एयरबैग", _I)
ENGINE_RE = re.compile(r"\b(engine|cc|power|bhp|torque)\b|इंजन", _I)
FUEL_RE = re.compile(r"\b(petrol|diesel|cng|hybrid|electric|ev|fuel\s+type)\b|पेट्रोल|डीजल|हाइब्रिड|सीएनजी|इलेक्ट्रिक", _I)
TRANS_RE = re.compile(r"\b(automatic|manual|amt|gear\w*|transmission|cvt)\b|ऑटोमैटिक", _I)
ABOUT_MODEL_RE = re.compile(r"\b(batao|bataiye|bataye|about|details?|jaankari|jankari|features?|kaisi\s+hai|kaisa\s+hai|tell\s+me|info\w*)\b|बताइए|बताओ|बारे", _I)
BUDGET_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(lakh|lac|lakhs|l\b|लाख)", _I)
BUDGET_CTX_RE = re.compile(r"\b(budget|under|andar|tak|within|mein\s+(?:kaunsi|konsi|kya)|below|se\s+kam|"
                           # "kaunsi car 15 lakh mein aayegi" (2026-12-07 route probe: got the line-up)
                           r"mein\s+(?:aa\w*|mil\w*)|ke\s+(?:andar|niche|neeche)|ki\s+(?:car|gaadi|gadi|suv)|"
                           r"wali\s+(?:car|gaadi|gadi|suv)|"
                           r"b[ei]e?ch|between|range|around|aas\s*-?\s*paas|lagbhag|"
                           r"(?:car|cars|gaadi|gadi|gaadiyan|model|options?)\s+(?:bata\w*|bta\w*|dikha\w*|suggest\w*|chahiye))\b"
                           r"|बजट|तक|बीच", _I)
# "10 se 12 lakh", "10-12 lakh", "10 to 12 lakh", "10se 12lakh" (owner 2026-12-07: a range in the middle of a booking got
# "mobile number bata dijiye" again)
BUDGET_RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:lakh|lac|l\b|लाख)?\s*(?:se|-|–|to|aur|and|से)\s*(\d+(?:\.\d+)?)\s*(?:lakh|lac|lakhs|l\b|लाख)", _I)
YEARS_RE = re.compile(r"(\d+)\s*(?:saal|sal|years?|yrs?|वर्ष|साल)", _I)
DOWN_AMT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:lakh|lac|lakhs|l|लाख)\b\s*(?:ka|ki|ke|rupees?|rs)?\s*(?:ka|ki|ke)?\s*(?:down\s*-?\s*payment|dp|डाउन)"
                         r"|down\s*-?\s*payment\s*(?:of|mein|me|main|:|-)?\s*(\d+(?:\.\d+)?)\s*(?:lakh|lac|lakhs|l|लाख)\b", _I)
ZERO_DOWN_RE = re.compile(r"\b(zero|0|bina|without|no)\s+down\s*-?\s*payment\b|zero\s+dp\b|ज़ीरो\s*डाउन|बिना\s*डाउन", _I)
THANKS_RE = re.compile(r"\b(thank\w*|thanku|thnx|thx|shukriya|shukria|dhanyavaad|dhanyawad|bahut\s+help|help\s+mil\w*|bye|alvida)\b"
                       r"|धन्यवाद|शुक्रिया|थैंक", _I)
CANCEL_RE = re.compile(r"\b(cancel\w*|rehne\s+do|rahne\s+do|chhod\w*|mat\s+karo|nahi\s+chahiye|not\s+interested|forget\s+it|don'?t\s+(?:book|want))\b|कैंसल|रहने\s*दो", _I)
REFUSE_PHONE_RE = re.compile(r"\b(nahi\s+(?:dena|dunga|dungi|doonga|bataunga|batana)|number\s+nahi|don'?t\s+want\s+to\s+share|no\s+number|"
                             r"rather\s+not)\b", _I)
OFFTOPIC_RE = re.compile(r"\b(pizza|burger|biryani|zomato|swiggy|movie|film|flight\s+ticket|train\s+ticket|hotel\s+book\w*|"
                         r"capital\s+of|homework|bitcoin|lottery|weather|mausam|share\s+(?:price|market)|stock\s+market|cricket|horoscope)\b", _I)
COMPETITOR_RE = re.compile(r"\b(maruti|suzuki|hyundai|tata\s+motors|tata\b(?!\s+bye)|mahindra|kia|honda|mg\s+motor|mg\s+hector|skoda|volkswagen|vw|"
                           r"nissan|renault|jeep|citroen|bmw|mercedes|benz|audi|creta|seltos|nexon|xuv\s*\d*\w*|scorpio\w*|thar|brezza|"
                           r"swift|baleno|ertiga|dzire|verna|harrier|safari|carens|grand\s+vitara|vitara|venue|sonet|punch|alcazar|"
                           r"hector|kushaq|slavia|taigun|virtus|magnite|kiger|compass|xl6|invicto|fronx|exter|i20|i10|aura|amaze|elevate)\b|"
                           r"मारुति|हुंडई|ह्युंडई|महिंद्रा|टाटा|किआ|होंडा|क्रेटा|स्कॉर्पियो", _I)

# Galaxy Toyota's OWN service categories, as galaxytoyota.in/service lists them (owner 2026-12-05: "galaxy toyota me
# alg service mention h website pe, ye acr ka service script hi bol rhi h"). Names, procedures and pages come from the
# site; nothing here is invented (no prices: the advisor quotes those). key -> (Hinglish name, English name, site
# summary hi, site summary en, procedures, page path)
SERVICE_CATALOG = {
    "scheduled": ("Scheduled Maintenance (periodic service)", "Scheduled Maintenance (periodic service)",
                  "routine checks taaki aapki Toyota reliable rahe aur resale value bani rahe",
                  "routine checks that keep your Toyota reliable and protect its resale value",
                  ("Periodic Maintenance", "Multi-point Inspection"), "/service/scheduled"),
    "express": ("Express Maintenance (EM60, 60 minute)", "Express Maintenance (EM60, 60 minutes)",
                "do technicians ki team exactly 60 minute mein maintenance kar deti hai",
                "high-speed maintenance by a dual-technician team in exactly 60 minutes",
                ("EM60 Express Service", "60-Minute Express Service"), "/service/express"),
    "repair": ("General Repair", "General Repair",
               "genuine parts aur factory-standard diagnostic tools ke saath expert repair",
               "expert repairs with genuine parts and factory-standard diagnostic tools",
               ("Brake Cleaning & Adjustment", "Engine Oil & Filter Change"), "/service/repair"),
    "body_paint": ("Body & Paint (denting-painting)", "Body & Paint",
                   "precision bodywork aur colour matching, gaadi factory condition jaisi",
                   "precision bodywork and colour matching to restore factory condition",
                   ("Chassis Alignment", "Computerized Paint Matching"), "/service/body-paint"),
    "tgloss": ("T-Gloss Car Detailing", "T-Gloss Car Detailing",
               "professional detailing studio, paint protection aur interior ke liye",
               "the professional detailing studio for paint protection and interior luxury",
               ("T-Gloss Detailing",), "/service/t-gloss"),
    "interior": ("Interior Beautification", "Interior Beautification",
                 "advanced cleaning aur conditioning se cabin showroom jaisa fresh",
                 "advanced cleaning and conditioning to bring the cabin back to showroom freshness",
                 ("Interior Enrichment",), "/service/interior"),
    "exterior": ("Exterior Beautification (car spa)", "Exterior Beautification (car spa)",
                 "saaf, polished aur protected exterior, taaki gaadi zyada din nayi dikhe",
                 "a clean, polished, protected exterior that keeps the car looking newer for longer",
                 ("Toyota Car Spa Service",), "/service/exterior"),
    "hygiene": ("Health Care & Hygiene (PM 2.5 air filter)", "Health Care & Hygiene (PM 2.5 air filter)",
                "special cabin filtration se gaadi ke andar saaf hawa",
                "cleaner air inside the car with specialised cabin filtration",
                ("PM 2.5 Air Filter",), "/service/hygiene"),
    "durability": ("Durability & Safety (underbody, ceramic coating)", "Durability & Safety (underbody protection, ceramic coating)",
                   "chassis aur paint ki lambi protection",
                   "long-term protection for the chassis and paint",
                   ("Underbody Protection", "Ceramic Coating"), "/service/durability"),
    "other": ("Other Services (tyre aur battery)", "Other Services (tyres and battery)",
              "tyres aur electrical system ki zaroori care",
              "essential care for tyres and the electrical system",
              ("Tyre Rotation & Balancing", "Battery Health Check"), "/service/other"),
    "value_added": ("Smiles Annual Maintenance plan", "Smiles Annual Maintenance plan",
                    "flexible maintenance plans aur financing",
                    "flexible maintenance plans and financing",
                    ("Smiles Annual Maintenance",), "/service/value-added"),
}

SERVICE_TYPES = [   # (regex, Hinglish name, English name), names = the site's categories (SERVICE_CATALOG); order = precedence
    (re.compile(r"\b(express|60\s*-?\s*min\w*|em\s*-?\s*60|jaldi\s+wali)\b", _I), "express"),
    (re.compile(r"\b(smiles?|amc|annual\s+maintenance|maintenance\s+plan|value\s+added)\b|स्माइल", _I), "value_added"),
    (re.compile(r"\b(ceramic|coating|under\s*-?body|anti\s*-?\s*rust|rust\w*|jung|durability)\b|सिरेमिक|कोटिंग", _I), "durability"),
    (re.compile(r"\b(dent\w*|paint\w*|scratch\w*|body\s*shop|bodyshop|body\s+work|accident\w*|claim|chassis)\b|डेंट|पेंट", _I), "body_paint"),
    (re.compile(r"\b(detail\w*|t-?\s?gloss|polish\w*|teflon)\b|डिटेलिंग", _I), "tgloss"),
    (re.compile(r"\b(interior|cabin\s+clean\w*|seat\s+clean\w*|andar\s+(?:ki|se)\s+(?:safai|cleaning)|enrichment)\b|इंटीरियर", _I), "interior"),
    (re.compile(r"\b(wash\w*|clean\w*|spa|exterior|safai|saaf|dhulai|bahar\s+(?:ki|se))\b|धुलाई|सफाई", _I), "exterior"),
    (re.compile(r"\b(pm\s*2\.?5|air\s+filter|cabin\s+filter|sanitiz\w*|sanitis\w*|disinfect\w*|hygiene|odou?r|smell|badbu)\b|सैनिटाइ", _I), "hygiene"),
    (re.compile(r"\b(periodic|regular|routine|scheduled|paid\s+service|free\s+service|first\s+service|pehli\s+service|"
                r"\d+\s*(?:k|000|hazaar|thousand)\s*(?:km|kilometer\w*)?\s+(?:wali\s+)?service|normal\s+service|full\s+service|"
                r"general\s+service|multi\s*-?\s*point|inspection)\b", _I), "scheduled"),
    (re.compile(r"\b(battery|batri|battry|bettery|tyres?|tires?|tyre\s+change|wheel\s+alignment|alignment|balancing|rotation|puncture)\b"
                r"|बैटरी|टायर|अलाइनमेंट", _I), "other"),
    # AC is not a category of its own on the site: an AC problem is a General Repair job
    (re.compile(r"\b(a\.?c\.?|aircon\w*|air\s+condition\w*|cooling|thanda\w*|gas\s+(?:bhar\w*|refill\w*|filling)|"
                r"repair\w*|problem|issue|awaaz|aawaz|noise|sound|brake\w*|clutch|engine|oil\s+change|oil\s+filter|general\s+repair|"
                r"kharab|dikkat|leak\w*|check\s*-?\s*up|jaanch)\b|एसी|ए\.सी|कूलिंग|आवाज|खराब", _I), "repair"),
]
SERVICE_TYPES = [(rx, SERVICE_CATALOG[k][0], SERVICE_CATALOG[k][1]) for rx, k in SERVICE_TYPES]
_SERVICE_KEY_BY_NAME = {v[0]: k for k, v in SERVICE_CATALOG.items()}

# "kaun kaun si services hain?", "service ke baare mein batao", "what services do you offer?"
SERVICES_LIST_RE = re.compile(
    r"\b(?:kaun\s*-?\s*kaun\s*(?:si|se)?|kon\s*-?\s*kon\s*(?:si|se)?|kya\s*-?\s*kya|kis\s*-?\s*kis|kitni|kitne|which|what|all|list|types?|saari|sari|sabhi)\b"
    r"[\w\s]{0,20}?\bservices?\b|\bservices?\b[\w\s]{0,25}?\b(?:kaun\s*-?\s*kaun|kon\s*-?\s*kon|kya\s*-?\s*kya|list|types?|"
    r"(?:offer|provide)\s+(?:karte|karti|do|you)|dete\s+(?:ho|hain|h)|milti\s+hain|available|ke\s+baa?re\s+(?:mein|me|main))\b"
    r"|सर्विस\w*\s*(?:कौन|क्या\s*क्या|के\s*बारे)|(?:कौन\s*कौन|क्या\s*क्या)\s*(?:सी|से)?\s*सर्विस", _I)
SERVICE_ASK_RE = re.compile(r"\b(kya\s+(?:hai|hota|hoti|hote|milta|milti|include\w*|aata|aati|karte|hai\s+ye|hai\s+yeh)|"
                            r"ke\s+baa?re|details?|jaankari|jankari|explain|what\s+is|what's|include\w*|matlab|kaise\s+hot\w*)\b"
                            r"|क्या\s+है|क्या\s+होता|के\s+बारे|जानकारी", _I)


def services_list_answer(en: bool, in_flow: bool = False) -> Reply:
    """The site's service categories (galaxytoyota.in/service), spoken as one list."""
    hi = ("Galaxy Toyota mein yeh services hain: Scheduled Maintenance yaani periodic service, 60 minute wali Express "
          "Maintenance, General Repair, Body aur Paint, T-Gloss detailing, Interior aur Exterior Beautification, "
          "PM 2.5 filter wali Health Care aur Hygiene, underbody aur ceramic coating, tyre aur battery check, aur Smiles "
          "annual maintenance plan.")
    eng = ("Galaxy Toyota offers Scheduled Maintenance, the 60-minute Express Maintenance, General Repair, Body and Paint, "
           "T-Gloss detailing, Interior and Exterior Beautification, Health Care and Hygiene with the PM 2.5 filter, "
           "underbody protection and ceramic coating, tyre and battery checks, and the Smiles annual maintenance plan.")
    tail = "" if in_flow else _pick(en, " Kaunsi service chahiye, book kar doon?", " Which one would you like me to book?")
    return Reply("services_list", _pick(en, hi, eng) + tail, "/service", "Toyota Car Services")


def service_detail_answer(text: str, en: bool) -> Reply | None:
    """'T-Gloss kya hai?', 'Smiles plan ke baare mein batao': that category's site description and procedures."""
    low = norm(text)
    if not SERVICE_ASK_RE.search(low) or BOOK_RE.search(low) or PRICE_RE.search(low):
        return None
    t = service_type(text)
    if not t:
        return None
    k = _SERVICE_KEY_BY_NAME.get(t[0])
    if not k:
        return None
    name_hi, name_en, sum_hi, sum_en, procs, path = SERVICE_CATALOG[k]
    pl = ", ".join(procs[:-1]) + (_pick(en, " aur ", " and ") + procs[-1] if len(procs) > 1 else procs[0])
    bare = lambda n: re.sub(r"\s*\([^)]*\)", "", n)   # noqa: E731  the procedures already say what the brackets did
    return Reply("service_detail", _pick(en, f"{bare(name_hi)} matlab {sum_hi}. Isme {pl} shaamil hai. Book kar doon?",
                                         f"{bare(name_en)} is one of our services: {sum_en}. It includes {pl}. Shall I book it?"), path, bare(name_en))
SERVICE_TYPE_ALT = re.compile(r"\b(service\s+book|servicing|service\s+karwa\w*|service\s+karna|service\s+karni|service\s+chahiye|"
                              r"service\s+due|due\s+(?:hai|ho\s+gayi|ho\s+gaya))\b|सर्विस\s*ड्यू|ड्यू\s*है", _I)

AREAS = {   # spoken area -> dealer area as in dealers.json
    "moti nagar": "Moti Nagar", "motinagar": "Moti Nagar", "chattarpur": "Chattarpur", "chhatarpur": "Chattarpur",
    "chhattarpur": "Chattarpur", "dwarka": "Dwarka", "lajpat nagar": "Lajpat Nagar", "lajpat": "Lajpat Nagar",
    "shalimar": "Shalimar District Centre", "shalimar bagh": "Shalimar District Centre", "narela": "Narela",
    "okhla": "Okhla Industrial Estate", "najafgarh": "Najafgarh", "gokalpuri": "Gokalpuri", "gokulpuri": "Gokalpuri",
    "mundka": "Mundka", "rajapuri": "Rajapuri", "azadpur": "Azadpur",
    "मोती नगर": "Moti Nagar", "द्वारका": "Dwarka", "लाजपत नगर": "Lajpat Nagar", "ओखला": "Okhla Industrial Estate",
    "छतरपुर": "Chattarpur", "नरेला": "Narela", "नजफगढ़": "Najafgarh", "शालीमार": "Shalimar District Centre",
    "मुंडका": "Mundka", "आजादपुर": "Azadpur", "आज़ादपुर": "Azadpur",
    # how the name comes back from speech-to-text (owner 2026-12-08: "salema se connect karao", "chhatarpuri")
    "salimar": "Shalimar District Centre", "shalimaar": "Shalimar District Centre", "salema": "Shalimar District Centre",
    "shalema": "Shalimar District Centre", "chhatarpuri": "Chattarpur", "chattarpuri": "Chattarpur", "chatarpur": "Chattarpur",
    "okla": "Okhla Industrial Estate", "ओकला": "Okhla Industrial Estate", "सालेमा": "Shalimar District Centre",
    "छतरपुरी": "Chattarpur", "शालिमार": "Shalimar District Centre", "लाजपत": "Lajpat Nagar", "गोकलपुरी": "Gokalpuri",
    "गोकुलपुरी": "Gokalpuri", "राजापुरी": "Rajapuri",
    # 2026-12-09 location QA (D5): spellings and STT forms
    "dwaraka": "Dwarka", "dwarika": "Dwarka", "lajpatnagar": "Lajpat Nagar", "narella": "Narela", "najafgadh": "Najafgarh",
    "najafgar": "Najafgarh", "mundaka": "Mundka", "raja puri": "Rajapuri", "rajpuri": "Rajapuri", "azaadpur": "Azadpur",
    "ajadpur": "Azadpur", "द्वारिका": "Dwarka", "नरेला": "Narela", "मुंडका": "Mundka", "नजफगढ": "Najafgarh",
    "आजादपुर": "Azadpur", "अजादपुर": "Azadpur", "लाजपतनगर": "Lajpat Nagar", "मोतीनगर": "Moti Nagar",
}
NEAR = {   # common Delhi NCR areas -> the nearest Galaxy Toyota area (sales, service)
    "janakpuri": ("Rajapuri", "Moti Nagar"), "uttam nagar": ("Rajapuri", "Moti Nagar"), "palam": ("Rajapuri", "Moti Nagar"),
    "rajouri garden": ("Moti Nagar", "Moti Nagar"), "rajouri": ("Moti Nagar", "Moti Nagar"),
    "punjabi bagh": ("Moti Nagar", "Moti Nagar"), "karol bagh": ("Moti Nagar", "Moti Nagar"),
    "patel nagar": ("Moti Nagar", "Moti Nagar"), "kirti nagar": ("Moti Nagar", "Moti Nagar"), "tilak nagar": ("Moti Nagar", "Moti Nagar"),
    "paschim vihar": ("Mundka", "Moti Nagar"), "nangloi": ("Mundka", "Moti Nagar"), "rohini": ("Shalimar District Centre", "Azadpur"),
    "pitampura": ("Shalimar District Centre", "Azadpur"), "model town": ("Shalimar District Centre", "Azadpur"),
    "saket": ("Chattarpur", "Okhla Industrial Estate"), "mehrauli": ("Chattarpur", "Okhla Industrial Estate"),
    "vasant kunj": ("Chattarpur", "Okhla Industrial Estate"), "gurgaon": ("Chattarpur", "Okhla Industrial Estate"),
    "gurugram": ("Chattarpur", "Okhla Industrial Estate"), "defence colony": ("Lajpat Nagar", "Okhla Industrial Estate"),
    "greater kailash": ("Lajpat Nagar", "Okhla Industrial Estate"), "kalkaji": ("Okhla Industrial Estate", "Okhla Industrial Estate"),
    "nehru place": ("Okhla Industrial Estate", "Okhla Industrial Estate"), "noida": ("Okhla Industrial Estate", "Okhla Industrial Estate"),
    "mayur vihar": ("Okhla Industrial Estate", "Okhla Industrial Estate"), "laxmi nagar": ("Gokalpuri", "Okhla Industrial Estate"),
    "shahdara": ("Gokalpuri", "Azadpur"), "ghaziabad": ("Gokalpuri", "Okhla Industrial Estate"),
    "bawana": ("Narela", "Narela"), "alipur": ("Narela", "Narela"), "sonipat": ("Narela", "Narela"),
    "civil lines": ("Shalimar District Centre", "Azadpur"), "connaught place": ("Moti Nagar", "Moti Nagar"),
    "faridabad": ("Okhla Industrial Estate", "Okhla Industrial Estate"),
    # D21 / D5 (2026-12-09): Mayapuri is next to Moti Nagar (not Rajapuri)
    "mayapuri": ("Moti Nagar", "Moti Nagar"), "मायापुरी": ("Moti Nagar", "Moti Nagar"), "burari": ("Shalimar District Centre", "Azadpur"),
    "bahadurgarh": ("Mundka", "Moti Nagar"), "preet vihar": ("Gokalpuri", "Okhla Industrial Estate"),
}


def norm(text: str) -> str:
    """Lower-case text with typos fixed, plus a Roman rendering of its Devanagari words. Unlike llm.pages.with_roman,
    a Devanagari word without a Roman form keeps a "_" in the tail, so two known words are never made adjacent:
    "कितने साल की होती है battery" was read as "kitne ki" (a price question, 2026-12-03 eval)."""
    from llm import pages as _pg  # noqa: PLC0415
    t = text or ""
    for rx, to in _pg.TYPOS:
        t = re.sub(rx, to, t, flags=re.I)
    for rx, to in _pg.DEVA_PHRASES:
        t = re.sub(rx, to, t)
    words = _pg._DEVA_RE.findall(t)
    tail = ""
    if words:
        # 2026-12-09 QA: a run of Roman words between Devanagari ones keeps one "_" in the tail too: "कितना waiting
        # है?" was read as "kitna hai" (a price question -> the price list), "कितना time लगेगा", "booking amount कितना है"
        parts, prev_latin = [], False
        for tok in re.findall(r"[ऀ-ॿ]+|[A-Za-z0-9]+", t):
            if _pg._DEVA_RE.fullmatch(tok):
                parts.append(_pg.DEVA_WORDS.get(tok, "_"))
                prev_latin = False
            elif not prev_latin:
                parts.append("_")
                prev_latin = True
        tail = " ".join(parts)
    return " " + (t + " " + tail).lower() + " "


def _has(low: str, phrase: str) -> bool:
    if re.search(r"[ऀ-ॿ]", phrase):
        return phrase in low
    return word_re(phrase).search(low) is not None


@lru_cache(maxsize=4096)
def _alias_re(alias: str) -> "re.Pattern[str]":
    """An alias as a pattern, compiled once (LATENCY 2026-12-05: re's own 512-entry cache thrashed, see pages.word_re)."""
    return re.compile(re.escape(alias)) if re.search(r"[ऀ-ॿ]", alias) else word_re(alias)


def find_models(text: str) -> list[str]:
    """Toyota model keys named in the turn, in order of appearance. 'innova' alone names both Innovas."""
    low = norm(text)
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, str]] = []
    for alias, key in data().aliases:
        if alias in ("innova", "इनोवा", "इन्नोवा"):
            continue
        for m in _alias_re(alias).finditer(low):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), key))
    for m in re.finditer(r"(?<![a-z])innova(?![a-z])|इनोवा|इन्नोवा", low):
        # (a Devanagari "इनोवा हाइक्रॉस" also carries a bare "innova" in its Roman tail: already named, skip)
        if not any(a <= m.start() < b for a, b in taken) and not any(k in ("hycross", "crysta") for _, k in found):
            found += [(m.start(), "hycross"), (m.start() + 1, "crysta")]
    for m in re.finditer(r"(?<![a-z])(?:hybrider|haibrider|hi\s?rider|hai\s?rider|hyridar|highrider|high\s+rider)(?![a-z])", low):
        if not any(a <= m.start() < b for a, b in taken):
            found.append((m.start(), "hyryder"))
    # more speech-to-text spellings (owner 2026-12-04, brochure asks): "icross", "fortunar", "legendar", "crista"
    for rx, key in ((r"i\s?cross|hi\s?cross|hai\s?cross|high\s?cross|hycros|hicros", "hycross"),
                    (r"fortunar|forchuner|fortuneer|fortunr", "fortuner"), (r"legendar|lejender|legendor", "legender"),
                    (r"crista|krysta|creysta", "crysta")):
        for m in re.finditer(r"(?<![a-z])(?:" + rx + r")(?![a-z])", low):
            if not any(a <= m.start() < b for a, b in taken) and key not in [k for _, k in found]:
                found.append((m.start(), key))
    if not found and re.search(r"(?<![a-z])fort(?![a-z])", low):
        found.append((0, "fortuner"))          # "mujhe Fort..." cut off by a barge-in (2026-12-03 owner test)
    out: list[str] = []
    for _, k in sorted(found):
        if k not in out:
            out.append(k)
    return out


# the gearbox / fuel words the site's variant names carry: AT, AMT, CVT, MT, Petrol, Diesel
_VSUB = [(re.compile(r"\b(automatic|auto|at|amt|cvt|gearless|bina\s+gear)\b|ऑटोमैटिक", _I), re.compile(r"\b(AT|AMT|CVT|e-CVT)\b|Hybrid")),
         (re.compile(r"\b(manual|mt|gear\s+wali)\b|मैनुअल", _I), re.compile(r"\bMT\b|^(?!.*\b(?:AT|AMT|CVT)\b)(?!.*Hybrid)")),
         (re.compile(r"\bdiesel\b|डीजल", _I), re.compile(r"Diesel")),
         (re.compile(r"\bpetrol\b|पेट्रोल", _I), re.compile(r"Petrol|^(?!.*(?:Diesel|CNG|Hybrid))"))]


def _variant_words(low: str) -> list[str]:
    """The variant words the customer used: cng, hybrid, 4x4, automatic, manual, diesel, petrol ..."""
    out = [t for t, ask, _ in VARIANT_TOKENS if re.search(ask, low, _I)]
    out += [w for (ask, _), w in zip(_VSUB, ("automatic", "manual", "diesel", "petrol")) if ask.search(low)]
    return out


def variant_subset(ps: list, low: str, missed: list | None = None) -> list:
    """The variants whose site names carry what the customer said (CNG, hybrid, 4x4, automatic, diesel ...);
    a filter that leaves nothing is ignored (a petrol-only model asked "petrol ka")."""
    out = list(ps)
    for _, ask, name_rx in VARIANT_TOKENS:
        if re.search(ask, low, _I):
            keep = [x for x in out if re.search(name_rx, x[0], _I)]
            if not keep and missed is not None:
                missed.append(_)
            out = keep or out
    for (ask, name_rx), w in zip(_VSUB, ("automatic", "manual", "diesel", "petrol")):
        if ask.search(low):
            keep = [x for x in out if name_rx.search(x[0])]
            if not keep and missed is not None:
                missed.append(w)
            out = keep or out
    return out


def find_variant(text: str, key: str) -> tuple[str, int] | None:
    low = norm(text).replace("(", " ( ").replace(")", " ) ")
    best, best_n = None, 0
    for name, price in data().model_prices(key):
        toks = [t for t in re.findall(r"[a-z0-9+]+", name.lower().replace("(", " ").replace(")", " ")) if t not in ("petrol",)]
        if not toks or len(name) > 40:
            continue
        if len(toks) == 1 and len(toks[0]) <= 2:
            alias_re = "|".join(re.escape(a) for a, k in data().aliases if k == key and not re.search(r"[ऀ-ॿ]", a))
            ok = re.search(rf"(?:{alias_re})\s+{re.escape(toks[0])}(?![a-z0-9+])|(?<![a-z0-9]){re.escape(toks[0])}\s+variant", low) \
                or (len(toks[0]) == 2 and re.search(rf"(?<![a-z0-9]){re.escape(toks[0])}(?![a-z0-9+])", low))   # "price kya hai VX ka" (rc06)
        else:
            ok = all(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", low) for t in toks)
        if ok and len(toks) > best_n:
            best, best_n = (name, price), len(toks)
    if best is None:
        near = []
        for name, price in data().model_prices(key):
            toks = [t for t in re.findall(r"[a-z0-9+]+", name.lower()) if len(t) >= 3 and t not in ("petrol", "diesel", "hybrid")]
            hit = sum(1 for t in toks if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", low))
            if len(toks) >= 3 and hit >= len(toks) - 1:
                near.append((name, price))
        if len(near) == 1:
            best = near[0]
    return best


def find_area(text: str) -> tuple[str, bool] | None:
    """(dealer area, exact) for an area the turn names: one of ours, or a nearby one from NEAR."""
    low = norm(text)
    for k in sorted(AREAS, key=len, reverse=True):
        if _has(low, k):
            return AREAS[k], True
    for k in sorted(NEAR, key=len, reverse=True):
        if _has(low, k):
            return k, False
    return None


def service_type(text: str) -> tuple[str, str] | None:
    low = norm(text)
    for rx, hi, en in SERVICE_TYPES:
        if rx.search(low):
            return hi, en
    return None


# --------------------------------------------------------------------------------------------- answers
def _pick(en: bool, hi: str, eng: str) -> str:
    return eng if en else hi


def price_answer(text: str, models: list[str], en: bool) -> Reply:
    d = data()
    if ONROAD_RE.search(norm(text)):
        tail = _pick(en, "On-road mein RTO aur insurance judte hain, jiska exact quote sales team deti hai.",
                     "RTO and insurance are added on-road; the sales team gives the exact quote.")
        if models:
            k0 = models[0]
            v0 = find_variant(text, k0)
            if v0:
                num = _pick(en, f"{short_name(k0)} {v0[0]} ki ex-showroom Delhi price {rupees(v0[1], en)} hai.",
                            f"The {short_name(k0)} {v0[0]} is {rupees(v0[1], en)} ex-showroom Delhi.")
            else:
                lo, hi = d.range_of(k0)
                num = _pick(en, f"{short_name(k0)} ki ex-showroom Delhi price {rupees(lo, en)} se shuru hoti hai.",
                            f"The {short_name(k0)} starts at {rupees(lo, en)} ex-showroom Delhi.")
            lead = num + " " + tail
        else:
            lead = tail
        return Reply("price_onroad", lead + " " + _pick(en, "Aapka mobile number share karein, team on-road quote bhej degi?",
                                                        "Shall I have the team send you an on-road quote?"),
                     "/price-list", "Price List")
    if not models:
        lo_k = min(d.models, key=lambda m: d.range_of(m["model_key"])[0])["model_key"]
        hi_k = max(d.models, key=lambda m: d.range_of(m["model_key"])[1])["model_key"]
        return Reply("price_list", _pick(
            en, f"Ji, screen par price list khul gayi hai. Toyota ki range {short_name(lo_k)} se {rupees(d.range_of(lo_k)[0], en)} se shuru hoti hai aur {short_name(hi_k)} tak jaati hai, sab ex-showroom Delhi. Kaunse model ki price bataun?",
            f"Sure, the price list is open on your screen. Toyota prices start at {rupees(d.range_of(lo_k)[0], en)} for the {short_name(lo_k)}, all ex-showroom Delhi. Which model would you like the price for?"),
            "/price-list", "Price List")
    if len(models) == 1:
        k = models[0]
        v = find_variant(text, k)
        sub, missed = [], []
        low0 = norm(text)
        if v and _VSUB[0][0].search(low0) and not _VSUB[0][1].search(v[0]):
            # "Hyryder G automatic": the G AT, not the manual G
            v = next((x for x in d.model_prices(k) if x[0].startswith(v[0] + " ") and _VSUB[0][1].search(x[0])), v)
        if not v and len(d.model_prices(k)) > 1:
            # the car's own name is not a variant ask: "Camry Hybrid ka price" is not "a hybrid Camry" (2026-12-09
            # live check: "Website par Camry Hybrid ka hybrid variant listed nahi hai")
            low = low0
            for nm0 in sorted({norm(short_name(k)).strip(), norm(d.by_key[k]["name"]).strip()}, key=len, reverse=True):
                if nm0 and len(nm0.split()) > 1:
                    low = low.replace(nm0, " ")
            ps0 = variant_subset(d.model_prices(k), low, missed)
            if missed:
                # "Rumion CNG automatic": no such variant on the site; say so instead of quoting the CNG manual
                have = ", ".join(f"{n} {rupees(p, en)}" for n, p in sorted(ps0, key=lambda x: x[1])[:3])
                want = " ".join({"cng": "CNG", "4x4": "4x4", "4x2": "4x2"}.get(w, w) for w in _variant_words(low))
                return Reply("price", _pick(en, f"Website par {short_name(k)} ka {want} variant listed nahi hai. Jo milte hain: {have}, ex-showroom Delhi. Inmein se kaunsa dekhna chahenge?",
                                            f"The website doesn't list a {want} {short_name(k)}. Available: {have}, ex-showroom Delhi. Which one would you like?"),
                             f"/vehicle/{k}", d.by_key[k]["name"])
            # "Taisor ka top model price" / "base model kitne ka" (2026-12-07 route probe: got the whole range);
            # "hybrid top" / "hybrid ka base" / "CNG ka price" / "4x4 automatic": within the variants whose names
            # carry it (sales QA 2026-12-09 #2)
            ps = ps0
            if len(ps) == 1:
                v = ps[0]
            elif TOP_RE.search(low):
                v = max(ps, key=lambda x: x[1])
            elif BASE_RE.search(low):
                v = min(ps, key=lambda x: x[1])
            elif len(ps) < len(d.model_prices(k)):
                sub = ps
        if sub:
            names = ", ".join(f"{n} {rupees(p, en)}" for n, p in sorted(sub, key=lambda x: x[1])[:4])
            line = _pick(en, f"{short_name(k)} ke in variants ki ex-showroom Delhi price: {names}. On-road price mein RTO aur insurance alag judte hain. Kaunsa variant dekh rahe hain?",
                         f"Ex-showroom Delhi for these {short_name(k)} variants: {names}. RTO and insurance are added on-road. Which one are you looking at?")
            return Reply("price", line, f"/vehicle/{k}", d.by_key[k]["name"])
        if v:
            line = _pick(en, f"{short_name(k)} {v[0]} ki ex-showroom Delhi price {rupees(v[1], en)} hai. On-road price mein RTO aur insurance alag judte hain. Test drive ya on-road quote chahiye?",
                         f"The {short_name(k)} {v[0]} is {rupees(v[1], en)} ex-showroom Delhi. RTO and insurance are added for the on-road price. Would you like a test drive or an on-road quote?")
        else:
            lo, hi = d.range_of(k)
            rng = (_pick(en, f"{rupees(lo, en)} se {rupees(hi, en)} tak", f"{rupees(lo, en)} to {rupees(hi, en)}") if lo != hi else rupees(lo, en))
            n = len(d.model_prices(k))
            line = _pick(en, f"{short_name(k)} ki ex-showroom Delhi price {rng} hai, {n} variants mein. On-road price mein RTO aur insurance alag judte hain. Kaunsa variant dekh rahe hain, ya test drive book karun?",
                         f"The {short_name(k)} is {rng} ex-showroom Delhi, across {n} variants. RTO and insurance are added for the on-road price. Which variant are you looking at, or shall I book a test drive?")
        return Reply("price", line, f"/vehicle/{k}", d.by_key[k]["name"])
    parts = []
    for k in models[:3]:
        lo, hi = d.range_of(k)
        parts.append(_pick(en, f"{short_name(k)} {rupees(lo, en)} se {rupees(hi, en)}", f"the {short_name(k)} {rupees(lo, en)} to {rupees(hi, en)}"))
    line = _pick(en, "Ex-showroom Delhi price: " + ", aur ".join(parts) + ". Aapke liye kaunsa zyada sahi lag raha hai?",
                 "Ex-showroom Delhi: " + ", and ".join(parts) + ". Which one suits you better?")
    return Reply("price", line, "/price-list", "Price List")


def _seat_body(m: dict) -> str:
    return "luxury model" if m["model_key"] in SEATS_UNSURE else f"{m.get('seating_capacity')}-seater {m.get('body_type')}"


def loan_rate() -> float:
    """The yearly rate an EMI is worked out with: emi_config's default, never below its own minimum (7.7 under a minimum of 7.99)."""
    cfg = data().emi
    return max(float(cfg.get("default_rate") or 0), float(cfg.get("min_rate") or 7.99))


DOWN_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:ka\s+|ki\s+)?(?:down|dp\b)|down\s*-?\s*payment\s*(?:of\s+)?(\d+(?:\.\d+)?)\s*(?:%|percent)", _I)


def emi_amount(principal: float, rate_pct: float, years: int) -> int:
    r, n = rate_pct / 1200.0, years * 12
    e = principal * r * (1 + r) ** n / ((1 + r) ** n - 1) if r else principal / n
    return int(round(e / 100.0) * 100)


def emi_answer(text: str, models: list[str], en: bool, ask: bool = True) -> Reply:
    """`ask`: a car's EMI without a down payment or a tenure asks for both first (2026-12-16); False = with the 10% / 5 years assumed."""
    d, cfg = data(), data().emi
    rate = loan_rate()
    dp = float(cfg.get("min_down_payment_pct") or 10.0)
    years = int(cfg.get("default_tenure_years") or 5)
    low = norm(text)
    ym = YEARS_RE.search(low)
    note = ""
    if ym and 1 <= int(ym.group(1)) <= 7:
        years = int(ym.group(1))
    elif ym and int(ym.group(1)) > 7:
        note = _pick(en, " Website ke hisaab se tenure 7 saal tak hota hai.", " Per the website the tenure goes up to 7 years.")
        years = 7
    # "5 lakh down payment" is the down payment, not the loan (sales QA #8); "zero down" -> the site's minimum 10%
    dm = DOWN_AMT_RE.search(low)
    down_amt = float(dm.group(1) or dm.group(2)) * 100_000 if dm else 0.0
    if ZERO_DOWN_RE.search(low):
        note = _pick(en, f" Bina down payment ke nahi, website ke hisaab se kam se kam {dp:g}% down payment lagta hai.",
                     f" It can't be zero; per the website the minimum down payment is {dp:g}%.")
    pm = DOWN_PCT_RE.search(low)
    if pm and not dm:
        pct = float(pm.group(1) or pm.group(2))
        if pct < dp:
            note = _pick(en, f" Down payment kam se kam {dp:g}% hota hai, isliye {dp:g}% se hisaab lagaya hai.", f" The minimum down payment is {dp:g}%, so I've used {dp:g}%.")
        dp = min(max(pct, dp), 90.0)
    if models and ask and not (ym or dm or pm or ZERO_DOWN_RE.search(low) or re.search(r"(?:lakh|lac)\s+(?:ka|ke|ki)?\s*loan", low)):
        v = find_variant(text, models[0])
        nm = short_name(models[0]) + (f" {v[0]}" if v else "")
        return Reply("emi_ask", _pick(en, f"{nm} ki EMI ke liye, down payment kitna karenge aur loan kitne saal ka chahiye?",
                                      f"For the {nm}'s EMI, how much down payment would you make, and over how many years?"), "/finance", "Finance")
    bm = BUDGET_RE.search(BUDGET_RE.sub(" ", low, count=1) if dm else low) if dm else BUDGET_RE.search(low)
    if models or bm:
        if models:
            k = models[0]
            v = find_variant(text, k)
            price, label = (v[1], f"{short_name(k)} {v[0]}") if v else (d.range_of(k)[0], f"{short_name(k)} ({_pick(en, 'base variant', 'base variant')})")
            if down_amt and down_amt >= price * dp / 100 and down_amt < price:
                loan = price - down_amt
                basis = _pick(en, f"{label} ki ex-showroom price {rupees(price, en)} mein se {rupees(int(down_amt), en)} down payment ke baad {rupees(int(loan), en)} ke loan par",
                              f"On the {label} at {rupees(price, en)} ex-showroom, after {rupees(int(down_amt), en)} down, a loan of {rupees(int(loan), en)}")
            else:
                if down_amt and down_amt < price * dp / 100:
                    note = _pick(en, f" Down payment kam se kam {dp:g}% hota hai, isliye {dp:g}% se hisaab lagaya hai.",
                                 f" The minimum down payment is {dp:g}%, so I've used {dp:g}%.")
                loan = price * (1 - dp / 100)
                basis = _pick(en, f"{label} ki ex-showroom price {rupees(price, en)} par, {dp:g}% down payment ke saath",
                              f"On the {label} at {rupees(price, en)} ex-showroom, with {dp:g}% down payment")
        else:
            loan = float(bm.group(1)) * 100_000
            basis = _pick(en, f"{rupees(int(loan), en)} ke loan par", f"On a loan of {rupees(int(loan), en)}")
        e = emi_amount(loan, rate, years)
        line = _pick(en, f"{basis}, {years} saal ke liye aur {rate:g}% ke rate par EMI lagbhag {e:,} rupees mahina banti hai.{note} Yeh sirf andaaza hai; exact rate bank aapke CIBIL score ke hisaab se confirm karega. Main finance team se exact EMI ke liye call karwa doon?",
                     f"{basis}, over {years} years at a rate of {rate:g}%, the EMI comes to about {e:,} rupees a month.{note} That's an estimate; the bank confirms the exact rate based on your CIBIL score. Shall I have the finance team call you with the exact EMI?")
        return Reply("emi", line, "/finance", "Finance")
    line = _pick(en, f"Ji, car loan 20 se zyada banks ke saath ho jaata hai, website ke hisaab se rate {rate:g}% se shuru hota hai, down payment {dp:g}% se, aur tenure 7 saal tak. Kaunse model ki EMI calculate karun?",
                 f"We work with 20+ banks; per the website, rates start at {rate:g}%, down payment from {dp:g}%, and tenure up to 7 years. Which model should I calculate the EMI for?")
    return Reply("emi", line, "/finance", "Finance")


def offers_answer(models: list[str], en: bool, text: str = "") -> Reply:
    d = data()
    rel = [o for o in d.offers if not models or o.get("model_key") in models]
    if models and rel and DISCOUNT_RE.search(text) and all(o.get("emi_from_inr") for o in rel):
        name = short_name(models[0])              # an EMI line is not a discount (2026-12-15)
        return Reply("offers", _pick(en, f"{name} par website par koi discount listed nahi hai. Aapke liye exact benefit sales team confirm karegi; main team se call karwa doon?",
                                     f"The website lists no discount on the {name}. The sales team will confirm your exact benefit; shall I have them call you?"),
                     "/offers", "Offers")
    if not rel:
        name = short_name(models[0])
        return Reply("offers", _pick(en, f"{name} par abhi website par koi alag offer listed nahi hai. Current offers aur corporate ya exchange benefits sales team confirm karti hai; aapka number share karein, team call kar legi?",
                                     f"There's no separate offer listed on the website for the {name} right now. The sales team confirms current offers and corporate or exchange benefits; shall they call you?"),
                     "/offers", "Offers")
    # every phrase below is the website's own offer text (data/structured/offers.json, from galaxytoyota.in/offers);
    # amounts are "up to" benefits as listed, the validity is always left to the sales team
    def one(o: dict) -> tuple[str, str]:
        name = short_name(o["model_key"]) if o.get("model_key") in d.by_key else o.get("title", "")
        blob = ((o.get("description") or "") + " " + " ".join(o.get("terms") or [])).lower()
        if o.get("max_benefit_inr"):
            v = int(o["max_benefit_inr"])
            amt = money(v) if v >= 100_000 else f"{v:,}"
            return (f"{name} par {amt} tak ke benefits", f"up to {amt} on the {name}")
        if "pay in 2027" in blob:
            return (f"{name} par 'Drive Now, Pay in 2027' scheme", f"a 'Drive Now, Pay in 2027' scheme on the {name}")
        if "emi free" in blob:
            return (f"{name} par 3 mahine tak EMI free, 1 saal free fuel aur 2 saal free maintenance",
                    f"up to 3 months EMI free, 1 year of free fuel and 2 years of free maintenance on the {name}")
        if o.get("emi_from_inr"):                 # 2026-12-15: the site's offers are now "EMI starting at" lines
            v = int(o["emi_from_inr"])
            amt = money(v) if v >= 100_000 else f"{v:,}"
            return (f"{name} ki EMI {amt} se", f"an EMI from {amt} on the {name}")
        if "year-end benefits" in blob:
            return (f"{name} par year-end benefits", f"year-end benefits on the {name}")
        terms = "; ".join((o.get("terms") or [])[:2])
        return (f"{name} par {terms}", f"{terms} on the {name}")

    seen, uniq = set(), []
    for o in sorted(rel, key=lambda o: (-(o.get("max_benefit_inr") or 0), o.get("emi_from_inr") or 0)):
        if models or o.get("model_key") not in seen:        # a named model: all its offers
            seen.add(o.get("model_key"))
            uniq.append(o)
    parts = [one(o) for o in uniq[:5]]       # the amount offers, then a scheme (Hyryder's was cut off at 4: sales QA #7)
    hi = "Website par abhi yeh offers dikh rahe hain, rupees mein: " + ", ".join(p[0] for p in parts) + ", T&C apply."
    eng = "The website currently lists these benefits, in rupees: " + ", ".join(p[1] for p in parts) + ", T&C apply."
    line = _pick(en, hi + " Offer ki validity aur aapke liye exact benefit sales team confirm karegi; main team se call karwa doon?",
                 eng + " The sales team will confirm validity and your exact benefit; shall I have them call you?")
    return Reply("offers", line, "/offers", "Offers")


def _short_area(a: str) -> str:
    """'Okhla Industrial Estate' -> 'Okhla', 'Shalimar District Centre' -> 'Shalimar' (D20, 2026-12-09)."""
    return (a or "").replace(" Industrial Estate", "").replace(" District Centre", "")


def _dealer(area: str, prefer: str) -> dict | None:
    # the U-Trust outlet's area is "Shalimar Bagh" while the showroom's is "Shalimar District Centre": one place (D3)
    key = (area or "").split()[0].lower() if area else ""
    ds = [d for d in data().dealers if d["area"] == area or (key == "shalimar" and d["area"].lower().startswith("shalimar"))]
    if not ds:
        return None
    order = {"service": ["Service", "Bodyshop", "Sales", "UsedCars"], "used": ["UsedCars", "Sales", "Service"],
             "body": ["Bodyshop", "Service", "Sales"]}.get(prefer, ["Sales", "Service", "UsedCars", "Bodyshop"])
    return sorted(ds, key=lambda d: order.index(d["category"]) if d["category"] in order else 9)[0]


def _prefer(text: str) -> str:
    low = norm(text)
    # U-Trust / used cars first (D3, 2026-12-09: "U-Trust Shalimar se connect karo" got the sales showroom)
    if re.search(r"\bu-?\s?trust\b|यू\s*-?\s*ट्रस्ट|\bused\s+cars?\b|यूज़्ड|यूज्ड|\bpre-?owned\b|purani\s+(?:gaadi|gadi|car)\s+wal\w*|second\s*-?\s*hand", low, _I):
        return "used"
    if re.search(r"\b(body\s*shop|bodyshop|denting|painting|accident)\b|बॉडी\s*शॉप|बॉडीशॉप", low):
        return "body"
    if re.search(r"\b(servic\w*|workshop|repair|service\s+cent\w*)\b|सर्विस|वर्कशॉप", low):
        return "service"
    if EXCHANGE_RE.search(low):
        return "used"
    return "sales"


def dealer_line(d: dict, en: bool, hours: bool = True) -> str:
    kind = {"Sales": ("showroom", "showroom"), "Service": ("service centre", "service centre"),
            "UsedCars": ("U-Trust used car outlet", "U-Trust used car outlet"), "Bodyshop": ("bodyshop", "bodyshop")}[d["category"]]
    d = {**d, "address": re.sub(r"\b(No|Rd|St|Opp)\.", r"\1", d.get("address", "")), "area": _short_area(d["area"])}
    hrs = _hours_spoken(d, en)
    if en:
        s = f"Our {d['area']} {kind[1]} is at {d['address']}, {d['city']} {d.get('pincode') or ''}".strip() + "."
        if hours:
            s += f" Timings {hrs}, phone {spoken_phone(d['phones'][0])}."
    else:
        s = f"Hamara {d['area']} {kind[0]} {d['address']}, {d['city']} {d.get('pincode') or ''}".strip() + " par hai."
        if hours:
            s += f" Timing {hrs}, phone {spoken_phone(d['phones'][0])}."
    return s


def _hours_spoken(d: dict, en: bool) -> str:
    h = re.sub(r"\s*\(.*?\)", "", d.get("hours", "") or "")
    t = [re.sub(r"^0", "", x).replace("AM", "am").replace("PM", "pm") for x in re.findall(r"\d{1,2}:\d{2}\s*[AP]M", h, _I)]
    if len(t) == 2:
        return f"{t[0]} to {t[1]}" if en else f"subah {t[0].replace(' am', '')} se shaam {t[1].replace(' pm', '')}"
    return h


SUNDAY_RE = re.compile(r"\b(sunday|sundays|ravivar|itwar|weekend|holiday|chhutti|chutti|weekly\s+off|band\s+rehta|band\s+hota|"
                       r"saturday|all\s+days|saat\w*\s+din)\b|रविवार|संडे|इतवार|छुट्टी", _I)


def dealer_timing_line(dl: dict, text: str, en: bool) -> str:
    """A direct timing answer for one location (D6, 2026-12-09); Sunday / weekly off only as dealers.json says it: "All
    days open" is listed for Narela alone, for the rest the site lists no weekly off, so the number is given to confirm."""
    kind = {"Sales": "showroom", "Service": "service centre", "UsedCars": "U-Trust outlet", "Bodyshop": "bodyshop"}[dl["category"]]
    a, ph = _short_area(dl["area"]), spoken_phone(dl["phones"][0])
    line = _pick(en, f"Hamara {a} {kind} {_hours_spoken(dl, False)} tak khula rehta hai.",
                 f"Our {a} {kind} is open {_hours_spoken(dl, True)}.")
    if SUNDAY_RE.search(norm(text)):
        if "all days" in (dl.get("hours") or "").lower():
            line += _pick(en, " Website ke hisaab se yeh saaton din khula rehta hai.", " Per the website it is open all days.")
        else:
            line += _pick(en, f" Website par weekly off ya Sunday ki timing alag se nahi likhi hai, isliye jaane se pehle {ph} par confirm kar lijiye.",
                          f" The website doesn't list a weekly off or Sunday hours, so please confirm on {ph} before you go.")
    else:
        line += _pick(en, f" Phone {ph}.", f" Phone {ph}.")
    return line


def location_answer(text: str, en: bool, timing: bool = False) -> Reply:
    d = data()
    pref = _prefer(text)
    hit = find_area(text)
    if hit:
        area, exact = hit
        if exact:
            dl = _dealer(area, pref)
            # "मोती नगर शोरूम का पता और टाइमिंग": both asked -> the address card (it carries the hours too)
            if dl and (timing or SUNDAY_RE.search(norm(text))) and not LOC_RE.search(norm(text)):
                # "Okhla kitne baje khulta hai", "Is Okhla open on Sunday": the timing, not the address card (D6)
                return Reply("timing", dealer_timing_line(dl, text, en), f"/locations/{dl['slug']}", dl["name"],
                             actions=connect_actions(dl))
            if dl:
                # the follow-up offer fits the place, so a bare "haan" starts the right flow (service booking at a
                # service centre / bodyshop, test drive at a showroom)
                if dl["category"] in ("Service", "Bodyshop"):
                    tail = _pick(en, "Kya main yahan ke liye aapki service booking request daal doon?",
                                 "Shall I put in a service booking request for this centre?")
                elif dl["category"] == "Sales":
                    tail = _pick(en, "Kya main yahan aapki test drive book kar doon?", "Shall I book a test drive for you here?")
                else:
                    tail = _pick(en, "Aur kuch madad karun?", "Anything else I can help with?")
                try:
                    acts = connect_actions(dl)
                except Exception:  # noqa: BLE001
                    acts = []
                return Reply("location", dealer_line(dl, en) + " " + tail, f"/locations/{dl['slug']}", dl["name"],
                             actions=acts or [])
        else:
            sales, svc = NEAR[area]
            dl = _dealer(svc if pref in ("service", "body") else sales, pref)
            if dl:
                # one lead + the address (with phone) + the buttons; 3 sentences so nothing is trimmed (D15)
                lead = _pick(en, f"{area.title()} ke sabse paas hamara {_short_area(dl['area'])} wala outlet padega.",
                             f"Closest to {area.title()} is our {_short_area(dl['area'])} outlet.")
                return Reply("location", lead + " " + _addr_phone_line(dl, en) + " " + _pick(
                    en, "Neeche WhatsApp, Call aur Map ke button hain.", "The WhatsApp, Call and Map buttons are below."),
                    f"/locations/{dl['slug']}", dl["name"], actions=connect_actions(dl))
    if SUNDAY_RE.search(norm(text)) and re.search(r"sunday|ravivar|itwar|weekly|chhutti|chutti|holiday|रविवार|संडे|इतवार|छुट्टी", norm(text), _I):
        return Reply("timing", _pick(
            en, "Website par 'All days open' sirf Narela showroom ke liye likha hai; baaki centres ka Sunday ya weekly off website par alag se nahi diya. Kaunsa centre dekh rahe hain, main uska number de deti hoon?",
            "The website says 'All days open' only for the Narela showroom; it doesn't list Sunday hours or a weekly off for the others. Which centre are you looking at? I'll give you its number."),
            "/locations", "Our Locations")
    if timing and pref in ("service", "body"):
        return Reply("timing", _pick(
            en, "Hamare service centres Moti Nagar, Azadpur aur Okhla mein subah 8:30 se shaam 7:30 tak khulte hain, Narela subah 9:30 se shaam 7:30 tak. Aap kis area se hain, ya service book kar doon?",
            "Our service centres in Moti Nagar, Azadpur and Okhla are open 8:30 am to 7:30 pm, and Narela 9:30 am to 7:30 pm. Which area are you in, or shall I book a service?"),
            "/locations", "Our Locations")
    if timing:
        return Reply("timing", _pick(
            # no "saaton din": the site says "All days open" for Narela only (FACTS_CONFLICTS #2, 2026-12-09)
            en, "Hamare showrooms subah 9:30 se shaam 7:30 tak khule rehte hain, Dwarka, Gokalpuri aur Mundka shaam 7 baje tak. Service centres subah 8:30 se shaam 7:30 tak khulte hain. Kis area ka showroom ya service centre dekh rahe hain?",
            "Our showrooms are open 9:30 am to 7:30 pm, Dwarka, Gokalpuri and Mundka till 7 pm. Service centres open 8:30 am to 7:30 pm. Which area are you looking at?"),
            "/locations", "Our Locations")
    sales = [x["area"].replace(" Industrial Estate", "").replace(" District Centre", "") for x in d.dealers if x["category"] == "Sales"]
    svc = [x["area"].replace(" Industrial Estate", "") for x in d.dealers if x["category"] == "Service"]
    if pref == "service":
        line = _pick(en, f"Galaxy Toyota ke service centres {', '.join(svc[:-1])} aur {svc[-1]} mein hain, aur Moti Nagar mein bodyshop bhi hai. Aap Delhi mein kis area se hain? Sabse paas wala bata deti hoon.",
                     f"Galaxy Toyota service centres are in {', '.join(svc[:-1])} and {svc[-1]}, plus a bodyshop in Moti Nagar. Which area are you in? I'll tell you the nearest one.")
    else:
        line = _pick(en, f"Galaxy Toyota ke Delhi mein {len(sales)} showrooms hain, jaise {', '.join(sales[:6])}, aur service centres {', '.join(svc)} mein. Aap kis area se hain? Sabse paas wala bata deti hoon.",
                     f"Galaxy Toyota has {len(sales)} showrooms in Delhi, such as {', '.join(sales[:6])}, and service centres in {', '.join(svc)}. Which area are you in? I'll tell you the nearest one.")
    return Reply("location", line, "/locations", "Our Locations")


# "Shalimar se connect karao", "Okhla wale ko call karo", "Chhatarpur ka WhatsApp do" (owner 2026-12-08): that location's
# full details from dealers.json + buttons straight to THAT location's number: WhatsApp (pre-filled message), Call, Map.
CONNECT_RE = re.compile(
    r"\b(connect\w*|conect\w*|baat\s+(?:karao|karwao|karwa\s+do|kara\s+do|karwa\s+dijiye|kara\s+dijiye|karni|karna|karwani)|"
    r"call\s+(?:karo|kar\s+do|kar\s+dijiye|karwa\w*|lagao|laga\s+do|laga\s+dijiye|karna|karni)|"
    r"phone\s+(?:karo|lagao|kar\s+do|laga\s+do|karwa\w*)|whats\s*app\s+(?:karo|kar\s+do|message|msg|pe|par|number)|"
    r"message\s+(?:karo|kar\s+do|bhejo|bhej\s+do)|contact\s+(?:karao|karwao|karna|karni|number|details?)|"
    r"milao|mila\s+do|talk\s+to|speak\s+to|put\s+me\s+through|call\s+(?:the|your)|reach\s+(?:the|your)|"
    # D15 / s34 (2026-12-09): "Rohini wale showroom ka WhatsApp do", "Okhla ka number chahiye service wala"
    r"number\s+(?:do|de\s+do|dijiye|chahiye|chahie|bata\w*|bhej\w*|share)|(?:ka|ki|ke)\s+(?:number|no\.?|contact)|"
    r"whats\s*app\s+(?:do|de\s+do|bhej\w*|kar\w*|dijiye)|location\s+(?:bhej\w*|share|whats\s*app)|send\s+(?:me\s+)?(?:the\s+)?(?:number|location))\b"
    r"|नंबर\s*(?:दो|दे|दीजिए|चाहिए|बता|भेज)|(?:का|की|के)\s*(?:नंबर|number)|कनेक्ट|बात\s*कर(?:ा|वा|नी|ना)|कॉल\s*(?:कर|लगा|करा)|फ़?फोन\s*(?:कर|लगा)|व्हाट्स\s*ऐ?एप", _I)
# a real AI call from the dealership's calling partner (Rootle): on once its API is configured in .env
AI_CALL_ON = bool((os.getenv("ROOTLE_API_KEY") or os.getenv("HUMAN_BOT_AI_CALL_KEY") or "").strip())


def wants_connect(text: str) -> bool:
    return bool(CONNECT_RE.search(norm(text)))


def connect_actions(dl: dict) -> list[dict]:
    """WhatsApp (pre-filled), Call and Map buttons for one location's own number."""
    from urllib.parse import quote  # noqa: PLC0415
    ph = re.sub(r"\D", "", (dl.get("phones") or [""])[0])[-10:]
    if len(ph) != 10:
        return []
    kind = {"Sales": "showroom", "Service": "service centre", "UsedCars": "U-Trust outlet", "Bodyshop": "bodyshop"}.get(dl["category"], "outlet")
    area = dl["area"].replace(" Industrial Estate", "").replace(" District Centre", "")
    msg = quote(f"Namaste, main Galaxy Toyota website se Neha ke through aa raha/rahi hoon. Mujhe {area} {kind} se baat karni hai.")
    acts = [{"kind": "whatsapp", "label": f"WhatsApp {area} {kind}", "href": f"https://wa.me/91{ph}?text={msg}",
             "alt": f"https://api.whatsapp.com/send?phone=91{ph}&text={msg}"},
            {"kind": "call", "label": f"📞 Call Now: {area} {kind}", "href": f"tel:+91{ph}"}]
    if str(dl.get("map_url") or "").startswith("https://"):
        acts.append({"kind": "page", "label": f"📍 {area} map", "href": dl["map_url"]})
    return acts


# "Moti Nagar call lagao" / "Okhla se connect kara do" (owner 2026-12-10): a DIRECT phone call to that location. The reply
# says she is dialling and carries a "dial" action with that location's registered number (dealers.json); the card runs
# initiate_phone_call on it at once (the phone's dialer opens on the number). No location -> ask which one. Asking for
# the number / WhatsApp / address, or a call back to the customer, is not a dial.
CALL_INTENT_RE = re.compile(
    r"\b(?:call|kol|phone|fone|ring)\s+(?:lagao|laga\s+do|laga\s+dijiye|lagaiye|lagana|lagani|karo|kar\s+do|kar\s+dijiye|kariye|"
    r"karao|karwao|karwa\s+do|kara\s+do|karwa\s+dijiye|kara\s+dijiye|karna|karni|karwana|karwani|milao|mila\s+do|mila\s+dijiye|"
    r"connect\w*)\b"
    r"|\bdial\s+(?:karo|kar\s+do|kijiye|kariye|kar\s+dijiye)\b|\b(?:connect|conect)\w*\b|\bbaat\s+(?:karao|karwao|kara\s+do|karwa\s+do|"
    r"karwa\s+dijiye|kara\s+dijiye|karni|karna|karwani|karwana)\b|\b(?:milao|mila\s+do|mila\s+dijiye)\b"
    r"|\b(?:call|phone|ring|dial)\s+(?:the|your|to)\b|\bput\s+me\s+through\b|\b(?:talk|speak)\s+to\b"
    r"|कॉल\s*(?:लगा|कर|करा|करवा|मिला)|फ़?फोन\s*(?:लगा|कर|करा|मिला)|फ़ोन\s*(?:लगा|कर|करा|मिला)|कनेक्ट|बात\s*(?:करा|करवा)", _I)
NOT_DIAL_RE = re.compile(
    r"whats\s*app|व्हाट्स|\b(?:message|msg|sms|number|no\.?|numbr|address|pata|map|location\s+bhej\w*|bhej\w*|send|share)\b"
    r"|नंबर|नम्बर|पता|मैसेज|भेज|call\s*-?\s*back|callback|\bmujhe\s+(?:call|phone)|\bcall\s+me\b|\bmere\s+(?:number|phone|mobile)\b"
    r"|मुझे\s*(?:कॉल|फोन|फ़ोन)", _I)
_KIND_WORD = {"Sales": "showroom", "Service": "service centre", "UsedCars": "U-Trust outlet", "Bodyshop": "bodyshop"}


ABOUT_TALK_RE = re.compile(r"\b(?:ke|k|ki)\s+(?:liye|lie|liy|ba+re|baare)(?:\s+(?:me|mein|main))?\s+(?:\w+\s+)?baat\s+kar(?:ni|na)\b|(?:के|की)\s*(?:लिए|बारे\s*में)\s*(?:\S+\s+)?बात\s*कर(?:नी|ना)", _I)


def wants_call(text: str) -> bool:
    low = norm(text or "")
    # 2026-12-16 (real call rc01): "Fortuner ke liye baat karni thi" opens a talk about that car, it is not "dial a showroom"
    if ABOUT_TALK_RE.search(low) and not find_area(text or "") and not re.search(r"showroom|shoroom|centre|center|workshop|outlet|शोरूम|सेंटर", low, _I):
        return False
    return bool(CALL_INTENT_RE.search(low)) and not NOT_DIAL_RE.search(low)


def dial_answer(text: str, en: bool, prev: str = "") -> Reply | None:
    """A direct call to a location: 'Ji bilkul, main abhi aapke liye Moti Nagar showroom ka number dial kar rahi hoon.' +
    the dial action. `prev`: the customer's earlier turn that asked for the call (she then asked which location)."""
    if not (wants_call(text) or (prev and wants_call(prev))):
        return None
    hit = find_area(text)
    pref = _prefer(text) or (_prefer(prev) if prev else None)
    if not hit and pref == "body":
        hit = ("Moti Nagar", True)          # there is one bodyshop
    if not hit and pref == "used":           # and one U-Trust used car outlet
        u = next((x for x in data().dealers if x["category"] == "UsedCars"), None)
        if u:
            hit = (u["area"], True)
    if not hit:
        if prev:                             # the follow-up still names no place: let the normal answer run
            return None
        if pref == "service":
            return Reply("connect_which", _pick(
                en, "Ji, kaunse service centre ko call karun: Moti Nagar, Azadpur, Okhla ya Narela?",
                "Sure, which service centre should I call: Moti Nagar, Azadpur, Okhla or Narela?"), "/locations", "Our Locations")
        return Reply("connect_which", _pick(
            en, "Ji, kaunse showroom ko call karun? Hamare showrooms Moti Nagar, Chattarpur, Dwarka, Lajpat Nagar, Shalimar, Okhla, Narela, Najafgarh, Gokalpuri, Mundka aur Rajapuri mein hain.",
            "Sure, which showroom should I call? We have showrooms in Moti Nagar, Chattarpur, Dwarka, Lajpat Nagar, Shalimar, Okhla, Narela, Najafgarh, Gokalpuri, Mundka and Rajapuri."),
            "/locations", "Our Locations")
    area, exact = hit
    near = ""
    if not exact:
        sales, svc = NEAR[area]
        tgt = svc if pref in ("service", "body") else sales
        near = _pick(en, f"{area.title()} ke sabse paas hamara {_short_area(tgt)} wala outlet hai. ",
                     f"Closest to {area.title()} is our {_short_area(tgt)} outlet. ")
        area = tgt
    dl = _dealer(area, pref)
    if not dl:
        return None
    ph = re.sub(r"\D", "", (dl.get("phones") or [""])[0])[-10:]
    if not re.fullmatch(r"[6-9]\d{9}", ph):
        return None
    short, kind = _short_area(dl["area"]), _KIND_WORD.get(dl["category"], "outlet")
    line = near + _pick(en, f"Ji bilkul, main abhi aapke liye {short} {kind} ka number dial kar rahi hoon.",
                        f"Sure, I'm dialling our {short} {kind} for you right now.")
    acts = [{"kind": "dial", "auto": True, "label": f"📞 Call Now: {short} {kind}", "href": f"tel:+91{ph}",
             "location": dl.get("name", "")}]
    try:
        acts += [a for a in connect_actions(dl) if a.get("kind") != "call"]
    except Exception:  # noqa: BLE001
        pass
    return Reply("dial", line, f"/locations/{dl['slug']}", dl["name"], actions=acts)


def connect_answer(text: str, en: bool) -> Reply | None:
    """'X se connect karao / call karo': None unless the turn asks to connect AND names a location (or a nearby area)."""
    da = dial_answer(text, en)                  # a direct call (owner 2026-12-10): dial it
    if da:
        return da
    if not wants_connect(text):
        return None
    hit = find_area(text)
    pref = _prefer(text)
    if not hit and pref == "body":
        hit = ("Moti Nagar", True)          # "body shop ka number": there is one bodyshop (eval sal-183)
    if not hit:
        low = norm(text)
        if not re.search(r"\b(showroom|shoroom|service\s+cent\w*|workshop|branch|outlet|dealer\w*|agency|bodyshop|body\s*shop|u-?\s?trust)\b|शोरूम|सर्विस|एजेंसी|डीलर", low):
            return None
        if pref == "service":
            return Reply("connect_which", _pick(
                en, "Kaunse service centre se baat karni hai: Moti Nagar, Azadpur, Okhla ya Narela?",
                "Which service centre would you like: Moti Nagar, Azadpur, Okhla or Narela?"), "/locations", "Our Locations")
        return Reply("connect_which", _pick(
            en, "Kis location se connect karun? Hamare showrooms Moti Nagar, Chattarpur, Dwarka, Lajpat Nagar, Shalimar, Okhla, Narela, Najafgarh, Gokalpuri, Mundka aur Rajapuri mein hain, aur service centres Moti Nagar, Azadpur, Okhla aur Narela mein.",
            "Sure, which location should I connect you to? Our showrooms are in Moti Nagar, Chattarpur, Dwarka, Lajpat Nagar, Shalimar, Okhla, Narela, Najafgarh, Gokalpuri, Mundka and Rajapuri; service centres in Moti Nagar, Azadpur, Okhla and Narela."),
            "/locations", "Our Locations")
    area, exact = hit
    near = ""
    if not exact:
        sales, svc = NEAR[area]
        near = _pick(en, f"{area.title()} ke sabse paas hamara {_short_area(svc if pref in ('service', 'body') else sales)} wala outlet hai. ",
                     f"Closest to {area.title()} is our {_short_area(svc if pref in ('service', 'body') else sales)} outlet. ")
        area = svc if pref in ("service", "body") else sales
    dl = _dealer(area, pref)
    if not dl:
        return None
    acts = connect_actions(dl)
    # D2 (2026-12-09): the reply is at most 3 sentences (trim_sentences keeps 3), so the button line is ONE closing
    # sentence and the address card is one sentence with the phone; "near" is the only optional lead
    if AI_CALL_ON:
        tail = _pick(en, " Main aapko unse seedha call karwa sakti hoon: apna mobile number bataiye, ya neeche WhatsApp ya Call button dabaiye.",
                     " I can have them call you right away: tell me your mobile number, or tap WhatsApp or Call below.")
    else:
        tail = _pick(en, " Neeche WhatsApp aur Call ke button se abhi seedha baat kar sakte hain.",
                     " Tap the WhatsApp or Call button below to reach them now.")
    return Reply("connect", near + _addr_phone_line(dl, en) + tail, f"/locations/{dl['slug']}", dl["name"], actions=acts)


def _addr_phone_line(dl: dict, en: bool) -> str:
    """One sentence: that location's kind, address and phone ("Hamara Okhla showroom ... par hai, phone 83739 16483.")."""
    kind = {"Sales": ("showroom", "showroom"), "Service": ("service centre", "service centre"),
            "UsedCars": ("U-Trust used car outlet", "U-Trust used car outlet"), "Bodyshop": ("bodyshop", "bodyshop")}[dl["category"]]
    addr = re.sub(r"\b(No|Rd|St|Opp)\.", r"\1", dl.get("address", "")).strip().rstrip(",")
    place = f"{addr}, {dl.get('city', '')} {dl.get('pincode') or ''}".strip()
    ph = spoken_phone(dl["phones"][0])
    return _pick(en, f"Hamara {_short_area(dl['area'])} {kind[0]} {place} par hai, phone {ph}.",
                 f"Our {_short_area(dl['area'])} {kind[1]} is at {place}, phone {ph}.")


def _insurance_local(text: str, en: bool) -> Reply | None:
    """Insurance asked about at a place ("Okhla mein insurance renewal", "Moti Nagar mein claim kahan hota hai"): the
    location-wise insurance knowledge base (llm/toyota_insurance_kb.py, galaxytoyota.in facts) with that location's
    WhatsApp / Call buttons. Without a place the existing insurance_answer (and its callback flow) answers."""
    if not find_area(text):
        return None
    try:
        from llm import toyota_insurance_kb as _ik  # noqa: PLC0415  (imports this module: lazy, no cycle)
        return _ik.insurance_kb_answer(text, en)
    except Exception:  # noqa: BLE001
        return None


def _service_local(text: str, en: bool) -> Reply | None:
    """Service asked about at a place ("Okhla mein service hoti hai?", "Mayapuri bodyshop kahan hai"): the
    location-wise service knowledge base (llm/toyota_service_kb.py) with that location's WhatsApp / Call buttons."""
    if not find_area(text):
        return None
    try:
        from llm import toyota_service_kb as _sk  # noqa: PLC0415  (imports this module: lazy, no cycle)
        return _sk.service_location_answer(text, en)
    except Exception:  # noqa: BLE001
        return None


def contact_answer(en: bool) -> Reply:
    bu = data().bu
    return Reply("contact", _pick(en, f"Sales aur service ke liye {spoken_phone(bu.get('main_phone', '9643101006'))} par call ya WhatsApp kar sakte hain, used cars ke liye U-Trust 92055 82202, aur email {bu.get('email', 'info@galaxytoyota.in')}. Main yahin aapki kya madad karun?",
                                  f"For sales and service call or WhatsApp {spoken_phone(bu.get('main_phone', '9643101006'))}, U-Trust used cars 92055 82202, email {bu.get('email', 'info@galaxytoyota.in')}. How can I help you here?"),
                 "/contact", "Contact Us")


def warranty_answer(text: str, models: list[str], en: bool) -> Reply:
    d = data()
    if models:
        m = d.by_key[models[0]]
        w = (m.get("warranty_text") or "").replace("·", ",").replace("(", ", ").replace(")", "")
        w = re.sub(r"\s+,", ",", w)
        if not en:
            w = re.sub(r"Extendable (?:up )?to (\d+) Years? / ([\d,]+) km", r"jo \1 saal / \2 km tak badh sakti hai", w)
            w = (w.replace("Years", "saal").replace("Year", "saal").replace(" on Hybrid Battery", " hybrid battery par")
                 .replace("Vehicle Warranty", "gaadi par").replace("Battery Warranty", "battery par")
                 .replace("Complimentary Roadside Assistance", "complimentary roadside assistance"))
        line = _pick(en, f"{short_name(m['model_key'])} par warranty: {w}. Extended warranty aur uski price sales team batayegi. Aur kuch jaanna hai, ya test drive book karun?",
                     f"The {short_name(m['model_key'])} warranty is {w}. The sales team will share extended warranty options and price. Anything else, or shall I book a test drive?")
        return Reply("warranty", line.replace("km (", "km, ").replace(")", ""), f"/vehicle/{m['model_key']}", m["name"])
    ext = EXT_WARRANTY_RE.search(norm(text))
    line = _pick(en, ("Har nayi Toyota par 3 saal ya 1 lakh km ki standard warranty milti hai, jo zyadatar models par 5 saal tak extend ho sakti hai; warranty pure India mein valid aur transferable hai. "
                      + ("Extended warranty ka exact plan aur price sales team batayegi. " if ext else "")
                      + "Kaunse model ke liye pooch rahe hain?"),
                 ("Every new Toyota comes with a 3 year or 1 lakh km standard warranty, extendable up to 5 years on most models; it's valid across India and transferable. "
                  + ("The sales team will share the exact extended plan and price. " if ext else "")
                  + "Which model are you asking about?"))
    return Reply("warranty", line, "/ownership-benefits", "Ownership Benefits")


def insurance_type(text: str) -> str:
    low = norm(text)
    if INS_CLAIM_RE.search(low):
        return "claim"
    if INS_NEW_RE.search(low):
        return "new"
    if INS_RENEW_RE.search(low):
        return "renewal"
    return ""


# insurance questions with their own answer (service+insurance QA 2026-12-09 #7), from data/structured/insurance_kb.json
# facts only: no NCB percentages, premiums, insurer names, settlement times or approval promises (its do_not_say)
_INS_TOPICS = [
    ("theft", r"\b(chori|chor[iy]|stolen|theft|chura)\b|चोरी"),
    ("water", r"\b(paani|pani|water|flood|baarish|barish)\b.{0,30}\b(engine|ingine|gaadi|car)\b|\bengine\b.{0,20}\b(paani|pani|water)\b|पानी"),
    ("ncb_transfer", r"\bncb\b.{0,30}\b(transfer|shift|nayi\s+gaadi|new\s+car|dusri\s+gaadi)\b|\b(transfer|shift)\b.{0,20}\bncb\b"),
    ("ncb", r"\bncb\b|no\s*-?\s*claim\s+bonus|एनसीबी"),
    ("claim_status", r"\b(surveyor|claim\s+(?:status|pass|approve\w*|reject\w*|delay|late|kab|atak\w*)|claim\s+\w+\s+(?:pass|approve\w*|reject\w*|nahi\s+ho)|"
                     r"approval\s+(?:nahi|kab|pending)|(?:pass|approve)\s+nahi\s+ho\w*)\b|सर्वेयर"),
    ("small_claim", r"\b(chhot\w*|chot\w*|small|minor|halk\w*)\s+(?:sa\s+)?(?:dent|scratch|kaam|nuksan|damage)\b.{0,40}\bclaim\b|\bclaim\s+(?:karun|karu|karoon|karna\s+chahiye)\s+(?:ya|or)\s+(?:nahi|not)"),
    ("hike", r"\b(premium|renewal)\b.{0,25}\b(badh\w*|zyada|jyada|increase\w*|hike|mehenga|mehnga)\b"),
    ("zero_dep", r"\bzero\s*-?\s*dep\w*|nil\s+dep\w*|ज़ीरो\s*डेप|जीरो\s*डेप"),
    ("addons", r"\b(add\s*-?\s*ons?|return\s+to\s+invoice|engine\s+protect\w*|key\s+replacement|consumables?)\b"),
    ("two_wheeler", r"\b(bike|scooty|scooter|two\s*-?\s*wheeler|motorcycle)\b.{0,20}\binsurance\b|\binsurance\b.{0,20}\b(bike|scooty|scooter|two\s*-?\s*wheeler)\b"),
    ("policy_copy", r"\bpolicy\s+(?:copy|document|pdf)\b.{0,20}\b(chahiye|bhej\w*|nahi\s+mil\w*|mil\w*)\b|\bpayment\s+link\b"),
]
_INS_TOPIC_RES = [(k, re.compile(rx, _I)) for k, rx in _INS_TOPICS]


def insurance_topic_answer(text: str, low: str, en: bool) -> Reply | None:
    hit = next((k for k, rx in _INS_TOPIC_RES if rx.search(low)), None)
    if not hit:
        return None
    # the water / theft words need an insurance or damage cue, so "paani ki bottle" is not a claim
    if hit in ("water", "theft") and not re.search(r"\b(insurance|claim|policy|engine|gaadi|car|damage|nuksan)\b|इंश्योरेंस|क्लेम|गाड़ी|इंजन", low, _I):
        return None
    dl = _dealer("Moti Nagar", "body")
    ph = spoken_phone(dl["phones"][0]) if dl else "96431 01006"
    L = {
        "theft": ("Gaadi chori hone par turant police mein FIR karaiye aur insurance company ko inform kijiye; documents jama karne par comprehensive policy mein IDV ka claim hota hai. Main insurance desk se aapko callback karwa doon?",
                  "If the car is stolen, file an FIR with the police at once and inform the insurer; with the documents, a comprehensive policy pays the IDV. Shall I get the insurance desk to call you?"),
        "water": ("Engine mein paani jaane se hua nuksaan Engine Protector add-on se cover hota hai, agar woh policy mein liya hai. Claim Moti Nagar bodyshop par hota hai, phone " + ph + "; neeche Call aur WhatsApp ke button hain.",
                  "Engine damage from water is covered by the Engine Protector add-on, if your policy has it. The claim is done at the Moti Nagar bodyshop, phone " + ph + "; the Call and WhatsApp buttons are below."),
        "ncb_transfer": ("Kitna NCB aage carry hoga, yeh insurer ke rules se tay hota hai; aapki pichhli policy dekh kar insurance desk batati hai. Main callback book kar doon?",
                         "How much NCB carries over is decided by the insurer's rules; the insurance desk checks your previous policy. Shall I book a callback?"),
        "ncb": ("NCB yaani No Claim Bonus: jis saal koi claim nahi hota, renewal premium par discount milta hai; kitna, yeh insurer ke quote mein aata hai. Pichhli policy ki copy dene par insurance desk NCB ke saath quote banati hai. Renewal quote ke liye callback book kar doon?",
                "NCB, the No Claim Bonus, is a discount on the renewal premium for a claim-free year; the amount comes in the insurer's quote. With your previous policy copy the insurance desk quotes with the NCB. Shall I book a callback for a renewal quote?"),
        "claim_status": ("Claim ka status main yahan se nahi dekh sakti. Surveyor insurance company bhejti hai, aur hamare Moti Nagar bodyshop ka advisor claim ka follow-up karta hai, phone " + ph + ". Neeche Call aur WhatsApp ke button hain.",
                         "I can't see claim status from here. The insurer sends the surveyor, and our Moti Nagar bodyshop advisor follows up the claim, phone " + ph + ". The Call and WhatsApp buttons are below."),
        "small_claim": ("Chhote kaam par claim karne se agle renewal ka NCB discount chala jaata hai, isliye pehle bodyshop se estimate le lijiye, phir claim ya cash decide kijiye. Moti Nagar bodyshop ka phone " + ph + "; neeche buttons hain.",
                        "A claim for a small job costs you the next renewal's NCB discount, so get the bodyshop's estimate first, then decide claim or cash. Moti Nagar bodyshop: " + ph + "; the buttons are below."),
        "hike": ("Renewal premium gaadi ki IDV, NCB aur add-ons par depend karta hai; pichhle saal claim hua ho toh NCB ka discount nahi milta. Exact wajah insurance desk quote ke saath batati hai; callback book kar doon?",
                 "The renewal premium depends on the IDV, NCB and add-ons; after a claim year the NCB discount is lost. The insurance desk explains the exact reason with the quote; shall I book a callback?"),
        "zero_dep": ("Zero Depreciation add-on mein claim par eligible parts ki depreciation nahi kat-ti, isliye jeb se kam lagta hai; website ke hisaab se yeh 10 saal tak, plan aur policy terms ke saath milta hai. Quote ke liye callback book kar doon?",
                     "With the Zero Depreciation add-on, depreciation on eligible parts isn't deducted in a claim, so you pay less; per the website it's available up to 10 years, subject to plan and policy terms. Shall I book a callback for a quote?"),
        "addons": ("Website par yeh add-ons hain: Zero Depreciation, Return to Invoice, Engine Protector, Key Replacement, Roadside Assist aur Consumables Cover, sab plan aur insurer terms ke hisaab se. Quote ke liye callback book kar doon?",
                   "The website lists Zero Depreciation, Return to Invoice, Engine Protector, Key Replacement, Roadside Assist and Consumables Cover, subject to plan and insurer terms. Shall I book a callback for a quote?"),
        "two_wheeler": ("Website par Galaxy Toyota sirf Toyota cars ka insurance karti hai, bike ya scooter ka nahi. Aapki Toyota ki policy mein madad karun?",
                        "Galaxy Toyota's website covers insurance for Toyota cars only, not two-wheelers. Can I help with your Toyota's policy?"),
        "policy_copy": ("Policy ki copy aur payment link insurance desk bhejti hai; main yahan se policy records nahi dekh sakti. Insurance desk se callback karwa doon?",
                        "The insurance desk sends the policy copy and payment link; I can't see policy records from here. Shall I get the insurance desk to call you?"),
    }[hit]
    if hit in ("water", "claim_status", "small_claim") and dl:
        return Reply("insurance_" + hit, _pick(en, *L), f"/locations/{dl['slug']}", dl["name"], actions=connect_actions(dl))
    return Reply("insurance_" + hit, _pick(en, *L), "/insurance", "Insurance")


def insurance_answer(text: str, en: bool) -> Reply:
    """What Galaxy Toyota's insurance desk does (GT calls, calls_work/TOP_INTENTS.md insurance section): renewal
    quotations, new policies with several insurers, accident claims at the Moti Nagar bodyshop (surveyor, cashless with
    tie-up insurers). No premium is ever quoted: it depends on IDV, NCB and add-ons. Ends with the callback offer;
    a "haan" starts the insurance request (type -> mobile -> name -> read-back)."""
    low = norm(text)
    t = insurance_type(text)
    if DOCS_RE.search(low):
        line = _pick(en, "Policy ke liye gaadi ki RC, ID aur address proof, aur pichhli policy ki details chahiye. Claim mein insurer jo maange, jaise police report ya repair estimate, aur chori ho toh FIR. Main insurance desk se callback book kar doon?",
                     "For a policy we need the car's RC, ID and address proof, and the previous policy details. For a claim, whatever the insurer asks for, such as a police report or repair estimate, and an FIR for theft. Shall I book a callback from the insurance desk?")
    elif INSURER_RE.search(low) and t != "claim":
        # 2026-12-09 owner rule: the insurer names (from call notes) are unconfirmed, so none is named or ruled out
        line = _pick(en, "Hamari insurance desk kai insurance companies ke saath kaam karti hai; aapki company ke saath renewal hoga ya nahi, aur doosri companies ka quote, dono insurance desk confirm karti hai. Main renewal quote ke liye callback book kar doon?",
                     "Our insurance desk works with several insurers; whether your company can renew here, and quotes from others, the insurance desk confirms. Shall I book a callback for a renewal quote?")
    elif t == "claim":
        line = _pick(en, "Ji, insurance claim mein hum poori madad karte hain. Gaadi hamare Moti Nagar bodyshop par laiye; insurance company ko intimate karke surveyor inspection karta hai, aur tie-up insurers ke saath cashless repair ho jaata hai, bodyshop advisor sab coordinate karte hain. Main bodyshop advisor ka callback book kar doon?",
                     "Yes, we handle insurance claims end to end. Bring the car to our Moti Nagar bodyshop; the insurer is intimated, a surveyor inspects it, and with our tie-up insurers the repair is cashless, coordinated by the bodyshop advisor. Shall I book a callback from the bodyshop advisor?")
    elif INS_PREMIUM_RE.search(low) and t != "new":
        line = _pick(en, "Premium gaadi ki IDV, NCB yaani no-claim bonus aur zero-dep jaise add-ons par depend karta hai, isliye exact amount insurance desk quotation mein batati hai. Pichhli policy ki copy dene se NCB ka fayda bhi mil jaata hai. Main quote ke liye callback book kar doon?",
                     "The premium depends on the car's IDV, your no-claim bonus and add-ons like zero-dep, so the insurance desk gives the exact amount in a quotation. Sharing the previous policy keeps your NCB benefit. Shall I book a callback for a quote?")
    elif t == "renewal":
        line = _pick(en, "Ji, insurance renewal hum karwa dete hain. Pichhli policy ki copy aur claim status share kar dijiye, hamari insurance desk alag-alag insurers ka quotation WhatsApp par bhej degi. Main renewal quote ke liye callback book kar doon?",
                     "Yes, we do insurance renewals. Share your previous policy copy and claim status, and our insurance desk will WhatsApp you quotations from several insurers. Shall I book a callback for the renewal quote?")
    elif t == "new":
        line = _pick(en, "Nayi policy bhi hum karwa dete hain: Galaxy Toyota ka insurance Toyota Protect hai, cashless claims aur genuine parts ke saath, aur quote insurance desk deti hai. Main insurance desk se callback book kar doon?",
                     "We do new policies too: Galaxy Toyota's insurance is Toyota Protect, with cashless claims and genuine parts, and the insurance desk gives the quote. Shall I book a callback from the insurance desk?")
    else:
        line = _pick(en, "Ji, Galaxy Toyota mein insurance ka poora kaam hota hai: purani policy ka renewal, nayi policy, aur accident claim hamare Moti Nagar bodyshop par cashless. Aapko renewal karwana hai, nayi policy chahiye, ya claim karna hai?",
                     "Yes, Galaxy Toyota handles insurance end to end: renewals, new policies, and cashless accident claims at our Moti Nagar bodyshop. Do you need a renewal, a new policy, or a claim?")
    return Reply("insurance", line, "/insurance", "Insurance")


SELL_CAR_RE = re.compile(r"\b(bech\w*|sell(?:ing)?|evaluat\w*|inspection|valuation)\b|बेच|इंस्पेक्शन", _I)


def sell_answer(en: bool, low: str = "") -> Reply:
    """Selling an old car: the same site facts as exchange_answer, no new ones."""
    if re.search(r"evaluation|inspection|valuation|इंस्पेक्शन", low, _I):
        return Reply("exchange", _pick(
            en, "Evaluation free hai, ghar par ya showroom par ho jaata hai, aur price team gaadi dekh kar batayegi. Callback karwa doon?",
            "The evaluation is free, at home or at the showroom, and the team tells you the price after seeing the car. Shall I arrange a call back?"),
            "/u-trust", "Toyota U-Trust")
    return Reply("exchange", _pick(
        en, "Ji, Toyota U-Trust mein purani gaadi bech sakte hain: free evaluation ghar par ya showroom par hota hai, aur RC transfer mein help milti hai. Gaadi kaunsi hai aur kis saal ki?",
        "Yes, you can sell your car through Toyota U-Trust: the evaluation is free, at home or at the showroom, with help on the RC transfer. Which car is it, and from which year?"),
        "/u-trust", "Toyota U-Trust")


def exchange_answer(en: bool) -> Reply:
    return Reply("exchange", _pick(
        en, "Haan ji, exchange bilkul hota hai. Toyota U-Trust aapki purani gaadi ka free evaluation ghar par ya showroom par karta hai, price transparent hoti hai aur RC transfer mein bhi help milti hai; exchange bonus sales team batayegi. Aapki abhi kaunsi gaadi hai?",
        "Yes, we do exchanges. Toyota U-Trust gives your old car a free evaluation at home or at the showroom, with transparent pricing and RC transfer help; the sales team will tell you the exchange bonus. Which car do you have now?"),
        "/u-trust", "Toyota U-Trust")


def _fuel_names(m: dict) -> list[str]:
    """Fuel words to speak: "CNG" in capitals (the TTS read the data's "cng" as a word, 2026-12-10)."""
    return ["CNG" if f == "cng" else f for f in (m.get("fuel_types") or [])]


def lineup_answer(en: bool) -> Reply:
    names = [short_name(m["model_key"]) for m in data().models]
    return Reply("lineup", _pick(
        en, f"Galaxy Toyota mein {len(names)} models hain: {', '.join(names[:-1])} aur {names[-1]}. Aapka budget aur family size bata dijiye, main do sahi options suggest karti hoon.",
        f"Galaxy Toyota has {len(names)} models: {', '.join(names[:-1])} and {names[-1]}. Tell me your budget and family size and I'll suggest two good options."),
        "/toyota-cars", "Toyota Cars")


# "CNG mein kaun kaun si gaadi aati hai" (owner 2026-12-10: got all 13 models): the models of that fuel, from models.json
FUEL_PICK = [("cng", r"\bcng\b|सीएनजी", "CNG"), ("hybrid", r"\bhybrid\b|हाइब्रिड", "hybrid"),
             ("diesel", r"\bdiesel\b|डीजल|डीज़ल", "diesel"), ("electric", r"\b(?:electric|ev)\b|इलेक्ट्रिक", "electric"),
             ("petrol", r"\bpetrol\b|पेट्रोल", "petrol")]
# a "which cars" ask: "kaun si", "which", "kya kya", "list", "options", "aati hai", "wali gaadi batao"
CARS_ASK_RE = re.compile(r"\b(kaun\w*|kon\w*|which|kya\s+kya|options?|available|list|aati|aate|milti|milte|"
                         r"(?:wali|wala|wale)\s+(?:cars?|gaadi\w*|gadi\w*|models?))\b|कौन|आती|आते|मिलती|वाली\s*(?:गाड़ी|गाडी|कार)", _I)
# "hybrid car city mein kaisi chalti hai", "CNG ka fayda": a question about the fuel itself, not the list
FUEL_ABOUT_RE = re.compile(r"\b(kaisi|kaisa|kaise|how|fayda|faida|benefit\w*|better|achhi|achi|accha|acha|kyu|kyon|why|"
                           r"nuksaan|problem|safe|vs|ya\s+petrol|ya\s+diesel|difference|farak|fark)\b|कैसी|कैसा|फायदा|फ़ायदा", _I)


# "electric car hai kya" (2026-12-15: the model said Toyota has none; the Ebella is electric)
FUEL_HAVE_RE = re.compile(r"\b(?:cars?|gaadi\w*|gadi\w*|suv|models?)\b.{0,25}\b(?:hai|hain|h)\b|\b(?:do\s+you\s+have|is\s+there|any)\b|(?:गाड़ी|गाडी|कार).{0,20}(?:है|हैं)", _I)
OWN_CAR_RE = re.compile(r"\b(?:meri|mera|mere|meree|hamari|hamare|apni|my|our|kharab|start|band|problem|service)\b|मेरी|मेरा|मेरे|हमारी|अपनी|खराब|ख़राब|सर्विस", _I)


def fuel_from(key: str, fuel: str) -> tuple[int, str] | None:
    """(price, variant) of the model's cheapest variant with that fuel: the Hyryder's hybrid starts at the Hybrid S, not at the
    petrol E (said until 2026-12-16). (price, "") when the whole model has that one fuel; None when the list does not tell."""
    d = data()
    v = [(p, n) for n, p in d.model_prices(key)]
    own = [x for x in v if re.search(rf"\b{fuel}\b", x[1], _I)]
    if own:
        return min(own)
    return (min(v)[0], "") if v and (d.by_key[key].get("fuel_types") or []) == [fuel] else None


def fuel_lineup_answer(text: str, low: str, models: list[str], en: bool) -> Reply | None:
    short = len(re.findall(r"[\wऀ-ॿ]+", text or "")) <= 3            # "CNG cars", "CNG gaadi?"
    if models or FUEL_ABOUT_RE.search(low) or not (short or CARS_ASK_RE.search(low) or LINEUP_RE.search(low)
                                                     or (not OWN_CAR_RE.search(low) and (FUEL_HAVE_RE.search(low) or FUEL_HAVE_RE.search(text or "")))):
        return None
    hit = [(k, word) for k, rx, word in FUEL_PICK if re.search(rx, low, _I) or re.search(rx, text or "", _I)]
    if len(hit) != 1:
        return None
    k, word = hit[0]
    ks = [m["model_key"] for m in data().models if k in (m.get("fuel_types") or [])]
    if not ks:
        return Reply("fuel_lineup", _pick(en, f"Abhi Galaxy Toyota mein koi {word} model nahi hai. Petrol, diesel ya hybrid mein dikhaun?",
                                          f"We have no {word} model right now. Shall I suggest a petrol, diesel or hybrid one?"),
                     "/toyota-cars", "Toyota cars")
    names = [short_name(x) for x in ks]
    lst = names[0] if len(names) == 1 else ", ".join(names[:-1]) + _pick(en, " aur ", " and ") + names[-1]
    if k == "petrol":
        cheap = min(ks, key=lambda x: data().range_of(x)[0])
        lo = data().range_of(cheap)[0]
    else:
        priced = sorted((f[0], x) for x in ks if (f := fuel_from(x, k)))
        if not priced:                               # no price that is sure to be of this fuel: the list, without one
            return Reply("fuel_lineup", _pick(en, f"{word} mein yeh gaadiyan aati hain: {lst}. Kaunsi gaadi ki details chahiye?",
                                              f"These come in {word}: {lst}. Which one shall I tell you about?"), "/toyota-cars", "Toyota cars")
        lo, cheap = priced[0]
    if len(ks) == 1:
        return Reply("fuel_lineup", _pick(en, f"Haan, Toyota ki {word} gaadi {lst} hai, {rupees(lo, en)} ex-showroom Delhi se. Iske baare mein kya bataun?",
                                          f"Yes, Toyota's {word} model is the {lst}, from {rupees(lo, en)} ex-showroom Delhi. What would you like to know about it?"),
                     f"/vehicle/{ks[0]}", data().by_key[ks[0]]["name"])
    return Reply("fuel_lineup", _pick(
        en, f"{word} mein {len(ks)} {'gaadi aati hai' if len(ks) == 1 else 'gaadiyan aati hain'}: {lst}. Sabse kifayati {short_name(cheap)} hai, {rupees(lo, en)} ex-showroom Delhi se. Kaunsi gaadi ki details chahiye?",
        f"{len(ks)} {'model comes' if len(ks) == 1 else 'models come'} in {word}: {lst}. The most affordable is the {short_name(cheap)}, from {rupees(lo, en)} ex-showroom Delhi. Which one shall I tell you about?"),
        f"/vehicle/{ks[0]}" if len(ks) == 1 else "/toyota-cars", "Toyota cars")


def budget_range_answer(lo_l: float, hi_l: float, en: bool) -> Reply | None:
    """'10 se 12 lakh ke beech': the models whose ex-showroom range overlaps the band, cheapest first."""
    d = data()
    lo, hi = min(lo_l, hi_l) * 100_000, max(lo_l, hi_l) * 100_000
    # per model, its cheapest variant INSIDE the band (Taisor starts at 7.25 lakh: its 10-12 lakh variants are what fit)
    fit = []
    for m in d.models:
        inside = [p for _, p in d.model_prices(m["model_key"]) if lo <= p <= hi]
        if inside:
            fit.append((min(inside), m["model_key"]))
    fit.sort()
    if not fit:
        return budget_answer(max(lo_l, hi_l), en)
    parts = [_pick(en, f"{short_name(k)} ka {rupees(p, en)} wala variant", f"the {short_name(k)} variant at {rupees(p, en)}") for p, k in fit[:3]]
    band = f"{money(int(lo))} se {money(int(hi))}" if not en else f"{money(int(lo))} to {money(int(hi))}"
    return Reply("budget", _pick(en, f"{band} ke budget mein ex-showroom ke hisaab se " + ", ".join(parts) + " milte hain. Family ke liye chahiye ya daily drive ke liye?",
                                 f"In the {band} range, ex-showroom: " + ", ".join(parts) + ". Is it for the family or daily driving?"),
                 "/price-list", "Price List")


def budget_answer(lakhs: float, en: bool) -> Reply | None:
    d = data()
    cap = lakhs * 100_000
    fit = sorted((d.range_of(m["model_key"])[0], m["model_key"]) for m in d.models if d.range_of(m["model_key"])[0] <= cap)
    if not fit:
        lo = min(d.range_of(m["model_key"])[0] for m in d.models)
        return Reply("budget", _pick(en, f"Toyota ki range {rupees(lo, en)} ex-showroom se shuru hoti hai. Thoda budget badhayein toh Glanza sabse accha option hai; test drive book karun?",
                                     f"Toyota prices start at {rupees(lo, en)} ex-showroom. The Glanza is the closest option; shall I book a test drive?"), "/price-list", "Price List")
    top = fit[-3:][::-1]
    parts = [_pick(en, f"{short_name(k)} {rupees(p, en)} se", f"the {short_name(k)} from {rupees(p, en)}") for p, k in top]
    return Reply("budget", _pick(en, f"{money(int(cap))} ke budget mein ex-showroom ke hisaab se " + ", ".join(parts) + " aa jaati hai. Family ke liye chahiye ya daily drive ke liye?",
                                 f"Within {money(int(cap))}, ex-showroom: " + ", ".join(parts) + ". Is it for the family or daily driving?"),
                 "/price-list", "Price List")


MILEAGE_UNVERIFIED = {"hycross"}     # owner to confirm the figure in models.json before it is spoken


def model_facts(text: str, k: str, en: bool) -> Reply:
    m = data().by_key[k]
    low = norm(text)
    nm = short_name(k)
    if MILEAGE_RE.search(low):
        mil = spoken_spec(m.get('mileage_text')).replace("(ARAI)", "").strip()
        if "electric" in (m.get("fuel_types") or []):
            body = _pick(en, f"{nm} electric hai, aur iski certified range ek full charge par {mil} hai.",
                         f"The {nm} is electric, with a certified range of {mil} on a full charge.")
        elif k in MILEAGE_UNVERIFIED or (re.search(r"\bhybrid\b|हाइब्रिड", low, _I) and "hybrid" not in mil.lower()):
            # never the petrol figure for a hybrid ask; Hycross's 22.16 km/l (a CVT petrol figure) is held for the
            # owner's check (sales QA #20, S2S hand-over 2026-12-09)
            body = _pick(en, f"{nm} ki {'hybrid ' if re.search(r'hybrid|हाइब्रिड', low, _I) else ''}mileage ka verified figure mere data mein listed nahi hai; sales team exact figure bata degi.",
                         f"The {nm}'s {'hybrid ' if re.search(r'hybrid|हाइब्रिड', low, _I) else ''}mileage isn't listed in my verified data; the sales team will give you the exact figure.")
        else:
            body = _pick(en, f"{nm} ki company-certified mileage {mil} hai.", f"The {nm}'s certified mileage is {mil}.")
    elif SEAT_RE.search(low):
        body = _pick(en, f"{nm} {_seat_body(m)} hai.", f"The {nm} is a {_seat_body(m)}.")
    elif AIRBAG_RE.search(low) and m.get("airbags"):
        body = _pick(en, f"{nm} mein {m['airbags']} airbags milte hain.", f"The {nm} comes with {m['airbags']} airbags.")
    elif ENGINE_RE.search(low):
        body = _pick(en, f"{nm} mein {spoken_spec(m.get('engine_text')).replace(' or ', ' ya ')} engine hai.", f"The {nm} has a {spoken_spec(m.get('engine_text'))} engine.")
        pw, tq = _power_torque(k)
        pw, tq = _first_figure(pw, "PS") or _first_figure(pw, "kW"), _first_figure(tq, "Nm")
        if pw or tq:
            both = " aur ".join(x for x in (pw and f"{pw} power", tq and f"{tq} torque") if x)
            both_en = " and ".join(x for x in (pw and f"{pw} of power", tq and f"{tq} of torque") if x)
            body += " " + _pick(en, f"Website ke hisaab se {both} milta hai.", f"Per the website it makes {both_en}.")
    elif TRANS_RE.search(low):
        body = _pick(en, f"{nm} ke gearbox options: {spoken_spec(m.get('transmission_text'))}.", f"The {nm} gearbox options: {spoken_spec(m.get('transmission_text'))}.")
    elif FUEL_RE.search(low):
        fuels = ", ".join(_fuel_names(m))
        body = _pick(en, f"{nm} {fuels} mein aati hai.", f"The {nm} comes in {fuels}.")
    else:
        lo, hi = data().range_of(k)
        fuels = " aur ".join(_fuel_names(m)) if not en else " and ".join(_fuel_names(m))
        body = _pick(en, f"{m['name']} ek {_seat_body(m)} hai, {fuels} mein, aur iski ex-showroom Delhi price {rupees(lo, en)} se shuru hoti hai.",
                     f"The {m['name']} is a {_seat_body(m)} in {fuels}, starting at {rupees(lo, en)} ex-showroom Delhi.")
    return Reply("model", body + " " + _pick(en, "Test drive book karun?", "Shall I book a test drive?"), f"/vehicle/{k}", m["name"])


DURATION_RE = re.compile(r"\b(kitni\s+der|kitna\s+time|kitne\s+(?:ghante|ghanton|din|dino)|how\s+long|how\s+many\s+days|time\s+lag\w*|kab\s+tak\s+(?:ho|ready|tayyar|milegi\s+gaadi\s+wapas))\b|"
                         r"कितनी\s*देर|कितना\s*(?:टाइम|time)|कितने\s*घंटे|(?:time|टाइम)\s*(?:लगेगा|लगता|लगेगी|लग\s*जा)", _I)
# brochure asks (owner 2026-12-04): the word in its spellings, or "send me the details / specs / price list / photos"
BROCHURE_RE = re.compile(r"\b(bro?ch?u?r\w*|brou?ch\w*|bros+h?[aeiou]r\w*|broc+h?ar\w*|catalou?g\w*|katalog\w*|cat(?:a|e)log\w*|"
                         r"spec\s*-?\s*sheets?)\b|ब्रोशर|ब्रोचर|ब्रॉशर|ब्रोशर|कैटलॉग|कैटलाग|कॅटलॉग", _I)
BRO_SEND_RE = re.compile(r"\b(bhej\w*|bhij\w*|bhje|send\w*|sent|share\s+(?:karo|kar\s+do|kardo|kijiye|karna|kare\w*)|forward\w*|"
                         r"mail\s+kar\w*|whats\s*-?\s*app\s+(?:par|pe|per|pr|on|kar\w*)|on\s+whats\s*-?\s*app)\b|भेज|भिजवा|सेंड|शेयर|व्हाट्स\S*\s*(?:पर|पे|में)", _I)
BRO_WHAT_RE = re.compile(r"\b(details?|detial\w*|jaa?nkaa?ri|info\w*|specs?|specifications?|spec\s+list|features?\s+(?:ki\s+)?list|"
                         r"price\s*-?\s*list|rate\s*-?\s*list|pdf|photos?|pics?|pictures?|images?|variants?\s+(?:ki\s+)?list|"
                         r"list\s+of\s+variants|sab\s*kuch|sab\s+details|everything|all\s+about|padhne|to\s+read)\b|जानकारी|डिटेल|पीडीएफ|फोटो", _I)
# "service ka bill bhejo", "invoice", "booking confirmation", "location bhejo": not a brochure
NOT_BROCHURE_RE = re.compile(r"\b(bill\w*|invoice\w*|receipt\w*|rasee?d|bookings?\s+(?:ki\s+|ka\s+|ke\s+)?(?:confirm\w*|details?|status)|"
                             r"confirmation|locations?|loc|address|addres|map|pin|otp|quotation|quote|payment\w*|policy|"
                             r"job\s*card|estimate|challan|rc|documents?)\b|बिल|लोकेशन|पता|इनवॉइस", _I)


def is_brochure_ask(text: str) -> bool:
    """A brochure request in any wording: "brochure/broucher/ब्रोशर", "catalogue", "pdf bhejo", "details bhej do",
    "specs / price list / photos aur details bhejo", "Hycross ke baare mein sab kuch bhejo", "send me the details".
    Not: "service ka bill bhejo", "invoice", "booking confirmation bhejo", "location bhejo"."""
    low = norm(text)
    if BROCHURE_RE.search(low):
        return True
    # STT mishears "brochure" (owner 2026-12-04: "व्हाट्सएप में ब्राउज़र भेज दीजिए", "इसका प्रोजर सेंड कर दीजिए")
    if re.search(r"\bbrowser\b|ब्राउज़र|ब्राउजर|प्रोजर|प्रोशर|ब्रोसर|ब्रोज़र|ब्रोजर|बरोशर", low) and (
            BRO_SEND_RE.search(low) or re.search(r"whats\s*-?\s*app|व्हाट्स|सेंड", low)):
        return True
    if NOT_BROCHURE_RE.search(low) or SERVICE_RE.search(low) or TD_RE.search(low) or INSURANCE_RE.search(low):
        return False
    if re.search(r"\bpdf\b|पीडीएफ", low):
        return True
    return bool(BRO_SEND_RE.search(low) and BRO_WHAT_RE.search(low))


# the brochure WhatsApp (click-to-chat). Owner 2026-12-07: brochures go to 87966 18734 (was the sales / service line
# 96431 01006, which stays the number Neha speaks for calls). HUMAN_BOT_BROCHURE_WA overrides (digits with 91).
WA_DEALER = re.sub(r"\D", "", os.getenv("HUMAN_BOT_BROCHURE_WA") or "") or "918796618734"
SITE = "https://www.galaxytoyota.in"
PDFS = Path(os.getenv("HUMAN_BOT_TOYOTA_PDFS") or BOT.parent / "crawl" / "pdfs.jsonl")
# the site's /assets/brochure/<slug>.pdf names -> model keys (Ebella: listed on /brochure but the file is missing)
PDF_SLUGS = {"toyota-glanza": "glanza", "toyota-urban-cruiser-taisor": "taisor", "toyota-rumion": "rumion",
             "toyota-urban-cruiser-hyrryder": "hyryder", "toyota-urban-cruiser-hyryder": "hyryder",
             "toyota-urban-cruiser-ebella": "ebella", "toyota-innova-crysta": "crysta", "toyota-innova-hycross": "hycross",
             "toyota-hilux": "hilux", "toyota-fortuner": "fortuner", "toyota-legender": "legender",
             "toyota-camry": "camry", "toyota-vellfire": "vellfire", "toyota-land-cruiser-300": "lc300"}
_PDF_MAP: dict | None = None


def brochure_pdf(key: str) -> dict | None:
    """{"url", "filename"} of the model's brochure PDF on galaxytoyota.in (crawl/pdfs.jsonl: the /brochure page's
    /assets/brochure/ files first, then the blogs' /public/image/ copies), or None when the site has none."""
    global _PDF_MAP
    if _PDF_MAP is None:
        _PDF_MAP = {}
        try:
            rows = [json.loads(l) for l in PDFS.read_text(encoding="utf-8").splitlines() if l.strip()]
        except (OSError, ValueError):
            rows = []
        rows.sort(key=lambda r: "/assets/brochure/" not in r.get("url", ""))
        for r in rows:
            u = r.get("url", "")
            k = PDF_SLUGS.get(u.rsplit("/", 1)[-1].removesuffix(".pdf"))
            if k and r.get("downloaded") and r.get("status") == 200 and k not in _PDF_MAP:
                _PDF_MAP[k] = {"url": u, "filename": data().by_key[k]["name"].replace(" ", "-") + "-Brochure.pdf"}
    return _PDF_MAP.get(key)


def wa_links(text: str) -> tuple[str, str]:
    """Click-to-chat links to the dealer's WhatsApp with the message pre-filled: wa.me (phones) and
    api.whatsapp.com/send (desktop)."""
    from urllib.parse import quote  # noqa: PLC0415
    q = quote(text)
    return f"https://wa.me/{WA_DEALER}?text={q}", f"https://api.whatsapp.com/send?phone={WA_DEALER}&text={q}"


def brochure_actions(key: str | None) -> list[dict]:
    full = data().by_key[key]["name"] if key else "Toyota"
    wa, alt = wa_links(f"Hi, please send me the {full} brochure.")
    acts = [{"kind": "whatsapp", "label": "📄 WhatsApp par brochure paayein", "href": wa, "alt": alt}]
    pdf = brochure_pdf(key) if key else None
    if pdf:
        acts.append({"kind": "pdf", "label": f"⬇ {short_name(key)} brochure PDF download", "href": pdf["url"]})
    elif not key:
        acts.append({"kind": "page", "label": "Sab models ke brochures", "href": SITE + "/brochure"})
    return acts


def _wa_live() -> bool:
    try:
        from llm import whatsapp_send  # noqa: PLC0415
        return whatsapp_send.live()
    except Exception:  # noqa: BLE001
        return False


def brochure_answer(models: list[str], en: bool, phone_known: bool = False) -> Reply:
    """The brochure: the dealer's WhatsApp click-to-chat button (its automation replies with the brochure), the PDF
    link, and the offer to send it to the customer's own WhatsApp after they give (and confirm) their number."""
    if not models:
        return Reply("brochure_which", _pick(en, "Kaunse model ka brochure chahiye, jaise Fortuner, Innova Hycross ya Hyryder? "
                                                 "Sab models ke brochures Brochure page par bhi hain, maine screen par khol diya hai.",
                                             "Sure! Which model's brochure would you like, for example the Fortuner, Innova Hycross or Hyryder? "
                                             "All the brochures are also on the Brochure page, which I've opened for you."),
                     "/brochure", "Brochures", actions=brochure_actions(None))
    k = models[0]
    nm = short_name(k)
    live = _wa_live()
    if phone_known:
        ask_hi, ask_en = "", ""
    elif live:
        ask_hi = " Ya apna WhatsApp number bata dijiye, main seedha aapke WhatsApp par bhej deti hoon."
        ask_en = " Or share your WhatsApp number and I'll send it straight to your WhatsApp."
    else:
        ask_hi = " Ya apna WhatsApp number bata dijiye, team aapke WhatsApp par bhej degi."
        ask_en = " Or share your WhatsApp number and the team will send it to your WhatsApp."
    if brochure_pdf(k):
        hi = (f"{nm} ka brochure screen par 'WhatsApp par brochure paayein' button dabate hi Galaxy Toyota ke "
              f"WhatsApp se aa jaayega, aur PDF download ka link bhi wahin hai.{ask_hi}")
        eng = (f"Sure! Tap 'WhatsApp par brochure paayein' on the screen and Galaxy Toyota's WhatsApp sends you the {nm} "
               f"brochure; the PDF download link is right there too.{ask_en}")
    else:
        hi = (f"{nm} ka brochure abhi website par nahi hai ji, par screen par 'WhatsApp par brochure paayein' button se "
              f"Galaxy Toyota ke WhatsApp par maang sakte hain.{ask_hi}")
        eng = (f"The {nm} brochure isn't on the website yet, but you can ask for it on Galaxy Toyota's WhatsApp with "
               f"the 'WhatsApp par brochure paayein' button.{ask_en}")
    return Reply("brochure", _pick(en, hi, eng), "/brochure", "Brochures", actions=brochure_actions(k))
FREE_SERVICE_RE = re.compile(r"\b(free\s+service\w*|pehli\s+service|first\s+service|1st\s+service)\b|फ्री\s*सर्विस|पहली\s*सर्विस", _I)
COLOUR_RE = re.compile(r"\b(colou?rs?|kalar|rang|shade\w*)\b|कलर|रंग", _I)
BODYSHOP_RE = re.compile(r"\b(body\s*shop|bodyshop|body\s+se\s+baat)\b|बॉडी\s*शॉप", _I)
COMPLAINT_RE = re.compile(r"\b(complaint|complain|shikayat|shikaayat|bura\s+experience|bekar\s+service|ghatiya|escalat\w*)\b|शिकायत|कंप्लेंट", _I)
DOCS_RE = re.compile(r"\b(documents?|docs|kagaz\w*|kaagaz\w*|papers?|paperwork|kya\s+kya\s+(?:chahiye|lagega|dena)|pan\s*card|"
                     r"aadhaa?r|kyc|address\s+proof|id\s+proof)\b|दस्तावेज|कागज|आधार|पैन", _I)


def docs_answer(text: str, en: bool) -> Reply:
    """The finance page's document list (car loan); for a test drive only the driving licence."""
    low = norm(text)
    if TD_RE.search(low):
        return Reply("docs", _pick(en, "Test drive ke liye bas apna original driving license saath laiyega. Kaunse model ki test drive book karun?",
                                   "For a test drive just bring your original driving licence. Which model shall I book?"), "/book-test-drive", "Book Test Drive")
    # "aadhaar card mera UP ka hai": registration with another state's address (eval sal-203/204), not the loan list
    if re.search(r"\b(aadhaa?r|adhar|address\s+proof)\b|आधार", low, _I) and (OUTSIDE_RE.search(low) or re.search(r"\b(delhi|dilli)\s+ka\b|दिल्ली\s*का", low, _I)):
        return Reply("docs", _pick(en, "Doosre state ke address par Delhi mein gaadi ka registration ho sakta hai ya nahi, aur kaunsa address proof chahiye, yeh RTO ke rules se sales team confirm karti hai. Main sales team se call karwa doon?",
                                   "Whether a car can be registered in Delhi on another state's address, and which address proof is needed, the sales team confirms from the RTO rules. Shall I have the sales team call you?"),
                     "/contact", "Contact Us")
    # a bare "document" with no loan word: which documents (eval ser-314, sal-205), not the car-loan list
    if not EMI_RE.search(low) and not re.search(r"\b(loan|finance|bank)\b|लोन|फ़ाइनेंस|फाइनेंस", low, _I):
        return Reply("docs", _pick(en, "Kis cheez ke documents chahiye: car loan, insurance, gaadi ka registration, ya service? Bataiye, main wahi list batati hoon.",
                                   "Documents for what: a car loan, insurance, registration, or a service? Tell me and I'll give that list."),
                     "/contact", "Contact Us")
    return Reply("docs", _pick(
        en, "Car loan ke documents: ID proof jaise Aadhaar, passport ya driving license, address proof, income proof yaani salary slips, ITR ya bank statement, do passport size photos aur gaadi ka quotation chahiye. Self-employed ho toh pichhle 2 saal ki ITR aur business proof bhi. Main finance team se call karwa doon?",
        "For a car loan you need ID proof such as Aadhaar, passport or driving licence, address proof, income proof like salary slips, ITR or bank statements, two passport-size photos and the vehicle quotation. If self-employed, the last 2 years' ITR and business proof too. Shall I have the finance team call you?"),
        "/finance", "Finance")


_PAGE_TEXT: dict[str, str] | None = None
SNAPSHOT = Path(os.getenv("HUMAN_BOT_SITE_SNAPSHOT") or BOT.parent / "data" / "site_snapshot" / "galaxytoyota_pages.jsonl.gz")


def page_text(key: str) -> str:
    """Lower-case visible text of the model's own website page (/vehicle/<key>) from the site snapshot."""
    global _PAGE_TEXT
    if _PAGE_TEXT is None:
        import gzip  # noqa: PLC0415
        import html as _html  # noqa: PLC0415
        out: dict[str, str] = {}
        try:
            opener = gzip.open if SNAPSHOT.suffix == ".gz" else open
            with opener(SNAPSHOT, "rt", encoding="utf-8") as fh:
                for line in fh:
                    d = json.loads(line)
                    m = re.search(r"/vehicle/([a-z0-9-]+)/?$", d.get("url") or "")
                    if m and d.get("html"):
                        h = re.sub(r"(?is)<(script|style|svg)[^>]*>.*?</\1>", " ", d["html"])
                        out[m.group(1)] = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", h))).lower()
        except (OSError, ValueError) as ex:
            print(f"[toyota] snapshot not readable: {ex}", flush=True)
        _PAGE_TEXT = out
    return _PAGE_TEXT.get(key, "")


def feature_answer(text: str, models: list[str], en: bool) -> Reply | None:
    """'Fortuner mein sunroof hai?': yes only when the model's own website page names the feature; otherwise an
    honest 'not listed, the team confirms' (2026-12-03 bench: the model said the Fortuner has a sunroof)."""
    low = norm(text)
    hit = next(((hi, eng, words) for rx, hi, eng, words in FEATURE_RES if rx.search(low)), None)
    if not hit:
        return None
    hi, eng, words = hit
    if not models:
        return Reply("feature", _pick(en, f"{hi} kaunse model mein chahiye? Model bataiye, main uski feature list dekh kar batati hoon.",
                                      f"Which model would you like {eng} in? Tell me the model and I'll check its feature list."))
    k = models[0]
    nm = short_name(k)
    txt = page_text(k)
    if txt and any(w in txt for w in words):
        line = _pick(en, f"Ji, website ke hisaab se {nm} mein {hi} milta hai, lekin kuch features sirf upper variants mein hote hain. Variant-wise list sales team confirm kar degi; test drive mein khud dekhna chahenge?",
                     f"Yes, per the website the {nm} offers {eng}, though some features are only on the upper variants. The sales team will confirm by variant; would you like to see it on a test drive?")
    else:
        line = _pick(en, f"{nm} ki website feature list mein {hi} ka zikr nahi hai, isliye main pakka nahi bol sakti. Sales team variant-wise confirm kar degi; main unse call karwa doon?",
                     f"The {nm}'s feature list on the website doesn't mention {eng}, so I can't confirm it. The sales team can check by variant; shall I have them call you?")
    return Reply("feature", line, f"/vehicle/{k}", data().by_key[k]["name"])


# ------------------------------------------------------------------------- deeper data answers (2026-12-07 speed pass)
# Owner: "answer Toyota questions almost instantly and exactly, no thinking pauses, no made-up answers". The route probe
# sent variants, spec rows (ground clearance, boot space, turbo...), feature lists, two-model comparisons and "best family
# car" to the model (1-4.5 s, sometimes the offline line). These answer in ~10 ms from data/structured (specifications,
# variants, pricing, models) and the model's own website page (features); a figure the data does not hold is said to be
# not listed, never guessed.
VARIANTS_RE = re.compile(r"\b(variants?|varients?|veriants?|variyant\w*|varient\w*|trims?|grades?|versions?|"
                         # "Glanza ka model kaun sa hai" (owner 2026-12-10: got nothing): with a car named, its variants
                         r"models?\s+(?:kaun|kon|konsa|kaunsa|kaunse|konse|which)\w*|(?:kaun|kon)\s*(?:sa|se|si)\s+models?)\b"
                         r"|वेरिएंट|वैरिएंट|वेरियंट|मॉडल\s*कौन|कौन\s*(?:सा|से)\s*मॉडल", _I)
TOP_RE = re.compile(r"\b(top\s*-?\s*(?:model|variant|end|wala|wali|ka|ki)|top|highest|fully\s+loaded|sabse\s+(?:mehenga|mehnga|mehngi|mahenga|upar\s+wala|top))\b|टॉप", _I)
BASE_RE = re.compile(r"\b(base\s*-?\s*(?:model|variant|wala|wali|ka|ki)?|lowest|entry\s*-?\s*(?:level|model)|sabse\s+(?:sasta|sasti|neeche\s+wala))\b|बेस", _I)
# (key, spoken forms, labels in specifications.json, Hinglish name, its genitive, English name)
SPEC_ASKS = [
    ("ground", r"ground\s*-?\s*clear\w*|clearance|neeche\s+se\s+(?:kitni\s+)?(?:oonchi|unchi|height)|ग्राउंड\s*क्लीयरेंस",
     ("Ground Clearance",), "ground clearance", "ki", "ground clearance"),
    ("boot", r"boot\s*-?\s*space|\bboot\b|\bdi(?:c?k|g)g?[iy]e?\b|dickey|luggage\s*(?:space)?|saman\s+(?:ki\s+|rakhne\s+ki\s+)?jagah|\btrunk\b|बूट\s*स्पेस|डिक्की|डिग्गी",
     ("Boot Space",), "boot space", "ka", "boot space"),
    ("tank", r"fuel\s*-?\s*tank|petrol\s+tank|diesel\s+tank|tank\s+(?:capacity|kitn\w*|ki\s+capacity|kitne\s+litre)|tanki|टंकी|टैंक",
     ("Fuel Tank Capacity",), "fuel tank capacity", "ki", "fuel tank capacity"),
    ("wheelbase", r"wheel\s*-?\s*base|व्हीलबेस", ("Wheelbase",), "wheelbase", "ka", "wheelbase"),
    ("dims", r"dimensions?|\blength\b|lambai|lambaai|chaudai|chaudaai|\bwidth\b|\bheight\b|oonchai|unchai|"
             r"kitni\s+(?:lambi|badi|chaudi|oonchi|unchi)|kitna\s+(?:lamba|bada)|\bsize\b|लंबाई|चौड़ाई|ऊंचाई|साइज",
     ("Overall (L × W × H)", "Overall (L x W x H)"), "size", "ka", "dimensions"),
    ("turning", r"turning\s+radius", ("Min. Turning Radius",), "minimum turning radius", "ka", "minimum turning radius"),
    ("wading", r"water\s*-?\s*wading|wading", ("Water Wading Capacity",), "water wading capacity", "ki", "water wading capacity"),
    ("power", r"\b(?:power|bhp|ps|hp|horse\s*-?\s*power|taakat|takat|paawar)\b|पावर|ताकत|हॉर्सपावर",
     ("Power", "Max. Power"), "power", "ki", "power"),
    ("torque", r"\btorque\b|\btork\b|टॉर्क", ("Torque", "Max. Torque"), "torque", "ka", "torque"),
    ("battery", r"battery\s+(?:capacity|size|kitni\s+badi|kitne\s+kwh)|\bkwh\b|बैटरी\s+कैपेसिटी",
     ("Engine",), "battery", "ki", "battery"),
]
SPEC_RES = [(k, re.compile(r"(?:" + rx + r")", _I), labels, hi, gen, eng) for k, rx, labels, hi, gen, eng in SPEC_ASKS]
SPEC_ANY_RE = re.compile("|".join(f"(?:{rx})" for _, rx, *_ in SPEC_ASKS), _I)
TURBO_RE = re.compile(r"\bturbo\w*\b|टर्बो", _I)
OPINION_TAIL_RE = re.compile(r"\b(?:aur|and|par|lekin|but)\b.{0,40}\b(?:theek|thik|achhi|acchi|achi|accha|achha|sahi|kaisi|kaisa|"
                             r"suitable|worth|comfortable|good)\b", _I)
SAFETY_RE = re.compile(r"\b(ncap|bharat\s+ncap|global\s+ncap|safety\s+ratings?|star\s+ratings?|crash\s*-?\s*test\w*|\d\s*-?\s*stars?|"
                       r"kitni\s+safe|kitna\s+safe|safe\s+(?:hai|h|he)|safe\s+(?:gaa?di|car|suv)|how\s+safe|is\s+it\s+safe|safety|surakshit|suraksha)\b|\bsafe\s*\??\s*$|सेफ्टी|सुरक्षा|सेफ", _I)
SAFETY_RATING_RE = re.compile(r"\b(ncap|ratings?|stars?|crash\s*-?\s*test\w*)\b|रेटिंग|स्टार", _I)
FEATURES_ASK_RE = re.compile(r"\b(features?|feechar\w*|fichar\w*|feachers?|highlights?|khasiyat\w*|khaasiyat\w*|khoobi\w*|khubi\w*|"
                             r"equipment|kya\s+kya\s+(?:milta|milte|milega|milenge|hai|hain|aata|aate)|"
                             r"what\s+(?:does\s+it|do\s+you)\s+(?:get|have|offer))\b|फीचर|फ़ीचर|खासियत", _I)
COMPARE_RE = re.compile(r"\b(vs\.?|versus|v/s|compar\w*|farak|fark|farq|difference|differ\w*|antar|better|behtar|"
                        r"achhi|acchi|achi|accha|achha|acha|best|kaun\s*si|kaunsi|konsi|kon\s*si|kaun\s+zyada|which\s+(?:one|is)|"
                        r"ya\s+phir|or\s+the)\b|फर्क|फ़र्क|अंतर|बेहतर|तुलना|कौन\s*सी", _I)
# recommendations from the data only: seats, price, body type, fuel, mileage (never "X is the best car")
RECO_RE = re.compile(r"\b(best|sabse\s+(?:achhi|acchi|achi|badhiya|sahi|best|zyada)|achhi|acchi|achi|badhiya|suggest\w*|recommend\w*|"
                     r"sujhao|salah|advice|kaun\s*si|kaunsi|konsi|kon\s*si|which|what\s+(?:car|model)|options?|"
                     r"(?:lu|loon|lun|lein|le|leni|lena)\s*\??$)\b|सबसे\s*अच्छी|कौन\s*सी|सुझाव", _I)
BUY_RE = re.compile(r"\b(chahiye|chaiye|chahie|leni|lena|kharid\w*|buy|buying|purchase|suggest\w*|recommend\w*|bata\s+do|batao|bataiye|"
                    r"dikhao|dekh\s+rahe|dekh\s+raha|dekh\s+rahi|looking\s+for)\b|चाहिए|खरीद", _I)
DESCRIBE_RE = re.compile(r"\b(kaisi|kaisa|kaise)\s+(?:chalti|chalta|chalegi|rehti|rahti|perform\w*|lagti|hoti)\b|"
                         r"\bhow\s+(?:does|do|is|are)\b|\bkyun\b|\bwhy\b", _I)
# "Hycross hybrid ka driving experience kaisa hai?": a descriptive question, not the fuel list -> the model
FEEL_RE = re.compile(r"\b(experience|anubhav|feel|comfort\w*|smooth\w*|refine\w*|performance|chalane\s+mein)\b", _I)
CAR_WORD_RE = re.compile(r"\b(cars?|gaadi|gadi|gaadiyan|suv|mpv|model|options?|hatchback|sedan|vehicle)\b|गाड़ी|कार", _I)
RECO_USES = [   # (use, spoken cues), first match wins
    ("electric", r"\belectric\b|\bev\b|battery\s+wali|charging\s+wali|इलेक्ट्रिक"),
    ("offroad", r"off\s*-?\s*road\w*|pahad\w*|pahaad\w*|\bhills?\b|mountain\w*|4\s*x\s*4|4wd|kachch?a|rough\s+road|पहाड़"),
    ("luxury", r"luxury|lavish|\bvip\b|shaandaar|shandar|lagzari|लग्जरी"),
    ("family", r"family|famly|parivar|pariwar|ghar\s+ke\s+(?:log|liye|sab)|7\s*-?\s*seat\w*|8\s*-?\s*seat\w*|saat\s+log|bach{1,2}[eo]|kids|joint|"
               r"परिवार|फैमिली"),
    ("highway", r"highway|long\s+drive|lambi\s+(?:drive|yatra|trip|doori)|touring|outstation|road\s+trip|हाईवे"),
    ("city", r"\bcity\b|shehar|sheher|shahar|\bdaily\b|office|traffic|parking|chhoti|compact|शहर"),
    ("mileage", r"mileage|milage|average|fuel\s+efficien\w*|kam\s+kharch|economical|bachat|kifayati|माइलेज"),
    ("first", r"pehli\s+(?:car|gaadi|gadi)|first\s+car|beginner|naya\s+driver|seekh"),
    ("budget", r"\bsasti\b|\bsasta\b|\bcheap\w*|affordable|kam\s+(?:price|daam|budget|keemat)|low\s+budget|सस्ती"),
]
RECO_USE_RES = [(u, re.compile(r"(?:" + rx + r")", _I)) for u, rx in RECO_USES]
# variant filters that the site's own variant NAMES carry (variants.json fuel / gearbox fields are not reliable)
VARIANT_TOKENS = [("cng", r"\bcng\b|सीएनजी", r"\bCNG\b"), ("hybrid", r"\bhybrid\b|हाइब्रिड", r"\bHybrid\b"),
                  ("turbo", r"\bturbo\b|टर्बो", r"\bTurbo\b"), ("4x4", r"4\s*x\s*4|4\s*by\s*4|\bfour\s*(?:by|x)\s*four\b|\b4wd\b|four\s+wheel", r"4x4"),
                  ("4x2", r"4\s*x\s*2|4\s*by\s*2|\bfour\s*(?:by|x)\s*two\b|\b2wd\b", r"4x2")]
# what the model's own website page lists (page_text); (page words, Hinglish, English); one per group
PAGE_FEATURES = [
    (("panoramic sunroof",), "panoramic sunroof", "a panoramic sunroof", "roof"),
    (("sunroof",), "sunroof", "a sunroof", "roof"),
    (("dynamic radar cruise control", "lane trace assist", "pre-collision", "toyota safety sense"), "ADAS", "ADAS", "adas"),
    (("360-degree", "360 degree"), "360 degree camera", "a 360-degree camera", "cam"),
    (("ventilated front seats", "ventilated seats"), "ventilated seats", "ventilated seats", "vent"),
    (("head-up display",), "head-up display", "a head-up display", "hud"),
    (("jbl",), "JBL sound system", "JBL audio", "audio"),
    (("three-zone automatic climate control",), "three-zone climate control", "three-zone climate control", "clim"),
    (("dual-zone automatic climate control",), "dual-zone climate control", "dual-zone climate control", "clim"),
    (("automatic climate control",), "automatic climate control", "automatic climate control", "clim"),
    (("wireless apple carplay",), "wireless Apple CarPlay aur Android Auto", "wireless Apple CarPlay and Android Auto", "cp"),
    (("wireless charger",), "wireless charger", "a wireless charger", "wc"),
    (("ambient lighting",), "ambient lighting", "ambient lighting", "amb"),
    (("powered tailgate", "power back door", "kick sensor"), "powered tailgate", "a powered tailgate", "tail"),
    (("cruise control",), "cruise control", "cruise control", "cc"),
    (("push-button start", "push start"), "push-button start", "push-button start", "push"),
]
PAGE_SAFETY = [
    (("vehicle stability control", "vsc"), "vehicle stability control", "vehicle stability control"),
    (("blind spot monitor",), "blind spot monitor", "a blind spot monitor"),
    (("isofix",), "ISOFIX child seat mounts", "ISOFIX child-seat mounts"),
    (("hill hold", "hill-start assist", "hill start assist", "hill assist"), "hill hold assist", "hill hold assist"),
    (("tyre pressure monitor", "tpms"), "tyre pressure monitor", "tyre pressure monitoring"),
]


def spec_value(k: str, labels) -> str:
    for r in data().spec_by.get(k, []):
        if r.get("label") in labels and (r.get("value") or "").strip():
            return r["value"].strip()
    return ""


def _power_torque(k: str) -> tuple[str, str]:
    """(power, torque) rows of the model; the site swapped them for the Legender ("Power: 500 Nm, Torque: 204 PS")."""
    p, t = spec_value(k, ("Power", "Max. Power")), spec_value(k, ("Torque", "Max. Torque"))
    if p and t and re.search(r"\bNm\b", p) and not re.search(r"\b(?:PS|kW|HP|bhp)\b", p, _I) and re.search(r"\b(?:PS|kW|HP)\b", t, _I):
        p, t = t, p
    return p, t


def _first_figure(v: str, unit: str) -> str:
    """'Petrol 66 kW (89 PS) @ 6,000 rpm' -> '89 PS' (unit 'PS'); '' when the unit is not there."""
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*" + re.escape(unit) + r"\b", v or "")
    return f"{m.group(1)} {unit}" if m else ""


def best_mileage(k: str) -> tuple[float, str]:
    """(the best km per litre figure in the model's certified mileage, its spoken form); electric: (range km, '543 km range')."""
    m = data().by_key[k]
    t = m.get("mileage_text") or ""
    if "electric" in (m.get("fuel_types") or []):
        r = re.search(r"(\d[\d,]*)\s*km\b(?!\s*/)", t)
        return (0.0, f"{r.group(1)} km range") if r else (0.0, "")
    vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:km/l|kmpl)\b", t)]
    return (max(vals), f"{max(vals):g} km per litre") if vals else (0.0, "")


def cng_mileage(k: str) -> float:
    vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*km/kg", data().by_key[k].get("mileage_text") or "")]
    return max(vals) if vals else 0.0


def spoken_dims(v: str) -> str:
    """'3,990 mm L × 1,745 mm W × 1,500 mm H' -> 'length 3,990 mm, width 1,745 mm, height 1,500 mm'."""
    parts = re.findall(r"(\d[\d,.]*)\s*(mm|m)\s*([LWH])\b", v or "")
    nm = {"L": "length", "W": "width", "H": "height"}
    if len(parts) >= 2:
        return ", ".join(f"{nm[c]} {metres(n, u)}" for n, u, c in parts[:3])
    m = re.match(r"\s*([\d,]+)\s*x\s*([\d,]+)\s*x\s*([\d,]+)\s*mm", v or "")
    if m:
        return ", ".join(f"{nm[c]} {metres(m.group(i), 'mm')}" for i, c in ((1, "L"), (2, "W"), (3, "H")))
    one = re.match(r"\s*(\d[\d,]*)\s*mm\s*(Height|Length|Width)\s*$", v or "", re.I)   # Fortuner: "1,835 mm Height"
    if one:
        return f"{one.group(2).lower()} {metres(one.group(1), 'mm')}"
    return metres_in((v or "").replace("×", "x"))


def metres(n: str, unit: str) -> str:
    """'3,990' mm -> '3.99 metre' (the voice said '3 thousand 990 mm'); under a metre stays in mm ('198 mm')."""
    try:
        x = float(n.replace(",", ""))
    except ValueError:
        return f"{n} {unit}"
    if unit == "m":
        return f"{x:g} metre"
    return (f"{x / 1000:.3f}".rstrip("0").rstrip(".") + " metre") if x >= 1000 else f"{x:g} mm"   # exact: 1,835 -> 1.835


def metres_in(t: str) -> str:
    """Every 'N,NNN mm' in a spec value said in metres."""
    return re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*mm\b", lambda mm: metres(mm.group(1), "mm"), t or "")


def _model_line(k: str, en: bool) -> str:
    """'Fortuner 7-seater SUV hai, diesel aur petrol mein' (the body-and-seats sentence a missing figure leans on)."""
    m = data().by_key[k]
    fu = _names_list(list(_fuel_names(m)), en)
    return _pick(en, f"Waise {short_name(k)} {_seat_body(m)} hai, {fu} mein.",
                 f"For reference, the {short_name(k)} is a {_seat_body(m)} in {fu}.")


TD_ASK = ("Test drive book karun?", "Shall I book a test drive?")


def spec_answer(text: str, k: str, en: bool) -> Reply | None:
    """'Fortuner ki ground clearance', 'Hyryder ka boot space', 'Glanza ka fuel tank', 'Fortuner ka power': the row of
    specifications.json; a row the site does not list is said to be not listed (what the page itself says is added)."""
    low = norm(text)
    hit = next(((key, labels, hi, gen, eng) for key, rx, labels, hi, gen, eng in SPEC_RES if rx.search(low)), None)
    if not hit:
        return None
    key, labels, hi, gen, eng = hit
    nm = short_name(k)
    m = data().by_key[k]
    if key in ("power", "torque"):
        val = _power_torque(k)[0 if key == "power" else 1]
    elif key == "battery":
        val = spec_value(k, labels) if "electric" in (m.get("fuel_types") or []) else ""
    else:
        val = spec_value(k, labels)
    path, title = f"/vehicle/{k}", m["name"]
    if val:
        said = spoken_dims(val) if key == "dims" else metres_in(spoken_spec(val))
        return Reply("spec", _pick(en, f"Website ki spec list ke hisaab se {nm} {gen} {hi} {said} hai. {TD_ASK[0]}",
                                   f"Per the website's spec sheet, the {nm}'s {eng} is {said}. {TD_ASK[1]}"), path, title)
    page = page_text(k)
    said_hi = said_en = ""
    if key == "ground" and "high ground clearance" in page:
        said_hi, said_en = " Website bas itna kehti hai ki isme high ground clearance hai.", " The website only says it has high ground clearance."
    dims = spec_value(k, ("Overall (L × W × H)", "Overall (L x W x H)"))
    ref = (_pick(en, f" Website par iska size {spoken_dims(dims)} diya hai.", f" The website lists its size as {spoken_dims(dims)}.")
           if dims and key in ("ground", "boot", "dims") and re.search(r"\d", dims) else " " + _model_line(k, en))
    return Reply("spec_missing", _pick(
        en, f"{nm} {gen} {hi} website ki spec list mein listed nahi hai, isliye main andaaza nahi lagaungi.{said_hi}{ref} "
            "Showroom par team brochure se exact figure confirm kar degi; test drive book karun?",
        f"The {nm}'s {eng} isn't listed in the website's spec sheet, so I won't guess.{said_en}{ref} "
        "The showroom team can confirm the exact figure from the brochure; shall I book a test drive?"), path, title)


def turbo_answer(k: str, en: bool) -> Reply:
    """'Taisor turbo hai kya': the turbo parts of the engine / power / torque rows and the turbo variants, else 'not listed'."""
    nm, m = short_name(k), data().by_key[k]
    segs: dict[str, str] = {}
    for r in data().spec_by.get(k, []):
        if r.get("label") in ("Engine", "Power", "Torque", "Max. Power", "Max. Torque"):
            for part in re.split(r"\s+[·/]\s+|\s+—\s+", r.get("value") or ""):
                if "turbo" in part.lower():
                    segs.setdefault(r["label"].replace("Max. ", ""), part.strip())
    vs = [(n, p) for n, p in data().model_prices(k) if "turbo" in n.lower()]
    if not segs and "turbo" not in (m.get("engine_text") or "").lower():
        return Reply("turbo", _pick(en, f"Website ki spec list mein {nm} ke saath turbo engine ka zikr nahi hai; iska engine {spoken_spec(m.get('engine_text'))} hai. {TD_ASK[0]}",
                                    f"The website's spec sheet doesn't list a turbo engine for the {nm}; it has a {spoken_spec(m.get('engine_text'))} engine. {TD_ASK[1]}"),
                     f"/vehicle/{k}", m["name"])
    eng_txt = re.sub(r"\s*\(.*?\)", "", segs.get("Engine") or m.get("engine_text") or "").strip()
    pw, tq = _first_figure(segs.get("Power", ""), "PS"), _first_figure(segs.get("Torque", ""), "Nm")
    figs = " aur ".join(x for x in (pw and f"{pw} power", tq and f"{tq} torque") if x)
    figs_en = " and ".join(x for x in (pw and f"{pw}", tq and f"{tq}") if x)
    hi = f"Ji haan, {nm} mein {spoken_spec(eng_txt)} engine ka option hai" + (f", {figs} ke saath" if figs else "") + "."
    eng = f"Yes, the {nm} has a {spoken_spec(eng_txt)} option" + (f" making {figs_en}" if figs_en else "") + "."
    if vs:
        lo = min(p for _, p in vs)
        hi += f" Turbo variants {rupees(lo, en)} se shuru hote hain, ex-showroom Delhi."
        eng += f" The turbo variants start at {rupees(lo, en)} ex-showroom Delhi."
    return Reply("turbo", _pick(en, hi + " " + TD_ASK[0], eng + " " + TD_ASK[1]), f"/vehicle/{k}", m["name"])


def _names_list(names: list[str], en: bool) -> str:
    names = [n.replace("(O)", " O").replace("  ", " ").strip() for n in names]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + _pick(en, " aur ", " and ") + names[-1]


def variants_answer(text: str, k: str, en: bool) -> Reply:
    """'Hycross ke variants batao': the variant names (or grades) with the base and top ex-showroom prices; 'Fortuner 4x4
    kaunse variant mein' / 'Hyryder CNG variants': only the variants whose names carry it."""
    d, low, nm = data(), norm(text), short_name(k)
    ps = d.model_prices(k)
    path, title = f"/vehicle/{k}", d.by_key[k]["name"]
    for key, ask, name_rx in VARIANT_TOKENS:
        if re.search(ask, low, _I):
            sel = [(n, p) for n, p in ps if re.search(name_rx, n)]
            if not sel:
                return Reply("variants", _pick(en, f"Website ki price list mein {nm} ka koi {key.upper() if key != 'hybrid' else 'hybrid'} variant listed nahi hai. "
                                                   f"{nm} ke variants {rupees(min(p for _, p in ps), en)} se shuru hote hain, ex-showroom Delhi. Kaunsa variant dekhna chahenge?",
                                               f"The website's price list has no {key} variant of the {nm}. Its variants start at {rupees(min(p for _, p in ps), en)} ex-showroom Delhi. Which variant would you like?"),
                             path, title)
            if len(sel) <= 4:
                lst = ", ".join(f"{n} {rupees(p, en)}" for n, p in sel[:-1]) + (_pick(en, " aur ", " and ") if len(sel) > 1 else "") + f"{sel[-1][0]} {rupees(sel[-1][1], en)}"
                return Reply("variants", _pick(en, f"{nm} ke {key} variants hain: {lst}, ex-showroom Delhi. Inmein se kaunsa dekhna chahenge?",
                                               f"The {nm}'s {key} variants are {lst}, ex-showroom Delhi. Which one would you like?"), path, title)
            lo, hi_ = min(p for _, p in sel), max(p for _, p in sel)
            return Reply("variants", _pick(en, f"{nm} ke {len(sel)} {key} variants hain: {_names_list([n for n, _ in sel], en)}, {rupees(lo, en)} se {rupees(hi_, en)} tak ex-showroom Delhi. Kaunsa dekhna chahenge?",
                                           f"The {nm} has {len(sel)} {key} variants: {_names_list([n for n, _ in sel], True)}, {rupees(lo, en)} to {rupees(hi_, en)} ex-showroom Delhi. Which one would you like?"), path, title)
    if not ps:
        return model_facts("", k, en)
    lo_v, hi_v = min(ps, key=lambda x: x[1]), max(ps, key=lambda x: x[1])
    if len(ps) == 1:
        return Reply("variants", _pick(en, f"{nm} ek hi variant mein aati hai, {lo_v[0]}, {rupees(lo_v[1], en)} ex-showroom Delhi. {TD_ASK[0]}",
                                       f"The {nm} comes in one variant, the {lo_v[0]}, at {rupees(lo_v[1], en)} ex-showroom Delhi. {TD_ASK[1]}"), path, title)
    if len(ps) <= 4:
        lst = ", ".join(f"{n} {rupees(p, en)}" for n, p in ps[:-1]) + _pick(en, " aur ", " and ") + f"{ps[-1][0]} {rupees(ps[-1][1], en)}"
        return Reply("variants", _pick(en, f"{nm} ke {len(ps)} variants hain: {lst}, sab ex-showroom Delhi. Kaunsa variant dekhna chahenge?",
                                       f"The {nm} has {len(ps)} variants: {lst}, all ex-showroom Delhi. Which one would you like?"), path, title)
    # many variants: the grades (first word of the site's names) and the options the names carry
    fuel_words = {"cng", "hybrid", "petrol", "diesel"}
    grades: list[str] = []
    for n, _ in ps:
        g = n.split()[0]
        if g.lower() not in fuel_words and g not in grades and not re.match(r"4x[24]$", g, _I) and "[" not in g:
            grades.append(g)
    opts = [o for o, rx in (("AMT", r"\bAMT\b"), ("automatic", r"\bAT\b"), ("CNG", r"\bCNG\b"), ("hybrid", r"\bHybrid\b"),
                            ("turbo", r"\bTurbo\b"), ("4x4", r"4x4"), ("diesel", r"\bDiesel\b"), ("petrol", r"\bPetrol\b"))
            if any(re.search(rx, n) for n, _ in ps)]
    rng_hi = f"base {lo_v[0]} {rupees(lo_v[1], en)} se top {hi_v[0]} {rupees(hi_v[1], en)} tak, ex-showroom Delhi"
    rng_en = f"from the base {lo_v[0]} at {rupees(lo_v[1], en)} to the top {hi_v[0]} at {rupees(hi_v[1], en)}, ex-showroom Delhi"
    if 2 <= len(grades) <= 7 and len(grades) < len(ps):
        o_hi = (", " + _names_list(opts, False) + " options ke saath") if opts else ""
        o_en = (", with " + _names_list(opts, True) + " options") if opts else ""
        return Reply("variants", _pick(en, f"{nm} {len(ps)} variants mein aati hai: {_names_list(grades, False)} grades{o_hi}. Price {rng_hi}. Kaunsa variant dekhna chahenge?",
                                       f"The {nm} comes in {len(ps)} variants: {_names_list(grades, True)} grades{o_en}. Prices go {rng_en}. Which variant would you like?"), path, title)
    if len(ps) <= 7:
        return Reply("variants", _pick(en, f"{nm} ke {len(ps)} variants hain: {_names_list([n for n, _ in ps], False)}. Price {rng_hi}. Kaunsa variant dekhna chahenge?",
                                       f"The {nm} has {len(ps)} variants: {_names_list([n for n, _ in ps], True)}. Prices go {rng_en}. Which variant would you like?"), path, title)
    return Reply("variants", _pick(en, f"{nm} {len(ps)} variants mein aati hai, {rng_hi}. Aapko kaunsa fuel ya gearbox chahiye, main uske variants bata deti hoon?",
                                   f"The {nm} comes in {len(ps)} variants, {rng_en}. Which fuel or gearbox do you want? I'll list those variants."), path, title)


def _page_has(k: str, words) -> bool:
    t = page_text(k)
    return bool(t) and any(w in t for w in words)


def features_list_answer(k: str, en: bool) -> Reply:
    """'Camry ki features kya hain': what the model's own website page lists (PAGE_FEATURES, one per group) + its airbags."""
    m, nm = data().by_key[k], short_name(k)
    got, groups = [], set()
    for words, hi, eng, grp in PAGE_FEATURES:
        if grp not in groups and _page_has(k, words):
            groups.add(grp)
            got.append((hi, eng))
    got = got[:6]
    bags = m.get("airbags")
    if bags:
        got.append((f"{bags} airbags", f"{bags} airbags"))
    if not got:
        return model_facts("", k, en)
    return Reply("features", _pick(
        en, f"Website ke hisaab se {nm} mein {_names_list([h for h, _ in got], False)} jaise features milte hain, lekin kuch sirf upper variants mein hote hain. Kisi ek feature ki detail chahiye, ya test drive book karun?",
        f"Per the website, the {nm} offers {_names_list([e for _, e in got], True)}, though some are only on the upper variants. Want details on one, or shall I book a test drive?"),
        f"/vehicle/{k}", m["name"])


def safety_answer(text: str, k: str, en: bool) -> Reply:
    """'Hycross ka safety rating': the airbags + safety items the page lists; a crash-test star rating only if the data
    holds one (it does not today), else 'rating ke liye website / showroom' (never an invented figure)."""
    m, nm, low = data().by_key[k], short_name(k), norm(text)
    rating = next((r["value"] for r in data().spec_by.get(k, []) if re.search(r"ncap|star", (r.get("label", "") + r.get("value", "")), _I)), "")
    items = [(hi, eng) for words, hi, eng in PAGE_SAFETY if _page_has(k, words)]
    for words, hi, eng, grp in PAGE_FEATURES:
        if grp in ("adas", "cam") and _page_has(k, words):
            items.append((hi, eng))
    items = items[:3]
    bags = m.get("airbags")
    hi = (f"{nm} mein {bags} airbags milte hain" if bags else f"{nm} ke airbags ki ginti hamare data mein nahi hai")
    eng = (f"The {nm} has {bags} airbags" if bags else f"Our data doesn't list the {nm}'s airbag count")
    if items:
        hi += f", aur website ke hisaab se {_names_list([h for h, _ in items], False)} bhi"
        eng += f", and per the website also {_names_list([e for _, e in items], True)}"
    hi, eng = hi + ".", eng + "."
    if rating:
        hi += f" Safety rating: {spoken_spec(rating)}."
        eng += f" Safety rating: {spoken_spec(rating)}."
    elif SAFETY_RATING_RE.search(low):
        hi += " NCAP star rating ka figure hamare data mein nahi hai, uske liye Toyota ki website ya showroom se confirm kar lijiye."
        eng += " Our data doesn't hold an NCAP star rating; please check it on Toyota's website or at the showroom."
    return Reply("safety", _pick(en, hi + " " + TD_ASK[0], eng + " " + TD_ASK[1]), f"/vehicle/{k}", m["name"])


def _gearbox_short(k: str, en: bool) -> str:
    t = (data().by_key[k].get("transmission_text") or "") + " " + " ".join(n for n, _ in data().model_prices(k))
    man = bool(re.search(r"\b(?:MT|Manual)\b", t))
    auto = bool(re.search(r"\b(?:AT|AMT|CVT|e-CVT|Automatic|e-Drive)\b", t))
    if man and auto:
        return _pick(en, "manual aur automatic", "manual and automatic")
    return "automatic" if auto else ("manual" if man else "")


def compare_answer(keys: list[str], en: bool) -> Reply:
    """'Legender aur Fortuner mein kya farak hai', 'Hycross vs Crysta': price, body and seats, fuel, gearbox, best certified
    mileage for each, side by side; no verdict, the customer's priority picks."""
    d = data()
    parts_hi, parts_en = [], []
    for k in keys[:3]:
        m = d.by_key[k]
        lo, hi_ = d.range_of(k)
        rng = (rupees(lo, en) if lo == hi_ else _pick(en, f"{money(lo)} se {rupees(hi_, en)}", f"{money(lo)} to {rupees(hi_, en)}"))
        fu_hi, fu_en = " aur ".join(_fuel_names(m)), " and ".join(_fuel_names(m))
        gb = _gearbox_short(k, en)
        mil = best_mileage(k)[1]
        parts_hi.append(f"{short_name(k)} {rng}, {_seat_body(m)}, {fu_hi}"
                        + (f", {gb}" if gb else "") + (f", mileage {mil} tak" if mil and "range" not in mil else f", {mil}" if mil else ""))
        parts_en.append(f"the {short_name(k)} is {rng}, a {_seat_body(m)} in {fu_en}"
                        + (f", {gb}" if gb else "") + (f", up to {mil}" if mil else ""))
    hi = "Ex-showroom Delhi ke hisaab se: " + "; ".join(parts_hi) + ". Aapke liye zyada zaroori kya hai, budget, mileage ya space?"
    eng = "Ex-showroom Delhi, " + "; ".join(parts_en) + ". What matters most to you: budget, mileage or space?"
    return Reply("compare", _pick(en, hi, eng), "/price-list", "Price List")


def reco_answer(text: str, en: bool) -> Reply:
    """'best family car batao', 'city ke liye kaunsi gaadi', 'highway ke liye': models picked by the data only (seats,
    body type, fuel, price, certified mileage), cheapest first, within a budget the customer named."""
    d, low = data(), norm(text)
    use = next((u for u, rx in RECO_USE_RES if rx.search(low)), "")
    bm = BUDGET_RE.search(low)
    cap = float(bm.group(1)) * 100_000 if bm else None
    start = {m["model_key"]: d.range_of(m["model_key"])[0] for m in d.models}
    fits = lambda k: cap is None or start[k] <= cap   # noqa: E731
    by_price = sorted(start, key=lambda k: start[k])
    head_hi = head_en = ""
    pick: list[str] = []
    if use == "family":
        pick = [k for k in by_price if (d.by_key[k].get("seating_capacity") or 0) >= 7 and fits(k)]
        head_hi, head_en = "Family ke liye 7-seater options", "For a family, the 7-seaters"
    elif use == "city":
        pick = sorted([k for k in by_price if d.by_key[k].get("body_type") in ("Hatchback", "SUV") and start[k] <= 15_00_000
                       and "electric" not in (d.by_key[k].get("fuel_types") or []) and fits(k)], key=lambda k: -best_mileage(k)[0])
        head_hi, head_en = "City ki daily drive ke liye compact aur zyada mileage wali", "For daily city driving, the compact high-mileage ones"
    elif use == "highway":
        pick = [k for k in by_price if (d.by_key[k].get("seating_capacity") or 0) >= 7 and d.by_key[k].get("body_type") in ("SUV", "MPV")
                and set(d.by_key[k].get("fuel_types") or []) & {"diesel", "hybrid"} and fits(k)]
        head_hi, head_en = "Highway aur lambi drive ke liye diesel ya hybrid wali badi SUV aur MPV", "For highways and long drives, the bigger diesel or hybrid SUVs and MPVs"
    elif use == "mileage":
        pick = sorted([k for k in by_price if best_mileage(k)[0] and fits(k)], key=lambda k: -best_mileage(k)[0])
        cng = max((k for k in by_price if cng_mileage(k) and fits(k)), key=cng_mileage, default=None)
        top = pick[:3]
        if top:
            lst_hi = ", ".join(f"{short_name(k)} {best_mileage(k)[1]}" for k in top)
            lst_en = ", ".join(f"the {short_name(k)} {best_mileage(k)[1]}" for k in top)
            c_hi = f" CNG mein {short_name(cng)} {cng_mileage(cng):g} km per kg deti hai." if cng else ""
            c_en = f" On CNG the {short_name(cng)} gives {cng_mileage(cng):g} km per kg." if cng else ""
            return Reply("reco", _pick(en, f"Company-certified mileage mein sabse aage hain: {lst_hi}.{c_hi} Aapka budget lagbhag kitna hai?",
                                       f"By certified mileage the leaders are {lst_en}.{c_en} What's your rough budget?"), "/price-list", "Price List")
    elif use == "offroad":
        pick = [k for k in by_price if (any("4x4" in n for n, _ in d.model_prices(k)) or "AWD" in (d.by_key[k].get("transmission_text") or "")
                                        or "AWD" in (d.by_key[k].get("mileage_text") or "")) and fits(k)]
        head_hi, head_en = "Off-road ke liye 4x4 ya AWD option wali", "For off-road, the ones with 4x4 or AWD"
    elif use == "luxury":
        pick = sorted([k for k in by_price if d.by_key[k].get("body_type") in ("Luxury", "Sedan") and fits(k)], key=lambda k: -start[k])
        head_hi, head_en = "Luxury mein", "In luxury"
    elif use == "electric":
        pick = [k for k in by_price if "electric" in (d.by_key[k].get("fuel_types") or []) and fits(k)]
        head_hi, head_en = "Electric mein", "In electric"
    elif use in ("first", "budget") or cap is not None:
        if cap is not None and use not in ("first", "budget"):
            return budget_answer(cap / 100_000, en)
        pick = [k for k in by_price if fits(k)]
        head_hi, head_en = "Kam budget mein sabse kifayati", "The most affordable"
    if not use and cap is None:
        return Reply("reco_ask", _pick(en, "Family ke liye chahiye, city ki daily drive ke liye ya highway ke liye, aur budget lagbhag kitna hai?",
                                       "Is it for the family, daily city driving or the highway, and what's your rough budget?"),
                     "/price-list", "Price List")
    if not pick:
        lo = min(start.values())
        return Reply("reco", _pick(en, f"Is budget mein yeh option hamari list mein nahi hai; Toyota ki range {rupees(lo, en)} ex-showroom se shuru hoti hai. Budget thoda badha sakte hain?",
                                   f"Nothing in our list fits that; Toyota prices start at {rupees(lo, en)} ex-showroom. Could you stretch the budget a little?"),
                     "/price-list", "Price List")
    top = pick[:3]
    def item(k: str, english: bool) -> str:
        extra = ""
        if use in ("city",):
            extra = _pick(english, f", mileage {best_mileage(k)[1]} tak", f", up to {best_mileage(k)[1]}")
        elif use == "electric":
            extra = f", {best_mileage(k)[1]}"
        return _pick(english, f"{short_name(k)} {rupees(start[k], english)} se{extra}", f"the {short_name(k)} from {rupees(start[k], english)}{extra}")
    lst_hi = ", ".join(item(k, False) for k in top[:-1]) + (" aur " if len(top) > 1 else "") + item(top[-1], False)
    lst_en = ", ".join(item(k, True) for k in top[:-1]) + (" and " if len(top) > 1 else "") + item(top[-1], True)
    within_hi = f", {money(int(cap))} ke budget mein" if cap else ""
    within_en = f" within {money(int(cap))}" if cap else ""
    ask_hi = "Inmein se kisi ki test drive book karun?" if cap else "Aapka budget lagbhag kitna hai?"
    ask_en = "Shall I book a test drive of one of these?" if cap else "What's your rough budget?"
    return Reply("reco", _pick(en, f"{head_hi}{within_hi}, ex-showroom Delhi: {lst_hi}. {ask_hi}",
                               f"{head_en}{within_en}, ex-showroom Delhi: {lst_en}. {ask_en}"), "/price-list", "Price List")


def wants_reco(text: str, low: str) -> bool:
    """A 'which car should I buy' question: a use (family / city / highway...) or 'best / suggest' with a car word."""
    if DESCRIBE_RE.search(low):
        return False       # "hybrid car city mein kaisi chalti hai": an explanation (the model), not a pick
    use = any(rx.search(low) for _, rx in RECO_USE_RES)
    return bool((use and (RECO_RE.search(low) or BUY_RE.search(low)))
                or (RECO_RE.search(low) and CAR_WORD_RE.search(low)))


def model_data_answer(text: str, low: str, models: list[str], en: bool) -> Reply | None:
    """The per-model data answers above, for a turn about one model (`models[0]`): variants, turbo, safety, a spec row,
    the feature list. None when the turn asks none of these."""
    if not models or BOOK_RE.search(low) and re.search(r"\b(book\w*|appointment|slot)\b", low, _I) or SERVICE_RE.search(low):
        return None
    # "boot space kitna hai aur family ke liye theek hai kya?": the opinion half needs the model (it gets the passages)
    if OPINION_TAIL_RE.search(low):
        return None
    k = models[0]
    top_price = (TOP_RE.search(low) or BASE_RE.search(low)) and PRICE_RE.search(low)   # "top variant kitne ka": the price
    if VARIANTS_RE.search(low) and not top_price and not (PRICE_STRONG_RE.search(low) and find_variant(text, k)):
        return variants_answer(text, k, en)
    if TURBO_RE.search(low):
        return turbo_answer(k, en)
    if SAFETY_RE.search(low) and not FEATURES_ASK_RE.search(low) or SAFETY_RATING_RE.search(low) and AIRBAG_RE.search(low):
        return safety_answer(text, k, en)
    if SPEC_ANY_RE.search(low) and not PRICE_STRONG_RE.search(low):
        r = spec_answer(text, k, en)
        if r:
            return r
    if FEATURES_ASK_RE.search(low) and not PRICE_STRONG_RE.search(low):
        if SAFETY_RE.search(low):
            return safety_answer(text, k, en)
        return features_list_answer(k, en)
    return None


def model_fact_line(k: str) -> str:
    """One compact, exact line of a model's data for the LLM prompt (persona/prompting.build_toyota_prompt)."""
    d, m = data(), data().by_key[k]
    lo, hi = d.range_of(k)
    rng = money(lo) if lo == hi else f"{money(lo)} - {money(hi)}"
    pw, tq = _power_torque(k)
    bits = [f"{m['name']}: {_seat_body(m)}", "fuel " + "/".join(m.get("fuel_types") or []),
            f"ex-showroom Delhi {rng} ({len(d.model_prices(k))} variants)"]
    for lab, v in (("mileage", m.get("mileage_text")), ("engine", m.get("engine_text")), ("power", pw), ("torque", tq),
                   ("gearbox", m.get("transmission_text")), ("airbags", m.get("airbags")), ("warranty", m.get("warranty_text"))):
        if v:
            bits.append(f"{lab} {v}")
    for lab in ("Ground Clearance", "Boot Space", "Fuel Tank Capacity"):
        v = spec_value(k, (lab,))
        if v:
            bits.append(f"{lab.lower()} {v}")
    feats = [hi_ for words, hi_, _, grp in PAGE_FEATURES if _page_has(k, words)][:6]
    if feats:
        bits.append("website lists " + ", ".join(feats))
    return "- " + "; ".join(str(b) for b in bits)


def prompt_facts(s=None, text: str = "") -> str:
    """The verified car facts the model gets for this turn: the car(s) being talked about in full, the rest of the line-up
    as one short price line each (was: the persona's whole price list + nothing else, 2026-12-07 speed pass)."""
    d = data()
    keys = find_models(text) if text else []
    if not keys and s is not None:
        keys = list((getattr(s, "tg", None) or {}).get("last_models") or [])
    if not keys and s is not None:
        for t in reversed((getattr(s, "transcript", None) or [])[-8:]):
            keys = find_models(t.get("text") or "")
            if keys:
                break
    keys = keys[:2]
    lines = [model_fact_line(k) for k in keys]
    rest = [m["model_key"] for m in d.models if m["model_key"] not in keys]
    short = []
    for k in rest:
        lo, hi = d.range_of(k)
        short.append(f"{short_name(k)} {_seat_body(d.by_key[k])} "
                     + (money(lo) if lo == hi else f"{money(lo)}-{money(hi)}"))
    lines.append("- Other models (ex-showroom Delhi): " + "; ".join(short))
    return "\n".join(lines)


# ---- 2026-12-09 QA pass (calls eval, all 414 rows): call fragments that got the price list, the showroom list or a
# made-up "note kar liya" from the model. Every answer below says only what data/structured has, or that the team confirms.
BOOKING_AMT_RE = re.compile(r"\b(booking\s+(?:amount|amt|money|charges?|fees?|token|kitn\w+|ka\s+amount|ki\s+amount|ke\s+liye\s+kitn\w+|"
                            r"kaise\s+hot\w*|process)|token\s+amount|book\s+karne\s+ke\s+(?:liye\s+)?(?:kitn\w+|paise))\b"
                            r"|बुकिंग\s*(?:अमाउंट|amount|कितन)", _I)
CSD_RE = re.compile(r"\b(csd|canteen|kantin|cantin|defen[cs]e\s+(?:personnel|quota|price|wal\w+)|army|military|fauji|"
                    r"ex-?\s?service\s?m[ae]n|corporate|govt\.?\s+employee|government\s+employee|sarkari\s+(?:naukri|employee))\b"
                    r"|कैंटीन|कॉर्पोरेट|आर्मी|फौजी", _I)
PRICE_HIKE_RE = re.compile(r"\b((?:price|prices|daam|rate|rates|kimat|keemat|qeemat)\s+(?:badh\w*|badd?h\w*|increase\w*|hike\w*|up)|"
                           r"price\s+hike|price\s+increase|mehng\w*\s+ho\s+(?:jaye\w*|jayegi|gayi|gaye|rahi|jaegi))\b"
                           r"|(?:price|प्राइस|दाम|कीमत|रेट)\s*(?:बढ़|बढ)", _I)
REFUND_RE = re.compile(r"\b(refund\w*|paise?\s+wapas|paisa\s+wapas|amount\s+wapas|money\s+back)\b|रिफंड|पैसे?\s*वापस", _I)
NO_CALL_RE = re.compile(r"\b(?:koi\s+)?(?:call|phone)\s+(?:nahi|nahin|nhi)\s+(?:aaya|aayi|aai|aya|ayi|kiya|aa\w*)\b|"
                        r"\bno\s+(?:one|body)\s+(?:called|has\s+called)\b|\bnever\s+(?:got|received)\s+(?:a|any)\s+call\b"
                        r"|(?:कॉल|call|फोन|फ़ोन)\s*(?:नहीं|नही)\s*(?:आया|आई|आयी|किया)", _I)
MISSED_CALL_RE = re.compile(r"\b(missed\s+call|miss\s+call|(?:call|phone)\s+(?:aaya|aayi|aai|aya|ayi)\s+(?:tha|thi)|"
                            r"aapke\s+(?:yahan|yaha)\s+se\s+(?:call|phone)|you\s+called\s+me|got\s+a\s+call\s+from)\b"
                            r"|(?:कॉल|call|फोन)\s*(?:आया|आई|आयी)\s*(?:था|थी)|आपके\s*(?:यहां|यहाँ)\s*से\s*(?:call|कॉल|फोन)", _I)
SAME_PROBLEM_RE = re.compile(r"\b(wahi\s+problem|same\s+problem|wohi\s+problem|problem\s+(?:abhi\s+bhi|ab\s+bhi|phir\s+se)|"
                             r"theek\s+nahi\s+hu(?:a|i)|thik\s+nahi\s+hu(?:a|i)|still\s+not\s+(?:fixed|working)|not\s+fixed)\b"
                             r"|वही\s*(?:problem|प्रॉब्लम|दिक्कत)|ठीक\s*नहीं\s*हु", _I)
REG_STATUS_RE = re.compile(r"\b(registration|regist\w*|rc|number\s+plate|hsrp)\b|रजिस्ट्रेशन|आरसी", _I)
SEATER_RE = re.compile(r"\b([5-8])\s*-?\s*(?:seater|seat\w*|log\w*\s+(?:wali|ki|baith\w*))\b|([5-8])\s*-?\s*(?:सीटर|सीट)", _I)
# outside Delhi: "Haryana mein kahan?", "UP mein kahan se?", "Gurgaon mein showroom hai?"
OUTSIDE_RE = re.compile(r"\b(haryana|hariyana|uttar\s+pradesh|u\.?p\.?\s+(?:me|mein|main|se|ka|ki|mai)|rajasthan|punjab|uttarakhand|"
                        r"himachal|bihar|outside\s+delhi|delhi\s+ke\s+bahar|bahar\s+ke\s+state|other\s+state|dusre\s+state|doosre\s+state)\b"
                        r"|हरियाणा|यूपी|उत्तर\s*प्रदेश|राजस्थान|पंजाब|(?:^|\s)up\s+(?:में|से|का|की)", _I)
# a named insurer ("Liberty ka nahi hai?", "Bajaj Allianz se renewal hoga?"); "digit" alone is the "10 digit" of a number
INSURER_NAME_RE = re.compile(r"\b(icici\s+lombard|icici|hdfc\s+ergo|ergo|go\s+digit|liberty|bajaj\s+allianz|bajaj|allianz|tata\s+aig|"
                             r"new\s+india\s+assurance|new\s+india|reliance\s+general|sbi\s+general|oriental\s+insurance|united\s+india|"
                             r"national\s+insurance|iffco\s+tokio|iffco|cholamandalam|chola\s+ms|royal\s+sundaram|acko|kotak\s+general)\b", _I)


def booking_amount_answer(en: bool) -> Reply:
    return Reply("booking_amount", _pick(
        en, "Booking amount model aur variant ke hisaab se alag hota hai, aur cancel karne par refund booking policy ke hisaab se hota hai; exact amount aur policy sales team confirm karti hai. Kaunse model ki booking dekh rahe hain?",
        "The booking amount differs by model and variant, and a refund on cancellation follows the booking policy; the sales team confirms the exact amount and policy. Which model are you looking to book?"),
        "/price-list", "Price List")


def csd_answer(en: bool) -> Reply:
    return Reply("csd", _pick(
        en, "CSD yaani canteen se purchase aur corporate benefits ki price aur eligibility website par listed nahi hai, isliye main andaaza nahi lagaungi. Sales team aapke ID ya company proof dekh kar exact price confirm karti hai. Kya main sales team se aapko call karwa doon?",
        "CSD (canteen) and corporate prices and eligibility aren't listed on the website, so I won't guess. The sales team confirms the exact price after checking your ID or company proof. Shall I have the sales team call you?"),
        "/offers", "Offers")


def price_hike_answer(en: bool) -> Reply:
    return Reply("price_hike", _pick(
        en, "Price badhne ki koi confirmed jaankari mere paas nahi hai. Gaadi par aam taur par invoice ke din wali price lagti hai, isliye current price aur koi aane wala badlaav sales team confirm karti hai. Kaunse model ki abhi ki price bataun?",
        "I don't have any confirmed news of a price increase. A car is usually billed at the price on the invoice date, so the sales team confirms the current price and any upcoming change. Which model's current price shall I tell you?"),
        "/price-list", "Price List")


def complaint_answer(en: bool, lead_hi: str, lead_en: str) -> Reply:
    """A complaint-style turn: the lead, then the complaint callback (its words feed the callback flow in turn())."""
    return Reply("complaint", _pick(en, lead_hi + " Main aapki complaint senior team tak manager ke callback ke liye bhej sakti hoon; aapka mobile number bata dijiye?",
                                    lead_en + " I can send your complaint to the senior team for a manager's callback; could you share your mobile number?"),
                 "/customer-support", "Customer Support")


def missed_call_answer(text: str, en: bool) -> Reply:
    if SERVICE_RE.search(norm(text)):
        return Reply("missed_call", _pick(en, "Woh call shayad hamari service team ki taraf se service reminder ke liye tha; call ka record main yahan se nahi dekh sakti. Main abhi aapki service book kar sakti hoon. Service book kar doon?",
                                          "That call was probably our service team's service reminder; I can't see call records from here. I can book your service right now. Shall I book a service?"),
                     "/service", "Toyota Car Services")
    return Reply("missed_call", _pick(en, "Call ka record main yahan se nahi dekh sakti, ho sakta hai hamari sales ya service team ne call kiya ho. Aap bata dijiye, nayi gaadi, service ya insurance, kismein madad chahiye?",
                                      "I can't see call records from here; it may have been our sales or service team. Tell me, is it about a new car, a service or insurance?"))


def outside_delhi_answer(text: str, en: bool) -> Reply:
    low = norm(text)
    east = bool(re.search(r"\b(u\.?p\.?|uttar\s+pradesh|noida|ghaziabad|bihar|uttarakhand)\b|यूपी|उत्तर|(?:^|\s)up\s", low, _I))
    near_hi, near_en = (("UP side se Okhla aur Gokalpuri sabse paas padte hain", "from the UP side Okhla and Gokalpuri are the closest")
                        if east else ("Haryana aur Gurugram side se Chattarpur, Dwarka aur Najafgarh sabse paas padte hain",
                                      "from the Haryana and Gurugram side Chattarpur, Dwarka and Najafgarh are the closest"))
    return Reply("outside_delhi", _pick(
        en, f"Galaxy Toyota ke saare showrooms aur service centres Delhi mein hi hain; {near_hi}. Doosre state mein registration ki process aur RTO ka kharcha sales team batati hai. Aap kis shehar se hain?",
        f"All Galaxy Toyota showrooms and service centres are in Delhi; {near_en}. The sales team explains registration in another state and its RTO cost. Which city are you in?"),
        "/locations", "Our Locations")


def registration_status_answer(en: bool) -> Reply:
    return Reply("registration_status", _pick(
        en, "Gaadi ke registration number aur RC ka status main yahan se nahi dekh sakti; yeh sales team ka delivery advisor check karke batata hai. Main sales team se aapko call karwa doon?",
        "I can't see the registration number or RC status from here; the sales team's delivery advisor checks it. Shall I have the sales team call you?"),
        "/contact", "Contact Us")


def battery_cost_answer(en: bool) -> Reply:
    return Reply("battery_cost", _pick(
        en, "Nayi battery ka kharcha gaadi ke model aur battery type par depend karta hai, isliye exact estimate service advisor dete hain. Battery check aur replacement hamari service mein hota hai, aur gaadi start na ho toh roadside assistance bhi mil jaati hai. Service book kar doon?",
        "A new battery's cost depends on the car model and battery type, so the service advisor gives the exact estimate. Battery checks and replacement are part of our service, and roadside assistance helps if the car won't start. Shall I book a service?"),
        "/service/other", "Other Services")


def seater_answer(n: int, en: bool) -> Reply | None:
    """'7 seater kaun kaun si hai': the models with that many seats (models.json), cheapest first."""
    d = data()
    if n == 8:
        return Reply("confirm_ask", _pick(en, "8-seater option mujhe confirm karna padega; hamari list mein Innova Crysta aur Innova Hycross 7-seater hain. Team se callback karwa doon?",
                                          "I'll need to confirm an 8-seater; our list has the Innova Crysta and Innova Hycross as 7-seaters. Shall I have our team call you back?"))
    ks = sorted((m["model_key"] for m in d.models if int(m.get("seating_capacity") or 0) == n and m["model_key"] not in SEATS_UNSURE), key=lambda k: d.range_of(k)[0])
    if not ks:
        return None
    lst = ", ".join(short_name(k) for k in ks[:-1]) + (_pick(en, " aur ", " and ") + short_name(ks[-1]) if len(ks) > 1 else short_name(ks[0]))
    lo = d.range_of(ks[0])[0]
    return Reply("seater", _pick(en, f"Galaxy Toyota mein {n}-seater models hain: {lst}. Inmein {short_name(ks[0])} sabse kifayati hai, {rupees(lo, en)} ex-showroom Delhi se. Kaunse model ki price ya test drive chahiye?",
                                 f"Our {n}-seaters are {lst}. The {short_name(ks[0])} is the most affordable, from {rupees(lo, en)} ex-showroom Delhi. Which one would you like the price or a test drive for?"),
                 "/price-list", "Price List")


def fuel_mileage_answer(low: str, en: bool) -> Reply | None:
    """'hybrid ka average kitna hai' with no model: each hybrid's certified figure as the site lists it (a figure the
    site labels for another fuel is not said as the hybrid's); CNG: km per kg."""
    d = data()
    if re.search(r"\bhybrid\b|हाइब्रिड", low, _I):
        items = []
        for m in d.models:
            if "hybrid" not in (m.get("fuel_types") or []):
                continue
            t = m.get("mileage_text") or ""
            h = re.search(r"Hybrid\s+(\d+(?:\.\d+)?)\s*(?:km/l|kmpl)", t, _I)
            if h:
                items.append((float(h.group(1)), m["model_key"]))
            elif not re.search(r"petrol|diesel|cng|neodrive", t, _I) and best_mileage(m["model_key"])[0]:
                items.append((best_mileage(m["model_key"])[0], m["model_key"]))
        if not items:
            return None
        items.sort(reverse=True)
        lst_hi = ", ".join(f"{short_name(k)} {v:g} km per litre" for v, k in items)
        lst_en = ", ".join(f"the {short_name(k)} {v:g} km per litre" for v, k in items)
        return Reply("mileage_fuel", _pick(en, f"Company-certified mileage hybrid mein: {lst_hi}. Real driving mein mileage traffic aur driving style se thoda alag aata hai. Kaunse model ki test drive ya price chahiye?",
                                           f"Certified hybrid mileage: {lst_en}. Real-world mileage varies with traffic and driving style. Which model would you like a test drive or price for?"),
                     "/price-list", "Price List")
    if re.search(r"\bcng\b|सीएनजी", low, _I):
        items = sorted(((cng_mileage(m["model_key"]), m["model_key"]) for m in d.models if cng_mileage(m["model_key"])), reverse=True)
        if not items:
            return None
        lst_hi = ", ".join(f"{short_name(k)} {v:g} km per kg" for v, k in items)
        lst_en = ", ".join(f"the {short_name(k)} {v:g} km per kg" for v, k in items)
        return Reply("mileage_fuel", _pick(en, f"Company-certified CNG mileage: {lst_hi}. Real driving mein yeh thoda alag aata hai. Kaunse model ki test drive ya price chahiye?",
                                           f"Certified CNG mileage: {lst_en}. Real-world figures vary a little. Which model would you like a test drive or price for?"),
                     "/price-list", "Price List")
    return None


COUNT_RE = re.compile(r"\b(kitne|kitni|how\s+many|number\s+of|total|kul)\b|कितने|कितनी", _I)
OUTLET_WORD_RE = re.compile(r"\b(showrooms?|shorooms?|service\s+cent\w*|workshops?|u-?\s?trust|outlets?|branch\w*|dealerships?|"
                            r"locations?|centres?|centers?|bodyshops?|body\s+shops?)\b|शोरूम|सर्विस\s*सेंटर|वर्कशॉप|यू\s*ट्रस्ट|ब्रांच", _I)
WHAT_ALL_RE = re.compile(r"\b(kya\s*-?\s*kya|kya\s+hai\s+wahan|kaun\s*-?\s*kaun\s+(?:se|si)?\s*(?:outlet|centre|center)|what\s+(?:all\s+)?is\s+(?:there|at))\b|क्या\s*क्या", _I)


def count_answer(en: bool) -> Reply:
    """'kitne service centre hain', 'U-Trust kitne hain', 'how many showrooms' (D11): counted from dealers.json."""
    ds = data().dealers
    by = lambda c: [_short_area(d["area"]) for d in ds if d["category"] == c]   # noqa: E731
    sales, svc, used, body = by("Sales"), by("Service"), by("UsedCars"), by("Bodyshop")
    j = lambda xs: ", ".join(xs[:-1]) + (_pick(en, " aur ", " and ") + xs[-1] if len(xs) > 1 else (xs[0] if xs else ""))   # noqa: E731
    return Reply("outlet_count", _pick(
        en, f"Galaxy Toyota ke Delhi mein {len(sales)} showrooms, {len(svc)} service centres yaani {j(svc)}, {len(body)} bodyshop {j(body)} mein, aur {len(used)} U-Trust used car outlets {j(used)} mein hain. Aap kis area se hain, sabse paas wala bata doon?",
        f"Galaxy Toyota has {len(sales)} showrooms in Delhi, {len(svc)} service centres ({j(svc)}), {len(body)} bodyshop in {j(body)}, and {len(used)} U-Trust used car outlets in {j(used)}. Which area are you in? I'll tell you the nearest."),
        "/locations", "Our Locations")


def area_outlets_answer(area: str, en: bool) -> Reply | None:
    """'Moti Nagar mein kya kya hai?' (D16): every outlet in that area, then which one."""
    ds = [d for d in data().dealers if d["area"] == area or (area.startswith("Shalimar") and d["area"].startswith("Shalimar"))]
    if len(ds) < 2:
        return None
    kinds = {"Sales": ("showroom", "showroom"), "Service": ("service centre", "service centre"),
             "UsedCars": ("U-Trust used car outlet", "U-Trust used-car outlet"), "Bodyshop": ("bodyshop", "bodyshop")}
    names = [kinds[d["category"]][1 if en else 0] for d in ds]
    j = ", ".join(names[:-1]) + _pick(en, " aur ", " and ") + names[-1]
    return Reply("area_outlets", _pick(en, f"{_short_area(area)} mein hamare {len(ds)} outlets hain: {j}. Inmein se kiska address ya number chahiye?",
                                       f"We have {len(ds)} outlets in {_short_area(area)}: {j}. Which one's address or number would you like?"),
                 "/locations", "Our Locations")


# 2026-12-12: the card's own "Kaunsi car lein?" button. One fixed reply (the model wrote a new one each time), so the take HeyGen
# filmed of it plays (split_hg.js). Only the plain question: a budget, seats, fuel or a model goes on to the real advice below.
SUIT_RE = re.compile(r"^\W*(?:mere|mujhe|hamare|humare|mujhko)?\s*(?:liye|ke liye)?\s*(?:kaun\s?si|kaunsi|konsi|kon si)\s+(?:toyota|car|gaadi|gadi)\s*"
                     r"(?:ki\s+(?:car|gaadi|gadi)\s*)?(?:sahi|best|acch?i|achh?i|theek|leni|lu|loon|lein|le)?\s*(?:rahegi|hogi|hai|chahiye)?\s*(?:mere liye)?\W*$", re.I)


def suit_answer(en: bool) -> Reply:
    return Reply("suit", "It depends on your budget and family size. If you need 7 seats, the Innova Hycross or Crysta is best; for a small family "
                 "the Glanza or Urban Cruiser Taisor are good options. What is your budget?" if en else
                 "Yeh aapke budget aur family size par depend karta hai. 7 seat chahiye to Innova Hycross ya Crysta best hai, chhoti family "
                 "ke liye Glanza ya Urban Cruiser Taisor acche options hain. Aapka budget kitna hai?")


BOOKING_CANCEL_RE = re.compile(r"\b(booking|appointment|test\s+drive|slot)\b.{0,20}\b(cancel\w*|radd)\b|\bcancel\w*\b.{0,20}\b(booking|appointment|test\s+drive|slot)\b|बुकिंग.{0,12}(?:कैंसल|कैंसिल|रद्द)", _I)


def waiting_answer(en: bool) -> Reply:
    return Reply("waiting", _pick(en, "Waiting period aur delivery model, variant aur colour par depend karti hai; current status sales team hi bata sakti hai. Aapka number share karein, team call karke bata degi?",
                                  "Waiting period and delivery depend on the model, variant and colour; the sales team will tell you the current status. Shall they call you?"))


def warranty_price_answer(en: bool) -> Reply:
    return Reply("warranty_price", _pick(en, "Extended warranty ka exact plan aur price model aur gaadi ki age par depend karta hai; yeh sales team batati hai. Main sales team se call karwa doon?",
                                         "The extended warranty plan and price depend on the model and the car's age; the sales team quotes it. Shall I have them call you?"),
                 "/contact", "Contact Us")


def _special_answer(text: str, low: str, en: bool, models: list[str]) -> Reply | None:
    """The 2026-12-09 call-fragment answers above, before the price / location / lineup rules can take the turn."""
    if not models and SUIT_RE.match((text or '').strip()):
        return suit_answer(en)
    # 2026-12-15 check of 92 questions: the general price / lineup / location rules took these four
    if (re.search(r"\bwaiting\b(?!\s+(?:area|room|lounge|hall))|\bwait\s+period\b|वेटिंग", low, _I) and not PRICE_STRONG_RE.search(low)
            and not SERVICE_RE.search(low)):
        return waiting_answer(en)
    if re.search(r"\bextend\w*\s+war\w+|एक्सटेंडेड\s+वारंटी", low, _I) and PRICE_RE.search(low):
        return warranty_price_answer(en)
    if not models and re.search(r"\b(petrol\s+pump|cng\s+(?:pump|station)|atm|metro\s+station|railway\s+station|restaurant|hospital)\b|पेट्रोल\s*पंप", low, _I) \
            and re.search(r"\b(kahan|kaha|kidhar|nearest|nazdeek\w*|where)\b|कहा", low, _I) and not re.search(r"\b(showroom|service|galaxy|toyota|accident)\b", low, _I):
        return Reply("off_topic", _pick(en, "Yeh mera area nahi hai ji, Google Maps par sabse paas wala mil jayega. Main Toyota cars, price, test drive aur service mein madad kar sakti hoon; bataiye?",
                                        "That's outside what I can help with; Google Maps will show the nearest one. I can help with Toyota cars, prices, test drives and service."))
    if BOOKING_CANCEL_RE.search(low) and not re.search(r"\b(charge\w*|refund|policy|kat\w*)\b|रिफंड", low, _I):
        return Reply("booking_cancel", _pick(en, "Booking cancel karne ke liye apna registered mobile number bata dijiye, team booking check karke aapko call karegi.",
                                             "To cancel a booking, please share your registered mobile number; the team will check the booking and call you."),
                     "/contact", "Contact Us")
    # "used Fortuner chahiye certified": a used-car BUY is U-Trust's (sales QA #13; the model invented a 38.5 lakh
    # 2022 Fortuner). Stock and prices are U-Trust's to tell; never quoted here.
    if (re.search(r"\b(used|second\s*-?\s*hand|pre-?owned|certified|purani)\b|यूज़्ड|यूज्ड|सेकंड\s*हैंड", low, _I)
            and re.search(r"\b(chahiye|chahie|leni|lena|lene|kharid\w*|buy|available|milegi|milti|dikhao|stock)\b|चाहिए|लेनी|खरीद", low, _I)
            and not re.search(r"\b(bech\w*|sell\w*|exchange|meri\s+purani|apni\s+purani|evaluat\w*)\b|बेच", low, _I)):
        dl = _dealer("Shalimar Bagh", "used")
        return Reply("utrust_buy", _pick(en, "Certified used Toyota hamare U-Trust outlets par milti hain, Shalimar Bagh aur Moti Nagar mein, phone 92055 82202. Kaunsi gaadi stock mein hai aur uski price U-Trust team batati hai; neeche Call aur WhatsApp ke button hain.",
                                         "Certified used Toyotas are at our U-Trust outlets in Shalimar Bagh and Moti Nagar, phone 92055 82202. The U-Trust team tells you what's in stock and the price; the Call and WhatsApp buttons are below."),
                     f"/locations/{dl['slug']}" if dl else "/contact", dl["name"] if dl else "Contact Us",
                     actions=connect_actions(dl) if dl else [])
    # "मुझे sales executive से बात करना": the sales team, not an insurance row (fixer B, 4021)
    if re.search(r"\b(sales\s*(?:executive|team|wal[eao]|person|manager|advisor|consultant)|salesman|sales\s+se)\b|सेल्स", low, _I) \
            and not re.search(r"\b(service|insurance|claim)\b|सर्विस|इंश्योरेंस", low, _I):
        return Reply("sales_contact", _pick(en, "Sales team se seedhe 96431 01006 par baat kar sakte hain; neeche Call aur WhatsApp ke button bhi hain. Ya apna mobile number bata dijiye, sales executive aapko call kar lenge?",
                                            "You can reach the sales team at 96431 01006; the Call and WhatsApp buttons are below too. Or share your mobile number and a sales executive will call you?"),
                     "/contact", "Contact Us", actions=connect_actions(_dealer("Moti Nagar", "sales")))
    if (COUNT_RE.search(low) and OUTLET_WORD_RE.search(low) and not find_area(text) and not models
            and not TIME_RE.search(low) and not re.search(r"\b(baje|khul\w*|band)\b|बजे|खुल|बंद", low, _I)):
        return count_answer(en)
    hit0 = find_area(text)
    if hit0 and hit0[1] and WHAT_ALL_RE.search(low) and not models:
        r = area_outlets_answer(hit0[0], en)
        if r:
            return r
    if REFUND_RE.search(low):
        return complaint_answer(en, "Refund ka status main yahan se check nahi kar sakti.", "I can't check the refund status from here.")
    if SAME_PROBLEM_RE.search(low):
        return complaint_answer(en, "Mujhe sach mein afsos hai ki service ke baad bhi problem hai.", "I'm really sorry the problem is still there after the service.")
    if NO_CALL_RE.search(low):
        return complaint_answer(en, "Maafi chahti hoon ki abhi tak call nahi aaya.", "I'm sorry nobody has called you yet.")
    if MISSED_CALL_RE.search(low):
        return missed_call_answer(text, en)
    if BOOKING_AMT_RE.search(low) and not models:
        return booking_amount_answer(en)
    if CSD_RE.search(low):
        return csd_answer(en)
    if PRICE_HIKE_RE.search(low):
        return price_hike_answer(en)
    if BATTERY_RE.search(low) and PRICE_RE.search(low) and not models:
        return battery_cost_answer(en)
    if OUTSIDE_RE.search(low) and not find_area(text) and (LOC_RE.search(low) or REG_STATUS_RE.search(low) or re.search(r"\b(kaha\w*|kidhar)\b|कहा", low, _I)):
        return outside_delhi_answer(text, en)
    if NUMBER_GOT_RE.search(low) and REG_STATUS_RE.search(low):
        return registration_status_answer(en)
    if not models:
        sm = SEATER_RE.search(low)
        if sm and not BUDGET_RE.search(low) and not any(rx.search(SEATER_RE.sub(" ", low)) for _, rx in RECO_USE_RES):
            r = seater_answer(int(sm.group(1) or sm.group(2)), en)
            if r:
                return r
        if MILEAGE_RE.search(low) and not PRICE_STRONG_RE.search(low):
            r = fuel_mileage_answer(low, en)
            if r:
                return r
            if len((text or "").split()) <= 5 and not CAR_WORD_RE.search(low) and not RECO_RE.search(low) and not COMPETITOR_RE.search(low)                     and (PRICE_RE.search(low) or not re.search(r"[iu]s(?:k[aie]|me|mein)?|इसक|उसक", low, _I)):
                return Reply("mileage_ask", _pick(en, "Kaunse model ka mileage bataun?", "Which model's mileage would you like?"))       # got the price list
    return None


def _info_answer_one(text: str, en: bool, models: list[str], in_flow: bool = False) -> Reply | None:
    """A fixed answer from the data for an information question, or None."""
    low = norm(text)
    ca = connect_answer(text, en)               # "Shalimar se connect karao": that location's details + its own buttons
    if ca:
        return ca
    if is_brochure_ask(text):
        return brochure_answer(models, en)
    sp = _special_answer(text, low, en, models)
    if sp:
        return sp
    it = insurance_topic_answer(text, low, en)
    if it:
        return it
    # "renewal ke liye documents": the policy's documents, not the car-loan list (s-QA #12)
    if DOCS_RE.search(low) and re.search(r"\b(renew\w*|policy|insurance|claim|bima)\b|पॉलिसी|इंश्योरेंस|रिन्यू|क्लेम", low, _I) \
            and not EMI_RE.search(low):
        return insurance_answer(text + " insurance", en)
    if INSURER_NAME_RE.search(low) and not EMI_RE.search(low) and not re.search(r"\bbank\b|बैंक", low, _I) and not models:
        return insurance_answer(text + " insurance company", en)     # "Liberty ka nahi hai?": an insurer, not a car
    if OFFTOPIC_RE.search(low) and not models:
        return Reply("off_topic", _pick(en, "Yeh mera area nahi hai ji. Main Toyota cars, price, EMI, offers, test drive aur service mein poori madad kar sakti hoon; bataiye?",
                                        "That's outside what I can help with. I can help with Toyota cars, prices, EMI, offers, test drives and service."))
    if INSURANCE_RE.search(low) or (INS_CLAIM_RE.search(low) and not models and not SERVICE_RE.search(low)):
        return _insurance_local(text, en) or insurance_answer(text, en)
    sl = _service_local(text, en)              # 'Okhla mein service': that service centre's facts + buttons
    if sl:
        return sl
    # a car problem described by its symptom ("aage se khat khat ki awaaz aati hai", "vibration", "AC thanda nahi"):
    # a fixed, honest line + the service booking offer, never left to the model (2026-12-09 live check: the fallback
    # model answered a Devanagari noise complaint with the Glanza price)
    if (NOISE_RE.search(low) or NOISE_RE.search(text)) and not models and not PRICE_RE.search(low) and not TD_RE.search(low):
        return Reply("service_problem", _pick(en, "Aisi problem ki sahi wajah technician gaadi dekh kar hi bata payenge, isliye ek baar service centre par jaanch karwa lijiye. "
                                                  "Kya main aapke liye service booking request daal doon?",
                                              "A technician will need to inspect the car to find the cause, so please get it checked at a service centre. "
                                              "Shall I put in a service booking request for you?"),
                     "/service", "Service")
    if DOCS_RE.search(low):
        return docs_answer(text, en)
    # the site's service categories: "kaun kaun si services hain?" -> the list; "T-Gloss kya hai?" -> that one
    if not models and not PRICE_RE.search(low) and not DURATION_RE.search(low) and not BOOK_RE.search(low):
        sd = service_detail_answer(text, en)
        if sd:
            return sd
        if SERVICES_LIST_RE.search(low) and (SERVICE_RE.search(low) or re.search(r"\bservices?\b|सर्विस", low, _I)):
            return services_list_answer(en, in_flow)
    if EXCHANGE_RE.search(low):
        if SELL_CAR_RE.search(low) and not find_area(text) and not re.search(r"address|timing|number|पता", low, _I):
            return sell_answer(en, norm(text))                # 2026-12-16 (real call rc26): "purani gaadi bechni hai, U Trust mein" got the showroom list
        if find_area(text) or LOC_RE.search(low) or re.search(r"\bu-?\s?trust\b|यू\s*-?\s*ट्रस्ट", low, _I):
            return location_answer(text, en)      # "U-Trust Shalimar ka address" (D3): the outlet, not the exchange pitch
        return exchange_answer(en)
    fl = fuel_lineup_answer(text, low, models, en)
    if fl:
        return fl
    if LINEUP_RE.search(low) and not models:
        return lineup_answer(en)
    money_q =bool(EMI_RE.search(low) or OFFER_RE.search(low) or WARRANTY_RE.search(low))
    # "Fortuner 4x4 kaunse variant mein hai": the variants that carry it, before the feature check says a bare "yes"
    if models and VARIANTS_RE.search(low) and not money_q and not COMPETITOR_RE.search(low):
        r = model_data_answer(text, low, models, en)
        if r:
            return r
    # "Legender 4x4 ka price" / "Hilux 4x4 automatic kitne ka": a price ask, not "4x4 milta hai" (sales QA 2026-12-09 #2)
    if (models and not money_q and not COMPETITOR_RE.search(low) and PRICE_RE.search(low)
            and not SERVICE_RE.search(low) and not PART_RE.search(low)
            and (PRICE_STRONG_RE.search(low) or (_variant_words(low) and not any(
                rx.search(low) for rx in (MILEAGE_RE, SEAT_RE, AIRBAG_RE, ENGINE_RE, FEATURES_ASK_RE, COLOUR_RE, SAFETY_RE))))):
        return price_answer(text, models, en)
    feat = feature_answer(text, models, en)
    if feat:
        return feat
    if COMPETITOR_RE.search(low):
        if not models:
            return Reply("competitor", _pick(en, "Ji, main sirf Toyota aur Galaxy Toyota ki jaankari de sakti hoon; doosri company ke baare mein comment nahi karungi. Aapko kis type ki gaadi chahiye, SUV, MPV ya hatchback?",
                                             "I can only help with Toyota and Galaxy Toyota, so I won't comment on other brands. What kind of car are you looking for: SUV, MPV or hatchback?"))
        r = model_facts("", models[0], en)
        return Reply("competitor", _pick(en, "Doosri company ke baare mein main comment nahi karungi. ", "I won't comment on other brands. ") + r.line, r.path, r.title)
    # two Toyota models side by side ("Legender aur Fortuner mein kya farak hai", "Hycross vs Crysta")
    named = find_models(text) if in_flow else models
    if len(named) >= 2 and COMPARE_RE.search(low) and not money_q:
        return compare_answer(named, en)
    if not money_q:
        r = model_data_answer(text, low, models, en)
        if r:
            return r
    if DURATION_RE.search(low) and not models and not TD_RE.search(low) and not EMI_RE.search(low):
        return Reply("service_time", _pick(en, "Periodic service aam taur par usi din kuch ghanton mein ho jaati hai, aur express service sirf 60 minute mein. Repair ya body ka kaam ho toh gaadi dekh kar team exact time batati hai. Service book kar doon?",
                                           "A periodic service is usually done the same day in a few hours, and express service in just 60 minutes. For repairs or body work the team gives the exact time after seeing the car. Shall I book a service?"),
                     "/service/express", "Express Service")
    if BODYSHOP_RE.search(low) and not models:
        dl = _dealer("Moti Nagar", "body")
        line = _pick(en, f"Ji haan, hamara bodyshop Moti Nagar mein hai, {dl['address']}, phone {spoken_phone(dl['phones'][0])}. "
                         "Wahan denting-painting aur accident repair hota hai, cash ya insurance claim dono se. Kaam kya hai, main bodyshop advisor ka callback book kar doon?",
                     f"Yes, our bodyshop is in Moti Nagar, {dl['address']}, phone {spoken_phone(dl['phones'][0])}. "
                     "It does denting, painting and accident repairs, paid directly or through an insurance claim. Shall I book a callback from the bodyshop advisor?")
        return Reply("bodyshop", line, f"/locations/{dl['slug']}", dl["name"])
    if FREE_SERVICE_RE.search(low) and not models:
        return Reply("free_service", _pick(en, "Nayi Toyota ki pehli free service 1,000 km ya 1 mahine par hoti hai, jo pehle ho. Kitni free services milengi yeh model aur scheme par depend karta hai, service advisor gaadi number se check kar dete hain. Service book kar doon?",
                                           "A new Toyota's first free service is at 1,000 km or 1 month, whichever comes first. How many free services you get depends on the model and scheme; the service advisor checks it from your car number. Shall I book a service?"),
                     "/service/scheduled", "Scheduled Maintenance")
    if COMPLAINT_RE.search(low):
        return Reply("complaint", _pick(en, "Mujhe sach mein afsos hai ji ki aapko pareshani hui. Main aapki complaint senior team tak manager ke callback ke liye bhej sakti hoon; aapka mobile number bata dijiye?",
                                        "I'm really sorry for the trouble. I can send your complaint to the senior team for a manager's callback; could you share your mobile number?"),
                     "/customer-support", "Customer Support")
    if WAIT_RE.search(low) and not PRICE_RE.search(low):
        return waiting_answer(en)
    if EMI_RE.search(low):
        return emi_answer(text, models, en)
    if OFFER_RE.search(low):
        return offers_answer(models, en, text)
    if SERVICE_RE.search(low) and PRICE_RE.search(low):
        return Reply("service_price", _pick(en, "Service ka kharcha model, kilometres aur kaam par depend karta hai, isliye exact estimate service advisor gaadi dekh kar dete hain. Website ke hisaab se pre-paid service packages se pay-per-service ke mukable 25 percent tak bachat ho sakti hai. Service book kar doon?",
                                            "Service cost depends on the model, kilometres and the work, so the service advisor gives the exact estimate. Per the website, pre-paid service packages save up to 25 percent over paying per visit. Shall I book a service?"),
                     "/service-packages", "Service Packages")
    bm = BUDGET_RE.search(low)
    # `models` can be the booking's car (in_flow) when the customer names none: "10 se 12 lakh ke bich me car bta do"
    # during a Fortuner test drive is a budget question, not a Fortuner one
    names_model = bool(find_models(text)) if in_flow else bool(models)
    use_cue = any(rx.search(low) for _, rx in RECO_USE_RES)
    if (bm and (BUDGET_CTX_RE.search(low) or PRICE_RE.search(low) or BUDGET_RANGE_RE.search(low) or WHICH_CAR_RE.search(low)
                or CAR_WORD_RE.search(low)) and not names_model and not use_cue):
        rm = BUDGET_RANGE_RE.search(low)
        if rm:
            return budget_range_answer(float(rm.group(1)), float(rm.group(2)), en)
        return budget_answer(float(bm.group(1)), en)
    # "best family car batao", "city ke liye kaunsi gaadi", "highway ke liye 20 lakh tak": picked from the data only
    if not names_model and wants_reco(text, low):
        return reco_answer(text, en)
    spec = models and (MILEAGE_RE.search(low) or SEAT_RE.search(low) or AIRBAG_RE.search(low) or ENGINE_RE.search(low)
                       or TRANS_RE.search(low))
    if PRICE_RE.search(low) and not (spec and not PRICE_STRONG_RE.search(low)):
        return price_answer(text, models, en)
    if INSURANCE_RE.search(low):
        return _insurance_local(text, en) or insurance_answer(text, en)
    if WARRANTY_RE.search(low):
        return warranty_answer(text, models, en)
    if TIME_RE.search(low) and (LOC_RE.search(low) or not models):
        return location_answer(text, en, timing=True)
    if LOC_RE.search(low) or (find_area(text) and not in_flow and not models):
        return location_answer(text, en)
    if CONTACT_RE.search(low):
        return contact_answer(en)
    fl = fuel_lineup_answer(text, low, models, en)
    if fl:
        return fl
    if LINEUP_RE.search(low) and not models:
        return lineup_answer(en)
    # colours: the site's own colour list for the model (crawl api/vehicles.php, 2026-12-03)
    if models and COLOUR_RE.search(low) and data().by_key[models[0]].get("colors"):
        m = data().by_key[models[0]]
        cols = [c.replace("�", "e") for c in m["colors"]]   # the site feed has "Caf<U+FFFD> White"
        lst = ", ".join(cols[:-1]) + (_pick(en, " aur ", " and ") + cols[-1] if len(cols) > 1 else cols[0])
        return Reply("colours", _pick(en, f"{short_name(models[0])} website par {len(cols)} colours mein dikhti hai: {lst}. Kis colour ki availability check karwaun?",
                                      f"The {short_name(models[0])} is listed in {len(cols)} colours: {lst}. Which colour shall I check availability for?"),
                     f"/vehicle/{models[0]}", m["name"])
    # exact spec questions and a bare model name get the data; "Hilux off-road mein kaisi hai" (a descriptive
    # question) goes to the model with the website passages, and the model page opens by topic
    # words (2026-12-10): \w+ alone splits a Devanagari word at its vowel signs ("फॉर्च्यूनर" = 5 pieces), so
    # "फॉर्च्यूनर के बारे में बताओ" counted as 13 words and got no answer; Devanagari letters + signs now count as one
    nw = len(re.findall(r"[\wऀ-ॿ]+", text or ""))
    if models and (MILEAGE_RE.search(low) or SEAT_RE.search(low) or AIRBAG_RE.search(low) or ENGINE_RE.search(low)
                   or TRANS_RE.search(low) or (FUEL_RE.search(low) and not FEEL_RE.search(low) and not DESCRIBE_RE.search(low)) or nw <= 3
                   or (nw <= 5 and "?" in (text or ""))   # "जैसे हां hybrider है?"
                   or (nw <= 7      # "Fortuner ke baare mein batao" (2026-12-04: got a vague model answer)
                       and re.search(r"\b(ke\s+baa?re\s+(?:mein|me|main)|about|details?|jaankari|jankari)\b|के\s+बारे|जानकारी", low))):
        return model_facts(text, models[0], en)
    r = call_fragment_answer(text, low, models, en, in_flow)
    if r:
        return r
    return None


_TOPIC_RES = (("price", "PRICE_STRONG_RE"), ("mileage", "MILEAGE_RE"), ("seat", "SEAT_RE"), ("colour", "COLOUR_RE"),
               ("wait", "WAIT_RE"), ("engine", "ENGINE_RE"), ("gearbox", "TRANS_RE"), ("fuel", "FUEL_RE"), ("airbag", "AIRBAG_RE"),
               ("emi", "EMI_RE"), ("offer", "OFFER_RE"), ("warranty", "WARRANTY_RE"), ("spec", "SPEC_ANY_RE"),
               ("variants", "VARIANTS_RE"), ("features", "FEATURES_ASK_RE"))
# a question about an attribute of "the" car: with no model named, it is about the car the conversation is on
# ("aur iska boot space?", "safety rating kya hai?") instead of going to the model
FOLLOW_ATTR_RE = re.compile("|".join(f"(?:{r.pattern})" for r in (MILEAGE_RE, SEAT_RE, AIRBAG_RE, ENGINE_RE, TRANS_RE, FUEL_RE,
                                                                     SPEC_ANY_RE, VARIANTS_RE, FEATURES_ASK_RE, SAFETY_RE,
                                                                     TURBO_RE, COLOUR_RE, PRICE_STRONG_RE)), _I)
_CLAUSE_SPLIT = re.compile(r"\s+(?:aur|and|tatha|plus|or\s+phir|aur\s+phir)\s+|\s*[,;?]\s*|\s+और\s+|\s+तथा\s+", re.I)


def _topics(low: str) -> list[str]:
    g = globals()
    return [name for name, rx in _TOPIC_RES if rx in g and g[rx].search(low)]


# sales QA 2026-12-09 #1: "top model ka price" / "4x4 ka price" / "offer kya hai" right after a car's answer is about
# THAT car (the generic price list / "kaunse model mein chahiye?" came back)
CTX_CAR_ASK_RE = re.compile(
    r"\b(top|base|highest|lowest|sabse\s+(?:upar|neeche)|4\s*x\s*4|4wd|awd|automatic|manual|cng|hybrid|diesel|petrol|"
    r"sunroof|iski|iska|iske|isme|ismein|uski|uska|uske|yeh\s+wali|ye\s+wali|wali|variant\w*|model\s+ka|"
    r"zx|vx|gx|gx\s*\(?o\)?|v|g|s|e|e-cng|crysta\s+vx)\b|इसकी|इसका|इसके|इसमें|टॉप|बेस", _I)
CTX_CAR_SKIP_RE = re.compile(
    r"\b(price\s*list|sab(?:hi|ki|ke)?|saari|sari|all|range|lineup|line-up|models|gaadiyan|gaadiyon|cars|sabse\s+sast\w*|"
    r"budget|under|andar|tak\s+ki|compare|vs|versus|service|servicing|insurance|claim|purani|old|exchange|used)\b", _I)


# "family ke liye kaunsi gaadi", "electric car hai kya": a question about the whole line-up, not the car talked about before (2026-12-15)
CTX_OTHER_CAR_RE = re.compile(r"\b(?:kaun\s*s[ia]|kons[ia]|which|koi|toyota\s+ki)\s+(?:\w+\s+)?(?:toyota|car|gaa?di|suv|model)\b|\b(?:electric|ev|cng|hybrid|diesel|automatic)\s+(?:car|gaa?di|suv)\b"
                              r"|कौन\s*सी\s+(?:गाड़ी|कार)|इलेक्ट्रिक\s+(?:गाड़ी|कार)", _I)


def asks_fact(low: str) -> bool:
    """A question, also without a question word: "Glanza ka mileage" in the middle of a booking (2026-12-15: the booking asked on)."""
    return is_question(low) or (len(low.split()) <= 6 and any(rx.search(low) for rx in (
        MILEAGE_RE, PRICE_STRONG_RE, AIRBAG_RE, FEATURES_ASK_RE, COLOUR_RE, EMI_RE, OFFER_RE)))


def ctx_car_ask(low: str) -> bool:
    if CTX_OTHER_CAR_RE.search(low) and not re.search(r"\b(is|us)(?:k[aie]|me|mein)\b", low, _I):
        return False
    if CTX_CAR_SKIP_RE.search(low) or COMPETITOR_RE.search(low) or LINEUP_RE.search(low) or PART_RE.search(low):
        return False
    return bool(FOLLOW_ATTR_RE.search(low) or PRICE_RE.search(low) or ONROAD_RE.search(low) or OFFER_RE.search(low)
                or EMI_RE.search(low) or BOOKING_AMT_RE.search(low) or COLOUR_RE.search(low)
                or (CTX_CAR_ASK_RE.search(low) and is_question(low))
                or ((TOP_RE.search(low) or BASE_RE.search(low)) and len(low.split()) <= 5))     # "hybrid top model"


# 2026-12-15: both went to the model, which offered a booking or said it could not confirm. Facts: the site's service booking
# page (service_kb periodic_intervals) and its claim steps (insurance_kb claim_process) + the Moti Nagar bodyshop line above.
SERVICE_WHEN_RE = re.compile(r"\bservic\w*\b.{0,25}\b(?:kitne\s+(?:km|kms|kilomet\w*|mahin\w*|din)|kab\s+(?:kar\w*|ho\w*|deni|leni))\b|"
                             r"\bkitne\s+(?:km|kms|kilomet\w*|mahin\w*)\b.{0,25}\bservic\w*|\bservice\s+(?:interval|schedule)\b|"
                             r"\b(?:when|how\s+often)\b.{0,30}\bservic\w*|सर्विस.{0,15}(?:कितने\s+(?:किलोमीटर|महीने)|कब\s+कर)", _I)
SERVICE_WHEN_NOT_RE = re.compile(r"\b(ready|book\w*|free|status|milegi|mil\w*|appointment|cent\w*|open|khul\w*|band|express|cost|price|kharch\w*|already|ho\s+ga?yi|ho\s+chuk\w*)\b", _I)
ACCIDENT_NOW_RE = re.compile(r"\b(?:accident|takkar)\b.{0,15}\b(?:ho\s+ga?y[aie]|hua|hui|lag\s+ga?yi)\b|\b(?:accident|takkar)\b.{0,25}\bkya\s+kar\w*|"
                             r"\bgaa?di\s+(?:thuk|thok)\w*\s+ga?yi\b|\b(?:had|met\s+with)\s+an\s+accident\b|(?:एक्सीडेंट|टक्कर).{0,12}(?:हो\s*ग|हुआ|हुई|लग)", _I)


def owner_topic_answer(text: str, low: str, en: bool) -> Reply | None:
    if ACCIDENT_NOW_RE.search(low) and not re.search(r"\b(exchange|bech\w*|sell|used|status|surveyor|chori)\b", low, _I):
        return Reply("accident", _pick(
            en, "Umeed hai aap theek hain. Sabse pehle insurance company ko turant inform kijiye, phir gaadi hamare Moti Nagar bodyshop par laiye; surveyor aur claim ka kaam bodyshop advisor coordinate karte hain. Main bodyshop advisor ka callback book kar doon?",
            "I hope you're safe. Inform your insurance company right away, then bring the car to our Moti Nagar bodyshop; the advisor coordinates the surveyor and the claim. Shall I book a callback from the bodyshop advisor?"),
            "/insurance", "Insurance")
    if SERVICE_WHEN_RE.search(low) and not SERVICE_WHEN_NOT_RE.search(low):
        return Reply("service_interval", _pick(
            en, "Periodic service 1,000 km ya 1 mahine, 5,000 km ya 6 mahine, aur 10,000 km ya 12 mahine par hoti hai; aapki gaadi ka exact schedule owner's manual mein hai. Main service book kar doon?",
            "Periodic service is due at 1,000 km or 1 month, 5,000 km or 6 months, and 10,000 km or 12 months; your owner's manual has the exact schedule. Shall I book a service?"),
            "/service/scheduled", "Periodic Service")
    return None


_PRICIEST_RE = re.compile(r"\b(?:sabse|sab\s+se|most|top)\s+(?:\w+\s+)?(?:me+h+a?n?gi?|mehengi|expensive|costly)|\bcostliest\b|सबसे\s+(?:महंगी|महँगी)", _I)
_UT_WHAT_RE = re.compile(r"\bu-?\s?trust\b.*\b(?:kya|what|matlab|meaning|bare|baare|about|samjha\w*)\b|\bwhat\b.*\bu-?\s?trust\b", _I)
_PICKDROP_RE = re.compile(r"\bpick\s*-?\s*(?:up)?\s*(?:and|aur|&|-|/|or|ya|n)?\s*drop\b|\bpick\s*-?\s*up\b.*\b(?:milt\w*|available|facility|suvidha|service|hota|hoti|karte)\b|पिक\s*-?\s*अप", _I)
_ASKS_RE = re.compile(r"\b(?:kya|milt\w*|mileg\w*|available|possible|sakt\w*|hot[ai]|facility|suvidha|can|do\s+you|is|free)\b|क्या|मिल|सकत", _I)
_HOME_RE = re.compile(r"\b(?:ghar\s+(?:par|pe|pr|me|mein)|home|doorstep|door\s*step)\b|घर\s+(?:पर|पे)", _I)
_AUTO_RE = re.compile(r"\b(?:automatic|auto\s*gear|amt|cvt)\b|ऑटोमैटिक", _I)
_AUTO_NAME_RE = re.compile(r"\b(?:AT|AMT|CVT|Hybrid)\b")


_CHEAPEST_RE = re.compile(r"\b(?:sabse|sab\s+se)\s+(?:\w+\s+)?(?:sast[aie]|kifa+yati|kam\s+(?:price|daam|keemat|kimat))\b|\b(?:cheapest|least\s+expensive|most\s+affordable|lowest\s+priced?)\b"
                          r"|सबसे\s+(?:सस्त[ीाे]|किफायती)", _I)
_CHEAP_KINDS = (("automatic", "automatic"), ("CNG", r"\bcng\b|सीएनजी"), ("hybrid", r"\bhybrid\b|हाइब्रिड"), ("diesel", r"\bdiesel\b|डीज़?ल"))


def lakh_words(text: str) -> str:
    """"1,00,000 km" -> "1 lakh km", "2,20,000" -> "2.2 lakh": the voice read the Indian commas as "one million" (call recording 2026-12-16)."""
    return re.sub(r"(?<![\d,])(\d{1,2}),(\d\d),(\d{3})(?![\d,])", lambda m: f"{int(m[1] + m[2] + m[3]) / 100000:g} lakh" if m[3] == "000" else m[0], text or "")


def superlative(text: str) -> bool:
    """"Sabse sasti / sabse mehngi Toyota": about the whole range, whatever car the talk was on."""
    low = norm(text)
    return bool(_CHEAPEST_RE.search(low) or _PRICIEST_RE.search(low))


def about_service(text: str) -> bool:
    """"(ab) service / insurance / finance ke baare me batao": a new topic, not the service of the car just named."""
    return bool(re.search(r"\b(?:servic\w*|insurance|bima|finance|loan|exchange|u-?\s?trust|showrooms?)\s+(?:ke|ki|k)\s+ba+re\b|\babout\s+(?:the\s+|your\s+)?(?:servic\w*|insurance|finance|loans?|exchange)\b"
                          r"|(?:सर्विस|इंश्योरेंस|फाइनेंस|लोन)\s+के\s+बारे", norm(text), _I))


def cheapest_answer(low: str, en: bool) -> Reply | None:
    """"Sabse sasti Toyota kaunsi hai?", also "... 7 seater / SUV / automatic / CNG": the lowest listed price, from the price list."""
    d, seats, suv = data(), re.search(r"\b([5-8])\s*-?\s*(?:seater|seat|log)", low), re.search(r"\bsuv\b|एसयूवी", low, _I)
    if seats and seats[1] == "8":
        return None                                  # seater_answer has the wording for it
    kind = next((k for k, rx in _CHEAP_KINDS if (_AUTO_RE if k == "automatic" else re.compile(rx, _I)).search(low)), "")
    fit = []
    for m in d.models:
        k = m["model_key"]
        if (seats and (int(m.get("seating_capacity") or 0) != int(seats[1]) or k in SEATS_UNSURE)) or (suv and m.get("body_type") != "SUV"):
            continue
        if kind and kind != "automatic":
            f = fuel_from(k, kind.lower())
            v = [f] if f else []
        else:
            v = [(p, n) for n, p in d.model_prices(k) if not kind or _AUTO_NAME_RE.search(n)]
        if v:
            fit.append((*min(v), k))
    if not fit:
        return None
    fit.sort()
    word = " ".join(x for x in ((f"{seats[1]}-seater" if seats else ""), kind, ("SUV" if suv else "")) if x)
    nm = lambda f: f"{short_name(f[2])} {f[1]}".strip() if kind else short_name(f[2])   # noqa: E731
    a, b = fit[0], (fit[1] if len(fit) > 1 else None)
    hi = f"Sabse kifayati {word or 'Toyota'} {nm(a)} hai, {rupees(a[0], False)} se" + (f", uske baad {nm(b)} {rupees(b[0], False)} se" if b else "")
    e = f"The most affordable {word or 'Toyota'} is the {nm(a)}, from {rupees(a[0], True)}" + (f", then the {nm(b)} from {rupees(b[0], True)}" if b else "")
    return Reply("reco", _pick(en, hi + ", ex-showroom Delhi. Iski details bataun ya test drive book karun?",
                               e + ", ex-showroom Delhi. Shall I tell you more, or book a test drive?"), "/price-list", "Price List")


def gap_answer(text: str, low: str, models: list[str], en: bool) -> Reply | None:
    """2026-12-16 full test: questions the data or the website answers, which went to "confirm karna padega" or to another topic."""
    d = data()
    if not models and _CHEAPEST_RE.search(low) and not COMPETITOR_RE.search(low) and not EMI_RE.search(low) \
            and not re.search(r"\b(?:service|insurance|variant|used|purani|second|loan|package|mileage)\b", low, _I):
        r = cheapest_answer(low, en)
        if r:
            return r
    if not models and _PRICIEST_RE.search(low) and not COMPETITOR_RE.search(low) and not re.search(r"\b(?:service|insurance|variant|used|purani)\b", low, _I):
        top = sorted(((d.range_of(m["model_key"])[0], m["model_key"]) for m in d.models), reverse=True)[:2]
        (p1, k1), (p2, k2) = top
        return Reply("reco", _pick(en, f"Sabse mehngi {short_name(k1)} hai, {rupees(p1, en)} se, uske baad {short_name(k2)} {rupees(p2, en)} se, ex-showroom Delhi. Aapka budget lagbhag kitna hai?",
                                   f"The most expensive is the {short_name(k1)}, from {rupees(p1, en)}, then the {short_name(k2)} from {rupees(p2, en)}, ex-showroom Delhi. What's your rough budget?"),
                     "/price-list", "Price List")
    if not models and _AUTO_RE.search(low) and not EMI_RE.search(low):
        b = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|लाख)", low)
        if b and not BUDGET_RANGE_RE.search(low):
            cap, fit = float(b[1]) * 100_000, []
            for m in d.models:
                v = [(p, n) for n, p in d.model_prices(m["model_key"]) if _AUTO_NAME_RE.search(n) and p <= cap]
                if v:
                    fit.append((min(v), m["model_key"]))
            fit = sorted(fit)[:3]
            if fit:
                hi = ", ".join(f"{short_name(k)} {n} {rupees(p, False)}" for (p, n), k in fit)
                e = ", ".join(f"the {short_name(k)} {n} at {rupees(p, True)}" for (p, n), k in fit)
                return Reply("budget", _pick(en, f"{money(int(cap))} ke andar automatic mein, ex-showroom Delhi: {hi}. Kiski test drive book karun?",
                                             f"Automatics within {money(int(cap))}, ex-showroom Delhi: {e}. Which one shall I book a test drive for?"), "/price-list", "Price List")
    if _UT_WHAT_RE.search(low) and not find_area(text):
        return Reply("utrust_about", _pick(en, "Toyota U-Trust hamara used car wing hai: certified purani Toyota kharid sakte hain, aur apni purani gaadi ka free evaluation karwa kar bech ya exchange kar sakte hain, RC transfer mein bhi help milti hai. Aapko kharidni hai ya bechni hai?",
                                           "Toyota U-Trust is our used car wing: you can buy a certified used Toyota, or get a free evaluation of your old car and sell or exchange it, with RC transfer help. Are you looking to buy or sell?"),
                     "/u-trust", "Toyota U-Trust")
    if re.search(r"\b(?:used|second\s*-?\s*hand|pre-?owned)\b|सेकंड\s*हैंड", low, _I) and re.search(r"\b(?:hai|hain|have|any|koi)\b|है", low, _I) \
            and not LOC_RE.search(low) and not re.search(r"\b(?:bech\w*|sell\w*|exchange|mer[aei]|my|apn[ai]|loan|insurance|service|warranty)\b|बेच|मेरी", low, _I):
        return _info_answer_one(text + " chahiye", en, models)
    if TD_RE.search(low) and _HOME_RE.search(low) and _ASKS_RE.search(low):
        return Reply("home_td", _pick(en, "Ji, website ke hisaab se free doorstep test drive book ho sakti hai; aapke area ka time team call karke confirm karti hai. Kaunsi gaadi dekhni hai?",
                                      "Yes, our website offers a free doorstep test drive; the team calls to confirm the time for your area. Which car would you like to try?"),
                     "/book-test-drive", "Book Test Drive")
    if _PICKDROP_RE.search(low) and not find_area(text) and _ASKS_RE.search(low):
        return Reply("pickup", _pick(en, "Website par free pick and drop Elite Protection service package mein likha hai, 20 kilometre tak. Baaki service ke saath milega ya nahi, yeh service advisor confirm karte hain.",
                                     "The website lists free pick and drop in the Elite Protection service package, within 20 km. For other services the service advisor confirms it."),
                     "/service-packages", "Service Packages")
    if BATTERY_RE.search(low) and WARRANTY_RE.search(low) and re.search(r"\bhybrid\b|हाइब्रिड", low, _I) and (not models or models[0] == "hyryder"):
        return Reply("warranty", _pick(en, "Hyryder ki hybrid battery par 8 saal ki warranty hai; poori gaadi par 3 saal ya 1 lakh km, jo 5 saal tak badh sakti hai.",
                                       "The Hyryder's hybrid battery has an 8 year warranty; the car itself has 3 years or 1 lakh km, extendable to 5 years."), "/ownership-benefits", "Ownership Benefits")
    return None


def info_answer(text: str, en: bool, models: list[str], in_flow: bool = False) -> Reply | None:
    """A fixed answer for an information question. Two questions in one message ("Fortuner ka price aur mileage?",
    "seats aur price", "mileage aur colours") get both answered (owner 2026-12-04: the mileage half was dropped):
    each clause is answered on its own with the same car, then the answers are joined, one closing question."""
    low = norm(text)
    if not in_flow:
        r = gap_answer(text, low, models, en)
        if r:
            return r
        r = owner_topic_answer(text, low, en)
        if r:
            return r
        if not models and wants_new_car(text):   # no car named: what it is for, first (2026-12-16)
            return _need_next(_need_facts(text), en)
        r = bare_topic(text, en)
        if r:
            return r
        if not models and BAND_ONLY_RE.match(_digits(text or "")):         # "10 se 12 me": "lakh" left out
            f = _need_facts(text)
            if f.get("lo"):
                return budget_range_answer(f["lo"], f["hi"], en)
    if models and wants_lineup(text, models):    # "kon kon car h jaise glanza innova"
        return lineup_answer(en)
    r = loan_followup(text, en) or unsure_fact(text, models, en)
    if r:
        return r
    if len(_topics(low)) >= 2 and not (OPINION_TAIL_RE.search(low) and SPEC_ANY_RE.search(low)):
        parts = [c for c in _CLAUSE_SPLIT.split(text or "") if c and c.strip()]
        replies, seen = [], set()
        for c in parts:
            tps = _topics(norm(c))
            if not tps or tps[0] in seen:
                continue
            r = _info_answer_one(c, en, models, in_flow)
            if r is None or r.kind in {x.kind for x in replies}:
                continue
            seen.add(tps[0])
            replies.append(r)
        if len(replies) >= 2:
            def body(line: str) -> str:      # all but the last answer: its main sentence only (the turn's word cap
                ss = re.split(r"(?<=[.!?।])\s+", line.strip())   # otherwise cut the second answer out)
                facts = [x for x in ss if not x.endswith("?")] or ss
                return next((x for x in facts if re.search(r"\d", x)), facts[0])   # the sentence with the number
            line = " ".join(body(r.line) for r in replies[:-1]) + " " + replies[-1].line
            first = replies[0]
            return Reply(first.kind, line.strip(), first.path, first.title,
                         actions=list(first.actions or replies[-1].actions or []))
    return _info_answer_one(text, en, models, in_flow)


# LATENCY 2026-12-04 (owner: "answer in milliseconds, the AI shouldn't take time deciding"): GT-call fragments the rules
# above did not own went to the model (1.9-4 s, sometimes a made-up fact: "battery 2 se 5 saal"). Each answer below
# is built from data/structured (warranty_text) or a live GT-call Q&A row (data/fastpath_rows.json), never a new fact.
BATTERY_RE = re.compile(r"\bbattery\b|\bबैटरी\b|बैटरी", _I)
BATTERY_LIFE_RE = re.compile(r"\b(saal|sal|years?|kitne|kitni|kitna|warrant\w*|life|chal\w*|tak)\b|साल|वारंटी", _I)
ROADSIDE_RE = re.compile(r"\b(road\s*side|rsa|towing|tow|crane|breakdown|break\s+down)\b|रोड\s*साइड|टोइंग", _I)
WASH_RE = re.compile(r"\b(wash\w*|dhulai|dry\s*clean\w*|interior\s+clean\w*|foam\s+wash)\b|वॉश|वाशिंग|धुलाई", _I)
NUMBER_GOT_RE = re.compile(r"\bnumber\s+(?:aa|mil|pahunch|note)\s*(?:gaya|gya|liya|hua|ho\s+gaya)\b|"
                           r"\b(?:get|got|received|have)\s+my\s+number\b|(?:नंबर|\bnumber)\s+(?:आ|मिल|नोट|पहुंच)", _I)
OWNER_RE = re.compile(r"\b(meri|mere\s+paas|mere\s+pass|hamari|humari|i\s+have\s+an?|i\s+own\s+an?|my)\b|मेरी|मेरे\s+पास|हमारी", _I)
WHICH_CAR_RE = re.compile(r"\b(kaun\s*si|kaunsi|konsi|kon\s+si|which)\s+(gaadi|gadi|car|model)\b|कौन\s*सी\s+गाड़ी", _I)


def call_fragment_answer(text: str, low: str, models: list[str], en: bool, in_flow: bool = False) -> Reply | None:
    """Fixed answers for the GT-call fragments that used to go to the model (bench/latency probe, 2026-12-04)."""
    words = len((text or "").split())
    if ROADSIDE_RE.search(low):
        return Reply("roadside", _pick(en, "Toyota roadside assistance aur towing arrange ho jaati hai; aapki gaadi par yeh cover hai ya charge lagega, yeh team gaadi number se batati hai. Aapki gaadi abhi kahan hai, main team se callback karwa doon?",
                                       "Toyota roadside assistance and towing can be arranged; whether it's covered for your car or charged, the team checks from your car number. Where is your car right now, shall I get the team to call you?"),
                     "/customer-support", "Customer Support")
    if BATTERY_RE.search(low) and BATTERY_LIFE_RE.search(low):
        return Reply("battery", _pick(en, "Hyryder ki hybrid battery par 8 saal ki warranty milti hai, aur Ebella ki battery par 8 saal ya 2 lakh km. Normal 12-volt battery ki warranty purchase date aur battery type par depend karti hai, service advisor bill se check kar dete hain. Aapki gaadi kaunsi hai?",
                                      "The Hyryder's hybrid battery has an 8 year warranty, and the Ebella's battery 8 years or 2 lakh km. A regular 12-volt battery's warranty depends on its purchase date and type; the service advisor checks it from the bill. Which car do you have?"),
                     "/ownership-benefits", "Ownership Benefits")
    if WASH_RE.search(low):
        # the site's names (owner 2026-12-05): Exterior Beautification = Toyota Car Spa, Interior Beautification = Interior Enrichment
        return Reply("wash", _pick(en, "Ji haan, service ke saath washing hoti hai. Alag se Toyota Car Spa yaani Exterior Beautification, Interior Enrichment yaani cabin ki deep cleaning, aur T-Gloss detailing bhi karwa sakte hain. Book kar doon?",
                                   "Yes, a wash comes with the service. Separately there's the Toyota Car Spa (Exterior Beautification), Interior Enrichment for a deep cabin clean, and T-Gloss detailing. Shall I book one?"),
                     "/service", "Toyota Car Services")
    if NUMBER_GOT_RE.search(low) and not in_flow:
        return Reply("number_check", _pick(en, "Abhi mere paas aapka number note nahi hua hai. Apna 10 digit mobile number bata dijiye, team usi par call karegi.",
                                           "I don't have your number noted yet. Please tell me your 10-digit mobile number and the team will call you on it."))
    if (models and OWNER_RE.search(low) and words <= 16 and not in_flow and not SERVICE_RE.search(low)
            and not INSURANCE_RE.search(low) and not TD_RE.search(low) and not PRICE_RE.search(low)):
        if {"crysta", "hycross"} <= set(models[:2]) and not re.search(r"\b(crysta|hycross|hi\s*cross|hai\s*cross)\b|क्रिस्टा|हाइक्रॉस", low, _I):
            # a bare "Innova" names both: never assume Hycross (2026-12-09 calls eval)
            return Reply("owner", _pick(en, "Aapke paas Innova hai; Innova Crysta ya Innova Hycross? Bataiye, uski service, insurance ya kisi aur cheez mein madad chahiye?",
                                        "You have an Innova; is it the Innova Crysta or the Innova Hycross? Do you need help with its service, insurance or something else?"))
        n = short_name(models[0])
        return Reply("owner", _pick(en, f"Aapke paas {n} hai. Bataiye, uski service, insurance ya kisi aur cheez mein madad chahiye?",
                                    f"You have a {n}. Tell me, do you need help with its service, insurance or something else?"))
    if WHICH_CAR_RE.search(low) and not models:
        return lineup_answer(en)
    # "appointment reschedule karna hai": a booking that exists, not a new one (fastpath V051 answers it; fixer B)
    if (BOOK_RE.search(low) and re.search(r"\b(book\w*|appointment|slot)\b|बुक", low, _I) and not models and words <= 8
            and not re.search(r"\b(re-?schedul\w*|postpone\w*|prepone\w*|shift|badal\w*|change|status)\b|बदल", low, _I)):
        return Reply("book_which", _pick(en, "Booking kis cheez ki karni hai: test drive, service ya insurance?",
                                         "Sure! What would you like to book: a test drive, a service or insurance?"))
    return None


# ---- 2026-12-16 real calls: "new car lena h" got a car nobody had named (the one talked about before, or a website page). First the
# need, one question a turn (self / family, budget, 5 or 7 seats, fuel), only then at most two models. Used by the chained card (turn) and the realtime call
# (app.py toyota_answer); the state is `s.need`, or what Neha's last line asked.
_CARW = r"(?:gaadi|gadi|gaari|gari|gaadiya\w*|cars?|vehicle|suv)"
_WANTW = (r"(?:le|lu|lun|loon|lena|leni|lene|leny|lenaa|lunga|lungi|loonga|loongi|kharid\w*|khareed\w*|buy\w*|purchas\w*|chahiye|chaiye|chahie|"
          r"chahye|chahta|chahti|dekhni|dekhna|dekhne|dekh\s+rah\w+)")
_NEWW = r"(?:new|nayi|nai|naya|naye|nyi|nayee|ne|nye)"
NEW_CAR_RE = re.compile(
    rf"\b{_CARW}\b(?:\s+\w+){{0,3}}?\s+{_WANTW}\b|"
    rf"\b(?:buy|buying|purchase|purchasing|get|want|need|looking\s+for|interested\s+in|kharid\w*|leni\s+hai|lena\s+hai)\s+(?:\w+\s+){{0,3}}?{_CARW}\b|"
    rf"^\W*(?:(?:haan|ha|ji|yes|hello|mujhe|muje|mujhko|humko|hamko|a|ek)\W+)*{_NEWW}\s+{_CARW}"
    r"(?:\s+(?:ke|ka|ki|liye|baare|bare|mein|me|hai|h|please|ji|batao|bataiye|dikhao|dikhaiye))*\W*$|"
    r"(?:गाड़ी|गाडी|गाड़ी|कार)\s*(?:\S+\s+){0,2}?(?:ले|खरीद|ख़रीद|चाहिए|देखनी|देखना)", _I)
# the same words with another meaning: a question about a car, a loan, an old car, a car given for service, a place
NEW_CAR_NOT_RE = re.compile(
    r"\b(?:loan|emi|finance|brochure|price|kimat|keemat|daam|rate|mileage|average|features?|details|photos?|variants?|colou?rs?|specs?|quotation|"
    r"kitne|kitna|kitni|kaise|kaisi|kaisa|kab|kyu\w*|kyon|why|how|when|kaun\w*|kon\w*|which|what|pick\s*-?\s*up|purani|purana|old|used|second|certified|"
    r"pre-?owned|bech\w*|sell\w*|exchange|delivery|waiting|accessor\w*|parts?|chabi|key|rc|rent\w*|kiray\w*|li\s+(?:thi|hai|h)|liya|"
    r"le\s+(?:li\w*|ja\w*|aa\w*|kar|ke|gay\w*)|lene\s+(?:aa\w*|ja\w*)|showrooms?|kahan|kaha|kidhar|address|offers?|discount|scheme|servic\w*|insurance|"
    r"bima|claim|ready|cancel|dealers?|dealership|deals?|place|experience|nahi|nahin|nhi|mat|not|don'?t|electric|ev)\b|"
    r"कौन|कितन|कैसे|कब|पुरानी|सेकंड|बेच|नहीं|नही|मत|किराए|कहा|लोन|सर्विस|बीमा|इलेक्ट्रिक|ईएमआई|फाइनेंस|ख़?रीदी|ख़रीदी|ले\s*ली|ले\s*लिया|लिया", _I)
_NUMW = {"teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "chhah": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "dus": 10,
         "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15, "bees": 20, "pachees": 25, "pachis": 25, "pachchis": 25, "tees": 30, "chalis": 40,
         "chaalis": 40, "pachas": 50, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11,
         "बारह": 12, "पंद्रह": 15, "पन्द्रह": 15, "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50}
_NUMW_RE = re.compile(r"(?<![\wऀ-ॿ])(" + "|".join(sorted(_NUMW, key=len, reverse=True)) + r")(?![\wऀ-ॿ])"
                      r"(?=\s*(?:se|to|-|से|lakh|lac|लाख|log|logon|logo|लोग|लोगों|members?|jan|seat\w*|tak|तक|ke\s+andar|\W*$))", _I)
_UNIT = r"(?:lakhs?|lacs?|l|लाख)"
_N = r"(\d{1,3}(?:\.\d+)?)"
NEED_RANGE_RE = re.compile(rf"(?<![\d.]){_N}\s*{_UNIT}?\s*(?:se|-|–|to|ya|and|aur|से)\s*{_N}(?![\d.])", _I)
NEED_ONE_RE = re.compile(rf"(?<![\d.]){_N}\s*{_UNIT}(?![a-z])", _I)
NEED_BARE_RE = re.compile(rf"^\W*(?:(?:budget|mera|around|lagbhag|about|approx|under|max|maximum|within|upto|up\s+to|hai|h|ji|haan|yahi|bas|is|it'?s|my)\W+)*{_N}"
                          r"(?:\W+(?:tak|ke|ka|ki|andar|aas|paas|aaspaas|me|mein|m|hai|h|budget|ji|around|max|under|lagbhag|niche|neeche|तक|में|है|का))*\W*$", _I)
# "10 se 12 me" (real call): a price band said without "lakh"
BAND_ONLY_RE = re.compile(rf"^\W*(?:(?:budget|mera|around|lagbhag|bas|hai|ji|haan)\W+)*{_N}\s*(?:se|-|–|to|से)\s*{_N}\W*(?:ke\s+)?"
                          r"(?:me|mein|m|andar|be+ch|bich|tak|budget|ka\s+budget|में|तक)(?:\s+(?:me|mein|ki|wali|batao|bataiye|dikhao|car|gaadi|gadi|hai|h))*\W*$", _I)
NEED_SEATS_RE = re.compile(r"(?<!\d)(\d{1,2})\s*-?\s*(?:log\w*|members?|people|persons?|jan[eo]?|seat\w*|passengers?|लोग\w*|सीटर)|\bfamily\s+of\s+(\d{1,2})\b", _I)
# no answer to the pending question: it is not asked again
NO_PREF_RE = re.compile(r"\b(?:budget|abhi|kuch|koi|no|not|fix\w*|pata|socha|decide|maloom|malum|batana|batani|idea)\b.{0,20}\b(?:nahi|nahin|nhi|issue|problem|preference|limit|sure|idea)\b|"
                        r"\b(?:koi|kuch|jo|kaisi|kaisa|kitna)\s+bhi\b|\b(?:don'?t\s+know|doesn'?t\s+matter|any(?:thing)?|either|dono|both|flexible|skip|rehne\s+do|farak\s+nahi|fark\s+nahi|"
                        r"aap\s+(?:hi\s+)?bata\w*)\b|पता\s*नहीं|कोई\s*भी|कुछ\s*भी|जो\s*भी|दोनों|मालूम\s*नहीं", _I)
_USE_MORE = [(u, re.compile(rx, _I)) for u, rx in (
    ("family", r"\b(?:family|famil\w*|famly|parivar|pariwar|ghar|dono|both|log|logon|logo|members?|mummy|papa|parents|wife|biwi)\b|फैमिली|फ़ैमिली|परिवार|घर|लोग|दोनों"),
    ("city", r"\b(?:offi[cs]e?s?|ofice|ofis|daily|dailly|roz\w*|personal|apne\s+liye|mere\s+liye|khud|self|myself|me\s+only|akel\w*|apna|job|commut\w*|local)\b|ऑफिस|ऑफ़िस|रोज|डेली|शहर|अपने\s+लिए|मेरे\s+लिए|खुद"))]
# a turn with one of these is about something else, also right after the need question
_NEED_OTHER = re.compile(r"\b(?:test\s*driv\w*|servic\w*|showrooms?|address|kahan|kaha|brochure|offers?|discount\w*|down\s*-?\s*payment|saal|years?|km|kms|baje|am|pm|"
                         r"number|variants?|colou?rs?|features?|warranty|exchange|bech\w*|thank\w*|bye)\b|सर्विस|शोरूम|कहा", _I)
_OWN_GAADI_RE = re.compile(r"\b(?:meri|mere|hamari|hamare|apni|my|our)\s+(?:\w+\s+)?(?:car|gaa?di)\b|\bkharab\b|मेरी\s+(?:गाड़ी|कार)|खराब", _I)
_BODIES = (("SUV", r"\bsuv\b|एसयूवी"), ("Hatchback", r"\bhatch\s*-?back\b"), ("Sedan", r"\bsedan\b"), ("MPV", r"\bmpv\b"))
# which question her last line asks (the voice model words it its own way)
NEED_ASKED_RES = [(k, re.compile(rx, _I)) for k, rx in (
    ("budget", r"\bbudget\b.*(?:\b(?:kitna|kitne|kya|bata\w*|what|how\s+much)\b|\?)|\bwhat.{0,20}\bbudget\b|बजट"),
    ("use", r"\bfamily\b.*\b(?:daily|office|roz|drive|city|personal|apne|khud|yourself)\b|\b(?:daily|office|city|apne|khud|yourself|personal)\b.*\bfamily\b|family\s+size|kitne\s+log"),
    ("seats", r"\b5\W*(?:seat\w*)?\W+(?:chahiye\W+)?(?:ya|or|aur)\W+(?:a\W+)?7|(?:5|five)\W*seater.*(?:7|seven)\W*seater|kitne\s+seat"),
    ("fuel", r"\bpetrol\b.*\b(?:cng|hybrid|diesel)\b.*\?|पेट्रोल.*(?:सीएनजी|हाइब्रिड)"))]


def _digits(text: str) -> str:
    return _NUMW_RE.sub(lambda m: str(_NUMW[m.group(1).lower()]), text or "")


def wants_lineup(text: str, models: list[str] | None = None) -> bool:
    """"Kon kon sa car h apke pass", also with cars named as examples ("jaise glanza innova kon kon sa h")."""
    low = norm(text)
    if not LINEUP_RE.search(low):
        return False
    models = find_models(text) if models is None else models
    return not models or bool(LINEUP_WITH_CARS_RE.search(low)) and not any(rx.search(low) for rx in (PRICE_STRONG_RE, EMI_RE, FEATURES_ASK_RE, MILEAGE_RE))


def wants_new_car(text: str) -> bool:
    """"new car lena h", "gaadi kharidni hai", "नई कार लेनी है": the wish for a car, none named and nothing else asked."""
    low = norm(text)
    if (len((text or "").split()) > 18 or NEW_CAR_NOT_RE.search(low) or COMPETITOR_RE.search(low) or TD_RE.search(low) or find_models(text)
            or wants_lineup(text, [])):
        return False
    return bool(NEW_CAR_RE.search(low) or NEW_CAR_RE.search(text or ""))


def car_in_talk(turns: list, n: int = 8) -> list[str]:
    """The car the customer named last, not further back than their last wish for "a new car" (which names none)."""
    for t in reversed((turns or [])[-n:]):
        if t.get("role") != "user":
            continue
        ks = find_models(t.get("text") or "")
        if ks or wants_new_car(t.get("text") or ""):
            return ks
    return []


def _need_facts(text: str, bare: str = "") -> dict:
    """What a turn says about the need: use, lo / hi budget in lakh, seats (5 / 7), fuel. `bare`: the pending question ("budget": a number
    alone is the budget; "seats": a 5 or 7 alone). A key with None = the customer has no preference: not asked again."""
    low0 = norm(text)
    low, raw = _digits(low0), _digits(text or "")
    out: dict = {}
    sm = NEED_SEATS_RE.search(low)
    if re.search(r"\b5\b.{0,14}\b(?:ya|or|aur|and)\b.{0,8}\b7\b.{0,30}\b(?:koi\s+bhi|dono|both|either|any|chaleg\w*)\b", low, _I):     # "5-seater ya 7-seater koi bhi chalegi"
        out["seats"], low, sm = None, NEED_SEATS_RE.sub(" ", low), None
    elif sm:
        n = int(sm.group(1) or sm.group(2))
        out["seats"] = 7 if n >= 6 else 5
        low = NEED_SEATS_RE.sub(" ", low)
    elif bare == "seats" and (m := re.match(r"^\W*(?:(?:ji|haan|wali|bas)\W+)*([5-8])(?:\W+(?:wali|wala|chahiye|hi|ji|hai|h|wale))*\W*$", raw, _I)):
        out["seats"] = 7 if int(m.group(1)) >= 6 else 5
    use = next((u for u, rx in _USE_MORE[:1] + RECO_USE_RES + _USE_MORE if rx.search(re.sub(r"\b[5-8]\s*-?\s*seat\w*", " ", low0))), "")
    if use or (sm and not re.search(r"seat|सीट", sm.group(0), _I)):
        out["use"] = use or "family"
    fuels = [k for k, rx, _ in FUEL_PICK if k != "electric" and (re.search(rx, low0, _I) or re.search(rx, text or "", _I))]
    if len(fuels) == 1:
        out["fuel"] = fuels[0]
    elif len(fuels) > 1 and bare == "fuel":
        out["fuel"] = None
    if not (EMI_RE.search(low) or DOWN_AMT_RE.search(low)):
        rm = NEED_RANGE_RE.search(low)
        if rm and (bare == "budget" or NEED_ONE_RE.search(low[rm.start():rm.end() + 8]) or BAND_ONLY_RE.match(raw)):
            a, b = sorted((float(rm.group(1)), float(rm.group(2))))
            if 4 <= a and b <= 300:
                out["lo"], out["hi"] = a, b
        else:
            om = NEED_ONE_RE.search(low) or (NEED_BARE_RE.match(raw) if bare == "budget" else None)
            if om and 1 <= float(om.group(1)) <= 300:
                out["lo"], out["hi"] = None, float(om.group(1))
    body = [b for b, rx in _BODIES if re.search(rx, low0, _I)]
    if len(body) == 1:
        out["body"] = body[0]
    key = {"budget": "hi"}.get(bare, bare)
    if bare and key not in out and NO_PREF_RE.search(low):
        out[key] = None
    return out


_NEED_ASKS = {
    "use": ("Gaadi aapke apne liye chahiye, ya family ke liye?", "Is the car for yourself, or for your family?"),
    "budget": ("Aapka budget lagbhag kitna hai?", "What's your rough budget?"),
    "seats": ("5-seater chahiye, ya 7-seater?", "Would you like a 5-seater or a 7-seater?"),
    "fuel": ("Petrol, CNG ya hybrid, kaunsi pasand karenge?", "Petrol, CNG or hybrid: which would you prefer?")}


def _need_next(need: dict, en: bool) -> Reply:
    """The next open question, in the owner's order (2026-12-16), else the models. No car is named before that."""
    for stage, key in (("use", "use"), ("budget", "hi"), ("seats", "seats"), ("fuel", "fuel")):
        if key not in need:
            need["stage"] = stage
            return Reply("need_" + stage, _pick(en, *_NEED_ASKS[stage]))
    need["stage"] = "done"
    return need_pick(need, en)


def need_pick(need: dict, en: bool) -> Reply:
    """At most two models that fit every answer, each with a listed price of a variant that fits; all from models.json / pricing.json."""
    d = data()
    by = d.by_key
    use, seats, fuel, lo, hi = (need.get(k) for k in ("use", "seats", "fuel", "lo", "hi"))
    cap, floor = int(round((hi or 100_000) * 100_000)), int(round((lo or 0) * 100_000))

    def prices(k: str) -> list[tuple[int, str]]:
        """(price, fuel as listed) of the variants with the wanted fuel: never the petrol starting price for a hybrid."""
        fuels = [f for f in by[k].get("fuel_types") or []]
        out = []
        for name, p in d.model_prices(k):
            f = next((x for x in ("cng", "hybrid", "diesel", "petrol", "electric") if re.search(rf"\b{x}\b", name, _I)), "")
            if not f:                            # the name does not say it: sure only when the model has one fuel, or its other fuels are named
                rest = [x for x in fuels if not any(re.search(rf"\b{x}\b", n, _I) for n, _ in d.model_prices(k))]
                f = fuels[0] if len(fuels) == 1 else rest[0] if len(rest) == 1 else ""
            if not fuel or f == fuel or (not f and set(fuels) == {"petrol", "hybrid"} and fuel == "hybrid"):
                out.append((p, f or ("hybrid" if set(fuels) == {"petrol", "hybrid"} else "")))
        return out

    def kind_ok(k: str, with_use: bool) -> bool:
        m = by[k]
        n, body, fuels = 0 if m["model_key"] in SEATS_UNSURE else m.get("seating_capacity") or 0, m.get("body_type"), m.get("fuel_types") or []
        if body == "Pickup" and use != "offroad" or seats == 7 and n < 7 or seats == 5 and n != 5 or fuel and fuel not in fuels or (use != "electric" and fuels == ["electric"]):
            return False
        if with_use and use == "luxury":
            return body in ("Luxury", "Sedan")
        if with_use and use == "offroad":
            return any("4x4" in v.lower() for v, _ in d.model_prices(k)) or "AWD" in (m.get("transmission_text") or "")
        return not (with_use and use == "electric") or "electric" in fuels

    what_hi = " ".join(x for x in (f"{seats}-seater" if seats else "", {"cng": "CNG"}.get(fuel, fuel) if fuel else "") if x)
    fits = [k for k in by if kind_ok(k, True) and need.get("body") in (None, by[k].get("body_type"))] or [k for k in by if kind_ok(k, True)] or [k for k in by if kind_ok(k, False)]
    ok = [k for k in fits if prices(k)]
    if not ok:
        need.pop("fuel", None)
        need["stage"] = "fuel"
        if fits:                                 # the model exists, no price for it in the data: say so, never guess
            nm = short_name(fits[0])
            return Reply("need_pick", _pick(en, f"{what_hi} mein {nm} hai, par uski price mujhe confirm karni padegi. Team se callback karwa doon?",
                                            f"In {what_hi} there is the {nm}, but I need to confirm its price. Shall I have the team call you?"), "/price-list", "Price List")
        return Reply("need_pick", _pick(en, f"{what_hi} gaadi hamari list mein nahi hai. Kisi aur fuel mein dekhein, petrol, CNG ya hybrid?",
                                        f"There's no {what_hi} model in our list. Shall we look at another fuel: petrol, CNG or hybrid?"), "/price-list", "Price List")
    inside = {k: min(x for x in prices(k) if floor <= x[0] <= cap) for k in ok if any(floor <= p <= cap for p, _ in prices(k))}
    in_band = bool(inside and floor)
    if not inside and floor:                     # nothing inside the band: what costs less fits too
        inside = {k: min(prices(k)) for k in ok if min(prices(k))[0] <= cap}
    if not inside:
        near = min(ok, key=lambda k: min(prices(k))[0])
        p = rupees(min(prices(near))[0], en)
        return Reply("need_pick", _pick(en, f"{money(cap)} ke budget mein {what_hi or 'aisi'} gaadi nahi hai; sabse kam mein {short_name(near)} hai, {p} ex-showroom Delhi se. Budget thoda badha sakte hain?",
                                        f"There's no {what_hi or 'such'} car within {money(cap)}; the closest is the {short_name(near)}, from {p} ex-showroom Delhi. Could you stretch the budget a little?"),
                     "/price-list", "Price List")
    order = lambda k: ((by[k].get("seating_capacity") or 0) < 7 if use == "family" and not seats else False, -inside[k][0] if hi else inside[k][0])   # noqa: E731
    top = sorted(inside, key=order)[:2]
    if need.get("decide") and not seats:             # she was asked to choose: the best roomy one and the best 5-seater side by side
        cost = lambda k: -inside[k][0] if hi else inside[k][0]   # noqa: E731
        seven = sorted((k for k in inside if k not in SEATS_UNSURE and (by[k].get("seating_capacity") or 0) >= 7), key=cost)[:1]
        five = sorted((k for k in inside if k not in SEATS_UNSURE and by[k].get("seating_capacity") == 5), key=cost)[:1]
        if seven and five:
            top = (five + seven) if use == "city" else (seven + five)

    def item(k: str) -> str:
        p, f = inside[k]
        kind = " ".join(x for x in ("" if k in SEATS_UNSURE else f"{by[k].get('seating_capacity')}-seater", {"cng": "CNG"}.get(f, f), by[k].get("body_type") or "") if x)
        if en:
            return f"the {short_name(k)}, a {kind} {'at' if in_band else 'from'} {rupees(p, True)}"
        return f"{short_name(k)}, {kind}, {rupees(p, False)}{'' if in_band else ' se'}"

    two = len(top) > 1
    if need.get("decide"):
        own = (f"{f'{lo:g} se ' if lo else ''}{money(cap)} ke budget mein meri salah:" if hi else "Meri salah:", f"Within {money(cap)}, " if hi else "")
        last = ("" if hi else " Budget bata dein to aur sahi bata dungi.", "" if hi else " Tell me your budget and I can narrow it down.")
        n = by[top[0]].get("seating_capacity")
        why = ("7 log aaram se baith sakte hain" if n == 7 else "roz chalane aur family, dono ke liye theek size hai", "it seats seven" if n == 7 else "it is the right size for daily and family use")
        if need.get("again") or not two:
            return Reply("need_pick", _pick(en, f"Meri salah {item(top[0])}, ex-showroom Delhi, kyunki {why[0]}. Iski test drive rakhwa doon?",
                                            f"I'd go for {item(top[0])}, ex-showroom Delhi, as {why[1]}. Shall I arrange a test drive?"), "/price-list", "Price List")
        return Reply("need_pick", _pick(en, f"{own[0]} {item(top[0])}; ya {item(top[1])}. Yeh ex-showroom Delhi price hai, on-road zyada hoga.{last[0] or ' Kaunsi dekhna chahenge?'}",
                                        f"{own[1]}I'd suggest {item(top[0])}, or {item(top[1])}. These are ex-showroom Delhi prices; on-road is higher.{last[1] or ' Which one would you like to see?'}"), "/price-list", "Price List")
    if en:
        line = f"{'Two cars fit' if two else 'One car fits'}: {' and '.join(item(k) for k in top)}, ex-showroom Delhi. " + ("Which one would you like to see?" if two else "Shall I tell you more about it?")
    else:
        line = f"Aapke liye {'do gaadiyan' if two else 'ek gaadi'} sahi {'hain' if two else 'hai'}: {'; aur '.join(item(k) for k in top)}, ex-showroom Delhi. " \
            + ("Kaunsi dekhna chahenge?" if two else "Iske baare mein aur bataun?")
    return Reply("need_pick", line, "/price-list", "Price List")


def _said_before(turns: list) -> dict:
    """What the customer already told her about the need, in any earlier turn (turns about a named car, a service, a loan do not count)."""
    out: dict = {}
    for t in turns:
        x = str(t.get("text") or "")
        low = norm(x)
        if t.get("role") == "user" and len(x.split()) <= 18 and not any(rx.search(low) for rx in (EMI_RE, INSURANCE_RE, _NEED_OTHER, COMPETITOR_RE, _OWN_GAADI_RE)) and not find_models(x) \
                and (not is_question(low) or wants_new_car(x)):
            out.update(_need_facts(x))
    return out


def need_turn(s, text: str, en: bool) -> Reply | None:
    """The turn as a step of "which car do I need": the wish itself, or the answer to the pending question. None = something else."""
    if find_models(text):
        return None
    need = getattr(s, "need", None) or {}
    if leaves_choice(text, bool(need)):                 # "aap hi best batao": she chooses, no more questions
        got = _need_facts(text)
        need = {**_said_before(getattr(s, "transcript", None) or []), **need, **got}
        need["new"] = bool(got)
        s.need, s.rt_car = _decide(need), None
        return need_pick(need, en)
    if wants_new_car(text):
        need = {**_said_before(getattr(s, "transcript", None) or []), **({k: v for k, v in need.items() if k != "stage"} if need.get("stage") != "done" else {}), **_need_facts(text), "age": 0}
        s.need, s.rt_car = need, None            # never the car talked about before
        st = state(s)
        st.pop("last_models", None)
        st.pop("last_model_text", None)
        return _need_next(need, en)
    if need:
        need["age"] = need.get("age", 0) + 1
        if need["age"] > 4:
            need = s.need = {}
    low = norm(text)
    if (len((text or "").split()) > 14 or superlative(text) or _NEED_OTHER.search(low) or INSURANCE_RE.search(low) or EMI_RE.search(low) or wants_lineup(text, [])
            or COMPETITOR_RE.search(low) or (PRICE_RE.search(low) and is_question(low) and not NEED_ONE_RE.search(_digits(low)))):
        return None
    asked, both = "", False
    for line in (_last_bot(s), (getattr(s, "rt_last", None) or ("", ""))[1]):     # what she said, else the answer she was given to say
        last = " ".join(re.split(r"(?<=[.!?।])\s+", (line or "").strip())[-2:])
        hit = [k for k, rx in NEED_ASKED_RES if rx.search(last)]
        if hit:
            asked, both = hit[0], "use" in hit and "budget" in hit
            break
    # the voice model may ask in its own words and order: its question on the screen counts before the stored step
    stage = asked or need.get("stage") or ""
    if not stage or (not need and stage in ("seats", "fuel")):
        return None
    got = _need_facts(text, "" if stage == "done" else stage)
    if is_question(low):
        if MILEAGE_RE.search(low):
            got.pop("use", None)                 # "mileage kitna hai" is a question, "achhi mileage wali" a need
        if len((text or "").split()) > 2:
            got.pop("fuel", None)                # "hybrid kya hota hai"
    if not got or set(got) == {"fuel"} and not need:
        return None
    if not need:                                 # asked after a line-up or a budget list: what was said before counts
        need.update(_said_before(getattr(s, "transcript", None) or []))
    need.update(got)
    need.update({"age": 0, "stage": stage})
    s.need = need
    if not need.get("use") and both:
        need["stage"] = "use"                    # right after the line-up ("budget aur family size"): the budget list, which asks for the use
        return None
    return _need_next(need, en)


# 2026-12-16 owner: "Aap sahi option batao is range mein" was no answer to the pending question for the code, fell out of the need talk
# to the old "Main sahi gaadi suggest karti hoon. Bataiye, ..." and the voice model spoke only its first half, again and again.
_GOOD = r"(?:sahi|sahee|best|better|ach+h?[aie]|badh?iya|suitable|perfect|theek|thik|top|right|good|सही|बेस्ट|अच्छ[ाीे]|बढ़िया)"
_TELL = r"(?:bata\w*|sugg?est\w*|recommend\w*|decide\w*|choose|chun\w*|select\w*|dikha\w*|bol\w*|tell|show|pick|de\s+d\w+|बता\w*|सजेस्ट|चुन\w*|दिखा\w*)"
RECO_ME_RE = re.compile(rf"\b(?:sugg?est\w*|recommend\w*)\b|सजेस्ट|\b(?:aap|you|aaphi)\s*(?:hi|khud|please)?\s*(?:{_GOOD}\s+)?(?:decide\w*|choose|chun\w*|select\w*|pick)\b|\baap\s+(?:hi|khud)\b.{{0,40}}{_TELL}|"
                        rf"{_GOOD}\W+(?:\w+\W+){{0,4}}?{_TELL}|{_TELL}\W+(?:\w+\W+){{0,3}}?{_GOOD}|\bjo\s+(?:bhi\s+)?{_GOOD}|\b(?:options?|ऑप्शन)\W+(?:\w+\W+){{0,2}}?{_TELL}|"
                        rf"\b(?:which|what)\b.{{0,30}}\b(?:best|suit\w*|should\s+i)\b|(?:baar|bar)\W+(?:baar|bar).{{0,30}}(?:mat|nahi)|\bkaun\s*si\b.{{0,20}}\b(?:lena|leni|lun|loon|lu|sahi|best)\b", _I)
_RECO_CAR_RE = re.compile(r"\b(?:car|cars|gaa?di\w*|options?|models?|budget|range|lakhs?|lac|suv|family|toyota)\b|गाड़ी|कार|ऑप्शन|बजट|लाख", _I)
_BUDGET_WORD_RE = re.compile(r"\b(?:budget|price\s+range|range|lakhs?|lac|itne|is\s+price)\b|बजट|लाख|रेंज", _I)


# after the two cars she named: "dono mein se best kaunsi hai", "which one is better"
_OF_BOTH_RE = re.compile(rf"\b(?:dono|do\s*no|in\s*m(?:e|ein|ai)n?)\b.{{0,15}}\b(?:se|best|better|{_GOOD}|kaun\w*|konsi)\b|\bwhich\s+(?:one|of)\b.{{0,20}}\b(?:best|better|good)\b|दोनों|इनमें", _I)


def leaves_choice(text: str, talk: bool = False) -> bool:
    """"Aap sahi option batao", "jo best ho woh batao", "you decide": the customer leaves the choice to her. `talk`: a need talk is open."""
    low = norm(text)
    if find_models(text) or len((text or "").split()) > 30 or any(rx.search(low) for rx in (_NEED_OTHER, INSURANCE_RE, EMI_RE, COMPETITOR_RE, SERVICE_RE)) \
            or MILEAGE_RE.search(re.sub(r"\brange\b", " ", low)):      # "price range" is no question about the mileage
        return False
    if talk and _OF_BOTH_RE.search(low):
        return True
    if not talk and _WHICH_RE.search(low) and not re.search(_TELL, low, _I):
        return False                                 # "family ke liye kaunsi gaadi sahi rahegi": the ordinary list answers it
    if talk and re.match(r"^\W*(?:(?:ji|haan|to|toh)\W+)*aap\s+(?:hi\s+)?(?:bata\w*|bolo|boliye)\W*$", low, _I):
        return True
    return bool(RECO_ME_RE.search(low) or RECO_ME_RE.search(text or "")) and bool(talk or _RECO_CAR_RE.search(low) or _RECO_CAR_RE.search(text or ""))


_WHICH_RE = re.compile(r"\b(?:kaun\w*|konsi|which|what)\b", _I)      # "... kaun si car sahi rahegi?": how the voice model rewrites a plain "10 se 15 lakh"


def _decide(need: dict) -> dict:
    """She chooses: nothing more is asked, what is not known stays open (None). Asked again without anything new -> one clear pick."""
    need["again"] = bool((need.get("decide") or not _need_open_stage(need)) and not need.get("new"))
    need.update({"decide": True, "age": 0, "stage": "done"})
    for k in ("use", "hi", "seats", "fuel"):
        need.setdefault(k, None)
    return need


def _need_open_stage(need: dict) -> str:
    return next((st for st, k in (("use", "use"), ("budget", "hi"), ("seats", "seats"), ("fuel", "fuel")) if k not in need), "")


def need_replay(turns: list) -> tuple[dict | None, bool]:
    """The need talk worked out from what was really said, whether or not the voice model called a tool (real call 2026-12-16: it asked its
    own questions and the state never started). -> (what is known of the need, or None when no such talk is open; is the last
    customer turn a step of it?). A turn with "tool": True is the model's rewriting of words whose transcript is not here yet."""
    need, step, last, her = None, False, "", False
    for i, t in enumerate(turns or []):
        x = str(t.get("text") or "")
        if t.get("role") != "user":
            last, her = (last + " " + x if her else x), True
            continue
        her = False
        if not x or x.startswith("[form]"):
            continue
        tool, low, step = bool(t.get("tool")), norm(x), False
        if wants_new_car(x):
            old = need if need and _need_open_stage(need) else {}
            need, step = {**_said_before(turns[:i]), **old, **_need_facts(x), "age": 0}, True
            if leaves_choice(x, True):
                _decide(need)
            continue
        if leaves_choice(x, need is not None) and not (tool and _WHICH_RE.search(low)) or (is_yes(x) and len(x.split()) <= 4 and re.search(r"best\s+main\s+bata|shall\s+i\s+pick\s+the\s+best", last, _I)):
            got, was = _need_facts(x), need if need is not None else _said_before(turns[:i])
            need = {**was, **got}
            need["new"], step = any(was.get(k) != v for k, v in got.items()), True
            _decide(need)
            continue
        if need is None:
            continue
        if find_models(x) or TD_RE.search(low) or SERVICE_RE.search(low) or INSURANCE_RE.search(low):
            need = None                          # a car is chosen, or the talk is about something else
            continue
        stage = next((k for k, rx in NEED_ASKED_RES if rx.search(" ".join(re.split(r"(?<=[.!?।])\s+", last.strip())[-2:]))), "") or _need_open_stage(need)
        got: dict = {}
        if not (_NEED_OTHER.search(low) or _CHEAPEST_RE.search(low) or _PRICIEST_RE.search(low) or EMI_RE.search(low) or COMPETITOR_RE.search(low) or wants_lineup(x, []) or len(x.split()) > 25 and not tool):
            got = _need_facts(x, stage)
            if is_question(low) and not tool:
                if MILEAGE_RE.search(low):
                    got.pop("use", None)
                if len(x.split()) > 2:
                    got.pop("fuel", None)        # "hybrid kya hota hai"
        if got or (stage and is_yes(x) and len(x.split()) <= 3):      # a bare "haan" answers none of them: asked again
            need.update(got)
            need["age"], step = 0, True
            need["new"] = bool(got)
            continue
        need["age"] += 1
        if need["age"] > 4:
            need = None
    return need, step


def budget_lineup(turns: list, en: bool) -> Reply | None:
    """"Is budget mein kaun-kaun si gaadi mil sakti hai?": the cars inside the budget they named, not all 13 models."""
    x = str((turns[-1] if turns else {}).get("text") or "")
    low = norm(x)
    if find_models(x) or not (wants_lineup(x, []) or re.search(r"\bkya\s+(?:kya\s+)?mil\w*", low)) or not _BUDGET_WORD_RE.search(low) or FUEL_RE.search(low) or EMI_RE.search(low):
        return None
    hi = {**_said_before(turns[:-1]), **_need_facts(x)}.get("hi")
    if not hi:
        return Reply("need_budget", _pick(en, *_NEED_ASKS["budget"]))
    d, cap = data(), int(round(hi * 100_000))
    fit = sorted((d.range_of(m["model_key"])[0], m["model_key"]) for m in d.models if d.range_of(m["model_key"])[0] <= cap)
    if not fit:
        return budget_answer(hi, en)
    names = [f"{short_name(k)} {rupees(p, en)}" + ("" if en else " se") for p, k in fit[-5:]]
    lst = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {'and' if en else 'aur'} {names[-1]}"
    return Reply("need_list", _pick(en, f"{money(cap)} tak ke budget mein {lst}, sab ex-showroom Delhi starting price; on-road isse zyada hoga. Inmein se best main batau?",
                                    f"Within {money(cap)} you can get the {lst}, all ex-showroom Delhi starting prices; on-road is higher. Shall I pick the best one for you?"), "/price-list", "Price List")


def need_said(s, words: str, heard: str, en: bool) -> Reply | None:
    """need_turn for the realtime call: `words` = the tool's question as the model wrote it, `heard` = the caption when it is there.
    The customer's own words count whenever the transcript has them; the model's only until then."""
    turns = list(getattr(s, "transcript", None) or [])
    flat = lambda x: re.sub(r"\W+", " ", str(x or "").lower()).strip()   # noqa: E731
    if heard:
        if not any(t.get("role") == "user" and flat(t.get("text")) == flat(heard) for t in turns[-2:]):
            turns.append({"role": "user", "text": heard})
        else:
            while turns and turns[-1].get("role") != "user":      # her answer to it may be there already (a late check)
                turns.pop()
    elif not turns or turns[-1].get("role") != "user":
        turns.append({"role": "user", "text": words, "tool": True})
    need, step = need_replay(turns)
    if (b := budget_lineup(turns, en)) is not None:
        return b
    if need is None or not step:
        return None
    s.need, s.rt_car = need, None
    st = state(s)
    st.pop("last_models", None)
    st.pop("last_model_text", None)
    return _need_next(need, en)


# one word and nothing else ("service" after a Hycross talk got the Hycross's facts): which part of the topic, in one short question
_BARE_FILL = (r"(?:ji|haan|ha|hello|mujhe|mujhko|muje|please|plz|ke|ka|ki|liye|chahiye|chaiye|hai|h|me|mein|related|for|ek|apni|meri|car|gaadi|gadi|toyota|"
              r"help|madad|के|का|की|लिए|चाहिए|है|में|मुझे|गाड़ी)")
_BARE_RES = [(k, re.compile(rf"^\W*(?:{_BARE_FILL}\W+)*(?:{rx})(?:\W+{_BARE_FILL})*\W*$", _I)) for k, rx in (
    ("service", r"servic(?:e|es|ing|eing)|sarvis|servis|सर्विस|सर्विसिंग"), ("insurance", r"insurance|insurence|bima|beema|इंश्योरेंस|इन्श्योरेंस|बीमा"),
    ("finance", r"finance|financing|loan|car\s+loan|लोन|फाइनेंस"), ("test_drive", r"test\s*-?\s*drive|टेस्ट\s*ड्राइव"))]
SERVICE_BOOK_ONLY_RE = re.compile(r"^\W*(?:(?:mujhe|mujhko|hamko|humko|car|gaadi|gadi|ki|ji|haan|apni|meri)\W+)*servic(?:e|ing|eing)\s+(?:book\s+)?"
                                  r"(?:kar\w*|krwa\w*|krni|krna)(?:\s+(?:hai|h|thi|tha|do|dijiye|chahta|chahti|hoon|hu))*\W*$", _I)


def bare_topic(text: str, en: bool, car: str = "") -> Reply | None:
    """`car`: the model key talked about until now (asked about, never assumed)."""
    t = (text or "").strip()
    k = next((k for k, rx in _BARE_RES if rx.match(t)), "") or ("service" if SERVICE_BOOK_ONLY_RE.match(t) else "")
    nm = short_name(car) if car else ""
    if k == "service":
        return Reply("service_ask", _pick(en, "Periodic service karwani hai, ya gaadi mein koi problem hai?", "Is it a periodic service, or is there a problem with the car?"),
                     "/service", "Toyota Car Services")
    if k == "insurance" and len(t.split()) <= 3:
        return Reply("insurance_ask", _pick(en, "Aapko insurance renewal karwana hai, nayi policy chahiye, ya claim karna hai?",
                                            "Do you need an insurance renewal, a new policy, or a claim?"), "/insurance", "Insurance")
    if k == "finance" and nm:
        return Reply("finance_ask", _pick(en, f"{nm} ki EMI jaanni hai, ya kisi aur model ki?", f"Would you like the EMI for the {nm}, or for another model?"),
                     "/finance", "Finance")
    if k == "test_drive":
        return Reply("td_ask", _pick(en, f"{nm} ki test drive leni hai, ya kisi aur model ki?" if nm else "Kaunse model ki test drive leni hai?",
                                     f"A test drive of the {nm}, or of another model?" if nm else "Which model would you like to test drive?"),
                     "/book-test-drive", "Book Test Drive")
    return None


def topic_followup(text: str, en: bool, kind: str, car: str = "") -> Reply | None:
    """The short answer to bare_topic's question (`kind` = that reply's kind): "periodic", "problem hai", "renewal", "haan"."""
    low = norm(text)
    if find_models(text) or len((text or "").split()) > 5:
        return None
    if kind in ("service_ask", "services_list") and re.search(r"\b(?:periodic|regular|normal|scheduled?|routine|general)\b|पीरियोडिक|रेगुलर", low, _I):
        return Reply("service_centre", _pick(en, "Kaunse service centre mein laayenge: Moti Nagar, Azadpur, Okhla ya Narela?",
                                             "Which service centre suits you: Moti Nagar, Azadpur, Okhla or Narela?"), "/service/scheduled", "Periodic Service")
    if kind == "service_ask" and re.search(r"^\W*(?:(?:koi|gaadi|mein|me|haan|ji|ek|thodi)\s+)*(?:problem|dikkat|repair|issue|kharab\w*)\b|^\W*(?:प्रॉब्लम|दिक्कत)", low.strip(), _I):
        return Reply("service_problem_ask", _pick(en, "Gaadi mein kya problem aa rahi hai?", "What problem are you having with the car?"), "/service", "Toyota Car Services")
    if kind == "insurance_ask" and insurance_type(text) and not is_question(low):
        return insurance_answer(text + " insurance", en)
    if car and is_yes(text) and not is_no(text):
        if kind == "finance_ask":
            return emi_answer("", [car], en)
        if kind == "td_ask":
            return Reply("td_name", _pick(en, f"{short_name(car)} ki test drive ke liye aapka naam bata dijiye?", f"For the {short_name(car)} test drive, may I have your name?"))
    return None


def own_words(text: str) -> bool:
    """A turn that names no car and is not about one: the voice model's question must not add the earlier car to it."""
    return bool(text and not find_models(text) and (wants_new_car(text) or wants_lineup(text, []) or bare_topic(text, False, "glanza") or CIBIL_RE.search(norm(text))))


# "Kaunse model ki EMI calculate karun?" -> "glanza": Glanza's EMI, not the introduction of the car
_ASKED_TOPICS = [(re.compile(rx, _I), phrase) for rx, phrase in (
    (r"\be\.?m\.?i\b|\bloan\b|\bfinance\b|\bkist\w*|ईएमआई|लोन", "ki EMI"), (r"\bon[-\s]?road\b|ऑन\s*रोड", "ki on road price"),
    (r"(?<!road )(?<!road-)\b(?:price|prices|keemat|kimat|daam|cost)\b|कीमत|प्राइस|दाम", "ki price"), (r"\b(?:mileage|milage|average)\b|माइलेज|एवरेज", "ka mileage"),
    (r"\bsafety\b|सेफ्टी", "ke safety features"), (r"(?<!safety )\bfeatures?\b|फीचर", "ke features"), (r"\bvariants?\b|वेरिएंट", "ke variants"),
    (r"\bcolou?rs?\b|\brang\b|कलर", "ke colours"), (r"\b(?:offers?|discount)\b|ऑफर", "par offer"), (r"\btest\s*-?\s*drive\b|टेस्ट\s*ड्राइव", "ki test drive"))]
_MODEL_ASK_RE = re.compile(r"\b(?:kaun\w*|kon\w*|kis|kiske|kiski|kiska|which|what)\s*(?:s[aei]\s+)?(?:toyota\s+)?(?:model|car|gaa?di)(?:'?s)?\b|"
                           r"\b(?:kisi\s+aur|another)\s+(?:model|car|gaa?di)\b|\b(?:model|car|gaa?di)\s+(?:ka\s+naam\s+|bhi\s+)?(?:bata\w*|bol\w*)|(?:किस|कौन\s*[सन]\S*|कौनसे|कौनसी)\s+(?:मॉडल|गाड़ी|कार)|मॉडल\s+बता", _I)
_CAR_FILL_RE = re.compile(r"\b(?:ji|haan|ha|toyota|car|gaa?di|model|wali|wala|ka|ki|ke|hai|h|the|please|liye|for|hi|bhi|urban|cruiser|innova|batao|bataiye|bta\w*|agar|aur|and|or|"
                          r"to|toh|le|lu|lun|lein|what|about|if|i|take|phir|fir)\b|[^\wऀ-ॿ\s]|(?<![ऀ-ॿ])(?:के|का|की|है|जी|हाँ|हां|बताओ|लिए|वाली|अगर|और|तो)(?![ऀ-ॿ])", _I)
_CAR_MORE_RE = re.compile(r"^\W*(?:agar|aur|and|what\s+about|if|और|अगर)(?![\wऀ-ॿ])|\b(?:ka|ki|ke|le\s+toh?|lu\s+toh?)\W*$|(?:का|की|के)\W*$", _I)
_KIND_PHRASE = {"emi": "ki EMI", "loan": "ki EMI", "price": "ki price", "price_onroad": "ki on road price", "price_list": "ki price", "emi_ask": "ki EMI", "colours": "ke colours",
                "variants": "ke variants", "offers": "par offer"}


def _one_topic(text: str) -> str:
    hit = [p for rx, p in _ASKED_TOPICS if rx.search(text or "")]
    return hit[0] if len(hit) == 1 else ""


_TOPIC_CAR = (("insurance", "insurance", "insurance"), ("bodyshop", "bodyshop ke kaam", "body work"), ("service", "service", "service"))


def car_for_topic(text: str, kind: str, en: bool) -> Reply | None:
    """"Insurance renew karwana hai" ... "Glanza hai": the car of that request, not one they want to buy (real call 2026-12-16: "Test drive
    book karun?"). `kind`: what she answered last."""
    top = next((t for t in _TOPIC_CAR if (kind or "").startswith(t[0])), None)
    ks = find_models(text)
    if not top or len(ks) != 1 or len((text or "").split()) > 6 or is_question(norm(text)):
        return None
    rest = text.lower()
    for alias, key in data().aliases:
        if key in ks:
            rest = _alias_re(alias).sub(" ", rest)
    if re.sub(r"\b(?:meri|mere|paas|hai|h|he|car|gaa?di|toyota|it'?s|its|a|an|my|i|have|ji|haan|yes|model|ka|ki|ke|liye|for|the|innova|20[012]\d|19\d\d|है|मेरी|गाड़ी|कार)\b|\W", " ", rest, flags=_I).strip():
        return None
    nm = short_name(ks[0])
    return Reply(kind, _pick(en, f"Theek hai, {nm} note kar li. {top[1].capitalize()} ke liye aapka naam bata dijiye?", f"Noted, {nm}. For the {top[2]}, may I have your name?"))


def bare_car_question(text: str, last: str, prev_user: str = "", last_kind: str = "") -> str:
    """"glanza" -> "glanza ki EMI" when that is what she had just asked the model for; "" = the car's name stands for itself."""
    t = (text or "").strip()
    ks = find_models(t)
    if not ks or len(t.split()) > 6 or len(ks) > 1 and set(ks) != {"hycross", "crysta"}:
        return ""
    rest = t.lower()
    for alias, key in data().aliases:
        if key in ks:
            rest = _alias_re(alias).sub(" ", rest)
    rest = _CAR_FILL_RE.sub(" ", rest)
    if rest.strip() and not find_variant(t, ks[0]) and find_models(rest) != ks:      # (a spelling only find_models knows: "fortunar")
        return ""
    sents = [x for x in re.split(r"(?<=[.!?।])\s+", (last or "").strip()) if x]
    topic = ""
    if sents and _MODEL_ASK_RE.search(sents[-1]):
        topic = _one_topic(sents[-1]) or _one_topic(prev_user)
    if not topic and _CAR_MORE_RE.search(t):
        topic = _KIND_PHRASE.get(last_kind or "", "")         # "Agar glanza le to" right after the Hyryder's EMI
    if not topic:
        return ""
    return re.sub(r"\s+(?:ka|ki|ke|hai|le\s+toh?|का|की|के|है)$", "", t.strip(" ?.!,।")) + " " + topic


# "Mera cibil h 750 to" / "SBI h to" got the same EMI again (real call). The website says only: 20+ banks, the rate depends on the CIBIL
# score, the bank decides. No minimum score is listed, and nothing about SBI.
CIBIL_RE = re.compile(r"\b(?:c[iy]bb?il+|sibb?il|civil\s+score|credit\s+(?:score|history))\b|सिबिल|क्रेडिट\s*स्कोर", _I)
BANK_RE = re.compile(r"\b(sbi|state\s+bank|hdfc|icici|axis|kotak|pnb|bob|ubi|canara|idfc|indusind|bank)\b|एसबीआई|बैंक", _I)
LOAN_OK_RE = re.compile(r"\b(?:loan|finance)\b.{0,12}\b(?:ho|mil|hoj|mi)\s*(?:ja\w*|sak\w*|paa?y\w*)|\b(?:loan|finance)\s+(?:hog[ai]|milega|milegi|approve\w*)", _I)
LOAN_HOW_RE = re.compile(r"\b(?:loan|finance)\b.{0,10}\b(?:kaise|process|procedure)\b|\bhow\b.{0,25}\b(?:loan|finance)\b", _I)
EMI_AMOUNT_RE = re.compile(r"\b(?:emi|kisht?|instal+ment)\b.{0,15}\b(?:kitn\w*|kya|banegi|hogi|calculate|batao|how\s+much)\b|\bkitn\w*\s+(?:ki\s+)?(?:emi|kisht?)\b|\bemi\W*$", _I)
LOAN_TALK_RE = re.compile(r"\b(?:emi|loan|finance|cibil|interest|down\s*-?\s*payment)\b|ईएमआई|लोन", _I)


def loan_followup(text: str, en: bool, after_loan: bool = False) -> Reply | None:
    """CIBIL, bank and "ho jayega?" questions. `after_loan`: the talk is on an EMI / a loan, so a bank's bare name is about it."""
    low = norm(text)
    named = bool(find_models(text))
    rate = loan_rate()
    ask_hi, ask_en = "Finance team se call karwa doon?", "Shall I have the finance team call you?"
    if INSURANCE_RE.search(low):
        return None
    if CIBIL_RE.search(low) and not EMI_AMOUNT_RE.search(low.strip()):
        n = re.search(r"(?<!\d)([3-9]\d\d)(?!\d)", low)
        if n:
            return Reply("loan", _pick(en, f"CIBIL {n.group(1)} par loan aur exact rate bank hi tay karta hai; website par rate {rate:g}% se shuru hota hai. {ask_hi}",
                                       f"With a CIBIL score of {n.group(1)}, the bank decides the loan and the exact rate; rates on our website start at {rate:g}%. {ask_en}"),
                         "/finance", "Finance")
        return Reply("loan", _pick(en, f"Website par minimum CIBIL score nahi likha hai; loan aur rate bank aapka score dekh kar tay karta hai. {ask_hi}",
                                   f"Our website lists no minimum CIBIL score; the bank decides the loan and the rate from your score. {ask_en}"), "/finance", "Finance")
    if EMI_AMOUNT_RE.search(low.strip()):
        return None
    bm = BANK_RE.search(low)
    if bm and (after_loan or re.search(r"\b(?:loan|finance)\b", low)) and len(low.split()) <= 14 and not named:
        b = re.sub(r"\s+", " ", (bm.group(1) or "").lower())
        nm = "" if b == "bank" else {"state bank": "SBI", "axis": "Axis", "kotak": "Kotak", "canara": "Canara", "indusind": "IndusInd", "": "SBI" if "एसबीआई" in low else ""}.get(b, b.upper())
        return Reply("loan", _pick(en, f"Hum 20 se zyada banks ke saath car loan karwate hain; {nm + ' se loan aur uska rate' if nm else 'aapke bank ka rate'} finance team confirm karegi. Unse call karwa doon?",
                                   f"We work with 20+ banks for car loans; the finance team will confirm {'a loan from ' + nm + ' and its rate' if nm else 'the rate at your bank'}. {ask_en}"),
                     "/finance", "Finance")
    if LOAN_OK_RE.search(low) and not named and not re.search(r"\bkitn\w*\b", low):
        return Reply("loan", _pick(en, f"Haan, 20 se zyada banks ke saath car loan hota hai, rate {rate:g}% se shuru; approval bank aapka CIBIL score dekh kar deta hai. {ask_hi}",
                                   f"Yes, we arrange car loans with 20+ banks, from {rate:g}%; the bank approves it based on your CIBIL score. {ask_en}"), "/finance", "Finance")
    if LOAN_HOW_RE.search(low) and not named:
        return emi_answer("", [], en)            # how it works (banks, rate, down payment, tenure), not one car's EMI
    return None



_HAZAAR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hazaa?r|hajaa?r|thousand|k)\b|(\d+(?:\.\d+)?)\s*(?:हज़ार|हजार)", _I)
_MONTHS_RE = re.compile(r"\b(12|24|36|48|60|72|84)\s*(?:months?|mahin\w*|महीने)", _I)


def same_terms(prev: str) -> str:
    """The down payment and the years already given for one car, for "Agar glanza le to"."""
    ms = [rx.search(prev or "") for rx in (DOWN_AMT_RE, DOWN_PCT_RE, ZERO_DOWN_RE, YEARS_RE)]
    return "".join(" " + m.group(0).strip() for m in ms if m)


def emi_more(prev: str, text: str, car: str, en: bool, asked: bool) -> tuple[Reply, str] | None:
    """The answer to "down payment kitna, kitne saal?" (`asked`: "2 lakh, 5 saal", "20%", "pata nahi") or a change after an EMI
    ("7 saal ki", "3 lakh down payment") -> (the EMI with it, what is known of the loan so far). None = about something else."""
    low = _digits(norm(text))
    if not car or find_models(text) or len(low.split()) > 12 or WARRANTY_RE.search(low) or CAR_WORD_RE.search(low) and not LOAN_TALK_RE.search(low):
        return None
    low = _MONTHS_RE.sub(lambda m: f"{int(m.group(1)) // 12} saal", low)
    if asked:
        low = _HAZAAR_RE.sub(lambda m: f"{float(m.group(1) or m.group(2)) / 100:g} lakh", low)
    y, pc = YEARS_RE.search(low), DOWN_PCT_RE.search(low) or asked and re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent|परसेंट|प्रतिशत)", low)
    amt = DOWN_AMT_RE.search(low) or asked and BUDGET_RE.search(low)
    zero = ZERO_DOWN_RE.search(low) or asked and re.search(r"^\W*(?:zero\b|0(?![\d.]))|\b(?:kuch|down)\s+nahi\s+(?:de|kar)", low)
    down = "zero down payment" if zero else f"{next(g for g in amt.groups() if g and g[0].isdigit())} lakh down payment" if amt else f"{pc.group(1)}% down payment" if pc else ""
    if not y and not down:
        if not asked:
            return None
        n = re.match(r"^\W*([1-7])\W*$", low)
        if n:
            low, y = f"{n.group(1)} saal", YEARS_RE.search(f"{n.group(1)} saal")
        elif not (NO_PREF_RE.search(low) or is_yes(text) or is_no(text)):
            return None
    prev = prev or ""
    if down:
        for rx in (DOWN_AMT_RE, DOWN_PCT_RE, ZERO_DOWN_RE):
            prev = rx.sub(" ", prev)
    if y:
        prev = YEARS_RE.sub(" ", prev)
    known = re.sub(r"\s+", " ", f"{prev} {down} {y.group(0) if y else ''}").strip()
    return emi_answer(known, [car], en, ask=False), known


def unsure_fact(text: str, models: list[str], en: bool) -> Reply | None:
    """Seats and airbags our own sources contradict each other on (KB audit 2026-12-16): confirmed by the team, none of the figures said."""
    low = _digits(norm(text))
    if not models or PRICE_STRONG_RE.search(low):
        return None
    ask_hi, ask_en = "Team se callback karwa doon?", "Shall I have our team call you back?"
    if re.search(r"\bair\s*bags?\b|एयरबैग", low, _I) and models[0] in AIRBAGS_UNSURE:
        nm = short_name(models[0])
        return Reply("confirm_ask", _pick(en, f"{nm} mein kitne airbags hain, yeh mujhe confirm karna padega. {ask_hi}", f"I'll need to confirm the number of airbags in the {nm}. {ask_en}"))
    if not re.search(r"\bkitn\w*\s+(?:seat|log)|seats?\s+(?:hai\s+)?kitn|\bseating\b|\b[5-8]\s*-?\s*(?:seat|log)|how\s+many\s+(?:seat|people)|कितनी\s+सीट|सीटर", low, _I):
        return None
    if models[0] in SEATS_UNSURE:
        nm = short_name(models[0])
        return Reply("confirm_ask", _pick(en, f"{nm} ki seating mujhe confirm karni padegi. {ask_hi}", f"I'll need to confirm the {nm}'s seating. {ask_en}"))
    if set(models) <= EIGHT_UNSURE:
        nm = _names_list([short_name(k) for k in models], en)
        return Reply("confirm_ask", _pick(en, f"{nm} hamari list mein 7-seater hai; 8-seater option mujhe confirm karna padega. {ask_hi}",
                                          f"Our list has the {nm} as a 7-seater; I'll need to confirm an 8-seat option. {ask_en}"))
    return None


# --------------------------------------------------------------------------------------------- the flows
def state(s) -> dict:
    st = getattr(s, "tg", None)
    if st is None:
        st = {"flow": None, "step": None}
        s.tg = st
    return st


def _last_bot(s) -> str:
    # a Devanagari call keeps the fixed answer's Roman original as "roman" (app.py): the rules read that
    return next((t.get("roman") or t.get("text", "") for t in reversed(getattr(s, "transcript", []) or []) if t.get("role") == "assistant"), "")


def _prev_user(s) -> str:
    """The customer's turn before the last bot line (the one the bot's offer answered)."""
    seen_bot = False
    for t in reversed(getattr(s, "transcript", []) or []):
        if t.get("role") == "assistant":
            seen_bot = True
        elif seen_bot and t.get("role") == "user":
            return t.get("text", "") or ""
    return ""


def _showroom(text: str) -> str:
    hit = find_area(text)
    if not hit:
        return ""
    area, exact = hit
    if not exact:
        area = NEAR[area][0]
    dl = _dealer(area, "sales")
    return dl["area"].replace(" Industrial Estate", "").replace(" District Centre", "") if dl else ""


def _service_centre(text: str) -> str:
    """The service centre a place names ("Moti Nagar", "Okhla"), or "" (a showroom-only area has no workshop)."""
    hit = find_area(text)
    if not hit:
        return ""
    area, exact = hit
    if not exact:
        area = NEAR[area][1]
    dl = _dealer(area, "service")
    if not dl or dl["category"] not in ("Service", "Bodyshop"):
        return ""
    return dl["area"].replace(" Industrial Estate", "").replace(" District Centre", "")


def _service_intro(st: dict, en: bool) -> str:
    """The opening of a service booking that names what was asked for and where (2026-12-09: "bumper mein dent hai"
    got a bare "service book kar deti hoon")."""
    svc = st.get("service")
    where_hi = f" {st['showroom']} service centre par" if st.get("showroom") else ""
    where_en = f" at the {st['showroom']} service centre" if st.get("showroom") else ""
    when_hi = f", {st['when']}" if st.get("when") else ""
    when_en = f", {st['when']}" if st.get("when") else ""
    car_hi = f"{short_name(st['model'])} ki " if st.get("model") else ""
    car_en = f" for the {short_name(st['model'])}" if st.get("model") else ""
    if svc and _SERVICE_KEY_BY_NAME.get(svc[0]) == "body_paint":
        return _pick(en, "Denting-painting ka kaam hamare Moti Nagar body shop mein hota hai, cash ya insurance claim dono se, aur exact estimate gaadi dekh kar milta hai. ",
                     "Denting and painting is done at our Moti Nagar body shop, paid directly or through an insurance claim, and the exact estimate comes after inspecting the car. ")
    # no "Ji zaroor" opener (service QA 2026-12-09): straight to what is being booked
    if svc:
        n_hi, n_en = (re.sub(r"\s*\([^)]*\)", "", x) for x in svc[:2])
        return _pick(en, f"{car_hi}{n_hi} ki booking request bana rahi hoon{where_hi}{when_hi}. ",
                     f"Booking {n_en}{car_en}{where_en}{when_en}. ")
    if where_hi or when_hi or car_hi:
        return _pick(en, f"{car_hi}service ki booking request bana rahi hoon{where_hi}{when_hi}. ",
                     f"Booking a service{car_en}{where_en}{when_en}. ")
    return ""


_DEVA_WHEN = {"आज": "aaj", "कल": "kal", "परसों": "parso", "परसो": "parso", "सुबह": "subah", "शाम": "shaam", "दोपहर": "dopahar",
              "रात": "raat", "बजे": "baje", "रविवार": "sunday", "सोमवार": "monday", "मंगलवार": "tuesday", "बुधवार": "wednesday",
              "गुरुवार": "thursday", "शुक्रवार": "friday", "शनिवार": "saturday", "संडे": "sunday", "सैटरडे": "saturday"}
_DEVA_NUM = {"एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "सात": "7", "आठ": "8",
             "नौ": "9", "दस": "10", "ग्यारह": "11", "बारह": "12"}


def when_of(text: str) -> str:
    """The day / time a turn names, Roman ("kal subah 10 baje"), Devanagari ("परसों सुबह दस बजे") or English; "" if none.
    (Service QA 2026-12-09: "कल सुबह 10 बजे" was not read as a time and the phone question was repeated.)"""
    from crm.service_request import WHEN_RE as _WR  # noqa: PLC0415
    t = text or ""
    t = re.sub(r"(\S+)\s*बजे", lambda m: _DEVA_NUM.get(m.group(1), m.group(1)) + " baje", t)
    for k, v in _DEVA_WHEN.items():
        # whole Devanagari words only: "कल" inside "निकलते" is not "kal" (2026-12-09 live check filed a noise
        # complaint's booking for "kal")
        t = re.sub(r"(?<![ऀ-ॿ])" + re.escape(k) + r"(?![ऀ-ॿ])", f" {v} ", t)
    t = re.sub(r"\bparso+n?\b", "parso", t, flags=_I)
    found = [m.group(1) for m in _WR.finditer(t)]
    found = [f for f in found if not re.fullmatch(r"(?:abhi|aaj)", f.strip(), _I)]
    return re.sub(r"\s+", " ", max(found, key=len)).lower().strip() if found else ""


NAME_PHRASE_RE = re.compile(r"\b(?:mera\s+naam|my\s+name\s+is|name\s+is|naam|name)\s*(?:hai|is|:|-)?\s*([A-Za-z]{2,20}(?:\s+[A-Za-z]{2,20})?)"
                            r"|नाम\s*(?:है\s*)?([ऀ-ॿ]{2,20})", _I)
_NOT_NAME = re.compile(r"^(?:kya|hai|bata\w*|batao|nahi|haan|ji|sir|madam|mera|meri|aapka|your|is|the|kal|aaj|parso|subah|shaam|"
                       r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|evening|showroom|service|number)$", _I)
PICKUP_RE_T = re.compile(r"\b(pick\s*-?\s*up|pickup|pick\s*(?:&|and|n)\s*drop|ghar\s+se\s+(?:le|utha)\w*|utha\s+(?:le|lo)\w*)\b|पिकअप", _I)
SELF_DROP_RE = re.compile(r"\b(khud\s+(?:la|le|aa)\w*|main\s+(?:la|le)\s+(?:aaunga|aaungi|aata|aati|aaun)|drop\s+kar\s+(?:dunga|dungi|denge)|"
                          r"walk\s*-?\s*in|i'?ll\s+(?:bring|drop))\b|खुद\s*ला", _I)


def _name_ok(n: str, text: str) -> bool:
    w = (n or "").split()
    return bool(w) and not any(_NOT_NAME.match(x) for x in w) and not find_area(n) and not find_models(n) and not when_of(n)


def _capture(st: dict, text: str, low: str, models: list[str], last: str, step: str | None, asks: bool) -> list[str]:
    """Every booking detail this turn gives, in any order, at any step (QA 2026-12-09: the model, registration, centre,
    day and name given "early" were dropped and the same question was asked 3-5 times). Returns what was taken."""
    flow, got = st["flow"], []
    slots = turn_slots(text, last_asked=last, known_name=st.get("name", ""))
    ph = slots.get("phone")
    if ph:
        if st.get("phone") and st["phone"] != ph:
            st["_phone_fixed"] = True        # "nahi number galat bola, 98765..." -> "number theek kar diya"
        st["phone"] = ph; got.append("phone")
    # name: an explicit "naam Pooja" / "my name is Anil" anywhere; a bare word only at the name step, never a place,
    # a car, a day ("Dwarka, Saturday ko" was read back as name = Dwarka)
    nm = ""
    m = NAME_PHRASE_RE.search(text or "")
    if m and not re.search(r"naam\s+(?:kya|bata)", low, _I):
        nm = (m.group(1) or m.group(2) or "").strip()
        nm = " ".join(x for x in nm.split() if not _NOT_NAME.match(x))
    elif step in ("name", "fix") and slots.get("name"):
        nm = slots["name"]
    if nm and _name_ok(nm, text) and not (flow == "brochure"):
        st["name"] = " ".join(x.title() if x.isascii() else x for x in nm.split()); got.append("name")
    w = when_of(text)
    if w and not BUDGET_RE.search(low) and flow != "brochure" and not (asks and TIME_RE.search(low) and not BOOK_RE.search(low)):
        st["when"] = w; got.append("when")
    if models:
        if flow in ("test_drive", "new_car") and (step in ("model", "fix", "confirm") or not st.get("model") or not asks):
            st["model"] = models[0]; got.append("model")
        elif flow == "brochure" and (step in ("model", "confirm") or not st.get("model")):
            st["model"] = models[0]; got.append("model")
        elif flow in ("service", "insurance") and (not st.get("model") or step in ("model", "fix", "confirm")
                                                   or re.search(r"\b(nahi|galat|wrong)\b|नहीं", low, _I)):
            st["model"] = models[0]; got.append("model")
    place_q = asks and (LOC_RE.search(low) or re.search(r"\b(hai|hain)\s*\??\s*$", low))   # "Gurgaon mein koi centre hai?"
    if flow in ("test_drive", "new_car") and _showroom(text) and not place_q:
        st["showroom"] = _showroom(text); got.append("showroom")
    if flow == "service" and _service_centre(text) and not place_q:
        st["showroom"] = _service_centre(text); got.append("showroom")
    if flow in ("service", "insurance"):
        m_reg = REG_RE.search(text or "")
        if m_reg:
            st["reg"] = re.sub(r"[\s-]", "", m_reg.group(1)).upper(); got.append("reg")
        elif step == "reg" and (re.search(r"\b(baad\s+mein|later|yaad\s+nahi|pata\s+nahi|nahi\s+pata|nahi\s+hai|skip|don'?t\s+know|"
                                          r"not\s+sure|connect\w*)\b", low, _I) or is_yes(text) or is_no(text)):
            st["reg"] = "-"; got.append("reg")     # i29: "haan" to the registration question looped
    if flow == "insurance" and (step in ("itype", "fix") or not st.get("itype")):
        t = insurance_type(text)
        if t:
            st["itype"] = t; got.append("itype")
    if flow == "service":
        if step in ("service", "fix") or not st.get("service"):
            t = service_type(text)
            if not t and SERVICE_TYPE_ALT.search(low) and re.search(r"\bdue\b|ड्यू", low, _I):
                t = (SERVICE_CATALOG["scheduled"][0], SERVICE_CATALOG["scheduled"][1])   # "service due hai": the periodic one
            if not t and step == "service" and is_yes(text) and len(low.split()) <= 4:
                t = (SERVICE_CATALOG["scheduled"][0], SERVICE_CATALOG["scheduled"][1])
            if t:
                st["service"] = t; got.append("service")
        if PICKUP_RE_T.search(low):
            st["pickup"] = "no" if re.search(r"\b(nahi|no|not)\b|नहीं", low, _I) else "yes"; got.append("pickup")
        elif SELF_DROP_RE.search(low):
            st["pickup"] = "no"; got.append("pickup")
    if step == "name" and not st.get("name") and not got and not asks:
        words = re.findall(r"[A-Za-zऀ-ॿ]+", text)
        cand = " ".join(w.title() if w.isascii() else w for w in words)
        if 1 <= len(words) <= 3 and not re.search(r"\d", text) and not is_yes(text) and not is_no(text) and _name_ok(cand, text):
            st["name"] = cand; got.append("name")
    if step == "when" and not got and not asks and len(low.split()) <= 8 and not is_no(text) and not is_yes(text):
        st["when"] = text.strip().rstrip(".?!"); got.append("when")
    return got


# "booking kar do" inside a booking (owner 2026-12-16): no day asked and no read-back; only what the form needs is still asked
SUBMIT_RE = re.compile(r"\b(?:book(?:ing)?|submit|request|form|send)\s*(?:hi\s+|ab\s+|ko\s+)?(?:kar|kardo|karo|karwa|bhej|bhar|laga)\w*|\b(?:bhej\s+d\w+|submit|confirm\s+kar\w*|book\s+it|go\s+ahead)\b|"
                       r"(?:बुक|बुकिंग|सबमिट|कन्फर्म)\s*(?:कर|कीजिए)|भेज\s*(?:दो|दीजिए)", _I)
_NEEDS = {"test_drive": ("model", "phone", "name", "showroom"), "new_car": ("model", "phone", "name", "showroom"),
          "service": ("service", "phone", "name", "showroom"), "insurance": ("itype", "phone", "name")}


def _next_step(st: dict) -> str:
    if st.get("quick") and st["flow"] in _NEEDS:
        return next((k for k in _NEEDS[st["flow"]] if not st.get(k)), "confirm")
    if st["flow"] == "new_car":
        return next((k for k in _NEEDS["new_car"] if not st.get(k)), "confirm")
    if st["flow"] == "test_drive":
        for k in ("model", "phone", "name", "when"):
            if not st.get(k):
                return k
    elif st["flow"] == "brochure":
        for k in ("model", "phone"):
            if not st.get(k):
                return k
    elif st["flow"] == "callback":
        for k in ("phone", "name"):
            if not st.get(k):
                return k
    elif st["flow"] == "insurance":
        for k in ("itype", "reg", "phone", "name"):
            if k == "reg" and st.get("itype") == "new":
                continue
            if not st.get(k):
                return k
    else:
        # service (QA 2026-12-09): the car, the centre and the day matter to the advisor; each asked once, only if missing
        for k in ("service", "model", "showroom", "when", "phone", "name"):
            if not st.get(k):
                return k
    return "confirm"


def _question(st: dict, step: str, en: bool) -> str:
    if st.get("flow") == "brochure" and step == "model":
        return _pick(en, "Kaunse model ka brochure chahiye?", "Which model's brochure would you like?")
    if st.get("flow") == "brochure" and step == "phone":
        return _pick(en, "Aapka WhatsApp number bata dijiye?", "What's your WhatsApp number?")
    if step == "model" and st.get("flow") in ("service", "insurance", "callback"):
        return _pick(en, "Aapki gaadi kaunsi hai?", "Which car do you have?")
    if step == "model" and st.get("flow") == "new_car":
        return _pick(en, "Aap kaun sa model lena chahte hain?", "Which model would you like?")
    if step == "model":
        return _pick(en, "Kaunse model ki test drive leni hai?", "Which model would you like to test drive?")
    if step == "service":
        # one short question (service QA 2026-12-09: the 11-option, 41-word list was read out 3-5 times); "services
        # kaun kaun si hain" still gets the site's full list (services_list_answer)
        return _pick(en, "Periodic service karwani hai, ya koi problem ya repair hai?",
                     "Is it a periodic service, or a problem or repair?")
    if step == "showroom" and st.get("flow") == "service":
        return _pick(en, "Kaunse service centre mein laayenge: Moti Nagar, Azadpur, Okhla ya Narela?",
                     "Which service centre suits you: Moti Nagar, Azadpur, Okhla or Narela?")
    if step == "showroom":
        return _pick(en, "Kaunsa showroom convenient rahega? Jaise Moti Nagar, Dwarka ya Lajpat Nagar.",
                     "Which showroom suits you? For example Moti Nagar, Dwarka or Lajpat Nagar.")
    if step == "when" and st.get("flow") == "service":
        return _pick(en, "Kis din aur kitne baje laana convenient rahega?", "Which day and time would suit you?")
    if step == "reg":
        return _pick(en, "Gaadi ka registration number bata dijiye? Abhi yaad na ho toh 'baad mein' bol dijiye.",
                     "What's the car's registration number? If you don't have it handy, just say 'later'.")
    if step == "itype":
        return _pick(en, "Aapko insurance renewal karwana hai, nayi policy chahiye, ya claim karna hai?",
                     "Do you need an insurance renewal, a new policy, or a claim?")
    if step == "phone":
        return _pick(en, "Aapka mobile number bata dijiye, team usi par call karke confirm karegi.",
                     "Please share your mobile number; the team will call you on it to confirm.")
    if step == "name":
        return _pick(en, "Aapka naam kya hai?", "May I have your name?")
    if step == "when" and st.get("showroom"):
        return _pick(en, f"{st['showroom']} showroom mein kaunsa din aur time convenient rahega?",
                     f"Which day and time suits you at the {st['showroom']} showroom?")
    if step == "when":
        return _pick(en, "Kaunsa din aur time, aur kaunsa showroom convenient rahega? Jaise Moti Nagar, Dwarka ya Lajpat Nagar.",
                     "Which day and time, and which showroom suits you? For example Moti Nagar, Dwarka or Lajpat Nagar.")
    return _readback(st, en)


def _readback(st: dict, en: bool) -> str:
    ph = spoken_phone(st.get("phone", ""))
    if st["flow"] == "brochure":
        # read-back + opt-in: nothing is sent to a number the customer has not confirmed
        return _pick(en, f"Aapka WhatsApp number {ph} hai, sahi? Kya main is number par {short_name(st['model'])} ka brochure WhatsApp par bhej doon?",
                     f"Your WhatsApp number is {ph}, right? Shall I send the {short_name(st['model'])} brochure to this number on WhatsApp?")
    if st["flow"] == "test_drive":
        when = st.get("when") or ""
        room = st.get("showroom") or ""
        where = (f", {room} showroom" if room else "")
        return _pick(en, f"Toh main note kar leti hoon: {short_name(st['model'])} ki test drive{(', ' + when) if when else ''}{where}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                     f"Let me note it: a test drive of the {short_name(st['model'])}{(', ' + when) if when else ''}{where}, number {ph}, name {st.get('name')}. Shall I send this request?")
    if st["flow"] == "new_car":
        room = f", {st['showroom']} showroom" if st.get("showroom") else ""
        return _pick(en, f"Toh main note kar leti hoon: nayi {short_name(st['model'])}{room}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                     f"Let me note it: a new {short_name(st['model'])}{room}, number {ph}, name {st.get('name')}. Shall I send this request?")
    car = f", {short_name(st['model'])}" if st.get("model") else ""
    if st["flow"] == "callback":
        why_hi, why_en = st.get("why") or ("team se callback", "a callback from the team")
        return _pick(en, f"Toh main note kar leti hoon: {why_hi}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                     f"Let me note it: {why_en}, number {ph}, name {st.get('name')}. Shall I send this request?")
    if st["flow"] == "insurance":
        t_hi, t_en = INS_TYPES[st["itype"]]
        reg = st.get("reg") if st.get("reg") not in (None, "", "-") else ""
        rg_hi, rg_en = (f", gaadi number {reg}", f", car number {reg}") if reg else ("", "")
        return _pick(en, f"Toh main note kar leti hoon: {t_hi}{car}{rg_hi}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                     f"Let me note it: {t_en}{car}{rg_en}, number {ph}, name {st.get('name')}. Shall I send this request?")
    svc_hi, svc_en = st["service"]
    reg = st.get("reg") if st.get("reg") not in (None, "", "-") else ""
    pk_hi = {"yes": ", pickup ke saath", "no": ", aap khud laayenge"}.get(st.get("pickup") or "", "")
    pk_en = {"yes": ", with pickup", "no": ", you'll bring the car"}.get(st.get("pickup") or "", "")
    at_hi = ((f", gaadi number {reg}" if reg else "") + (f", {st['showroom']} service centre" if st.get("showroom") else "")
             + (f", {st['when']}" if st.get("when") else "") + pk_hi)
    at_en = ((f", car number {reg}" if reg else "") + (f", {st['showroom']} service centre" if st.get("showroom") else "")
             + (f", {st['when']}" if st.get("when") else "") + pk_en)
    return _pick(en, f"Toh main note kar leti hoon: {svc_hi}{car}{at_hi}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                 f"Let me note it: {svc_en}{car}{at_en}, number {ph}, name {st.get('name')}. Shall I send this request?")


def step_question(s, en: bool) -> str:
    st = state(s)
    return _question(st, st["step"], en) if st.get("flow") and st.get("step") else ""


ON_LEAD = None      # server/app.py: puts the filed request in the CRM queue at once


def _file(s, st: dict) -> dict:
    # the same request twice within two minutes (the form's button and her own booking at once): one lead
    grp = {"test_drive": "car", "new_car": "car"}.get(st["flow"], st["flow"])
    seen = getattr(s, "filed_recent", None) or {}
    old = seen.get((grp, st.get("phone")))
    if old and grp in ("car", "service", "insurance") and time.time() - old[0] < 120:
        return old[1]
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "session": getattr(s, "id", ""), "type": st["flow"],
           "model": st.get("model") and data().by_key[st["model"]]["name"], "service": st.get("service", ("",))[0] if st.get("service") else "",
           "insurance": st.get("itype", ""), "registration": st.get("reg", "") if st.get("reg") != "-" else "",
           "phone": st.get("phone"), "name": st.get("name"), "when": st.get("when", ""), "showroom": st.get("showroom", ""),
           **({"pickup": st["pickup"]} if st.get("pickup") else {}),
           "status": "new", **st.get("lead_extra", {})}
    try:
        LEADS.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, LEADS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        s.lead_saved = True                      # 2026-12-17: she says "bhej di hai" only when it was really saved
    except OSError as ex:
        print(f"[toyota] lead not written: {ex}", flush=True)
        try:
            s.lead_saved = False
        except AttributeError:
            pass
        return {**rec, "saved": False}
    except AttributeError:
        pass
    try:                                         # llm/popup.py: the form beside the card closes once the same request is filed by voice
        s.popup_done = (getattr(s, "popup_done", None) or set()) | {grp}
        s.popup_open = ""
        s.filed_recent = {**seen, (grp, st.get("phone")): (time.time(), rec)}
        s.toyota_leads = [*(getattr(s, "toyota_leads", None) or []), rec]
        if ON_LEAD:
            ON_LEAD(s)
    except AttributeError:
        pass
    except Exception as ex:  # noqa: BLE001
        print(f"[crm] lead not queued: {ex}", flush=True)
    return rec


def _send_form(s, text: str, en: bool) -> Reply | None:
    """The confirmed form is on the screen and the customer says to send it ("bhej do", "send kro do", "haan sahi hai"): filed now, once.
    2026-12-17 owner's test: on the chained card nothing filed it by voice, and the model said it could not send requests at all.
    A new detail or a question in the words is not a send (popup.turn fills the form with it); she says it was sent only if it was saved."""
    from llm import confirm_intent, popup  # noqa: PLC0415
    kind = getattr(s, "popup_shown", "") or ""
    if not kind or kind in (getattr(s, "popup_done", None) or set()) or popup._words(text) in (getattr(s, "popup_yes", None) or []):
        return None
    full = confirm_intent.expand(text)
    if is_no(text) or popup.NO_RE.search(norm(text)) or find_models(text) or re.search(r"\d{4}", text) or len(full.split()) > 12:
        return None
    if not (popup._submit(full) or ((is_yes(full) or popup.YES_RE.search(full)) and not is_question(norm(text)))
            or confirm_intent.classify(_last_bot(s) or "", text) == "yes"):
        return None
    f = (getattr(s, "popup_st", None) or {}).get(kind) or {}
    rec = popup.settle(s, "popup_voice")
    if not rec or rec.get("saved") is False:
        return Reply(f"{kind}_not_saved", _pick(en, "Maaf kijiye, abhi request save nahi ho payi. Form par Request bhejiye daba dijiye, ya thodi der mein phir boliye.",
                                                "Sorry, I couldn't save the request just now. Please tap Send request on the form, or say it again in a moment."))
    return Reply(f"{kind}_filed", popup.thanks({"kind": kind, "want": "test_drive" if f.get("flow") == "test_drive" else ""}, en), filed=rec)


def _confirm_yes(text: str, last: str, models) -> bool:
    """A yes to her read-back. The word list first ("haan", "sahi hai", "bhej do"); a reply it cannot place ("shi h", "yes correct",
    "send kro do") is read by the chat model (llm/confirm_intent.py, 2026-12-17: four plain yeses in a row were not taken and she
    read the details out again each time). A new detail or a question in it is never a yes."""
    from llm import confirm_intent  # noqa: PLC0415
    full = confirm_intent.expand(text)
    if (is_yes(text) or is_yes(full)) and not is_no(text):
        return True
    if is_no(text) or models or turn_slots(text, last_asked=last).get("phone") or len(full.split()) > 12:
        return False
    return confirm_intent.classify(last, text) == "yes"


def _filed(s, st: dict, en: bool) -> Reply:
    """The request goes to the lead file; her closing line. First the read-back and a clear yes (popup.hold, 2026-12-16)."""
    from llm import popup  # noqa: PLC0415  (popup imports this module)
    held = popup.hold(s, st, en)
    if held:
        return Reply(*held)
    ph, quick = spoken_phone(st.get("phone") or ""), bool(st.get("quick"))
    rec = _file(s, st)
    kind = st["flow"]
    _reset(st)
    if kind == "callback":
        line = _pick(en, "Ho gaya ji! Aapki request team ko bhej di hai, team jaldi aapko call karegi. Aur kuch madad karun?",
                     "Done! I've sent your request; the team will call you shortly. Anything else?")
    elif kind == "new_car":
        line = _pick(en, "Ho gaya ji! Aapki nayi gaadi ki request team ko bhej di hai, sales team aapko jaldi call karegi.",
                     "Done! I've sent your new car request; the sales team will call you shortly.")
    elif kind == "insurance":
        line = _pick(en, "Ho gaya ji! Aapki insurance request team ko bhej di hai, insurance desk jaldi call karegi. Pichhli policy ki copy aur RC tayyar rakhiyega.",
                     "Done! I've sent your insurance request; the insurance desk will call you shortly. Please keep your previous policy copy and RC handy.")
    elif kind == "test_drive":
        line = _pick(en, "Ho gaya ji! Aapki test drive request team ko bhej di hai, team jaldi call karke slot confirm karegi. Showroom aate waqt original driving license saath rakhiyega.",
                     "Done! I've sent your test drive request to the team; they'll call you shortly to confirm the slot. Please bring your original driving licence.")
    else:
        line = _pick(en, "Ho gaya ji! Aapki service request team ko bhej di hai, service advisor jaldi call karke slot confirm karenge. Aur kuch madad karun?",
                     "Done! I've sent your service request; a service advisor will call you shortly to confirm the slot. Anything else?")
    if quick:                                    # sent without the read-back: she says the number, so a misheard one is caught
        line += _pick(en, f" Number {ph} note kiya hai, galat ho toh bata dijiye.", f" I have noted the number {ph}; tell me if it's wrong.")
    return Reply(f"{kind}_filed", line, filed=rec)


def _send_brochure(s, st: dict, en: bool) -> Reply:
    """The customer said yes to the read-back + opt-in: send the brochure to that number (once per model per
    session), file a brochure lead either way, and say "bhej diya hai" only when the provider accepted it."""
    k = st["model"]
    nm = short_name(k)
    sent = getattr(s, "wa_brochures_sent", None)
    if sent is None:
        sent = set()
        try:
            s.wa_brochures_sent = sent
        except AttributeError:
            pass
    if (k, st.get("phone")) in sent:
        _reset(st)
        return Reply("brochure_already_sent", _pick(en, f"{nm} ka brochure is number par pehle hi bhej diya hai ji, WhatsApp ek baar check kar lijiye. Aur kuch madad karun?",
                                                     f"I've already sent the {nm} brochure to this number; please check your WhatsApp. Anything else?"))
    pdf = brochure_pdf(k) or {}
    res = None
    if pdf:
        try:
            from llm import whatsapp_send  # noqa: PLC0415
            res = whatsapp_send.send_brochure(st["phone"], data().by_key[k]["name"], pdf["url"], pdf["filename"],
                                              st.get("name") or "", getattr(s, "id", ""))
        except Exception as ex:  # noqa: BLE001
            print(f"[toyota] whatsapp send failed: {type(ex).__name__}", flush=True)
    ok = bool(res and res.ok)
    st["lead_extra"] = {"brochure_url": pdf.get("url", ""), "whatsapp": "sent" if ok else ("dry_run" if res and res.dry else "not_sent"),
                        "whatsapp_provider": res.provider if res else "", "opt_in": True}
    rec = _file(s, st)
    _reset(st)
    if ok:
        sent.add((k, rec.get("phone")))
        return Reply("brochure_sent", _pick(en, f"Ho gaya ji! {nm} ka brochure aapke WhatsApp par bhej diya hai, ek baar check kar lijiye. Test drive ya price mein aur madad karun?",
                                            f"Done! I've sent the {nm} brochure to your WhatsApp; please check it. Can I help with a test drive or the price?"),
                     filed=rec)
    return Reply("brochure_filed", _pick(en, f"Ji, aapki request note kar li hai, team {nm} ka brochure jaldi aapke WhatsApp par bhej degi. "
                                             "Turant chahiye toh screen par diye button se abhi le sakte hain. Aur kuch madad karun?",
                                         f"Noted! The team will send the {nm} brochure to your WhatsApp shortly. "
                                         "If you want it right now, use the button on the screen. Anything else?"),
                 filed=rec, actions=brochure_actions(k))


def _reset(st: dict, keep_contact: bool = True) -> None:
    keep = {k: st.get(k) for k in ("phone", "name")} if keep_contact else {}
    st.clear()
    st.update({"flow": None, "step": None, **{k: v for k, v in keep.items() if v}})


def _start(st: dict, flow: str, models: list[str], text: str) -> None:
    keep = {k: st.get(k) for k in ("phone", "name", "last_models", "ctx", "last_dealer") if st.get(k)}
    st.clear()
    st.update({"flow": flow, "step": None, **keep})
    if models:
        st["model"] = models[0]
    if flow == "service":
        t = service_type(text)
        if t:
            st["service"] = t
    if flow == "insurance":
        t = insurance_type(text)
        if t:
            st["itype"] = t


# "test drive ki zaroorat nahi hai, gaadi le li thi" started a test-drive booking (2026-12-09 calls eval)
TD_NEG_RE = re.compile(r"\b(?:zaroorat|zarurat|jarurat|jaroorat|need)\s+(?:nahi|nahin|nhi)\b|\bnahi\s+(?:chahiye|leni|lena|karni|karna|karwani)\b|"
                       r"\b(?:don'?t|do\s+not|no)\s+(?:want|need)\b|\bno\s+need\b|\bnot\s+interested\b"
                       r"|(?:ज़रूरत|जरूरत)\s*(?:नहीं|नही)|(?:नहीं|नही)\s*(?:चाहिए|लेनी|लेना|करनी)", _I)


CALL_OFFER_RE = re.compile(r"\bcall\s+karwa\s+doon|\bcall\s+karwaun|\bcall\s+karwa\s+deti|\bteam\s+(?:call|aapko\s+call)\s+kar\w*\s+(?:legi|lega|degi|bata\s+degi)|"
                           r"\bcall\s+karke\s+bata\s+degi|\bshall\s+(?:they|the\s+\w+\s+team|i\s+have\s+(?:the\s+)?\w+(?:\s+team)?)\s+call|"
                           r"\bhave\s+(?:the\s+)?\w+\s+team\s+call\b|"
                           # rc62 (sales QA 2026-12-09): the model's "call back note karun?" / "callback request daal doon?"
                           r"\bcall\s*-?\s*back\s+(?:ka\s+)?(?:note|request|book|arrange|schedule)\s*(?:karun|karoon|kar\s+doon|kar\s+du|daal\s+doon|kar\s+loon|karwa\s+doon)|"
                           r"\bcall\s*-?\s*back\s+(?:karwa|karwaun|karwa\s+doon|chahiye|arrange)", _I)


def _callback_why(last: str) -> tuple[str, str]:
    """What the callback is for, from the offer it answers."""
    for rx, why in ((r"\bemi\b|finance|loan", ("EMI aur finance ke liye finance team ka callback", "a callback from the finance team about EMI")),
                    (r"on-?road", ("on-road quote ke liye sales team ka callback", "a callback from the sales team with an on-road quote")),
                    (r"csd|canteen|corporate", ("CSD ya corporate price ke liye sales team ka callback", "a callback from the sales team about CSD or corporate pricing")),
                    (r"offer|benefit", ("offers ke liye sales team ka callback", "a callback from the sales team about offers")),
                    (r"registration|\brc\b", ("registration aur RC status ke liye callback", "a callback about the registration and RC status")),
                    (r"waiting|delivery", ("waiting period aur delivery ke liye sales team ka callback", "a callback from the sales team about waiting and delivery"))):
        if re.search(rx, last or "", _I):
            return why
    return ("sales team se callback", "a callback from the sales team")


def _last_sentence(text: str) -> str:
    parts = [p for p in re.split(r"(?<=[.!?।])\s+", (text or "").strip()) if p]
    return parts[-1] if parts else ""


def flow_intent(text: str, last: str) -> str:
    """Which booking the turn asks for ("" if none): an insurance request ("insurance renew karwana hai", "claim karna
    hai"), a test drive, or a service. Used to start a flow, and to switch to another one mid-flow."""
    low = norm(text)
    if owner_topic_answer(text, low, False):     # 'service kitne km par karani chahiye' asks, it does not book (2026-12-15)
        return ""
    asks = asks_fact(low) and not BOOK_RE.search(low)
    ins = bool(INSURANCE_RE.search(low) or (INS_CLAIM_RE.search(low) and re.search(r"\b(insu\w*|claim\w*|bima|beema)\b|बीमा|क्लेम", low, _I)))
    ins_q = bool(re.search(r"\?|\b(kya|kaise|kitna|kitne|kitni|kab|should|what|how|which)\b", low, _I))
    if ins and (BOOK_RE.search(low) or re.search(r"\b(renew\w*|renu\w*)\s+(?:karwa\w*|kara\w*|karna|karni|kar\s+do)", low, _I)) and not asks and not ins_q:
        return "insurance"
    if TD_RE.search(low) and not ins and not TD_NEG_RE.search(low):
        return "test_drive"
    if (SERVICE_RE.search(low) and (BOOK_RE.search(low) or SERVICE_TYPE_ALT.search(low)) and not PRICE_RE.search(low)
            and not LOC_RE.search(low) and not TIME_RE.search(low) and not WARRANTY_RE.search(low) and not ins):
        return "service"
    return ""


def _brochure_turn(s, st: dict, text: str, low: str, models: list[str], last: str, en: bool, bro) -> Reply | None:
    """Outside a booking: a brochure ask, or the reply to the last brochure offer. A number (given now or earlier)
    leads to the read-back + opt-in question; "Fortuner" after "kaunse model ka?" gets that model's brochure."""
    asked = is_brochure_ask(text)
    if not asked and flow_intent(text, last):
        return None                                 # "test drive book karni hai": that flow, not the brochure
    bro_model = (bro or {}).get("model")
    key = (models[0] if models else bro_model if bro_model
           else (st.get("last_models") or [None])[0] if asked else None)
    ph = turn_slots(text, last_asked=last).get("phone")
    yes = not asked and is_yes(text) and len(low.split()) <= 6 and not ph      # "send me the brochure" is an ask, not a yes
    if not asked:
        # the reply to the offer: a number, a "haan bhej do", or the model asked for; anything else leaves it
        if not (ph or (yes and key) or (models and bro and not bro.get("model"))):
            return None
        if models and not ph and not yes:
            st["bro"] = {"model": models[0]}
            st["last_models"] = models
            return brochure_answer(models, en, phone_known=False)
    if ph or (yes and key) or (asked and key and st.get("phone") and BRO_SEND_RE.search(low)):
        _start(st, "brochure", [key] if key else [], text)
        if ph:
            st["phone"] = ph
        st["step"] = _next_step(st)
        if st["step"] == "confirm":
            lead = brochure_answer([key], en, phone_known=True).line + " " if asked else ""
            return Reply("brochure_confirm", (lead + _question(st, "confirm", en)).strip(), "/brochure" if asked else "",
                         "Brochures" if asked else "", actions=brochure_actions(key))
        ack = _pick(en, f"Shukriya, number {spoken_phone(ph)} note kar liya. ", f"Thanks, I've noted {spoken_phone(ph)}. ") if ph else ""
        return Reply(f"brochure_{st['step']}", ack + _question(st, st["step"], en), actions=brochure_actions(key))
    r = brochure_answer([key] if key else [], en)
    st["bro"] = {"model": key}
    if key:
        st["last_models"] = [key]
    return r


PART_RE = re.compile(r"\b(battery|batteri|tyres?|tires?|brake\w*|pads?|clutch|engine\s+oil|oil\s+change|filter|wiper\w*|bulb|"
                     r"headlight|bumper|mirror|windshield|wind\s*screen|glass|ac\s+gas|gas\s+(?:bhar\w*|refill\w*|fill\w*)|coolant|spare\w*|parts?|labou?r)\b"
                     r"|बैटरी|टायर|ब्रेक|क्लच|पार्ट", _I)
OLD_MODEL_RE = re.compile(r"\b(corolla|altis|etios|liva|qualis|old\s+innova|purani\s+innova|innova\s+(?:old|purani)|"
                          r"camry\s+(?:old|purani)|purani\s+(?:gaadi|car|model))\b|कोरोला|इटियोस", _I)
LOCATION_SEND_RE = re.compile(r"\b(location|address|pata|map|number|contact)\b.{0,20}\b(whats\s*app|bhej\w*|send|share|do|dijiye|de\s+do)\b"
                              r"|\bwhats\s*app\s+(?:kar|bhej)\w*|लोकेशन|पता\s*भेज", _I)


def _dealer_by_slug(slug: str) -> dict | None:
    return next((x for x in data().dealers if x.get("slug") == slug), None)


def _context_answer(st: dict, text: str, low: str, models: list[str], en: bool, lb: str = "") -> Reply | None:
    """A short follow-up read in the conversation's context (service QA 2026-12-09 #4, #5, #6, #13):
    a bare area in a service / insurance talk is THAT centre; a price with a part is a service estimate; an old model
    in a service talk is serviced; a timing / "location WhatsApp kar do" after a centre's card is that centre."""
    ctx = st.get("ctx")
    words = len(low.split())
    hit = find_area(text)
    # "Taisor" right after the offers list: that car's offer (sales QA #7), not the model card
    if models and len(models) == 1 and words <= 4 and st.get("last_kind") == "offers" and not is_question(low):
        return offers_answer(models[:1], en, text)
    # a bare place answering Neha's own "gaadi kis service centre mein hai?" (the saved call answers: gaadi ready, bill,
    # service history, PUC): that service centre, never the showroom with a test-drive offer (2026-12-15)
    if hit and words <= 4 and ctx != "insurance" and not TD_RE.search(low) and not PRICE_RE.search(low):
        if re.search(r"service\s+centre", lb, _I) and re.search(r"(?:kis\s+(?:service\s+)?centre|kis\s+area|mein\s+se\s+kahan)[^?.]*\?\s*$", lb, _I):
            r = _service_local(text + " service centre", en)
            if r is not None:
                return r
    # a bare place after a service / insurance answer
    if hit and words <= 6 and ctx in ("service", "insurance") and not TD_RE.search(low) and not PRICE_RE.search(low):
        if ctx == "service":
            r = _service_local(text + " service centre", en)
        else:
            r = _insurance_local(text + " insurance", en)
        if r is not None:
            return r
    # a bare "kitna lagega / price kya hai iska" after a service, warranty or plan answer is about THAT, never the
    # new-car price list (s11 pickup, s17 Smiles, s31 dent, s41 extended warranty, s43 spare part)
    lk = st.get("last_kind") or ""
    if (PRICE_RE.search(low) and not models and words <= 8 and not ONROAD_RE.search(low) and not EMI_RE.search(low)
            and not _variant_words(low) and not TOP_RE.search(low) and not BASE_RE.search(low)):
        if lk in ("warranty", "warranty_price") and not SERVICE_RE.search(low):
            return warranty_price_answer(en)
        if ctx == "service" or lk.startswith(("service", "bodyshop", "free_service", "battery")):
            what_hi, what_en = (("Smiles plan ki price model aur plan par depend karti hai", "The Smiles plan price depends on the model and the plan")
                                if "smiles" in (st.get("last_text") or "").lower() else
                                ("Iska exact kharcha model aur kaam par depend karta hai", "The exact cost depends on the model and the job"))
            return Reply("service_price", _pick(en, f"{what_hi}; service advisor gaadi ki details dekh kar estimate dete hain. Service book kar doon?",
                                                f"{what_en}; the service advisor gives the estimate from your car's details. Shall I book a service?"),
                         "/service", "Toyota Car Services")
    # "Glanza ki battery kitne ki hai": a part's cost is a service estimate, never the car's price (s26)
    if PRICE_RE.search(low) and PART_RE.search(low) and not ONROAD_RE.search(low):
        if BATTERY_RE.search(low):
            return battery_cost_answer(en)
        return Reply("service_price", _pick(en, "Parts aur kaam ka kharcha model aur kaam par depend karta hai, isliye exact estimate service advisor gaadi dekh kar dete hain. Service book kar doon?",
                                            "Parts and labour cost depends on the model and the job, so the service advisor gives the exact estimate after seeing the car. Shall I book a service?"),
                     "/service", "Toyota Car Services")
    # old models are serviced too (s-QA #6): "Corolla Altis ki service hoti hai?"
    if OLD_MODEL_RE.search(low) and (ctx == "service" or SERVICE_RE.search(low)) and not models and not re.search(r"\b(?:bech\w*|sell\w*|exchange|kharid\w*|buy)\b|बेच", low, _I):
        return Reply("service_old_model", _pick(en, "Haan, hamare service centres purane Toyota models ki service bhi karte hain, jaise Corolla Altis, Etios aur purani Innova. Service book kar doon?",
                                                "Yes, our service centres also service older Toyota models like the Corolla Altis, Etios and the older Innova. Shall I book a service?"),
                     "/service", "Toyota Car Services")
    # a centre's card was just shown: its timing / its location on WhatsApp (s-QA #13, D7)
    dl = _dealer_by_slug(st.get("last_dealer") or "")
    if dl and not hit and words <= 10:
        if TIME_RE.search(low) or SUNDAY_RE.search(low):
            return Reply("timing", dealer_timing_line(dl, text, en), f"/locations/{dl['slug']}", dl["name"], actions=connect_actions(dl))
        if LOCATION_SEND_RE.search(low) or re.search(r"\b(exactly|exact)\s+kahan\b|kahan\s+(?:pe|par)\s+hai", low, _I):
            return Reply("connect", _addr_phone_line(dl, en) + " " + _pick(en, "Neeche WhatsApp, Call aur Map ke button hain; WhatsApp par location wahin se mil jaayegi.",
                                                                          "The WhatsApp, Call and Map buttons are below; you'll get the location on WhatsApp from there."),
                         f"/locations/{dl['slug']}", dl["name"], actions=connect_actions(dl))
    return None


_SVC_KIND_RE = re.compile(r"^(service|svc_|job_status|duration|express|body|free_service|wash)", re.I)
_INS_KIND_RE = re.compile(r"^(insurance|ins_|claim|ncb|renewal)", re.I)
_SALES_KIND_RE = re.compile(r"^(need_|loan|model|price|test_drive|td_|variant|colours?|offers?|emi|feature|mileage|reco|compare|brochure|booking_amount|seater|onroad|price_onroad)", re.I)


def buy_answer(st: dict, text: str, en: bool, last: str) -> Reply | None:
    """"Mujhe Fortuner leni hai" (2026-12-16): she collects what the request needs; the filled form opens at the end,
    to be confirmed (llm/popup.py). It went to the model, which answered "yeh detail abhi mere paas nahi hai"."""
    from llm import popup  # noqa: PLC0415  (popup imports this module)
    if popup.detect(text) != "car":
        return None
    models = find_models(text)
    if not models:                               # "gaadi leni hai": the need first, no booking yet
        return _need_next(_need_facts(text), en)
    _start(st, "new_car", models, text)
    _capture(st, text, norm(text), models, last, None, False)
    st["step"] = _next_step(st)
    nm = short_name(st["model"])
    ack = _pick(en, f"Zaroor ji, {nm} ke liye request bana deti hoon. ", f"Of course, let me set up a request for the {nm}. ")
    return Reply("new_car_" + st["step"], ack + _question(st, st["step"], en))


def _need_or_topic(s, st: dict, text: str, en: bool) -> Reply | None:
    """Before the ordinary rules (2026-12-16): "nayi gaadi leni hai" and the answers to her need questions, a bare car name that
    answers "kaunse model ki EMI?", a CIBIL / bank question after an EMI."""
    flow = st.get("flow")
    if wants_new_car(text) and (flow not in ("new_car", "test_drive") or not st.get("model")):
        if flow:
            _reset(st)                           # a half-said booking of something else is not this
        return need_turn(s, text, en)
    if flow:
        return None
    lk, car = st.get("last_kind") or "", (st.get("last_models") or [""])[0]
    if lk == "service_ask" and re.search(r"\b(?:periodic|regular|scheduled?)\b", norm(text), _I) and len((text or "").split()) <= 4:
        return _turn(s, "periodic service karwani hai", en, {})      # its booking, with the type already known
    if lk in ("emi", "emi_ask"):                 # "2 lakh, 5 saal" after "down payment kitna, kitne saal ke liye?"
        prev = st.get("last_emi_text") or ""
        got = emi_more(prev, text, (find_models(prev) or [car])[0], en, lk == "emi_ask") if not find_area(text) else None
        if got:
            st["_ctx_prefix"] = " ".join(x for x in (prev if find_models(prev) else "", got[1]) if x)
            return got[0]
    r = need_turn(s, text, en) or topic_followup(text, en, lk, car)
    if r is None and car and bare_topic(text, en, car) and bare_topic(text, en, car).kind == "finance_ask":
        r = bare_topic(text, en, car)
    if r is None and st.get("last_kind") in ("emi", "emi_ask", "loan"):
        r = loan_followup(text, en, True)
    if r is None and not st.get("bro") and st.get("ctx") not in ("service", "insurance"):
        q = bare_car_question(text, _last_bot(s), _prev_user(s), st.get("last_kind") or "")
        if q and not TD_RE.search(q):
            if lk == "emi" and q.endswith("ki EMI"):
                q += same_terms(st.get("last_emi_text") or "")
            st["last_models"], st["last_model_text"] = find_models(text), text
            st["_ctx_prefix"] = q
            r = info_answer(q, en, find_models(text))
    return r


def turn(s, text: str, en: bool, persona: dict) -> Reply | None:
    """One customer turn. Also keeps the conversation's context (sales / service / insurance) for the next turn:
    a bare area, a price or a car name means different things in each (service QA 2026-12-09 #4)."""
    st = state(s)
    r = None
    # "Call lagao" -> "kaunse showroom ko?" -> "Moti Nagar": dial it (owner 2026-12-10: never ask again once it is clear)
    if st.get("last_kind") == "connect_which" and wants_call(st.get("last_text") or ""):
        fr = dial_answer(text, en, prev=st.get("last_text") or "")
        if fr is not None and fr.kind == "dial":
            r = fr
    up = getattr(s, "popup_open", "")             # "booking kar do" with a form on the screen and no booking begun: that form
    if r is None and not st.get("flow") and up and SUBMIT_RE.search(norm(text)) and not flow_intent(text, ""):
        f = (getattr(s, "popup_st", None) or {}).get(up) or {}
        _start(st, f.get("flow") or {"car": "new_car"}.get(up, up), [], "")
        st.update({k: v for k, v in f.items() if v and k in ("phone", "name", "model", "showroom", "service", "itype", "reg")})
        st["step"] = _next_step(st)
    if r is None:
        r = _send_form(s, text, en)
    if r is None:
        r = _need_or_topic(s, st, text, en)
    if r is None:
        r = _turn(s, text, en, persona)
    if r is None and not st.get("flow"):
        r = buy_answer(st, text, en, _last_bot(s))
    if r is not None:
        k = r.kind or ""
        if _SVC_KIND_RE.search(k):
            st["ctx"] = "service"
        elif _INS_KIND_RE.search(k):
            st["ctx"] = "insurance"
        elif _SALES_KIND_RE.search(k):
            st["ctx"] = "sales"
        elif k in ("location", "timing", "connect", "connect_which", "dial") and _prefer(text) in ("service", "body"):
            st["ctx"] = "service"            # "service centres kahan hain" -> "Okhla" is the Okhla service centre
        st["last_kind"] = k
        st["last_text"] = text
        if k in ("emi", "emi_ask"):
            st["last_emi_text"] = (st.get("_ctx_prefix") or "") + " " + text
        m = re.match(r"/locations/([\w-]+)$", r.path or "")
        if m:
            st["last_dealer"] = m.group(1)       # the centre whose card was shown: "kitne baje tak?" is about it
        elif r.kind in ("location", "connect_which"):
            st.pop("last_dealer", None)
    else:
        st.pop("last_kind", None)
        low = norm(text)
        if (SERVICE_RE.search(low) or PART_RE.search(low) or re.search(r"\b(repair|problem|kharab|awaaz|aawaz|noise|thanda\s+nahi|"
                                                                          r"warning\s+light|check\s+engine|malfunction|light\s+aa\s+rahi|"
                                                                          r"pick\s*-?\s*up|spare|leak\w*)\b", low, _I)) \
                and not TD_RE.search(low):
            st["ctx"] = "service"
        elif INSURANCE_RE.search(low):
            st["ctx"] = "insurance"
    return r


def _turn(s, text: str, en: bool, persona: dict) -> Reply | None:
    st = state(s)
    low = norm(text)
    models = find_models(text)
    last = _last_bot(s)
    flow = st.get("flow")
    # the car being talked about: this turn's, else the latest one named in the conversation (owner 2026-12-04:
    # "Glanza ... CNG ... iska brochure send kar dijiye" asked "kaunse model ka?")
    st.pop("_ctx_prefix", None)
    if models:
        st["last_models"] = models
        st["last_model_text"] = text
    elif not st.get("last_models"):
        for t in reversed((getattr(s, "transcript", None) or [])[-10:]):
            found = find_models(t.get("text") or "")
            if found:
                st["last_models"] = found[:1]
                break
            if t.get("role") == "user" and wants_new_car(t.get("text") or ""):
                break                            # not the car from before "nayi gaadi leni hai"
    asks = asks_fact(low) and not BOOK_RE.search(low)
    # a number said at any point is remembered for the whole conversation (owner 2026-12-04: the number was given,
    # the brochure ask came later and Neha asked for it again); a later number replaces it ("nahi, mera number ...")
    if not flow:
        _ph_any = turn_slots(text, last_asked="phone" if re.search(r"number|नंबर|नम्बर", last or "", re.I) else "").get("phone")
        if _ph_any:
            st["phone"] = _ph_any

    # "haan, karni hai" to an either/or question ("car lene ka soch rahe hain ya service?", owner 2026-12-04): a
    # yes picks neither, so ask with the choices spelled out instead of the model's vague "thoda aur bataiye"
    if (not flow and not models and is_yes(text) and len(low.split()) <= 5 and not THANKS_RE.search(low) and not SERVICE_RE.search(low)
            and not TD_RE.search(low) and re.search(r"\b(car|gaadi|gadi|lene|leni|kharid\w*)\b.*\b(ya|or)\b.*\bservic\w*", norm(last or ""))):
        return Reply("which_need", _pick(en, "Bataiye, nayi gaadi leni hai, test drive chahiye, ya apni gaadi ki service karwani hai? "
                                             "Service mein scheduled service, express service, repair, body and paint, T-Gloss aur interior-exterior care sab hota hai.",
                                         "Sure! Are you looking to buy a new car, take a test drive, or get your car serviced? "
                                         "Service covers scheduled service, express service, repairs, body and paint, T-Gloss and interior-exterior care."))

    bro = st.pop("bro", None)        # the last turn's brochure offer ("number bata dijiye" / "kaunse model ka?")
    if not flow and (bro is not None or is_brochure_ask(text)):
        r = _brochure_turn(s, st, text, low, models, last, en, bro)
        if r:
            return r
    if (not flow and TD_RE.search(low) and TD_NEG_RE.search(low) and not SERVICE_RE.search(low) and not INSURANCE_RE.search(low)
            and not models and not is_question(low)):
        return Reply("td_declined", _pick(en, "Koi baat nahi, test drive zaroori nahi hai. Bataiye, service, insurance ya kisi model ki jaankari, kismein madad karun?",
                                          "No problem, a test drive isn't needed. Tell me, can I help with a service, insurance or details of a model?"))
    carry = ""                                   # the customer's previous turn, when a "haan" starts a flow
    ctx_models = list(st.get("last_models") or [])
    if not flow:
        td = bool(TD_RE.search(low)) and not TD_NEG_RE.search(low)
        svc = bool(SERVICE_RE.search(low)) and not owner_topic_answer(text, low, en) and bool(BOOK_RE.search(low) or SERVICE_TYPE_ALT.search(low)) and not PRICE_RE.search(low) \
            and not LOC_RE.search(low) and not TIME_RE.search(low) and not WARRANTY_RE.search(low) and not td
        # "haan" to "Test drive book karun?" / "Service book kar doon?" starts that flow
        ins = flow_intent(text, last) == "insurance"
        # "renewal" / "claim" / "nayi policy" in answer to "renewal karwana hai, nayi policy chahiye, ya claim karna hai?"
        if not ins and re.search(r"nayi policy chahiye, ya claim|a new policy, or a claim", last, _I) and insurance_type(text):
            ins = True
        # an insurance answer (ours or a GT-call Q&A row) asked for the car number / mobile, or offered a quote /
        # callback: the reply ("DL8CAB1234", "9876543210", "haan") starts the insurance request with it
        ins_last = bool(re.search(r"insurance|policy|claim|\bncb\b|\bidv\b|premium|body\s*shop|bodyshop|surveyor|renewal|zero-?dep", last, _I))
        qa_asks = bool(re.search(r"registration number|number (?:share|kya|bata)|whatsapp number|contact number|aapka number", last, _I))
        qa_offer = bool(re.search(r"(?:doon|karun|karoon|dilwa doon|mangwa doon|bhijwa doon|karwa doon|karwa deti hoon)\s*\??\s*$", last.strip(), _I))
        if not ins and ins_last and not td and (
                (qa_asks and (REG_RE.search(text or "") or turn_slots(text, last_asked=last).get("phone")))
                or (qa_offer and is_yes(text) and len(low.split()) <= 6)):
            ins = True
            text = text + " " + ("claim" if re.search(r"bodyshop|body shop|surveyor|claim status|claim number|claim ke liye|for (?:the|your) claim", last, _I)
                                 else "renewal" if re.search(r"renew\w*|ncb|pichli policy|quote", last, _I) else "")
        if ins:
            td = svc = False
        if not (td or svc or ins) and is_yes(text) and len(low.split()) <= 6:
            if re.search(r"callback book kar doon|claim karna hai\?|callback from the (?:insurance|bodyshop)|a claim\?", last, _I) and re.search(r"insurance|claim|bodyshop|policy", last, _I):
                ins = True
                # the type the answer was about: "renewal quote" / "bodyshop advisor" (claim) / a new policy; the premium
                # and general answers leave it open (their "no-claim bonus" is not a claim)
                text = ("claim" if re.search(r"bodyshop advisor ka callback|callback from the bodyshop advisor", last, _I)
                        else "renewal" if re.search(r"renewal quote", last, _I)
                        else "claim" if re.search(r"bodyshop advisor", last, _I)
                        else "nayi policy" if re.search(r"nayi policy bhi|new policies too", last, _I) else "")
            # only an OFFER in the closing question counts: the greeting ("... car lene, test drive aur servicing mein
            # madad ... kya madad karoon?") followed by "haan bhej do" started a test drive (2026-12-09 calls eval)
            # 2026-12-12: the greeting itself asks "nayi car ..., test drive book ..., ya service aur insurance ...?": a MENU, so
            # a bare "haan" picks nothing in it
            elif all(re.search(w, _last_sentence(last), _I) for w in (r"test\s+drive", r"service", r"insurance")):
                pass
            elif re.search(r"test\s+drive", _last_sentence(last), _I) and _last_sentence(last).rstrip().endswith("?"):
                td = True
                models = models or [k for k in find_models(last)][:1]
                carry = _prev_user(s)
            elif re.search(r"service\s+book", _last_sentence(last), _I) and _last_sentence(last).rstrip().endswith("?"):
                svc = True
                carry = _prev_user(s)
        if not (td or svc or ins) and re.search(r"complaint senior team tak|manager khud aapko call|complaint to the senior team", last, _I) \
                and (turn_slots(text, last_asked=last).get("phone") or is_yes(text)):
            _start(st, "callback", [], text)
            st["why"] = ("complaint ke liye manager ka callback", "a manager's callback about your complaint")
            flow = "callback"
            slots0 = turn_slots(text, last_asked=last)
            if slots0.get("phone"):
                st["phone"] = slots0["phone"]
            st["step"] = _next_step(st)
            ack = _pick(en, f"Shukriya, number {spoken_phone(st['phone'])} note kar liya. ", f"Thanks, I've noted {spoken_phone(st['phone'])}. ") if st.get("phone") else ""
            return Reply("callback_" + st["step"], ack + _question(st, st["step"], en))
        # owner rule: a "haan" after an offer starts that flow. "...team se call karwa doon?" (offers, EMI, waiting, CSD,
        # on-road quote, registration status) went to the model, which said "note kar liya" with no number (2026-12-09)
        ls0 = _last_sentence(last)
        if (not (td or svc or ins) and is_yes(text) and not is_no(text) and len(low.split()) <= 6 and ls0.rstrip().endswith("?")
                and CALL_OFFER_RE.search(ls0)):
            _start(st, "callback", (st.get("last_models") or [])[:1], text)
            st["why"] = _callback_why(last)
            st["step"] = _next_step(st)
            return Reply("callback_" + st["step"], _question(st, st["step"], en))
        ph0 = turn_slots(text, last_asked=last).get("phone")
        if not (td or svc or ins) and ph0 and (re.search(r"mobile number|number (?:kya|bata|share|de)|contact number|aapka number|your (?:mobile )?number", last, _I)
                                               or CALL_OFFER_RE.search(_last_sentence(last))):     # rc62: "call back note karun?" -> "9876543210"
            kind0 = ("test_drive" if TD_RE.search(norm(last)) else
                     "insurance" if INSURANCE_RE.search(norm(last)) else
                     "service" if SERVICE_RE.search(norm(last)) or service_type(last) else "callback")
            _start(st, kind0, find_models(last)[:1], last)
            if kind0 == "callback":
                st["why"] = ("team se callback", "a callback from the team")
            st["phone"] = ph0
            st["step"] = _next_step(st)
            return Reply(f"{kind0}_{st['step']}", _pick(en, f"Shukriya, number {spoken_phone(ph0)} note kar liya. ",
                                                         f"Thanks, I've noted {spoken_phone(ph0)}. ") + _question(st, st["step"], en))
        # "Fortuner hai" / "Hyryder hai DL8CAB1234" in a service or insurance talk is the customer's own car: that
        # request starts with it, never the sales card and a test drive (service QA 2026-12-09 #6, s04 / s13 / i01)
        ctx_showroom = ""
        if (not (td or svc or ins) and models and st.get("ctx") in ("service", "insurance") and len(low.split()) <= 7
                and not PRICE_RE.search(low) and not FEATURES_ASK_RE.search(low) and not COMPARE_RE.search(low)
                and not (is_question(low) and not REG_RE.search(text or ""))):
            if st["ctx"] == "service":
                svc = True
                dl0 = _dealer_by_slug(st.get("last_dealer") or "")
                if dl0 and dl0["category"] in ("Service", "Bodyshop"):
                    ctx_showroom = _short_area(dl0["area"])
            else:
                ins = True
        if ins:
            _start(st, "insurance", models, text)
        elif td and not (asks and re.search(r"\b(kya|kaise|how|what|documents?|licen[cs]e|kitni\s+der|duration|free|charge)\b", low, _I)):
            _start(st, "test_drive", models, text)
        elif td:
            return Reply("td_info", _pick(en, "Test drive bilkul free hai ji, 15 se 30 minute ki hoti hai, bas apna original driving license saath laiyega. Kaunse model ki test drive book karun?",
                                          "The test drive is free and takes 15 to 30 minutes; just bring your original driving licence. Which model shall I book it for?"),
                         "/book-test-drive", "Book Test Drive")
        elif svc:
            _start(st, "service", models, text)
        else:
            r = _context_answer(st, text, low, models, en, _last_bot(s))
            if r is not None:
                return r
            # the car in context answers a follow-up that names none (sales QA 2026-12-09 #1); not in a service or
            # insurance conversation, where "price" is a service estimate and "Innova" is the customer's own car
            if (not models and ctx_models and st.get("ctx") not in ("service", "insurance") and len(low.split()) <= 14
                    and ctx_car_ask(low)):
                # the car's name goes in front so "VX ka price" finds the variant as "Crysta VX" would; the variant
                # the customer named with the car ("Hycross VX hybrid" -> "EMI kitni banegi") too, unless this turn names one
                pre = short_name(ctx_models[0])
                if not _variant_words(low) and not find_variant(pre + " " + text, ctx_models[0]) and not TOP_RE.search(low) \
                        and not BASE_RE.search(low):
                    v0 = find_variant(st.get("last_model_text") or "", ctx_models[0])
                    if v0:
                        pre += " " + v0[0]
                st["_ctx_prefix"] = pre
                # a bare "hybrid top model" is that variant's price (sales QA #2)
                ask = text + (" ka price" if (TOP_RE.search(low) or BASE_RE.search(low)) and not PRICE_RE.search(low)
                              and not any(rx.search(low) for rx in (MILEAGE_RE, SEAT_RE, ENGINE_RE, FEATURES_ASK_RE, COLOUR_RE, AIRBAG_RE))
                              and not EMI_RE.search(low) and not OFFER_RE.search(low) else "")
                r = info_answer(pre + " " + ask, en, ctx_models[:1])
                if r is not None and r.kind == "offers" and re.search(r"alag offer listed nahi|no separate offer", r.line, _I):
                    g = offers_answer([], en, text)      # this car has none: say so, then the offers there are
                    r = Reply("offers", _pick(en, f"{short_name(ctx_models[0])} par abhi website par alag offer listed nahi hai. ",
                                              f"The website lists no separate offer on the {short_name(ctx_models[0])}. ") + g.line, g.path, g.title)
                if r is not None and (r.kind in ("price_list", "lineup") or re.search(r"kaunse model|which model", r.line, _I)):
                    r = None
            if r is None:
                r = info_answer(text, en, models)
            if (r is None and not models and st.get("last_models") and FOLLOW_ATTR_RE.search(low) and not CTX_OTHER_CAR_RE.search(low)
                    and not COMPETITOR_RE.search(low) and len(low.split()) <= 12):
                r = info_answer(text, en, st["last_models"][:1])     # "aur iska boot space?" (2026-12-07 speed pass)
            if r:
                st["last_models"] = models or st.get("last_models", [])
            return r
        flow = st["flow"]
        # fall through: first step of the new flow. Every detail of this turn is taken; a flow started by "haan" to an
        # offer also takes what the customer said just before it (s50: "Fortuner DL1CAB9999 ki service kal Azadpur" ->
        # centre card -> "haan" lost the car, number, day and centre)
        if carry:
            _capture(st, carry, norm(carry), find_models(carry), "", None, False)
        _capture(st, text, low, models, last, None, asks)
        if flow == "service" and carry and not st.get("service") and service_type(carry):
            st["service"] = service_type(carry)
        if flow == "service" and ctx_showroom and not st.get("showroom"):
            st["showroom"] = ctx_showroom        # the centre whose card was just shown
        st.pop("_phone_fixed", None)
        if flow == "test_drive" and not st.get("model") and ctx_models:
            st["model"] = ctx_models[0]          # "test drive book karni hai" right after the Hyryder answer
        st["step"] = _next_step(st)
        # no "Ji zaroor" openers (QA 2026-12-09): the booking itself, then the one missing detail
        intro = (_pick(en, "Test drive ki booking request bana rahi hoon. ", "Booking a test drive. ") if flow == "test_drive"
                 else _pick(en, "Service ki booking request bana rahi hoon. ", "Booking a service. "))
        if flow == "service":
            intro = _service_intro(st, en) or intro
        if flow == "insurance":
            it = st.get("itype")
            intro = {"claim": _pick(en, "Claim mein poori madad hogi; gaadi Moti Nagar bodyshop par aati hai aur tie-up insurers ke saath repair cashless ho jaata hai. ",
                                    "We'll help with the claim; the car comes to our Moti Nagar bodyshop and with tie-up insurers the repair is cashless. "),
                     "renewal": _pick(en, "Renewal ka quote insurance desk bhej degi. ", "The insurance desk will send you a renewal quote. "),
                     "new": _pick(en, "Nayi policy ka quote insurance desk bhej degi. ", "The insurance desk will quote a new policy for you. ")
                     }.get(it, "")
        if flow == "test_drive" and st.get("model") and st["step"] != "model":
            where = _pick(en, f", {st['showroom']} showroom", f" at the {st['showroom']} showroom") if st.get("showroom") else ""
            intro = _pick(en, f"{short_name(st['model'])} ki test drive{where} ki booking request bana rahi hoon. ",
                          f"Booking a test drive of the {short_name(st['model'])}{where}. ")
        elif flow == "test_drive" and st.get("showroom"):
            intro = _pick(en, f"{st['showroom']} showroom mein test drive ho jaayegi. ", f"Sure, a test drive at the {st['showroom']} showroom. ")
        path = {"test_drive": ("/book-test-drive", "Book Test Drive"), "insurance": ("/insurance", "Insurance")}.get(
            flow, ("/service", "Toyota Car Services"))
        return Reply(f"{flow}_start", intro + _question(st, st["step"], en), *path)

    # ---- inside a flow
    step = st.get("step")
    if CANCEL_RE.search(low) and not (step == "confirm" and is_yes(text)):
        _reset(st)
        return Reply("booking_cancel", _pick(en, "Theek hai ji, request cancel kar di. Kabhi bhi zaroorat ho toh bata dijiye.",
                                             "Alright, I've cancelled the request. Just tell me whenever you need us."))
    # "Thank you Neha, bahut help mili!" inside an open flow: a polite close and one short offer, not the step
    # question again (avatar run 2026-12-09). The request stays open: a detail given next still continues it.
    if (THANKS_RE.search(low) and len(low.split()) <= 10 and not re.search(r"\d{5,}", text or "")
            and not (step == "confirm" and is_yes(text))):
        what = {"service": "service booking", "insurance": "insurance request", "test_drive": "test drive booking", "new_car": "gaadi ki request",
                "callback": "callback request", "brochure": "brochure request"}.get(st.get("flow"), "request")
        return Reply("thanks_close", _pick(en, f"Aapka swagat hai! Aapki {what} abhi adhoori hai; jab chahein baaki detail bata dijiye, main aage bhej dungi.",
                                           f"You're welcome! Your {what} isn't complete yet; share the remaining details whenever you like and I'll send it on."))
    if step == "confirm" and st["flow"] == "brochure":
        if is_yes(text) and not is_no(text):
            return _send_brochure(s, st, en)
        if is_no(text) and not turn_slots(text, last_asked=last).get("phone"):
            st.pop("phone", None)
            st["step"] = "phone"
            return Reply("brochure_fix", _pick(en, "Koi baat nahi ji. Number galat hai toh sahi WhatsApp number bata dijiye; warna screen par diye button se brochure khud le sakte hain.",
                                               "No problem. If the number is wrong, tell me the right WhatsApp number; or just use the button on the screen."),
                         actions=brochure_actions(st.get("model")))
    if step == "confirm":
        if _confirm_yes(text, last, models):
            return _filed(s, st, en)
        if is_no(text) or not (turn_slots(text, last_asked=last).get("phone") or models):
            if is_no(text) and not models and not turn_slots(text, last_asked=last).get("phone") and not _showroom(text):
                st["step"] = "fix"
                return Reply("booking_fix", _pick(en, "Koi baat nahi. Bataiye, kya badalna hai: model, number, naam ya time?",
                                                  "No problem. What should I change: the model, number, name or time?"))

    # an amount in lakh is a budget, never a slot time (owner 2026-12-07); every detail of the turn, any order (_capture)
    # "Glanza ka mileage" / "Fortuner ki price" in the middle of a booking: answer it, then the booking's own question again; the car
    # asked about is not the car being booked (2026-12-15)
    if (models and len(low.split()) <= 8 and not SERVICE_RE.search(low) and not TD_RE.search(low) and not INSURANCE_RE.search(low)
            and not re.search(r"\d{4}", low) and any(rx.search(low) for rx in (MILEAGE_RE, PRICE_STRONG_RE, AIRBAG_RE, FEATURES_ASK_RE, COLOUR_RE))):
        side = info_answer(text, en, models, in_flow=True)
        if side:
            return Reply(side.kind, first_sentences(side.line, 1).rstrip() + " " + _question(st, step or _next_step(st), en), side.path, side.title)
    got = _capture(st, text, low, models, last, step, asks)

    want = flow_intent(text, last) if set(got) <= {"model", "reg"} else ""
    if want and want != st["flow"]:
        reg = st.get("reg") if "reg" in got else ""        # "insurance renew karna hai DL8CAB1234" in a service booking (2026-12-16)
        _start(st, want, models or (st.get("flow") == "new_car" and st.get("model") and [st["model"]]) or [], text)
        if reg and want in ("service", "insurance"):
            st["reg"] = reg
        st["step"] = _next_step(st)
        lead = {"insurance": (_pick(en, "Claim mein poori madad hogi; gaadi Moti Nagar bodyshop par aati hai aur tie-up insurers ke saath repair cashless ho jaata hai. ",
                                    "We'll help with the claim; the car comes to our Moti Nagar bodyshop and with tie-up insurers the repair is cashless. ")
                              if st.get("itype") == "claim" else
                              _pick(en, "Ab insurance ki baat karte hain. ", "Now, the insurance. ")),
                "test_drive": _pick(en, "Test drive ki booking request bana rahi hoon. ", "Booking a test drive. "),
                "service": _service_intro(st, en) or _pick(en, "Service ki booking request bana rahi hoon. ", "Booking a service. ")}[want]
        path = {"test_drive": ("/book-test-drive", "Book Test Drive"), "insurance": ("/insurance", "Insurance")}.get(want, ("/service", "Toyota Car Services"))
        return Reply(f"{want}_start", lead + _question(st, st["step"], en), *path)
    if st["flow"] in _NEEDS and SUBMIT_RE.search(low) and not is_no(text) and not asks:
        st["quick"] = True
        got = got or ["quick"]
    if st.get("quick") and got and _next_step(st) == "confirm":
        return _filed(s, st, en)
    if not got:
        if step == "phone" and REFUSE_PHONE_RE.search(low):
            _reset(st)
            return Reply("phone_refused", _pick(en, "Koi baat nahi ji, number dena zaroori nahi hai. Aap jab chahein 96431 01006 par call ya WhatsApp kar sakte hain. Aur kuch madad karun?",
                                                "No problem, you don't have to share your number. You can call or WhatsApp 96431 01006 anytime. Anything else?"))
        # 2026-12-16 thirty minute test: "hybrid gaadi kaunsi hai", "sabse sasti Toyota", "kon kon si car hai" inside an open request got the
        # request's question five times running. A question about the range is answered; the request waits and is asked for at most twice.
        if not (step == "service" and re.search(r"\bservic|सर्विस", low, _I)) and (superlative(text) or wants_lineup(text, []) or (
                not models and (re.search(r"\b[5-8]\s*-?\s*seater\b", low) or FUEL_RE.search(low)) and (asks or CARS_ASK_RE.search(low)))):
            side = info_answer(text, en, [])
            if side and side.line:
                st["aside"] = st.get("aside", 0) + 1
                more = " " + _question(st, step or _next_step(st), en) if st["aside"] <= 2 and step != "confirm" else ""
                return Reply(side.kind, first_sentences(side.line, 2 if more else 3).rstrip() + more, side.path, side.title, actions=side.actions)
        # "koi aur option hai?" at the service-type question: the site's list, not a car recommendation
        if step == "service" and re.search(r"\b(?:options?|aur\s+kya|kya\s+kya|kaun\s*kaun|kaunsi\s+services?)\b|विकल्प|ऑप्शन", low, _I):
            side = services_list_answer(en, True)
        else:
            side = info_answer(text, en, models or ([st["model"]] if st.get("model") else []), in_flow=True)
        if side and side.kind == "reco_ask" and st["flow"] not in ("test_drive", "new_car"):
            side = None
        # "kitna lagega" inside a service / insurance request is that job's cost, never the new-car price list (s31)
        if side and side.kind in ("price_list", "price") and st["flow"] in ("service", "insurance") and not find_models(text):
            body = st.get("service") and _SERVICE_KEY_BY_NAME.get(st["service"][0]) == "body_paint"
            side = Reply("service_price", _pick(en, "Exact estimate gaadi dekh kar " + ("body shop" if body else "service advisor") + " deta hai; kaam aur model par depend karta hai.",
                                                "The exact estimate comes after the " + ("body shop" if body else "service advisor") + " sees the car; it depends on the job and the model."),
                         "/service", "Toyota Car Services")
        if side and side.kind not in ("model",):
            st["step"] = _next_step(st) if step != "fix" else "confirm"
            q = _question(st, st["step"], en)
            if side.kind == "services_list" and st["step"] == "service":   # the list was just read out: don't read it twice
                return Reply(side.kind, side.line + _pick(en, " Inmein se kaunsi service chahiye?", " Which of these do you need?"),
                             side.path, side.title, actions=side.actions)
            return Reply(side.kind, first_sentences(side.line, 2 if not side.line.rstrip().endswith("?") else 1).rstrip() + " " + q,
                         side.path, side.title, actions=side.actions)
        if step == "phone" and len(re.findall(r"\d", text or "")) >= 5:     # "3 saal ka chahiye" is no bad number (i17)
            return Reply("phone_again", _pick(en, "Mobile number 10 digit ka bata dijiye, jaise 98123 45678.", "Please share a 10-digit mobile number."))
        if asks or len(low.split()) > 6:
            return None        # the model answers; the step question follows (step_question)
        return Reply("step_again", _question(st, step or _next_step(st), en))

    st["step"] = _next_step(st)
    ack = ""
    if "phone" in got and st.pop("_phone_fixed", None):
        ack = _pick(en, f"Number theek kar diya, {spoken_phone(st['phone'])}. ", f"Corrected the number to {spoken_phone(st['phone'])}. ")
        if st["step"] == "confirm":
            ack = ""                              # the read-back says the new number
    elif "phone" in got and st["step"] != "confirm":
        ack = _pick(en, f"Shukriya, number {spoken_phone(st['phone'])} note kar liya. ", f"Thanks, I've noted {spoken_phone(st['phone'])}. ")
    elif "name" in got and st["step"] != "confirm":
        ack = _pick(en, f"Shukriya {st['name']} ji. ", f"Thank you, {st['name']}. ")
    elif "model" in got and st["step"] != "confirm" and st["flow"] in ("test_drive", "new_car"):
        ack = _pick(en, f"{short_name(st['model'])}, bahut badhiya choice. ", f"The {short_name(st['model'])}, great choice. ")
    elif "reg" in got and st["step"] != "confirm" and st.get("reg") != "-":
        ack = _pick(en, f"Gaadi number {st['reg']} note kar liya. ", f"Noted the car number {st['reg']}. ")
    elif "itype" in got and st["step"] != "confirm":
        ack = _pick(en, f"Ji, {INS_TYPES[st['itype']][0]}. ", f"Sure, {INS_TYPES[st['itype']][1]}. ")
    elif "service" in got and st["step"] != "confirm":
        ack = _pick(en, f"Ji, {st['service'][0]}. ", f"Sure, {st['service'][1]}. ")
    path = ("", "")
    if st["flow"] == "brochure" and st["step"] == "confirm":
        return Reply("brochure_confirm", _question(st, "confirm", en), actions=brochure_actions(st.get("model")))
    if "model" in got and st["flow"] == "test_drive":
        path = (f"/vehicle/{st['model']}", data().by_key[st["model"]]["name"])
    return Reply(f"{st['flow']}_{st['step']}", ack + _question(st, st["step"], en), *path)
