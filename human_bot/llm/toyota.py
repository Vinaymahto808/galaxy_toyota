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
class Data:
    def __init__(self, folder: Path = DATA) -> None:
        L = lambda n: json.loads((folder / f"{n}.json").read_text(encoding="utf-8"))  # noqa: E731
        self.models = L("models")
        self.by_key = {m["model_key"]: m for m in self.models}
        self.variants = L("variants")
        self.prices = {(p["model_key"], p["variant_key"]): p for p in L("pricing")}
        self.offers = [o for o in L("offers") if o.get("business_unit", "galaxy_toyota") == "galaxy_toyota"]
        self.dealers = [d for d in L("dealers") if d.get("active", True)]
        self.emi = (L("emi_config") or [{}])[0]
        self.bu = (L("business_units") or [{}])[0]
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
PRICE_RE = re.compile(r"\b(price|prices|prise|pricing|kimat|keemat|qeemat|kimmat|daam|dam|rate|cost|costs|kitne\s+(?:ka|ki|ke|mein|me|tak)|"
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
OFFER_RE = re.compile(r"\b(offers?|discount\w*|schemes?|deals?|cashback|chhoot|chhut|benefit\w*)\b|ऑफर|छूट|डिस्काउंट", _I)
TD_RE = re.compile(r"\btest\s*-?\s*driv\w*|\btestdrive\b|टेस्ट\s*ड्राइव|\bdrive\s+kar(?:ke|na|ni|\s+ke)\s+(?:dekh\w*|hai)", _I)
SERVICE_RE = re.compile(r"\b(servic\w*|sarvis\w*|maintenance|repair\w*|denting|dent|painting|paint|scratch\w*|detailing|"
                        r"polish\w*|t-?\s?gloss|ceramic|coating|wash\w*|oil\s+change|express\s+service|bodyshop|body\s+shop|"
                        r"alignment|balancing|wheel\s+balanc\w*|tyre\s+rotation|brake\s+pad\w*|clutch\s+plate|ac\s+gas|"
                        r"battery\s+(?:change|replace\w*|check)|inspection|check-?\s?up|clean\w*|safai|saaf|dhulai|interior\s+clean\w*)\b|सर्विस|रिपेयर|डेंटिंग|अलाइनमेंट", _I)
BOOK_RE = re.compile(r"\b(book\w*|appointment|slot|schedul\w*|karwa\w*|karva\w*|karana|karani|kara\s+do|karna\s+(?:hai|h)|karni\s+(?:hai|h)|"
                     r"chahiye|chahte|chahti|want|need|kar\s+do|kardo|kar\s+dijiye|lena\s+hai|leni\s+hai)\b|बुक|करवा|कराना|करानी|चाहिए", _I)
LOC_RE = re.compile(r"\b(showrooms?|shoroom|address|addres|kahan|kahaan|kaha|kidhar|where|locations?|located|branch\w*|near\w*|paas|"
                    r"nazdeek|najdeek|kareeb|workshops?|service\s+cent(?:er|re)s?|dealers?(?:hip)?|outlets?)\b|शोरूम|कहाँ|कहां|पता|वर्कशॉप", _I)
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
LINEUP_RE = re.compile(r"\b(kaun\s*kaun|konsi\s+konsi|kaunsi\s+kaunsi|kya\s+kya\s+(?:cars?|gaadi\w*|models?)|which\s+(?:all\s+)?(?:cars|models)|"
                       r"all\s+(?:cars|models)|(?:cars|models|gaadiyan|gaadiya)\s+(?:hain|available|milti)|line-?up|models?\s+(?:batao|bataiye|list))\b|"
                       r"कौन\s*कौन|मॉडल्स|गाड़ियाँ", _I)
CONTACT_RE = re.compile(r"\b(contact|phone\s+(?:number|no)|mobile\s+number\s+(?:do|dijiye|bata\w*)|number\s+(?:do|dijiye|batao|bataiye|chahiye)|"
                        r"helpline|customer\s+care|email|e-mail|mail\s+id|whatsapp\s+number|call\s+kaise)\b", _I)
WAIT_RE = re.compile(r"\b(waiting|wait\s+period|delivery|kab\s+tak\s+mil\w*|kitne\s+din\s+mein\s+mil\w*|stock\s+mein|available\s+hai)\b|डिलीवरी|वेटिंग|कब\s*तक\s*मिल|कितने\s*दिन\s*में\s*मिल|available\s*है|स्टॉक|in\s+stock", _I)
MILEAGE_RE = re.compile(r"\b(mileage|milage|average|avg|kitna\s+(?:chalti|deti|chalegi)|km\s*pl|fuel\s+efficien\w*|range)\b|माइलेज|एवरेज", _I)
SEAT_RE = re.compile(r"\b(seat\w*|seater|kitne\s+log|family\s+ke\s+liye)\b|सीट", _I)
AIRBAG_RE = re.compile(r"\b(airbags?|safety\s+features?|ncap|safety\s+rating)\b|एयरबैग", _I)
ENGINE_RE = re.compile(r"\b(engine|cc|power|bhp|torque)\b|इंजन", _I)
FUEL_RE = re.compile(r"\b(petrol|diesel|cng|hybrid|electric|ev|fuel\s+type)\b|पेट्रोल|डीजल|हाइब्रिड", _I)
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
CANCEL_RE = re.compile(r"\b(cancel\w*|rehne\s+do|rahne\s+do|chhod\w*|mat\s+karo|nahi\s+chahiye|not\s+interested|forget\s+it|don'?t\s+(?:book|want))\b|कैंसल|रहने\s*दो", _I)
REFUSE_PHONE_RE = re.compile(r"\b(nahi\s+(?:dena|dunga|dungi|doonga|bataunga|batana)|number\s+nahi|don'?t\s+want\s+to\s+share|no\s+number|"
                             r"rather\s+not)\b", _I)
OFFTOPIC_RE = re.compile(r"\b(pizza|burger|biryani|zomato|swiggy|movie|film|flight\s+ticket|train\s+ticket|hotel\s+book\w*|"
                         r"capital\s+of|homework|bitcoin|lottery)\b", _I)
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
    tail = " ".join(_pg.DEVA_WORDS.get(w, "_") for w in words) if words else ""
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


def find_variant(text: str, key: str) -> tuple[str, int] | None:
    low = norm(text).replace("(", " ( ").replace(")", " ) ")
    best, best_n = None, 0
    for name, price in data().model_prices(key):
        toks = [t for t in re.findall(r"[a-z0-9+]+", name.lower().replace("(", " ").replace(")", " ")) if t not in ("petrol",)]
        if not toks or len(name) > 40:
            continue
        if len(toks) == 1 and len(toks[0]) <= 2:
            alias_re = "|".join(re.escape(a) for a, k in data().aliases if k == key and not re.search(r"[ऀ-ॿ]", a))
            ok = re.search(rf"(?:{alias_re})\s+{re.escape(toks[0])}(?![a-z0-9+])|(?<![a-z0-9]){re.escape(toks[0])}\s+variant", low)
        else:
            ok = all(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", low) for t in toks)
        if ok and len(toks) > best_n:
            best, best_n = (name, price), len(toks)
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
        lead = _pick(en, "On-road price mein ex-showroom ke upar RTO registration, insurance aur baaki charges judte hain, jo variant aur aapke documents par depend karte hain, isliye exact on-road quote sales team deti hai.",
                     "The on-road price adds RTO registration, insurance and other charges to the ex-showroom price, so the sales team gives the exact on-road quote.")
        if models:
            lo, hi = d.range_of(models[0])
            lead += " " + _pick(en, f"{short_name(models[0])} ki ex-showroom Delhi price {rupees(lo, en)} se shuru hoti hai.",
                                f"The {short_name(models[0])} starts at {rupees(lo, en)} ex-showroom Delhi.")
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
        if not v and len(d.model_prices(k)) > 1:
            # "Taisor ka top model price" / "base model kitne ka" (2026-12-07 route probe: got the whole range)
            low = norm(text)
            ps = d.model_prices(k)
            if TOP_RE.search(low):
                v = max(ps, key=lambda x: x[1])
            elif BASE_RE.search(low):
                v = min(ps, key=lambda x: x[1])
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


def emi_amount(principal: float, rate_pct: float, years: int) -> int:
    r, n = rate_pct / 1200.0, years * 12
    e = principal * r * (1 + r) ** n / ((1 + r) ** n - 1) if r else principal / n
    return int(round(e / 100.0) * 100)


def emi_answer(text: str, models: list[str], en: bool) -> Reply:
    d, cfg = data(), data().emi
    rate = float(cfg.get("default_rate") or 7.7)
    dp = float(cfg.get("min_down_payment_pct") or 10.0)
    years = int(cfg.get("default_tenure_years") or 5)
    low = norm(text)
    ym = YEARS_RE.search(low)
    if ym and 1 <= int(ym.group(1)) <= 7:
        years = int(ym.group(1))
    bm = BUDGET_RE.search(low)
    if models or bm:
        if models:
            k = models[0]
            v = find_variant(text, k)
            price, label = (v[1], f"{short_name(k)} {v[0]}") if v else (d.range_of(k)[0], f"{short_name(k)} ({_pick(en, 'base variant', 'base variant')})")
            loan = price * (1 - dp / 100)
            basis = _pick(en, f"{label} ki ex-showroom price {rupees(price, en)} par, {dp:g}% down payment ke saath",
                          f"On the {label} at {rupees(price, en)} ex-showroom, with {dp:g}% down payment")
        else:
            loan = float(bm.group(1)) * 100_000
            basis = _pick(en, f"{rupees(int(loan), en)} ke loan par", f"On a loan of {rupees(int(loan), en)}")
        e = emi_amount(loan, rate, years)
        line = _pick(en, f"{basis}, {years} saal ke liye aur {rate:g}% ke starting rate par EMI lagbhag {e:,} rupees mahina banti hai. Yeh sirf andaaza hai; actual rate bank aur aapke CIBIL score par depend karta hai. Main finance team se exact EMI ke liye call karwa doon?",
                     f"{basis}, over {years} years at the starting rate of {rate:g}%, the EMI comes to about {e:,} rupees a month. That's an estimate; the actual rate depends on the bank and your CIBIL score. Shall I have the finance team call you with the exact EMI?")
        return Reply("emi", line, "/finance", "Finance")
    line = _pick(en, f"Ji, car loan 20 se zyada banks ke saath ho jaata hai, website ke hisaab se rate {rate:g}% se shuru hota hai, down payment {dp:g}% se, aur tenure 7 saal tak. Kaunse model ki EMI calculate karun?",
                 f"We work with 20+ banks; per the website, rates start at {rate:g}%, down payment from {dp:g}%, and tenure up to 7 years. Which model should I calculate the EMI for?")
    return Reply("emi", line, "/finance", "Finance")


def offers_answer(models: list[str], en: bool) -> Reply:
    d = data()
    rel = [o for o in d.offers if not models or o.get("model_key") in models]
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
        terms = "; ".join((o.get("terms") or [])[:2])
        return (f"{name} par {terms}", f"{terms} on the {name}")

    seen, uniq = set(), []
    for o in sorted(rel, key=lambda o: -(o.get("max_benefit_inr") or 0)):
        if o.get("model_key") not in seen:
            seen.add(o.get("model_key"))
            uniq.append(o)
    parts = [one(o) for o in uniq[:4]]
    hi = "Website par abhi yeh offers dikh rahe hain, rupees mein: " + ", ".join(p[0] for p in parts) + ", T&C apply."
    eng = "The website currently lists these benefits, in rupees: " + ", ".join(p[1] for p in parts) + ", T&C apply."
    line = _pick(en, hi + " Offer ki validity aur aapke liye exact benefit sales team confirm karegi; main team se call karwa doon?",
                 eng + " The sales team will confirm validity and your exact benefit; shall I have them call you?")
    return Reply("offers", line, "/offers", "Offers")


def _dealer(area: str, prefer: str) -> dict | None:
    ds = [d for d in data().dealers if d["area"] == area]
    if not ds:
        return None
    order = {"service": ["Service", "Bodyshop", "Sales", "UsedCars"], "used": ["UsedCars", "Sales", "Service"],
             "body": ["Bodyshop", "Service", "Sales"]}.get(prefer, ["Sales", "Service", "UsedCars", "Bodyshop"])
    return sorted(ds, key=lambda d: order.index(d["category"]) if d["category"] in order else 9)[0]


def _prefer(text: str) -> str:
    low = norm(text)
    if re.search(r"\b(body\s*shop|bodyshop|denting|painting|accident)\b", low):
        return "body"
    if re.search(r"\b(servic\w*|workshop|repair|service\s+cent\w*)\b|सर्विस|वर्कशॉप", low):
        return "service"
    if EXCHANGE_RE.search(low):
        return "used"
    return "sales"


def dealer_line(d: dict, en: bool, hours: bool = True) -> str:
    kind = {"Sales": ("showroom", "showroom"), "Service": ("service centre", "service centre"),
            "UsedCars": ("U-Trust used car outlet", "U-Trust used car outlet"), "Bodyshop": ("bodyshop", "bodyshop")}[d["category"]]
    d = {**d, "address": re.sub(r"\b(No|Rd|St|Opp)\.", r"\1", d.get("address", ""))}
    hrs = d.get("hours", "").replace("–", "to").replace("AM", "am").replace("PM", "pm")
    if en:
        s = f"Our {d['area']} {kind[1]} is at {d['address']}, {d['city']} {d.get('pincode') or ''}".strip() + "."
        if hours:
            s += f" Timings {hrs}, phone {spoken_phone(d['phones'][0])}."
    else:
        s = f"Hamara {d['area']} {kind[0]} {d['address']}, {d['city']} {d.get('pincode') or ''}".strip() + " par hai."
        if hours:
            s += f" Timing {hrs}, phone {spoken_phone(d['phones'][0])}."
    return s


def location_answer(text: str, en: bool, timing: bool = False) -> Reply:
    d = data()
    pref = _prefer(text)
    hit = find_area(text)
    if hit:
        area, exact = hit
        if exact:
            dl = _dealer(area, pref)
            if dl:
                return Reply("location", dealer_line(dl, en) + " " + _pick(en, "Aur kuch madad karun, jaise test drive ya service booking?",
                                                                          "Can I help with a test drive or service booking?"),
                             f"/locations/{dl['slug']}", dl["name"])
        else:
            sales, svc = NEAR[area]
            dl = _dealer(svc if pref in ("service", "body") else sales, pref)
            if dl:
                lead = _pick(en, f"{area.title()} ke sabse paas hamara {dl['area']} wala outlet padega.",
                             f"Closest to {area.title()} is our {dl['area']} outlet.")
                return Reply("location", lead + " " + dealer_line(dl, en), f"/locations/{dl['slug']}", dl["name"])
    if timing and pref in ("service", "body"):
        return Reply("timing", _pick(
            en, "Hamare service centres Moti Nagar, Azadpur aur Okhla mein subah 8:30 se shaam 7:30 tak khulte hain, Narela subah 9:30 se shaam 7:30 tak. Aap kis area se hain, ya service book kar doon?",
            "Our service centres in Moti Nagar, Azadpur and Okhla are open 8:30 am to 7:30 pm, and Narela 9:30 am to 7:30 pm. Which area are you in, or shall I book a service?"),
            "/locations", "Our Locations")
    if timing:
        return Reply("timing", _pick(
            en, "Hamare showrooms subah 9:30 se shaam 7:30 tak khule rehte hain, Dwarka, Gokalpuri aur Mundka shaam 7 baje tak, aur website ke hisaab se saaton din. Service centres subah 8:30 se shaam 7:30 tak khulte hain. Kis area ka showroom ya service centre dekh rahe hain?",
            "Our showrooms are open 9:30 am to 7:30 pm, Dwarka, Gokalpuri and Mundka till 7 pm, all days of the week per the website. Service centres open 8:30 am to 7:30 pm. Which area are you looking at?"),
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


def insurance_answer(text: str, en: bool) -> Reply:
    """What Galaxy Toyota's insurance desk does (GT calls, calls_work/TOP_INTENTS.md insurance section): renewal
    quotations, new policies with several insurers, accident claims at the Moti Nagar bodyshop (surveyor, cashless with
    tie-up insurers). No premium is ever quoted: it depends on IDV, NCB and add-ons. Ends with the callback offer;
    a "haan" starts the insurance request (type -> mobile -> name -> read-back)."""
    low = norm(text)
    t = insurance_type(text)
    if DOCS_RE.search(low):
        line = _pick(en, "Insurance renewal ke liye pichhli policy ki copy aur gaadi ki RC chahiye, aur claim ke liye policy, RC aur driving license. Nayi gaadi ki policy on-road ke saath hi ho jaati hai. Main insurance desk se callback book kar doon?",
                     "For a renewal we need the previous policy copy and the RC; for a claim the policy, RC and driving licence. A new car's policy is done with the on-road paperwork. Shall I book a callback from the insurance desk?")
    elif INSURER_RE.search(low) and t != "claim":
        line = _pick(en, "Ji, hamari insurance desk kai insurance companies ke saath kaam karti hai, jaise ICICI, HDFC aur Go Digit, toh aapki abhi wali company ke saath renewal bhi ho jaata hai aur doosri company ka quote bhi mil jaata hai. Main renewal quote ke liye callback book kar doon?",
                     "Our insurance desk works with several insurers such as ICICI, HDFC and Go Digit, so we can renew with your current company or quote another. Shall I book a callback for a renewal quote?")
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
        line = _pick(en, "Ji, nayi policy bhi hum karwa dete hain: nayi Toyota ke saath Toyota Protect insurance on-road price mein judta hai, aur purani gaadi ke liye insurance desk alag-alag insurers ka quote deti hai. Main insurance desk se callback book kar doon?",
                     "Yes, we do new policies too: a new Toyota comes with Toyota Protect insurance in the on-road price, and for an existing car the insurance desk quotes several insurers. Shall I book a callback from the insurance desk?")
    else:
        line = _pick(en, "Ji, Galaxy Toyota mein insurance ka poora kaam hota hai: purani policy ka renewal, nayi policy, aur accident claim hamare Moti Nagar bodyshop par cashless. Aapko renewal karwana hai, nayi policy chahiye, ya claim karna hai?",
                     "Yes, Galaxy Toyota handles insurance end to end: renewals, new policies, and cashless accident claims at our Moti Nagar bodyshop. Do you need a renewal, a new policy, or a claim?")
    return Reply("insurance", line, "/insurance", "Insurance")


def exchange_answer(en: bool) -> Reply:
    return Reply("exchange", _pick(
        en, "Haan ji, exchange bilkul hota hai. Toyota U-Trust aapki purani gaadi ka free evaluation ghar par ya showroom par karta hai, price transparent hoti hai aur RC transfer mein bhi help milti hai; exchange bonus sales team batayegi. Aapki abhi kaunsi gaadi hai?",
        "Yes, we do exchanges. Toyota U-Trust gives your old car a free evaluation at home or at the showroom, with transparent pricing and RC transfer help; the sales team will tell you the exchange bonus. Which car do you have now?"),
        "/u-trust", "Toyota U-Trust")


def lineup_answer(en: bool) -> Reply:
    names = [short_name(m["model_key"]) for m in data().models]
    return Reply("lineup", _pick(
        en, f"Galaxy Toyota mein {len(names)} models hain: {', '.join(names[:-1])} aur {names[-1]}. Aapka budget aur family size bata dijiye, main do sahi options suggest karti hoon.",
        f"Galaxy Toyota has {len(names)} models: {', '.join(names[:-1])} and {names[-1]}. Tell me your budget and family size and I'll suggest two good options."),
        "/", "Home")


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
    parts = [_pick(en, f"{short_name(k)} {rupees(p, en)} se", f"the {short_name(k)} from {rupees(p, en)}") for p, k in fit[:3]]
    band = f"{money(int(lo))} se {money(int(hi))}" if not en else f"{money(int(lo))} to {money(int(hi))}"
    return Reply("budget", _pick(en, f"{band} ke budget mein ex-showroom ke hisaab se " + ", ".join(parts) + " milti hai. Family ke liye chahiye ya daily drive ke liye?",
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


def model_facts(text: str, k: str, en: bool) -> Reply:
    m = data().by_key[k]
    low = norm(text)
    nm = short_name(k)
    if MILEAGE_RE.search(low):
        mil = spoken_spec(m.get('mileage_text')).replace("(ARAI)", "").strip()
        if "electric" in (m.get("fuel_types") or []):
            body = _pick(en, f"{nm} electric hai, aur iski certified range ek full charge par {mil} hai.",
                         f"The {nm} is electric, with a certified range of {mil} on a full charge.")
        else:
            body = _pick(en, f"{nm} ki company-certified mileage {mil} hai.", f"The {nm}'s certified mileage is {mil}.")
    elif SEAT_RE.search(low):
        body = _pick(en, f"{nm} {m.get('seating_capacity')}-seater {m.get('body_type')} hai.", f"The {nm} is a {m.get('seating_capacity')}-seater {m.get('body_type')}.")
    elif AIRBAG_RE.search(low) and m.get("airbags"):
        body = _pick(en, f"{nm} mein {m['airbags']} airbags milte hain.", f"The {nm} comes with {m['airbags']} airbags.")
    elif ENGINE_RE.search(low):
        body = _pick(en, f"{nm} mein {spoken_spec(m.get('engine_text'))} engine hai.", f"The {nm} has a {spoken_spec(m.get('engine_text'))} engine.")
        pw, tq = _power_torque(k)
        pw, tq = _first_figure(pw, "PS") or _first_figure(pw, "kW"), _first_figure(tq, "Nm")
        if pw or tq:
            both = " aur ".join(x for x in (pw and f"{pw} power", tq and f"{tq} torque") if x)
            both_en = " and ".join(x for x in (pw and f"{pw} of power", tq and f"{tq} of torque") if x)
            body += " " + _pick(en, f"Website ke hisaab se {both} milta hai.", f"Per the website it makes {both_en}.")
    elif TRANS_RE.search(low):
        body = _pick(en, f"{nm} ke gearbox options: {spoken_spec(m.get('transmission_text'))}.", f"The {nm} gearbox options: {spoken_spec(m.get('transmission_text'))}.")
    elif FUEL_RE.search(low):
        fuels = ", ".join(m.get("fuel_types") or [])
        body = _pick(en, f"{nm} {fuels} mein aati hai.", f"The {nm} comes in {fuels}.")
    else:
        lo, hi = data().range_of(k)
        fuels = " aur ".join(m.get("fuel_types") or []) if not en else " and ".join(m.get("fuel_types") or [])
        body = _pick(en, f"{m['name']} ek {m.get('seating_capacity')}-seater {m.get('body_type')} hai, {fuels} mein, aur iski ex-showroom Delhi price {rupees(lo, en)} se shuru hoti hai.",
                     f"The {m['name']} is a {m.get('seating_capacity')}-seater {m.get('body_type')} in {fuels}, starting at {rupees(lo, en)} ex-showroom Delhi.")
    return Reply("model", body + " " + _pick(en, "Test drive book karun?", "Shall I book a test drive?"), f"/vehicle/{k}", m["name"])


DURATION_RE = re.compile(r"\b(kitni\s+der|kitna\s+time|kitne\s+(?:ghante|ghanton)|how\s+long|time\s+lag\w*|kab\s+tak\s+(?:ho|ready|tayyar|milegi\s+gaadi\s+wapas))\b|"
                         r"कितनी\s*देर|कितना\s*टाइम|कितने\s*घंटे", _I)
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
        return Reply("brochure_which", _pick(en, "Ji zaroor! Kaunse model ka brochure chahiye, jaise Fortuner, Innova Hycross ya Hyryder? "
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
        hi = (f"Ji zaroor! {nm} ka brochure screen par 'WhatsApp par brochure paayein' button dabate hi Galaxy Toyota ke "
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
    if TD_RE.search(norm(text)):
        return Reply("docs", _pick(en, "Test drive ke liye bas apna original driving license saath laiyega. Kaunse model ki test drive book karun?",
                                   "For a test drive just bring your original driving licence. Which model shall I book?"), "/book-test-drive", "Book Test Drive")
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
VARIANTS_RE = re.compile(r"\b(variants?|varients?|veriants?|variyant\w*|varient\w*|trims?|grades?|versions?)\b|वेरिएंट|वैरिएंट|वेरियंट", _I)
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
                       r"kitni\s+safe|kitna\s+safe|safe\s+(?:hai|h|he)|how\s+safe|is\s+it\s+safe|safety|surakshit|suraksha)\b|\bsafe\s*\??\s*$|सेफ्टी|सुरक्षा|सेफ", _I)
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
                  ("turbo", r"\bturbo\b|टर्बो", r"\bTurbo\b"), ("4x4", r"4\s*x\s*4|4\s*by\s*4|\b4wd\b|four\s+wheel", r"4x4"),
                  ("4x2", r"4\s*x\s*2|4\s*by\s*2|\b2wd\b", r"4x2")]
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
    fu = _names_list(list(m.get("fuel_types") or []), en)
    return _pick(en, f"Waise {short_name(k)} {m.get('seating_capacity')}-seater {m.get('body_type')} hai, {fu} mein.",
                 f"For reference, the {short_name(k)} is a {m.get('seating_capacity')}-seater {m.get('body_type')} in {fu}.")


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
        fu_hi, fu_en = " aur ".join(m.get("fuel_types") or []), " and ".join(m.get("fuel_types") or [])
        gb = _gearbox_short(k, en)
        mil = best_mileage(k)[1]
        parts_hi.append(f"{short_name(k)} {rng}, {m.get('seating_capacity')}-seater {m.get('body_type')}, {fu_hi}"
                        + (f", {gb}" if gb else "") + (f", mileage {mil} tak" if mil and "range" not in mil else f", {mil}" if mil else ""))
        parts_en.append(f"the {short_name(k)} is {rng}, a {m.get('seating_capacity')}-seater {m.get('body_type')} in {fu_en}"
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
        return Reply("reco_ask", _pick(en, "Zaroor, main sahi gaadi suggest karti hoon. Bataiye, family ke liye chahiye, city ki daily drive ke liye ya highway ke liye, aur budget lagbhag kitna hai?",
                                       "Sure, I'll suggest the right car. Is it for the family, daily city driving or the highway, and what's your rough budget?"),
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
    bits = [f"{m['name']}: {m.get('seating_capacity')}-seater {m.get('body_type')}", "fuel " + "/".join(m.get("fuel_types") or []),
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
        short.append(f"{short_name(k)} {d.by_key[k].get('seating_capacity')}-seat {d.by_key[k].get('body_type')} "
                     + (money(lo) if lo == hi else f"{money(lo)}-{money(hi)}"))
    lines.append("- Other models (ex-showroom Delhi): " + "; ".join(short))
    return "\n".join(lines)


def _info_answer_one(text: str, en: bool, models: list[str], in_flow: bool = False) -> Reply | None:
    """A fixed answer from the data for an information question, or None."""
    low = norm(text)
    if is_brochure_ask(text):
        return brochure_answer(models, en)
    if OFFTOPIC_RE.search(low) and not models:
        return Reply("off_topic", _pick(en, "Yeh mera area nahi hai ji. Main Toyota cars, price, EMI, offers, test drive aur service mein poori madad kar sakti hoon; bataiye?",
                                        "That's outside what I can help with. I can help with Toyota cars, prices, EMI, offers, test drives and service."))
    if INSURANCE_RE.search(low) or (INS_CLAIM_RE.search(low) and not models and not SERVICE_RE.search(low)):
        return insurance_answer(text, en)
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
        return exchange_answer(en)
    if LINEUP_RE.search(low) and not models:
        return lineup_answer(en)
    money_q = bool(EMI_RE.search(low) or OFFER_RE.search(low) or WARRANTY_RE.search(low))
    # "Fortuner 4x4 kaunse variant mein hai": the variants that carry it, before the feature check says a bare "yes"
    if models and VARIANTS_RE.search(low) and not money_q and not COMPETITOR_RE.search(low):
        r = model_data_answer(text, low, models, en)
        if r:
            return r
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
        return Reply("complaint", _pick(en, "Mujhe sach mein afsos hai ji ki aapko pareshani hui. Main aapki complaint senior team tak pahuncha deti hoon, manager khud aapko call karenge. Aapka mobile number bata dijiye?",
                                        "I'm really sorry for the trouble. I'll take your complaint to the senior team and a manager will call you. Could you share your mobile number?"),
                     "/customer-support", "Customer Support")
    if WAIT_RE.search(low) and not PRICE_RE.search(low):
        return Reply("waiting", _pick(en, "Waiting period aur delivery model, variant aur colour par depend karti hai; current status sales team hi bata sakti hai. Aapka number share karein, team call karke bata degi?",
                                      "Waiting period and delivery depend on the model, variant and colour; the sales team will tell you the current status. Shall they call you?"))
    if EMI_RE.search(low):
        return emi_answer(text, models, en)
    if OFFER_RE.search(low):
        return offers_answer(models, en)
    if SERVICE_RE.search(low) and PRICE_RE.search(low):
        return Reply("service_price", _pick(en, "Service ka kharcha model, kilometres aur kaam par depend karta hai, isliye exact estimate service advisor gaadi dekh kar dete hain. Pre-paid service packages se 15 se 25 percent tak bachat hoti hai. Service book kar doon?",
                                            "Service cost depends on the model, kilometres and the work, so the service advisor gives the exact estimate. Pre-paid service packages save about 15 to 25 percent. Shall I book a service?"),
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
        return insurance_answer(text, en)
    if WARRANTY_RE.search(low):
        return warranty_answer(text, models, en)
    if TIME_RE.search(low) and (LOC_RE.search(low) or not models):
        return location_answer(text, en, timing=True)
    if LOC_RE.search(low) or (find_area(text) and not in_flow and not models):
        return location_answer(text, en)
    if CONTACT_RE.search(low):
        return contact_answer(en)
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
    if models and (MILEAGE_RE.search(low) or SEAT_RE.search(low) or AIRBAG_RE.search(low) or ENGINE_RE.search(low)
                   or TRANS_RE.search(low) or (FUEL_RE.search(low) and not FEEL_RE.search(low) and not DESCRIBE_RE.search(low)) or len(re.findall(r"\w+", text or "")) <= 3
                   or (len(re.findall(r"\w+", text or "")) <= 5 and "?" in (text or ""))   # "जैसे हां hybrider है?"
                   or (len(re.findall(r"\w+", text or "")) <= 7      # "Fortuner ke baare mein batao" (2026-12-04: got a vague model answer)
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


def info_answer(text: str, en: bool, models: list[str], in_flow: bool = False) -> Reply | None:
    """A fixed answer for an information question. Two questions in one message ("Fortuner ka price aur mileage?",
    "seats aur price", "mileage aur colours") get both answered (owner 2026-12-04: the mileage half was dropped):
    each clause is answered on its own with the same car, then the answers are joined, one closing question."""
    low = norm(text)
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
        return Reply("roadside", _pick(en, "Ji, Toyota roadside assistance aur towing arrange ho jaati hai; warranty period mein yeh generally cover hoti hai, uske baad charges lag sakte hain. Aapki gaadi abhi kahan hai, main team se callback karwa doon?",
                                       "Yes, Toyota roadside assistance and towing can be arranged; it's generally covered during the warranty period, after that charges may apply. Where is your car right now, shall I get the team to call you?"),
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
        n = short_name(models[0])
        return Reply("owner", _pick(en, f"Achha, aapke paas {n} hai. Bataiye, uski service, insurance ya kisi aur cheez mein madad chahiye?",
                                    f"Ah, you have a {n}. Tell me, do you need help with its service, insurance or something else?"))
    if WHICH_CAR_RE.search(low) and not models:
        return lineup_answer(en)
    if BOOK_RE.search(low) and re.search(r"\b(book\w*|appointment|slot)\b|बुक", low, _I) and not models and words <= 8:
        return Reply("book_which", _pick(en, "Ji zaroor! Booking kis cheez ki karni hai: test drive, service ya insurance?",
                                         "Sure! What would you like to book: a test drive, a service or insurance?"))
    return None


# --------------------------------------------------------------------------------------------- the flows
def state(s) -> dict:
    st = getattr(s, "tg", None)
    if st is None:
        st = {"flow": None, "step": None}
        s.tg = st
    return st


def _last_bot(s) -> str:
    return next((t.get("text", "") for t in reversed(getattr(s, "transcript", []) or []) if t.get("role") == "assistant"), "")


def _showroom(text: str) -> str:
    hit = find_area(text)
    if not hit:
        return ""
    area, exact = hit
    if not exact:
        area = NEAR[area][0]
    dl = _dealer(area, "sales")
    return dl["area"].replace(" Industrial Estate", "").replace(" District Centre", "") if dl else ""


def _next_step(st: dict) -> str:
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
        for k in ("service", "phone", "name"):
            if not st.get(k):
                return k
    return "confirm"


def _question(st: dict, step: str, en: bool) -> str:
    if st.get("flow") == "brochure" and step == "model":
        return _pick(en, "Kaunse model ka brochure chahiye?", "Which model's brochure would you like?")
    if st.get("flow") == "brochure" and step == "phone":
        return _pick(en, "Aapka WhatsApp number bata dijiye?", "What's your WhatsApp number?")
    if step == "model":
        return _pick(en, "Kaunse model ki test drive leni hai?", "Which model would you like to test drive?")
    if step == "service":
        # the site's categories (SERVICE_CATALOG, galaxytoyota.in/service), not a generic workshop list
        return _pick(en, "Kaunsi service chahiye? Jaise periodic service, 60 minute express service, general repair, "
                         "body aur paint, T-Gloss detailing, interior ya exterior beautification, ceramic ya underbody coating, "
                         "tyre aur battery check, ya Smiles annual maintenance plan?",
                     "Which service do you need? For example Scheduled Maintenance, the 60-minute Express Maintenance, "
                     "General Repair, Body and Paint, T-Gloss detailing, Interior or Exterior Beautification, ceramic or "
                     "underbody coating, tyre and battery checks, or the Smiles annual maintenance plan?")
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
    return _pick(en, f"Toh main note kar leti hoon: {svc_hi}{car}, number {ph}, naam {st.get('name')}. Main yeh request bhej doon?",
                 f"Let me note it: {svc_en}{car}, number {ph}, name {st.get('name')}. Shall I send this request?")


def step_question(s, en: bool) -> str:
    st = state(s)
    return _question(st, st["step"], en) if st.get("flow") and st.get("step") else ""


def _file(s, st: dict) -> dict:
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "session": getattr(s, "id", ""), "type": st["flow"],
           "model": st.get("model") and data().by_key[st["model"]]["name"], "service": st.get("service", ("",))[0] if st.get("service") else "",
           "insurance": st.get("itype", ""), "registration": st.get("reg", "") if st.get("reg") != "-" else "",
           "phone": st.get("phone"), "name": st.get("name"), "when": st.get("when", ""), "showroom": st.get("showroom", ""),
           "status": "new", **st.get("lead_extra", {})}
    try:
        LEADS.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, LEADS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as ex:
        print(f"[toyota] lead not written: {ex}", flush=True)
    return rec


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
    keep = {k: st.get(k) for k in ("phone", "name") if st.get(k)}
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


def flow_intent(text: str, last: str) -> str:
    """Which booking the turn asks for ("" if none): an insurance request ("insurance renew karwana hai", "claim karna
    hai"), a test drive, or a service. Used to start a flow, and to switch to another one mid-flow."""
    low = norm(text)
    asks = is_question(low) and not BOOK_RE.search(low)
    ins = bool(INSURANCE_RE.search(low) or (INS_CLAIM_RE.search(low) and re.search(r"\b(insu\w*|claim\w*|bima|beema)\b|बीमा|क्लेम", low, _I)))
    ins_q = bool(re.search(r"\?|\b(kya|kaise|kitna|kitne|kitni|kab|should|what|how|which)\b", low, _I))
    if ins and (BOOK_RE.search(low) or re.search(r"\b(renew\w*|renu\w*)\s+(?:karwa\w*|kara\w*|karna|karni|kar\s+do)", low, _I)) and not asks and not ins_q:
        return "insurance"
    if TD_RE.search(low) and not ins:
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


def turn(s, text: str, en: bool, persona: dict) -> Reply | None:
    st = state(s)
    low = norm(text)
    models = find_models(text)
    last = _last_bot(s)
    flow = st.get("flow")
    # the car being talked about: this turn's, else the latest one named in the conversation (owner 2026-12-04:
    # "Glanza ... CNG ... iska brochure send kar dijiye" asked "kaunse model ka?")
    if models:
        st["last_models"] = models
    elif not st.get("last_models"):
        for t in reversed((getattr(s, "transcript", None) or [])[-10:]):
            found = find_models(t.get("text") or "")
            if found:
                st["last_models"] = found[:1]
                break
    asks = is_question(low) and not BOOK_RE.search(low)
    # a number said at any point is remembered for the whole conversation (owner 2026-12-04: the number was given,
    # the brochure ask came later and Neha asked for it again); a later number replaces it ("nahi, mera number ...")
    if not flow:
        _ph_any = turn_slots(text, last_asked="phone" if re.search(r"number|नंबर|नम्बर", last or "", re.I) else "").get("phone")
        if _ph_any:
            st["phone"] = _ph_any

    # "haan, karni hai" to an either/or question ("car lene ka soch rahe hain ya service?", owner 2026-12-04): a
    # yes picks neither, so ask with the choices spelled out instead of the model's vague "thoda aur bataiye"
    if (not flow and not models and is_yes(text) and len(low.split()) <= 5 and not SERVICE_RE.search(low)
            and not TD_RE.search(low) and re.search(r"\b(car|gaadi|gadi|lene|leni|kharid\w*)\b.*\b(ya|or)\b.*\bservic\w*", norm(last or ""))):
        return Reply("which_need", _pick(en, "Ji zaroor! Bataiye, nayi gaadi leni hai, test drive chahiye, ya apni gaadi ki service karwani hai? "
                                             "Service mein scheduled service, express service, repair, body and paint, T-Gloss aur interior-exterior care sab hota hai.",
                                         "Sure! Are you looking to buy a new car, take a test drive, or get your car serviced? "
                                         "Service covers scheduled service, express service, repairs, body and paint, T-Gloss and interior-exterior care."))

    bro = st.pop("bro", None)        # the last turn's brochure offer ("number bata dijiye" / "kaunse model ka?")
    if not flow and (bro is not None or is_brochure_ask(text)):
        r = _brochure_turn(s, st, text, low, models, last, en, bro)
        if r:
            return r
    if not flow:
        td = bool(TD_RE.search(low))
        svc = bool(SERVICE_RE.search(low)) and bool(BOOK_RE.search(low) or SERVICE_TYPE_ALT.search(low)) and not PRICE_RE.search(low) \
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
            text = text + " " + ("claim" if re.search(r"bodyshop advisor|body shop|surveyor|claim status|claim number", last, _I)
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
            elif re.search(r"test\s+drive", last, _I):
                td = True
                models = models or [k for k in find_models(last)][:1]
            elif re.search(r"service\s+book", last, _I):
                svc = True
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
        ph0 = turn_slots(text, last_asked=last).get("phone")
        if not (td or svc or ins) and ph0 and re.search(r"mobile number|number (?:kya|bata|share|de)|contact number|aapka number|your (?:mobile )?number", last, _I):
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
            r = info_answer(text, en, models)
            if (r is None and not models and st.get("last_models") and FOLLOW_ATTR_RE.search(low)
                    and not COMPETITOR_RE.search(low) and len(low.split()) <= 12):
                r = info_answer(text, en, st["last_models"][:1])     # "aur iska boot space?" (2026-12-07 speed pass)
            if r:
                st["last_models"] = models or st.get("last_models", [])
            return r
        flow = st["flow"]
        # fall through: first step of the new flow
        slots = turn_slots(text, last_asked=last, known_name=st.get("name", ""))
        for k in ("phone", "when"):
            if slots.get(k):
                st[k] = slots[k]
        if flow == "insurance" and REG_RE.search(text or ""):
            st["reg"] = re.sub(r"[\s-]", "", REG_RE.search(text).group(1)).upper()
        if flow == "test_drive" and _showroom(text):
            st["showroom"] = _showroom(text)
        st["step"] = _next_step(st)
        intro = (_pick(en, "Ji zaroor, test drive book kar deti hoon. ", "Sure, I'll book a test drive for you. ") if flow == "test_drive"
                 else _pick(en, "Ji zaroor, service book kar deti hoon. ", "Sure, I'll book the service for you. "))
        if flow == "insurance":
            it = st.get("itype")
            intro = {"claim": _pick(en, "Ji zaroor, claim mein poori madad hogi; gaadi Moti Nagar bodyshop par aati hai aur tie-up insurers ke saath repair cashless ho jaata hai. ",
                                    "Sure, we'll help with the claim; the car comes to our Moti Nagar bodyshop and with tie-up insurers the repair is cashless. "),
                     "renewal": _pick(en, "Ji zaroor, renewal ka quote insurance desk bhej degi. ", "Sure, the insurance desk will send you a renewal quote. "),
                     "new": _pick(en, "Ji zaroor, nayi policy ka quote insurance desk bhej degi. ", "Sure, the insurance desk will quote a new policy for you. ")
                     }.get(it, _pick(en, "Ji zaroor, insurance mein main madad karti hoon. ", "Sure, I'll help with your insurance. "))
        if flow == "test_drive" and st.get("model") and st["step"] != "model":
            intro = _pick(en, f"Ji zaroor, {short_name(st['model'])} ki test drive book kar deti hoon. ",
                          f"Sure, I'll book a test drive of the {short_name(st['model'])}. ")
        path = {"test_drive": ("/book-test-drive", "Book Test Drive"), "insurance": ("/insurance", "Insurance")}.get(
            flow, ("/service", "Toyota Car Services"))
        return Reply(f"{flow}_start", intro + _question(st, st["step"], en), *path)

    # ---- inside a flow
    step = st.get("step")
    if CANCEL_RE.search(low) and not (step == "confirm" and is_yes(text)):
        _reset(st)
        return Reply("booking_cancel", _pick(en, "Theek hai ji, request cancel kar di. Kabhi bhi zaroorat ho toh bata dijiye.",
                                             "Alright, I've cancelled the request. Just tell me whenever you need us."))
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
        if is_yes(text) and not is_no(text):
            rec = _file(s, st)
            kind = st["flow"]
            _reset(st)
            if kind == "callback":
                line = _pick(en, "Ho gaya ji! Aapki request team ko bhej di hai, team jaldi aapko call karegi. Aur kuch madad karun?",
                             "Done! I've sent your request; the team will call you shortly. Anything else?")
            elif kind == "insurance":
                line = _pick(en, "Ho gaya ji! Aapki insurance request team ko bhej di hai, insurance desk jaldi call karegi. Pichhli policy ki copy aur RC tayyar rakhiyega.",
                             "Done! I've sent your insurance request; the insurance desk will call you shortly. Please keep your previous policy copy and RC handy.")
            elif kind == "test_drive":
                line = _pick(en, "Ho gaya ji! Aapki test drive request team ko bhej di hai, team jaldi call karke slot confirm karegi. Showroom aate waqt original driving license saath rakhiyega.",
                             "Done! I've sent your test drive request to the team; they'll call you shortly to confirm the slot. Please bring your original driving licence.")
            else:
                line = _pick(en, "Ho gaya ji! Aapki service request team ko bhej di hai, service advisor jaldi call karke slot confirm karenge. Aur kuch madad karun?",
                             "Done! I've sent your service request; a service advisor will call you shortly to confirm the slot. Anything else?")
            return Reply(f"{kind}_filed", line, filed=rec)
        if is_no(text) or not (turn_slots(text, last_asked=last).get("phone") or models):
            if is_no(text) and not models and not turn_slots(text, last_asked=last).get("phone") and not _showroom(text):
                st["step"] = "fix"
                return Reply("booking_fix", _pick(en, "Koi baat nahi. Bataiye, kya badalna hai: model, number, naam ya time?",
                                                  "No problem. What should I change: the model, number, name or time?"))

    slots = turn_slots(text, last_asked=last, known_name=st.get("name", ""))
    got = []
    if slots.get("phone"):
        st["phone"] = slots["phone"]; got.append("phone")
    if slots.get("name") and (step in ("name", "fix", "confirm") or re.search(r"\b(naam|name)\b|नाम", low, _I)):
        st["name"] = slots["name"]; got.append("name")
    # an amount in lakh is a budget, never a slot time: "10se 12lakh ke bich me car bta do" was read as "10 se 1"
    # o'clock, so the budget question was swallowed and the phone question repeated (owner 2026-12-07)
    if slots.get("when") and not BUDGET_RE.search(low):
        st["when"] = slots["when"]; got.append("when")
    if models and st["flow"] == "test_drive" and (step in ("model", "fix", "confirm") or not st.get("model") or not asks):
        st["model"] = models[0]; got.append("model")
    elif models and st["flow"] == "brochure" and (step in ("model", "confirm") or not st.get("model")):
        st["model"] = models[0]; got.append("model")
    elif models and st["flow"] == "service" and not st.get("model"):
        st["model"] = models[0]
    if st["flow"] == "test_drive" and _showroom(text) and (step in ("when", "fix", "confirm") or "showroom" in low):
        st["showroom"] = _showroom(text); got.append("showroom")
    if st["flow"] == "insurance" and (step in ("itype", "fix") or not st.get("itype")):
        t = insurance_type(text)
        if t:
            st["itype"] = t; got.append("itype")
    if st["flow"] == "insurance":
        m_reg = REG_RE.search(text or "")
        if m_reg:
            st["reg"] = re.sub(r"[\s-]", "", m_reg.group(1)).upper(); got.append("reg")
        elif step == "reg" and re.search(r"\b(baad\s+mein|later|yaad\s+nahi|pata\s+nahi|nahi\s+pata|nahi\s+hai|skip|don'?t\s+know|not\s+sure)\b", low, _I):
            st["reg"] = "-"; got.append("reg")
    if st["flow"] == "service" and (step in ("service", "fix") or not st.get("service")):
        t = service_type(text)
        if t:
            st["service"] = t; got.append("service")
    if step == "name" and not st.get("name") and not got and not asks:
        words = re.findall(r"[A-Za-zऀ-ॿ]+", text)
        if 1 <= len(words) <= 3 and not re.search(r"\d", text) and not is_yes(text) and not is_no(text):
            st["name"] = " ".join(w.title() if w.isascii() else w for w in words); got.append("name")
    if step == "when" and not got and not asks and len(low.split()) <= 8 and not is_no(text):
        st["when"] = text.strip().rstrip(".?!"); got.append("when")

    want = flow_intent(text, last) if not got or got == ["model"] else ""
    if want and want != st["flow"]:
        _start(st, want, models, text)
        st["step"] = _next_step(st)
        lead = {"insurance": (_pick(en, "Ji zaroor, claim mein poori madad hogi; gaadi Moti Nagar bodyshop par aati hai aur tie-up insurers ke saath repair cashless ho jaata hai. ",
                                    "Sure, we'll help with the claim; the car comes to our Moti Nagar bodyshop and with tie-up insurers the repair is cashless. ")
                              if st.get("itype") == "claim" else
                              _pick(en, "Ji zaroor, ab insurance ki baat karte hain. ", "Sure, let's do the insurance. ")),
                "test_drive": _pick(en, "Ji zaroor, test drive book kar deti hoon. ", "Sure, I'll book a test drive. "),
                "service": _pick(en, "Ji zaroor, service book kar deti hoon. ", "Sure, I'll book the service. ")}[want]
        path = {"test_drive": ("/book-test-drive", "Book Test Drive"), "insurance": ("/insurance", "Insurance")}.get(want, ("/service", "Toyota Car Services"))
        return Reply(f"{want}_start", lead + _question(st, st["step"], en), *path)
    if not got:
        if step == "phone" and REFUSE_PHONE_RE.search(low):
            _reset(st)
            return Reply("phone_refused", _pick(en, "Koi baat nahi ji, number dena zaroori nahi hai. Aap jab chahein 96431 01006 par call ya WhatsApp kar sakte hain. Aur kuch madad karun?",
                                                "No problem, you don't have to share your number. You can call or WhatsApp 96431 01006 anytime. Anything else?"))
        side = info_answer(text, en, models or ([st["model"]] if st.get("model") else []), in_flow=True)
        if side and side.kind not in ("model",):
            st["step"] = _next_step(st) if step != "fix" else "confirm"
            q = _question(st, st["step"], en)
            if side.kind == "services_list" and st["step"] == "service":   # the list was just read out: don't read it twice
                return Reply(side.kind, side.line + _pick(en, " Inmein se kaunsi service chahiye?", " Which of these do you need?"),
                             side.path, side.title, actions=side.actions)
            return Reply(side.kind, first_sentences(side.line, 2 if not side.line.rstrip().endswith("?") else 1).rstrip() + " " + q,
                         side.path, side.title, actions=side.actions)
        if step == "phone" and re.search(r"\d", text):
            return Reply("phone_again", _pick(en, "Mobile number 10 digit ka bata dijiye, jaise 98123 45678.", "Please share a 10-digit mobile number."))
        if asks or len(low.split()) > 6:
            return None        # the model answers; the step question follows (step_question)
        return Reply("step_again", _question(st, step or _next_step(st), en))

    st["step"] = _next_step(st)
    ack = ""
    if "phone" in got and st["step"] != "confirm":
        ack = _pick(en, f"Shukriya, number {spoken_phone(st['phone'])} note kar liya. ", f"Thanks, I've noted {spoken_phone(st['phone'])}. ")
    elif "name" in got and st["step"] != "confirm":
        ack = _pick(en, f"Shukriya {st['name']} ji. ", f"Thank you, {st['name']}. ")
    elif "model" in got and st["step"] != "confirm" and st["flow"] != "brochure":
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
