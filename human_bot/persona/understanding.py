"""Question understanding for the service persona (Neha, Auto Car Repair), deterministic, ~0.1 ms.

The live model is often slow or out of quota, and the rule flow in server/app.py reads one topic per turn. What the
2026-11-28 QA showed it misses, and what this module reads instead:

  1. several questions in one message  "AC service kitne ka, pickup free, Sunday open?"     -> plan(): fixed facts
                                       (timings, day, pickup, address, payment) + the service part left for the flow
  2. short follow-ups                  "aur balancing ka?", "wo kitni der mein?", "same for my Verna?"
                                       -> follow_up(): the last service + the attribute asked (price / time / same)
  3. symptoms without a part name      "turn karte waqt khat khat", "safed dhuan", "yellow light"
                                       -> symptom(): 1-2 likely causes, cautious, a drive / don't-drive line
  4. long rambling messages            -> question_clause(): the clause that holds the question
  5. cash / no-GST-bill bargaining, hypotheticals ("agar engine seize ho gaya"), flood + insurance, warranty after an
     outside service, someone else hit my car + claim, agency comparison: fixed, safe answers.

Facts here are the ones the website / customer-call knowledge states (human_bot/data/spoken_lines.json): Mon-Sat
9 am-7 pm, Sunday closed; pickup-drop complimentary across Delhi NCR; four centres. Nothing here invents a price.
Every function takes the Roman text (Devanagari already transliterated by roman()) and returns None when unsure.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from persona.guardrails import fix_typos, is_brake_unsafe, is_fuel_leak

_DEVA = re.compile(r"[ऀ-ॿ]")


def roman(text: str) -> str:
    """Roman rendering for the matchers: the fast path's word list (llm/fastpath.to_roman), else the text as is."""
    t = text or ""
    if not _DEVA.search(t):
        return t
    try:
        from llm import fastpath  # noqa: PLC0415
        r = fastpath.to_roman(t)
        if r:
            return r
    except Exception:  # noqa: BLE001
        pass
    try:
        from llm.pages import with_roman  # noqa: PLC0415
        return with_roman(t)
    except Exception:  # noqa: BLE001
        return t


# ------------------------------------------------------------------------------------------------ fixed facts
TIMING = ("Hamare workshop Monday se Saturday subah 9 se shaam 7 baje tak khule rehte hain, Sunday ko band.",
          "Our workshops are open Monday to Saturday, 9 am to 7 pm, and closed on Sunday.")
SUNDAY = ("Sunday ko workshop band rehta hai ji; aap Monday se Saturday subah 9 se shaam 7 baje tak aa sakte hain.",
          "We're closed on Sunday; you can come Monday to Saturday, 9 am to 7 pm.")
WEEKDAY = ("Ji, {day} ko workshop khula hai, subah 9 se shaam 7 baje tak.",
           "Yes, we're open on {day}, 9 am to 7 pm.")
OUT_OF_HOURS = ("Us waqt workshop band rehta hai ji; timing Monday se Saturday subah 9 se shaam 7 baje tak hai.",
                "We're closed at that time; we're open Monday to Saturday, 9 am to 7 pm.")
IN_HOURS = ("Ji, us waqt workshop khula rehta hai; timing Monday se Saturday subah 9 se shaam 7 baje tak hai.",
            "Yes, we're open then; our hours are Monday to Saturday, 9 am to 7 pm.")
PICKUP = ("Pickup aur drop poore Delhi NCR mein complimentary hai, aapko gaadi laane ki zaroorat nahi.",
          "Pickup and drop are complimentary across Delhi NCR, so you don't need to bring the car in.")
PAYMENT = ("Payment cash, card, UPI ya online, kisi se bhi kar sakte hain.",
           "You can pay by cash, card, UPI or online.")
ADDRESS = {
    "gurgaon": ("Gurugram centre Sector 72A, Village Khandsa mein hai.", "Our Gurugram centre is in Sector 72A, Village Khandsa."),
    "noida": ("Noida centre Sector 63 mein, H-142, Ananda Corporate Office ke paas hai.",
              "Our Noida centre is at H-142, Sector 63, near Ananda Corporate Office."),
    "okhla": ("Okhla centre Pocket W, Okhla Phase 2, Delhi 110020 mein hai.", "Our Okhla centre is at Pocket W, Okhla Phase 2, Delhi 110020."),
    "moti nagar": ("Moti Nagar centre 59, Najafgarh Road Industrial Area, Rama Road par hai.",
                   "Our Moti Nagar centre is at 59, Najafgarh Road Industrial Area, Rama Road."),
    "": ("Delhi NCR mein hamare 4 centre hain: Moti Nagar, Okhla Phase 2, Noida Sector 63 aur Gurugram Sector 72A.",
         "We have 4 centres in Delhi NCR: Moti Nagar, Okhla Phase 2, Noida Sector 63 and Gurugram Sector 72A."),
}
CITY_RE = (("gurgaon", re.compile(r"\b(gurgaon|gurugram|gudgaon|ggn|khandsa)\b", re.I)),
           ("noida", re.compile(r"\bnoida\b", re.I)),
           ("okhla", re.compile(r"\bokhla\b", re.I)),
           ("moti nagar", re.compile(r"\bmoti\s*nagar\b", re.I)))

TIMING_RE = re.compile(r"\b(timings?|time\s+kya|kya\s+time|kitne\s+baje|kab\s+(?:tak\s+)?khul\w*|kab\s+band|kab\s+tak\s+(?:khula|open)|"
                       r"working\s+hours|opening\s+hours|hours|kab\s+se\s+kab\s+tak|closing\s+time|khul(?:ta|te|ti)\s+(?:hai|ho|h)|"
                       r"what\s+time|when\s+(?:do\s+you|are\s+you)\s+open)\b", re.I)
SUNDAY_RE = re.compile(r"\b(sunday|sundays|ravivar|itwar|itvaar|weekend|chutti\s+wale\s+din|holiday)\b", re.I)
DAY_RE = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|somvar|mangalvar|budhvar|guruvar|shukravar|shanivar)\b", re.I)
AVAIL_RE = re.compile(r"\b(khul\w*|open\w*|band\s+(?:rehta|rahta|hota|hai\s+kya|h\s+kya)|closed?|milega|milegi|milenge|"
                      r"koi\s+(?:hoga|milega|rahega)|available|aa\s+sakt\w*|aaun|aau|aaoon|aa\s+jaun|aa\s+jau|chalega|working|"
                      r"kaam\s+hota|come|visit)\b", re.I)
HOUR_RE = re.compile(r"\b(\d{1,2})(?::\d\d)?\s*(?:baje|bje|am|pm|o'?clock)\b", re.I)
NIGHT_RE = re.compile(r"\b(raat|night|midnight|aadhi\s+raat|late\s+night)\b", re.I)
PICKUP_RE = re.compile(r"\b(pick\s*-?\s*up|pikup|drop|doorstep|ghar\s+se\s+(?:le|utha|pick)\w*|le\s+ja(?:te|oge|ayenge|yenge|na)\b|"
                       r"utha\s+le\w*|uthwa\w*|laane\s+ka\s+time\s+nahi|lane\s+ka\s+time\s+nahi|la\s+nahi\s+(?:sakta|sakti|paunga|paata)|"
                       r"time\s+nahi\s+(?:hota|milta)|collect\s+the\s+car|come\s+and\s+(?:get|collect|pick))\b", re.I)
INDIRECT_PICKUP_RE = re.compile(r"\b(laane\s+ka\s+time\s+nahi|lane\s+ka\s+time\s+nahi|la\s+nahi\s+(?:sakta|sakti|paunga|paata)|"
                                r"workshop\s+tak\s+(?:laane|lane|aane)|time\s+nahi\s+(?:hota|milta)|no\s+time\s+to\s+(?:bring|drive))\b", re.I)
ADDRESS_RE = re.compile(r"\b(address|kahan|kahaan|kidhar|location|located|where|pata\s+(?:kya|batao|bataiye|bata\s+do|dijiye)|"
                        r"centre\s+kahan|branch|nearest|nazdeek)\b", re.I)
PAYMENT_RE = re.compile(r"\b(upi|paytm|gpay|phonepe|card\s+(?:se|chalega|accept)|online\s+payment|payment\s+(?:kaise|mode|options?|method))\b", re.I)


def _day_fact(t: str, L: int) -> str:
    if SUNDAY_RE.search(t):
        return SUNDAY[L]
    if NIGHT_RE.search(t):
        return OUT_OF_HOURS[L]
    h = HOUR_RE.search(t)
    if h:
        hr = int(h.group(1))
        pm = re.search(r"\bpm\b|shaam|sham|evening|raat", t, re.I)
        if pm and hr < 12:
            hr += 12
        elif not pm and not re.search(r"\bam\b|subah|morning", t, re.I) and 1 <= hr <= 6:
            hr += 12                                    # "4 baje" in a workshop call is the afternoon
        return (IN_HOURS if 9 <= hr < 19 else OUT_OF_HOURS)[L]
    d = DAY_RE.search(t)
    if d:
        day = d.group(1).capitalize()
        return WEEKDAY[L].format(day=day)
    return ""


def facts_in(text: str, en: bool, asked: bool = False) -> list[tuple[str, str]]:
    """The fixed facts a part of the message asks: [(kind, line)] in the order asked, one per kind."""
    t, L = text or "", 1 if en else 0
    out: list[tuple[str, str]] = []
    if ((SUNDAY_RE.search(t) or DAY_RE.search(t) or NIGHT_RE.search(t) or HOUR_RE.search(t)) and AVAIL_RE.search(t)
            and (asked or Q_CUE_RE.search(t))):
        f = _day_fact(t, L)
        if f:
            out.append(("day", f))
    elif TIMING_RE.search(t):
        out.append(("timing", TIMING[L]))
    if PICKUP_RE.search(t) or INDIRECT_PICKUP_RE.search(t):
        out.append(("pickup", PICKUP[L]))
    if ADDRESS_RE.search(t) or (any(rx.search(t) for _, rx in CITY_RE) and re.search(r"\b(centre|center|branch|workshop)\b", t, re.I)):
        city = next((c for c, rx in CITY_RE if rx.search(t)), "")
        out.append(("address", ADDRESS[city][L]))
    if PAYMENT_RE.search(t):
        out.append(("payment", PAYMENT[L]))
    return out


SPLIT_RE = re.compile(r"\s*(?:[,;?!]+|\s\+\s|\b(?:aur|and|also|plus|or\s+phir|aur\s+haan|saath\s+hi|bhi\s+batao)\b)\s*", re.I)


@dataclass
class Plan:
    facts: list[str] = field(default_factory=list)   # fixed-fact lines, in the order asked
    kinds: list[str] = field(default_factory=list)
    rest: str = ""                                    # what is left for the flow (a service question), or ""


def plan(text: str, en: bool, has_service=None) -> Plan | None:
    """Several questions in one message, or a day / time / indirect pickup question: the fixed facts + the rest.
    None for a single plain fact (the fast path answers those with the call-centre wording)."""
    t = text or ""
    parts = [p for p in SPLIT_RE.split(t) if p and p.strip()]
    facts: list[tuple[str, str]] = []
    rest: list[str] = []
    for p in parts:
        f = [x for x in facts_in(p, en, asked=bool(Q_CUE_RE.search(t))) if x[0] not in {k for k, _ in facts}]
        if f:
            facts += f
        elif len(p.split()) >= 1:
            rest.append(p.strip())
    whole = facts_in(t, en)              # "Sunday ko aaun to koi milega": the cue words sit in different parts
    for k, line in whole:
        if k not in {x for x, _ in facts}:
            facts.append((k, line))
    if not facts:
        return None
    rest_txt = " aur ".join(rest).strip()
    service_rest = bool(rest_txt and has_service and has_service(rest_txt))
    strong = any(k == "day" for k, _ in facts) or bool(INDIRECT_PICKUP_RE.search(t))
    if not (len(facts) >= 2 or service_rest or strong or (len(t.split()) > 14 and facts)):
        return None
    if not service_rest:
        rest_txt = ""
    return Plan([line for _, line in facts], [k for k, _ in facts], rest_txt)


# ------------------------------------------------------------------------------------------------ follow-ups
TIME_ATTR = re.compile(r"\b(kitni\s+der|kitna\s+time|kitne\s+time|kitna\s+samay|how\s+long|kab\s+tak|kitne\s+din|kitne\s+ghante|"
                       r"time\s+lag\w*|der\s+lag\w*|kitni\s+jaldi|same\s+day|ready\s+kab|kab\s+milegi|kab\s+mil\s+jayegi|"
                       r"der\s+mein|time\s+mein|kitne\s+minute)\b", re.I)
PRICE_ATTR = re.compile(r"\b(kitne\s+ka|kitne\s+ki|kitne\s+ke|kitna\s+lag\w*|kitne\s+lag\w*|kitne\s+mein|kitne\s+me|kitna\s+hoga|"
                        r"kitna\s+padega|price|cost|rate|charges?|kharch\w*|how\s+much|fees?|paise)\b", re.I)
FOLLOW_START = re.compile(r"^\W*(aur|and|or|also|what\s+about|how\s+about|same|wo|woh|vo|ye|yeh|uska|iska|uske|iske|isme|usme|"
                          r"ismein|usmein|it|that|this|toh|to|phir|fir|accha|acha|achha|ok)\b", re.I)
SAME_RE = re.compile(r"\b(same|bhi|also|too|other\s+car|dusri\s+(?:car|gaadi)|doosri\s+(?:car|gaadi)|another\s+car|second\s+car|"
                     r"dono\s+(?:car|gaadi)|meri\s+wife\s+ki|ek\s+aur\s+(?:car|gaadi))\b", re.I)


# 2026-11-28 QA r3: how long a part LASTS / how often a job is due ("AC gas refill kitne time baad", "how long does a
# battery last", "kitne saal chalti hai") is not how long the job TAKES ("kitna time lagega", "how long will it take")
LIFE_RE = re.compile(
    r"\bkitne\s+(?:time|samay|din|dino|mahine|mahino|months?|saal|sal|years?|km|kms|kilomet\w*|hazaa?r\s+km|thousand\s+km)\s+"
    r"(?:ke\s+)?(?:baad|bad|pe|par|mein\s+ek\s+baar|me\s+ek\s+baar|mein\s+khatam|me\s+khatam|tak\s+chal\w*|chal\w*|tik\w*|nikal\w*)"
    r"|\bkitne\s+(?:saal|sal|years?|mahine|km|kms|kilomet\w*)\b[^.?!]{0,15}\b(?:chal\w*|tik\w*|last\w*|nikal\w*)"
    r"|\b(?:chal|tik)\w*\s+(?:\w+\s+){0,2}kitne\s+(?:saal|sal|din|mahine|km)"
    r"|\bkitni\s+baar\b|\bhar\s+kitne\b|\bkitne\s+km\s+(?:pe|par)\b|\bkitne\s+(?:km|kms)\s+(?:mein|me)\s+(?:badal|change)\w*"
    r"|\b(?:life|lifespan|umar|umr|durability)\s+(?:kitni|kya|kitna|kitne)\b|\bkitni\s+(?:life|umar|umr)\b|\bki\s+life\b"
    r"|\bkab\s+(?:\w+\s+){0,2}(?:badal\w*|change|replace|karwa\w*|karva\w*|karani|karni|karna|bharwa\w*|refill|rotate)\s+"
    r"(?:\w+\s+)?(?:chahiye|chaiye|padta|padti|padte|padega|padegi|hota|hoti)\b"
    r"|\bhow\s+(?:often|frequently)\b|\bhow\s+many\s+(?:km|kms|kilomet\w*|miles|years|months)\b|\bafter\s+how\s+(?:many|long|much)\b"
    r"|\bevery\s+how\s+many\b|\bhow\s+long\s+(?:does|do|will|would|can|should|is)\s+(?:\w+\s+){0,5}?(?:last|stay|hold\s+up|survive|good\s+for)\b"
    r"|\blasts?\s+how\s+long\b|\blife\s*span\b|\b(?:service|replacement|change)\s+interval\b"
    r"|\bwhen\s+(?:should|do)\s+i\s+(?:change|replace|rotate|refill|service|get)\b|\bhow\s+long\s+(?:before|until)\b", re.I)


def is_life_question(text: str) -> bool:
    return bool(LIFE_RE.search(fix_typos(text or "")))


def attribute(text: str) -> str:
    t = text or ""
    if is_life_question(t):
        return "life"
    if TIME_ATTR.search(t):
        return "time"
    if PRICE_ATTR.search(t):
        return "price"
    return ""


@dataclass
class FollowUp:
    kind: str          # "attr" (time / price of the last service), "service" (same attribute, another service), "car"
    attr: str
    service: dict | None
    rewrite: str       # the follow-up as a full question, for the matchers


def follow_up(text: str, history: list[str], find_service, car_in=None) -> FollowUp | None:
    """A short turn that leans on the last one. `history`: earlier user turns, oldest first. `find_service(text)` ->
    the service it names ({"path", "title"}) or None. `car_in(text)` -> the car model named or ""."""
    t = (text or "").strip()
    words = t.split()
    if not t or len(words) > 9 or not history:
        return None
    here_service = find_service(t)
    here_attr = attribute(t)
    car = car_in(t) if car_in else ""
    leaning = bool(FOLLOW_START.search(t) or SAME_RE.search(t) or len(words) <= 4)
    if not leaning:
        return None
    last_service, last_attr = None, ""
    for h in reversed(history[-6:]):
        if last_service is None:
            last_service = find_service(h)
        if not last_attr:
            last_attr = attribute(h)
        if last_service is not None and last_attr:
            break
    if here_service and not here_attr and last_attr and FOLLOW_START.search(t):
        # "aur balancing ka?" after "alignment kitne ka?": the same question about the new service
        q = {"time": "kitna time lagta hai?", "life": "kitne saal chalti hai?"}.get(last_attr, "kitne ka hai?")
        return FollowUp("service", last_attr, here_service, f"{here_service['title']} {q}")
    if not here_service and here_attr and last_service:
        q = {"time": "kitna time lagta hai?", "life": "kitne saal chalti hai?"}.get(here_attr, "kitne ka hai?")
        return FollowUp("attr", here_attr, last_service, f"{last_service['title']} {q}")
    if car and SAME_RE.search(t) and last_service and not here_service:
        return FollowUp("car", last_attr, last_service, f"{car} ke liye bhi {last_service['title']}")
    return None


# ------------------------------------------------------------------------------------------------ symptoms
@dataclass
class Symptom:
    key: str
    line: tuple[str, str]
    drive: tuple[str, str]      # ("", "") when no warning is needed
    path: str                   # the service page that fits the inspection


_DONT_DRIVE = ("Abhi gaadi mat chalaiye, hum pickup ya towing arrange kar dete hain.",
               "Please don't drive it for now; we can arrange a pickup or tow.")
_CAREFUL = ("Gaadi dheere chala kar la sakte hain, par zyada din mat taaliye.",
            "You can drive it slowly to us, but don't put it off for long.")
_INSPECT = "/category/car-repairs-inspection"
SYMPTOMS: list[tuple[re.Pattern, Symptom]] = [
    (re.compile(r"\b(white|safed|sufaid|safaid)\s+(?:rang\s+ka\s+)?(?:smoke|dhu\w*)|\b(?:smoke|dhu\w*)\s+(?:\w+\s+){0,2}(white|safed|sufaid)\b", re.I),
     Symptom("white_smoke", ("Safed dhuan aksar coolant ke engine mein jaane se hota hai, jaise head gasket ki dikkat; "
                             "thoda bhaap jaisa ho toh normal bhi ho sakta hai.",
                             "White smoke often means coolant is getting into the engine, such as a head gasket issue; "
                             "a little steam can also be normal."), _DONT_DRIVE, _INSPECT)),
    (re.compile(r"\b(black|kaala|kala)\s+(?:smoke|dhu\w*)|\b(?:smoke|dhu\w*)\s+(?:\w+\s+){0,2}(black|kaala|kala)\b", re.I),
     Symptom("black_smoke", ("Kaala dhuan aksar fuel zyada jalne se hota hai, jaise air filter ya injector ki dikkat.",
                             "Black smoke usually means too much fuel is burning, such as a clogged air filter or injector."),
             _CAREFUL, _INSPECT)),
    (re.compile(r"\b(blue|neela|nila)\s+(?:smoke|dhu\w*)|\b(?:smoke|dhu\w*)\s+(?:\w+\s+){0,2}(blue|neela|nila)\b", re.I),
     Symptom("blue_smoke", ("Neela dhuan aksar engine oil jalne se hota hai, jaise piston rings ya valve seals.",
                            "Blue smoke usually means engine oil is burning, such as worn piston rings or valve seals."),
             _CAREFUL, _INSPECT)),
    (re.compile(r"\b(?:burning|jal(?:ne|ti|i|a)\s+(?:ki|jaisi|wali)?\s*)\s*(?:smell|badbu|bu|gandh)\b|\b(?:smell|badbu|gandh)\b[^.?!]{0,20}\b(?:jal\w*|burn\w*)\b"
                r"|\bburnt?\s+smell\b|\bsmell\s+of\s+burning\b", re.I),
     Symptom("burning_smell", ("Jalne ki smell aksar clutch plate garam hone, engine par oil leak girne, ya wiring garam hone se "
                               "aati hai.",
                               "A burning smell usually comes from a hot clutch, oil leaking onto the engine, or overheating wiring."),
             ("Agar dhuan bhi dikhe ya smell tez ho, toh gaadi rok dijiye, hum pickup arrange kar denge.",
              "If you also see smoke or the smell gets strong, stop the car; we can arrange a pickup."), _INSPECT)),
    (re.compile(r"\b(?:turn|mod|modte|mudte|mudne|modne|ghuma\w*|steering\s+ghum\w*|turning|u-?turn)\w*\b[^.?!]{0,40}"
                r"\b(?:khat|khatak|khat-khat|tak\s*tak|tak-tak|awaaz|aawaz|awaz|noise|sound|click\w*|knock\w*|kat\s*kat|kit\s*kit)\b", re.I),
     Symptom("turn_noise", ("Turn karte waqt khat-khat ki awaaz aksar CV joint ya axle ke ghisne se aati hai, kabhi suspension "
                            "ke link ya bush se bhi.",
                            "A clicking noise while turning usually comes from a worn CV joint or axle, sometimes a "
                            "suspension link or bush."), _CAREFUL, "/category/car-suspension-work")),
    (re.compile(r"\b(?:accelerat\w*|race\s+(?:de\w*|di\w*|daba\w*)|dabane\s+par|pickup\s+lete|speed\s+badha\w*|gas\s+dabane)\b[^.?!]{0,40}"
                r"\b(?:jhatk\w*|jerk\w*|atak\w*|miss\w*|hichki\w*|thithak\w*)\b|\b(?:jhatk\w*|jerk\w*)\b[^.?!]{0,30}\baccelerat\w*", re.I),
     Symptom("jerk", ("Accelerator dabane par jhatka aksar spark plug ya ignition coil, fuel filter, ya clutch ke slip hone se "
                      "hota hai.",
                      "Jerking when you accelerate usually comes from spark plugs or an ignition coil, a fuel filter, or a "
                      "slipping clutch."), _CAREFUL, _INSPECT)),
    # "gaadi ka temperature bahut badh gaya" (2026-11-28 QA r2: an adverb in between missed it)
    (re.compile(r"\b(?:overheat\w*|over\s+heat\w*|temperature\s+(?:\w+\s+)?(?:badh|upar|high|red)\w*|temp\s+(?:\w+\s+)?(?:badh|upar|high)\w*|"
                r"(?:engine|gaadi|car)\s+(?:bahut\s+)?garam\s+ho\w*|heat\s+ho\s+rah\w*|radiator\s+(?:se\s+)?(?:bhaap|paani))\b", re.I),
     Symptom("overheat", ("Gaadi garam hona aksar coolant kam hone, radiator fan ya thermostat ki dikkat se hota hai.",
                          "Overheating usually comes from low coolant, the radiator fan or the thermostat."),
             ("Engine ko nuksaan se bachane ke liye gaadi abhi mat chalaiye, hum pickup ya towing arrange kar dete hain.",
              "To protect the engine, please don't drive it now; we can arrange a pickup or tow."), _INSPECT)),
    (re.compile(r"\bbrake\w*\b[^.?!]{0,30}\b(?:fail\w*|nahi\s+lag\w*|kaam\s+nahi|pedal\s+neeche|spongy|kamzor|weak|not\s+working)\b"
                r"|\b(?:brake\s+fail|brakes?\s+(?:are\s+)?not\s+working)\b", re.I),
     Symptom("brake_fail", ("Brake kamzor lagna aksar brake fluid kam hone, leak ya ghise hue pads se hota hai.",
                            "Weak brakes usually come from low brake fluid, a leak or worn pads."),
             ("Yeh safety ka mamla hai: gaadi bilkul mat chalaiye, hum pickup ya towing arrange kar dete hain.",
              "This is a safety matter: please don't drive the car; we can arrange a pickup or tow."),
             "/category/car-brake-wheel-maintenance")),
]
DASH_RE = re.compile(r"\b(?:dashboard|meter|cluster|console)\b[^.?!]{0,40}\b(?:light|lamp|sign|symbol|indicator|batti|warning)\b"
                     r"|\b(?:yellow|orange|peeli|peela|pili|red|laal|lal|amber)\s+(?:colou?r\s+(?:ki|ka)\s+)?(?:light|lamp|batti|sign|indicator|warning)\b"
                     r"|\b(?:warning|check\s+engine|engine)\s+(?:light|lamp)\b|\bindicator\s+(?:jal|on|aa)\w*", re.I)


def _dash_symptom(t: str) -> Symptom:
    red = re.search(r"\b(red|laal|lal)\b", t, re.I)
    if re.search(r"\b(battery|batri|charging)\b", t, re.I):
        return Symptom("dash_battery", ("Battery wali light aksar charging system ki dikkat batati hai, jaise alternator ya "
                                        "uski belt, ya battery khud.",
                                        "The battery light usually points to the charging system, such as the alternator or "
                                        "its belt, or the battery itself."), _CAREFUL, "/category/car-battery")
    if re.search(r"\b(oil|temperature|temp|brake|abs)\b", t, re.I) or red:
        return Symptom("dash_red", ("Laal warning light aksar oil pressure, engine temperature ya brake ki chetavni hoti hai.",
                                    "A red warning light usually means oil pressure, engine temperature or brakes."),
                       ("Laal light jal rahi ho toh gaadi rok dijiye aur mat chalaiye, hum pickup ya towing arrange kar dete hain.",
                        "With a red light on, please stop and don't drive; we can arrange a pickup or tow."), _INSPECT)
    return Symptom("dash_yellow", ("Peeli ya orange light aksar check-engine, ABS ya kisi sensor ki warning hoti hai; "
                                   "scanner se code padh kar pata chalta hai.",
                                   "A yellow or orange light is usually a check-engine, ABS or sensor warning; a scan reads "
                                   "the code."),
                   ("Aam taur par gaadi dheere chala kar la sakte hain, par agar light blink kare ya gaadi jhatke de, toh mat "
                    "chalaiye.",
                    "You can usually drive it slowly to us, but if the light blinks or the car jerks, don't drive it."), _INSPECT)


# 2026-11-28 QA r3: vague symptoms got the page menu ("start karne pe khat khat, start nahi hoti" -> Emergency page,
# "steering ek side kheech rahi hai" -> Wheel Alignment menu, "neeche se oil tapak raha hai" / "mileage kam ho gaya"
# -> Repairs menu). Matched after fix_typos(); brake / clutch / AC noises and highway steering vibration have curated
# kb rows (kb_route / the fast path answer them), so they are not claimed here.
_NOISE = (r"(?:awaaz|awaaze|noise|noises|sound|sounds|khat\s*-?\s*khat|khad\s*-?\s*khad|kat\s*-?\s*kat|tak\s*-?\s*tak|"
          r"thak\s*-?\s*thak|ghar\s*-?\s*ghar|ghur\s*-?\s*ghur|cheen\s*-?\s*cheen|chee+\s*-?\s*chee+|rattl\w*|squeak\w*|"
          r"knock\w*|clunk\w*|grind\w*|whin\w*|humming|clicking|ticking|tick\s*-?\s*tick)")
EXTRA_SYMPTOMS: list[tuple[re.Pattern, Symptom]] = [
    (re.compile(r"\bstart\w*\b[^.?!]{0,30}\b(?:nahi|na\s+ho\w*|mushkil|problem|dikkat|issue|der\s+se|late)\b"
                r"|\b(?:won'?t|wont|doesn'?t|does\s+not|not|hard\s+to|difficult\s+to|trouble)\s+start\w*"
                r"|\bstarting\s+(?:problem|issue|trouble|dikkat)|\bself\s+nahi\s+(?:le|lag)\w*", re.I),
     Symptom("no_start", ("Gaadi start na hona, khaas kar click ya khat-khat ki awaaz ke saath, aksar kamzor battery ya "
                          "starter motor ki dikkat se hota hai; kabhi fuel supply se bhi.",
                          "A car that won't start, especially with a click or knocking sound, usually has a weak battery "
                          "or a starter motor problem; sometimes it is the fuel supply."),
             ("Baar baar self mat maariye; hum jump-start ya pickup arrange kar dete hain.",
              "Please don't keep cranking it; we can arrange a jump-start or a pickup."), "/category/car-battery")),
    (re.compile(r"\b(?:steering|gaadi|gadi|car)\b[^.?!]{0,30}\b(?:ek\s+(?:side|taraf|or)|left|right|baaye\w*|baye\w*|daaye\w*|daye\w*|side)\b"
                r"[^.?!]{0,20}\b(?:kheech|khinch|khich|kheench|ja\s+rah\w*|jaati|jati|jaata|bhaag|pull)\w*"
                r"|\bpull\w*\s+(?:to\s+)?(?:the\s+|one\s+)?(?:left|right|one\s+side|side)\b|\bdrifts?\s+to\s+(?:the\s+)?(?:left|right)", re.I),
     Symptom("pulls_side", ("Gaadi ya steering ka ek taraf kheechna aksar wheel alignment bigadne ya tyre pressure kam-zyada "
                            "hone se hota hai; sirf brake lagate waqt ho toh brake caliper bhi ho sakta hai.",
                            "A car or steering pulling to one side usually means the wheel alignment is off or the tyre "
                            "pressures differ; if it only happens when braking, it can be a brake caliper."),
             _CAREFUL, "/wheel-alignment-service")),
    (re.compile(r"\b(?:oil|engine\s+oil|mobil|grease|coolant|paani|pani|water|liquid|fluid)\b[^.?!]{0,30}"
                r"\b(?:leak\w*|tapak\w*|tapk\w*|gir\s+rah\w*|nikal\s+rah\w*|drip\w*|seep\w*|reh\s+jata)"
                r"|\bleak\w*\b[^.?!]{0,20}\b(?:oil|coolant)\b|\b(?:oil|coolant)\s+(?:kam\s+ho\s+ja|khatam\s+ho\s+ja)\w*", re.I),
     Symptom("fluid_leak", ("Neeche oil tapakna aksar engine ke oil seal, sump gasket ya gearbox seal ke leak se hota hai; "
                            "hara ya gulabi paani ho toh coolant leak ho sakta hai, aur AC chalane par saaf paani tapakna normal hai.",
                            "Oil dripping under the car usually comes from an engine oil seal, the sump gasket or a gearbox "
                            "seal; green or pink fluid can be a coolant leak, and clear water while the AC runs is normal."),
             ("Thoda leak ho toh oil level dekh kar dheere la sakte hain; oil ki light jale ya zyada tapke toh mat chalaiye, "
              "pickup arrange ho jayega.",
              "If it is a small leak you can check the oil level and drive in slowly; if the oil light comes on or it "
              "drips a lot, don't drive it, we can arrange a pickup."), _INSPECT)),
    (re.compile(r"\b(?:mileage|average|fuel\s+efficiency|fuel\s+economy)\b[^.?!]{0,30}\b(?:kam|gir\w*|ghat\w*|low|drop\w*|down|bad|"
                r"poor|kharab|reduc\w*|less|dropped)\b|\b(?:kam|low|poor|bad|less)\s+(?:mileage|average)\b"
                r"|\b(?:petrol|diesel|fuel|cng)\s+(?:zyada|jyada|bahut|more|too\s+much)\s+(?:\w+\s+)?(?:kha|pee|pi|lag|kharch|use|consum)\w*", re.I),
     Symptom("mileage_drop", ("Mileage achanak girna aksar tyre pressure kam hone, ganda air filter, ya spark plug ya injector "
                              "ki dikkat se hota hai; kabhi brake jam hona ya clutch slip bhi wajah hoti hai.",
                              "A sudden drop in mileage usually comes from low tyre pressure, a dirty air filter, or spark "
                              "plugs or injectors; sometimes a sticking brake or a slipping clutch."),
             ("Gaadi chala sakte hain, par check jaldi karwa lijiye.",
              "You can keep driving it, but get it checked soon."), "/category/regular-car-service")),
    (re.compile(r"\bpick\s*-?\s*up\b[^.?!]{0,20}\b(?:kam|nahi\s+(?:le|de|aa)\w*|weak|slow|down|kharab|gayab|chala\s+gaya|low|"
                r"khatam)\b|\b(?:power|pickup)\s+(?:loss|kam|nahi|low)\b|\blos(?:es|ing|t)?\s+power\b|\bno\s+power\b"
                r"|\bsluggish\b|\b(?:gaadi|gadi|car)\s+(?:kheench|kheech|khinch)\s+nahi\s+(?:rahi|pa\w*)|\bchadhai\s+(?:par|pe)\s+(?:nahi|ruk)\w*", re.I),
     Symptom("power_loss", ("Pickup kam lagna aksar choked air ya fuel filter, ghise spark plug, ya clutch slip hone se hota "
                            "hai; kabhi koi sensor bhi.",
                            "Low pickup usually comes from a choked air or fuel filter, worn spark plugs or a slipping "
                            "clutch; sometimes a sensor."), _CAREFUL, _INSPECT)),
    (re.compile(r"\b(?:gaddh\w*|gadd?he|potholes?|speed\s*-?\s*breakers?|breakers?|bumps?|uchal\w*|rough\s+road|kharab\s+road|"
                r"kachchi?\s+road)\b[^.?!]{0,40}" + _NOISE + r"|" + _NOISE + r"[^.?!]{0,40}\b(?:gaddh\w*|gadd?he|potholes?|"
                r"speed\s*-?\s*breakers?|breakers?|bumps?)\b", re.I),
     Symptom("bump_noise", ("Gaddhe ya speed breaker par khat-khat ki awaaz aksar ghise shock absorber, suspension bush ya "
                            "link rod se aati hai.",
                            "A knocking noise over potholes or speed breakers usually comes from worn shock absorbers, "
                            "suspension bushes or link rods."), _CAREFUL, "/category/car-suspension-work")),
    (re.compile(r"\bengine\b[^.?!]{0,30}" + _NOISE + r"|" + _NOISE + r"[^.?!]{0,20}\bengine\b|\btappet\w*", re.I),
     Symptom("engine_noise", ("Engine se awaaz aksar dheeli ya ghisi belt, tappet, ya engine mounting se aati hai; oil kam "
                              "hone par bhi awaaz badhti hai.",
                              "Engine noise usually comes from a loose or worn belt, the tappets or an engine mounting; low "
                              "oil can make it louder too."),
             ("Oil ki light jale ya awaaz tez ho jaaye toh mat chalaiye; warna dheere la sakte hain.",
              "If the oil light comes on or the noise gets loud, don't drive it; otherwise drive in slowly."), _INSPECT)),
    (re.compile(r"\b(?:vibrat\w*|vibration|kaanp\w*|kanp\w*|kamp\w*|thartha\w*|hil\s+rah\w*|hilti|shaking|shakes|shake|wobbl\w*)\b", re.I),
     Symptom("vibration", ("Gaadi mein vibration aksar engine mounting ghisne ya wheel balancing bigadne se hoti hai; sirf "
                           "brake lagate waqt ho toh brake disc bhi ho sakti hai.",
                           "Vibration usually comes from worn engine mountings or wheels out of balance; if it only "
                           "happens when braking, it can be the brake discs."), _CAREFUL, _INSPECT)),
    (re.compile(r"\b(?:jhatk\w*|jerk\w*|hichki\w*|misfir\w*|atak\s*-?\s*atak|ruk\s*-?\s*ruk\s+ke\s+chal\w*)\b", re.I),
     Symptom("jerk_any", ("Gaadi ke jhatke aksar spark plug ya ignition coil, fuel filter, ya clutch ya engine mounting ki "
                          "dikkat se hote hain.",
                          "Jerking usually comes from spark plugs or an ignition coil, a fuel filter, or the clutch or "
                          "engine mountings."), _CAREFUL, _INSPECT)),
    (re.compile(r"\b(?:smell\w*|badbu|badboo|bdbu|gandh|stink\w*|odou?r|ajeeb\s+(?:si\s+)?(?:bu|boo))\b", re.I),
     Symptom("odd_smell", ("Gaadi mein ajeeb smell aksar AC ya cabin filter mein nami aur fungus se, ya carpet ke neeche paani "
                           "jamne se aati hai; meethi si smell coolant leak ki ho sakti hai.",
                           "An odd smell in the car usually comes from damp and mould in the AC or cabin filter, or water "
                           "under the carpet; a sweet smell can be a coolant leak."),
             ("Petrol, gas ya jalne jaisi smell ho toh gaadi turant rokiye aur engine band kar dijiye.",
              "If it smells of fuel, gas or burning, stop the car and switch off the engine right away."), _INSPECT)),
    (re.compile(r"\b(?:gaadi|gadi|car|my\s+car)\b[^.?!]{0,30}" + _NOISE + r"|" + _NOISE + r"[^.?!]{0,30}\b(?:gaadi|gadi|car|chalte|"
                r"chalate|driving|while\s+driving)\b|\b(?:ajeeb|strange|weird|odd|unusual)\s+(?:si\s+)?" + _NOISE, re.I),
     Symptom("noise", ("Gaadi se awaaz aksar suspension ke bush ya link, engine belt, ya wheel bearing se aati hai; awaaz kab "
                       "aati hai, brake lagate, turn karte, gaddhe par ya chalte hue, yeh bata dein toh aur theek bata paungi.",
                       "A noise usually comes from suspension bushes or links, an engine belt or a wheel bearing; tell me "
                       "when it happens, braking, turning, over bumps or while driving, and I can narrow it down."),
             _CAREFUL, _INSPECT)),
]
_NOT_SYMPTOM_RE = re.compile(r"\b(?:sound\s+system|music|speaker\w*|stereo|horn|cleaning|clean|safai|wash\w*|dry\s+clean\w*|"
                             r"perfume|freshener|polish\w*)\b", re.I)
_KB_OWNS_RE = re.compile(r"\b(?:brakes?|braking|clutch)\b", re.I)          # brake / clutch noise: their kb rows answer
_HIGHWAY_VIB_RE = re.compile(r"\bsteering\b[^.?!]{0,40}\b(?:vibrat\w*|vibration|kaanp\w*|hil\w*|shak\w*)|\b(?:vibrat\w*|vibration)\b"
                             r"[^.?!]{0,30}\bsteering\b", re.I)


def symptom(text: str) -> Symptom | None:
    t = fix_typos(text or "")
    if re.search(r"\b(ac|a\.c|aircon)\b", t, re.I) and not re.search(r"\b(dhu\w*|smoke|dashboard)\b", t, re.I):
        return None                      # "AC se garam hawa / AC se smell": the AC flow knows that
    if is_fuel_leak(t):
        return None                      # persona/guardrails.py owns a fuel / gas leak (and, before this, failing brakes)
    for rx, sym in SYMPTOMS:
        if rx.search(t):
            return sym
    if DASH_RE.search(t):
        return _dash_symptom(t)
    if _NOT_SYMPTOM_RE.search(t) or _HIGHWAY_VIB_RE.search(t):
        return None
    for rx, sym in EXTRA_SYMPTOMS:
        if rx.search(t):
            if sym.key in ("noise", "vibration", "engine_noise", "bump_noise") and _KB_OWNS_RE.search(t):
                return None
            if sym.key == "power_loss" and re.search(r"\b(?:charge\w*|free|drop|price|cost|kitne|kitna|book\w*|chahiye|"
                                                     r"karwa\w*|kar\s+do|kar\s+loge|service)\b", t, re.I):
                return None              # "pickup ka charge kam karo": the pickup service, not engine power
            return sym
    return None


SYMPTOM_TAIL = ("Pakka inspection se hi pata chalega.", "An inspection will tell for sure.")
SYMPTOM_OFFER = ("Main inspection book kar doon?", "Shall I book an inspection?")


def symptom_reply(sym: Symptom, en: bool) -> str:
    L = 1 if en else 0
    lead = ("Ho sakta hai: " if not en else "It could be this: ")
    body = sym.line[L]
    body = body[0].lower() + body[1:] if not en else body[0].lower() + body[1:]
    # one sentence for the causes + "an inspection tells for sure": with the drive line and the offer the reply stays
    # within server/app.py's 3-sentence cap, which kept the first two and the question and dropped the drive line
    tail = SYMPTOM_TAIL[L]
    parts = [lead + body.rstrip(" .") + "; " + tail[0].lower() + tail[1:]]
    if sym.drive[L]:
        parts.append(sym.drive[L])
    return " ".join(parts)


# ------------------------------------------------------------------------------------------------ fixed answers
CASH_GST = ("Ji, cash payment bilkul le lete hain. Lekin hamara har bill GST ke saath hi banta hai, bina bill ke kaam nahi "
            "hota. Koi discount ya offer chal raha ho toh team estimate ke time bata degi.",
            "Yes, we accept cash. But every bill we make includes GST; we don't work without a bill. If there's a discount "
            "or offer running, the team will tell you with the estimate.")
CASH_GST_RE = re.compile(r"\b(?:gst|bill|invoice|receipt|pakka\s+bill|kachha\s+bill|kacha\s+bill)\b[^.?!]{0,25}\b(?:mat|nahi|na|bina|without|no|skip|hata\w*)\b"
                         r"|\b(?:bina|without|no)\s+(?:gst|bill|invoice)\b"
                         r"|\bcash\b[^.?!]{0,30}\b(?:kam|discount|sasta|sasti|less|cut|chhoot|chhut|concession|cheaper)\b"
                         r"|\b(?:kam|discount|sasta|less|chhoot)\b[^.?!]{0,20}\bcash\b", re.I)
HYPO_RE = re.compile(r"\b(agar|if|suppose|maan\s+lo|maano|god\s+forbid|kabhi|kahin)\b", re.I)
SEIZE_RE = re.compile(r"\b(seiz\w*|seez\w*|sieze\w*|jam\s+ho\w*|lock\s+ho\w*|engine\s+(?:kharab|khatam|udd?|fat|phat|band\s+ho)\w*|"
                      r"engine\s+(?:gaya|gayi)|gearbox\s+(?:kharab|gaya)|total\s+loss)\b", re.I)
FLOOD_RE = re.compile(r"\b(flood\w*|doob\w*|dub\s+gay\w*|dubi|paani\s+mein|pani\s+mein|paani\s+bhar\w*|pani\s+bhar\w*|"
                      r"water\s*logg\w*|hydro\s*lock\w*|baarish\s+(?:ka|ke)\s+paani|submerged|under\s+water)\b", re.I)
INSURANCE_RE = re.compile(r"\b(insurance|insurence|bima|beema|claim|cover\w*|policy)\b", re.I)
SEIZE_LINE = ("Iska fixed kharcha abhi batana sahi nahi hoga ji; engine seize hone par kharcha nuksaan par depend karta hai, "
              "kabhi chhoti repair, kabhi overhaul. Team inspection karke hi estimate deti hai.",
              "I can't give a fixed figure for that; if an engine seizes the cost depends on the damage, sometimes a small "
              "repair, sometimes an overhaul. The team gives the estimate after inspection.")
FLOOD_LINE = ("Paani se engine ka nuksaan insurance mein cover hoga ya nahi, yeh aapki policy par depend karta hai; aam taur "
              "par iske liye engine protect add-on chahiye hota hai. Team aapki policy dekh kar confirm karegi, aur claim mein "
              "hum poori madad karte hain. Paani mein doobi gaadi ko start mat kijiye, pickup arrange ho sakta hai.",
              "Whether water damage to the engine is covered depends on your policy; usually it needs an engine protect "
              "add-on. The team will check your policy and confirm, and we help with the whole claim. Please don't start "
              "a car that's been under water; we can arrange a pickup.")
FLOOD_COST_LINE = ("Paani se hua nuksaan gaadi dekh kar hi pata chalta hai, isliye abhi koi number batana sahi nahi hoga; team "
                   "inspection ke baad estimate degi. Paani mein doobi gaadi ko start mat kijiye, pickup arrange ho sakta hai.",
                   "Water damage can only be judged by seeing the car, so I won't guess a number; the team gives the "
                   "estimate after inspection. Please don't start a car that's been under water; we can arrange a pickup.")
WARRANTY_OUT = ("Aam taur par nahi ji. Agar service company ke schedule ke hisaab se aur genuine ya OEM-spec parts se hoti hai, "
                "toh manufacturer warranty bani rehti hai, aur hum har service ka bill aur record dete hain. Aapki car ki exact "
                "warranty terms team confirm kar degi.",
                "Usually not. If the service follows the manufacturer's schedule with genuine or OEM-spec parts, the "
                "manufacturer warranty stays valid, and we give a bill and record for every service. The team will confirm "
                "your car's exact warranty terms.")
WARRANTY_OUT_RE = re.compile(r"\bwarranty\b", re.I)
OUTSIDE_RE = re.compile(r"\b(bahar|outside|third[\s-]*party|local\s+(?:garage|workshop|mechanic)|non[\s-]*dealer|aapke\s+(?:yahan|yaha|paas)|"
                        r"aapse|multi[\s-]*brand|dealer\s+ke\s+alawa|agency\s+ke\s+alawa|company\s+ke\s+alawa|independent)\b", re.I)
VOID_RE = re.compile(r"\b(khatam|void|cancel\w*|chali\s+ja\w*|chala\s+ja\w*|khatm|reh\w*\s+(?:gi|ga)|valid|asar|effect|affect\w*|"
                     r"problem|nuksaan|jayegi|jaegi|hogi|lose|ruk)\b", re.I)
AGENCY_LINE = ("Hamare rates agency ke mukable competitive hote hain, genuine OEM ya OES parts hi lagte hain, aur kaam aapke "
               "approve kiye estimate ke baad hi shuru hota hai. Exact fark aapki car ka estimate dekh kar pata chalega.",
               "Our rates are competitive compared with the dealership, we use only genuine OEM or OES parts, and work starts "
               "only after you approve the estimate. The exact difference shows once you see your car's estimate.")
AGENCY_RE = re.compile(r"\b(agency|dealer\w*|authori[sz]ed|showroom|company\s+(?:service|workshop))\b[^.?!]{0,30}\b(sasta|sasti|saste|cheap\w*|kam|"
                       r"mehe?nga|costly|expensive|compare\w*|fark|better|accha|achha|difference|vs)\b"
                       r"|\b(sasta|sasti|cheap\w*|mehe?nga|compare\w*|better)\b[^.?!]{0,30}\b(agency|dealer\w*|authori[sz]ed|showroom)\b", re.I)
CLAIM_HIT_RE = re.compile(r"\b(thok\w*|thuk\w*|thonk\w*|takkar|takra\w*|accident|maar\s+d\w*|maari|ragad\w*|ghus\s+gay\w*|"
                          r"dent\s+(?:daal|kar|pad)\w*|scratch\s+(?:maar|daal|laga)\w*|bumper\s+(?:toot|ghus|andar)\w*|hit\s+my|rear[\s-]*ended|"
                          r"someone\s+hit|kisi\s+ne)\b", re.I)
CLAIM_Q_RE = re.compile(r"\b(claim|insurance|insurence|bima|beema|cover\w*|cashless)\b", re.I)
CLAIM_LINE = ("Oh, yeh sun ke bura laga ji. Haan, iska insurance claim ho jayega: hum sabhi major insurance companies ke saath "
              "cashless claim coordinate karte hain, surveyor inspection ke baad approval aata hai.",
              "Oh, I'm sorry to hear that. Yes, this can go through insurance: we coordinate cashless claims with all major "
              "insurers, and approval comes after the surveyor's inspection.")
CLAIM_OFFER = ("Main aapka insurance claim book kar doon?", "Shall I book your insurance claim?")


@dataclass
class Fixed:
    key: str
    line: str
    offer: str = ""
    path: str = ""          # the service page that fits (opened, and chosen so a "haan" books it)


# 2026-11-28 QA r3: "Can I wait at the workshop while my car is being serviced?" got "Sure, take your time" (the
# "wait" of "ruko / wait" took it for a pause). No comfort details (lounge, wifi): the kb does not state them.
WAIT_ACT = (r"(?:can\s+i\s+(?:just\s+)?(?:wait|stay|sit)|could\s+i\s+(?:wait|stay)|may\s+i\s+wait|i\s+(?:can|will|'ll|would)\s+"
            r"(?:like\s+to\s+)?wait|is\s+(?:it\s+)?(?:ok|okay|possible)\s+(?:to|if\s+i)\s+wait|wait\s+(?:kar\s+sakt\w*|karna|karun|karu|"
            r"kar\s+lu\w*|kar\s+loon|kar\s+lenge|kar\s+le\w*|karte\s+hain|karenge|kar\s+paun\w*)|ruk\s+(?:sakt\w*|jaun|jau|jaaun|jaye|jayen|"
            r"jaaye)|rukna|baith\s+(?:sakt\w*|ke|kar\s+wait|jaun|jau)|intez?aa?r\s+(?:kar\s+sakt\w*|karna|karu\w*|kar\s+lu\w*)|"
            r"wait\s+(?:there|at|in|while|during|till|until))")
WAIT_PLACE = (r"(?:workshop|centre|center|garage|there|wahan|waha|wahin|wahi|yahan|yaha|while|jab\s+tak|tab\s+tak|during|till|"
              r"until|servic\w*|kaam|repair\w*|being\s+(?:serviced|repaired|done|fixed|worked\s+on))")
WAIT_RE = re.compile(r"\b" + WAIT_ACT + r"\b[^.?!]{0,60}\b" + WAIT_PLACE + r"\b|\b" + WAIT_PLACE + r"\b[^.?!]{0,40}\b" + WAIT_ACT + r"\b"
                     r"|\b(?:waiting\s+(?:area|lounge|room|hall|space)|customer\s+lounge|lounge)\b", re.I)
LOUNGE_RE = re.compile(r"\b(?:waiting\s+(?:area|lounge|room|hall|space)|lounge|sofa|chai|coffee|tea|wifi|wi-fi|ac\s+room|"
                       r"baithne\s+ki\s+jagah)\b", re.I)
WAIT_LINE = ("Ji bilkul, chhote kaam jaise oil change, battery ya chhoti repair mein aap workshop par wait kar sakte hain. Kitna "
             "time lagega, yeh team aapki gaadi aur kaam dekh kar booking ke time confirm kar degi; bade kaam ke liye "
             "complimentary pickup-drop zyada aasaan rehta hai.",
             "Sure, for smaller jobs like an oil change, a battery or a minor repair you can wait at the workshop. The team "
             "will confirm how long it takes for your car and the work when you book; for bigger jobs our complimentary "
             "pickup and drop is easier.")
LOUNGE_LINE = (" Waiting area ki details team confirm kar degi.", " The team can confirm the waiting-area details.")
WAIT_OFFER = ("Booking kar doon?", "Shall I book it?")
LIFE_GENERAL = ("Yeh gaadi, uske manual aur aapki driving par depend karta hai; aam taur par service ke time hum iski condition "
                "check karke batate hain ki kab badalna hai. Aapki car ke liye sahi interval team bata degi.",
                "That depends on the car, its manual and how you drive; we usually check its condition at every service and "
                "tell you when it is due. The team will tell you the right interval for your car.")


def fixed_answer(text: str, en: bool) -> Fixed | None:
    t, L = text or "", 1 if en else 0
    tf = fix_typos(t)
    if WAIT_RE.search(tf) and not BOOK_NOW_RE.search(t):
        line = WAIT_LINE[L]
        if LOUNGE_RE.search(tf):            # two sentences + the offer: within the 3-sentence cap
            line = line.split(". ", 1)[0] + "." + LOUNGE_LINE[L]
        return Fixed("wait_workshop", line, WAIT_OFFER[L])
    if LIFE_RE.search(tf) and not DURATION_ASK_RE.search(tf) and LIFE_PART_RE.search(tf) and not life_route(tf):
        return Fixed("life_general", LIFE_GENERAL[L], SYMPTOM_OFFER[L], _INSPECT)
    if CASH_GST_RE.search(t):
        return Fixed("cash_gst", CASH_GST[L])
    if FLOOD_RE.search(t) and (INSURANCE_RE.search(t)):
        return Fixed("flood_insurance", FLOOD_LINE[L], CLAIM_OFFER[L], "/insurance-claim")
    if FLOOD_RE.search(t) and (HYPO_RE.search(t) or PRICE_ATTR.search(t)):
        return Fixed("flood_cost", FLOOD_COST_LINE[L], SYMPTOM_OFFER[L], _INSPECT)
    if SEIZE_RE.search(t) and (HYPO_RE.search(t) or PRICE_ATTR.search(t)):
        return Fixed("seize_cost", SEIZE_LINE[L], SYMPTOM_OFFER[L], _INSPECT)
    if (WARRANTY_OUT_RE.search(t) and OUTSIDE_RE.search(t) and VOID_RE.search(t)
            and not re.search(r"\bextend\w*|warranty\s+plan|badha\w*\b", t, re.I)):
        return Fixed("warranty_outside", WARRANTY_OUT[L])
    if CLAIM_HIT_RE.search(t) and CLAIM_Q_RE.search(t):
        return Fixed("hit_claim", CLAIM_LINE[L], CLAIM_OFFER[L], "/insurance-claim")
    if AGENCY_RE.search(t):
        return Fixed("agency", AGENCY_LINE[L])
    if EMI_RE.search(tf) and EMI_BILL_RE.search(tf) and not EMI_CAR_BUY_RE.search(tf):
        return Fixed("emi_payment", EMI_LINE[L])
    if GREET_ONLY_RE.match(t):
        return Fixed("greeting", GREET_LINE[L])
    return None


# a bare "hello" / "hi" / "namaste" mid-call waited 1.6-4.4 s on the model for one line (2026-12-01 e2e bench)
GREET_ONLY_RE = re.compile(r"^\W*(?:hello+|helo|hi+|hey+|namaste|namaskar|hii+)(?:\s+(?:ji|neha|there|madam|mam|ma'am))?\W*$",
                           re.I)
GREET_LINE = ("Ji, namaste! Bataiye, gaadi mein kya help chahiye?", "Hello! Tell me, how can I help with your car?")


# 2026-12-01 e2e QA: "kya EMI pe payment ho sakta hai" (the repair bill) got the out-of-scope line, which is for a car
# loan / buying a car. The payment modes are the kb's own (cash, card, online); EMI itself is not stated anywhere, so
# the team confirms it (never a yes or no from Neha).
EMI_RE = re.compile(r"\b(?:emi|e\.m\.i|installments?|instalments?|kisht\w*|kiston)\b", re.I)
EMI_BILL_RE = re.compile(r"\b(?:pay\w*|bill|service\w*|servicing|repair\w*|kaam|work|job|estimate|kharcha|option|available|"
                         r"milega|milegi|milti|milta|hota|hoti|ho\s+sakta|ho\s+sakti|ho\s+jayega|karte|card|accept\w*)\b", re.I)
EMI_CAR_BUY_RE = re.compile(r"\b(?:gaadi|gadi|car)\s+(?:kh?a?ree?d\w*|lena|leni|loan)|\b(?:kh?a?ree?d\w*|buy\w*|purchase\w*)\b|"
                            r"\bcar\s+loan|\bemi\s+(?:pe|par|on)\s+(?:gaadi|gadi|car)\b|\bnayi\s+(?:gaadi|car)\b|\bnew\s+car\b", re.I)
EMI_LINE = ("Payment cash, card ya online payment se ho jaata hai. EMI ka option hai ya nahi, yeh hamari team aapko confirm "
            "kar degi.",
            "You can pay by cash, card or online payment. Whether an EMI option is available, our team will confirm for you.")


# ------------------------------------------------------------------------------------------------ long messages
Q_CUE_RE = re.compile(r"\?|\b(kya|kitn\w+|kab|kaise|kahan|kaun\w*|kyun|kyon|ho\s+jayeg\w*|ho\s+jaega|milega|milegi|sakte|sakta|"
                      r"sakti|karoge|karte\s+ho|karti\s+ho|hoga|hogi|chahiye|batao|bataiye|what|how|when|where|which|can|could|"
                      r"will|would|do\s+you|is\s+it|should)\b", re.I)
CLAUSE_RE = re.compile(r"[.!?;]+|,|\s(?:lekin|magar|but|toh|to|so)\s", re.I)


def question_clause(text: str, min_words: int = 16) -> str:
    """In a long message, the clause that holds the question (usually the last one); "" when short or none found."""
    t = (text or "").strip()
    if len(t.split()) < min_words:
        return ""
    clauses = [c.strip() for c in CLAUSE_RE.split(t) if c and c.strip() and len(c.split()) >= 2]
    for c in reversed(clauses):
        if Q_CUE_RE.search(c):
            return c
    return clauses[-1] if clauses else ""


OVERVIEW_CUE_RE = re.compile(r"\b(sab\s+kuch\s+ek\s+(?:hi\s+)?jagah|ek\s+hi\s+jagah\s+(?:sab|par\s+sab)|all\s+in\s+one|one[\s-]*stop|"
                             r"sab\s+kuch\s+(?:ho\s+jaye|milta|karte)|everything\s+(?:in\s+one|under\s+one))\b", re.I)


# "aap kon kon si servises dete ho" (2026-11-28 QA): the misspelt "which services do you offer" missed
# llm/pages.py's overview ("kaun kaun" / "services" only). A doubled which-word, or one plus an offer verb.
_SERVICE_WORD = r"(?:servi\w*|sarvi\w*|sarvis\w*|serwi\w*|sevic\w*|sewa\w*|seva\w*|kaam)"
SERVICES_ASK_RE = re.compile(r"\b(?:kaun|kon|kya)\s*[-‐]?\s*(?:kaun|kon|kya)\s*(?:s[ieaou]\s+|ki\s+)?" + _SERVICE_WORD + r"\b|"
                             r"\b(?:kaun|kon|kaunsi|konsi|kounsi)\s*(?:s[ieaou]\s+)?" + _SERVICE_WORD +
                             r"\s+(?:dete|deti|karte|karti|provide|offer|milt\w*|hot\w*|available)\b", re.I)


def wants_everything(text: str) -> bool:
    """"main ek aisi jagah dhoondh raha tha jahan sab kuch ho jaye", "aap kon kon si servises dete ho": a services
    overview, not a greeting."""
    t = text or ""
    return bool(OVERVIEW_CUE_RE.search(t) or SERVICES_ASK_RE.search(t))


GREET_RE = re.compile(r"^\s*(?:namaste|namaskar|hello|hi)[!,.]?\s+(?:main|i'?m|i\s+am|this\s+is)\s+\w+[^.!?]*?[.!?]\s*", re.I)


def drop_greeting(text: str) -> str:
    """"Namaste! Main Neha, Auto Car Repair se. Aapki gaadi..." mid-call: the greeting sentence goes, the rest stays."""
    return GREET_RE.sub("", text or "", count=1)


# ------------------------------------------------------------------------------------- questions with a kb row
# 2026-11-28 QA: a few questions the curated knowledge answers exactly were lost on the way: "HDFC Ergo se claim
# karna hai, khud se paise dene padenge kya" got the Insurance page intro (the step machine took "paise" for a price
# question), "Towing ka charge kitna hai" the generic "price depends" line, and monsoon-care questions the Emergency
# Services page (the meaning matcher's guess) or "yeh mera area nahi hai". Each topic names a question STORED in its
# kb row, so the fast path matches it exactly and the curated answer is said (its page opens, from the row's url).
@dataclass
class KbRoute:
    key: str
    question: str           # a stored question of the kb row (matched exactly by llm/fastpath.py)
    lead: str = ""          # said before the answer (Hinglish, English)
    lead_en: str = ""


INSURER_RE = re.compile(r"\b(hdfc|ergo|icici|lombard|bajaj|allianz|tata\s*aig|reliance|go\s*digit|digit|acko|sbi\s+general|"
                        r"new\s+india|oriental|united\s+india|national\s+insurance|iffco|tokio|cholamandalam|kotak|"
                        r"royal\s+sundaram|liberty|future\s+generali|shriram|zuno|magma)\b", re.I)
OWN_PAY_RE = re.compile(r"\b(khud|apni\s+jeb|apne\s+paise|apne\s+pocket|pocket\s+se|out\s+of\s+(?:my\s+)?pocket|have\s+to\s+pay|"
                        r"pay\s+anything|reimburs\w*)\b|"
                        r"\b(paise|paisa|pay|payment|kuch|kitna|amount)\b[^.?!]{0,25}?\b(dena|dene|deni|bharna|bharne|karna|karni)\s+"
                        r"(?:padeg\w*|padta|padti|pade\w*|hoga|hogi)\b", re.I)
CLAIM_TOPIC_RE = re.compile(r"\b(claim|clame|insurance|insurence|bima|beema|cashless|cashles|policy|insurer)\b", re.I)
MONSOON_RE = re.compile(r"\b(monsoon|mansoon|baarish|barish|baris|barsaat|barsat|rainy\s+season|rains?|raining)\b", re.I)
MONSOON_CARE_RE = re.compile(r"\b(dhyan|dhyaan|care|check\w*|tips?|prepare|prep|taiyaar\w*|taiyar\w*|ready|bachaa?v|bacha\w*|"
                             r"maintain\w*|maintenance|precaution\w*|savdhani)\b|\bkya\s+(?:karein|karen|karna|karu|karun)\b",
                             re.I)
TOW_RE = re.compile(r"\b(tow\w*|toe\s+kar\w*|crane|flat\s*bed|recovery\s+van)\b", re.I)
TOW_PRICE_RE = re.compile(r"\b(charges?|kharch\w*|paise|paisa|price|rate|cost|fees?|kitne\s+ka|kitne\s+ki|kitna\s+(?:lag\w*|pad\w*|"
                          r"hoga|lete|loge|hai)|how\s+much|surge|extra\s+(?:paisa|charge))\b", re.I)


# 2026-11-28 QA r2: three more questions with a curated row that the meaning matcher swallowed ("Manali ja rahe hain,
# gaadi check karwani hai" -> "which service?", "pichli baar theek karwaya, phir aa gaya" -> "not my area", "subah de
# du to shaam ko milegi" -> the Repairs page)
TRIP_RE = re.compile(r"\b(trip|road\s*trip|long\s+drive|lambi\s+(?:drive|trip|yatra|journey)|highway\s+(?:trip|drive|jaana|ja)\w*|"
                     r"outstation|safar|yatra|journey|vacation|holiday\s+pe|ghoomne|ghumne|pahad\w*|hills?|manali|shimla|"
                     r"mussoorie|nainital|rishikesh|haridwar|dehradun|jaipur|agra|ladakh|leh|kashmir|goa|kasauli|dharamshala|"
                     r"mcleodganj|chandigarh|amritsar|udaipur|jim\s+corbett)\b", re.I)
TRIP_CHECK_RE = re.compile(r"\b(check\w*|inspect\w*|dekh\w*|dikha\w*|jaanch|taiyaar\w*|taiyar\w*|tayyar\w*|ready|prepare|"
                           r"service\w*|theek\s+(?:hai|h)\s+(?:na|kya))\b", re.I)
TRIP_GO_RE = re.compile(r"\b(ja\s+rah\w*|jaa\s+rah\w*|jaana|jana|jaenge|jayenge|jaunga|jaungi|going|plan\w*|nikal\w*|"
                        r"trip|drive|safar|yatra|journey|before|pehle)\b", re.I)
REPEAT_WHEN_RE = re.compile(r"\b(pichh?l[ie]\s+(?:baar|bar|hafte|mahine)|last\s+(?:time|week|month)|pehle\s+bhi|repair\s+ke\s+baad|"
                            r"theek\s+karwa\w*|thik\s+karwa\w*|fix\s+karwa\w*|repair\s+karwa\w*|after\s+(?:the\s+)?(?:repair|fix)\w*|"
                            r"you\s+fix\w*|after\s+you\s+fix\w*|got\s+it\s+(?:fixed|repaired))\b", re.I)
REPEAT_AGAIN_RE = re.compile(r"\b(phir|fir|dobara|dubara|wapas|vapas|again|comes?\s+back|came\s+back|returns?|wahi\s+(?:problem|dikkat)|"
                             r"same\s+(?:problem|issue|dikkat))\b", re.I)
# a complaint about OUR work ("aapse karwaya tha, phir kharab", "service bekaar thi") stays the apology + senior team
REPEAT_COMPLAINT_RE = re.compile(r"\b(kharab\s+(?:ki|kiya|kar\s+di)|bekaar|bekar|ghatiya|bakwas|worst|bad|poor|complaint|shikayat|"
                                 r"scratch\w*|damage\w*|toot\w*|aapse|tumse|aapne|tumne|from\s+you|with\s+you)\b", re.I)
MORNING_RE = re.compile(r"\b(subah|morning|office\s+jaate|office\s+jate|9\s*(?:am|baje)|10\s*(?:am|baje))\b", re.I)
EVENING_RE = re.compile(r"\b(shaam|sham|evening|same\s+day|usi\s+din|lautte|lot\w*\s+waqt|wapas\s+aate)\b", re.I)
COLLECT_RE = re.compile(r"\b(mil\s+ja\w*|milegi|milega|mil\s+sakti|le\s+(?:lu|lunga|loon|jaun|ja\s+sakta)|utha\w*|collect\w*|pick\w*|"
                        r"back|wapas|ready|ho\s+ja\w*|de\s+do(?:ge)?|return\w*)\b", re.I)
BOOK_NOW_RE = re.compile(r"\bbook\w*|बुक|\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{3,4}\b", re.I)


# 2026-11-28 QA r3: lifespan / interval questions, warranty questions (English too), and symptoms with a curated row.
# Each names a question STORED in its kb row (llm/fastpath.py matches it exactly); the most specific topic first.
LIFE_TOPICS: tuple[tuple[str, re.Pattern, str], ...] = tuple((k, re.compile(rx, re.I), q) for k, rx, q in (
    ("ppf", r"\b(?:ppf|paint\s+protection\s+film)\b", "PPF kitne saal chalta hai?"),
    ("teflon_wax", r"\b(?:teflon|wax\w*)\b", "Ceramic, Teflon aur wax mein kya fark hai?"),
    ("ceramic", r"\b(?:ceramic|nano\s+coating|9h)\b", "Ceramic coating kitne saal chalti hai?"),
    ("anti_rust", r"\b(?:anti\s*-?\s*rust|underbody|rust\s+coating)\b", "Anti rust coating kitne saal chalti hai?"),
    ("wiper", r"\bwipers?\b", "Wiper blade kitne din chalte hain?"),
    ("rotation", r"\brotat\w*", "tyre rotation kitne km pe karwana chahiye"),
    ("alignment", r"\balign\w*", "Wheel alignment kitni baar karwani chahiye?"),
    ("brake_pad", r"\b(?:brake\s*-?\s*pads?|pads?)\b", "Brake pad kab badalne chahiye?"),
    ("clutch", r"\bclutch\w*", "Clutch kitne km chalta hai?"),
    ("battery_type", r"\bbattery\b(?=[^.?!]*\b(?:types?|kaun\w*|kon\w*|which|brand\w*|mf|tubular|maintenance))"
                     r"|\b(?:types?|kaun\w*|kon\w*|which|brand\w*|mf|tubular)\b[^.?!]{0,30}\bbatter(?:y|ies)\b",
     "Maintenance free battery lagaoge ya tubular?"),
    ("battery", r"\bbatter(?:y|ies)\b", "Delhi mein car battery kitne saal chalti hai?"),
    ("ac_gas", r"\b(?:ac|a\.c|aircon)\b[^.?!]{0,30}\b(?:gas|refill\w*|refrigerant)\b|\b(?:gas|refrigerant)\s+(?:refill\w*|bharwa\w*|bhar\w*|fill\w*)"
               r"|\brefill\w*\b", "AC gas har saal bharwani padti hai kya?"),
    ("ac_service", r"\b(?:ac|a\.c|aircon)\b", ""),        # AC service interval: no row, the general answer
    ("oil", r"\b(?:engine\s+)?oil\b(?!\s+(?:leak|tapak|seal))", "Meri car ka oil kab change karna chahiye?"),
    ("service", r"\b(?:servic\w*|servising|sarvis\w*)\b", "Car service kitne km par karwani chahiye?"),
))
# a part named with no row of its own: the general, cautious answer (fixed_answer)
LIFE_PART_RE = re.compile(r"\b(?:tyres?|tires?|spark\s*plugs?|plugs?|coolant|filters?|belts?|shock\w*|suspension|brake\s+fluid|"
                          r"bulbs?|headlights?|discs?|coating|paint|polish|silencer|exhaust|radiator|bearing\w*|"
                          r"timing\s+belt|chain|engine|gearbox|ac|a\.c|compressor|horn|mats?|seat\s+covers?|accessor\w*)\b", re.I)
# a duration asked as well ("kab badalne chahiye aur kitna time lagta hai"): left to the time answer as before
DURATION_ASK_RE = re.compile(r"\b(?:kitna\s+time\s+lag\w*|kitni\s+der|time\s+lag\w*|der\s+lag\w*|how\s+long\s+(?:will|would|does)\s+"
                             r"(?:it|the\s+\w+|this)\s+take|how\s+long\s+to\s+(?:fix|repair|do|change)|takes?\s+how\s+long)\b", re.I)
WARRANTY_RE = re.compile(r"\b(?:warranty|warranties|guarantee\w*|guaranty)\b", re.I)
# a service with its own warranty row (the fast path answers those), or the manufacturer / extended warranty
WARRANTY_OWN_ROW_RE = re.compile(r"\b(?:ppf|paint\w*|dent\w*|clutch|ac|a\.c|battery|tyres?|tires?|ceramic|coating|extend\w*|"
                                 r"manufacturer|company\s+(?:ki\s+)?warranty|new\s+car|nayi\s+gaadi|gearbox|insurance)\b", re.I)
AC_COOL_RE = re.compile(r"\b(?:ac|a\.c|aircon)\b[^.?!]{0,40}\b(?:thanda|thandak|cool\w*)\b[^.?!]{0,25}\b(?:nahi|na|kam|band|weak|"
                        r"low|not|less|poor)\b|\b(?:ac|a\.c|aircon)\b[^.?!]{0,40}\b(?:not|isn'?t|doesn'?t|stopped|no\s+longer)\s+"
                        r"(?:\w+\s+)?cool\w*|\b(?:ac|a\.c)\b[^.?!]{0,30}\bgaram\s+hawa\b|\b(?:cooling|thandak)\s+(?:bahut\s+)?(?:kam|nahi|weak)\b"
                        r"[^.?!]{0,30}\b(?:ac|a\.c)\b", re.I)
AC_SMELL_RE = re.compile(r"\b(?:ac|a\.c|aircon|vents?)\b[^.?!]{0,40}\b(?:smell\w*|badbu|badboo|bdbu|bu|boo|gandh|stink\w*|odou?r)\b"
                         r"|\b(?:smell\w*|badbu|badboo|gandh|stink\w*|odou?r)\b[^.?!]{0,30}\b(?:ac|a\.c|aircon|vents?)\b", re.I)
BRAKE_NOISE_RE = re.compile(r"\bbrakes?\b[^.?!]{0,40}\b(?:awaaz|noise|sound|squeal\w*|squeak\w*|grind\w*|chee+\w*|cheekh\w*|"
                            r"ghis\w*|chu+\s*chu+)|\b(?:awaaz|noise|sound|squeal\w*|squeak\w*|grind\w*)\b[^.?!]{0,30}\bbrak\w*", re.I)


def life_route(text: str) -> KbRoute | None:
    """A lifespan / interval question about a part with a kb row ("AC gas refill kitne time baad", "how long does a
    car battery last"), or None (no life question, no topic, or a duration asked too)."""
    t = fix_typos(text or "")
    if not LIFE_RE.search(t) or DURATION_ASK_RE.search(t):
        return None
    for key, rx, q in LIFE_TOPICS:
        if rx.search(t):
            if not q:
                return None
            lead = facts_in(t, False, asked=True), facts_in(t, True, asked=True)
            # "...and can you pick up my car from Dwarka?": the fixed facts asked with it, said first
            return KbRoute("life:" + key, q, " ".join(x[1] for x in lead[0]), " ".join(x[1] for x in lead[1]))
    return None


# 2026-12-01 e2e QA: "parts genuine hote hain?" went to the model (~2-4.5 s; once it answered with the bumper-parts
# row), "original parts lagaoge ya duplicate" got the Mercedes/BMW row. Two curated rows say the same thing in other
# words, so the fast path's margin never let either win. A general parts question is routed to the stored question.
PARTS_RE = re.compile(r"\b(?:spare\s*)?parts?\b|\bpurz[ae]\b|पार्ट", re.I)
PARTS_KIND_RE = re.compile(r"\b(?:genuine|geniune|genuin|original|orignal|asli|asal[iy]?|nakli|naqli|duplicate|duplicat|local|"
                           r"oem|oes|aftermarket|after\s*market|company\s+(?:ke|ki|ka|wale|wali)|brand\w*|kaun\w*|kon\w*|"
                           r"which|kis\s+(?:company|brand)|quality)\b", re.I)
# a part / car with its own row (bumper, paint, battery, luxury cars...): the fast path and the retrieval find those
PARTS_OWN_ROW_RE = re.compile(r"\b(?:bumper|paint\w*|batter\w*|tyres?|tires?|oil|mercedes|benz|bmw|audi|volvo|jaguar|luxury|"
                              r"premium|warranty|price|kitne|kitna|cost|rate|insurance|claim)\b", re.I)


EV_RE = re.compile(r"\b(?:electric\s+(?:car|gaadi|gadi|vehicle)|e\.?v\.?s?|electric\s+wali)\b", re.I)
CHARGER_RE = re.compile(r"\bcharg\w*\s+(?:point|station)|\bcharging\b", re.I)    # "EV charging point" has its own row
CNG_RE = re.compile(r"\bcng\b", re.I)


def parts_route(text: str) -> KbRoute | None:
    t = fix_typos(text or "")
    if PARTS_RE.search(t) and PARTS_KIND_RE.search(t) and not PARTS_OWN_ROW_RE.search(t):
        return KbRoute("parts", "Kya aap genuine/original parts lagate hain?")
    return None


def kb_route(text: str) -> KbRoute | None:
    """The stored kb question for a turn this module recognises with certainty, or None."""
    t = text or ""
    tf = fix_typos(t)
    lr = life_route(t)
    if lr:
        return lr
    pr = parts_route(t)
    if pr:
        return pr
    # 2026-12-01 e2e QA: "electric car ki servicing hoti hai aapke yahan?" got the model's "hoti hai" (the kb row says the
    # team confirms which EV work a centre can do); CNG the same. Their curated rows, not a guess.
    if EV_RE.search(tf) and not BOOK_NOW_RE.search(t) and not CHARGER_RE.search(tf) and not PRICE_ATTR.search(tf):
        return KbRoute("ev", "Kya aap electric car ki service karte ho?")
    if CNG_RE.search(tf) and not BOOK_NOW_RE.search(t) and not PRICE_ATTR.search(tf):
        return KbRoute("cng", "Kya aap CNG related work karte hain?")
    if (WARRANTY_RE.search(tf) and not WARRANTY_OWN_ROW_RE.search(tf)
            and not (OUTSIDE_RE.search(tf) and VOID_RE.search(tf))):   # "bahar service se warranty khatam?": fixed_answer
        return KbRoute("warranty", "Kya kaam par warranty milti hai?")
    if not BOOK_NOW_RE.search(t):
        # AC cooling / brake noise in plain spelling: the fast path and the retrieval already find their rows; only the
        # misspelt form ("AC thnda nhi kr rha", "brek se awaz") is routed here
        if AC_COOL_RE.search(tf) and not AC_COOL_RE.search(t) and not PRICE_ATTR.search(tf):
            return KbRoute("ac_cooling", "AC thanda nahi kar raha, kya problem ho sakti hai?")
        if AC_SMELL_RE.search(tf) and not is_fuel_leak(tf):
            return KbRoute("ac_smell", "AC se badboo kyun aati hai?")
        if BRAKE_NOISE_RE.search(tf) and not BRAKE_NOISE_RE.search(t) and not is_brake_unsafe(tf):
            return KbRoute("brake_noise", "Brake se awaaz aa rahi hai, gaadi chala sakte hain?")
    if not BOOK_NOW_RE.search(t):   # "book kar do" / a registration number: the booking flow goes on
        if TRIP_RE.search(t) and TRIP_CHECK_RE.search(t) and TRIP_GO_RE.search(t) and not MONSOON_RE.search(t):
            return KbRoute("road_trip", "Long drive se pehle gaadi check karwani hai")
        if REPEAT_WHEN_RE.search(t) and REPEAT_AGAIN_RE.search(t) and not REPEAT_COMPLAINT_RE.search(t):
            return KbRoute("repeat_problem", "Repair ke baad wahi problem phir aa gayi to kya hoga?")
        if MORNING_RE.search(t) and EVENING_RE.search(t) and COLLECT_RE.search(t) and Q_CUE_RE.search(t):
            return KbRoute("drop_morning", "Subah gaadi chhod doon to shaam tak mil jayegi?")
    if CLAIM_TOPIC_RE.search(t) or INSURER_RE.search(t):
        if not FLOOD_RE.search(t) and (OWN_PAY_RE.search(t) or re.search(r"\bcashless\b[^.?!]{0,30}\b(ya|or)\b", t, re.I)):
            hurt = CLAIM_HIT_RE.search(t)
            lead = ("Oh, yeh sun ke bura laga ji.", "Oh, I'm sorry to hear that.") if hurt else ("", "")
            if INSURER_RE.search(t) or re.search(r"\breimburs\w*|network\s+garage", t, re.I):
                # the insurer's network + what the customer pays, in one curated answer
                return KbRoute("claim_network", "HDFC Ergo ki policy hai, aapke yahan cashless hoga?", *lead)
            return KbRoute("claim_pay", "Cashless claim mein mujhe kuch pay karna padega?", *lead)
    if TOW_RE.search(t) and TOW_PRICE_RE.search(t):
        return KbRoute("towing_charge", "Towing ka charge kaise lagta hai?")
    if MONSOON_RE.search(t) and MONSOON_CARE_RE.search(t) and not FLOOD_RE.search(t):
        return KbRoute("monsoon_care", "Monsoon mein gaadi ka dhyan kaise rakhein?")
    return None
