"""Galaxy Toyota insurance answers from the site's own facts (data/structured/insurance_kb.json), location-wise.

    insurance_kb_answer(text, en) -> toyota.Reply | None   a short spoken answer, or None for a non-insurance turn
    insurance_kb_facts(text) -> str                         a compact fact block (<= 1200 chars) for the realtime model's tool

Pure functions, no server code. Facts come only from galaxytoyota.in (/insurance "Toyota Protect", the location pages,
/customer-support and the site's insurance blogs); see insurance_kb.json "missing_on_site". Never states a premium,
discount, insurer name or claim promise: the site gives none. Location routing:
  * claim / accident / cashless -> the nearest service centre with Body & Paint, and the Moti Nagar Bodyshop
    (the only page listing "Cashless Claims Assistance") for Moti Nagar / west Delhi and when no area is named;
  * renewal / new policy / documents / add-ons -> that area's showroom (Okhla's page lists "Toyota Protect Insurance").
Reuses llm.toyota (norm, find_area, NEAR, _dealer, spoken_phone, _pick, Reply, connect_actions) without changing it.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from llm import toyota as T

_I = re.I
SITE = "https://www.galaxytoyota.in"

# ------------------------------------------------------------------------------------------------ recognisers
# words that make a turn an insurance turn on their own (besides toyota.INSURANCE_RE: insurance, bima, policy, ncb, idv...)
INS_EXTRA_RE = re.compile(r"\b(claim\w*|clam|claime|clame|cashless|cash\s+less|surveyor|toyota\s+protect|return\s+to\s+invoice|"
                          r"zero\s*-?\s*dep\w*|nil\s*-?\s*dep\w*|engine\s+protect\w*|consumables?\s+cover)\b"
                          r"|क्लेम|कैशलेस|बीमा|इंश्योरेंस|इन्श्योरेंस|इंशोरेंस|इन्शुरन्स|इंश्योरन्स|सर्वेयर|ज़ीरो\s*डेप|जीरो\s*डेप", _I)
NOT_INS_RE = re.compile(r"\b(privacy|return|refund|cancellation|warranty)\s+policy\b", _I)
DOCS_RE = re.compile(r"\b(documents?|docs|kagaz\w*|kaagaz\w*|papers?|paperwork|kya\s+kya\s+(?:chahiye|lagega|lagta|dena)|"
                     r"aadhaa?r|kyc|address\s+proof|id\s+proof|fir)\b|दस्तावेज|कागज|काग़ज|डॉक्यूमेंट", _I)
ADDON_RE = re.compile(r"\b(add-?\s?ons?|zero\s*-?\s*dep\w*|nil\s*-?\s*dep\w*|depreciation|return\s+to\s+invoice|rti|"
                      r"engine\s+protect\w*|key\s+(?:replace\w*|cover)|consumables?|roadside|rsa)\b|ज़ीरो\s*डेप|जीरो\s*डेप|ऐड\s*-?ऑन|एड\s*-?ऑन", _I)
CASHLESS_RE = re.compile(r"\b(cashless|cash\s+less)\b|कैशलेस", _I)
CLAIM_RE = re.compile(r"\b(claim\w*|clam|claime|clame|surveyor|accident\w*|takkar|thok\w*|bodyshop|body\s+shop|dent\w*)\b"
                      r"|क्लेम|एक्सीडेंट|टक्कर|सर्वेयर|बॉडीशॉप", _I)
PREMIUM_RE = re.compile(r"\b(premium|kitne\s+(?:ka|ki|ke|mein|me)|kitna|price|cost|rate|quote|quotation|how\s+much)\b|प्रीमियम|कितने|कितना", _I)
RENEW_RE = re.compile(r"\b(renew\w*|renu\w*|renual|expir\w*|khatam|khatm)\b|रिन्यू|रिन्युअल|खत्म|ख़त्म", _I)
NEW_RE = re.compile(r"\b(new\s+(?:car|policy|insurance)|nayi\s+(?:policy|gaadi|gadi|car)|naya\s+(?:insurance|policy|gaadi|car)|"
                    r"policy\s+(?:leni|lena|kharid\w*|chahiye)|buy\w*|kharid\w*)\b|नई\s*(?:गाड़ी|पॉलिसी)|खरीद", _I)
CONTACT_RE = re.compile(r"\b(number|phone|contact|helpline|email|mail|call\s+karu|call\s+karoon)\b|नंबर|फोन|फ़ोन", _I)
WHERE_RE = re.compile(r"\b(kahan|kahaan|kaha|kidhar|where|near\w*|paas|nazdeek|najdeek|kareeb|location|address|centre|center)\b"
                      r"|कहाँ|कहां|पास|नज़दीक|नजदीक", _I)

ADDON_FACTS = (   # (pattern, Hinglish, English): /insurance "Toyota Protect" add-ons, site wording
    (r"zero\s*-?\s*dep\w*|nil\s*-?\s*dep\w*|depreciation|ज़ीरो\s*डेप|जीरो\s*डेप",
     "Zero depreciation cover eligible parts par 10 saal tak milta hai, chune gaye plan aur policy terms ke hisaab se",
     "Zero depreciation cover is available on eligible parts for up to 10 years, subject to the selected plan and policy terms"),
    (r"return\s+to\s+invoice|\brti\b",
     "Return to Invoice cover 8 saal tak milta hai, insurer ki terms aur eligibility ke hisaab se",
     "Return to Invoice cover is available for up to 8 years, subject to insurer terms and eligibility"),
    (r"engine", "Engine Protector paani ghusne ya oil leak se engine damage ko cover karta hai",
     "Engine Protector covers engine damage from water ingestion or oil leaks"),
    (r"\bkey\b", "Key Replacement cover khoyi ya kharab chaabi aur smart key replacement ka kharcha cover karta hai",
     "Key Replacement covers lost or damaged keys and smart key replacement"),
    (r"consumable", "Consumables Cover nuts, bolts, bearings jaise regular wear items cover karta hai",
     "Consumables Cover pays for nuts, bolts, bearings and other regular wear items"),
    (r"roadside|\brsa\b", "Roadside Assist mein flat tyre, dead battery ya fuel khatam hone par 24x7 madad milti hai",
     "Roadside Assist helps 24x7 with a flat tyre, a dead battery or running out of fuel"),
)

_KIND = {"Sales": ("showroom", "showroom"), "Service": ("service centre", "service centre"),
         "Bodyshop": ("bodyshop", "bodyshop"), "UsedCars": ("U-Trust outlet", "U-Trust outlet")}


# ------------------------------------------------------------------------------------------------------- data
@lru_cache(maxsize=1)
def kb() -> dict:
    return json.loads((T.DATA / "insurance_kb.json").read_text(encoding="utf-8"))


def _by_slug(slug: str) -> dict | None:
    return next((d for d in T.data().dealers if d.get("slug") == slug), None)


def _bodyshop() -> dict | None:
    c = kb()["locations"]["claims"]
    return _by_slug(c[0]["slug"]) if c else None


def is_insurance(text: str) -> bool:
    low = T.norm(text)
    if NOT_INS_RE.search(low) and not INS_EXTRA_RE.search(low):
        return False
    return bool(T.INSURANCE_RE.search(low) or INS_EXTRA_RE.search(low))


def topic(text: str) -> str:
    """docs | addons | cashless | claim | premium | renewal | new | contact | general"""
    low = T.norm(text)
    if DOCS_RE.search(low):
        return "docs"
    if ADDON_RE.search(low):
        return "addons"
    if CASHLESS_RE.search(low):
        return "cashless"
    if CLAIM_RE.search(low):
        return "claim"
    if PREMIUM_RE.search(low):
        return "premium"
    if RENEW_RE.search(low):
        return "renewal"
    if NEW_RE.search(low):
        return "new"
    if CONTACT_RE.search(low):
        return "contact"
    return "general"


# ---------------------------------------------------------------------------------------------- wording
def _area_short(a: str) -> str:
    return a.replace(" Industrial Estate", "").replace(" District Centre", "")


def _hours(h: str, en: bool) -> str:
    h = re.sub(r"\s*\(.*?\)", "", h or "")
    times = [re.sub(r"^0", "", t).replace("AM", "am").replace("PM", "pm") for t in re.findall(r"\d{1,2}:\d{2}\s*[AP]M", h, _I)]
    if len(times) == 2:
        return f"{times[0]} to {times[1]}" if en else f"{times[0]} se {times[1]}"
    return h


def loc_sentence(d: dict, en: bool, intro: str = "") -> str:
    """One spoken sentence: kind, address, timing and phone of a dealers.json location ("<intro>hamara Okhla showroom ...")."""
    kind = _KIND.get(d["category"], ("outlet", "outlet"))
    addr = re.sub(r"\b(No|Rd|St|Opp)\.", r"\1", d.get("address", "")).strip().rstrip(",")
    place = f"{addr}, {d.get('city', '')} {d.get('pincode') or ''}".strip()
    ph = T.spoken_phone((d.get("phones") or [""])[0])
    if en:
        s = f"{intro}our {_area_short(d['area'])} {kind[1]} is at {place}, open {_hours(d.get('hours', ''), True)}, phone {ph}."
    else:
        s = f"{intro}hamara {_area_short(d['area'])} {kind[0]} {place} par hai, timing {_hours(d.get('hours', ''), False)}, phone {ph}."
    return s[0].upper() + s[1:]


def _actions(d: dict | None) -> list:
    fn = getattr(T, "connect_actions", None)
    if not d or not callable(fn):
        return []
    try:
        return list(fn(d) or [])
    except Exception:  # noqa: BLE001  (a button helper must never break the answer)
        return []


# ---------------------------------------------------------------------------------------------- routing
def _resolve_area(text: str) -> tuple[str, str, bool] | None:
    """(spoken area, Galaxy area for sales, exact); a nearby non-Galaxy area maps through toyota.NEAR."""
    hit = T.find_area(text)
    if not hit:
        return None
    area, exact = hit
    return (area, area, True) if exact else (area, T.NEAR[area][0], False)


def _claim_dealer(text: str) -> tuple[dict | None, str, bool]:
    """(dealer, spoken area, exact) for a claim/accident ask; no area -> the Moti Nagar Bodyshop."""
    hit = T.find_area(text)
    if not hit:
        return _bodyshop(), "", True
    area, exact = hit
    route = kb()["routing"]["claim_service_area"]
    svc = route.get(area, area) if exact else T.NEAR[area][1]
    if svc == "Moti Nagar":
        return _bodyshop(), area, exact
    return T._dealer(svc, "service") or _bodyshop(), area, exact


def _sales_dealer(text: str) -> tuple[dict | None, str, bool]:
    r = _resolve_area(text)
    if not r:
        return None, "", True
    spoken, area, exact = r
    return T._dealer(area, "sales"), spoken, exact


# ---------------------------------------------------------------------------------------------- answer
def insurance_kb_answer(text: str, en: bool) -> T.Reply | None:
    """A spoken insurance answer from the site's facts, location-wise when the turn names an area; None otherwise."""
    if not text or not is_insurance(text):
        return None
    low = T.norm(text)
    tp = topic(text)
    claimish = tp in ("claim", "cashless") or (tp == "docs" and CLAIM_RE.search(low) is not None)
    P = lambda hi, eng: T._pick(en, hi, eng)  # noqa: E731
    ask_claim = P("Claim ke liye team se call karwa doon?", "Shall I have the team call you about the claim?")
    ask_renew = P("Renewal ya nayi policy ke liye team se call karwa doon?", "Shall I have the team call you for a renewal or new policy?")
    body = _bodyshop()
    body_ph = T.spoken_phone((body or {}).get("phones", [""])[0]) if body else ""

    named = T.find_area(text) is not None
    if claimish:
        d, spoken, exact = _claim_dealer(text)
    else:
        d, spoken, exact = _sales_dealer(text)
    near = ""
    if named and not exact:
        near = P(f"{spoken.title()} ke sabse paas ", f"Closest to {spoken.title()}, ")

    # ---- claim / cashless / accident
    if claimish:
        if tp == "docs":
            lead = P("Claim mein insurance company jo documents maange woh dene hote hain, jaise police report ya repair estimate, aur chori mein FIR; pehle company ko turant inform kariye, phir surveyor gaadi inspect karta hai.",
                     "For a claim you give the documents the insurer asks for, such as a police report or repair estimate, and an FIR for theft; inform the insurer right away, then a surveyor inspects the car.")
        elif tp == "cashless" and not named:
            lead = P("Website ke hisaab se Toyota Protect mein cashless repair sabhi Toyota authorised service centres par milta hai, policy terms ke mutabik bina upfront payment ke, aur sirf genuine Toyota parts lagte hain.",
                     "Per our website, Toyota Protect gives cashless repairs at all Toyota authorised service centres, without upfront payment subject to policy terms, using only genuine Toyota parts.")
        elif not named:
            lead = P("Claim ke liye pehle insurance company ko turant inform kariye, documents dijiye, phir surveyor gaadi inspect karta hai; hamare Moti Nagar bodyshop par cashless claims assistance aur accident repair hota hai.",
                     "For a claim, first inform your insurer right away and submit the documents, then a surveyor inspects the car; our Moti Nagar bodyshop offers cashless claims assistance and accident repair.")
        elif d is body:
            lead = P(f"{near}insurance claim aur accident repair ke liye hamara Moti Nagar bodyshop hai, jahan cashless claims assistance milti hai.",
                     f"{near}insurance claims and accident repair are handled at our Moti Nagar bodyshop, which offers cashless claims assistance.")
            lead = lead[0].upper() + lead[1:]
        else:
            a = _area_short(d["area"]) if d else ""
            lead = P(f"{near}hamare {a} service centre mein body & paint aur accident repair hota hai, aur cashless claims assistance Moti Nagar bodyshop par hai, phone {body_ph}.",
                     f"{near}our {a} service centre does body & paint and accident repair, and cashless claims assistance is at the Moti Nagar bodyshop, phone {body_ph}.")
            lead = lead[0].upper() + lead[1:]
        line = lead + " " + (loc_sentence(d, en) + " " if d else "") + ask_claim
        path = f"/locations/{d['slug']}" if (named and d) else "/insurance"
        return T.Reply("insurance", line, path, d["name"] if (named and d) else "Insurance", actions=_actions(d))

    # ---- renewal / new / docs / add-ons / premium / contact / general
    if tp == "docs":
        lead = P("Policy lene ya renew karne ke liye gaadi ki RC, ID aur address proof, aur pichhli policy ki details chahiye hoti hain.",
                 "To buy or renew a policy you need the car's RC, ID and address proof, and your previous policy details.")
    elif tp == "addons":
        hits = [(hi, eng) for rx, hi, eng in ADDON_FACTS if re.search(rx, low, _I)]
        if hits and not re.search(r"\badd-?\s?ons?\b|ऐड\s*-?ऑन|एड\s*-?ऑन", low, _I):
            lead = P(hits[0][0] + ".", hits[0][1] + ".")
        else:
            lead = P("Toyota Protect ke add-ons mein zero depreciation 10 saal tak, return to invoice 8 saal tak, engine protector, key replacement, roadside assist aur consumables cover hain, sab policy terms ke hisaab se.",
                     "Toyota Protect add-ons include zero depreciation for up to 10 years, return to invoice for up to 8 years, engine protector, key replacement, roadside assist and consumables cover, all subject to policy terms.")
        if not d:
            lead += P(" Premium website par nahi likha, quote team deti hai.", " The website lists no premium; the team gives the quote.")
    elif tp == "premium":
        lead = P("Premium ka amount website par nahi diya hai; insurance page ke Request a Quote form mein naam, phone, email, model aur registration number dene par quote milta hai, aur claim-free saal ka No Claim Bonus renewal par kaam aata hai.",
                 "The website lists no premium amount; the Request a Quote form on our insurance page takes your name, phone, email, model and registration number for a quote, and a claim-free year earns a No Claim Bonus at renewal.")
    elif tp == "renewal":
        lead = P("Ji, insurance renewal Galaxy Toyota par ho jaata hai; RC aur pichhli policy ki details ready rakhiye, aur claim-free saal ka No Claim Bonus renewal par milta hai.",
                 "Yes, we renew insurance at Galaxy Toyota; keep your RC and previous policy details ready, and a claim-free year earns a No Claim Bonus at renewal.")
    elif tp == "new":
        lead = P("Nayi Toyota ke liye Toyota Protect insurance milta hai, cashless repairs, genuine parts, zero depreciation aur 24x7 roadside assistance jaise benefits ke saath.",
                 "For a new Toyota we offer Toyota Protect insurance, with cashless repairs, genuine parts, zero depreciation and 24x7 roadside assistance.")
    elif tp == "contact" and not d:
        main = T.spoken_phone(T.data().bu.get("main_phone", "9643101006"))
        lead = P(f"Insurance ke liye hamari main line aur 24x7 helpline {main} hai, email info@galaxytoyota.in, aur claim ke liye Moti Nagar bodyshop {body_ph}.",
                 f"For insurance our main line and 24x7 helpline is {main}, email info@galaxytoyota.in, and for claims the Moti Nagar bodyshop is {body_ph}.")
    else:
        lead = P("Galaxy Toyota par Toyota Protect insurance milta hai: nayi policy, renewal, aur cashless claims assistance hamare Moti Nagar bodyshop par.",
                 "Galaxy Toyota offers Toyota Protect insurance: new policies, renewals, and cashless claims assistance at our Moti Nagar bodyshop.")
        if not d:
            return T.Reply("insurance", lead + " " + P("Aapko renewal, nayi policy ya claim, kis cheez mein madad chahiye?",
                                                       "Do you need a renewal, a new policy or help with a claim?"),
                           "/insurance", "Insurance", actions=[])

    if d:
        a = _area_short(d["area"])
        protect = d.get("slug") in {x["slug"] for x in kb()["locations"]["toyota_protect_listed"]}
        if tp in ("docs", "addons", "premium", "new"):
            intro = P(f"{near}quote aur policy ke liye ", f"{near}for a quote and policy, ")
        else:   # renewal, contact, general: renewal / new policy at that area's showroom
            lead = P(f"{near}insurance renewal aur nayi policy ke liye aap hamare {a} {_KIND[d['category']][0]} aa sakte hain"
                     + (", jiski services mein Toyota Protect Insurance listed hai." if protect else "."),
                     f"{near}for insurance renewal or a new policy you can visit our {a} {_KIND[d['category']][1]}"
                     + (", which lists Toyota Protect Insurance among its services." if protect else "."))
            lead, intro = lead[0].upper() + lead[1:], ""
        line = lead + " " + loc_sentence(d, en, intro) + " " + ask_renew
        return T.Reply("insurance", line, f"/locations/{d['slug']}", d["name"], actions=_actions(d))
    return T.Reply("insurance", lead + " " + ask_renew, "/insurance", "Insurance", actions=[])


# ---------------------------------------------------------------------------------------------- facts
def _dealer_fact(d: dict) -> str:
    return (f"{d['name']}: {d['address']}, {d.get('city', '')} {d.get('pincode') or ''}; ph {(d.get('phones') or [''])[0]}; "
            f"{_hours(d.get('hours', ''), True)}; /locations/{d['slug']}")


def insurance_kb_facts(text: str) -> str:
    """Compact site facts (<= 1200 chars) for the realtime model's insurance tool: topic facts, the location, what is not on site."""
    k = kb()
    tp = topic(text or "")
    low = T.norm(text or "")
    claimish = tp in ("claim", "cashless") or (tp == "docs" and CLAIM_RE.search(low) is not None)
    keys = {"docs": ["documents"], "addons": ["add_ons"], "cashless": ["cashless", "claim_process"], "claim": ["claim_process", "cashless"],
            "premium": ["new_insurance", "renewal"], "renewal": ["renewal"], "new": ["new_insurance", "overview"],
            "contact": ["contact"], "general": ["overview", "cashless"]}[tp]
    out = ["GALAXY TOYOTA INSURANCE (site facts only; Toyota Protect):"]
    for key in keys:
        for f in k["topics"][key][:4]:
            out.append("- " + f["fact"])
    d = (_claim_dealer if claimish else _sales_dealer)(text or "")[0]
    body = _bodyshop()
    if d:
        out.append("LOCATION: " + _dealer_fact(d))
    if body and d is not body and (claimish or tp == "general"):
        out.append("CLAIMS (Cashless Claims Assistance): " + _dealer_fact(body))
    out.append("Helpline 9643101006 (24x7), info@galaxytoyota.in. NOT ON SITE, never state: premiums, discounts/NCB %, "
               "insurer names, claim approval or settlement time.")
    s = "\n".join(out)
    if len(s) > 1200:
        tail = out[-1]
        head = "\n".join(x for x in out[:-1] if not x.startswith("- ")) + "\n"
        facts = [x for x in out if x.startswith("- ")]
        body_txt = ""
        for f in facts:
            if len(head) + len(body_txt) + len(f) + len(tail) + 2 > 1200:
                break
            body_txt += f + "\n"
        s = head + body_txt + tail
        s = s[:1200]
    return s
