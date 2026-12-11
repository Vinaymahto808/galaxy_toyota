"""Galaxy Toyota service locations: "mujhe Okhla mein service karwani hai" -> THAT location's service answer.

Pure functions, no server code. Facts come only from galaxytoyota.in, via data/structured/service_kb.json (built from the
crawl: each location page's 'Services & Facilities', the site's locations API, /service, /service-packages, /faq) and
dealers.json (address, phone, hours, map). Nothing about prices, offers, slots or pick-up is invented: when the site does
not say it, Neha says it is not on the website and gives the centre's own number.

    service_location_answer(text, en) -> toyota.Reply | None   spoken answer, None when the turn is not "service at a place"
    service_kb_facts(text) -> str                                compact fact block (<= ~1200 chars) for the realtime model's tool
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from llm import toyota as T

_I = re.I
KB_FILE = T.DATA / "service_kb.json"
SITE = "https://www.galaxytoyota.in"

# service locations by dealers.json slug (Service centres + the Moti Nagar bodyshop)
SVC_SLUG = {"Moti Nagar": "galaxy-toyota-service-moti-nagar", "Azadpur": "galaxy-toyota-service-azadpur",
            "Okhla Industrial Estate": "galaxy-toyota-service-okhla", "Narela": "galaxy-toyota-service-narela"}
BODYSHOP_SLUG = "galaxy-toyota-moti-nagar-bodyshop"
# our own areas without a service centre -> nearest service centre area (internal geography, not a site fact)
NEAREST_SERVICE = {"Chattarpur": "Okhla Industrial Estate", "Lajpat Nagar": "Okhla Industrial Estate",
                   "Dwarka": "Moti Nagar", "Rajapuri": "Moti Nagar", "Najafgarh": "Moti Nagar", "Mundka": "Moti Nagar",
                   "Shalimar District Centre": "Azadpur", "Gokalpuri": "Azadpur"}

SVC_CUE_RE = re.compile(T.SERVICE_RE.pattern + r"|\b(workshop|work\s+shop|service\s+cent\w*|body\s*shop|bodyshop|em\s*-?\s*60|"
                        r"a\.?c\.?\s+(?:service|repair|gas|theek|thik|kharab)|accident\w*|insurance\s+claim|claim)\b"
                        r"|सर्विस|सर्विसिंग|वर्कशॉप|बॉडी\s*शॉप|बॉडीशॉप|डेंटिंग|पेंटिंग|रिपेयर|मेंटेनेंस", _I)
BODY_RE = re.compile(r"\b(body\s*shop|bodyshop|accident\w*|insurance\s+claim|claim\w*|cashless|takkar|thok\w*)\b"
                     r"|बॉडी\s*शॉप|बॉडीशॉप|एक्सीडेंट|क्लेम|टक्कर", _I)
AC_RE = re.compile(r"\b(a\.?c\.?|aircon\w*|air\s+condition\w*|cooling)\b|एसी|ए\.सी|कूलिंग", _I)
PICKUP_RE = re.compile(r"\b(pick\s*-?\s*up|pickup|pick\s*(?:&|and|n)\s*drop|drop|ghar\s+se\s+(?:le|utha)\w*|utha\s+(?:le|lo)\w*|"
                       r"le\s+ja(?:yenge|oge|enge|ega)|doorstep)\b|पिकअप|पिक\s*अप|ड्रॉप", _I)
PRICE_RE = T.PRICE_RE

# which items in a location's own 'Services & Facilities' list cover a site category (exact strings from the site)
COVERS = {"scheduled": ("Periodic Maintenance",), "express": ("Express Service", "Express Maintenance"),
          "repair": ("General Repairs",), "body_paint": ("Body & Paint", "Denting & Painting", "Accidental Restoration Hub",
                                                         "Computerized Paint Matching"),
          "tgloss": ("T-Gloss Detailing",)}


# ------------------------------------------------------------------------------------------------------ data
@lru_cache(maxsize=1)
def kb() -> dict:
    try:
        return json.loads(KB_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"service_locations": [], "general": {}}


def _loc(slug: str) -> dict:
    return next((x for x in kb().get("service_locations", []) if x.get("slug") == slug), {})


def _dealer_by_slug(slug: str) -> dict | None:
    return next((d for d in T.data().dealers if d.get("slug") == slug), None)


def _listed(slug: str) -> list[str]:
    return list((_loc(slug).get("services_listed") or {}).get("value") or [])


def resolve(text: str) -> tuple[dict, str | None, bool] | None:
    """(dealer dict of the service location, area the customer named when it is not that location's own, body)."""
    hit = T.find_area(text)
    body = bool(BODY_RE.search(T.norm(text)))
    if not hit:
        if body and re.search(r"\b(body\s*shop|bodyshop)\b|बॉडी\s*शॉप|बॉडीशॉप", T.norm(text), _I):
            dl = _dealer_by_slug(BODYSHOP_SLUG)
            return (dl, None, True) if dl else None
        return None
    area, exact = hit
    asked = None
    if exact:
        svc_area = area if area in SVC_SLUG else NEAREST_SERVICE.get(area)
        if svc_area != area:
            asked = area
    else:
        svc_area, asked = T.NEAR[area][1], area
    if not svc_area or svc_area not in SVC_SLUG:
        return None
    if body:
        dl = _dealer_by_slug(BODYSHOP_SLUG)
        if dl:
            return dl, (asked or (area if area != "Moti Nagar" else None)), True
    dl = _dealer_by_slug(SVC_SLUG[svc_area])
    return (dl, asked, False) if dl else None


# --------------------------------------------------------------------------------------------------- wording
def _short(area: str) -> str:
    return area.replace(" Industrial Estate", "").replace(" District Centre", "")


def _hours(h: str, en: bool) -> str:
    t = re.findall(r"(\d{1,2}):(\d{2})\s*([AP]M)", h or "", _I)
    if len(t) < 2:
        return h or ""
    (h1, m1, a1), (h2, m2, a2) = t[0], t[1]
    s1, s2 = f"{int(h1)}:{m1}", f"{int(h2)}:{m2}"
    if en:
        return f"{s1} {a1.lower()} to {s2} {a2.lower()}"
    return f"subah {s1} se shaam {s2}"


def _addr(d: dict) -> str:
    a = re.sub(r"\bRd\b\.?", "Road", d.get("address", ""))
    return f"{a}, {d.get('city', 'Delhi')} {d.get('pincode') or ''}".strip()


def _join(items: list[str], en: bool) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + (" and " if en else " aur ") + items[-1]


def _kind(d: dict, en: bool) -> str:
    return "bodyshop" if d["category"] == "Bodyshop" else "service centre"


def _asked_service(text: str) -> tuple[str | None, str | None, str | None]:
    """(category key, Hinglish name, English name) of the specific service the turn asks about, if any."""
    low = T.norm(text)
    if AC_RE.search(low):
        return "ac", "AC service", "AC service"
    t = T.service_type(text)
    if not t:
        return None, None, None
    key = T._SERVICE_KEY_BY_NAME.get(t[0])
    bare = lambda n: re.sub(r"\s*\([^)]*\)", "", n)   # noqa: E731
    return key, bare(t[0]), bare(t[1])


def service_location_answer(text: str, en: bool) -> "T.Reply | None":
    low = T.norm(text)
    if not SVC_CUE_RE.search(low):
        return None
    r = resolve(text)
    if not r:
        return None
    dl, asked, body = r
    phone = T.spoken_phone(dl["phones"][0])
    kind = _kind(dl, en)
    area = _short(dl["area"])
    hrs = _hours(dl.get("hours", ""), en)
    if asked:
        s1 = T._pick(en, f"{asked.title() if asked.islower() else _short(asked)} ke sabse paas hamara {area} {kind} hai, "
                         f"{_addr(dl)} par; timing {hrs}, phone {phone}.",
                     f"The nearest to {asked.title() if asked.islower() else _short(asked)} is our {area} {kind} at {_addr(dl)}; "
                     f"open {hrs}, phone {phone}.")
        if body and dl["category"] == "Bodyshop":
            s1 = T._pick(en, f"Hamara bodyshop {area} mein hai, {_addr(dl)} par; timing {hrs}, phone {phone}.",
                         f"Our bodyshop is in {area} at {_addr(dl)}; open {hrs}, phone {phone}.")
    else:
        s1 = T._pick(en, f"Hamara {area} {kind} {_addr(dl)} par hai; timing {hrs}, phone {phone}.",
                     f"Our {area} {kind} is at {_addr(dl)}; open {hrs}, phone {phone}.")

    listed = _listed(dl["slug"])
    key, name_hi, name_en = _asked_service(text)
    if PICKUP_RE.search(low):
        s2 = T._pick(en, f"{area} ke page par pick-up aur drop ka zikr nahi hai; website par free pick and drop sirf Elite "
                         "Protection service package mein 20 kilometre tak likha hai, isliye wahan call karke confirm kar lijiye.",
                     f"The {area} page does not mention pick-up and drop; the website lists free pick and drop only in the "
                     "Elite Protection service package, within 20 km, so please confirm with them on that number.")
    elif PRICE_RE.search(low):
        s2 = T._pick(en, "Service ka rate website par nahi diya hai, woh service advisor hi bata payenge.",
                     "The website does not publish service prices; the service advisor will quote them.")
    elif dl["category"] == "Bodyshop" and listed:
        s2 = T._pick(en, f"Website par wahan {_join(listed, False)} listed hain.",
                     f"The website lists {_join(listed, True)} there.")
    elif key and key in COVERS and any(x in listed for x in COVERS[key]):
        hit = next(x for x in COVERS[key] if x in listed)
        s2 = T._pick(en, f"Haan, website par {area} ke liye {hit} listed hai.",
                     f"Yes, the website lists {hit} at {area}.")
    elif key and listed:
        s2 = T._pick(en, f"{area} ke page par {name_hi} alag se listed nahi hai; wahan {_join(listed, False)} listed hain, "
                         "isliye ek baar isi number par confirm kar lijiye.",
                     f"The {area} page does not list {name_en} separately; it lists {_join(listed, True)}, so please "
                     "confirm on that number.")
    elif listed:
        s2 = T._pick(en, f"Website par wahan {_join(listed, False)} listed hain.",
                     f"The website lists {_join(listed, True)} there.")
    else:
        s2 = ""
    if body and dl["category"] == "Bodyshop" and asked:
        near_area = asked if asked in SVC_SLUG else (NEAREST_SERVICE.get(asked) or
                                                     (T.NEAR.get(asked.lower(), (None, None))[1]))
        nd = _dealer_by_slug(SVC_SLUG.get(near_area, "")) if near_area else None
        if nd and "Body & Paint" in _listed(nd["slug"]) and not PICKUP_RE.search(low) and not PRICE_RE.search(low):
            s2 = T._pick(en, f"Waise {_short(nd['area'])} service centre par bhi Body & Paint listed hai, phone "
                             f"{T.spoken_phone(nd['phones'][0])}.",
                         f"Our {_short(nd['area'])} service centre also lists Body & Paint, phone {T.spoken_phone(nd['phones'][0])}.")
    s3 = T._pick(en, f"Kya main {area} {kind} ke liye aapki service booking request daal doon?",
                 f"Shall I put in a service booking request for our {area} {kind}?")
    line = " ".join(s for s in (s1, s2, s3) if s)
    ca = getattr(T, "connect_actions", None)
    try:
        acts = ca(dl) if callable(ca) else []
    except Exception:  # noqa: BLE001  buttons are optional; the spoken answer must still go out
        acts = []
    return T.Reply("service_location", line, f"/locations/{dl['slug']}", dl["name"],
                   filed={"service_location": dl["slug"], "area_asked": asked or _short(dl["area"])}, actions=acts or [])


# ------------------------------------------------------------------------------------------------ tool facts
def _loc_facts(dl: dict) -> str:
    L = _loc(dl["slug"])
    listed = _listed(dl["slug"])
    em = (L.get("express_em60") or {}).get("value")
    claims = (L.get("insurance_claims") or {}).get("value")
    parts = [f"{dl['name']}: {_addr(dl)}. Hours {dl.get('hours', '').replace('–', '-')}. Phone {dl['phones'][0]}.",
             f"Services listed on its page: {', '.join(listed) if listed else 'not stated'}.",
             f"Express/EM60: {', '.join(em) if em else 'not listed here'}.",
             f"Insurance claims: {', '.join(claims) if claims else 'not listed here'}.",
             "Pick-up/drop: not stated for this location.",
             f"Page {SITE}/locations/{dl['slug']}."]
    return " ".join(parts)


def service_kb_facts(text: str) -> str:
    """Compact, source-bound fact block for the realtime model (max ~1200 chars)."""
    out = []
    r = resolve(text or "")
    if r:
        dl, asked, _ = r
        if asked:
            out.append(f"No service centre in {_short(asked)}; nearest: {_short(dl['area'])}.")
        out.append(_loc_facts(dl))
    else:
        for slug in list(SVC_SLUG.values()) + [BODYSHOP_SLUG]:
            d = _dealer_by_slug(slug)
            if d:
                ls = _listed(slug)
                out.append(f"{_short(d['area'])} {_kind(d, True)}: {d['address']}; {_hours(d.get('hours', ''), True)}; "
                           f"ph {d['phones'][0]}" + (f"; lists {', '.join(ls)}" if ls else "") + ".")
    out.append("Booking (site): 'Book this service' form on /service pages (name, mobile, car model, preferred service "
               "location); a service advisor calls to confirm. Or call the centre. Walk-ins subject to availability (FAQ).")
    tail = "Not on the website: service prices, offers, slots, per-location pick-up/drop. Never invent them."
    s = " ".join(out)
    room = 1200 - len(tail) - 1
    if len(s) > room:
        s = s[:room - 3].rsplit(" ", 1)[0] + "..."
    return s + " " + tail
