"""The popup request forms beside Neha's card (owner 2026-12-16): new car / test drive, service, insurance.

2026-12-16 (later): the form opens only at the END. "gaadi leni hai" / "service karwani hai" starts a silent note (popup_open,
popup_st) that every customer turn fills through POST /popup (web/popup.js). The gate is here, not in the prompt (confirmed()):
the form opens only when her last turn read back every collected value as it is now and asked "Kya ye details sahi hain?", and the
customer's answer to exactly that turn is a yes that changes nothing. The /popup turn with that yes or the model's book_request
opens it, whichever comes first; a book_request too early gets the reason and the line to say (request()). The open form is filed
once (llm/toyota._file) by its button (POST /lead/popup), by "bhej do", or by itself after AUTO_S / at the end of the call; closed
with the cross it is not filed. hold() is the same gate for the chained card's own booking flow (llm/toyota._filed has to call it).
Choices come from data/structured (models, showrooms, service centres) and the site's own service list; the insurance form
asks what galaxytoyota.in/insurance "Request a Quote" asks (name, email, phone, model, registration number)."""
from __future__ import annotations

import re
import threading
import time

from llm import toyota

_I = re.I
KINDS = ("car", "service", "insurance")
AUTO_S = 90.0       # a confirmed form nobody sends or closes is filed after this long (from the last change in it)
WAIT_S = 3.0        # the model hears the "haan" a second before its transcript reaches this server
_LK = threading.RLock()
_WANT = (r"(?:le|lena|leni|lene|lenaa|lunga|lungi|loonga|loongi|kharid\w*|khareed\w*|buy\w*|purchas\w*|book\s+kar\w*|chahiye|chahie|chahta|chahti)")
_CAR = r"(?:gaadi|gadi|gaari|gari|gaadiya\w*|car|suv|vehicle)"
BUY_RE = re.compile(rf"\b(?:new|nayi|nai|naya)?\s*{_CAR}\b(?:\s+\w+){{0,3}}?\s+{_WANT}\b|\b(?:buy|purchase|get|book)\b(?:\s+\w+){{0,3}}\s+{_CAR}\b|"
                    r"(?:गाड़ी|गाडी|कार)\s*(?:\S+\s+){0,2}?(?:ले|खरीद|ख़रीद|चाहिए|बुक)", _I)
MODEL_BUY_RE = re.compile(r"\b(?:lena|leni|lene|lunga|lungi|loonga|loongi|kharid\w*|khareed\w*|buy\w*|purchas\w*|chahiye|chahie|"
                          r"book\s+(?:kar\w*|karwa\w*))\b|लेना|लेनी|खरीद|ख़रीद|चाहिए", _I)
# what makes a buying word mean something else: a question about a car, a loan, a brochure, an old car, pickup for service
NOT_BUY_RE = re.compile(r"\b(?:loan|emi|finance|brochure|price|kimat|keemat|daam|rate|mileage|average|features?|details?|jaankari|jankari|info\w*|"
                        r"photos?|variants?|colou?rs?|specs?|quotation|kitne|kitna|kitni|kaise|kab|kyu\w*|pick\s*-?\s*up|purani|used|second|bech\w*|"
                        r"exchange|delivery|waiting|accessor\w*|parts?|chabi|key|rc|le\s+li|le\s+liya|liya\s+tha|li\s+thi)\b", _I)
NO_RE = re.compile(r"\b(?:nahi|nahin|nhi|mat|don'?t|not|cancel)\b|नहीं|नही|मत|कैंसिल", _I)
INFO_RE = re.compile(r"\b(?:kya\s+hot[aie]|matlab|meaning|what\s+is|include\w*|shamil|on\s*-?\s*road)\b|क्या\s*होत|मतलब", _I)
NAME_RE = re.compile(r"[A-Za-zऀ-ॿ][A-Za-zऀ-ॿ .'-]{1,49}")
EMAIL_RE = re.compile(r"[^@\s]{1,64}@[^@\s]{1,120}\.[A-Za-z]{2,20}")
PLATE_RE = re.compile(r"[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{3,4}|\d{2}BH\d{4}[A-Z]{1,2}")
INS = {"renewal": "Renewal", "new": "Nayi policy", "claim": "Claim"}


def detect(text: str) -> str:
    """Which form this customer turn asks for ("" = none)."""
    low = toyota.norm(text)
    if not low.strip() or NO_RE.search(low):
        return ""
    flow = toyota.flow_intent(text, "")
    if flow == "test_drive":
        return "car"
    if flow in ("service", "insurance"):
        return flow
    if toyota.INSURANCE_RE.search(low):
        return "" if INFO_RE.search(low) else "insurance"
    if toyota.SERVICE_RE.search(low) or NOT_BUY_RE.search(low):
        return ""
    if BUY_RE.search(low) or (toyota.find_models(text) and MODEL_BUY_RE.search(low)):
        return "car" if not re.search(r"\b(?:kaun\w*|konsi|which|kya)\b", low, _I) else ""
    return ""


def options(kind: str) -> dict:
    d = toyota.data()
    models = [toyota.short_name(m["key"]) if m.get("key") else m["name"].replace("Toyota ", "") for m in d.models]
    if kind == "car":
        return {"model": models, "place": _places("Sales")}
    if kind == "service":
        return {"service": [v[0].split(" (")[0] for v in toyota.SERVICE_CATALOG.values()], "place": _places("Service") + ["Moti Nagar Bodyshop"]}
    return {"model": models, "itype": list(INS.values())}


def _places(cat: str) -> list[str]:
    out = []
    for x in toyota.data().dealers:
        a = x.get("area") or ""
        a = a.replace(" District Centre", "").replace(" Industrial Estate", "")
        if x.get("category") == cat and a and a not in out:
            out.append(a)
    return out


def _fit(value: str, opts: list[str]) -> str:
    v = (value or "").lower().strip()
    return next((o for o in opts if o.lower() == v), "") or next((o for o in sorted(opts, key=len, reverse=True) if v and (o.lower() in v or v in o.lower())), "")


_FLOW = {"car": "new_car", "service": "service", "insurance": "insurance"}
_STEPS = (("name", r"\bnaam\b|your name|नाम"), ("phone", r"\bnumber\b|mobile|नंबर"), ("showroom", r"showroom|service cent|location|area\b|शोरूम"),
          ("service", r"service karwani|problem ya repair|kaunsi service|which service"), ("model", r"kaun\s*s[ai]\s+(?:model|gaadi|car)|kaunsa model|which (?:model|car)"))


def _same_flow(kind: str, flow) -> bool:
    return flow == kind or (kind == "car" and flow in ("new_car", "test_drive"))


def values(kind: str, st: dict) -> dict:
    """A booking state in the form's own choices."""
    opt = options(kind)
    out = {"name": st.get("name"), "phone": st.get("phone")}
    if "model" in opt and st.get("model"):
        out["model"] = _fit(toyota.short_name(st["model"]), opt["model"])
    if kind in ("car", "service"):
        out["place"] = _fit(st.get("showroom") or "", opt["place"])
    if kind == "car":
        out["want"] = "test_drive" if st.get("flow") == "test_drive" else "buy"
    if kind == "service" and st.get("service"):
        out["service"] = _fit(st["service"][0].split(" (")[0], opt["service"])
    if kind == "insurance":
        out["itype"], out["reg"] = INS.get(st.get("itype") or "", ""), (st.get("reg") or "").replace("-", "")
    if kind == "service" and st.get("model"):
        out["model"] = _fit(toyota.short_name(st["model"]), options("car")["model"])
    out["when"], out["budget"] = st.get("when"), st.get("budget")
    return {k: v for k, v in out.items() if v}


def _car_so_far(s) -> str | None:
    """The one car the last turns were about (None when they named several, or none)."""
    for t in reversed((getattr(s, "transcript", None) or [])[-12:]):
        ks = toyota.find_models(t.get("text") or "")
        if ks:
            return ks[0] if len(ks) == 1 else None
    return None


def _words(t: str) -> str:
    return " ".join(re.findall(r"\w+", (t or "").lower()))


def echo(text: str) -> bool:
    """The transcriber wrote its own hint back for silence ("Okhla mein service, Moti Nagar mein insurance claim, ..."):
    nobody said it (real call 2026-12-16: it opened the insurance form). Short real questions that are in the hint stay."""
    from llm.rt_voice import S2S_STT_PROMPT  # noqa: PLC0415
    w = _words(text)
    return len(w.split()) >= 8 and w in _words(S2S_STT_PROMPT)


# ---------------------------------------------------------------- the gate: read back, asked, and a yes to exactly that
FIELDS = {"car": ("name", "phone", "model", "showroom", "when", "budget"), "service": ("name", "phone", "service", "showroom", "model", "reg", "when"),
          "insurance": ("name", "phone", "itype", "model", "reg", "when")}
REQUIRED = {"car": ("name", "phone", "model", "showroom"), "service": ("name", "phone", "service", "showroom"),
            "insurance": ("name", "phone", "itype", "model")}
LABEL = {"name": "name", "phone": "10 digit mobile number", "model": "car model", "showroom": "showroom", "service": "kind of service",
         "itype": "insurance type (renewal, new policy or claim)", "when": "day / time", "budget": "budget", "reg": "registration number"}
ASK_RE = re.compile(r"\b(?:sahi|theek|thik|correct|right)\b|सही|ठीक|\bbhej\s+d(?:oo|u)n\b|shall i send", _I)
YES_RE = re.compile(r"\b(?:sahi|theek|thik|correct|right|perfect|yes|haa?n+|bilkul|ok|okay|kar\s+d\w+|book\s+kar\w*|bhej\s+d\w+)\b|सही|ठीक|हाँ|हां|कर\s*द", _I)
# words that take a "haan" back, or change something in it
BUT_RE = re.compile(r"\b(?:lekin|magar|but|except|nahi|nahin|nhi|galat|galti|wrong|incorrect|change|badal\w*|ruk\w*|wait|cancel|mat|baad\s+mein|later|jagah|instead)\b|"
                    r"नहीं|नही|गलत|ग़लत|बदल|लेकिन|मगर|रुक|मत", _I)
WRONG_RE = re.compile(r"\b(?:galat|galti|wrong|incorrect|(?:sahi|theek|thik|correct|right)\s+(?:nahi|nahin|nhi)|not\s+(?:correct|right))\b|गलत|ग़लत|(?:सही|ठीक)\s*नही", _I)
CHANGE_RE = re.compile(r"\b(?:change|badal\w*)\b|बदल", _I)
_WHICH = (("reg", r"registration|(?:gaadi|gadi|car)\s+(?:ka\s+)?number|रजिस्ट्रेशन"), ("phone", r"\bnumber\b|\bmobile\b|\bphone\b|नंबर|नम्बर|मोबाइल"),
          ("name", r"\bnaam\b|\bname\b|नाम"), ("showroom", r"showroom|location|\bcent(?:re|er)\b|jagah|शोरूम|लोकेशन"), ("budget", r"budget|बजट"),
          ("when", r"\b(?:time|din|date|tareekh|tarikh|day)\b|समय|तारीख"), ("service", r"\bservice\b|सर्विस"),
          ("model", r"\bmodel\b|\bgaadi\b|\bgadi\b|\bcar\b|मॉडल|गाड़ी|गाडी"))
SEND_RE = re.compile(r"^\W*(?:(?:haa?n+|ji|ok|okay|yes|theek\s+hai)\W+)*(?:ab\s+)?(?:kar\s+d\w+|send(?:\s+it)?)\W*$", _I)
BUDGET_SAID_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:(?:se|to|-|–)\s*(\d+(?:\.\d+)?)\s*)?(lakhs?|lacs?|crore|लाख|करोड़)", _I)
NO_NAME_RE = re.compile(r"\W*(?:customer|unknown|user|sir|madam|ji|na|n/a|none|neha|name|naam|not\s+\w+)?\W*", _I)
CALL_ME_RE = re.compile(r"\b(?:call|callback|phone|baat)\b.{0,15}\b(?:kar\w*|back|me)\b|\bcall\s*back\b|कॉल|फोन\s*कर|बात\s*कर", _I)
_LAT = dict(zip("कखगघचछजझटठडढतथदधनणपफबभमयरलवशषसहङञ", "kkggccjjttddttddnnppbbmyrlvssshnn"))


def _bones(w: str) -> str:
    """A name's consonants, the same for "Vinay" and "विनय" (only ever compared across the two scripts)."""
    if re.search(r"[ऀ-ॿ]", w):
        w = "".join(_LAT.get(c, "") for c in w.replace("क्ष", "कश").replace("ं", "न"))
    else:
        w = re.sub(r"(?<=[kgjtdpbsc])h", "", w.lower())
        w = re.sub(r"[aeiou]", "", w).translate(str.maketrans("wzfqx", "vjpkk"))
    return re.sub(r"(.)\1+", r"\1", w)


def _said(k: str, v, text: str) -> bool:
    """Is this value in what she said?"""
    if not v or not text:
        return False
    low = toyota.norm(text)
    if k == "phone":
        ds = re.sub(r"(?<=\d)[\s,.\-–]+(?=\d)", "", text.translate(str.maketrans("०१२३४५६७८९", "0123456789")))
        return bool(re.search(rf"(?<!\d)(?:91|0)?{v}(?!\d)", ds)) or toyota.turn_slots(text).get("phone") == v
    if k == "name":
        words = re.findall(r"[\wऀ-ॿ]+", text.lower())
        return all(x in words or any(_bones(x) and _bones(x) == _bones(w) for w in words if x.isascii() != w.isascii())
                   for x in re.findall(r"[\wऀ-ॿ]+", v.lower()))
    if k == "model":
        return v in toyota.find_models(text)
    if k == "showroom":
        return v.lower() in low or v in (toyota._showroom(text), toyota._service_centre(text))
    if k == "service":
        # "Scheduled Maintenance (periodic service)": either name is the service (2026-12-16: she said "periodic service" and had to ask again)
        return any(len(x.strip()) > 3 and x.strip().lower() in low for x in re.split(r"[()]", v[0])) or (toyota.service_type(text) or ("",))[0] == v[0]
    if k == "itype":
        return bool(re.search({"renewal": r"renew|रिन्यू", "claim": r"claim|क्लेम"}.get(v, r"\bnew\b|\bnay[ai]\b|\bnai\b|नई|नयी"), low, _I))
    if k == "reg":
        return v == "-" or re.sub(r"\W", "", v).lower() in re.sub(r"\W", "", low)
    have = re.findall(r"[a-z0-9.]+", f"{text.lower()} {low} {toyota.when_of(text)}")       # day, budget: the words may be in another order
    return all(w in have for w in re.findall(r"[a-z0-9.]+", v.lower()) if w not in ("ko", "ke", "ki", "se", "to"))


def _question(text: str) -> str:
    """The last thing she asked in these words."""
    parts = [p.strip() for p in re.findall(r"[^.?!।]+[.?!।]*", text or "") if p.strip()]
    return next((p for p in reversed(parts) if p.endswith("?")), parts[-1] if parts else "")


def _exchange(s, text: str = "", cut: bool = False) -> tuple[str, list[str], str, str]:
    """(her last turn, the customer's words in answer to it, was it cut short?, what she has said since)."""
    tr = [t for t in (getattr(s, "transcript", None) or [])[-40:] if t.get("text")]
    mine = [i for i, t in enumerate(tr) if t.get("role") == "user"]
    at = mine[-1] if mine else -1
    if text:                                              # POST /popup: this turn may or may not be in the transcript yet
        at = next((i for i in reversed(mine[-2:]) if _words(tr[i]["text"]) == _words(text)), -1)
        if at < 0:
            tr, at = tr + [{"role": "user", "text": text, "cut": cut}], len(tr)
    if at < 0:
        return "", [], False, " ".join(t["text"] for t in tr)
    i = at
    while i > 0 and tr[i - 1].get("role") == "user":
        i -= 1
    j = i
    while j > 0 and tr[j - 1].get("role") == "assistant":
        j -= 1
    # how it was cut: "heard" = the chained card cut her and her turn holds only what was heard (llm/app.py), "early" = spoken over her
    # well before the end (realtime: the turn holds all she meant to say, not what was heard)
    cut_how = "early" if any(t.get("cut") for t in tr[i:at + 1]) else "heard" if any(t.get("interrupted") for t in tr[j:i]) else ""
    return (" ".join(t["text"] for t in tr[j:i]), [t["text"] for t in tr[i:at + 1]], cut_how, " ".join(t["text"] for t in tr[at + 1:]))


def _is_yes(said: list[str], asked: str, kind: str) -> bool:
    """A plain yes to the read-back: no "but", no question of its own, and no detail in it that was not read back."""
    from llm import confirm_intent  # noqa: PLC0415
    text = " ".join(said)
    low = toyota.norm(text)
    full = confirm_intent.expand(low)
    if not said or BUT_RE.search(low) or toyota.is_no(text):
        return False
    if not (toyota.is_yes(text) or YES_RE.search(low) or toyota.is_yes(full) or YES_RE.search(full)):
        # a reply the word lists cannot place ("shi h", "send kro do"): the chat model reads it (llm/confirm_intent.py); details in it still count below
        if len(full.split()) > 12 or confirm_intent.classify(asked, text) != "yes":
            return False
    if toyota.is_question(low) and not re.search(r"\bsahi\b|सही", low, _I):
        return False
    new: dict = {"flow": _FLOW[kind], "step": None}
    _hear(new, text, asked, None)
    return all(_said(k, new[k], asked) for k in FIELDS[kind] if new.get(k))


def _merge(kind: str, f: dict, args: dict, asked: str) -> tuple[dict, list[str], list[str]]:
    """(details, required ones still missing, ones not read back as they are now). The customer's transcribed words (f) and what
    the model heard (args) can differ: the one she read out counts, it is the one the customer says yes to."""
    vals, missing, unread, wrong = {}, [], [], f.get("wrong") or {}
    for k in FIELDS[kind]:
        a, b = args.get(k), f.get(k)
        if a and a == wrong.get(k):
            a = None
        v = a if _said(k, a, asked) else b if _said(k, b, asked) else None
        if v is None and (b or (a and k in REQUIRED[kind])):
            v = b or a
            unread.append(k)
        if v:
            vals[k] = v
        elif k in REQUIRED[kind]:
            missing.append(k)
    vals["flow"] = kind
    if kind == "car":
        td = bool(toyota.TD_RE.search(toyota.norm(asked)))
        vals["flow"] = "test_drive" if td or f.get("flow") == "test_drive" else "new_car"
        if vals["flow"] == "test_drive" and not td:
            unread.append("test drive")
    return vals, missing, unread


def confirmed(s, kind: str, args: dict | None = None, text: str = "", cut: bool = False) -> tuple[str, dict, list[str]]:
    """("ok", details, []) when the form may open. Else why not: "missing" (which), "read_back" (which were not read out as they
    are now), "cut" (she was interrupted before the end), "answer" (asked, no answer yet), "yes" (the answer was no clear yes)."""
    f = (getattr(s, "popup_st", None) or {}).get(kind) or {}
    asked, said, short, since = _exchange(s, text, cut)
    args = args or (getattr(s, "popup_args", None) or {}).get(kind) or {}
    if ASK_RE.search(_question(since)):
        v, missing, unread = _merge(kind, f, args, since)
        if not missing and not unread:
            return "answer", v, []
    v, missing, unread = _merge(kind, f, args, asked)
    if missing:
        return "missing", v, missing
    heard = re.sub(r"\s*—\s*\[customer ne yahan beech mein toka\]\s*$", "", asked)
    # 2026-12-17 (owner's test): each "haa" came while she was still reading, so every read-back counted as cut and was read again, five times.
    # Cut, but every detail as it is now was heard (they are in what she got to say: unread is empty) and the answer is a clear yes: that is
    # a yes to the details. Only the closing question was lost. A yes over the first words still needs the read-back (those details are unread).
    if short == "heard" and not unread and "?" not in since and _is_yes(said, heard, kind):
        return "ok", v, []
    if unread or not ASK_RE.search(_question(asked)) or "?" in since:
        return "read_back", v, unread
    if short:
        return "cut", v, []
    return ("ok", v, []) if _is_yes(said, asked, kind) else ("yes", v, [])


def read_back(kind: str, v: dict, en: bool) -> str:
    """Her line with every collected detail, and the question."""
    car = toyota.short_name(v["model"]) if v.get("model") else ""
    at, reg = v.get("showroom") or "", v.get("reg") if v.get("reg") not in (None, "", "-") else ""
    if kind == "car":
        what = (f"a {car} test drive" if en else f"{car} ki test drive") if v.get("flow") == "test_drive" else f"a new {car}" if en else f"nayi {car}"
    elif kind == "service":
        what = (v.get("service") or ("",))[-1 if en else 0].split(" (")[0] + (f" for your {car}" if car and en else f", {car}" if car else "")
    else:
        hi, eng = toyota.INS_TYPES.get(v.get("itype") or "", ("insurance", "insurance"))
        what = f"{eng} for your {car}" if en else f"{car} ki {hi}" if v.get("itype") == "new" else f"{car} ka {hi}"
    bits = [what, at and at + (("" if re.search(r"showroom", at, _I) else " showroom") if kind == "car" else "" if re.search(r"bodyshop|service\s+cent", at, _I) else " service centre"), v.get("when"),
            v.get("budget") and f"budget {v['budget']}", reg and (f"car number {reg}" if en else f"gaadi number {reg}"),
            f"mobile number {toyota.spoken_phone(v.get('phone') or '')}"]
    return f"{v.get('name')} ji, " + ", ".join(b for b in bits if b) + (". Are these details correct?" if en else ". Kya ye details sahi hain?")


def _hear(f: dict, text: str, last: str, step: str | None) -> None:
    """One turn's details into `f` (the spoken booking's own rules, llm/toyota._capture), and the budget."""
    text = re.sub(r"\b(?:naam|name)\s+(?:is\s+)?(?:galat|wrong|incorrect)\b(?:\s+(?:hai|h|tha))?", " ", text, flags=_I)      # (it was taken as the name "Galat")
    low = toyota.norm(text)
    toyota._capture(f, text, low, toyota.find_models(text), last, step, toyota.asks_fact(low) and not toyota.BOOK_RE.search(low))
    m = BUDGET_SAID_RE.search(low)
    if m and re.search(r"budget|बजट", f"{low} {_question(last)}", _I):
        f["budget"] = (f"{m.group(1)} se {m.group(2)} " if m.group(2) else m.group(1) + " ") + ("crore" if m.group(3).lower() in ("crore", "करोड़") else "lakh")


def _earlier(s, kind: str, f: dict) -> None:
    """Name, number and budget said before the request itself ("budget 15 lakh hai" ... "Glanza leni hai")."""
    last = ""
    for t in (getattr(s, "transcript", None) or [])[-40:]:
        if t.get("role") == "assistant":
            last = t.get("text") or ""
        elif t.get("text") and not t["text"].startswith("[form]"):
            got: dict = {"flow": _FLOW[kind], "step": None}
            _hear(got, t["text"], last, None)
            f.update({k: got[k] for k in ("name", "phone", "budget") if got.get(k)})


def _listen(s, kind: str, text: str, fresh: bool) -> dict:
    """Takes this turn's details (the spoken booking's own rules, llm/toyota._capture) into the form's copy of the booking:
    the same for the chained card and the realtime call, whose turns never reach the booking flow."""
    st, forms = toyota.state(s), getattr(s, "popup_st", None)
    if forms is None:
        forms = s.popup_st = {}
    low, models, last = toyota.norm(text), toyota.find_models(text), toyota._last_bot(s)
    td = bool(toyota.TD_RE.search(low))
    if fresh or kind not in forms:
        f = forms[kind] = {"flow": _FLOW[kind], "step": None}
        src = st if _same_flow(kind, st.get("flow")) else {k: st.get(k) for k in ("phone", "name")}
        f.update({k: v for k, v in src.items() if k in ("phone", "name", "model", "showroom", "service", "itype", "reg") and v})
        if kind == "car" and not models and not f.get("model") and st.get("last_models"):
            f["model"] = st["last_models"][0]           # the car talked about until now
        if kind in ("car", "insurance") and not models and not f.get("model"):
            f["model"] = _car_so_far(s)                 # the realtime call keeps no last_models (real call 2026-12-16: Glanza, then an empty form)
        if kind == "service":
            t = toyota.service_type(text)
            if t:
                f["service"] = t
        _earlier(s, kind, f)
    f = forms[kind]
    if kind == "car" and td:
        f["flow"] = "new_car" if toyota.TD_NEG_RE.search(low) else "test_drive"
    elif kind == "car" and toyota.is_yes(text) and toyota.TD_RE.search(toyota.norm(_question(last))):
        f["flow"] = "test_drive"                         # "Test drive book kar doon?" "haan"
    step = next((k for k, rx in _STEPS if re.search(rx, toyota._last_sentence(last), _I)), None) if not fresh else None
    if len(models) and step is None and kind == "car":
        step = "model"                                   # another car named: the form follows
    read = bool(ASK_RE.search(_question(last)))
    if WRONG_RE.search(low) or (read and CHANGE_RE.search(low)):      # "number galat hai": that one goes, the others stay
        k = next((k for k, rx in _WHICH if k in FIELDS[kind] and re.search(rx, low, _I)), None)
        if k:
            if getattr(s, "popup_shown", "") != kind:    # (a form on the screen keeps it until the new one is said)
                old = f.pop(k, None) or ((getattr(s, "popup_args", None) or {}).get(kind) or {}).get(k)
                f["wrong"] = {**(f.get("wrong") or {}), k: old}
            step = k
    elif read and toyota.is_no(text):
        step = "fix"                                     # "nahi, Rakesh"
    before = dict(f)
    _hear(f, text, last, step)
    for k in FIELDS[kind]:                               # said anew: the old value is out, also when the model still has it
        if f.get(k) and before.get(k) and f[k] != before[k]:
            f["wrong"] = {**(f.get("wrong") or {}), k: before[k]}
        elif f.get(k) and f[k] == (f.get("wrong") or {}).get(k):
            f["wrong"] = {x: v for x, v in f["wrong"].items() if x != k}
    return f


def _form(kind: str, f: dict) -> dict:
    v, opt = values(kind, f), options(kind)
    if kind == "service" and v.get("model"):
        opt["model"] = options("car")["model"]
    return {"kind": kind, "options": opt, "prefill": v}


def _arm(s) -> None:
    """(Re)starts the clock of the form on the screen."""
    if getattr(s, "popup_timer", None):
        s.popup_timer.cancel()
    s.popup_timer = threading.Timer(AUTO_S, _auto, (s,))
    s.popup_timer.daemon = True
    s.popup_timer.start()


def _auto(s) -> None:
    try:
        with _LK:
            if getattr(s, "popup_timer", None) is threading.current_thread():     # not one that was restarted meanwhile
                settle(s)
    except Exception as ex:  # noqa: BLE001
        print(f"[popup] auto lead not filed: {type(ex).__name__}: {ex}", flush=True)


def _unshow(s) -> None:
    if getattr(s, "popup_timer", None):
        s.popup_timer.cancel()
    s.popup_timer, s.popup_shown = None, ""


def _show(s, kind: str, f: dict) -> dict:
    """The details are confirmed: the form goes on the screen, and from now on it is filed whatever happens, except by the cross."""
    if getattr(s, "popup_shown", "") not in ("", kind):
        settle(s)                                        # another confirmed form was still open
    if getattr(s, "popup_st", None) is None:
        s.popup_st = {}
    s.popup_st[kind] = f
    s.popup_done = (getattr(s, "popup_done", None) or set()) - {kind}
    s.popup_open = s.popup_shown = kind
    s.popup_shown_at, s.popup_shown_n = time.monotonic(), len(getattr(s, "transcript", None) or [])
    (getattr(s, "popup_args", None) or {}).pop(kind, None)
    _arm(s)
    return _form(kind, f)


def _put(s, kind: str, st: dict) -> dict:
    """One lead. toyota._file ends every silent note: one about something else goes on."""
    other = getattr(s, "popup_open", "")
    if st.get("budget"):
        st = {**st, "lead_extra": {**(st.get("lead_extra") or {}), "budget": st["budget"]}}
    rec = toyota._file(s, st)
    (getattr(s, "popup_st", None) or {}).pop(kind, None)
    s.popup_open = other if other != kind else ""
    if getattr(s, "popup_shown", "") == kind:
        _unshow(s)
    return rec


def settle(s, via: str = "popup_auto") -> dict | None:
    """Files the confirmed form that is still on the screen (time is up, the call ended, "bhej do"); None when there is none."""
    with _LK:
        kind = getattr(s, "popup_shown", "") or ""
        f = (getattr(s, "popup_st", None) or {}).get(kind)
        if not kind or not f or not f.get("phone") or kind in (getattr(s, "popup_done", None) or set()):
            _unshow(s)
            return None
        extra = {**(f.get("lead_extra") or {}), "via": via, **({"email": f["email"]} if f.get("email") else {})}
        return _put(s, kind, {**f, "lead_extra": extra})


def _open(s, kind: str, v: dict, extra: dict | None, said: list[str]) -> dict:
    """The customer has confirmed `v`: the form with exactly these values."""
    f = {**((getattr(s, "popup_st", None) or {}).get(kind) or {}), **v, **({"lead_extra": extra} if extra else {})}
    f.pop("wrong", None)
    form = _show(s, kind, f)
    s.popup_yes, s.popup_refused = [_words(x) for x in said], []         # these words opened it: they do not also send it
    return form


def _submit(text: str) -> bool:
    low = toyota.norm(text)
    return bool(toyota.SUBMIT_RE.search(low) or SEND_RE.search(low)) and not NO_RE.search(low)


def _send_said(s) -> bool:
    """Has the customer said "bhej do" since the form opened?"""
    yes = list(getattr(s, "popup_yes", None) or [])
    for t in (getattr(s, "transcript", None) or [])[getattr(s, "popup_shown_n", 0):]:
        w = _words(t.get("text"))
        if t.get("role") != "user":
            continue
        if w in yes:                                      # the yes itself, transcribed after the form had opened
            yes.remove(w)
        elif _submit(t.get("text") or ""):
            return True
    return False


def _users(s) -> list[str]:
    return [t.get("text") or "" for t in (getattr(s, "transcript", None) or []) if t.get("role") == "user"]


def request(s, st: dict) -> tuple[dict | None, dict | None]:
    """book_request from the realtime model: (answer for the model, None), or (None, the filed lead), or (None, None) = file `st`
    as it is (a call back). The form opens only when confirmed() says so; before that the model gets the reason and what to say.
    The model answers the customer's voice before its transcript is here: such a call waits for the words, up to WAIT_S."""
    start = time.monotonic()
    while True:
        with _LK:
            out, rec, wait = _request(s, dict(st), st)
            if time.monotonic() - start >= min(wait, WAIT_S):
                if out and not out["ok"]:
                    s.popup_refused = (getattr(s, "popup_refused", None) or []) + [(out["reason"], len(_users(s)))]
                    print(f"[popup] form not opened: {out['reason']} {out.get('missing') or ''}", flush=True)
                return out, rec
        time.sleep(0.08)


def _request(s, st: dict, orig: dict) -> tuple[dict | None, dict | None, float]:
    """(answer, lead, how long this may still change because the customer's words are on their way)"""
    said, en = st["phone"], getattr(s, "language", "") == "english"
    kind = next((k for k in KINDS if _same_flow(k, st["flow"])), "")
    # the customer's "bhej do" reached /popup first and is filed already: the same lead, no second form
    for (k, p), (at, r) in (getattr(s, "filed_recent", None) or {}).items():
        age, mine = time.time() - at, (getattr(s, "popup_said", None) or {}).get(k)
        same_car = not st.get("model") or r.get("model") == toyota.data().by_key[st["model"]]["name"]
        if k in (getattr(s, "popup_done", None) or set()) and (
                (k == kind and (age < 30 or (said in (p, mine) and (age < 120 or same_car)))) or (not kind and said in (p, mine) and age < 30)):
            return None, r, 0
    if getattr(s, "popup_st", None) is None:
        s.popup_st = {}
    cur, tr = getattr(s, "popup_open", "") or "", getattr(s, "transcript", None) or []
    if not kind:
        no = getattr(s, "popup_refused", None) or []
        stuck = no and len(_users(s)) > no[-1][1] and (no[-1][0] == "missing_details" or len(no) >= 3)
        f = s.popup_st.get(cur) or {}
        begun = sum(bool(f.get(k)) for k in REQUIRED.get(cur, ())) >= 2      # ("insurance ke baare mein batao" alone is no booking)
        if not begun or stuck or any(CALL_ME_RE.search(toyota.norm(x)) for x in _users(s)[-4:]):
            orig.update({k: f[k] for k in ("name", "phone") if f.get(k) and not orig.get(k)})
            return None, None, 0                          # a call back is a call back
        kind = cur                                        # a booking is being collected: not a way round its read-back
        st["flow"] = (s.popup_st.get(kind) or {}).get("flow") or _FLOW[kind]
    if kind != cur:
        s.popup_open = kind                               # no silent note of it (the words did not match): what the model heard
    if kind not in s.popup_st:
        f = s.popup_st[kind] = {"flow": st["flow"], "step": None}
        _earlier(s, kind, f)
    f = s.popup_st[kind]
    last = next((t["text"] for t in reversed(tr) if t.get("role") == "user" and t.get("text")), "")
    if last and not last.startswith("[form]") and kind == cur and _words(last) not in (getattr(s, "popup_heard", None) or []) + (getattr(s, "popup_took", None) or []):
        _listen(s, kind, last, False)                     # its own POST /popup is still on the way
        s.popup_took = ((getattr(s, "popup_took", None) or []) + [_words(last)])[-3:]
    _tidy(kind, st)
    args = {k: v for k, v in st.items() if v and k in FIELDS[kind]}
    if NO_NAME_RE.fullmatch(args.get("name") or ""):
        args.pop("name", None)
    waiting = bool(tr) and tr[-1].get("role") == "assistant"
    if getattr(s, "popup_shown", "") == kind:
        s.popup_said = {**(getattr(s, "popup_said", None) or {}), kind: said}
        rec = settle(s, (st.get("lead_extra") or {}).get("via") or "realtime") if _send_said(s) else None
        if rec:
            return None, rec, 0
        return {"ok": True, "form_opened": True, "open": _form(kind, f), "say": _opened_line(en),
                "note": "The form is already on the screen, filled in; nothing is filed yet. If you have not said `say` yet, say exactly that, else say "
                        "nothing. It is sent only when the customer presses the button or says \"bhej do\"."}, None, WAIT_S if waiting else 0
    why, v, which = confirmed(s, kind, args)
    if why == "ok":
        s.popup_said = {**(getattr(s, "popup_said", None) or {}), kind: said}
        return {"ok": True, "form_opened": True, "open": _open(s, kind, v, st.get("lead_extra"), _exchange(s)[1]), "say": _opened_line(en),
                "note": "Nothing is filed yet. The form with the confirmed details is on the customer's screen. Say only `say`, nothing more: do not "
                        "read the details again, do not say the request is sent. Call book_request again only if the customer says to send it "
                        "(\"bhej do\", \"submit kar do\")."}, None, 0
    s.popup_args = {**(getattr(s, "popup_args", None) or {}), kind: {**args, **{k: x for k, x in v.items() if k != "flow"}}}      # a yes to the line below opens the form
    return _refusal(kind, why, v, which, en), None, 0 if not waiting else WAIT_S if why == "answer" else 0.8


def _opened_line(en: bool) -> str:
    return ("The form is open on your screen; please check the details and tap Request bhejiye." if en else
            "Form screen par khul gaya hai, details dekh kar Request bhejiye daba dijiye.")


def _refusal(kind: str, why: str, v: dict, which: list[str], en: bool) -> dict:
    """What the model can act on: the one detail to ask for, or the exact line to read back."""
    out = {"ok": False, "form_opened": False, "reason": {"missing": "missing_details", "read_back": "not_read_back", "cut": "read_back_interrupted",
                                                         "answer": "no_answer_yet", "yes": "not_confirmed"}[why]}
    if why == "missing":
        need = ["service centre" if k == "showroom" and kind == "service" else LABEL[k] for k in which]
        out.update(missing=which, error=f"Not opened: the {need[0]} is missing" + (f" (after that: {', '.join(need[1:])})" if need[1:] else "") +
                   f". Ask only for the {need[0]}, in one short question. If the customer does not know it or will not say it, offer a call back "
                   "and call book_request with kind callback.")
        return out
    if why == "answer":
        out["error"] = "Not opened: you have just read the details back and the customer has not answered yet. Say nothing now, wait for their yes, then call book_request again."
        return out
    which = [LABEL.get(k, k) for k in which]
    out["error"] = {"read_back": "Not opened: the details as they are now were not read back in your last turn" + (f" ({', '.join(which)})" if which else "") + ".",
                    "cut": "Not opened: the customer cut your read-back short and did not hear all of it.",
                    "yes": "Not opened: the customer's answer to the read-back was not a clear yes. If they said that something is wrong, ask for that one detail. Otherwise:",
                    }[why] + " Say exactly `say`, with every detail in it, then wait. Only after their clear yes call book_request again."
    out["say"] = read_back(kind, v, en)
    return out


def draft(s) -> str:
    """What a fresh realtime call (card minimised and opened again, line lost) must know of the booking so far."""
    with _LK:
        kind = getattr(s, "popup_open", "") or ""
        f = (getattr(s, "popup_st", None) or {}).get(kind)
        if not kind or not f:
            return ""
        f = {**((getattr(s, "popup_args", None) or {}).get(kind) or {}), **f}
        have = ", ".join(f"{LABEL[k]}: {toyota.short_name(f[k]) if k == 'model' else f[k][0] if k == 'service' else f[k]}" for k in FIELDS[kind]
                         if f.get(k) and f[k] not in ("-", (f.get("wrong") or {}).get(k)))
        if not have:
            return ""
        what = "car (purchase or test drive)" if kind == "car" else kind
        if getattr(s, "popup_shown", "") == kind:
            return (f"\n\n## The call was reconnected\nThe filled {what} request form is on the customer's screen ({have}); it is not sent yet. Do not ask for "
                    "these again. If they say \"bhej do\", call book_request.")
        return (f"\n\n## The call was reconnected\nThe customer is in the middle of a {what} request. Already given: {have}. Never ask for these again; ask for "
                "what is missing, then read everything back.")


def hold(s, st: dict, en: bool) -> tuple[str, str] | None:
    """The same gate for the chained card: toyota._filed has to call this before it files. None = file now (a call back, or the form
    is open and the customer says to send it); else (reply kind, her line): the read-back, a missing detail, or "the form is open"."""
    kind = next((k for k in KINDS if _same_flow(k, st.get("flow"))), "")
    if not kind:
        return None
    with _LK:
        if getattr(s, "popup_shown", "") == kind:
            return None
        if getattr(s, "popup_st", None) is None:
            s.popup_st = {}
        old = s.popup_st.get(kind) or {}
        s.popup_st[kind] = {**{k: old[k] for k in ("budget",) if old.get(k)}, **{k: v for k, v in st.items() if v and (k in FIELDS[kind] or k == "flow")}}
        s.popup_open = kind
        (getattr(s, "popup_args", None) or {}).pop(kind, None)
        why, v, which = confirmed(s, kind)
        if why == "ok":
            flow = st["flow"]
            _open(s, kind, v, None, _exchange(s)[1])
            toyota._reset(st)
            return f"{flow}_form", _opened_line(en)
        if why == "missing":
            st["step"] = which[0]
            return f"{st['flow']}_{which[0]}", toyota._question(st, which[0], en)
        st["step"] = "confirm"
        return f"{st['flow']}_confirm", read_back(kind, v, en)


def _tidy(kind: str, st: dict) -> None:
    """The model's free words ("AC work", "new policy", "near Rohini") in the form's own choices, where they have one."""
    v = values(kind, st)
    if kind == "insurance" and "itype" not in v:
        st["itype"] = toyota.insurance_type(st.get("itype") or "") or st.get("itype") or ""
    if kind == "service" and st.get("service"):
        t = toyota.service_type(st["service"][0])
        if t and "service" not in v:
            st["service"] = t
    if kind in ("car", "service") and st.get("showroom") and "place" not in v:
        st["showroom"] = (toyota._showroom if kind == "car" else toyota._service_centre)(st["showroom"]) or st["showroom"]


def turn(s, text: str, opened: str = "", have: dict | None = None, closed: str = "", rt: bool = False, early: bool = False, wait: str = "",
         cut: bool = False) -> dict:
    """One customer turn (or a change in the form). While she is still asking: {} (chained card: {"wait": kind}). With the
    form on the screen: {"fill": values this turn gave} / {"done": True} once it is filed / {"close": True} on "cancel kar do".
    {"open": form}: this turn is the customer's yes to her read-back, so it opens also when the model forgets its tool.
    early = the turn began before the form opened; cut = it interrupted her; wait = the kind a chained card waits for, to show what was sent."""
    with _LK:
        return _turn(s, text, opened, have, closed, rt, early, wait, cut)


def _turn(s, text, opened, have, closed, rt, early, wait, cut) -> dict:  # noqa: C901
    st = toyota.state(s)
    shown, done = getattr(s, "popup_shown", "") or "", getattr(s, "popup_done", None) or set()
    if text and echo(text):
        return {}
    if closed in KINDS:                       # "abhi nahi bharna": she stops asking for it too, and it is not filed
        if _same_flow(closed, st.get("flow")):
            toyota._reset(st)
        (getattr(s, "popup_st", None) or {}).pop(closed, None)
        if shown == closed:
            _unshow(s)
        if getattr(s, "popup_open", "") == closed:
            s.popup_open = ""
        return {}
    if opened in done:
        return {"done": True}
    if opened in KINDS and have:
        _typed(s, opened, have)
        if shown == opened:
            _arm(s)
    if not text:
        if wait in KINDS and shown == wait:       # hold() has opened it
            return {"open": _form(wait, s.popup_st[wait])}
        if wait in KINDS and wait in done:
            rec = max((x for (k, _), x in (getattr(s, "filed_recent", None) or {}).items() if k == wait), key=lambda x: x[0], default=None)
            if rec:
                return {"open": {**_form(wait, _of_lead(rec[1])), "filed": True}, "done": True}
        return {}
    kind, cur, low = detect(text), getattr(s, "popup_open", "") or "", toyota.norm(text)
    if cur in ("service", "insurance") and kind == "car" and not toyota.TD_RE.search(low) and not BUY_RE.search(low):
        kind = ""                             # "Fortuner chahiye / hai" there is the customer's own car
    if kind and not cur and any(k == kind and time.time() - x[0] < 5 for (k, _), x in (getattr(s, "filed_recent", None) or {}).items()):
        return {}                             # "haan, test drive book kar do" was filed a moment ago: these are the same words
    took = getattr(s, "popup_took", None) or []
    again = _words(text) in took              # book_request was quicker and has taken these words already
    if again:
        took.remove(_words(text))
    s.popup_heard = ((getattr(s, "popup_heard", None) or []) + [_words(text)])[-3:]
    if kind and kind != cur:
        s.popup_open, s.popup_refused = kind, []
        if kind != shown:
            s.popup_done = done - {kind}      # a new request of the same kind
        _listen(s, kind, text, kind != shown)
        return {} if rt else {"wait": kind}
    if not cur:
        return {}
    old = values(cur, (getattr(s, "popup_st", None) or {}).get(cur) or {})
    f = (getattr(s, "popup_st", None) or {}).get(cur) if again else None
    f = f or _listen(s, cur, text, False)
    if cur != shown:
        if rt or not st.get("flow"):          # (inside a booking of the chained card toyota.turn answers the yes)
            why, v, _ = confirmed(s, cur, None, text, cut)
            if why == "ok":
                return {"open": _open(s, cur, v, {"via": "realtime"} if rt else None, _exchange(s, text)[1])}
        return {} if rt else {"wait": cur}
    if _words(text) in (getattr(s, "popup_yes", None) or []) and time.monotonic() - s.popup_shown_at < 15:
        early = True                          # the yes that opened it, transcribed only now
    submit = _submit(text)
    new = values(cur, f)
    out = {"fill": {k: v for k, v in new.items() if old.get(k) != v}}
    if (toyota.CANCEL_RE.search(low) and not out["fill"] and len(low.split()) <= 8 and not early
            and not toyota.find_models(text) and not toyota.find_area(text)):      # "Dwarka nahi chahiye" is a change, not a cancel
        (s.popup_st or {}).pop(cur, None)
        _unshow(s)
        s.popup_open = ""
        return {"close": True}
    if out["fill"]:
        _arm(s)
    if rt and submit and not early:
        rec = settle(s, "popup_voice")
        if rec:
            return {**out, "done": True, "say": thanks({"kind": cur, "want": new.get("want")}, getattr(s, "language", "") == "english"), "number": rec["phone"]}
    return out


def _of_lead(rec: dict) -> dict:
    ks = toyota.find_models(rec.get("model") or "")
    return {"flow": rec["type"], "name": rec.get("name"), "phone": rec.get("phone"), "model": ks[0] if ks else None, "showroom": rec.get("showroom"),
            "service": (rec["service"],) if rec.get("service") else None, "itype": rec.get("insurance"), "reg": rec.get("registration")}


def _typed(s, kind: str, have: dict) -> None:
    """What the customer typed in the form joins the spoken booking: she does not ask for it again."""
    v, err = check({**have, "kind": kind})
    ks = toyota.find_models(v.get("model") or "") if "model" not in err else []
    got = {"name": v.get("name") if "name" not in err else "", "phone": v.get("phone") if "phone" not in err else "", "model": ks[0] if ks else "",
           "showroom": v.get("place") if "place" not in err else "", "reg": v.get("reg") if "reg" not in err else "",
           "itype": next((k for k, lab in INS.items() if lab == v.get("itype")), "")}
    if v.get("service") and "service" not in err:
        got["service"] = next(((c[0], c[1]) for c in toyota.SERVICE_CATALOG.values() if c[0].split(" (")[0] == v["service"]), (v["service"],) * 2)
    got.update(when=v.get("when"), budget=v.get("budget"))
    got = {k: x for k, x in got.items() if x}
    want = {"buy": "new_car", "test_drive": "test_drive"}.get(have.get("want") or "") if kind == "car" else None
    st, f = toyota.state(s), (getattr(s, "popup_st", None) or {}).get(kind)
    if f is not None:
        f.update(got)
        if want:
            f["flow"] = want
        if v.get("email") and "email" not in err:
            f["email"] = v["email"]
    if _same_flow(kind, st.get("flow")):
        st.update(got)
        if want:
            st["flow"] = want
        st["step"] = toyota._next_step(st)
    else:
        st.update({k: got[k] for k in ("phone", "name") if k in got})


def check(body: dict) -> tuple[dict, dict]:
    """(clean values, {field: message})"""
    kind = body.get("kind")
    if kind not in KINDS:
        return {}, {"kind": "unknown form"}
    get = lambda k, n=60: re.sub(r"\s+", " ", str(body.get(k) or "")).strip()[:n]  # noqa: E731
    v, err, opt = {"kind": kind}, {}, options(kind)
    v["name"] = get("name", 50)
    if not NAME_RE.fullmatch(v["name"]):
        err["name"] = "Apna naam likhiye"
    digits = re.sub(r"\D", "", get("phone", 20))
    v["phone"] = digits[-10:] if len(digits) == 10 or (len(digits) == 12 and digits.startswith("91")) or (len(digits) == 11 and digits.startswith("0")) else ""
    if not re.fullmatch(r"[6-9]\d{9}", v["phone"]):
        err["phone"] = "10 digit mobile number likhiye"
    for k, msg in (("model", "Model chuniye"), ("place", "Location chuniye"), ("service", "Service chuniye"), ("itype", "Ek option chuniye")):
        if k in opt:
            v[k] = get(k)
            if v[k] not in opt[k]:
                err[k] = msg
    for k in ("when", "budget"):              # in the form only when the customer had said them
        if k in body:
            v[k] = get(k, 40)
    if kind == "service" and "model" in body:
        v["model"] = _fit(get("model"), options("car")["model"]) if get("model") else ""
    if kind == "car":
        v["want"] = "buy" if body.get("want") == "buy" else "test_drive"
    if kind == "insurance":
        v["email"], v["reg"] = get("email", 190), re.sub(r"[^A-Z0-9]", "", get("reg", 20).upper())
        if v["email"] and not EMAIL_RE.fullmatch(v["email"]):
            err["email"] = "Email sahi likhiye, ya khaali chhod dijiye"
        if v["reg"] and not PLATE_RE.fullmatch(v["reg"]):
            err["reg"] = "Aise likhiye: DL01AB1234, ya khaali chhod dijiye"
    return v, err


def file(s, v: dict) -> dict:
    """Saves the request and ends the spoken booking of the same thing, so she does not ask for it all again."""
    with _LK:
        return _file_form(s, v)


def _file_form(s, v: dict) -> dict:
    sent = getattr(s, "popup_sent", None)
    if sent is None:
        sent = s.popup_sent = {}
    key = tuple(sorted(v.items()))
    if key in sent:                       # a double tap / a retry after a lost answer
        return sent[key]
    if len(sent) >= 5:
        raise ValueError("too many requests")
    kind = v["kind"]
    if kind in (getattr(s, "popup_done", None) or set()):      # filed by voice or by the clock a moment before the tap
        old = (getattr(s, "filed_recent", None) or {}).get((kind, v["phone"]))
        if old:
            return old[1]
    ks = toyota.find_models(v.get("model") or "")
    itype = next((k for k, lab in INS.items() if lab == v.get("itype")), "")
    flow = {"car": "test_drive" if v.get("want") == "test_drive" else "new_car", "service": "service", "insurance": "insurance"}[kind]
    f = (getattr(s, "popup_st", None) or {}).get(kind) or {}         # what she collected and the form does not show
    extra = {**(f.get("lead_extra") or {}), "via": "popup_form", **({"email": v["email"]} if v.get("email") else {})}
    rec = _put(s, kind, {"flow": flow, "model": ks[0] if ks else None if "model" in v else f.get("model"), "itype": itype,
                         "service": (v["service"],) if v.get("service") else None, "reg": v["reg"] if "reg" in v else f.get("reg") or "",
                         "phone": v["phone"], "name": v["name"], "showroom": v.get("place", ""), "when": v["when"] if "when" in v else f.get("when") or "",
                         "budget": v["budget"] if "budget" in v else f.get("budget") or "", "lead_extra": extra})
    sent[key] = rec
    st = toyota.state(s)
    if _same_flow(kind, st.get("flow")):
        toyota._reset(st)
    st["phone"], st["name"] = v["phone"], v["name"]
    return rec


def thanks(v: dict, en: bool) -> str:
    what = {"car": "test drive" if v.get("want") == "test_drive" else "nayi gaadi", "service": "service", "insurance": "insurance"}[v["kind"]]
    if en:
        return f"Thank you! Your {what.replace('nayi gaadi', 'new car')} request is noted; our team will call you shortly."
    return f"Shukriya ji! Aapki {what} ki request note ho gayi hai, team aapko jaldi call karegi."
