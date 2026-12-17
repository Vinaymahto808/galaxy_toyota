"""AIVA-shaped calling loop, stdlib only (no FastAPI/websockets install needed).

    python human_bot/server/app.py --port 8010

Endpoints
  GET  /health                     -> {"ok":true,"provider":"...","persona":"..."}
  POST /session                    -> {session_id, greeting, chunks[]}
  POST /chat      (SSE)            -> events: backchannel, sentence, final
  POST /analyze                    -> AIVA post-call JSON contract
  GET  /                           -> browser demo (mic, streaming, TTS, avatar panel)

Why SSE and not WebSocket: the transport is the only stdlib-free part of a real
build. Swapping this for LiveKit/Agora is a transport change, not a brain change;
everything below (session context, barge-in, sentence-level TTS, emotion tags,
post-call analysis) stays identical.
"""

from __future__ import annotations

import argparse
import gzip
import inspect
import itertools
import json
import math
import os
import re
import signal
import socket
import sys
import threading
import time
import traceback
import urllib.request
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
# the avatar asset tree (ACR: <repo>/tran_moment). Galaxy Toyota: HUMAN_BOT_FACE_DIR, default <repo>/face/assets, laid
# out like tran_moment (prepared/face.jpg, prepared/bubble.mp4, prepared/idle.mp4, liveportrait/..., path_b/...).
FACE_DIR = Path(os.getenv("HUMAN_BOT_FACE_DIR") or HERE.parents[1] / "face" / "assets")

from llm.client import (  # noqa: E402
    OfflineBrain,
    offline_brain,
    STTUnavailable,
    TTSUnavailable,
    EDGE_VOICE_EN,
    EDGE_VOICE_HI,
    EMOTIONS,
    stt_status,
    transcribe,
    provider_name,
    stream_reply,
    LLM_TURN_BUDGET_S,
    cached_reply,
    cache_reply,
    synthesize,
    synthesize_stream,
    tts_cache_profile,
    tts_status,
)
from llm.knowledge import KB_TIMEOUT_S, knowledge_block, retrieve  # noqa: E402
from llm.reaction_clips import resolve as m3_overlay_resolve  # noqa: E402

# LATENCY 2026-12-01: the longest a live turn waits for the website passages, counted from when the lookup started
# (at /stt for a spoken turn, at the start of /chat otherwise). Median lookup 60-400 ms; the slow tail (0.9-2.5 s+)
# is cut here instead of holding the model back.
# LATENCY 2026-12-02: 1.6 -> 1.1 s. A fresh lookup takes 140-640 ms (Gemini query embedding, measured from this box);
# the 0.75-1.6 s waits seen on model turns were the stuck tail, and they came straight on top of the model's ~0.9 s.
KB_LIVE_WAIT_S = float(os.getenv("HUMAN_BOT_KB_LIVE_WAIT_S", str(min(KB_TIMEOUT_S, 1.1))))
# LATENCY 2026-12-01 (e2e bench): what a turn waits for the passages BEFORE its rules run. A fixed answer (a service's
# explanation, a guardrail line, a booking step) needs no passages: it waited 0.5-1.6 s for them. A lookup still running
# after this is finished only if the turn goes to the model (Session.knowledge_late).
KB_FIRST_WAIT_S = float(os.getenv("HUMAN_BOT_KB_FIRST_WAIT_S", "0.45"))
# LATENCY 2026-12-04: a Toyota turn starts its lookup only after its fixed answers passed (see _chat); 0 = at once
KB_DEFER = os.getenv("HUMAN_BOT_KB_DEFER", "1").lower() not in ("0", "false", "no", "off")
# LATENCY 2026-12-05 (text path): the model's first words go out as early as they safely can. no_regreet() no longer
# holds the first sentence (up to 80 chars) when its first word is plainly not a greeting, so the first-clause flush
# (split_first_phrase) can fire; SSE events leave without Nagle's wait. 0 = the 2026-12-04 behaviour.
FIRST_CHUNK_EARLY = os.getenv("HUMAN_BOT_FIRST_CHUNK_EARLY", "1").lower() not in ("0", "false", "no", "off")


# "Thinking takes time" (2026-12-01): the model's prompt was ~4.3k tokens (13 KB of rules + 4.2 KB of passages). On
# Groq's free tier that is about one turn per minute of token quota, so most turns hit 429 and waited on Gemini
# (TTFT 1.2-4 s) or the offline script. The model now sees the 3 best passages in <= 2000 chars (all 5 still feed
# the fast-path row match, the sources and the offline script) and a shorter history.
LLM_KB_PASSAGES = int(os.getenv("HUMAN_BOT_LLM_KB_PASSAGES", "3"))
LLM_KB_CHARS = int(os.getenv("HUMAN_BOT_LLM_KB_CHARS", "2000"))


def llm_kb_block(hits: list[dict], persona: dict) -> str:
    if persona.get("toyota") and os.getenv("HUMAN_BOT_TOYOTA_LEAN_PROMPT", "1").strip().lower() not in ("0", "false", "no", "off"):
        # LATENCY 2026-12-07 speed pass: the car's own facts are in the lean prompt already; 2 passages, 1400 chars
        return knowledge_block(hits[:TOYOTA_KB_PASSAGES], persona.get("company", "the company"), max_chars=TOYOTA_KB_CHARS)
    return knowledge_block(hits[:LLM_KB_PASSAGES], persona.get("company", "the company"), max_chars=LLM_KB_CHARS)


TOYOTA_KB_PASSAGES = int(os.getenv("HUMAN_BOT_TOYOTA_KB_PASSAGES", "2"))
TOYOTA_KB_CHARS = int(os.getenv("HUMAN_BOT_TOYOTA_KB_CHARS", "1400"))


class TurnTimer:
    """Per-turn latency breakdown: named marks in ms from the turn start, logged as one line and sent in `final`."""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.marks: dict[str, int] = {}

    def mark(self, name: str, once: bool = True) -> None:
        if once and name in self.marks:
            return
        self.marks[name] = int((time.perf_counter() - self.t0) * 1000)

    def ms(self) -> int:
        return int((time.perf_counter() - self.t0) * 1000)


def first_by(source, deadline: float, line: str, bridge_at: float | None = None):
    """Tokens of `source`; if its first one has not come by `deadline` (time.perf_counter() value), `line` instead
    and the source is abandoned (its thread finishes in the background, ignored).
    `bridge_at` (perf_counter value, optional): if the first token has not come by then either, BRIDGE is yielded once
    (the caller says the thinking bridge) and the wait for the first token goes on, still up to `deadline`."""
    import queue  # noqa: PLC0415
    q: "queue.Queue" = queue.Queue()

    def run() -> None:
        try:
            for tok in source:
                q.put(("tok", tok))
        except Exception as ex:  # noqa: BLE001
            q.put(("err", ex))
        q.put(("end", None))

    threading.Thread(target=run, daemon=True, name="turn-source").start()
    first = True
    while True:
        try:
            if first and bridge_at is not None and bridge_at < deadline:
                try:
                    kind, val = q.get(timeout=max(0.0, bridge_at - time.perf_counter()))
                except queue.Empty:
                    bridge_at = None
                    yield BRIDGE
                    continue
            else:
                kind, val = q.get(timeout=max(0.0, deadline - time.perf_counter()) if first else None)
        except queue.Empty:
            print(f"[turn] no reply words in {TURN_HARD_S:g}s: graceful line", file=sys.stderr, flush=True)
            yield line
            return
        if kind == "err":
            raise val
        if kind == "end":
            return
        first = False
        yield val


def log_turn_timing(sid: str, tm: "TurnTimer", timing: dict) -> None:
    """One line per turn: where the time went (ms from the turn start). The first sentence's time to first audio
    is added when its clip has started (from the TTS job, in the background)."""
    first = getattr(tm, "first", None)

    def run() -> None:
        tts_ms = None
        if first:
            try:
                job = getattr(tm, "jobs", {}).get(first["text"])
                end = time.monotonic() + 15
                while job is not None and job.first_ms is None and not job.done and time.monotonic() < end:
                    time.sleep(0.02)
                tts_ms = job.first_ms if job is not None else None
            except Exception:  # noqa: BLE001
                pass
        parts = " ".join(f"{k}={v}" for k, v in timing.items())
        audio = (timing.get("sentence", 0) + tts_ms) if tts_ms is not None else None
        print(f"[turn] {sid} {parts} tts_first={tts_ms} audio1={audio}", file=sys.stderr, flush=True)

    threading.Thread(target=run, daemon=True, name="turn-log").start()
from memory.store import ConversationStore  # noqa: E402
from crm.outbox import Outbox  # noqa: E402
from crm.bitrix24 import sink_from_env as bitrix_sink_from_env  # noqa: E402
from crm import acr_leads  # noqa: E402
from crm import site_form  # noqa: E402
from crm.service_request import SERVICE_GUIDE, SERVICE_SLUG, REG_RE as SR_REG_RE, corrected_name, form_asked, form_prefill, form_reason, is_hold, is_question, phone_in, validate_form, wants_booking  # noqa: E402
from llm import urdu_deva  # noqa: E402
from crm.service_request import _DIGIT_WORDS as SR_DIGIT_WORDS, turn_slots as sr_turn_slots  # noqa: E402
from llm.pages import (
    about_line, find_page, from_kb, named_service, named_services, page_line, page_terms,
    service_page, topic_page, wants_service, wants_some_service, with_roman, overview as pages_overview,
)  # noqa: E402
from llm import intents as meaning  # noqa: E402  (meaning-based service / intent matcher, an extra signal)
from llm import hindi_script  # noqa: E402
from llm import popup  # noqa: E402  (the request forms beside the card)
from llm import toyota  # noqa: E402  (Galaxy Toyota data answers + booking flows)
from llm import talklang  # noqa: E402  (one language for the whole voice talk)
NAV_ON = os.getenv("HUMAN_BOT_NAV", "1").strip().lower() not in ("0", "false", "no", "off")    # "page dikhao" navigation
_RT_COMPARE_RE = re.compile(r"\b(?:vs|versus|compare\w*|comparison|muqabla|mukabla)\b|तुलना", re.I)
_TEL_RE = re.compile(r"^tel:\+91[6-9]\d{9}$")


def safe_action(a) -> bool:
    """An on-screen button the card may show: an https link, or a call to an Indian mobile number (tel:+91...)."""
    h = str((a or {}).get("href", "")) if isinstance(a, dict) else ""
    return h.startswith("https://") or bool(_TEL_RE.match(h))


# S2S card: "new car leni hai" / "nayi gaadi dekhni hai" -> the site's car line-up (/toyota-cars)
_RT_NEWCAR_RE = re.compile(r"\b(?:new|nayi|nai|naya|nyi)\s+(?:car|cars|gaadi|gadi|gaddi|vehicle)\b|\b(?:car|gaadi|gadi)\s+(?:leni|lena|kharid\w*|"
                           r"buy)\b|\bbuy\s+(?:a\s+)?(?:car|toyota)\b|\b(?:all|saari|sari|kaun\s*kaun\s*si)\s+(?:cars|gaadiyan|gaadi)\b"
                           r"|नई\s*(?:कार|गाड़ी)|(?:कार|गाड़ी)\s*(?:लेनी|लेना|खरीद)", re.I)
FORM_ON = os.getenv("HUMAN_BOT_FORM", "1").strip().lower() not in ("0", "false", "no", "off")  # on-screen request form
FORM_LINES = {   # what Neha says as the form slides up (spoken; the server adds it to the /tts allow-list)
    "insurance": "Ji, insurance claim mein main poori madad karti hoon. Screen par ek chhota form khul gaya hai, "
                 "details bhar ke Submit kar dijiye, ya mujhe bol kar bata dijiye.",
    "service": "Ji zaroor. Screen par ek chhota form khul gaya hai, details bhar ke Submit kar dijiye, "
               "ya mujhe bol kar bata dijiye.",
}
# The same lines for a customer speaking English (llm/language.py), spoken in the Indian English voice
# 2026-11-24 owner: "servicing karani hai" -> first WHICH service; once a specific one is named the booking form opens
# 2026-11-27 owner script (the opening of a service persona). The full owner text, ~45 s spoken, is the reference
# reading for the voice recording (voice_clone/RECORDING_SCRIPT.md); the first ~12 s of it is the greeting.
# 2026-11-27 owner, round 2: the opening only greets and asks problem-or-service; the model and the rest are asked
# later in the flow, as before.
SERVICE_OPENER = "Namaste, main {name} bol rahi hoon {company} se. Aapki car mein kya problem hai, ya servicing karwana chahte hain?"
SERVICE_OPENER_WORDS = 24   # the first-turn word cap (14) would cut the owner's opener
ASK_WHICH = "Ji zaroor. Kis cheez ki servicing karwani hai? Jaise regular service, AC, battery, brakes, engine, ya denting-painting?"
ASK_WHICH_EN = "Sure. Which service do you need? For example regular service, AC, battery, brakes, engine, or denting and painting?"
SITE_FORM_LINE = "Ji, {title} ke liye maine website ka booking form khol diya hai. Aap ye fill kar dijiye, aapka confirmation aa jayega."
SITE_FORM_LINE_EN = "Sure, I've opened the booking form for {title} on the website. Please fill it in and you'll get your confirmation."
CARD_FORM_LINE = "Ji, {title} ke liye screen par booking form khul gaya hai. Aap ye fill kar dijiye, aapka confirmation aa jayega."
CARD_FORM_LINE_EN = "Sure, a booking form for {title} is open on your screen. Please fill it in and you'll get your confirmation."
# 2026-11-24 owner, step 2: the service's page opens, Neha says what is done there, then asks model + registration
EXPLAIN_LINE = ("Ji zaroor, screen par {title} ka page khul gaya hai, aap dekh sakte hain. Ismein hum {about} karte hain. "
                "Aapki car ka model aur registration number bata dijiye?")
EXPLAIN_LINE_EN = ("Sure, the {title} page is open on your screen. We do {about}. "
                   "Could you tell me your car's model and registration number?")
# step 3: with the car details the booking form opens; the mobile number comes next
DETAILS_FORM_LINE = ("Shukriya ji. {title} ke liye maine website ka booking form khol diya hai. "
                     "Aapka mobile number bata dijiye, servicing ke liye aapko call aa jayega.")
DETAILS_FORM_LINE_EN = ("Thank you. I've opened the booking form for {title} on the website. "
                        "Please share your mobile number; you'll get a call for the servicing.")
DETAILS_CARD_LINE = ("Shukriya ji. {title} ke liye screen par booking form khul gaya hai. "
                     "Aapka mobile number bata dijiye, servicing ke liye aapko call aa jayega.")
DETAILS_CARD_LINE_EN = ("Thank you. A booking form for {title} is open on your screen. "
                        "Please share your mobile number; you'll get a call for the servicing.")
# the question of each step, asked again after Neha answers a question in between
STEP_Q = {"which": ("Kis cheez ki servicing karwani hai?", "Which service do you need?"),
          "car": ("Aapki car ka model aur registration number bata dijiye?", "Could you tell me your car's model and registration number?"),
          "phone": ("Aapka mobile number bata dijiye, servicing ke liye aapko call aa jayega.", "Please share your mobile number; you'll get a call for the servicing."),
          "name": ("Aapka naam kya hai?", "May I have your name?"),
          "confirm": ("Main yeh request bhej doon?", "Shall I send this request?")}
PHONE_AGAIN = ("Mobile number 10 digit ka bata dijiye, jaise 98 1234 5678.", "Please share a 10-digit mobile number.")
# the step question asked again right after the same question: a gentler wording that also says the number is optional
STEP_Q_ALT = {"phone": ("Booking ke liye bas aapka mobile number chahiye. Na dena ho toh koi baat nahi, aap hamein seedha call "
                        "ya WhatsApp bhi kar sakte hain.",
                        "To book it I just need your mobile number. If you'd rather not share it, no problem, you can call "
                        "or WhatsApp us directly."),
              "name": ("Aur booking kis naam se karun?", "And what name should I put the booking under?"),
              "which": ("Gaadi mein kya kaam karwana hai, ya koi problem hai?", "What does the car need, or is there a problem with it?")}
HOLD_LINE = ("Ji zaroor, aaram se. Jab ready hon, bata dijiye.", "Sure, take your time. Tell me when you're ready.")
TWO_LINE = ("Ji, dono ho jayenge. Pehle {a} ya {b}, kaunsa note karun?", "Sure, we do both. Shall I note {a} or {b} first?")
CHANGE_LINE = ("Theek hai ji, {title} ke liye note kar liya, page aur form dono update kar diye hain.",
               "Okay, noted {title}; I've updated the page and the form.")
HUMAN_LINE = ("Ji zaroor, hamari team aapko call karegi. Aapka mobile number bata dijiye?",
              "Sure, our team will call you. Please share your mobile number.")
READBACK = ("Toh main note kar leti hoon: {title}{car}, number {digits}, naam {name}. Main yeh request bhej doon?",
            "Let me note it: {title}{car}, number {digits}, name {name}. Shall I send this request?")
NOT_YES = ("Koi baat nahi. Bataiye, kya badalna hai?", "No problem. What should I change?")
# 2026-12-02 QA (all-questions bench): plainly non-car requests. "pizza order kar do" was read as a booking ("kis cheez
# ki servicing?") and "What is the capital of France?" got the Hinglish line from the model. Only with no car word.
OFFTOPIC_RE = re.compile(r"\b(pizza|burger|biryani|khana\s+(?:order|mangwa\w*)|food\s+order|zomato|swiggy|movie|film|cricket|"
                         r"match\s+kaun|ipl|mausam|weather|joke|chutkula|gaana|song|recipe|capital\s+of|prime\s+minister|"
                         r"president|stock|share\s+market|bitcoin|homework|flight|train\s+ticket|hotel\s+book\w*)\b", re.I)
CAR_WORD_RE = re.compile(r"\b(car|gaadi|gadi|gaari|vehicle|engine|brake\w*|tyre|tire|battery|clutch|ac|service|servicing|"
                         r"repair|workshop|insurance|denting|painting)\b|गाड़ी|कार|सर्विस", re.I)
# 2026-12-02 QA: "kaise ho aap?" got "Aap kaise ho? Aapki car mein kya problem hai?" from the model (never said she is fine)
HOW_ARE_YOU_RE = re.compile(r"^\W*(?:(?:aur\s+)?(?:aap|tum)\s+kaise\s+(?:ho|hain|hai)|kaise\s+(?:ho|hain)\s+(?:aap|tum)|kya\s+haal(?:\s+(?:hai|chaal))?|"
                            r"how\s+are\s+you(?:\s+doing)?|how'?s\s+it\s+going|आप\s+कैसे\s+(?:हो|हैं)|कैसे\s+हो\s+आप)\W*(?:ji|neha|जी)?\W*$", re.I)
HOW_ARE_YOU_LINE = ("Main bilkul theek hoon ji, shukriya! Bataiye, aapki gaadi mein kya help chahiye?",
                    "I'm doing well, thank you! How can I help with your car today?")
OUT_OF_SCOPE_RE = re.compile(r"\b(nayi\s+gaadi|nayi\s+car|new\s+car|gaadi\s+kh?a?ree?d\w*|car\s+kh?a?ree?d\w*|kharee?d\w*\s+(?:ni|na)|"
                             r"buy\s+a\s+car|konsi\s+(?:car|gaadi)\s+(?:loon|lu|lein|kharid\w*)|loan|emi\b|finance|"
                             r"bechni|sell\s+my\s+car|job|naukri|vacancy)\b", re.I)
# 2026-11-25 QA fixes ------------------------------------------------------------------------------------------
WANT_RE = re.compile(r"\b(?:karna|karni|karwana|karwani|karana|karani|chahiye|lena|leni)\s+(?:hai|h|tha)\b|\b(?:want|need)\b", re.I)
RESCHEDULE_RE = re.compile(r"\b(aage\s+kar\w*|postpone\w*|reschedul\w*|(?:date|din|time|slot)\s+(?:badal\w*|change)|"
                           r"kal\s+nahi\s+aa\s+pa\w*|nahi\s+aa\s+paunga|nahi\s+aa\s+paungi)\b", re.I)
CANCEL_RE = re.compile(r"\b(cancel\w*|rehne\s+do|rahne\s+do|chhod\s*do|chhodo|mat\s+karo|nahi\s+karwan\w*|band\s+karo|"
                       r"don'?t\s+(?:book|want)|not\s+interested|forget\s+it)\b", re.I)
CANCEL_LINE = ("Theek hai ji, maine booking cancel kar di. Kabhi bhi zaroorat ho toh bas bata dijiye.",
               "Alright, I've cancelled the booking. Just tell me whenever you need us.")
NOT_INTERESTED_RE = re.compile(r"\b(nahi|nahin|no|mat|not|don'?t)\b|नहीं|नही", re.I)   # not "na": "kar do na" is a yes
BYE_RE = re.compile(r"^\W*(?:(?:ok(?:ay)?|achha|acha|accha|theek\s+hai|thik\s+hai)[\s,.!]+)?(?:bye|bye\s*bye|thank\s*you|thanks|thankyou|thnx|shukriya|"
                    r"dhanyavaad|dhanyawad|alvida|tata)(?:[\s,.!]+(?:ji|bye|so\s+much|neha|very\s+much|aapka|thank\s*you|thanks))*\W*$", re.I)
# "ठीक है, धन्यवाद" (2026-11-28 QA: in the booking flow it got "Please share your mobile number" again)
BYE_HI_RE = re.compile(r"^[\s,.!।]*(?:(?:ठीक\s*है|अच्छा|ओके)[\s,.!।]*)?(?:धन्यवाद|शुक्रिया|बाय|अलविदा|थैंक\s*यू)"
                       r"(?:[\s,.!।]*(?:जी|बाय|आपका))*[\s,.!।]*$")
# 2026-12-01 speech QA: "Aapka din shubh rahe" is a dubbed "have a nice day"; a Delhi advisor says "take care"
BYE_LINE = ("Thank you ji! Jab bhi zaroorat ho, main yahin hoon. Take care!",
            "Thank you! I'm here whenever you need us. Have a great day.")
# leaving in the middle of a booking: no push for the number, the customer can come back or call / WhatsApp
BYE_BOOKING_LINE = ("Theek hai ji, koi baat nahi. Booking poori karni ho toh kabhi bhi yahan bata dijiye, ya hamein seedha "
                    "call ya WhatsApp kar lijiye. Take care!",
                    "No problem. Whenever you'd like to finish the booking, just tell me here, or call or WhatsApp us "
                    "directly. Have a great day!")
BYE_SHORT = ("Bye ji, take care!", "Bye, take care!")   # a second goodbye ("thank you" then "bye"): short, not verbatim
# "nahi" / "number nahi dena" at the mobile step: acknowledged, never asked again (2026-11-28 QA booking loop)
REFUSE_LINE = ("Koi baat nahi ji, number dena zaroori nahi hai. Aap jab chahein hamein seedha call ya WhatsApp kar sakte "
               "hain, ya baad mein yahin number bata dijiye. Aur kuch madad karun?",
               "No problem, you don't have to share your number. You can call or WhatsApp us directly whenever you like, "
               "or tell me the number here later. Anything else I can help with?")
# the mobile step heard no usable number (STT garbage: "tu yehi bina raha hai, jab se hai tibse?" got "samajh nahi
# payi" + the same question): say the NUMBER was not heard, then offer typing / WhatsApp, never loop
PHONE_UNCLEAR = ("Sorry ji, number theek se sunai nahi diya. Please ek-ek digit dheere boliye, ya type kar dijiye.",
                 "Sorry, I didn't catch the number clearly. Could you say it slowly, one digit at a time, or type it?")
PHONE_TYPE = ("Maaf kijiye, number abhi bhi saaf nahi aaya. Aap number yahan type kar dijiye, ya hamein seedha WhatsApp kar "
              "lijiye, team wahin se booking confirm kar degi.",
              "Sorry, I still couldn't catch it. Please type the number here, or WhatsApp us directly and the team will "
              "confirm the booking there.")
REG_AT_PHONE = ("Gaadi ka number {reg} note kar liya. Ab aapka 10 digit mobile number bata dijiye.",
                "I've noted the car number {reg}. Now please share your 10-digit mobile number.")
PHONE_LATER = ("Theek hai ji. Jab number dena ho, yahin bata dijiye, ya hamein seedha call ya WhatsApp kar lijiye.",
               "Alright. Whenever you're ready, just tell me the number here, or call or WhatsApp us directly.")
PHONE_PART = ("Maine {d} suna, baaki digits bata dijiye?", "I heard {d}. Could you tell me the remaining digits?")
# a real side question at the mobile step names something of the booking / the workshop; garbled STT does not
SIDE_Q_RE = re.compile(r"\b(price|cost|rate|kitn\w+|time|timing\w*|kab|when|kal|tomorrow|today|aaj|parso|subah|morning|shaam|"
                       r"evening|pickup|pick\s+up|drop|address|kahan|kaha|where|location|warranty|guarantee|service\w*|car|"
                       r"gaadi|gadi|brake\w*|ac|payment|pay|upi|cash|card|open|close|band|bring|la\s+sakt\w*|aa\s+sakt\w*|"
                       r"can|could|will|would|do\s+you|how|what|why|which|kya\s+aap|kaise|kyun|kaun\w*|centre|center|"
                       r"workshop|branch|insurance|claim|estimate|discount|offer|parts?|number|mobile|phone|whatsapp|call)\b", re.I)
# "nahi" to "kis cheez ki servicing?" (2026-11-28 QA: "samajh nahi paayi")
NO_NEED_LINE = ("Koi baat nahi ji. Agar gaadi mein koi problem ho, ya price, timing, pickup ke baare mein kuch poochna ho, "
                "toh bataiye, main madad karti hoon.",
                "No problem. If there's any problem with your car, or you'd like to ask about prices, timings or pickup, "
                "just tell me and I'll help.")
ACK_RE = re.compile(r"^\W*(?:ok(?:ay)?|okk+|achha|acha|accha|theek\s+hai|thik\s+hai|theek|hmm+|haan|haan\s+ji|ji|ji\s+haan|"
                    r"sure|alright|fine|got\s+it|samajh\s+gaya|samajh\s+gayi|ठीक\s*है|अच्छा|ओके|हाँ|हां|जी)\W*$", re.I)
# "kya ye dangerous hai? chala sakta hu?" (2026-11-28 QA: fell to "samajh nahi paayi"): a fixed, safe answer
SAFETY_RE = re.compile(r"\b(dangerous|danger|khatarnak|khatra\w*|unsafe|safe\s+(?:hai|h|he|rahega|hoga|to\s+drive)|"
                       r"is\s+it\s+safe|chala\s+(?:sakta|sakte|sakti|sakun|sakoon|lu|loon|skta|skte)|chalana\s+(?:safe|theek|thik|sahi)|"
                       r"drive\s+(?:kar\s+)?(?:sakta|sakte|sakti|skta)|"
                       r"can\s+i\s+(?:still\s+)?drive|(?:ok(?:ay)?|fine)\s+to\s+drive|should\s+i\s+(?:drive|stop))\b|खतरनाक|चला\s*सकत", re.I)
SAFETY_BRAKE = ("Brake safety ka mamla hai ji. Agar brake dabane par ghisne ki awaaz aa rahi hai, pedal neeche ja raha hai ya "
                "brake kamzor lag rahe hain, toh gaadi abhi mat chalaiye. Jaldi brake inspection karwa lijiye, pickup bhi "
                "arrange ho sakta hai.",
                "Brakes are a safety matter. If there's a grinding noise, the pedal sinks or the brakes feel weak, please "
                "don't drive the car for now. Get a brake inspection soon; we can arrange a pickup too.")
SAFETY_GENERIC = ("Safety pehle ji. Agar warning light jal rahi hai, gaadi garam ho rahi hai, ya brake ya steering mein dikkat "
                  "hai, toh gaadi mat chalaiye. Jaldi inspection karwa lijiye, pickup bhi arrange ho sakta hai.",
                  "Safety first. If a warning light is on, the car is overheating, or the brakes or steering feel wrong, "
                  "please don't drive it. Get it inspected soon; we can arrange a pickup too.")
SAFETY_OFFER = ("Main aapke liye inspection book kar doon?", "Shall I book an inspection for you?")
# "What services do you offer?" in English got the Hinglish overview (2026-11-28 QA): the same facts in English
OVERVIEW_EN = ["Sure. Auto Car Repair is a multi-brand car workshop with four centres in Delhi NCR: Okhla, Moti Nagar, "
               "Noida and Gurgaon.",
               "We do regular service, AC repair, denting and painting, insurance claims, detailing, and brake, clutch and "
               "suspension work, and pickup and drop can be arranged too.",
               "I'm opening the Services page for you. What can I help you with?"]


def is_bye(text: str) -> bool:
    t = (text or "").strip()
    return bool(BYE_RE.search(t) or BYE_HI_RE.search(t))


def last_bot(s: "Session", n: int = 1) -> list[str]:
    """The last n things Neha said, newest first."""
    out = [t.get("text", "") for t in reversed(s.transcript) if t.get("role") == "assistant"]
    return out[:n]


def bye_line(s: "Session", L: int, booking: bool = False) -> str:
    """The goodbye: the full line once, then a short "Bye ji, take care!" (it used to repeat 3 sentences verbatim)."""
    said = " ".join(last_bot(s, 3))
    if any(x[0] in said or x[1] in said for x in (BYE_LINE, BYE_BOOKING_LINE)):
        return BYE_SHORT[L]
    return (BYE_BOOKING_LINE if booking else BYE_LINE)[L]
COMPLAINT_RE = re.compile(r"\b(loot\w*|mehe?nga|mahenga|expensive|costly|bakwas|fraud|cheat\w*|ghatiya|bekaar|bekar|rip\s*off)\b", re.I)
COMPLAINT_LINE = ("Main samajh sakti hoon ji, aapki chinta bilkul jayaz hai. Team pehle aapko poora estimate batayegi, "
                  "phir aap aaram se decide kar lijiye.",
                  "I understand, that's a fair concern. The team will give you the full estimate first, then you can decide.")
# a complaint about OUR past work (2026-11-25 loop: "tumhari service bahut kharab thi, gaadi me scratch aa gaye" opened
# the Denting page cheerfully): apologise and hand to a senior advisor, never sell
SERVICE_COMPLAINT_RE = re.compile(
    r"\b(?:tumhar\w*|tumne|aapk\w*|aapne|your|you\s+guys|last\s+time|pichh?l[ie]\s+baar|aap\s+logo?n?|tum\s+log|aapke\s+yahan)\b"
    r"[^.?!]{0,50}\b(?:kharab|kharaab|bekaar|bekar|bura|buri|ghatiya|bakwas|worst|bad|poor|scratch\w*|damage\w*|toot\w*|tod\s+di\w*)\b"
    r"|\b(?:complaint|shikayat|not\s+(?:happy|satisfied)|khush\s+nahi|satisfied\s+nahi|bad\s+experience|poor\s+service)\b"
    # a repeat fault after OUR work: "pichle hafte aapse service karwayi thi, ab phir se awaaz" (loop round 5)
    r"|\b(?:aapse|aapke\s+yahan|tumse|aap\s+logon\s+se|from\s+you|with\s+you)\b[^.?!]{0,40}\b(?:karwa\w*|kiya|ki\s+thi|done|serviced|repaired)\b"
    r"[^.?!]{0,50}\b(?:phir|fir|dobara|again|still|abhi\s+bhi|wapas)\b", re.I)
SORRY_LINE = ("Mujhe sach mein afsos hai ji ki aapka experience accha nahi raha. Main yeh senior team tak pahuncha deti hoon, "
              "woh aapko call karke ise theek karenge. Aapka mobile number bata dijiye?",
              "I'm really sorry your experience wasn't good. I'll take this to our senior team and they'll call you to "
              "make it right. Could you share your mobile number?")
CHANGE_NUMBER_RE = re.compile(r"\b(?:number|mobile|phone)\b[^.?!]{0,25}\b(?:badal\w*|change\w*|update\w*|galat)\b"
                              r"|\b(?:badal\w*|change|update)\b[^.?!]{0,25}\b(?:number|mobile|phone)\b", re.I)
CHANGE_NUMBER_LINE = ("Ji, naya mobile number bata dijiye, main team ko note karwa deti hoon taaki booking update ho jaaye.",
                      "Sure, tell me the new mobile number and I'll have the team update your booking.")
# "kya aap log genuine ho? fraud to nahi" is a trust question, not a price complaint (loop round 7): reassure with
# facts the KB already states (centres, OEM parts, written warranty, estimate approved first)
TRUST_RE = re.compile(r"\b(genuine\s+ho|genuine\s+company|fraud\s+(?:to\s+)?nahi|fraud\s+ho|trust\s+kar\w*|bharosa|bharosemand|"
                      r"legit\w*|is\s+this\s+(?:a\s+)?(?:real|genuine)|are\s+you\s+(?:legit|genuine|real\s+company)|scam)\b", re.I)
TRUST_LINE = ("Ji, bilkul bharosa kar sakte hain. Auto Car Repair ke Delhi NCR mein 4 centres hain, genuine OEM parts lagte hain, "
              "har kaam ke saath written warranty card milta hai, aur kaam aapke approve kiye estimate ke baad hi shuru hota hai.",
              "Yes, you can trust us. Auto Car Repair has 4 centres in Delhi NCR, uses genuine OEM parts, gives a written "
              "warranty card with every job, and starts work only after you approve the estimate.")
ACCIDENT_RE = re.compile(r"\b(accident|takkar|thok|thuk|collision|crash\w*|thokar)\b|टक्कर|एक्सीडेंट", re.I)
PROBLEM_RE = re.compile(r"\b(nahi|nahin|kharab|kharaab|awaaz|aawaz|noise|sound|leak\w*|tapak\w*|smell|badbu|problem|issue|dikkat|ho\s+gay[ai]|band|toot\w*|dhundli|ganda|gandi|bhaari|bhari|garam|overheat\w*|not\s+working|stopped|broken|grinding|vibrat\w*|dhua\w*|dhuan|dhuaan|puncture|dead|flat|chatak\w*)\b|नहीं|खराब|आवाज|धुआ", re.I)   # a symptom told ("AC se smell", "steering bhaari"), not a plain request
ACCIDENT_LEAD = ("Oh, yeh sun ke bura laga ji, umeed hai aap theek hain.", "Oh, I'm sorry to hear that, I hope you're okay.")
IDENTITY_RE = re.compile(r"\b(aap\s+kaun\s+ho|tum\s+kaun\s+ho|kaun\s+ho\s+aap|who\s+are\s+you|robot|chatbot|bot\s+ho|ai\s+ho|insaan\s+ho|insan\s+ho|real\s+ho|machine\s+ho|"
                         r"are\s+you\s+(?:a\s+)?(?:human|real|robot|bot|ai))\b", re.I)
IDENTITY_LINE = ("Main Neha hoon, Auto Car Repair ki AI service advisor. Gaadi ki service mein poori madad karungi, aur agar team se "
                 "baat karni ho toh bas bata dijiye.",
                 "I'm Neha, Auto Car Repair's AI service advisor. I can help with anything about your car's service, and if "
                 "you'd like to talk to the team, just tell me.")
PAGE_OPEN_LINE = ("Ji, screen par {title} ka page khul gaya hai.", "Sure, the {title} page is open on your screen.")
ABOUT_Q_RE = re.compile(r"\b(batao|bataiye|bataye|kya\s+kya|kya\s+hai|kya\s+hota|kya\s+karte|kaise\s+hot\w*|about|details?|"
                        r"jaankari|jankari|what\s+(?:is|do|does|are)|tell\s+me)\b", re.I)
URGENT_PATHS = ("/category/car-emergency-services", "/car-roadside-assistance")
STRANDED_RE = re.compile(r"\b(band\s+ho\s+ga\w*|band\s+pad\w*|ruk\s+ga\w*|start\s+nahi|beech\s+raste|bich\s+raste|raste\s+mein|"
                         r"road\s+pe|highway|stuck|broke\s+down|broken\s+down|won'?t\s+start|stranded)\b", re.I)
URGENT_LINE = ("Ji, pareshaan mat hoiye, main madad karti hoon. Screen par {title} ka page khul gaya hai, ismein hum {about} karte hain. "
               "Jaldi madad ke liye aapki car ka model aur registration number bata dijiye?",
               "Don't worry, I'll help you. The {title} page is open on your screen; we do {about}. "
               "To get help to you quickly, could you tell me your car's model and registration number?")
FORM_NAME_LINE = ("Shukriya ji. {title} ke liye maine website ka booking form khol diya hai. Aapka naam kya hai?",
                  "Thank you. I've opened the booking form for {title}. May I have your name?")
ATTR_RE = re.compile(r"\b(warranty|guarantee|gaurantee|fark|difference|compare|vs)\b", re.I)
NAME_STOP = {"naam", "name", "galat", "hai", "h", "mera", "meri", "my", "is", "wrong", "sahi", "ji", "actually", "its", "it's",
             "the", "correct", "spelling", "nahi", "not", "se", "ka", "toh", "to", "please", "kar", "do", "likho", "likhiye",
             "change", "badlo", "naam:", "नाम", "गलत", "है", "मेरा", "सही", "जी"}


def name_correction(text: str) -> str:
    """"naam galat hai, Sunil Kumar hai" / "my name is Rahul, not Rohit" -> the corrected name ("" if none)."""
    if not re.search(r"\b(naam|name)\b|नाम", text or "", re.I):
        return ""
    t = re.sub(r"\b(?:not|nahi)\s+\S+", " ", text, flags=re.I)          # "Rahul, not Rohit": drop the wrong one
    words = [w.strip(" .,!?।:;\"'") for w in t.split()]
    keep = [w for w in words if w and w.lower() not in NAME_STOP and NAME_WORD.match(w)]
    if 1 <= len(keep) <= 3:
        return " ".join(w.title() if w.isascii() else w for w in keep)
    return ""


def english_about(about: str) -> str:
    a = about.replace(" aur ", " and ").replace(", yaani ", ", i.e. ")
    a = re.sub(r"\s+ki\s+safai\b", " cleaning", a)
    a = re.sub(r"\s+ka\s+kaam\b", " work", a)
    return re.sub(r"\s+k[aei]\s+", " ", a)
HUMAN_RE = re.compile(r"\b(insaan|human|real\s+person|agent|manager|executive|kisi\s+se\s+baat|aadmi\s+se|team\s+se\s+baat|"
                      r"call\s+(?:me\s+)?back|callback|call\s+kar\s+(?:do|dena|lena|dijiye|lijiye)|mujhe\s+call)\b", re.I)
# an information question (where / when open / address) is never a hand-off, whatever the meaning matcher says
# (2026-11-26 suite: "Moti Nagar ka address batao" got "team aapko call karegi, mobile number")
INFO_Q_RE = re.compile(r"\b(address|kahan|kahaan|kidhar|location|located|where|timings?|khul\w*|open\w*|pata\s+(?:batao|bataiye|kya))\b", re.I)
LATER_RE = re.compile(r"\b(baad\s+mein|later|kuch\s+der\s+mein|abhi\s+nahi|bas\s+pooch\w*|bas\s+puch\w*|"
                      r"just\s+(?:asking|checking|enquiring)|abhi\s+zaroorat\s+nahi)\b", re.I)   # "bas pooch raha tha" (loop)
PRICE_RE = re.compile(r"\b(price|rate|cost|kitne\s+ka|kitne\s+ki|kitna\s+(?:hoga|hai|aayega|aaega|ayega|lega|padega)|kitna\s+lag\w*|kitna\s+pad\w*|kitne\s+lag\w*|charges?|how\s+much(?!\s+(?:time|long))|"
                      r"kharch\w*|paise|paisa|fees?|estimate)\b", re.I)
NAME_WORD = re.compile(r"^[A-Za-z\u0900-\u097F]{2,20}$")


ASK_DETAILS_RE = re.compile(r"\b(mobile|phone|number|naam|name|model|registration|contact)\b.{0,50}(bata|share|dijiye|dena|chahiye|\?)|"
                            r"\b(bata\s+dijiye|share\s+kar)\b.{0,30}\b(mobile|number|naam|model)\b", re.I)


TIME_PROMISE_RE = re.compile(r"\b(fix|fixed|confirm\w*|book\w*|schedule\w*|appointment|slot)\b[^.?!]{0,40}"
                             r"\b(\d{1,2}(?::\d{2})?\s*(?:baje|bje|am|pm|a\.m\.|p\.m\.)|subah|shaam|dopahar|morning|evening|afternoon)\b"
                             r"|\b(\d{1,2}(?::\d{2})?\s*(?:baje|bje|am|pm)|subah|shaam|morning|evening)\b[^.?!]{0,30}"
                             r"\b(fix|fixed|confirm\w*|booked|scheduled|pakka)\b", re.I)


def drop_detail_asks(tokens, when: str = ""):
    """The model's answer inside the booking flow, minus any sentence that asks for personal / car details: the
    step machine asks the right one itself (2026-11-24: the model asked for the mobile at the car step)."""
    # 2026-11-25: also any question of the model's own ("Kya aap booking karna chahenge?", "kaunsi insurance?"):
    # the step question follows, two questions in a row is one too many. "rahe.Kya" (no space) is split too.
    def keep(sent: str) -> bool:
        if TIME_PROMISE_RE.search(sent) and not (when and when.lower() in sent.lower()):
            return False        # "kal subah 10 baje fix hai": a time only the stored `when` slot may say (2026-11-28)
        return not ASK_DETAILS_RE.search(sent) and not sent.rstrip().endswith("?")

    buf = ""
    for tok in tokens:
        buf += tok
        while True:
            m = re.search(r"[.?!।](\s+|$|(?=[A-Zऀ-ॿ]))", buf)
            if not m or (m.end() == len(buf) and not m.group(1)):
                break
            sent, buf = buf[:m.end()], buf[m.end():]
            if keep(sent):
                yield sent.rstrip() + " "
    if buf.strip() and keep(buf):
        yield buf


def booking_step(s: "Session", slots: dict) -> str | None:
    """Which question the booking flow is waiting on (None outside the flow, or while the customer has put the
    booking aside: "number nahi dena", "bye")."""
    if s.service_request or getattr(s, "paused", False):
        return None
    if s.sr_pending:
        return "confirm"
    if s.form_sent:
        return "phone" if not slots.get("phone") else ("name" if not slots.get("name") else "confirm")
    if s.chosen:
        return "car" if s.interested else "offer"
    if s.asked_which:
        return "which"
    return None


GENERIC_SERVICE_RE = re.compile(r"\b(servic\w*|sarvis\w*)\b|सर्विस", re.I)
CAR_SERVICE_RE = re.compile(r"\b(?:car|gaadi|gadi|gaari|gari|vehicle)\s+(?:ki\s+|ka\s+|ke\s+)?(?:servic\w*|sarvis\w*)\b"
                            r"|(?:कार|गाड़ी|गाडी)\s+(?:की\s+)?सर्विस", re.I)


def generic_service_choice(s: "Session", user_text: str, mt: str, booking_now: bool, persona: dict) -> dict | None:
    """2026-11-30 QA: "car service book karni hai" asked "kis cheez ki servicing?" and then looped on it for the
    whole call (car, area, time, name, number, "haan" were all answered with the same question) and never filed.
    A booking for "car / gaadi ki service" is the Regular Car Service at once; after "which service?" was asked for a
    plain "service book karo", the next answer that names no other service (a car, "haan", a time, a name) is too."""
    if sr_is_no(user_text) or NOT_INTERESTED_RE.search(mt) or CANCEL_RE.search(mt):
        return None
    direct = booking_now and CAR_SERVICE_RE.search(mt)
    later = False
    # only a yes / ok / the car answers "which service?" this way: a name, number or time said first keeps the
    # service open (it is still asked, the details are kept)
    said = sr_collect([{"role": "user", "text": mt}])
    if not direct and s.asked_which and (sr_is_yes(user_text) or ACK_RE.search(user_text)
                                         or ((said.get("car") or said.get("registration"))
                                             and not said.get("phone") and not phone_in(user_text))):
        users = [t.get("text", "") for t in s.transcript if t.get("role") == "user"][:-1][-4:]
        later = any(GENERIC_SERVICE_RE.search(with_roman(u)) for u in users)
    if not (direct or later):
        return None
    return named_service("regular service", persona)


OFFER_Q = ("Iske baare mein aur kuch jaanna hai, ya main aapki booking schedule kar doon?",
           "Would you like to know anything else, or shall I schedule your booking?")
OFFER_Q_INS = ("Claim ke baare mein aur kuch jaanna hai, ya main aapka insurance claim book kar doon?",
               "Would you like to know anything else about the claim, or shall I book your insurance claim?")
# 2026-11-28 QA: the same offer ended nearly every turn. Rotated, never the one of the previous turn; after two offers
# in a row the next answer ends without one (the customer knows they can book).
OFFER_VARIANTS = (OFFER_Q,
                  ("Booking karni ho toh bata dijiye, main abhi schedule kar deti hoon.",
                   "If you'd like, I can book it for you right away."),
                  ("Aur koi sawaal ho toh poochiye, warna main booking kar doon?",
                   "Any other questions, or shall I go ahead and book it?"))
OFFER_VARIANTS_INS = (OFFER_Q_INS,
                      ("Claim book karna ho toh bata dijiye, main abhi kar deti hoon.",
                       "If you'd like, I can book the insurance claim right away."),
                      ("Aur koi sawaal ho toh poochiye, warna main claim book kar doon?",
                       "Any other questions, or shall I go ahead and book the claim?"))
PRICE_AGAIN = ("Jaisa maine bataya, exact estimate team inspection ke baad hi deti hai.",
               "As I mentioned, the team gives the exact estimate after an inspection.")
INTEREST_LEAD = ("Zaroor ji, main booking schedule kar deti hoon. ", "Sure, I'll schedule it for you. ")
NO_MORE = ("Theek hai ji. Jab bhi booking karni ho, bas bata dijiye.", "Alright. Whenever you'd like to book, just tell me.")
PRICE_UNKNOWN = (" Price aapki car aur kaam par depend karta hai, isliye exact estimate team inspection ke baad deti hai.",
                 " The price depends on your car and the work, so the team gives the exact estimate after an inspection.")
INTEREST_RE = re.compile(r"\b(book\w*|schedule\w*|appointment|slot|kar\s*do|kardo|kar\s+dijiye|karwa\s*do|karwa\s+dijiye|"
                         r"karwa(?:na|ni)\s+(?:hai|h)|kara(?:na|ni)\s+(?:hai|h)|aage\s+badh\w*|proceed|go\s+ahead|"
                         r"let'?s\s+do|i\s+want|chahiye|interested)\b|बुक|करवा\s*दो|कर\s*दो", re.I)
PRICES_FILE = HERE.parent / "persona" / "acr_prices.json"
_PRICES: dict = {"t": 0.0, "data": {}}


def service_price(path: str, en: bool) -> str:
    """The owner's price line for a service page (persona/acr_prices.json, re-read when edited), or ""."""
    try:
        mt = PRICES_FILE.stat().st_mtime
        if mt != _PRICES["t"]:
            _PRICES["data"] = json.loads(PRICES_FILE.read_text(encoding="utf-8")).get("prices") or {}
            _PRICES["t"] = mt
    except (OSError, ValueError):
        return ""
    row = _PRICES["data"].get(path) or {}
    return (row.get("en") if en else row.get("hi")) or "" if isinstance(row, dict) else ""


def price_said(s: "Session | None") -> bool:
    """The "price depends on the car, estimate after inspection" disclaimer was already said in this call."""
    if s is None:
        return False
    # the ESTIMATE / price after inspection, not any "inspection ke baad" (2026-12-01 e2e QA: "exact time team inspection
    # ke baad batayegi" about the duration made the next "aur price?" answer "Jaisa maine bataya..." unsaid)
    return any(re.search(r"\b(?:estimate|price|kharcha|cost)\b[^.?!।]{0,60}\b(?:inspection|inspect)\b|"
                         r"\binspection\b[^.?!।]{0,40}\bestimate\b|"
                         r"(?:एस्टिमेट|प्राइस)[^.?!।]{0,60}इंस्पेक्शन",   # the same line in a Hindi-script call
                         t.get("text", ""), re.I) for t in s.transcript if t.get("role") == "assistant")


def price_line(spec: dict, en: bool, s: "Session | None" = None, asked: bool = False) -> str:
    p = service_price(spec.get("path", ""), en).strip()
    if p:
        return " " + p.rstrip(".") + "."
    if "insurance" in (spec.get("path") or ""):
        return ""                                  # a claim has no "price"; the questions get answered from the page
    if price_said(s):                              # once per conversation (2026-11-28 QA: 3 turns in a row)
        return (" " + PRICE_AGAIN[1 if en else 0]) if asked else ""
    return PRICE_UNKNOWN[1 if en else 0]


def _said(phrase: str, txt: str) -> bool:
    """`phrase` (a fixed Roman line) is in what she said, also when a Hindi-script call stored it in Devanagari
    (2026-12-01 speech QA: the same offer question ended three turns running in a Devanagari call)."""
    if not phrase or not txt:
        return False
    if phrase in txt:
        return True
    return bool(re.search(r"[ऀ-ॿ]", txt)) and to_devanagari_mixed(phrase) in txt


def _offered(txt: str) -> bool:
    return any(_said(v[0], txt) or v[1] in txt for v in OFFER_VARIANTS + OFFER_VARIANTS_INS)


def offer_question(spec: dict | None, en: bool, s: "Session | None" = None) -> str:
    ins = "insurance" in ((spec or {}).get("path") or "")
    variants = OFFER_VARIANTS_INS if ins else OFFER_VARIANTS
    L = 1 if en else 0
    if s is None:
        return variants[0][L]
    recent = last_bot(s, 2)
    if len(recent) >= 2 and _offered(recent[0]) and _offered(recent[1]):
        return ""
    prev = recent[0] if recent else ""
    for v in variants:
        if not _said(v[0], prev) and v[1] not in prev:
            return v[L]
    return variants[0][L]


def gentle_step(s: "Session", step: str | None, q: str, en: bool) -> str:
    """The step question, reworded when Neha asked exactly that last turn (the booking loop of 2026-11-28 QA)."""
    if not q or step not in STEP_Q_ALT:
        return q
    prev = (last_bot(s, 1) or [""])[0]
    alt = STEP_Q_ALT[step][1 if en else 0]
    if _said(q, prev) and not _said(alt, prev):
        return alt
    return q


def shows_interest(text: str, question: bool) -> bool:
    """After the explanation: the customer wants to go ahead ("haan kar do", "book kar do", "theek hai")."""
    t = text or ""
    if NOT_INTERESTED_RE.search(t) or CANCEL_RE.search(t):
        return False          # "nahi chahiye" / "not interested" started a booking (2026-11-25 QA, 4/4)
    if INTEREST_RE.search(t) and (not question or re.search(r"\bbook\w*|बुक", t, re.I)):
        return True
    return not question and sr_is_yes(t)


def car_confirm(slots: dict, en: bool) -> str:
    """Owner 2026-11-26: as soon as model + number are given, say them back once ("Ji, note kar liya: aapki Swift,
    number D L 3 C A B 1 2 3 4.") so a misheard number is caught now, not at the end. Letters/digits spaced for TTS."""
    car = ((slots or {}).get("car") or "").strip()
    reg = re.sub(r"[^A-Za-z0-9]", "", (slots or {}).get("registration") or "").upper()
    if not car and not reg:
        return ""
    spoken = " ".join(reg)
    if en:
        what = ", ".join(x for x in (f"your {car}" if car else "", f"number {spoken}" if reg else "") if x)
        return f"Got it: {what}. If anything is wrong, just tell me."
    what = ", ".join(x for x in (f"aapki {car}" if car else "", f"number {spoken}" if reg else "") if x)
    return f"Ji, note kar liya: {what}. Kuch galat ho toh bata dijiye."


CAR_REG_Q = ("Aapki {car} ka registration number bata dijiye?", "What's the registration number of your {car}?")
CAR_DONE_Q = ("Aapki {car} ki details mil gayi hain. Main booking form khol doon?", "I have your {car} details. Shall I open the booking form?")


def car_question(slots: dict | None, en: bool) -> str:
    """Step 2's question, minus what the customer already said ("meri creta ke brake...": only the registration)."""
    car = ((slots or {}).get("car") or "").strip()
    if car and (slots or {}).get("registration"):
        return CAR_DONE_Q[1 if en else 0].format(car=car)
    if car:
        return CAR_REG_Q[1 if en else 0].format(car=car)
    return STEP_Q["car"][1 if en else 0]


def step_question(step: str | None, en: bool, slots: dict | None = None) -> str:
    if step == "car":
        return car_question(slots, en)
    if step == "offer":
        return OFFER_Q[1 if en else 0]
    return STEP_Q[step][1 if en else 0] if step in STEP_Q else ""


def safety_answer(text: str, s: "Session", en: bool) -> str:
    """The fixed answer to "is it dangerous / can I drive it?": brakes (said now, earlier, or the chosen service) get
    "don't drive it, get a brake inspection"; anything else the general safety line."""
    L = 1 if en else 0
    told = " ".join([text] + [t.get("text", "") for t in s.transcript if t.get("role") == "user"][-4:])
    brake = bool(re.search(r"\bbrake\w*|ब्रेक", told, re.I) or "brake" in ((s.chosen or {}).get("path", "") or "").lower())
    return (SAFETY_BRAKE if brake else SAFETY_GENERIC)[L]


# 2026-11-28 QA, question understanding (persona/understanding.py): several questions in one message, follow-ups that
# lean on the last turn, symptoms without a part name, long stories, cash / no-GST bargaining, hypotheticals. Read
# deterministically, because the model is often slow or out of quota.
TIME_DEPENDS = ("{title} mein kitna time lagega, yeh gaadi aur kaam par depend karta hai; team gaadi dekh kar exact time bata "
                "degi, aur booking ke time advisor confirm kar dega.",
                "How long {title} takes depends on the car and the work; the team will tell you the exact time once they "
                "see the car, and the advisor confirms it at booking.")
DURATION_RE = re.compile(r"\b(\d+\s*(?:se\s*\d+\s*)?(?:minute|min|mins|ghant\w*|hour\w*|hrs?|din|days?|hafte?|weeks?)|"
                         r"minute|ghant\w*|hours?|same\s+day|usi\s+din|ek\s+din|half\s+day|aadha\s+din|der|jaldi)\b", re.I)
SAME_CAR_LINE = ("Ji, {car} ke liye bhi {title} ho jayegi.", "Sure, we can do {title} for your {car} too.")
SAME_CAR_OFFER = ("{car} ki booking bhi kar doon?", "Shall I book the {car} as well?")
FACTS_NEXT = ("Aur kuch jaanna hai, ya gaadi mein koi kaam karwana hai?", "Anything else, or does the car need any work?")


def _head_then(tokens, fix, need: int = 60):
    """Collect the first `need` characters of a token stream, apply fix() to them once, then pass the rest through."""
    it = iter(tokens)
    head = ""
    for tok in it:
        head += tok
        if len(head) >= need or re.search(r"[.!?]\s", head):
            break
    if head:
        yield fix(head)
    yield from it


_BARE_GREET = re.compile(r"^\s*(?:namaste|namaskar|hello|hi|hey)\s*[!,.]\s*$", re.I)
REGREET_ONLY = ("Haan ji, bataiye, gaadi mein kya help chahiye?", "Yes, tell me, how can I help with your car?")
_GREET_WORDS = frozenset(("namaste", "namaskar", "hello", "hi", "hey"))
_FIRST_WORD = re.compile(r"\s*(\w+)\W")     # the reply's first complete word


def no_regreet(tokens):
    """Mid-call, a reply that opens with "Namaste! Main Neha, Auto Car Repair se." (the offline brain's greeting)
    loses that sentence; the rest stays.

    2026-12-01 speech QA: the model's "Hello! Main Neha hoon, Auto Car Repair se." slipped through: the head was cut
    at "Hello! ", before the self-introduction arrived. A bare greeting word no longer ends the head; a reply that
    was nothing but the re-introduction becomes a short "bataiye" instead of silence."""
    it = iter(tokens)
    head, ended = "", True
    for tok in it:
        head += tok
        if len(head) >= 80:
            ended = False
            break
        m = re.search(r"[.!?]\s", head)
        if m and not _BARE_GREET.match(head[:m.end()]):
            ended = False
            break
        # LATENCY 2026-12-05: a re-greeting can only start with a greeting word (und.GREET_RE); once the first word is
        # complete and is not one, nothing needs holding (the first clause can be spoken while the model writes on)
        w = _FIRST_WORD.match(head) if FIRST_CHUNK_EARLY else None
        if w and w.group(1).lower() not in _GREET_WORDS:
            ended = False
            break
    if not head:
        return
    out = und.drop_greeting(head)
    if ended and out != head and not re.search(r"\w", out):
        en = bool(re.search(r"\b(?:i'?m|i\s+am|this\s+is)\b", head, re.I))
        out = REGREET_ONLY[1 if en else 0]
    yield out
    yield from it


def soften_start(tokens):
    """After fixed facts, the flow's "Ji zaroor, screen par..." reads as "Screen par..." (no second greeting word)."""
    def fix(h: str) -> str:
        h2 = re.sub(r"^\s*(?:Ji\s+zaroor|Sure|Ji|Haan\s+ji)[,.!]?\s+", "", h, count=1, flags=re.I)
        h2 = h2.lstrip()
        # the leading space matters: the loop's buffer re-joins sentences without the prefix's trailing space, and
        # "hain.Screen par ..." became one over-long sentence that the word cap cut off
        return " " + (h2[:1].upper() + h2[1:]) if h2 else h
    return _head_then(tokens, fix, need=20)


def _duration_answer(q: str, en: bool) -> str:
    """The saved call-centre answer to "<service> kitna time lagta hai?", only when it really states a duration."""
    fp = fastpath.get() if FAST_ON else None
    m = fp.match(q) if fp else None
    if not m or (en and not m.row.answer_en):
        return ""
    a = m.text("english" if en else "hinglish").strip()
    if not DURATION_RE.search(a) or re.search(r"rupe|rupa|₹|\brs\.?\s?\d|hazaar|thousand", a, re.I):
        return ""
    return a


# 2026-11-28 QA round 2, answer priority: safety guardrails (injury / fire / unsafe breakdown / injection) > a confident
# saved answer (fast path, or the kb row the retrieval found) > page explanation / booking flow / intent rules > model.
# A booking flow may add its short offer after the row's answer, never replace it.
try:   # persona/guardrails.py owns the list (fuel_leak, brake_unsafe added 2026-11-28)
    from persona.guardrails import SAFETY_KINDS as SAFETY_GUARDS  # noqa: E402
except ImportError:  # noqa: BLE001
    SAFETY_GUARDS = frozenset(("emergency_injury", "fire_smoke", "breakdown_unsafe", "injection", "fuel_leak", "brake_unsafe"))
MONEY_RE = re.compile(r"rupe|rupa|₹|\brs\.?\s?\d|\binr\b|thousand|hazaar|\b\d+\s*k\b", re.I)
DRIVE_WARN_RE = re.compile(r"mat\s+chala\w*|don'?t\s+(?:keep\s+)?driv\w*|do\s+not\s+driv\w*|safe\w*|rok\s+(?:kar|dijiye)|"
                           r"pull\s+over|stop\s+(?:the\s+car|driving)", re.I)


# ------------------------------------------------------------------ 2026-11-28 QA round 3: booking slots in any order
# A name / number / time / walk-in-or-pickup said while a booking is being collected is captured from THIS turn before
# the fast path, the intents, the page matcher and the non-safety guardrails see it ("nau aath saat chhe ..." opened
# Suspension Work, "my number is 98111 22334" got "the team will confirm that detail", "naam Sunita" was lost).
BYE_TAIL_RE = re.compile(r"\b(?:bye|bye\s*bye|good\s*bye|goodbye|alvida|tata)\W*$", re.I)   # "acha ruko, baad mein, bye"
_NUM_WORD_RE = re.compile(r"\b(?:%s|double|triple)\b" % "|".join(re.escape(w) for w in sorted(SR_DIGIT_WORDS, key=len, reverse=True)
                                                                  if w.isascii()), re.I)


def _mostly_devanagari(text: str) -> bool:
    deva = len(re.findall(r"[ऀ-ॿ]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return deva > 0 and deva >= 2 * latin


PAGE_ASK_RE = re.compile(r"\b(page|dikhao|dikhaiye|kholo|kholiye|show\s+me|open)\b", re.I)   # an explicit "show me the page"


def fast_row_page(fast, persona: dict) -> dict | None:
    """The website page a saved answer comes from, when it is one of the persona's pages."""
    url = str(getattr(getattr(fast, "row", None), "url", "") or "")
    if not url.startswith("http"):
        return None
    path = "/" + url.split("://", 1)[-1].split("/", 1)[-1].split("#")[0].split("?")[0].strip("/")
    return next((p for p in (persona.get("pages") or {}).get("list") or [] if p.get("path", "").rstrip("/") == path.rstrip("/")), None)


def to_devanagari_mixed(text: str) -> str:
    """hindi_script.to_devanagari for a sentence that may already hold Devanagari ("Shukriya राहुल ji"): each Roman
    stretch is converted on its own (to_devanagari leaves any text with Devanagari in it untouched)."""
    if not text:
        return text
    out = re.sub(r"[^ऀ-ॿ]+", lambda m: hindi_script.to_devanagari(m.group(0))
                 if re.search(r"[A-Za-z]", m.group(0)) else m.group(0), text)
    # "सुबह 9:30 am to 7:30 pm तक": the converted time brings its own सुबह / शाम / तक (2026-12-09 QA)
    return re.sub(r"(सुबह|दोपहर|शाम|रात|तक)(\s+)\1(?![ऀ-ॿ])", r"\1", out)


_PLACEHOLDER_RE = re.compile(r"\{\s*(phone|number|mobile|name|model|car)\s*\}|<\s*(phone|number|name)\s*>|\[\s*(phone|number|name)\s*\]", re.I)


def fill_placeholders(text: str, s: "Session") -> str:
    """The model sometimes copies a template slot ("नंबर {phone}") from the prompt (owner 2026-12-04): put in what
    the conversation knows, or drop the slot."""
    if not text or not _PLACEHOLDER_RE.search(text):
        return text
    st = getattr(s, "tg", None) or {}
    sl = dict(((getattr(s, "service_request", None) or {}).get("slots")) or {})
    sl.update({k: v for k, v in (getattr(s, "bk", None) or {}).items() if v})
    known = {"phone": st.get("phone") or sl.get("phone"), "name": st.get("name") or sl.get("name"),
             "model": st.get("model") and toyota.short_name(st["model"]) or sl.get("car")}
    known["number"] = known["mobile"] = known["phone"]
    known["car"] = known["model"]

    def sub(m):
        key = (m.group(1) or m.group(2) or m.group(3) or "").lower()
        v = known.get(key)
        if v and key in ("phone", "number", "mobile"):
            return toyota.spoken_phone(v)
        return str(v) if v else ""
    out = _PLACEHOLDER_RE.sub(sub, text)
    out = re.sub(r"(?:नंबर|number|naam|नाम)\s*([.,?।])", r"\1", out)   # "नंबर ." when nothing was known
    return re.sub(r"\s{2,}", " ", out).replace(" ,", ",").replace(" .", ".").replace(",.", ".")


def booking_collecting(s: "Session") -> bool:
    """A booking is under way and details are still being collected (not filed yet)."""
    if s.service_request:
        return False
    return bool(s.sr_pending or s.form_sent or s.asked_which or s.bk_wanted or (s.chosen and s.interested))


def booking_slot_turn(s: "Session", user_text: str, persona: dict) -> dict:
    """The details this turn gives when it is a plain booking answer (no question, no new service, no cancel / bye /
    hold), else {}."""
    if not booking_collecting(s):
        return {}
    mt = with_roman(user_text)
    known = {**sr_collect(s.transcript[:-1]), **(s.bk or {})}
    ts = sr_turn_slots(mt, (last_bot(s, 1) or [""])[0], known.get("name", ""))
    if not ts or is_question(mt) or CANCEL_RE.search(mt) or is_bye(user_text) or BYE_TAIL_RE.search(mt):
        return {}
    if (is_hold(user_text) or LATER_RE.search(mt)) and not (ts.get("phone") or ts.get("name")):
        return {}
    rest = _NUM_WORD_RE.sub(" ", mt) if ts.get("phone") else mt
    if named_services(rest, persona) or named_service(rest, persona):
        return {}            # "pickup chahiye AC service ke liye": the service flow takes it (the slots are still read)
    return ts


def slot_ack(new: dict, old: dict, en: bool) -> str:
    """One sentence that says back what this turn gave: "Shukriya Sunita ji, number 9 8 7 ... note kar liya."."""
    items = []
    name = new.get("name")
    fixed = lambda k: bool(old.get(k) and new.get(k) and old[k] != new[k])   # noqa: E731
    if name and fixed("name"):
        items.append(f"name corrected to {name}" if en else f"naam {name} theek kar diya")
    if new.get("phone"):
        d = " ".join(new["phone"])
        items.append((f"number {d} " + ("corrected" if fixed("phone") else "noted")) if en else
                     (f"number {d} " + ("theek kar diya" if fixed("phone") else "note kar liya")))
    if new.get("when"):
        new = {**new, "when": re.sub(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
                                     lambda m: m.group(1).title(), new["when"])}
        items.append(f"{new['when']} noted, the team will call to confirm the time" if en else
                     f"{new['when']} note kar liya, team call karke time confirm karegi")
    if new.get("pickup") == "yes":
        items.append("pickup noted" if en else "pickup bhi note kar liya")
    elif new.get("pickup") == "no":
        items.append("noted that you'll bring the car in" if en else "aap khud workshop aayenge, note kar liya")
    if en:
        lead = f"Thanks, {name}" if name and not fixed("name") else "Sure"
        return lead + (", " + ", and ".join(items) if items else "") + "."
    lead = f"Shukriya {name} ji" if name and not fixed("name") else "Ji"
    return lead + (", " + ", aur ".join(items) if items else "") + "."


# ------------------------------------------------------------------ 2026-11-28 QA round 3: spoken length
# 14% of turns had more than 4 sentences (up to 7). A reply is at most 3 sentences: the answer first, then one offer /
# step question. The "screen par ... page khul gaya hai" line goes first when the answer is long already.
MAX_SENTENCES = int(os.getenv("HUMAN_BOT_MAX_SENTENCES", "3"))
# 2026-12-02 calls eval (D:\acr_work\calls_agent): whole turns that said nothing: "Bilkul." (address bhej do), "Offer."
# (diwali offer hai kya), "Nahi ji, scooty?", "Acha", "Haan ji, samajh gayi." after the page line, an echo of the
# customer's own words. A reply whose words are all acknowledgements or the customer's own words is content-free.
_ACKISH = set("haan ha han haa ji jee bilkul samajh gayi gaya gai theek thik hai hain acha achha accha ok okay zaroor "
              "sure yes no nahi nahin na hmm hm right alright great toh to ki ka ke aur ya bhi sir madam mam oh "
              "achchha ekdum".split())
_PAGE_SENT_RE = re.compile(r"page\s+khul\s+gaya|page\s+is\s+open|पेज\s+खुल|page\s+खुल", re.I)


def content_free(reply: str, user_text: str) -> bool:
    """True when `reply` (spoken text, page-opening sentences aside) carries no information beyond acks and the
    customer's own words. Long replies are never content-free."""
    sents = [x for x in re.split(r"(?<=[.?!।])\s+", (reply or "").strip()) if x and not _PAGE_SENT_RE.search(x)]
    words = re.findall(r"[a-z0-9]+", with_roman(" ".join(sents)).lower())
    if len(words) > 10:
        return False
    user = set(re.findall(r"[a-z0-9]+", with_roman(user_text or "").lower()))
    rest = [w for w in words if w not in _ACKISH and w not in user]
    # ("Haan ji, card se payment ho jaati hai." restates the question as an answer: not content-free)
    return not rest or (len(rest) == 1 and len(words) <= 4)


def asks_something(user_text: str) -> bool:
    """A turn that needs an answer (not "ok" / "haan" / a name): a question or 3+ words."""
    t = with_roman(user_text or "")
    return bool(is_question(t)) or len(re.findall(r"[A-Za-z0-9]+", t)) >= 3


# a saved answer that ends by asking for the number / day / photos ("...mobile number bata dijiye, team update kar
# degi") gets no "Gaadi mein kis cheez ki servicing karwani hai?" after it (calls eval: cancel / reschedule)
ASKS_FOR_RE = re.compile(r"\b(bata\s+dijiye|bhej\s+dijiye|share\s+kar\s+dijiye|please\s+share|send\s+us)\b", re.I)
BOOK_WORD_RE = re.compile(r"\b(book\w*|appointment|slot)\b", re.I)   # an explicit booking request (calls eval)
FILLER_RESCUE = ("Iski poori jaankari hamare advisor de denge. Aapka mobile number bata dijiye, woh aapko call kar lenge.",
                 "Our advisor will give you the full details. Please share your mobile number and they'll call you.")
# 2026-12-02 calls eval: "lajpat nagar ke paas kaunsa centre hai" got the Uttam Nagar row (Moti Nagar). The nearest of
# the 4 workshops by area (advisors' own mapping in the call transcripts / customer Q&A sheet).
NEAR_AREA = (
    (r"lajpat|defen[cs]e\s+colony|greater\s+kailash|\bgk\b|saket|nehru\s+place|kalkaji|govindpuri|okhla|jasola|sarita\s+vihar|"
     r"jamia|badarpur|faridabad|malviya\s+nagar|hauz\s+khas|green\s+park|south\s+ex\w*|east\s+of\s+kailash|lodhi|"
     r"mayur\s+vihar|ashram|nizamuddin|sangam\s+vihar|chhatarpur", "Okhla Phase 2", "Okhla Phase 2"),
    (r"uttam\s+nagar|janakpuri|janak\s+puri|dwarka|rajouri|punjabi\s+bagh|tilak\s+nagar|moti\s+nagar|kirti\s+nagar|"
     r"paschim\s+vihar|vikaspuri|vikas\s+puri|patel\s+nagar|karol\s+bagh|rohini|pitampura|west\s+delhi|naraina|"
     r"subhash\s+nagar|tagore\s+garden|najafgarh|palam(?!\s+vihar)|shadipur|ramesh\s+nagar", "Moti Nagar Rama Road",
     "Moti Nagar"),
    (r"noida|ghaziabad|indirapuram|vaishali|vasundhara|laxmi\s+nagar|preet\s+vihar|greater\s+noida|crossing|"
     r"anand\s+vihar|kaushambi|east\s+delhi", "Noida Sector 63", "Noida Sector 63"),
    (r"gurgaon|gurugram|sohna|manesar|palam\s+vihar|dlf|cyber\s+city|golf\s+course",
     "Gurugram Sector 72A", "Gurugram Sector 72A"),
)
NEAR_Q_RE = re.compile(r"\b(paas|pas|near\w*|nazdeek|najdeek|kareeb|qareeb|closest|branch|centre|center|workshop|"
                       r"kahan|kaha|where)\b|पास|नज़दीक|नजदीक", re.I)
NEAR_LINE = ("{area} ke sabse paas hamara {branch} workshop hai. Pickup-drop bhi ho jaata hai. Gaadi mein kis cheez ki "
             "servicing karwani hai?",
             "The nearest workshop to {area} is our {branch} centre, and pickup and drop is available too. What does "
             "the car need?")


def nearest_branch(text: str) -> tuple[str, str] | None:
    """(area as said, branch) when the customer names an area and asks for the nearest centre."""
    if not NEAR_Q_RE.search(text or ""):
        return None
    for rx, branch, _en in NEAR_AREA:
        m = re.search(r"\b(?:" + rx + r")(?:\s+(?:nagar|vihar|puri|bagh|garden|colony|place|enclave|extension))?", text or "", re.I)
        if m:
            area = m.group(0).strip()
            return (area.upper() if len(area) <= 3 else area.title()), branch
    return None

_SENT_END = re.compile(r"(?<=[.!?।])\s+(?=\S)")
PAGE_OPEN_RE = re.compile(r"^(?P<lead>(?:Ji(?: zaroor)?|Sure|Ji, samajh gayi|I see)[,.]?\s+)?(?:screen par (?P<t1>.+?) ka page khul gaya hai"
                          r"(?:, aap dekh sakte hain)?|the (?P<t2>.+?) page is open on your screen)\.$", re.I)


# sentences that say nothing new; dropped first when a reply is too long
FILLER_SENT_RE = re.compile(r"^(?:Kuch galat ho toh bata dijiye|If anything is wrong, just tell me|Aap dekh sakte hain|"
                            r"Jaisa maine bataya, exact estimate team inspection ke baad hi deti hai|"
                            r"As I mentioned, the team gives the exact estimate after an inspection)\.$", re.I)


def _sentences(text: str) -> list[str]:
    return [p.strip() for p in _SENT_END.split((text or "").strip()) if p.strip()]


def _norm_sent(x: str) -> str:
    return " ".join(re.findall(r"\w+", (x or "").lower()))


REPEAT_LEAD = ("Jaisa maine abhi bataya, ", "As I just mentioned, ")


def vary_repeat(text: str, said: list[str], en: bool) -> str:
    """A fixed answer that repeats, word for word, an explanation she already gave in this call (2026-12-01 e2e QA:
    the same saved answer / service explanation was read out again when the question came back). A long statement
    already said is dropped; when nothing new is left, its first sentence is said once more as "Jaisa maine abhi
    bataya, ...". Questions (the offer / the booking step) and short lines are kept as they are."""
    sents = _sentences(text)
    if not sents or not said:
        return text
    before = set()
    for t in said:
        before.update(_norm_sent(x) for x in _sentences(t))
    rep = [len(x.split()) >= 7 and not x.rstrip().endswith("?") and not re.search(r"\d", x) and _norm_sent(x) in before
           for x in sents]
    if not any(rep):
        return text
    keep = [x for x, r in zip(sents, rep) if not r]
    if any(not x.rstrip().endswith("?") for x in keep):
        return " ".join(keep)
    first = next(x for x, r in zip(sents, rep) if r)
    w0 = (first.split() or [""])[0].strip(",").lower()
    if w0 in ("jaisa", "as"):                 # already a repeat lead: never "Jaisa maine abhi bataya, jaisa maine ..."
        return text
    if w0 in ("ji", "hum", "hamare", "hamara", "hamari", "aap", "aapki", "aapka", "yeh", "ye", "iske", "isme", "ismein", "price",
              "payment", "pickup", "the", "we", "our", "it", "this", "you", "your", "full", "har", "sabhi"):
        first = first[:1].lower() + first[1:]
    return " ".join([REPEAT_LEAD[1 if en else 0] + first] + keep)


def trim_sentences(text: str, n: int = MAX_SENTENCES, multi: bool = False) -> str:
    """A whole reply cut to n sentences: the page-open sentence goes first (its "Ji zaroor" opener and the page title
    are kept on the next sentence), then the middle; the closing question is kept."""
    sents = _sentences(text)
    if len(sents) <= n:
        return (text or "").strip()
    while len(sents) > n:
        drop = next((i for i, x in enumerate(sents[:-1]) if FILLER_SENT_RE.match(x)), None)
        if drop is None:
            break
        del sents[drop]
    if len(sents) > n and multi:
        # several questions answered: every answer and the page that opened stay, the closing offer goes
        if _offered(sents[-1]) or sents[-1] in {v[1] for v in OFFER_VARIANTS} or sents[-1].endswith("?"):
            sents = sents[:-1]
    for i, x in enumerate(sents[:-1] if len(sents) > n else []):
        m = PAGE_OPEN_RE.match(x)
        if not m:
            continue
        nxt, title = sents[i + 1], m.group("t1") or m.group("t2") or ""
        lead = (m.group("lead") or "").strip().rstrip(",.")
        if re.match(r"Ismein hum\b", nxt):
            nxt = re.sub(r"^Ismein hum", f"{title} mein hum", nxt)
        elif re.match(r"We do\b", nxt):
            nxt = re.sub(r"^We do", f"For {title}, we do", nxt)
        if lead:
            nxt = lead + ", " + (nxt if (title and nxt.startswith(title)) else nxt[:1].lower() + nxt[1:])
        sents[i:i + 2] = [nxt]
        break
    if len(sents) > n:
        sents = sents[:n - 1] + [sents[-1]]      # the closing question / step stays
    return " ".join(sents)


def cap_stream(tokens, n: int = MAX_SENTENCES):
    """The streamed reply (model answer + step question) at most n sentences: the first n-1 pass through at once (the
    first clip is not delayed), the rest is held; at the end the closing question is said, else the next sentence."""
    acc, upto, holding = "", 0, False
    for tok in tokens:
        acc += tok
        if holding:
            continue
        ends = [m.end() for m in _SENT_END.finditer(acc)]
        if len(ends) >= n - 1:
            cut = ends[n - 2]
            if cut > upto:
                yield acc[upto:cut]
            upto, holding = max(upto, cut), True
        elif len(acc) > upto:
            yield acc[upto:]            # mid-sentence words go on at once (the first-clause flush needs them)
            upto = len(acc)
    rest = _sentences(acc[upto:]) if holding else []
    if rest:
        yield rest[-1]                           # the closing question / step question


def fast_usable(fast, user_text: str, language: str) -> bool:
    """The saved answer fits this question: no price from another service's call, a price question gets a price, a
    "how long" question a duration (the checks the fast branch of /chat always made)."""
    if not fast:
        return False
    answer = fast.text(language).strip()
    mt = with_roman(user_text)
    if MONEY_RE.search(answer):
        return False
    # 2026-11-30 QA: "estimate" / "depend" alone let a duration row ("...estimate ke saath exact timeline") answer
    # "service kitne ki hai?" and a PPF warranty row ("...brand par depend karta hai") answer "PPF kitne ki hai?"
    if (PRICE_RE.search(mt) and not re.search(r"₹|rupa|rupee|\brs\b", answer, re.I)   # (digits alone: "2 se 3 ghante")
            and not re.search(r"\b(price|prices|pricing|kharch\w*|cost\w*|charges?|charged|rate|rates|fees?|free|"
                              r"complimentary|muft)\b", answer, re.I)
            and not re.search(r"\bestimate\b[^.]{0,80}\b(inspection|depend\w*)\b|\b(inspection|depend\w*)\b[^.]{0,80}\bestimate\b",
                              answer, re.I)):
        return False
    if und.attribute(mt) == "time" and not DURATION_RE.search(answer):
        return False
    return True


KB_ROW_MIN = float(os.getenv("HUMAN_BOT_KB_ROW_MIN", "0.50"))       # cosine of the turn to the row's own questions
KB_ROW_MARGIN = float(os.getenv("HUMAN_BOT_KB_ROW_MARGIN", "0.15"))  # ahead of the next retrieved row
_KB_ROW_IDX: dict = {"fp": None, "by_url": {}}


def _row_cosine(fp, toks: list[str], ri: int) -> float:
    """The fast path's own score of `toks` against row `ri`'s stored questions (no margin rule)."""
    q = fp._vec(toks)
    if not q:
        return 0.0
    known = math.sqrt(sum(fp.idf.get(t, 0.0) ** 2 for t in toks if fp.idf.get(t, 0.0) > 0))
    unk = math.sqrt(sum(1 for t in toks if fp.idf.get(t, 0.0) <= 0)) * fp.unknown_idf
    scale = known / math.sqrt(known * known + unk * unk) if known else 0.0
    return max((sum(w * v.get(t, 0.0) for t, w in q.items()) * scale for r2, v in fp.vecs if r2 == ri), default=0.0)


_ROW_MAKE_RE = re.compile(r"\b(bmw|mercedes|benz|audi|volvo|jaguar|lexus|porsche|land\s*rover|mini\s+cooper|luxury|premium)\b", re.I)
KB_ROW_OFF_TOPIC_MIN = 0.8     # a row about a service the turn does not name: only when it is this close


def kb_row_off_topic(row, text: str, persona: dict | None, top: float) -> bool:
    """The row is about another service / car than the turn (2026-12-01 e2e QA): "insurance mein cover hoga?" after a
    bumper dent got the CLUTCH insurance row, "original parts lagaoge?" the Mercedes/BMW parts row, "parts genuine
    hote hain?" once the bumper parts row. A row that names a service the turn does not is used only when the turn
    names no service at all and the row is very close; a car make / model in the row must be in the turn."""
    # what EVERY stored phrasing of the row names (a row whose questions include a generic one, "periodic service mein
    # kya kya check hota hai" next to "Swift ki service...", is not tied to the Swift)
    qs = [with_roman(q) for q in row.questions[:4]] or [""]
    mt = with_roman(text)
    if all(_ROW_MAKE_RE.search(q) for q in qs) and not _ROW_MAKE_RE.search(mt):   # a luxury-car row, none asked
        return True
    ttoks = set(fastpath.normalise(mt))
    if all("carmodel" in fastpath.normalise(q) for q in qs) and "carmodel" not in ttoks:
        return True
    if not persona:
        return False
    row_sv = {p["path"] for q in qs for p in named_services(q, persona)}   # (a service: any phrasing names it)
    turn_sv = {p["path"] for p in named_services(mt, persona)}
    extra = row_sv - turn_sv
    if not extra:
        return False
    return bool(turn_sv) or top < KB_ROW_OFF_TOPIC_MIN


def kb_row_match(text: str, hits: list[dict], en: bool, persona: dict | None = None):
    """The curated kb row the retrieval found for this turn, as a fast-path Match (kind "kb"), when the turn is
    clearly about that row ("brake lagane pe cheekhne ki awaaz", "clutch plate kitne km chalti hai": the retrieval's
    top passage, but under the fast path's strict margin). None otherwise. Retrieval scores sit at 0.85-0.91 for right
    and wrong rows alike, so the row is judged by the fast path's cosine to its stored questions (2026-11-28 QA r2)."""
    fp = fastpath.get() if FAST_ON else None
    if not fp or not hits or not text or fastpath.guard(text) or fastpath.is_follow_up(text):
        return None
    if _KB_ROW_IDX["fp"] is not fp:
        _KB_ROW_IDX["by_url"] = {r.url: i for i, r in enumerate(fp.rows)}
        _KB_ROW_IDX["fp"] = fp
    by_url = _KB_ROW_IDX["by_url"]
    toks = fastpath.normalise(fastpath.to_roman(text) or text if re.search(r"[ऀ-ॿ]", text) else text)
    if len(toks) < 2:
        return None
    scored = sorted(((_row_cosine(fp, toks, by_url[h.get("url")]), by_url[h.get("url")])
                     for h in hits[:5] if h.get("url") in by_url), reverse=True)
    if not scored:
        return None
    top, ri = scored[0]
    second = next((c for c, r2 in scored[1:] if r2 != ri and not fp.same_answer(r2, ri)), 0.0)
    if top < KB_ROW_MIN or top - second < KB_ROW_MARGIN:
        return None
    row = fp.rows[ri]
    if en and not row.answer_en:
        return None
    if kb_row_off_topic(row, text, persona if persona is not None else PERSONA, top):
        return None
    return fastpath.Match(row, top, top - second, "kb", 0.0)


_TRANSLATION_RE = re.compile(r"\s*\b(?:English|Hinglish|Hindi|Translation)\s*:\s*")


# Owner rule (2026-12-09 QA): never "note kar liya / book ho gaya / team ko bata diya" without the data. The model said
# "Aapka number note kar liya hai" and "मैं note कर रही हूँ, team आपको कॉल करेगी" with no number anywhere in the call.
FALSE_NOTED_RE = re.compile(
    r"\bnote\s+(?:kar|kr)\s*(?:liya|li|liye|lee|le\s+li|rahi|raha|leti|lungi|diya|di|ti|ungi|wa\w*)\b|\bnote\s+karwa\w*"
    r"|(?:note|नोट)\s*(?:कर|kar|करवा)\s*(?:लिया|ली|रही|लेती|ली\s*है|ती|ूंगी|ूँगी|li|liya|rahi|leti)"
    r"|\binform\s+kar\s*(?:diya|di|deti|dungi)\b|इन्फॉर्म\s*कर|inform\s+कर"
    r"|\b(?:technician|manager)\s+(?:khud\s+|dubara\s+|aapko\s+)*(?:check\s+karega|call\s+karenge|call\s+karega)"
    r"|\b(?:book|booked)\s+(?:ho\s+gay\w*|kar\s+di\w*|ho\s+chuk\w*)|बुक\s*(?:हो\s*गय|कर\s*दी|कर\s*दिया)"
    r"|\brequest\s+(?:bhej|send)\s*(?:di|diya|kar\s+di)\b|\bI(?:'ve|\s+have)\s+(?:noted|booked|scheduled|passed\s+(?:it|this|your))"
    r"|\b(?:your|the)\s+(?:number|details)\s+(?:is|are|has\s+been|have\s+been)\s+noted"
    r"|(?:team|टीम)\s*(?:ko|को)\s*(?:bata|बता)\s*(?:di|diya|deti|dungi|doongi|दिया|दी|देती|दूंगी|दूँगी)", re.I)
_CLAIM_WORD_RE = re.compile(r"note|नोट|book|बुक|bata|बता|request|schedul|passed|number|नंबर|team|टीम|detail", re.I)
NEED_NUMBER_LINE = ("Abhi mere paas aapka number nahi hai; apna 10 digit mobile number bata dijiye, team usi par call karegi.",
                    "I don't have your number yet; please share your 10-digit mobile number and the team will call you on it.")


def session_has_phone(s, user_text: str = "") -> bool:
    """A mobile number this call already gave (Toyota flow state, the booking slots, or this very turn)."""
    tg = getattr(s, "tg", None) or {}
    if tg.get("phone") or (getattr(s, "bk", None) or {}).get("phone"):
        return True
    return bool(re.search(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", user_text or ""))


def no_false_noted(tokens, en: bool):
    """The model's sentences, with a claim of having noted / booked / passed on something replaced (once) by the ask
    for the number: said only when no number is known (session_has_phone)."""
    # The text streams through as it comes (FIRST_CHUNK_EARLY needs the first clause early); only once the current
    # sentence holds a word a claim is made of ("number", "note", "team", "book") is the rest of it held to its end.
    buf, done, replaced = "", 0, False      # buf: the current sentence; done: how much of it was already passed on

    def fix(sent: str, done_n: int) -> str:
        nonlocal replaced
        if not FALSE_NOTED_RE.search(sent):
            return sent[done_n:]
        if replaced:
            return ""
        replaced = True
        if done_n:
            # part of this sentence already went out ("Aapka mobile" ...): close it before the claim, so it never
            # reads "Aapka mobileAbhi mere paas ..." (2026-12-09 eval ser-279, i03)
            m = FALSE_NOTED_RE.search(sent)
            head = sent[done_n:m.start()]
            cut = max(head.rfind(","), head.rfind(";"))
            if cut >= 0 and len(head[cut + 1:].split()) <= 4:
                head = head[:cut]                # "..., main" / "..., मैं": the claim's own clause goes
            head = head.rstrip(" ,;:-—")
            asked = (re.search(r"number|नंबर|नम्बर", sent[:m.start()], re.I)
                     and re.search(r"\b(de|bata|share|dijiye|do)\b|दे|बता", sent[:m.start()], re.I))
            return (head + ". " if head.strip() else ". ") + ("" if asked else NEED_NUMBER_LINE[1 if en else 0] + " ")
        return NEED_NUMBER_LINE[1 if en else 0] + " "

    for tok in tokens:
        if not isinstance(tok, str):
            if buf[done:]:
                yield fix(buf, done)
            buf, done = "", 0
            yield tok
            continue
        buf += tok
        while True:
            m = re.search(r"[.?!।](\s+|$)", buf)
            if not m or (m.end() == len(buf) and not m.group(1)):
                break
            out = fix(buf[:m.end()], done)
            buf, done = buf[m.end():], 0
            if out:
                yield out
        if buf[done:] and not _CLAIM_WORD_RE.search(buf):
            yield buf[done:]
            done = len(buf)
    if buf[done:]:
        out = fix(buf, done)
        if out:
            yield out


def drop_translation(tokens):
    """A call note's "English: ..." (or "Hinglish: ...") translation line is never read aloud (2026-11-28 QA r2:
    "...hydraulics check hote hain. English: Clutch assembly, ..." was spoken): from the label to the end of that
    sentence goes. Only a last word that could be the start of a label is held back (text is never split at an
    arbitrary space: the sentence loop drops a chunk's trailing space and "liye book" became "liyebook")."""
    buf, skipping = "", False
    for tok in tokens:
        buf += tok
        while True:
            if skipping:
                m = re.search(r"[.?!।](?:\s|$)", buf)
                if not m:
                    break
                rest = buf[m.end():].lstrip()
                buf, skipping = (" " + rest) if rest else "", False
                continue
            m = _TRANSLATION_RE.search(buf)
            if m:
                if buf[:m.start()].strip():
                    yield buf[:m.start()]
                buf, skipping = buf[m.end():], True
                continue
            w = re.search(r"\s*(\S*)$", buf)
            word = w.group(1).lower() if w else ""
            if word and any(lbl.startswith(word) for lbl in ("english:", "hinglish:", "hindi:", "translation:")):
                if buf[:w.start()]:
                    yield buf[:w.start()]
                buf = buf[w.start():]          # " Eng" waits for the next token
            elif buf:
                yield buf
                buf = ""
            break
    if buf and not skipping:
        yield buf


_SHORTHAND = {"r": "are", "u": "you", "ur": "your", "y": "why", "pls": "please", "plz": "please", "wat": "what",
              "wht": "what", "hw": "how", "cn": "can", "wen": "when", "thx": "thanks", "abt": "about"}


def detect_turn_language(text: str) -> str | None:
    """detect_language, plus texting shorthand ("r u open on sunday" stayed Hinglish, 2026-11-28 QA r2)."""
    lang = detect_language(text)
    if lang or not text or re.search(r"[ऀ-ॿ]", text):
        return lang
    words = re.findall(r"[A-Za-z']+", text)
    if not any(w.lower() in _SHORTHAND for w in words):
        return None
    return detect_language(" ".join(_SHORTHAND.get(w.lower(), w) for w in words))


def understand_turn(s: "Session", text: str, en: bool, persona: dict) -> dict:
    """What persona/understanding.py makes of this turn, for /chat:
      reply   a complete answer of Neha's own (the step / offer question is added by /chat)
      offer   the question after `reply` outside the booking flow
      path    a service page that fits (opened and chosen so the next "haan" books it)
      prefix  fixed facts said before the flow's answer to `rewrite`
      rewrite the part of the message the rule flow and the model should answer instead of the whole text
    Empty dict: nothing to add. Never at a read-back (the yes / no is the step machine's)."""
    if s.sr_pending or s.service_request:
        return {}
    L = 1 if en else 0
    mt = with_roman(und.roman(text))
    booking = bool(s.form_sent)
    kr = und.kb_route(mt)   # a question with its own curated kb row: that row's answer, its page (2026-11-28 QA)
    if kr:
        fp = fastpath.get() if FAST_ON else None
        m = fp.match(kr.question) if fp else None
        if m and (not en or m.row.answer_en):
            a = ((kr.lead_en if en else kr.lead) + " " + m.text("english" if en else "hinglish")).strip()
            path = urlparse(m.row.url).path or ""
            pg = next((p for p in (persona.get("pages") or {}).get("list") or [] if p.get("path") == path), None)
            offer = "" if a.rstrip().endswith("?") else (offer_question(pg, en, s) if pg else FACTS_NEXT[L])
            return {"kind": "kb:" + kr.key, "reply": a, "offer": offer, "path": path if pg else ""}
        return {"kind": "kb:" + kr.key, "rewrite": kr.question}
    fx = und.fixed_answer(mt, en)
    if fx:
        return {"kind": fx.key, "reply": fx.line, "offer": fx.offer, "path": fx.path}
    sym = und.symptom(mt)
    if sym and not booking:
        return {"kind": "symptom:" + sym.key, "reply": und.symptom_reply(sym, en), "offer": und.SYMPTOM_OFFER[L],
                "path": sym.path}
    # (a named service is asked about, not the whole workshop: "regular service me kya kya karte ho, detail me samjhao")
    if und.wants_everything(mt) and not booking and not named_service(mt, persona):
        return {"kind": "overview", "rewrite": "aap log kya karte ho"}
    has_service = lambda x: bool(named_service(with_roman(x), persona))   # noqa: E731
    pl = und.plan(mt, en, has_service=has_service)
    if not pl and re.search(r"[ऀ-ॿ]", text or ""):
        # a Hindi-script fact question ("क्या आप गाड़ी घर से ले जाते हो") rarely matches a saved answer and took ~5 s
        # on the model ("team aapko sahi jaankari de degi"): the fixed fact at once
        f1 = und.facts_in(mt, en)
        if f1:
            pl = und.Plan([x[1] for x in f1], [x[0] for x in f1], "")
    if pl:
        if pl.rest and not booking:
            return {"kind": "multi:" + "+".join(pl.kinds), "prefix": " ".join(pl.facts), "rewrite": pl.rest}
        nxt = offer_question(s.chosen, en, s) if s.chosen else FACTS_NEXT[L]
        return {"kind": "facts:" + "+".join(pl.kinds), "reply": " ".join(pl.facts), "offer": nxt}
    if booking or re.search(r"\d{5,}", text or ""):
        return {}
    hist_raw = [t.get("text", "") for t in s.transcript if t.get("role") == "user"][:-1]   # [-1] is this turn
    history = [with_roman(und.roman(h)) for h in hist_raw]
    if s.chosen and not any(named_service(h, persona) for h in history[-6:]):
        history.append(s.chosen["title"])               # the chosen service is the topic even if named long ago
    car_in = lambda x: sr_collect([{"role": "user", "text": x}]).get("car", "")   # noqa: E731
    fu = und.follow_up(mt, history, lambda x: named_service(with_roman(x), persona), car_in=car_in)
    spec_here = named_service(mt, persona)
    if fu and fu.kind == "service":
        return {"kind": "follow:service", "rewrite": fu.rewrite}
    if fu and getattr(fu, "attr", None) == "life" and getattr(fu, "rewrite", None):
        # "kitne saal chalti hai?" after ceramic coating -> "Ceramic Coating kitne saal chalti hai?" (its kb row, N13)
        return {"kind": "follow:life", "rewrite": fu.rewrite}
    if fu and fu.kind == "car":
        car = car_in(mt)
        line = SAME_CAR_LINE[L].format(car=car, title=fu.service["title"]) + price_line(fu.service, en, s)
        return {"kind": "follow:car", "reply": line, "offer": SAME_CAR_OFFER[L].format(car=car), "path": fu.service["path"]}
    if fu and fu.kind == "attr" and fu.attr == "price":
        pl_ = price_line(fu.service, en, s, asked=True).strip() or PRICE_UNKNOWN[L].strip()
        return {"kind": "follow:price", "reply": pl_, "offer": offer_question(fu.service, en, s), "path": fu.service["path"]}
    # a time question about a service ("ac gas refill mein kitni der lagegi?", "wo kitni der mein?"): a duration, or
    # "depends, the team tells you", never another sentence about the service (2026-11-28 fallback QA)
    t_spec = (fu.service if fu and fu.attr == "time" else
              (spec_here or s.chosen) if und.attribute(mt) == "time" and is_question(mt) else None)
    if t_spec and und.attribute(mt) == "time":
        q = (fu.rewrite if fu else mt)
        a = _duration_answer(q, en)
        if not a:
            # "brake pad change hone mein kitna time lagega" has its own kb row (kb2-brake-pad-time) that the strict
            # fast path misses: the retrieved row's duration before "it depends" (2026-11-28 QA r2)
            try:
                kr_ = kb_row_match(q, s.knowledge(q)[1], en, persona=persona)
            except Exception:  # noqa: BLE001  (fail-soft: the "depends" line)
                kr_ = None
            a_ = kr_.text("english" if en else "hinglish").strip() if kr_ else ""
            if a_ and DURATION_RE.search(a_) and not MONEY_RE.search(a_):
                a = a_
        a = a or TIME_DEPENDS[L].format(title=t_spec["title"])
        a = "".join(drop_detail_asks([a])).strip() or a    # the row's own "Booking kar doon?": the offer follows
        return {"kind": "time", "reply": a, "offer": offer_question(t_spec, en, s), "path": t_spec["path"]}
    clause = und.question_clause(mt)
    if clause:
        specs = named_services(mt, persona)
        if len(specs) >= 2:                              # "AC band ho gaya" is the AC, not a breakdown
            specs = [x for x in specs if x["path"] not in URGENT_PATHS] or specs
        sp = specs[-1] if specs else None
        if sp and not named_service(with_roman(clause), persona):
            clause = sp["title"] + " " + clause
        return {"kind": "clause", "rewrite": clause}
    return {}
FORM_LINES_EN = {
    "insurance": "Sure, I'll help you with the insurance claim. A short form is open on your screen; fill it in "
                 "and press Submit, or just tell me the details.",
    "service": "Sure. A short form is open on your screen; fill it in and press Submit, or just tell me the details.",
}
EN_BACKCHANNELS = ["right", "okay", "I see", "sure", "got it"]
from llm import fastpath  # noqa: E402
from persona import understanding as und  # noqa: E402  (multi-part, follow-ups, symptoms, long messages)
# Fast path: a question the customer-call knowledge already answers is answered in ~1 ms without the model
# (llm/fastpath.py, thresholds from tools/eval_fastpath.py). HUMAN_BOT_FAST=0 switches it off.
FAST_ON = os.getenv("HUMAN_BOT_FAST", "1").strip().lower() not in ("0", "false", "no", "off")
# after a fast answer Neha asks for the next missing booking detail, in the customer's language
# 2026-11-24 owner: a quick answer is followed by "which servicing?", never by car model / area / name / phone (those
# come only after the service is confirmed, from the service-request prompt).
FAST_FOLLOW = (("problem", "Gaadi mein kis cheez ki servicing karwani hai?", "Which service does the car need?"),)


def fast_follow_up(slots: dict, english: bool) -> str:
    for key, hi, en in FAST_FOLLOW:
        if not slots.get(key):
            return en if english else hi
    return "Anything else you'd like to know?" if english else "Aur kuch jaanna chahenge?"


def static_pieces(text: str, persona: dict, language: str, female: bool, max_words: int, en: bool) -> list[str]:
    """The clips the /chat loop produces for this whole text, in order: opener, first clause, sentences, tail.
    Mirrors that loop (one token = the whole text) so a warmed clip is the exact text the card will ask for."""
    buf, out = text, []
    m = _OPENER.match(buf)
    if m:
        opener, buf = m.group(1), buf[m.end(1):].lstrip(" ,!")
        word = opener.lower().strip(" ,!")
        if DIRECT_ANSWERS:
            buf = buf[:1].upper() + buf[1:]
        else:
            out.append((EN_OPENER.get(word, word.capitalize()) + opener[-1]) if en else cached_opener(opener, persona))
    cut = split_first_phrase(buf)
    if cut:
        head, buf = cut
        p = humanize(head, max_words=max_words, language=language, female=female)
        if p:
            out.append(p)
    while True:
        parts = split_sentences(buf)
        if len(parts) <= 1:
            break
        head, buf = parts[0], " ".join(parts[1:])
        p = humanize(head, max_words=max_words, language=language, female=female)
        if p:
            out.append(p)
    tail = humanize(buf, max_words=max_words, language=language, female=female)
    if tail:
        out.append(tail)
    return out


# Few and paced on purpose: the Edge endpoint throttles bursts ("NoAudioReceived" after ~150 clips on 2026-11-14),
# and a throttled provider would silence live customers. Stops at the first failure or slow clip.
FAST_WARM_N = int(os.getenv("HUMAN_BOT_FAST_WARM", "1000"))   # every fast answer: clips persist on disk, so this resumes each start


_WARM_FAILS = {"n": 0}


def _warm_piece(piece: str, voice: str | None, tag: str) -> bool:
    """Synthesize one clip for the cache with back-off: up to 3 tries 15/30/60 s apart. False only after 6 clips
    in a row could not be made (the provider is really down), so the warm-up does not hammer it."""
    for wait in (0, 15, 30, 60):
        if wait:
            time.sleep(wait)
        try:
            tts_get_or_make(piece, voice=voice, emotion=emotion_of(piece), wait_s=10)
            _WARM_FAILS["n"] = 0
            return True
        except Exception as ex:  # noqa: BLE001
            err = str(ex)[:80]
    _WARM_FAILS["n"] += 1
    print(f"[{tag}] could not warm one clip ({err}); moving on", file=sys.stderr, flush=True)
    return _WARM_FAILS["n"] < 6


def spoken_explanations(pg: dict, en: bool) -> list[str]:
    """A service's explanation (the step machine's "spec" branch: EXPLAIN_LINE + price + offer) as trim_sentences makes
    it, for a new customer and for a problem told ("Ji, samajh gayi"), with each offer variant."""
    L = 1 if en else 0
    about = about_line(pg) or pg["title"]
    if en:
        about = english_about(about)
    base = (EXPLAIN_LINE_EN if en else EXPLAIN_LINE).format(title=pg["title"], about=about)
    base = base.replace(" " + STEP_Q["car"][L], "") + price_line(pg, en, None)
    out = []
    for line in (base, base.replace("Ji zaroor, screen", "Ji, samajh gayi. Screen").replace("Sure, the", "I see. The")):
        for v in (OFFER_VARIANTS_INS if "insurance" in pg.get("path", "") else OFFER_VARIANTS):
            out.append(trim_sentences(line + " " + v[L], MAX_SENTENCES))
    return list(dict.fromkeys(out))


def warm_flow(persona: dict) -> None:
    """Pre-synthesize the booking-flow lines (which-service, every service's page + explanation, the form lines) as the
    /chat loop will cut them, so each step plays at once. Clips persist on disk: later starts skip them in ms."""
    female = is_female(persona)
    max_words = persona["conversation"]["max_words_turn"]
    lines = [ASK_WHICH]
    for pg in ((persona.get("pages") or {}).get("list") or []):
        if pg.get("kind") != "service":
            continue
        ex = EXPLAIN_LINE.format(title=pg["title"], about=about_line(pg) or pg["title"])
        lines.append(ex)
        lines.append(ex.replace("Ji zaroor, screen", "Ji, samajh gayi. Screen"))   # a problem told (PROBLEM_RE)
        lines.append(PAGE_OPEN_LINE[0].format(title=pg["title"]))
        lines += [DETAILS_FORM_LINE.format(title=pg["title"]), DETAILS_CARD_LINE.format(title=pg["title"])]
    # the fixed replies of the booking machine and the rule branches (2026-11-25 latency: each was a fresh synthesis)
    lines += [INTEREST_LEAD[0] + car_question({}, False), car_question({}, False), STEP_Q["phone"][0], STEP_Q["name"][0],
              OFFER_Q[0], OFFER_Q_INS[0]]
    lines += [x[0] for x in (NO_MORE, CANCEL_LINE, SORRY_LINE, TRUST_LINE, ACCIDENT_LEAD, HUMAN_LINE, CHANGE_NUMBER_LINE,
                             BYE_LINE, IDENTITY_LINE, COMPLAINT_LINE, HOLD_LINE, HOW_ARE_YOU_LINE)]
    lines += [x for x in ((persona.get("guardrails") or {}).get("out_of_scope_line"),) if x]   # 2026-12-02 QA: off-topic, fixed
    lines += [URGENT_LINE[0].format(title=pg["title"], about=about_line(pg) or pg["title"])
              for pg in ((persona.get("pages") or {}).get("list") or []) if pg.get("path") in URGENT_PATHS]
    # LATENCY 2026-12-01 (e2e bench): the explanation as it is SPOKEN. trim_sentences folds the page sentence into the
    # next one ("Ji zaroor, Clutch Work mein hum ... karte hain."), so the clips warmed above were never asked for and
    # every service question paid a fresh synthesis (first audio 0.9-1.5 s after the text). English calls too.
    en_lines: list[str] = []
    for pg in ((persona.get("pages") or {}).get("list") or []):
        if pg.get("kind") == "service" and pg.get("path") not in URGENT_PATHS:
            for en_ in (False, True):
                for said in spoken_explanations(pg, en_):
                    (en_lines if en_ else lines).append(said)
    t0, n, fresh = time.perf_counter(), 0, 0
    for line in lines + en_lines:
        en_ = line in en_lines
        for piece in static_pieces(line, persona, "english" if en_ else "hinglish", female, max_words, en_):
            if en_:
                remember_tts_text(piece)
                n += 1
                if tts_cached(tts_key(piece, EDGE_VOICE_EN, emotion_of(piece))):
                    continue
                if not _warm_piece(piece, EDGE_VOICE_EN, "flow"):
                    return
                fresh += 1
                time.sleep(0.8)
                continue
            remember_tts_text(piece)
            n += 1
            if tts_cached(tts_key(piece, None, emotion_of(piece))):
                continue
            if not _warm_piece(piece, None, "flow"):
                print(f"[flow] warm-up paused for good after {n} clips (provider keeps failing)", file=sys.stderr, flush=True)
                return
            fresh += 1
            time.sleep(0.8)               # leave the provider to live customers
    print(f"[flow] {n} flow clips ready ({fresh} new) in {time.perf_counter() - t0:.0f}s", file=sys.stderr, flush=True)


def warm_fast(persona: dict) -> None:
    """Pre-synthesize the most asked fast answers (Hinglish and English) as a new customer would get them, so
    their first audio is a cache hit (~5 ms) instead of a fresh synthesis (~1 s). Runs after the kb answers load."""
    for _ in range(120):                      # the index loads in the background; wait up to ~4 min
        fp = fastpath.get()
        if fp:
            break
        time.sleep(2)
    else:
        return
    female = is_female(persona)
    max_words = persona["conversation"]["max_words_turn"]
    t0, n = time.perf_counter(), 0
    for row in fp.popular(FAST_WARM_N):
        for language, voice, text in (("hinglish", None, row.answer), ("english", EDGE_VOICE_EN, row.answer_en)):
            if not text:
                continue
            en = language == "english"
            full = text if text.strip().endswith("?") else text.strip() + " " + fast_follow_up({}, en)
            for piece in static_pieces(full, persona, language, female, max_words, en):
                if tts_cached(tts_key(piece, voice, emotion_of(piece))):
                    n += 1
                    continue                  # made on an earlier start (disk cache): nothing to do, no pause
                # 2026-11-25 latency: an uncached answer costs 1-2 s of silence, so the warm-up no longer gives up on the
                # first Edge timeout (after a cache wipe it stopped at 203 clips): it backs off and carries on
                if not _warm_piece(piece, voice, "fast"):
                    print(f"[fast] warm-up paused for good after {n} clips (provider keeps failing)", file=sys.stderr, flush=True)
                    return
                n += 1
                time.sleep(1.0)               # leave the provider to live customers
    print(f"[fast] warmed {n} answer clips in {time.perf_counter() - t0:.0f}s", file=sys.stderr, flush=True)
EN_OPENER = {"haan": "Yes", "haan ji": "Yes", "ji haan": "Yes", "ji": "Yes", "acha": "Okay", "achha": "Okay", "accha": "Okay",
             "theek hai": "Okay", "bilkul": "Sure", "dekhiye": "See", "arre": "Oh", "okay": "Okay", "right": "Right",
             "samajh gayi": "I understand"}
from llm.language import detect as detect_language  # noqa: E402
from crm.service_request import asked_confirmation, collect as sr_collect, is_no as sr_is_no, is_yes as sr_is_yes, missing as sr_missing, prompt_block as sr_prompt_block, summary_line as sr_summary, wants_request as sr_wants  # noqa: E402
from llm.knowledge import status as kb_status  # noqa: E402
from llm import did_avatar, simli_avatar  # noqa: E402


def avatar_status() -> dict:
    return simli_avatar.status() if simli_avatar.enabled() else did_avatar.status()
from persona.humanizer import (  # noqa: E402
    delivery_chunks,
    emotion_of,
    humanize,
    pick_backchannel,
    pick_gesture,
    situation_of,
    split_first_phrase,
    split_sentences,
    wants_detail,
)
from persona.prompting import build_compact_prompt, build_system_prompt, build_toyota_prompt, load_persona  # noqa: E402
# LATENCY 2026-12-07 speed pass: the Galaxy Toyota model turn gets the lean prompt (persona/prompting.build_toyota_prompt),
# 2 passages (llm_kb_block), the last 6 turns. HUMAN_BOT_TOYOTA_LEAN_PROMPT=0 = the full build_system_prompt as before.
TOYOTA_LEAN_PROMPT = os.getenv("HUMAN_BOT_TOYOTA_LEAN_PROMPT", "1").strip().lower() not in ("0", "false", "no", "off")
TOYOTA_TURNS_KEPT = int(os.getenv("HUMAN_BOT_TOYOTA_TURNS_KEPT", "6"))
# "full" (default): the 1,540-word production prompt. "compact": the 104-word prompt a model fine-tuned on
# training/acr_sft (human_bot/train/build_acr_sft.py) was trained with.
PROMPT_STYLE = os.getenv("HUMAN_BOT_PROMPT", "full").strip().lower()
from postcall.analyze import analyze  # noqa: E402

# End-of-turn Transformer (human_bot/turn): scores each transcript so the card can end a finished turn early
# and keep listening (with a soft "hmm") through a mid-thought pause. Optional: no numpy / no weights -> the
# cards keep their built-in rule.
try:
    from turn import model as turn_model  # noqa: E402
except Exception as _ex:  # noqa: BLE001
    turn_model = None
    print(f"[turn] end-of-turn model unavailable: {str(_ex)[:120]}", file=sys.stderr)


# What the cards may say *while the customer is still talking* (Moshi-style full duplex). One fixed set for every
# brand, the same as DEFAULT_CUES in avatar_widget/src/duplex.js; when to say it is the turn model's call.
LISTEN_CUES = ("hmm", "haan ji", "acha")
# The card says this when an interruption turned out to be nothing (embed.html resumeBarge). Server text, warmed in
# the conversation's voice (it was card-only text, /tts refused it, and the browser voice said it).
RESUME_LINE = "Ji, boliye?"
# A turn whose answer cannot be produced in time (network / provider outage): said in the conversation's own voice
# instead of minutes of silence. Warmed at start-up, so it plays from the cache even when the speech API is down.
SLOW_LINES = ("Maaf kijiye, network thoda slow chal raha hai. Kya aap ek baar phir se bol sakte hain?",
              "Sorry, the network is a little slow right now. Could you please say that again?")
# Hard cap on one /chat turn before its first sentence: past it the graceful line above is said (2026-11: a turn
# during an internet/DNS outage gave no answer for ~70 s).
TURN_HARD_S = float(os.getenv("HUMAN_BOT_TURN_HARD_S", "8"))
# /rt/tool: the website knowledge lookup gets this long, then the tool answers without it (S2S, 2026-12-09)
RT_KB_TIMEOUT_S = float(os.getenv("HUMAN_BOT_RT_KB_TIMEOUT_S", "1.2"))
import concurrent.futures as _cf  # noqa: E402
_RT_KB_POOL = _cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="rt-kb")
# "dusra model batao", "koi aur gaadi", "another car": not the car talked about earlier (toyota_answer, 2026-12-10)
# 2026-12-15: "service kitne km par?" / "gaadi ka accident ho gaya" after a Hyryder talk got the Hyryder's specs as its answer
RT_OWNER_TOPIC_RE = re.compile(r"\b(servic\w*|accident\w*|insur\w*|claims?|polic(?:y|ies)|premium|workshop|bodyshop|body\s+shop|dent\w*|scratch\w*|"
                               r"repair\w*|breakdown|towing|rsa|roadside|puncture|takkar|thuk|kharab|oil\s+change|alignment|detailing|documents?)\b|"
                               r"सर्विस|एक्सीडेंट|एक्सिडेंट|इंश्योरेंस|इन्श्योरेंस|बीमा|क्लेम|रिपेयर|खराब|टक्कर|डेंट", re.I)
RT_SAME_CAR_FUEL_RE = re.compile(r"(?:(?:ye|yeh|is|isme|ismein|usme|usmein|wo|woh|it|is\s+it|does\s+it)\s+)?(?:petrol|diesel|cng|hybrid)(?:\s+(?:me|mein|wali|hai|he|ya|or|petrol|diesel|cng|hybrid|aati|aata|milti|bhi|version|engine|kya))*\s*[?.]*", re.I)
# 2026-12-16 (12 real talks through the voice model): what the talk is about, for a question that does not repeat it
RT_PLACE_KIND_RE = re.compile(r"\b(showrooms?|shoroom|test\s*drive|u-?\s?trust|service|workshop|body\s*shop|insurance|price|on[- ]?road)\b|शोरूम|टेस्ट\s*ड्राइव|सर्विस", re.I)
RT_SERVICE_TALK_RE = re.compile(r"\b(servic\w*|workshop|repair\w*|brakes?|awaa?z|noise|kharab|problem|dikkat|battery|clutch|oil\s+change|alignment|ac\s+(?:thanda|cooling)|tyres?|puncture)\b|सर्विस|रिपेयर|ब्रेक|आवाज|खराब|दिक्कत", re.I)
RT_BUY_TALK_RE = re.compile(r"\b(test\s*drive|showroom|nayi\s+(?:gaadi|car)|new\s+car|price|quotation|exchange|bechn\w*)\b|टेस्ट\s*ड्राइव|शोरूम|नई\s*गाड़ी", re.I)
RT_SELL_TALK_RE = re.compile(r"\bbech\w*|\bsell\b|u-?\s?trust|purani\s+(?:gaadi|gadi|car)|exchange|बेच|एक्सचेंज", re.I)
RT_INSPECT_RE = re.compile(r"\b(inspection|evaluat\w*|valuation|check\s+(?:kahan|kaha|kaun))\b|इंस्पेक्शन", re.I)
RT_PLAN_TALK_RE = re.compile(r"\b(smiles?|amc|maintenance\s+plan|annual\s+maintenance)\b|स्माइल", re.I)
RT_PRICE_ASK_RE = re.compile(r"\b(price|kitne\s+(?:ka|ki|ke)|kitna|cost|charges?|keemat|kimat|daam)\b|कितन|कीमत|प्राइस", re.I)


RT_HOT_RE = re.compile(r"\b(engine|gaadi|gadi|car|temperature)\b.{0,25}\b(garam|overheat\w*|heat)\b|\boverheat\w*|इंजन.{0,12}गर(?:म|्म)", re.I)
RT_STRANDED_RE = re.compile(r"\b(raa?ste|road|highway|beech)\b.{0,20}\b(band|ruk|kharab)\b|\b(broke\s+down|stranded|breakdown\s+ho)\b|रास्ते.{0,12}(?:बंद|रुक|खराब)", re.I)


def rt_safety(q: str, en: bool, persona: dict | None) -> str:
    """Danger first, in the voice call too (2026-12-16: "gaadi se dhuan aa raha hai" got "confirm nahi kar sakti"): the fixed
    lines of persona/guardrails.py, without their towing / pick-up promises (not confirmed by the dealership)."""
    from persona import guardrails as _g
    text = with_roman(q)
    gr = _g.check(text, en, persona)
    end = "Once you are safe, I'll have the service team call you. What is your number?" if en else "Aap safe ho jaayein, phir main service team se call karwati hoon. Aapka number?"
    if gr and gr.kind in SAFETY_GUARDS and gr.kind not in ("injection",):
        keep = [x for x in re.split(r"(?<=[.!?।])\s+", gr.line.strip()) if not re.search(r"towing|pick\s*-?\s*up|टोइंग|पिकअप", x, re.I)]
        return " ".join(keep + [end]) if keep else ""
    if RT_HOT_RE.search(text):
        return ("Please stop at a safe place, switch off the engine and let it cool; do not open the radiator cap while it is hot. " if en else
                "Gaadi surakshit jagah side mein rok kar engine band kar dijiye aur thanda hone dijiye; garam engine mein radiator ka dhakkan mat kholiye. ") + end
    if RT_STRANDED_RE.search(text):
        return ("Please get to the side safely, put the hazard lights on and stand away from the traffic. " if en else
                "Pehle surakshit jagah side mein aa jaiye, hazard light on kar dijiye aur traffic se door khade rahiye. ") + end
    return ""


def rt_english(q: str, transcript: list, own: str | None = None) -> bool:
    """English answer? The language of the whole talk (llm/talklang.py), from the customer's own turns. `own` = their latest words
    when they are known ("" = not yet): then `q` is the model's wording, which says nothing once the customer has spoken."""
    said = [str(t.get("text") or "") for t in transcript if t.get("role") == "user"]
    last = q if own is None or not (said or own) else own
    if last and (not said or said[-1] != last):
        said.append(last)
    return talklang.language(said) == "english"


RT_COST_TIME_RE = re.compile(r"\b(?:kharch\w*|charges?|cost|paise|paisa|kitne\s+(?:ka|ki|mein|din|ghante|rupa\w+)|kitna\s+(?:lag\w*|time|samay|hoga)|how\s+(?:much|long))\b|खर्च|कितना\s+(?:लगेगा|टाइम|समय)|कितने\s+(?:पैसे|दिन)", re.I)


def rt_topic(q: str, transcript: list) -> str:
    """The question with the one word the customer left out because the talk is already about it ("Okhla le aaun?" after a
    brake noise = the service centre). Unchanged when the question itself says what it is about."""
    said = [str(t.get("text") or "") for t in transcript[-12:] if t.get("role") == "user"]
    if said and said[-1].strip() == q.strip():
        said = said[:-1]
    said = said[-4:]
    if re.search(r"\b(?:19|20)\d\d\b", q) and toyota.find_models(q) and not RT_PRICE_ASK_RE.search(q) and any(re.search(r"\bbech\w*|\bsell\b|बेच", x, re.I) for x in said):
        return "purani gaadi bechni hai, evaluation"   # "Innova Crysta 2018 hai" is the car they sell, not one they want to buy
    if RT_INSPECT_RE.search(q) and any(RT_SELL_TALK_RE.search(x) for x in said) and not RT_SERVICE_TALK_RE.search(q):
        return "purani gaadi bechni hai, evaluation"
    if toyota.FUEL_RE.search(q) and not toyota.find_models(q) and not re.search(r"seat", q, re.I):
        n = next((m.group(1) for x in reversed(said) if (m := re.search(r"\b([5-8])\s*-?\s*seat", x, re.I))), "")
        if n and not any(toyota.find_models(x) for x in said[-2:]):
            return q.rstrip(" ?.!") + f" {n} seater"      # "7 seater for my family", then "petrol automatic": still a 7 seater
    if RT_COST_TIME_RE.search(q) and not toyota.find_models(q) and not RT_SERVICE_TALK_RE.search(q) and not toyota.EMI_RE.search(q) and not toyota.INSURANCE_RE.search(q):
        for x in reversed(said):                     # "kitna kharcha aayega" in a service talk got the new cars' price list (real call 2026-12-16)
            if RT_BUY_TALK_RE.search(x) or toyota.INSURANCE_RE.search(x) or toyota.EMI_RE.search(x):
                break
            if RT_SERVICE_TALK_RE.search(x):
                return "service: " + q
    if toyota.find_area(q) and not RT_PLACE_KIND_RE.search(q):
        for x in reversed(said):
            if RT_BUY_TALK_RE.search(x):
                break
            if RT_SERVICE_TALK_RE.search(x):
                return q.rstrip(" ?.!") + " service centre"
    return q


RT_OTHER_CAR_RE = re.compile(r"\b(dusr\w*|doosr\w*|dusre|aur\s+koi|koi\s+aur|another|other|different|alag|baaki|baki|"
                             r"aur\s+(?:kaun|kon)\w*|which\s+(?:car|model))\b|दूसर|और\s*कोई|कोई\s*और|अलग|बाकी", re.I)


# a car known only from the talk is introduced when they ask about it, not because nothing else matched (2026-12-16 topic matrix)
RT_ABOUT_IT_RE = re.compile(r"\b(?:ba+re|details?|about|tell|info\w*|bata\w*|dikha\w*|kais[aei]|overview|khaas|special)\b|बारे|बता|जानकारी|कैसी", re.I)
RT_NOT_CAR_RE = re.compile(r"\b(?:accessor\w*|pick\s*-?\s*up|drop|timings?|thank\w*|shukriya|dhanyava+d|puc|hsrp|number\s*plate|careers?|jobs?|coating|ceramic|battery\s+check|tyres?|wheel)\b|टाइमिंग|धन्यवाद", re.I)
RT_SEATS_WISH_RE = re.compile(r"\b[5-8]\s*-?\s*seat\w*\b.{0,20}\b(?:chah?iy?e|chaiye|kaun\w*|konsi|dikha\w*|bata\w*|which|need|want|options?|leni|lena)\b|\b(?:which|kaun\w*|konsi|need|want)\b.{0,25}\b[5-8]\s*-?\s*seat", re.I)
RT_CAR_FACT_RE = re.compile(r"\b(us(?:ka|ki|ke|me|mein|mai|par)|is(?:ka|ki|ke|me|mein|mai|par)|its|mileage|average|price|keemat|kimat|daam|emi|"
                            r"colou?rs?|variants?|features?|engine|boot|seats?|sunroof|airbags?|safety)\b", re.I)


def rt_heard_car(q: str, heard: str) -> str:
    """The realtime model hears the audio itself and may take one car for another (2026-12-15 real-voice test: "Taisor par
    offer" reached the tool as "Fortuner par offer"). The caption is a second listener: when each names exactly one car and
    they differ, the question is asked about the car in the caption, the one the customer sees on the screen."""
    said, got = toyota.find_models(q), toyota.find_models(with_roman(heard)) if heard else []
    if not said and len(got) == 1:      # a spelling no alias covers ("Taizor"): without this the car talked about before was taken
        return toyota.data().by_key[got[0]]["name"] + " " + q
    if len(said) != 1 or len(got) != 1 or said == got:
        return q
    out = q
    for alias, key in toyota.data().aliases:          # longest alias first
        if key == said[0]:
            out = toyota._alias_re(alias).sub(" ", out.lower())
    out = re.sub(r"\s+", " ", toyota.data().by_key[got[0]]["name"] + " " + out).strip()
    if toyota.find_models(out) != got:                # a spelling the aliases do not cover: the customer's own words
        out = heard
    print(f"[rt] car heard as {said[0]}, caption says {got[0]}: caption used", flush=True)
    return out


# answers that are one question (need, budget, which service ...): said whole, rt_say would drop the question
RT_ASK_KIND_RE = re.compile(r"^(need_|service_ask|service_centre|service_problem_ask|insurance_ask|finance_ask|emi_ask|mileage_ask|td_ask|td_name|confirm_ask|confirm_yes)")


def rt_steps(s, q: str, en: bool, car: str = ""):
    """Before the data rules (2026-12-16 real calls): the need questions of "new car lena h", a bare "service" (which part of it?), a
    bare car name that answers "kaunse model ki EMI?", a CIBIL / bank question after an EMI. -> (Reply | None, the question to look up)"""
    rk = (getattr(s, "rt_last", None) or ("", ""))[0]
    if rk == "confirm_ask" and toyota.is_yes(q) and not toyota.is_no(q) and len(q.split()) <= 4:      # "haan" to the call back, not the car again
        return toyota.Reply("confirm_yes", "For the call back, may I have your name?" if en else "Callback ke liye aapka naam bata dijiye?"), q
    if rk in ("emi", "emi_ask") and car:           # "2 lakh, 5 saal" / "7 saal ki" / "20% down payment": the same car's EMI with that
        got = toyota.emi_more(getattr(s, "rt_emi", ""), q, car, en, rk == "emi_ask")
        if got:
            s.rt_emi = got[1]
            return got[0], q
    known, s.rt_emi = getattr(s, "rt_emi", ""), ""
    r = toyota.car_for_topic(q, rk, en) or toyota.need_turn(s, q, en) or toyota.topic_followup(q, en, (getattr(s, "rt_last", None) or ("", ""))[0], car) or toyota.bare_topic(q, en, car)
    if r is None:
        said = [str(t.get("text") or "") for t in s.transcript if t.get("role") == "user"]
        if said and said[-1].strip() == q.strip():
            said = said[:-1]
        kind, line = getattr(s, "rt_last", None) or ("", "")      # the previous answer from the data
        last = toyota._last_bot(s)
        r = toyota.loan_followup(q, en, kind in ("emi", "emi_ask", "loan", "finance_ask") or bool(toyota.LOAN_TALK_RE.search(last)))
        if r is None:
            prev = said[-1] if said else ""
            q2 = toyota.bare_car_question(q, last, prev, kind) or toyota.bare_car_question(q, line, prev)
            if q2 and toyota.TD_RE.search(q2):
                if not getattr(s, "popup_open", ""):
                    nm = toyota.short_name(toyota.find_models(q)[0])
                    r = toyota.Reply("td_name", f"Sure, a test drive of the {nm}. May I have your name?" if en else f"{nm} ki test drive ke liye aapka naam bata dijiye?")
            elif q2:
                q = q2 + (toyota.same_terms(known) if kind == "emi" and q2.endswith("ki EMI") else "")
    return r, q


# the knowledge base tags its passages by department (2026-12-16); only a question that is plainly about one is narrowed to it
RT_DEPARTMENTS = [(d, re.compile(rx, re.I)) for d, rx in (
    ("insurance", r"\b(?:insurance|bima|beema|ncb|idv|zero\s*-?\s*dep\w*)\b|इंश्योरेंस|बीमा"), ("finance", r"\b(?:loan|emi|finance|cibil|down\s*-?\s*payment)\b|लोन|ईएमआई"),
    ("used", r"\b(?:u-?\s?trust|second\s*hand|used\s+(?:car|toyota)\w*|purani\s+(?:gaadi|car))\b"), ("parts", r"\b(?:spare\s+parts?|genuine\s+parts?|accessor\w+)\b"),
    ("service", r"\b(?:servic(?:e|ing)|workshop|denting|painting)\b|सर्विस"))]


def rt_department(q: str) -> str:
    """The one department a question is about, "" when none or more than one."""
    hit = [d for d, rx in RT_DEPARTMENTS if rx.search(q or "")]
    return hit[0] if len(hit) == 1 else ""


# words that say nothing about the topic of a question (the rest must be in a website passage, rt_relevant)
RT_STOP = frozenset((
    "toyota galaxy car cars gaadi gadi gaadiya gaadiyan vehicle model aap aapka aapke aapki aapko apke apka hum hume humko hamara hamari hamare main mein mujhe mera meri mere yeh woh "
    "hai hain hoon tha thi the hota hoti hote hoga hogi karna karni karne karte karta karti karo karun kare karein kar sakta sakti sakte sake milta milti milte milega milegi mile "
    "kya kyun kaise kaisa kaisi kaun kaunsa kaunsi konsa konsi kon kis kiska kiski kitna kitni kitne kitney kahan kaha kab jab tab aur bhi nahi nahin toh agar lekin phir abhi "
    "liye liy wala wali wale chahiye chaiye batao bataiye bata bataye bataiyega dijiye dena lena leni lagta lagti lagte lagega lagegi jata jati jate jaana please sir madam hello "
    "kuch koi sab sabhi bahut acha accha achha theek what which when where who whose how does have has with your you our their this that these those there from for and are was were "
    "can could will would should about into tell give get any some the much many more most please need want like offer offers provide available time year years month months delhi ncr "
    "neha number baat want wants karwana karwani hote rakhna rakhni baare bare paas pass dekh dekhna liya diya gaya gayi raha rahi rahe rupees rupaye").split())
RT_SAME_WORD = {"kharcha": "cost", "kharch": "cost", "keemat": "price", "kimat": "price", "daam": "price", "chhoot": "discount", "bima": "insurance", "kaagaz": "document",
                "kagaz": "document", "byaj": "interest", "kisht": "emi", "warranty": "warranty", "waranty": "warranty", "dhulai": "wash", "dhulwana": "wash", "marammat": "repair",
                "purani": "used", "bechna": "sell", "bechni": "sell", "parking": "parking", "suraksha": "safety", "pahiya": "wheel", "tyre": "tyre", "tire": "tyre"}


def rt_relevant(q: str, passages: str) -> str:
    """The passages when they are about what was asked, else "". The knowledge base scores every passage 0.80 or more (its threshold
    is 0.55), so "helicopter booking" got the service booking page and "weather kaisa hai" a Camry article (2026-12-16)."""
    if not passages:
        return ""
    low = with_roman(q).lower()
    for alias, key in toyota.data().aliases:
        if len(alias) > 2 and alias in low:
            low = toyota._alias_re(alias).sub(" ", low)
    words = {w for w in re.findall(r"[a-z]{3,}", low) if w not in RT_STOP}
    if not words:
        return ""
    i = passages.find("\n[1] ")                  # the rules above the passages are not a passage
    body = (passages[i:] if i >= 0 else passages).lower()
    def there(w: str) -> bool:
        w = RT_SAME_WORD.get(w, w)
        return (w[:-3] if len(w) > 7 and w.endswith("ing") else w[:-1] if len(w) > 4 and w.endswith("s") else w) in body
    return passages if sum(there(w) for w in words) / len(words) >= 0.6 else ""


def rt_say(text: str) -> str:
    """What S2S says from a fixed answer: its first one or two sentences, the closing offer question dropped."""
    from llm.toyota import first_sentences  # noqa: PLC0415
    sents = [x for x in re.split(r"(?<=[.?!])\s+", (text or "").strip()) if x]
    if len(sents) > 1 and sents[-1].endswith("?"):
        sents = sents[:-1]
    return first_sentences(" ".join(sents), 2)


# THINKING BRIDGE 2026-12-07 (owner: "thinking me time le rhi h, response late aa raha h, speed kro"). A turn the model
# answers had 2.4-3.6 s between the customer's last word and her answer (kb ~0.4-0.6 s + first token ~0.7-1.3 s + a
# fresh clip's first byte ~0.9-1.3 s); only the tiny backchannel ("hmm") filled it. When the model's first words are
# not there by the bridge time (below), ONE short cached line is said first ("Ek second, dekh
# leti hoon."), the way a person reacts before answering. Rotated, never the same line twice in a row, never one that
# repeats the turn's backchannel ("haan ji" -> not "Haan ji, batati hoon."); the model's own opener after it is dropped
# ("Acha, ..." after "Acha, ek minute." would be said twice). Clips are rendered at start-up and picked for pitch
# (warm_bridge_clips). It is part of what she said (transcript, captions), not of the model's history.
# 2026-12-08 owner: "haan, accha ji, theek hai, dekh/soch rahi hoon ... ye sab nahi, direct answer". DIRECT_ANSWERS (default on)
# drops the backchannel before her answer, every opening interjection of the answer and the thinking bridge.
DIRECT_ANSWERS = os.getenv("HUMAN_BOT_DIRECT", "1").strip().lower() not in ("0", "false", "no", "off")
THINK_BRIDGE = os.getenv("HUMAN_BOT_THINK_BRIDGE", "0" if DIRECT_ANSWERS else "1").strip().lower() not in ("0", "false", "no", "off")
# Timing (headless card, 2026-12-07): the card speaks the turn's backchannel ("samajh gayi", ~1-2 s with its padding)
# when no sentence has arrived BC_HOLD_MS (350 ms) after it; a bridge at "route + 350 ms" (~0.45 s) came after it, and
# "samajh gayi" + "Ek second, dekh leti hoon." (2.2 s of fillers) pushed her answer back ~0.6 s. The bridge is now due
# THINK_BRIDGE_MS after the TURN START (not later than THINK_BRIDGE_MIN_MS after the route was decided): on a quick
# route it reaches the card before the backchannel timer and REPLACES the spoken backchannel (one reaction, not two);
# on a slow route (kb late) the backchannel was already said and the bridge follows it.
THINK_BRIDGE_MS = int(os.getenv("HUMAN_BOT_THINK_BRIDGE_MS", "300"))
THINK_BRIDGE_MIN_MS = int(os.getenv("HUMAN_BOT_THINK_BRIDGE_MIN_MS", "150"))
BRIDGE_LINES_F = ("Ek second, dekh leti hoon.", "Haan ji, batati hoon.", "Acha, ek minute.", "Ji, check karke batati hoon.")
BRIDGE_LINES_M = ("Ek second, dekh leta hoon.", "Haan ji, batata hoon.", "Acha, ek minute.", "Ji, check karke batata hoon.")
BRIDGE_LINES_EN = ("One second, let me check.", "Sure, let me tell you.", "Okay, just a moment.", "Right, let me see.")
BRIDGE = object()   # first_by() yields this when the bridge is due (never a model token)
# the model's own opener right after a bridge ("Acha, Hilux..." after "Acha, ek minute.") is dropped
_BRIDGE_DUP = re.compile(r"^\s*(?:(?:haan|ji|acha|achha|accha|bilkul|theek\s+hai|okay|ok|sure|right|of\s+course|hmm+|"
                         r"ek\s+second|one\s+second|samajh\s+gay[ia]|got\s+it|i\s+see|understood)"
                         r"(?:\s+(?:ji|haan|bilkul))?|समझ\s+गई|हाँ\s*जी|हां\s*जी|जी\s*हाँ|जी|अच्छा|ठीक\s+है|"
                         r"बिल्कुल(?:\s*जी)?)\s*[,!.।]\s+(?=\S)", re.I)
_BRIDGE_TURNS = itertools.count()   # the first bridge of a conversation is rotated across conversations too


def _bridge_head(line: str) -> str:
    return re.split(r"[,.!?]", line, maxsplit=1)[0].strip().lower()


def pick_bridge(s, en: bool, female: bool = True, bc: str | None = None) -> str | None:
    """The bridge line for this turn: rotated per conversation, never the line said last time, never one that starts
    with the turn's backchannel ("haan ji" / "acha" / "sure"). None when every line is excluded."""
    lines = BRIDGE_LINES_EN if en else (BRIDGE_LINES_F if female else BRIDGE_LINES_M)
    last = getattr(s, "bridge_last", "") or ""
    bcw = re.sub(r"\s+", " ", (bc or "").strip(" ,.!?").lower())
    start = (lines.index(last) + 1) if last in lines else next(_BRIDGE_TURNS) % len(lines)
    for k in range(len(lines)):
        cand = lines[(start + k) % len(lines)]
        head = _bridge_head(cand)
        if cand == last or (bcw and (head == bcw or head.startswith(bcw + " ") or bcw.startswith(head + " "))):
            continue
        s.bridge_last = cand
        return cand
    return None


def _without_bridge(turn: dict) -> str:
    """A transcript turn's text for the model: without the thinking bridge, so the model never learns to start its
    replies with "Ek second, dekh leti hoon." itself."""
    text, b = turn.get("text") or "", turn.get("bridge")
    if b and text.startswith(b):
        return text[len(b):].strip() or text
    return text


def bridge_wanted(user_text: str, *, model_turn: bool, prefix: bool = False, safety: bool = False) -> bool:
    """A bridge may be said on this turn: the model answers it (no fixed answer / flow / guardrail line), nothing fixed
    is said before the model's words, and the customer asked something (not "ok" / "haan" / a name)."""
    return THINK_BRIDGE and THINK_BRIDGE_MS >= 0 and model_turn and not prefix and not safety \
        and asks_something(user_text)


def eot_fields(text: str) -> dict:
    """{"eot": p, "eot_threshold": t} for an /stt reply, or {} when the model is not available."""
    if not turn_model or not text:
        return {}
    try:
        p = turn_model.end_of_turn(text)
    except Exception as ex:  # noqa: BLE001
        print(f"[turn] scoring failed: {str(ex)[:120]}", file=sys.stderr)
        return {}
    return {} if p is None else {"eot": round(p, 3), "eot_threshold": round(turn_model.threshold(), 3)}

PERSONA_DIR = HERE.parent / "persona"
WEB = HERE.parent / "web"
WEB_ROOT = WEB.resolve()                      # static files are confined to this directory
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
                ".glb": "model/gltf-binary",   # TalkingHead TEST avatars (web/vendor/talkinghead/avatars, ?avatar=th)
                ".zip": "application/zip",     # LAM TEST avatar (web/vendor/lam/neha_oac.zip, ?avatar=lam)
                ".css": "text/css", ".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml",
                ".wav": "audio/wav", ".mp3": "audio/mpeg", ".mp4": "video/mp4", ".json": "application/json; charset=utf-8",
                ".ico": "image/x-icon", ".webp": "image/webp"}
# The only voices a client may request: female Indian (project rule). Anything else is ignored.
ALLOWED_VOICES = {EDGE_VOICE_EN, EDGE_VOICE_HI, "en-IN-NeerjaNeural", "en-IN-NeerjaExpressiveNeural", "hi-IN-SwaraNeural"}


SITE_SNAPSHOT = os.getenv("HUMAN_BOT_SITE_SNAPSHOT", "").strip()
_SNAPSHOT: dict[str, str] | None = None


def _snapshot_pages() -> dict[str, str]:
    """path -> html of the captured website (HUMAN_BOT_SITE_SNAPSHOT), loaded once."""
    global _SNAPSHOT
    if _SNAPSHOT is None:
        import gzip  # noqa: PLC0415
        out: dict[str, str] = {}
        try:
            f = Path(SITE_SNAPSHOT)
            opener = gzip.open if f.suffix == ".gz" else open
            with opener(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    html = d.get("html") or ""
                    if not html or "Just a moment" in html[:3000] or (len(html) < 4000 and re.search(r"403|Forbidden", html)):
                        continue
                    out[urlparse(d.get("final_url") or d.get("url") or "").path.rstrip("/") or "/"] = html
        except OSError as ex:
            print(f"[mirror] snapshot not readable: {ex}", file=sys.stderr, flush=True)
        _SNAPSHOT = out
    return _SNAPSHOT


def _snapshot_fix_location_fallbacks(html: str) -> str:
    """Replace unresolved location tokens in the captured SVG hero fallback using the image's own alt label."""
    import base64  # noqa: PLC0415
    import html as html_lib  # noqa: PLC0415
    import binascii  # noqa: PLC0415

    token = re.compile(r"\{\s*loc\.area\s*\}\s*,\s*\{\s*loc\.city\s*\}")

    def fix_image(match: re.Match[str]) -> str:
        tag = match.group(0)
        src = re.search(r'\bsrc="data:image/svg\+xml;base64,([^"]+)"', tag, re.I)
        if not src:
            return tag
        try:
            svg = base64.b64decode(src.group(1), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return tag
        if not token.search(svg):
            return tag
        alt = re.search(r'\balt="([^"]*)"', tag, re.I)
        label = html_lib.unescape(alt.group(1)).rsplit(" - ", 1)[-1].strip() if alt else ""
        label = re.sub(r"[\x00-\x1f{}]", "", label) or "Galaxy Toyota"
        svg = token.sub(html_lib.escape(label, quote=False), svg)
        encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        return tag[:src.start(1)] + encoded + tag[src.end(1):]

    return re.sub(r"<img\b[^>]*>", fix_image, html, flags=re.I)


SITE_CRAWL = os.getenv("HUMAN_BOT_SITE_CRAWL", "").strip()
SITE_ASSETS = os.getenv("HUMAN_BOT_SITE_ASSETS", "").strip()   # the site's css / images captured by a real browser
_CRAWL: dict[str, dict] | None = None


def _crawl_pages() -> dict[str, dict]:
    """path -> {title, text} of the crawler's pages (HUMAN_BOT_SITE_CRAWL, jsonl with main_text), loaded once."""
    global _CRAWL
    if _CRAWL is None:
        out: dict[str, dict] = {}
        try:
            with open(SITE_CRAWL, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if str(d.get("status")) == "200" and (d.get("main_text") or "").strip():
                        out[urlparse(d.get("final_url") or d.get("url") or "").path.rstrip("/") or "/"] = {
                            "title": d.get("title") or "", "text": d["main_text"]}
        except OSError:
            pass
        _CRAWL = out
    return _CRAWL


class BodyTooLarge(Exception):
    pass


def puppet_version() -> str:
    """Changes whenever the portrait or any puppet layer is rebuilt (newest mtime across the asset folders)."""
    base = FACE_DIR
    newest = 0
    for d in (base / "prepared", base / "path_b" / "mouths", base / "path_b" / "expressions", base / "path_b" / "reactions"):
        if d.is_dir():
            for f in d.rglob("*"):  # recursive: the morph frames live in expressions/<name>/fNN.webp
                if f.is_file():
                    newest = max(newest, f.stat().st_mtime_ns)
    return "%x" % (newest // 1_000_000)


from llm.client import OfflineServiceBrain as _OSB  # noqa: E402
KNOWN_CARS = frozenset(w for n in _OSB._MAKES + _OSB._MODELS for w in n.split()) | frozenset(
    ("glanza", "rumion", "taisor", "hyryder", "innova", "crysta", "fortuner", "hilux", "camry", "vellfire", "urban", "cruiser",
     "creta", "venue", "verna", "exter", "alcazar", "tucson", "ioniq", "aura", "grand", "i10", "i20", "nios"))
MAX_TURNS_KEPT = int(os.getenv("HUMAN_BOT_MAX_TURNS_KEPT", "10"))   # was 16: prompt tokens (the server keeps the booking facts itself)


def load_personas() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in sorted(PERSONA_DIR.glob("persona_*.json")):
        p = load_persona(f)
        out[p.get("id") or f.stem.replace("persona_", "")] = p
    return out


# every persona_*.json in persona/ is servable; --persona only picks the default
PERSONAS = load_personas()
PERSONA = next(iter(PERSONAS.values()))


def is_female(persona: dict) -> bool:
    return (persona.get("gender") or "female").lower().startswith("f")


class Session:
    def __init__(self, persona: dict) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.persona = persona
        self.transcript: list[dict] = []
        self.context: dict = {}
        self.brain: OfflineBrain = offline_brain(persona)  # service-advisor script for workshops, sales script for showrooms
        self.generation = 0
        self.lock = threading.Lock()
        self.language = persona["languages"]["primary"]
        self.started = time.time()
        self.last_seen = self.started
        # conversation memory (memory/store.py): who this is, what was said before, what is being recorded
        self.visitor_id = ""
        self.recall_block = ""
        self.recalled: list[dict] = []
        self.consent = False
        self.audio_dir: Path | None = None
        self.audio_files: list[str] = []
        self.pending_audio: str | None = None
        self.analysis: dict | None = None
        self.save_lock = threading.Lock()
        # service request (crm/service_request.py): has Neha asked "bhej doon?", and what was filed
        self.sr_pending = False
        self.form_sent = False   # the on-screen request form was opened in the card (once per conversation)
        self.booking = False     # the customer asked to book: details are collected from here on (before: explain + ask which service)
        self.site_form_opened = False   # the website's own booking form was opened for this customer
        self.asked_which = False        # Neha asked "kis cheez ki servicing?": the next service named is the choice
        self.chosen: dict | None = None  # the service the customer chose (its page is open, model/registration asked)
        self.bk: dict = {}               # details the step machine captured itself (phone, name)
        self.asked_name = False
        self.bk_wanted = False           # the customer asked to book or gave a booking detail: a service named next books
        # 2026-11-25 owner: explain the service + price, answer every question, and only when the customer shows
        # interest in booking ask model + registration. `interested` = that moment has come.
        self.interested = False
        self.paused = False              # the customer put the booking aside ("number nahi dena", "bye"): no step asks
        self.phone_miss = 0              # turns in a row at the mobile step with no usable number (STT garbage)
        self.phone_part = ""             # digits of a partly heard mobile number, completed by the next turn
        self.crm_early = False           # the lead went to Bitrix24 at booking time (the end-of-call push updates it)
        self.site_fill: dict | None = None   # values for the website's own booking form (crm/site_form.py)
        self.nav_opened: set[str] = set()     # service pages already opened for a booking request (once each)
        # knowledge prefetch: /stt starts retrieval for the transcript it just produced, so /chat for the same
        # text finds the passages ready instead of spending 30-300 ms on the kb call in the critical path
        self.kb_prefetch: dict | None = None   # {"text", "done": Event, "result": (block, hits)}
        self.tts_provider: str | None = None   # the conversation's one voice, locked at /session
        self.service_request: dict | None = None

    def messages(self, extra: str = "") -> list[dict]:
        ctx = json.dumps(self.context, ensure_ascii=False) if self.context else "{}"
        if self.recall_block:
            extra = self.recall_block + ("\n\n" + extra if extra else "")
        keep = MAX_TURNS_KEPT
        if PROMPT_STYLE == "compact":   # a model fine-tuned on training/acr_sft learned the long rules; send what it saw
            system = build_compact_prompt(self.persona, self.language) + ("\n\n" + extra if extra else "")
        elif self.persona.get("toyota") and TOYOTA_LEAN_PROMPT:
            # LATENCY 2026-12-07 speed pass: ~15 k -> ~5 k chars; the car being talked about in full, the rest one line each
            last_user = next((t.get("text", "") for t in reversed(self.transcript) if t.get("role") == "user"), "")
            page = ((self.context or {}).get("page") or {}).get("title") or ""
            system = build_toyota_prompt(self.persona, self.language, extra=extra, facts=toyota.prompt_facts(self, last_user),
                                         page=page)
            keep = min(keep, TOYOTA_TURNS_KEPT)
        else:
            system = build_system_prompt(self.persona, self.language, extra=extra).replace("{SESSION_CONTEXT}", ctx)
        history = [{"role": t["role"], "content": _without_bridge(t)} for t in self.transcript[-keep:]]
        return [{"role": "system", "content": system}] + history

    def kb_quick(self, query: str, first_wait: float) -> bool:
        """LATENCY 2026-12-01 (e2e bench): True when this turn's lookup is back within `first_wait` (knowledge() then
        returns it at once). False: it is left running (self.kb_late) and the turn's fixed answers (a service's
        explanation, a guardrail line, a booking step) go on without passages instead of waiting the slow tail (p90
        1.6 s on a busy box); only a turn that goes to the model waits for the rest (knowledge_late)."""
        self.kb_late = None
        if type(self).knowledge is not _SESSION_KNOWLEDGE or not (self.persona.get("knowledge") or {}).get("website_id"):
            return True                                 # (a test's stubbed lookup answers at once)
        pre = self.kb_prefetch
        if not pre or pre["text"] != query.strip().lower():
            self.prefetch_knowledge(query)              # a rewritten question: its own lookup, in the background
            pre = self.kb_prefetch
        if not pre:
            return True
        left = KB_LIVE_WAIT_S - (time.monotonic() - pre["t"])
        if pre["done"].wait(max(0.0, min(first_wait, left))) or left <= first_wait:
            return True
        self.kb_late = query
        return False

    def knowledge(self, query: str) -> tuple[str, list[dict]]:
        """Retrieve website facts for this turn (persona.knowledge decides if/where). Fail-soft.
        Uses the /stt prefetch when it was started for exactly this text."""
        kcfg = self.persona.get("knowledge") or {}
        wid = kcfg.get("website_id")
        if not wid:
            return "", []
        pre = self.kb_prefetch
        if pre and pre["text"] == query.strip().lower():
            # waited from when the lookup STARTED (the /stt prefetch or the start of /chat), and never a second full
            # lookup after a timed-out one: that used to cost up to 2 x 2.5 s before the model could start
            pre["done"].wait(max(0.0, KB_LIVE_WAIT_S - (time.monotonic() - pre["t"])))
            self.kb_prefetch = None
            if pre.get("result") is not None:
                return pre["result"]
            if not pre["done"].is_set() or pre.get("failed"):
                return knowledge_block([], self.persona.get("company", "the company")), []
        hits = retrieve(wid, self.kb_query(query), k=int(kcfg.get("top_k", 5)), min_score=kcfg.get("min_score"))
        return llm_kb_block(hits, self.persona), hits

    def kb_query(self, text: str) -> str:
        """The KB query: a follow-up that names no car carries the car being talked about ("on road kitne ki padegi?"
        -> "Fortuner: on road kitne ki padegi?"), so the KB's model filter keeps that car's own passages (KB eval 2026-12-04)."""
        try:
            if toyota.find_models(text):
                return text
            lm = (getattr(self, "tg", None) or {}).get("last_models") or []
            if lm:
                return f"{toyota.short_name(lm[0])}: {text}"
        except Exception:  # noqa: BLE001
            pass
        return text

    def knowledge_late(self) -> tuple[str, list[dict]] | None:
        """The lookup knowledge(first_wait=...) left running: waited for now (up to KB_LIVE_WAIT_S from its start).
        None when nothing was left running."""
        q = getattr(self, "kb_late", None)
        if not q:
            return None
        self.kb_late = None
        return self.knowledge(q)

    def prefetch_knowledge(self, text: str) -> None:
        """Start retrieval for `text` in the background (called by /stt as soon as the transcript exists)."""
        if not (self.persona.get("knowledge") or {}).get("website_id") or not text.strip():
            return
        cur = self.kb_prefetch
        if cur and cur["text"] == text.strip().lower():
            return                                  # /stt already started this exact lookup
        job = {"text": text.strip().lower(), "done": threading.Event(), "result": None, "t": time.monotonic()}
        self.kb_prefetch = job

        def run() -> None:
            try:
                kcfg = self.persona.get("knowledge") or {}
                hits = retrieve(kcfg["website_id"], self.kb_query(text), k=int(kcfg.get("top_k", 5)), min_score=kcfg.get("min_score"))
                job["result"] = (llm_kb_block(hits, self.persona), hits)
            except Exception:  # noqa: BLE001  (fail-soft)
                job["result"] = None
                job["failed"] = True
            finally:
                job["done"].set()

        threading.Thread(target=run, daemon=True, name="kb-prefetch").start()


_SESSION_KNOWLEDGE = Session.knowledge   # the real lookup (Session.kb_quick: a replaced one answers at once)
SESSIONS: dict[str, Session] = {}
SESSIONS_LOCK = threading.Lock()

TTS_CACHE: dict[str, bytes] = {}
# Clips (and their lip cues) also go to disk: a sentence synthesized once is instant for every later customer, also
# after a restart (fresh Edge synthesis costs 1.1-3.3 s, measured 2026-11-24). human_bot/data is private + git-ignored.
# One cache folder per main voice: after switching Edge -> ElevenLabs the old Edge clips must not keep playing.
from llm import client as _tts_client  # noqa: E402  (the chain's default depends on the keys: openai,edge with an OpenAI key)
_TTS_MAIN = _tts_client.TTS_CHAIN[0] if _tts_client.TTS_CHAIN else "edge"
TTS_DISK = HERE.parent / "data" / ("tts_cache" if _TTS_MAIN == "edge" else f"tts_cache_{_TTS_MAIN}")
TTS_DISK_ON = os.getenv("HUMAN_BOT_TTS_DISK", "1").lower() not in ("0", "false", "no", "off")


def _disk_name(key: str) -> Path:
    import hashlib
    return TTS_DISK / hashlib.sha1(key.encode("utf-8")).hexdigest()


def _disk_put(key: str, audio: bytes, cues: list, words: list | None = None) -> None:
    if not TTS_DISK_ON or not audio:
        return
    try:
        TTS_DISK.mkdir(parents=True, exist_ok=True)
        base = _disk_name(key)
        # unique per writer: 4010 / test servers share this folder and warm the same clips at once; with one shared
        # ".tmp" name Windows refused the rename (WinError 32) and the clip was never stored (VOICE-DEBUG 2026-11-30)
        tag = f".{os.getpid()}.{threading.get_ident()}.tmp"

        def put(data: bytes, ext: str) -> None:
            tmp = base.with_suffix(ext + tag)
            tmp.write_bytes(data)
            try:
                tmp.replace(base.with_suffix(ext))
            except OSError:
                # another writer is replacing the same clip right now (Windows: WinError 5/32): theirs is the same audio
                tmp.unlink(missing_ok=True)
                if not base.with_suffix(ext).exists():
                    raise

        put(audio, ".mp3")
        meta = {"key": key, "cues": cues}
        if words:   # Edge word timing: avatar v2 builds its finer viseme timeline from it (llm/visemes_v2.py)
            meta["words"] = [[round(s, 3), round(d, 3), w] for s, d, w in words]
        put(json.dumps(meta, ensure_ascii=False).encode("utf-8"), ".json")
    except OSError as ex:
        print(f"[tts] disk cache write failed: {ex}", file=sys.stderr)


def first_clip_ready(text: str, voice: str | None, emotion: str = "neutral") -> bool:
    """True when this sentence's clip (in the conversation's voice) is cached or already streaming audio, i.e. /tts
    will answer in milliseconds. False = a fresh synthesis (~1 s to the first byte with OpenAI)."""
    text = DEVA_TWIN.get(text, text)            # a Devanagari reply is spoken from its Roman twin (tts_job)
    key = tts_key(text, voice, emotion)
    with TTS_LOCK:
        if TTS_CACHE.get(key):
            return True
        job = TTS_INFLIGHT.get(key)
    if job is not None and job.first_ms is not None:
        return True
    return bool(tts_cached(key))


def tts_cached(key: str) -> bytes | None:
    """A finished clip from memory, else from disk (then kept in memory too); None when it was never made."""
    neha = _neha_clip(key)
    if neha:
        return neha
    hit = TTS_CACHE.get(key)
    if hit or not TTS_DISK_ON:
        return hit
    base = _disk_name(key)
    try:
        audio = base.with_suffix(".mp3").read_bytes()
    except OSError:
        return None
    try:
        meta = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
        if meta.get("key") == key:
            TTS_CUES[key] = meta.get("cues") or []
            if meta.get("words"):
                TTS_WORDS[key] = [(float(s), float(d), str(w)) for s, d, w in meta["words"]]
    except (OSError, ValueError):
        pass
    with TTS_LOCK:
        while len(TTS_CACHE) >= TTS_CACHE_MAX:
            TTS_CACHE.pop(next(iter(TTS_CACHE)))
        TTS_CACHE[key] = audio
    return audio
# RLock, not Lock (2026-11-26): cached_clip, /tts and tts_get_or_make call tts_cached() while holding it, and
# tts_cached() takes it again on a disk hit; with a plain Lock a fresh process (empty memory cache, warm disk
# cache: every restart / Render wake-up) deadlocked its first sessions
TTS_LOCK = threading.RLock()
TTS_LAST: dict[str, str] = {}
TTS_INFLIGHT: dict[str, "TtsJob"] = {}   # key -> synthesis in progress (chunks appear as Edge sends them)
# 400 was FIFO by insertion, so the start-up warm set (backchannels, openers, fast answers) was the first to go
# once a few hundred sentences were spoken. ~20-30 KB a clip: 2000 clips ~ 50 MB. Hits move to the back (LRU).
TTS_CACHE_MAX = int(os.getenv("HUMAN_BOT_TTS_CACHE_MAX", "2000"))

# --------------------------------------------------------------------------- chat response cache
# Exact-match cache for customer questions served by the LLM. The first time a
# question is asked it hits the model; every repeat is answered from RAM with zero
# network latency. Keyed by normalised user text (the session matters little for
# short questions like "AC service kitna hai?" or "Namaste").
_CHAT_CACHE: dict[str, tuple[float, str]] = {}
_CHAT_CACHE_TTL = 3600.0


def _chat_cache_key(text: str) -> str:
    """LATENCY 2026-12-04: the reply cache's key is the question with case, punctuation and spacing folded, so
    "Roadside assistance milti hai?" and "roadside assistance milti hai" are one entry (was: exact lower-case text)."""
    import unicodedata  # noqa: PLC0415
    t = unicodedata.normalize("NFKC", text or "").lower()
    return " ".join(re.sub(r"[\s?.!,;:'\"।|()\-]+", " ", t).split())


def _chat_cache_get(text: str) -> str | None:
    key = _chat_cache_key(text)
    rec = _CHAT_CACHE.get(key)
    if not rec:
        return None
    ts, reply = rec
    if time.time() - ts > _CHAT_CACHE_TTL:
        _CHAT_CACHE.pop(key, None)
        return None
    return reply


_CACHE_UNSAFE = re.compile(r"\d|[०-९]")
_CACHE_NON_ANSWER = re.compile(r"pata nahi|nahi pata|mera area nahi|samajh nahi|network|dobara bol|phir se bol|"
                               r"don'?t know|not sure|outside what i can|say that again|पता नहीं|समझ नहीं", re.I)


def chat_cacheable(user_text: str, reply: str | None = None, in_request: bool = False, names: tuple = ()) -> bool:
    """The reply cache is shared by EVERY session and ignores the conversation, so only a context-free question
    may use it (2026-11-05: "haa" served one customer's read-back, name and phone number to the next caller).
    Short answers (haa / ok / nahi / a name / a number) mean something only in context; digits and the
    customer's name are personal data; a service request in progress is always that customer's own."""
    if in_request:
        return False
    if fastpath.is_follow_up(user_text):   # "kitne din mein mil jayegi gaadi": means something only in its thread
        return False
    words = re.findall(r"\w+", user_text or "")
    if len(words) < 3 or _CACHE_UNSAFE.search(user_text or ""):
        return False
    if reply is not None:
        if _CACHE_UNSAFE.search(reply):
            return False
        if _CACHE_NON_ANSWER.search(reply):   # 2026-12-04: "pata nahi" / "mera area nahi" / "network slow" is not replayed
            return False
        low = reply.lower()
        if any(n and len(n) > 1 and n.lower() in low for n in names):
            return False
    return True


def _chat_cache_put(text: str, reply: str) -> None:
    key = _chat_cache_key(text)
    if len(key) > 200:
        return
    _CHAT_CACHE[key] = (time.time(), reply)


# One voice per conversation (llm/client.py tts_session_provider): /session locks the TTS provider for the call and
# every clip of that call is made, cached and looked up under it. The request handlers set the lock for their thread
# (_chat, /session, /lead) so the many helpers below need no extra argument; /tts gets it as ?p= from the card.
_TTS_CTX = threading.local()


def tts_voice_label(provider: str) -> str:
    c = _tts_client
    if provider == "openai":
        return f"openai:{c.OPENAI_VOICE}"
    if provider == "edge":
        return f"edge:{c.EDGE_VOICE_HI if c.EDGE_ONE_VOICE else c.EDGE_VOICE_EN + '|' + c.EDGE_VOICE_HI}"
    return provider


def clip_voice_label(provider: str, voice: str | None, emotion: str, source: str) -> str:
    """provider:voice;model;instructions-hash;source for one clip (the X-TTS-Voice header). Two clips of one call must
    agree on everything but the source; the instructions hash is the same for every emotion and language now (see
    llm/client.py OPENAI_TTS_ONE_STYLE)."""
    import hashlib  # noqa: PLC0415
    c = _tts_client
    if provider == "openai":
        instr = c.openai_instructions(emotion, voice) if "gpt-4o" in c._OPENAI["model"] else ""
        return (f"openai:{c.OPENAI_VOICE};{c._OPENAI['model']};"
                f"{hashlib.sha256(instr.encode()).hexdigest()[:8]};{c.OPENAI_TTS_SPEED:g};{source}")
    if provider == "edge":
        return f"edge:{c.locked_voice(voice, 'edge') or c.EDGE_VOICE_HI};-;-;{c.EDGE_RATE};{source}"
    return f"{provider};-;-;-;{source}"


def current_tts_provider(provider: str | None = None) -> str:
    p = provider or getattr(_TTS_CTX, "provider", None)
    if p and p in _tts_client.TTS_CHAIN:
        return p
    return _tts_client.tts_effective_provider()


def tts_key(text: str, voice: str | None = None, emotion: str = "neutral", provider: str | None = None) -> str:
    """`provider`: the voice that made / will make the clip (default: the conversation's lock, else the main one or
    its sticky fallback). The voice part is the one that provider really uses (Edge: one voice for every language)."""
    p = current_tts_provider(provider)
    v = _tts_client.locked_voice(voice, p)
    if p == "openai" and _tts_client.OPENAI_TTS_ONE_STYLE:
        emotion = "neutral"   # one delivery for every emotion (llm/client.py OPENAI_TTS_ONE_STYLE): the neutral clip is it
    return f"{v or 'default'}|{emotion or 'neutral'}|{tts_cache_profile(p)}|{text}"


def _tts_text_from_key(key: str) -> str:
    return key.split("|", 3)[-1]


_ASKS_PHONE = re.compile(r"\b(mobile|phone|number|contact)\b|नंबर|मोबाइल", re.I)


def _stt_prompt_for(s) -> str | None:
    """Whisper hint for this turn: a digits sample right after Neha asked for the mobile number, else the default."""
    try:
        last = next((t.get("text", "") for t in reversed(s.transcript) if t.get("role") == "assistant"), "") if s else ""
    except Exception:  # noqa: BLE001
        return None
    if last and _ASKS_PHONE.search(last) and not REG_ASK_RE.search(last):
        from llm.client import STT_PROMPT_PHONE  # noqa: PLC0415
        return STT_PROMPT_PHONE
    return None


REG_ASK_RE = re.compile(r"\b(registration|gaadi\s+ka\s+number|car\s+ka\s+(?:model\s+aur\s+)?number|car\s+number)\b", re.I)

# Streaming STT (LATENCY 2026-12-03, llm/rt_stt.py): one OpenAI realtime transcription socket per live conversation.
# HUMAN_BOT_STT_STREAM=0 turns it off; the card then posts every turn to /stt as before.
from llm import rt_stt  # noqa: E402
from llm.client import OPENAI_KEY as _RT_OPENAI_KEY, OPENAI_BASE as _RT_OPENAI_BASE, STT_PROMPT as _RT_STT_PROMPT  # noqa: E402
from llm.client import _STT_NOISE as _STT_NOISE_RT, _echoes_phone_sample as _rt_echoes_phone_sample  # noqa: E402
from llm.client import _wrong_script as _rt_wrong_script, _echoes_prompt as _rt_echoes_prompt  # noqa: E402

_RT_LOCK = threading.Lock()
_RT_STREAMS: dict = {}                                     # session id -> rt_stt.Relay
RT_MAX_STREAMS = int(os.getenv("HUMAN_BOT_RT_STT_MAX_STREAMS", "40"))
RT_IDLE_S = float(os.getenv("HUMAN_BOT_RT_STT_IDLE_S", "75"))


def _rt_prompt_run(text: str, prompt: str | None) -> bool:
    """Unfinished streamed words with 4+ consecutive words of the prompt in them: the start of a prompt echo
    (2026-12-03 test: a 0.3 s "haan" streamed "Haan, meri gaadi ki service karwani ..." and the turn was sent with it).
    Only early words are held back: the exact transcript (and its own echo check) still decides the turn."""
    from llm.client import _norm  # noqa: PLC0415
    w = _norm(text).split()[:-1]                   # the last word may still be growing
    ps = [f" {_norm(p)} " for p in {prompt or _RT_STT_PROMPT, _RT_STT_PROMPT} if p]
    return any(f" {' '.join(w[i:i + 4])} " in p for i in range(len(w) - 3) for p in ps)


def _rt_key() -> str:
    return _RT_OPENAI_KEY or ""


def _stt_stream_on() -> bool:
    return rt_stt.STREAM_ON and bool(_rt_key()) and _RT_OPENAI_BASE.startswith("https://api.openai.com")


def _neha_status() -> dict:
    try:
        from llm import neha_clips
        return neha_clips.status()
    except Exception as ex:  # noqa: BLE001
        return {"on": False, "error": str(ex)[:120]}


def _neha_clip(key: str) -> bytes | None:
    """Neha's cloned-voice clip (llm/neha_clips.py) for a sentence that has one; it wins over any Edge clip.
    No word timing comes with it, so its lip cues are cleared and the card follows the loudness instead."""
    try:
        from llm import neha_clips
        audio = neha_clips.clip(_tts_text_from_key(key))
    except Exception:  # noqa: BLE001 - Edge speaks it
        return None
    if audio and TTS_CUES.get(key):
        TTS_CUES[key] = []
        TTS_WORDS.pop(key, None)
    return audio


TTS_CUES: dict[str, list[dict]] = {}   # tts_key -> [{"s": start_s, "e": end_s, "v": Rhubarb letter}] for the card's lips
TTS_WORDS: dict[str, list[tuple[float, float, str]]] = {}   # tts_key -> Edge word boundaries (avatar v2 visemes)
# Avatar v2 (tran_moment/avatar_v2: viseme reference pack + crossfading runtime) as the card's default. Off: the card
# uses v1 unless the page asks for ?avatar=v2. /tts_cues adds the v2 timeline when on or when asked with &v2=1.
AVATAR_V2 = os.getenv("HUMAN_BOT_AVATAR_V2", "0").lower() in ("1", "true", "yes", "on")
AVATAR_V2_DIR = FACE_DIR / "avatar_v2" / "pack"
# Half-body card (face/halfbody, 2026-12-04): HUMAN_BOT_BODY=half makes ?body=half the card's default (?body=full opts out).
# Off by default until the owner approves the plate.
BODY_DEFAULT = (os.getenv("HUMAN_BOT_BODY") or "").strip().lower()
# Card look (owner 2026-12-12): HUMAN_BOT_UI=split = the light card with the video on top and the chat under it, plus the
# page's "Ask Neha" board (web/split_ui.css, split_ui.js, widget.js). ?ui=classic shows the old full-video card.
UI_DEFAULT = "split" if (os.getenv("HUMAN_BOT_UI") or "").strip().lower() == "split" else ""
# The card's default face (2026-12-07 owner "website bubble pe run kro"): HUMAN_BOT_AVATAR_DEFAULT=th makes the TalkingHead
# TEST avatar (?avatar=th) what the site bubble opens; a page's own ?avatar= still wins. Letters/digits only.
AVATAR_DEFAULT = re.sub(r"[^a-z0-9]", "", (os.getenv("HUMAN_BOT_AVATAR_DEFAULT") or "").strip().lower())[:12]
# Speech-to-speech by default (2026-12-08 owner "speech to speech open ai model, apply on 4001"): HUMAN_BOT_S2S=1 makes
# ?s2s=1 the card's default (web/s2s.js: OpenAI Realtime over WebRTC, facts through /rt/tool); ?s2s=0 opts out and any
# mint / connect failure falls back to the chained STT -> /chat -> TTS card silently.
S2S_DEFAULT = (os.getenv("HUMAN_BOT_S2S", "1") or "1").strip() in ("1", "true", "on", "yes")
# Blink budget defaults for the card (embed.html blinkPolicy, 2026-12-05): "rate=16,idle=12,gap=2.5,emph=0.18,dbl=0.05"
# (speaking / quiet blinks per minute, min gap s, slow-closure share, double-blink share); ?blinkrate= etc. override.
BLINK_DEFAULT = re.sub(r"[^a-z0-9=.,]", "", (os.getenv("HUMAN_BOT_BLINK") or "").strip().lower())


def viseme_v2(key: str, cues: list[dict]) -> list[dict]:
    """15-viseme timeline (llm/visemes_v2.py) from the clip's word timing; from the v1 letters when that is gone."""
    try:
        from llm import visemes_v2
        words = TTS_WORDS.get(key)
        return visemes_v2.timeline(words) if words else visemes_v2.from_v1(cues)
    except Exception:  # noqa: BLE001 - the card falls back to the v1 letters
        return []
# letter -> Rhubarb mouth letter (A closed, B teeth, C open, D wide, F pucker, G f/v, H l, X rest); same map as
# tran_moment/synth_talk_clips.py so the live card and the rendered clips move their lips the same way
_LETTER_VISEME = {"a": "C", "e": "B", "i": "D", "o": "F", "u": "G", "m": "A", "b": "A", "p": "A", "f": "G", "v": "G",
                  "l": "H", "w": "F", "y": "D", "s": "B", "z": "B", "t": "B", "d": "B", "n": "B", "r": "B", "k": "C",
                  "g": "C", "h": "C", "j": "B", "c": "B"}


def _mouth_map() -> dict:
    """cue letter -> puppet mouth image (O.png for round vowels, FV.png for f/v; both were unused before)"""
    try:
        from llm.visemes import MOUTH_MAP
        return MOUTH_MAP
    except Exception:  # noqa: BLE001
        return {"A": "closed.png", "B": "E.png", "C": "A.png", "D": "I.png", "E": "E.png", "F": "U.png", "G": "U.png",
                "H": "L.png", "X": "X.png"}


def viseme_cues(text: str, words: list[tuple[float, float, str]]) -> list[dict]:
    """Lip-shape timeline for a clip from Edge's word boundaries: the letters of each (Roman) word are spread over
    that word's time, rests (X) fill the pauses, micro-cues and repeats merge so the mouth does not flicker.
    Returns [] when the provider gave no word timing (the card then falls back to the loudness analyser)."""
    if not words:
        return []
    try:                                     # phoneme-level aligner on Edge's own spoken words (llm/visemes.py)
        from llm import visemes
        return [{"s": c["s"], "e": c["e"], "v": c["v"]} for c in visemes.cues(words)]
    except Exception:  # noqa: BLE001 - keep the old letter spread as a fallback
        pass
    roman = re.findall(r"[A-Za-z]+", text)
    cues: list[dict] = []
    t_prev = 0.0
    for i, (start, dur, _spoken) in enumerate(words):
        if start - t_prev > 0.12:
            cues.append({"s": round(t_prev, 3), "e": round(start, 3), "v": "X"})
        letters = [c for c in (roman[i] if i < len(roman) else "a").lower() if c.isalpha()] or ["a"]
        keep: list[str] = []
        for c in letters:                               # consonant clusters collapse to their first consonant
            if c in "aeiou" or not keep or keep[-1] in "aeiou":
                keep.append(c)
        step = max(dur, 0.08) / len(keep)
        for k, c in enumerate(keep):
            cues.append({"s": round(start + k * step, 3), "e": round(start + (k + 1) * step, 3), "v": _LETTER_VISEME.get(c, "B")})
        t_prev = start + max(dur, 0.08)
    cues.append({"s": round(t_prev, 3), "e": round(t_prev + 0.3, 3), "v": "X"})
    merged: list[dict] = []
    for c in cues:
        if merged and ((c["e"] - c["s"]) < 0.09 or merged[-1]["v"] == c["v"]):
            merged[-1]["e"] = c["e"]
        else:
            merged.append(dict(c))
    return merged


# Edge pads every clip: ~0.25 s of silence before the first word and 0.9-1.3 s after the last (measured
# 2026-11-24 with ffmpeg silencedetect on 16 clips; "haan ji" is 1.87 s of which 0.55 s is voice). Played
# back to back that is ~1.2 s of dead air at every sentence boundary. Edge's MP3 (24 kHz, 48 kbit/s, mono)
# is a run of fixed 144-byte frames of 24 ms, so trimming is a byte slice on frame boundaries, guided by
# the WordBoundary times Edge already sends. Anything that is not that exact format is returned untouched.
_EDGE_FRAME, _EDGE_FRAME_S = 144, 0.024
TTS_LEAD_KEEP_S = float(os.getenv("HUMAN_BOT_TTS_LEAD_KEEP_S", "0.06"))
TTS_TAIL_KEEP_S = float(os.getenv("HUMAN_BOT_TTS_TAIL_KEEP_S", "0.18"))


def trim_edge_silence(audio: bytes, words: list) -> tuple[bytes, float]:
    """(trimmed audio, seconds cut from the front). Needs word times; keeps a small margin on both sides."""
    n = len(audio) // _EDGE_FRAME
    if not words or n < 4 or len(audio) % _EDGE_FRAME:
        return audio, 0.0
    for i in range(0, len(audio), _EDGE_FRAME):          # every frame must be a 144-byte MPEG-2 L3 frame
        if audio[i] != 0xFF or audio[i + 1] & 0xE0 != 0xE0 or (audio[i + 2] >> 1) & 1:
            return audio, 0.0
    first = min(s for s, _d, _w in words)
    last = max(s + d for s, d, _w in words)
    # one extra frame at the front: the first kept frame may borrow bits (bit reservoir) from the one before
    lead_f = max(0, int((first - TTS_LEAD_KEEP_S) / _EDGE_FRAME_S) - 1)
    tail_f = min(n, int((last + TTS_TAIL_KEEP_S) / _EDGE_FRAME_S) + 1)
    if tail_f - lead_f < 4:
        return audio, 0.0
    return audio[lead_f * _EDGE_FRAME: tail_f * _EDGE_FRAME], lead_f * _EDGE_FRAME_S


_TAIL_HOLD = _EDGE_FRAME * 50   # ~1.2 s of Edge MP3 (Edge's tail padding is 0.9-1.3 s, trim keeps 0.18 s)


# LATENCY 2026-12-05 (voice path): a live OpenAI clip streams as WAV (llm/client.py OPENAI_TTS_LIVE_FMT, ~250-300 ms
# earlier first audio than MP3). OpenAI's streaming header says 0xFFFFFFFF for both sizes; the finished clip gets the
# real sizes before it is cached, and is turned back into MP3 (128 kbit/s, 24 kHz mono, as OpenAI's own) in the
# background when ffmpeg is on the PATH, so the memory / disk cache stays ~4x smaller. Without ffmpeg the WAV is kept.
def wav_finalize(audio: bytes) -> bytes:
    """A streamed RIFF/WAVE clip with its RIFF and data sizes set to the real ones; anything else unchanged."""
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return audio
    import struct  # noqa: PLC0415
    i = 12
    while i + 8 <= len(audio):                       # walk the chunks to "data" (OpenAI: fmt at 12, data at 36)
        cid, size = audio[i:i + 4], struct.unpack("<I", audio[i + 4:i + 8])[0]
        if cid == b"data":
            n = len(audio) - (i + 8)
            n -= n % 2                               # whole 16-bit samples only
            return audio[:4] + struct.pack("<I", i + n) + audio[8:i + 4] + struct.pack("<I", n) + audio[i + 8:i + 8 + n]
        i += 8 + size + (size & 1)
    return audio


TTS_WAV_TO_MP3 = os.getenv("HUMAN_BOT_TTS_WAV_TO_MP3", "1").lower() not in ("0", "false", "no", "off")


def _ffmpeg() -> str | None:
    import shutil  # noqa: PLC0415
    return shutil.which("ffmpeg") if TTS_WAV_TO_MP3 else None


def wav_to_mp3(wav: bytes, timeout_s: float = 20.0) -> bytes | None:
    """MP3 of a WAV clip via ffmpeg (None without ffmpeg or on any failure: the caller keeps the WAV)."""
    exe = _ffmpeg()
    if not exe:
        return None
    import subprocess  # noqa: PLC0415
    try:
        p = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-f", "wav", "-i", "pipe:0", "-codec:a", "libmp3lame",
                            "-b:a", "128k", "-ar", "24000", "-ac", "1", "-id3v2_version", "0", "-write_xing", "0", "-f", "mp3",
                            "pipe:1"], input=wav, capture_output=True, timeout=timeout_s,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                           | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    out = p.stdout
    return out if p.returncode == 0 and len(out) > 400 and out[0] == 0xFF else None


# ONE VOICE 2026-12-05 (owner: "voice kabhi kabhi change ho raha hai"): gpt-4o-mini-tts renders every clip on its own and
# now and then reads one a lot higher or lower than her usual voice (bench/voice_consist: 16 of 55 clips of a call more
# than 8 % off her median pitch, 11 of them the short cached fillers heard in every call; those were re-rendered and
# picked by pitch + speaker similarity, bench/latency/filler_*.py). A live clip is already playing when it is complete,
# but an off-pitch one is not KEPT: it is dropped from the cache, so a repeat of the sentence is rendered again instead
# of replaying the odd one for every later customer. Reference: marin's median F0 over long approved sentences.
TTS_F0_REF = float(os.getenv("HUMAN_BOT_TTS_F0_REF", "195"))
TTS_F0_TOL = float(os.getenv("HUMAN_BOT_TTS_F0_TOL", "0.12"))     # 0 = off


def pcm_f0_median(pcm: bytes, sr: int = 24000) -> float | None:
    """Median pitch (Hz) of 16-bit mono PCM: 8 kHz, 40 ms frames, autocorrelation over 120-400 Hz on voiced frames."""
    import numpy as np  # noqa: PLC0415
    x = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32) / 32768.0
    k = max(1, sr // 8000)
    x = x[: len(x) - len(x) % k].reshape(-1, k).mean(1)          # crude low-pass + decimate to ~8 kHz
    fs, f, hop = sr / k, 320, 160
    if len(x) < f + 80:
        return None
    lo, hi = int(fs / 400), int(fs / 120)
    n = (len(x) - f - hi) // hop
    if n < 3:
        return None
    idx = np.arange(n)[:, None] * hop + np.arange(f)[None, :]
    fr = x[idx] * np.hanning(f)[None, :]
    e = np.sqrt((fr ** 2).mean(1))
    keep = e > max(0.01, 0.1 * np.percentile(e, 95))
    if keep.sum() < 3:
        return None
    fr, starts = fr[keep], (np.arange(n) * hop)[keep]
    ac0 = (fr ** 2).sum(1)
    lags = np.arange(lo, hi)
    ac = np.empty((len(fr), len(lags)), dtype=np.float32)
    for b in range(0, len(fr), 48):                               # (frames, lags, f) in blocks: a few MB at most
        seg = x[starts[b:b + 48, None, None] + lags[None, :, None] + np.arange(f)[None, None, :]]
        ac[b:b + 48] = (seg * fr[b:b + 48, None, :]).sum(2)
    best = ac.argmax(1)
    good = ac[np.arange(len(best)), best] / np.maximum(ac0, 1e-9) > 0.45
    if good.sum() < 3:
        return None
    return float(np.median(fs / lags[best[good]]))


def wav_pitch_off(wav: bytes) -> bool:
    """True when a finished OpenAI clip's (WAV, or MP3 when ffmpeg can decode it) median pitch is more than TTS_F0_TOL
    off the voice's reference. Unknown (no ffmpeg, too short, unvoiced): False."""
    if TTS_F0_TOL <= 0 or len(wav) < 4000:
        return False
    try:
        pcm = wav[44:] if wav[:4] == b"RIFF" else mp3_to_pcm(wav)
        # >= 1 s of audio: on shorter clips two pitch estimators disagree by up to 40 % (bench/voice_consist/fillers);
        # the short fixed clips are picked once instead (bench/latency/filler_*.py)
        f0 = pcm_f0_median(pcm) if pcm and len(pcm) >= 48000 else None
    except Exception:  # noqa: BLE001 - a check, never a failure
        return False
    return f0 is not None and abs(f0 / TTS_F0_REF - 1) > TTS_F0_TOL


def mp3_to_pcm(mp3: bytes, timeout_s: float = 20.0) -> bytes | None:
    """24 kHz 16-bit mono PCM of an MP3 clip via ffmpeg; None without ffmpeg or on failure."""
    exe = _ffmpeg()
    if not exe:
        return None
    import subprocess  # noqa: PLC0415
    try:
        p = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-f", "mp3", "-i", "pipe:0", "-f", "s16le", "-ac", "1",
                            "-ar", "24000", "pipe:1"], input=mp3, capture_output=True, timeout=timeout_s,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                           | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 and p.stdout else None


def _clip_to_cache(skey: str, audio: bytes, cues: list, words: list) -> None:
    """Background, for every finished OpenAI clip: an off-pitch clip is dropped from the cache (the next request renders
    the sentence again); a good one goes to disk, a WAV one as MP3 again (also in memory, if it is still the entry)."""
    if wav_pitch_off(audio):
        with TTS_LOCK:
            if TTS_CACHE.get(skey) is audio:
                TTS_CACHE.pop(skey, None)
        print(f"[tts] off-pitch clip not cached: {_tts_text_from_key(skey)[:60]!r}", file=sys.stderr, flush=True)
        return
    mp3 = wav_to_mp3(audio) if audio[:4] == b"RIFF" else None
    if mp3:
        with TTS_LOCK:
            if TTS_CACHE.get(skey) is audio:
                TTS_CACHE[skey] = mp3
    _disk_put(skey, mp3 or audio, cues, words)


class TtsJob:
    """One synthesis. Readers can stream the chunks while the producer thread is still receiving them,
    so /tts starts sending audio ~1 s after the request instead of after the whole clip (1.5-4.6 s)."""

    def __init__(self, text: str, voice: str | None, emotion: str = "neutral", provider: str | None = None) -> None:
        self.text, self.voice, self.emotion = text, voice, emotion
        self.provider = current_tts_provider(provider)   # the conversation's voice: this job never uses another
        self.t0 = time.perf_counter()
        self.first_ms: int | None = None                 # time to the first audio byte (per-turn timing log)
        self.chunks: list[bytes] = []
        self.words: list[tuple[float, float, str]] = []   # Edge WordBoundary events (start_s, dur_s, word)
        self.info: dict = {}                 # {"provider": who spoke}: set before the first chunk arrives
        # made by a cache warm-up thread (tts-warm / fast-warm / flow-warm): yields to live calls, and a failure
        # there never switches the live calls to the fallback voice (llm/client.py synthesize_stream)
        if threading.current_thread().name.endswith("-warm"):
            self.info["background"] = True
        else:
            self.info["live_fmt"] = True     # someone waits for it: OpenAI streams WAV (llm/client.py openai_wire_fmt)
        self.done = False
        self.error: str | None = None
        self.end: int | None = None          # byte offset in the raw stream where the trimmed clip ends
        self.cv = threading.Condition()

    def run(self) -> None:
        key = tts_key(self.text, self.voice, self.emotion, provider=self.provider)
        try:
            for chunk in synthesize_stream(self.text, self.voice, emotion=self.emotion, words=self.words, info=self.info,
                                           provider=self.provider):
                if self.first_ms is None:
                    self.first_ms = int((time.perf_counter() - self.t0) * 1000)
                with self.cv:
                    self.chunks.append(chunk)
                    self.cv.notify_all()
            raw = b"".join(self.chunks)
            audio, lead = trim_edge_silence(raw, self.words)
            # where the trimmed clip ends in the raw stream (stream() stops there; the lead stays, it was sent)
            self.end = (round(lead / _EDGE_FRAME_S) * _EDGE_FRAME + len(audio)) if audio is not raw else None
            if lead:   # cues are built from word times: shift them by what was cut from the front
                self.words[:] = [(max(0.0, s - lead), d, w) for s, d, w in self.words]
            wav = audio[:4] == b"RIFF"
            if wav:    # a live OpenAI clip streamed as WAV: real sizes in the cached copy (stream() reads self.chunks)
                audio = wav_finalize(audio)
            # Cached under the key of the voice that actually spoke: when OpenAI fell back to Edge mid-job, the
            # Edge clip must not be replayed later under OpenAI's key (one call would hear two voices).
            used = self.info.get("provider")
            skey = tts_key(self.text, self.voice, self.emotion, provider=used) if used else key
            with TTS_LOCK:
                while len(TTS_CACHE) >= TTS_CACHE_MAX:
                    TTS_CACHE.pop(next(iter(TTS_CACHE)))  # oldest first
                TTS_CACHE[skey] = audio
                while len(TTS_CUES) >= TTS_CACHE_MAX:
                    TTS_CUES.pop(next(iter(TTS_CUES)))
                TTS_CUES[skey] = viseme_cues(self.text, self.words)   # [] without word timing (OpenAI): loudness lips
                while len(TTS_WORDS) >= TTS_CACHE_MAX:
                    TTS_WORDS.pop(next(iter(TTS_WORDS)))
                TTS_WORDS[skey] = list(self.words)
                if skey != key:
                    TTS_CUES[key] = []             # /tts_cues for the job's own key: answer "no timing" at once
            if wav or used == "openai":            # pitch check (+ MP3 for a WAV clip) for the cache, off the critical path
                threading.Thread(target=_clip_to_cache, args=(skey, audio, TTS_CUES.get(skey) or [], list(self.words)),
                                 daemon=True, name="tts-check").start()
            else:
                _disk_put(skey, audio, TTS_CUES.get(skey) or [], self.words)
            TTS_LAST.pop("error", None)
        except Exception as ex:  # noqa: BLE001
            self.error = str(ex)[:220]
            TTS_LAST["error"] = self.error
        finally:
            with TTS_LOCK:
                if TTS_INFLIGHT.get(key) is self:
                    TTS_INFLIGHT.pop(key, None)
            with self.cv:
                self.done = True
                self.cv.notify_all()

    def stream(self, timeout_s: float = 30.0) -> Iterator[bytes]:
        """Yield the audio in order as it arrives; raises TTSUnavailable on failure or timeout.

        The last ~1.2 s is held back until synthesis ends, then the stream stops where trim_edge_silence cut
        the cached copy: Edge pads every clip with ~1 s of silence, and played live that was ~1 s of dead air
        after each fresh sentence (2026-11-28; only the cached copy used to be trimmed)."""
        sent = 0
        deadline = time.monotonic() + timeout_s
        while True:
            with self.cv:
                # the tail hold is for Edge's padding only; OpenAI's clip ends with the voice, so it streams as is
                hold = _TAIL_HOLD if self.info.get("provider", "edge") == "edge" else 0
                while not self.done and sum(map(len, self.chunks)) - sent <= hold:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise TTSUnavailable("tts timeout")
                    self.cv.wait(left)
                data = b"".join(self.chunks)
                if self.done and self.error and sent >= len(data):
                    raise TTSUnavailable(self.error)
                limit = min(len(data), self.end if self.end is not None else len(data)) if self.done \
                    else len(data) - hold
                piece = data[sent:limit] if limit > sent else b""
                sent = max(sent, limit)
            if piece:
                yield piece
            elif self.done:
                return


# Devanagari reply -> the Roman sentence it was made from. Same words, same audio: the voice reads the Roman original
# (its clip is usually warm: fast answers / flow lines are cached in Roman), so a Hindi-script customer no longer waits
# ~1.3 s for a fresh clip of a sentence that is already cached (2026-12-01 bench: Devanagari fast answers 1.5 s vs 0.1 s).
DEVA_TWIN: "OrderedDict[str, str]" = OrderedDict()


def to_devanagari_twin(text: str) -> str:
    d = to_devanagari_mixed(text)
    if d != text and text.strip():
        DEVA_TWIN[d.strip()] = text.strip()
        while len(DEVA_TWIN) > 5000:
            DEVA_TWIN.popitem(last=False)
    return d


def tts_job(text: str, voice: str | None = None, emotion: str = "neutral", provider: str | None = None,
            race: bool = False) -> TtsJob:
    roman = DEVA_TWIN.get(text)
    if roman:
        remember_tts_text(roman)
        return tts_job(roman, voice, emotion, provider, race)
    """The job for this text: finished (from cache), already running (joined), or started now.

    The server starts a job the moment a sentence is produced (see prefetch_tts), so the card's later
    /tts request usually finds the clip ready or half done. Two callers never synthesize the same text twice.
    `provider`: the conversation's locked voice (default: the thread's lock, see current_tts_provider).
    """
    provider = current_tts_provider(provider)
    key = tts_key(text, voice, emotion, provider)
    neha = _neha_clip(key)
    if neha:
        job = TtsJob(text, voice, emotion, provider)
        job.chunks, job.done = [neha], True
        return job
    if key not in TTS_CACHE:
        tts_cached(key)                     # pulls a clip made earlier (also before a restart) off the disk
    with TTS_LOCK:
        hit = TTS_CACHE.pop(key, None)
        if hit:
            TTS_CACHE[key] = hit            # re-insert: most recently used goes last, eviction takes the front
            job = TtsJob(text, voice, emotion, provider)
            job.chunks, job.done, job.first_ms = [hit], True, 0
            return job
        job = TTS_INFLIGHT.get(key)
        if job is None:
            job = TTS_INFLIGHT[key] = TtsJob(text, voice, emotion, provider)
            if race:      # the turn's first sentence: OpenAI is asked twice, the first audio wins (client.py)
                job.info["race"] = True
            threading.Thread(target=job.run, daemon=True, name="tts-job").start()
        elif not threading.current_thread().name.endswith("-warm"):
            job.info.pop("background", None)   # a customer joined a warm-up job: live priority and the fallback voice
        return job


def tts_get_or_make(text: str, voice: str | None = None, wait_s: float = 30.0, emotion: str = "neutral",
                    provider: str | None = None) -> bytes:
    """Whole clip (cache, joined in-flight job, or a fresh synthesis)."""
    remember_tts_text(text)
    try:
        return b"".join(tts_job(text, voice, emotion, provider).stream(wait_s))
    except TTSUnavailable:
        with TTS_LOCK:
            hit = tts_cached(tts_key(text, voice, emotion, provider))
        if hit:
            return hit
        raise


# An opening interjection followed by a comma and more text: "Acha, ", "Haan ji, ", "Bilkul, ". Only matched once
# per turn, only when text follows (so a bare "Acha" sentence is left to the normal splitter).
# (?!...): the dial line keeps its "Ji bilkul," (owner 2026-12-10: "Ji bilkul, main abhi aapke liye ... dial kar rahi hoon.")
_OPENER = re.compile(r"^\s*(?!ji bilkul, main abhi aapke liye|sure, i'm dialling)((?:haan ji|ji haan|haan|acha ji|achha ji|accha ji|acha|achha|accha|ji bilkul|bilkul ji|bilkul|theek hai ji|theek hai|thik hai|dekhiye|arre|right|okay|ok|sure|yes|ji|samajh gayi|samajh gaya)[,!])\s+\S", re.I)
_OPENER_WORDS = ("haan", "ji haan", "acha", "achha", "accha", "bilkul", "theek hai", "dekhiye", "arre", "okay")
# Warm, spoken openers safe to rotate into. "hmm" is a listening cue, not something to start an answer with.
_OPENER_ROTATION = ("haan ji", "acha", "bilkul", "theek hai ji", "ji haan")


def cached_opener(opener: str, persona: dict, avoid: str | None = None) -> str:
    """The interjection as a warm clip when one exists (exact text = cache key), else as spoken.

    `avoid` is the opener of her previous turn: saying "Haan ji" again and again is the fastest way to
    sound like a script. Rotate to another warmed interjection instead; all candidates are cached at
    start-up, so this costs no first-clip latency.
    """
    bare = opener.rstrip(",!").strip()
    skip = (avoid or "").lower().strip(" ,!")
    for cand in (bare.lower(), bare.capitalize(), bare):
        if cand.lower() != skip and cached_clip(cand):
            return cand
    for bc in list(_OPENER_ROTATION) + list(_OPENER_WORDS):
        if bc.lower() not in (skip, bare.lower()) and cached_clip(bc):
            return bc
    return bare.capitalize() + "."


def prefetch_tts(texts: list[str], voice: str | None = None, emotion: str = "neutral", provider: str | None = None) -> None:
    """Start synthesis now so playback does not wait. Failures are recorded; /tts will retry.
    Every text that passes through here is one the server produced, which is what /tts may speak."""
    for t in texts:
        t = (t or "").strip()
        if t:
            remember_tts_text(t)
            tm = getattr(_TTS_CTX, "tm", None)          # the turn's timer: first sentence's time to first audio
            # LATENCY 2026-12-02: the turn's first sentence is the one the customer is waiting for (race, client.py)
            first = tm is not None and not getattr(tm, "jobs", None)
            job = tts_job(t, voice, emotion, provider, race=first)
            if tm is not None:
                tm.__dict__.setdefault("jobs", {}).setdefault(t, job)


def cached_clip(text: str, emotion: str = "neutral", provider: str | None = None) -> bytes | None:
    with TTS_LOCK:
        return tts_cached(tts_key(text, None, emotion, provider)) or tts_cached(tts_key(text, None, "neutral", provider))


BRIDGE_F0_TOL = float(os.getenv("HUMAN_BOT_THINK_BRIDGE_F0_TOL", "0.08"))   # the short fixed clips' window (filler_pick.py)
BRIDGE_TRIES = int(os.getenv("HUMAN_BOT_THINK_BRIDGE_TRIES", "4"))           # renders per line at most, while none fits


def bridge_phrases() -> list[tuple[str, str | None]]:
    """(text, voice) of every thinking-bridge line as the turn asks for it (Hinglish: the conversation voice; English:
    the English voice parameter, its own cache key)."""
    return [(t, None) for t in dict.fromkeys(BRIDGE_LINES_F + BRIDGE_LINES_M)] + [(t, EDGE_VOICE_EN) for t in BRIDGE_LINES_EN]


def clip_f0(audio: bytes) -> float | None:
    """Median pitch (Hz) of a finished clip (WAV or MP3 via ffmpeg); None when unknown."""
    try:
        pcm = audio[44:] if audio[:4] == b"RIFF" else mp3_to_pcm(audio)
        return pcm_f0_median(pcm) if pcm else None
    except Exception:  # noqa: BLE001
        return None


BRIDGE_TAIL_KEEP_S = 0.08    # trailing silence kept on a bridge clip (OpenAI pads 0.2-0.55 s: the answer waited for it)


def trim_tail_silence(mp3: bytes, keep_s: float = BRIDGE_TAIL_KEEP_S) -> bytes | None:
    """The clip without its trailing silence (keep_s left), as MP3; None when there is nothing worth cutting (< 0.1 s)
    or ffmpeg is missing. The voice itself is untouched (same samples up to the last voiced 20 ms frame)."""
    import struct  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415
    pcm = mp3_to_pcm(mp3)
    if not pcm or len(pcm) < 9600:
        return None
    x = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32) / 32768.0
    f = 480                                              # 20 ms at 24 kHz
    n = len(x) // f
    if n < 5:
        return None
    e = np.sqrt((x[: n * f].reshape(n, f) ** 2).mean(1))
    voiced = np.nonzero(e > max(0.01, 0.1 * np.percentile(e, 95)))[0]
    if not len(voiced):
        return None
    end = min(len(x), (int(voiced[-1]) + 1) * f + int(keep_s * 24000))
    if len(x) - end < 2400:                               # < 0.1 s to gain
        return None
    body = pcm[: end * 2]
    wav = (b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16)
           + b"data" + struct.pack("<I", len(body)) + body)
    return wav_to_mp3(wav)


def warm_bridge_clips(render=None) -> dict:
    """At start-up: every bridge line in the TTS cache, in the conversation's one voice, and pitch-consistent. These
    clips are heard in many calls, so one rendering read higher or lower than her usual voice would be heard again and
    again (ONE VOICE 2026-12-05): a cached clip within BRIDGE_F0_TOL of TTS_F0_REF (195 Hz) is kept (and remembered
    in bridge_pitch.json, so a restart does not measure it again); otherwise up to BRIDGE_TRIES fresh renders are made
    and the one closest to the reference is cached. Same request as every clip (llm/client.py _openai_stream: model,
    voice, instructions). Without OpenAI as the voice or without ffmpeg: plain warm-up. Returns {text: f0}."""
    out: dict = {}
    if not THINK_BRIDGE:
        return out
    main = current_tts_provider(None)
    rec_path = TTS_DISK / "bridge_pitch.json"
    try:
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {}
    if render is None:
        def render(text, voice):  # noqa: ANN001
            return b"".join(_tts_client._openai_stream(text, voice, "neutral", fmt="mp3"))
    check = main == "openai" and BRIDGE_F0_TOL > 0 and bool(_ffmpeg())
    t0, changed = time.perf_counter(), 0
    for text, voice in bridge_phrases():
        remember_tts_text(text)
        key = tts_key(text, voice, "neutral")
        try:
            if not check:
                tts_get_or_make(text, voice)
                continue
            cur = tts_cached(key)
            if cur and rec.get(key, {}).get("ok") and rec[key].get("bytes") == len(cur) and "trimmed" in rec[key]:
                out[text] = rec[key].get("f0")
                continue
            best = None                                   # (distance from the reference, audio, f0)
            if cur:
                f0 = clip_f0(cur)
                if f0:
                    best = (abs(f0 / TTS_F0_REF - 1), cur, f0)
            tries = 0
            while tries < BRIDGE_TRIES and (best is None or best[0] > BRIDGE_F0_TOL):
                tries += 1
                audio = render(text, voice)
                f0 = clip_f0(audio) if audio else None
                if audio and f0 and (best is None or abs(f0 / TTS_F0_REF - 1) < best[0]):
                    best = (abs(f0 / TTS_F0_REF - 1), audio, f0)
            if best is None:
                tts_get_or_make(text, voice)
                continue
            dist, audio, f0 = best
            cut = trim_tail_silence(audio)               # the answer follows the bridge without OpenAI's end padding
            if cut:
                audio = cut
            if audio is not cur:
                changed += 1
                with TTS_LOCK:
                    TTS_CACHE[key] = audio
                    TTS_CUES[key] = []                    # OpenAI: no word timing, loudness lips (as every OpenAI clip)
                _disk_put(key, audio, [], None)
            out[text] = round(f0, 1)
            rec[key] = {"text": text, "f0": round(f0, 1), "ok": dist <= BRIDGE_F0_TOL, "bytes": len(audio),
                        "tries": tries, "trimmed": bool(cut)}
        except Exception as ex:  # noqa: BLE001 - a warm-up, never a failure
            print(f"[tts] bridge warm-up failed for {text!r}: {str(ex)[:120]}", file=sys.stderr, flush=True)
    if check:
        try:
            TTS_DISK.mkdir(parents=True, exist_ok=True)
            rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    print(f"[tts] thinking bridge: {len(bridge_phrases())} clips ready ({changed} re-rendered for pitch or tail-trimmed) in "
          f"{time.perf_counter() - t0:.1f}s: {out}", file=sys.stderr, flush=True)
    return out


def warm_tts(personas: dict) -> None:
    """At start-up: backchannels, fillers, guardrail/handoff lines and the opening interjections for every
    persona, so the first turn never pays the Edge cold start (7.6 s measured) and 'haan ji' / 'acha' play
    the instant the customer stops talking."""
    phrases: list[str] = []
    for p in personas.values():
        conv = p.get("conversation") or {}
        phrases += list(conv.get("backchannels") or [])
        phrases += list(conv.get("fillers") or [])
        g = p.get("guardrails") or {}
        phrases += [g.get("handoff_line"), g.get("out_of_scope_line"), g.get("handoff_unavailable_line")]
    # The opening-interjection vocabulary from _OPENER: cached_opener looks up the bare form and its
    # capitalised twin, so both are warmed. The multi-word ones in the personas are already above.
    for w in _OPENER_WORDS:
        phrases += [w, w.capitalize()]
    phrases += ["Ek second, main check karti hoon.", "Haan ji, boliye.", "Samajh gayi."]
    # said by the card itself (resumeBarge) and the graceful line of a turn whose answer cannot be made in time: both
    # must exist in the conversation's own voice (a line /tts refused used to be spoken by the browser voice)
    phrases += [RESUME_LINE, *SLOW_LINES]
    phrases += list(FORM_LINES.values()) if FORM_ON else []   # spoken as the request form opens
    if FORM_ON:   # "kis cheez ki servicing?" and the booking-form line of every service page: cached, spoken at once
        phrases += [ASK_WHICH] + [line.format(title=pg["title"]) for p in personas.values()
                                  for pg in ((p.get("pages") or {}).get("list") or []) if pg.get("kind") == "service"
                                  for line in (SITE_FORM_LINE, CARD_FORM_LINE)]
    phrases += list(LISTEN_CUES)  # mid-turn "hmm" cues (turn model + avatar_widget/src/duplex.js), not persona text
    seen: list[str] = []
    for t in phrases:
        if t and t not in seen:
            seen.append(t)
    t0 = time.perf_counter()
    failed = 0
    for t in seen:
        remember_tts_text(t)
        try:
            tts_get_or_make(t)
        except Exception as ex:  # noqa: BLE001
            failed += 1
            print(f"[tts] warm-up failed for {t!r}: {str(ex)[:120]}", file=sys.stderr)
            if failed >= 3:
                print("[tts] warm-up stopped after 3 failures (provider down?); clips synthesize on demand", file=sys.stderr)
                return
    print(f"[tts] warmed {len(seen) - failed}/{len(seen)} clips in {time.perf_counter() - t0:.1f}s", file=sys.stderr, flush=True)
    # English-speaking customers hear these in the Indian English voice (llm/language.py)
    for t in EN_BACKCHANNELS + (list(FORM_LINES_EN.values()) + [ASK_WHICH_EN] if FORM_ON else []):
        remember_tts_text(t)
        try:
            tts_job(t, EDGE_VOICE_EN, "neutral")
        except Exception:  # noqa: BLE001
            break
    warm_greetings(personas)
    warm_fallback_voice(seen)


def warm_fallback_voice(phrases: list[str]) -> None:
    """The short fixed set (backchannels, openers, cues, graceful lines) also in the fallback voice, so a conversation
    that starts while the main voice is down (and is locked to Edge for its whole length) hears them at once. Edge is
    free; the long fast-answer / flow sets stay main-voice only."""
    c = _tts_client
    if len(c.TTS_CHAIN) < 2 or c.TTS_CHAIN[0] == "edge" or "edge" not in c.TTS_CHAIN[1:] \
            or os.getenv("HUMAN_BOT_EDGE_WARM", "1") == "0":
        return
    t0, failed, made = time.perf_counter(), 0, 0
    for t in phrases:
        try:
            tts_get_or_make(t, wait_s=15, provider="edge")
            made += 1
        except Exception:  # noqa: BLE001
            failed += 1
            if failed >= 3:
                break
    print(f"[tts] fallback voice: {made} short clips ready in {time.perf_counter() - t0:.1f}s", file=sys.stderr, flush=True)


FALLBACK_KEEPWARM_S = float(os.getenv("HUMAN_BOT_EDGE_KEEPWARM_S", "600"))   # edge_pool lingers 900 s after a request


def keep_fallback_voice_warm() -> None:
    """With OpenAI as the main voice Edge is only the fallback and is never used, so the first fallback sentence paid
    Edge's cold start: 14-22 s to first audio on this box (VOICE-DEBUG 2026-11-30: a 429 turn waited 9.8 s per
    sentence). One tiny Edge clip at start-up and every 10 min keeps the import done and the pool's sockets open."""
    from llm import client as c  # noqa: PLC0415
    if len(c.TTS_CHAIN) < 2 or c.TTS_CHAIN[0] == "edge" or "edge" not in c.TTS_CHAIN[1:]:
        return
    if os.getenv("HUMAN_BOT_EDGE_POOL", "1") != "0":
        try:
            from llm import edge_pool  # noqa: PLC0415
            edge_pool.warm()
        except Exception:  # noqa: BLE001
            pass
    while True:
        try:
            b"".join(c._edge_stream("Ji.", None, "neutral"))   # not cached, never played: keeps the fallback hot
        except Exception as ex:  # noqa: BLE001
            print(f"[tts] fallback keep-warm failed: {str(ex)[:120]}", file=sys.stderr, flush=True)
        time.sleep(FALLBACK_KEEPWARM_S)


def warm_greetings(personas: dict) -> None:
    """The two generic /session greetings (no car model on the page) and the recording disclosure, chunked and
    emotion-tagged exactly as /session builds them, so the first caller after a restart or a Render cold start
    hears Neha without waiting on fresh TTS. Personalised openers (model / returning customer) stay on demand."""
    t0, made = time.perf_counter(), 0
    for p in personas.values():
        try:
            base = f"Namaste! Main {p['display_name']}, {p['company']} se. "
            svc = (p.get("business_type") or "sales") == "service"
            openers = ([(SERVICE_OPENER.format(name=p["display_name"], company=p["company"]), SERVICE_OPENER_WORDS)] if svc
                       else [(base + "Aap kaunsi car dekh rahe hain?", p["conversation"]["max_words_first_turn"])])
            for text, cap in openers:
                greeting = humanize(text, max_words=cap, language=p["languages"]["primary"], female=is_female(p))
                for c in delivery_chunks(greeting):
                    remember_tts_text(c)
                    tts_get_or_make(c, emotion=emotion_of(c))
                    made += 1
        except Exception as ex:  # noqa: BLE001
            print(f"[tts] greeting warm-up failed for {p.get('id')!r}: {str(ex)[:120]}", file=sys.stderr)
    if STORE and SPOKEN_DISCLOSURE:
        for line in DISCLOSURE.values():
            try:
                remember_tts_text(line)
                tts_get_or_make(line)
                made += 1
            except Exception as ex:  # noqa: BLE001
                print(f"[tts] disclosure warm-up failed: {str(ex)[:120]}", file=sys.stderr)
    print(f"[tts] warmed {made} greeting clips in {time.perf_counter() - t0:.1f}s", file=sys.stderr, flush=True)


_GZ_CACHE: dict[str, tuple[str, bytes]] = {}   # file path -> (etag, gzip body): the 259 KB card took ~1 s to gzip per load on a busy box


def gzip_static(key: str, etag: str, body: bytes) -> bytes:
    hit = _GZ_CACHE.get(key)
    if hit and hit[0] == etag:
        return hit[1]
    gz = gzip.compress(body, 6)
    if len(_GZ_CACHE) > 64:
        _GZ_CACHE.clear()
    _GZ_CACHE[key] = (etag, gz)
    return gz


def wake_kb() -> None:
    """At start-up, touch the kb once. On Render free both services sleep; when a visitor wakes the bot, the kb is
    usually asleep too, and its ~33 s cold start would otherwise land on the first knowledge lookup."""
    import urllib.request
    from llm.knowledge import KB_URL
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(f"{KB_URL}/health", timeout=60) as r:
            r.read(256)
        print(f"[kb] awake at {KB_URL} in {time.perf_counter() - t0:.1f}s", file=sys.stderr, flush=True)
    except Exception as ex:  # noqa: BLE001
        print(f"[kb] wake-up failed ({KB_URL}): {str(ex)[:120]}", file=sys.stderr, flush=True)


# LATENCY 2026-12-07 ("kb=370-608 ms in the bot, 5-140 ms direct"): the kb answers from its local e5-small model
# (~600 MB). This 8 GB laptop runs with ~0.4 GB free, so Windows trims an idle process's working set: the kb had 78 MB
# resident of 617 MB private, and the first lookup after a quiet spell paged the model back in (server 360-810 ms,
# up to 2.5 s timeouts: the turn then went to the model with NO passages). Nothing on the bot's side (127.0.0.1, no
# proxy lookup, one request per turn) cost more than a few ms. A tiny search every KB_KEEPWARM_S, only while no real
# lookup has run, keeps the model's pages in use (and resident). 0 = off.
KB_KEEPWARM_S = float(os.getenv("HUMAN_BOT_KB_KEEPWARM_S", "20"))
_KB_WARM_Q = ("mileage kitna hai", "safety features kya hain", "service kab karwani hai", "on road price batao",
              "test drive kaise book karein", "warranty kitni hai", "boot space kaisa hai", "hybrid battery life")
_KB_WARM_CARS = ("Fortuner", "Innova Hycross", "Hyryder", "Glanza", "Camry", "Rumion", "Taisor", "Hilux", "Legender")


def kb_keep_warm(personas: dict) -> None:
    from llm import knowledge as kb  # noqa: PLC0415
    wid = next((((p.get("knowledge") or {}).get("website_id")) for p in personas.values()
                if (p.get("knowledge") or {}).get("website_id")), None)
    if not wid or KB_KEEPWARM_S <= 0:
        return
    i = 0
    while True:
        time.sleep(KB_KEEPWARM_S)
        last = kb._STATUS.get("last_ok") or 0
        if time.time() - float(last) < KB_KEEPWARM_S * 0.75:
            continue                                     # a real lookup just ran: the model is warm
        # a different question each time: the kb caches answers and query vectors, a repeat would not touch the model
        n1, n2 = len(_KB_WARM_CARS), len(_KB_WARM_Q)
        q = (f"{_KB_WARM_CARS[i % n1]} {_KB_WARM_Q[(i // n1) % n2]} "
             f"{('', 'please', 'zara', 'ji', 'abhi', 'bhai', 'sir', 'madam')[(i // (n1 * n2)) % 8]}").strip()
        i += 1
        try:
            kb.retrieve(wid, q, k=1)
        except Exception:  # noqa: BLE001
            pass


def get_session(sid: str) -> Session | None:
    with SESSIONS_LOCK:
        s = SESSIONS.get(sid)
    if s:
        s.last_seen = time.time()
    return s


def new_session(context: dict | None, persona: dict) -> Session:
    s = Session(persona)
    s.context = context or {}
    s.last_seen = time.time()
    with SESSIONS_LOCK:
        SESSIONS[s.id] = s
        while len(SESSIONS) > SESSION_MAX:
            SESSIONS.pop(next(iter(SESSIONS)), None)
    return s


def clean_context(ctx) -> dict:
    """Only the page facts the prompt needs, each capped: the context comes from the host page / URL."""
    if not isinstance(ctx, dict):
        return {}
    page = ctx.get("page") if isinstance(ctx.get("page"), dict) else {}
    keep = {}
    for k in ("url", "title", "model", "lang"):
        v = page.get(k)
        if isinstance(v, str) and v.strip():
            keep[k] = v.strip()[:200]
    if page.get("site_form") is True:   # widget.js found the site's own booking form on this page
        keep["site_form"] = True
    out = {"page": keep} if keep else {}
    for k in ("lang", "language", "source"):
        v = ctx.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()[:40]
    v = ctx.get("visitor")  # long-lived id the card keeps in localStorage: how a returning customer is recognised
    if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", v):
        out["visitor"] = v
    return out


# ------------------------------------------------------------------ conversation memory
RECORD = os.getenv("HUMAN_BOT_RECORD", "1").lower() in ("1", "true", "yes")   # store transcripts + audio
# Returning-customer recall (earlier conversations by visitor id -> prompt + "wapas swagat hai" opener). Off since
# 2026-11-06 at the owner's request ("remove application memory"): every call starts fresh. Recording and the CRM
# feed are unaffected; the visitor id is still stored so the CRM can link a customer's calls. HUMAN_BOT_RECALL=1 restores it.
RECALL = os.getenv("HUMAN_BOT_RECALL", "0").lower() in ("1", "true", "yes")
ADMIN_KEY = os.getenv("HUMAN_BOT_ADMIN_KEY", "")                               # /conversations off loopback
DISCLOSURE = {"service": "Yeh baat-cheet quality ke liye record hoti hai.",
              "sales": "Yeh baat-cheet quality ke liye record hoti hai."}
# Spoken disclosure off by default since 2026-11-13 (owner: "esse nhi bolna h"): the card's footer note
# ("Yeh baat-cheet record hoti hai") is the written notice instead. HUMAN_BOT_SPOKEN_DISCLOSURE=1 speaks it again.
SPOKEN_DISCLOSURE = os.getenv("HUMAN_BOT_SPOKEN_DISCLOSURE", "0").lower() in ("1", "true", "yes")
STORE: ConversationStore | None = ConversationStore() if RECORD else None
# CRM: every ended conversation is queued in the outbox (same SQLite file) and pushed to Bitrix24 by a worker
# with retries. Without BITRIX24_WEBHOOK_URL the rows wait; they flush once it is configured.
CRM_SINK = bitrix_sink_from_env()
OUTBOX: Outbox | None = Outbox(STORE.path, CRM_SINK) if STORE else None
# Recording off (HUMAN_BOT_RECORD=0) must not stop the leads (2026-11-25): a filed booking still goes to Bitrix24,
# with the booking details only (no transcript, no audio), through a small outbox of its own.
LEAD_OUTBOX: Outbox | None = None
if not STORE and CRM_SINK:
    (HERE.parent / "data").mkdir(parents=True, exist_ok=True)
    LEAD_OUTBOX = Outbox(HERE.parent / "data" / "crm_leads_only.sqlite", CRM_SINK)


def booking_lead(s: "Session") -> dict:
    """The lead record of a filed booking without the conversation (recording off)."""
    sl = dict(((s.service_request or {}).get("slots")) or {})
    sl.update({k: v for k, v in (s.bk or {}).items() if v})
    page = ((s.context or {}).get("page") or {}).get("url", "")
    return {"id": s.id, "turns": sum(1 for t in s.transcript if t.get("role") == "user"), "started": getattr(s, "started", None),
            "phone": sl.get("phone"), "name": sl.get("name"), "car": sl.get("car"), "registration": sl.get("registration"),
            "problem": (s.chosen or {}).get("title") or sl.get("problem"), "page_url": page, "intent": "booking",
            "summary": "Booking taken by Neha (recording off: booking details only)",
            "next_step": "service_request:" + str((s.service_request or {}).get("status", "")), "consent": False}
if STORE and not CRM_SINK:
    print("[crm] BITRIX24_WEBHOOK_URL not set: conversations queue in the outbox, nothing is pushed yet", file=sys.stderr, flush=True)
# Only a conversation the team can act on becomes a Bitrix24 lead: a phone or a name, a filed service request, or a
# real exchange (CRM_MIN_TURNS customer turns). A visitor who said "hello" and left is kept in the conversation
# store, not sent (2026-11-14: 70 of 104 queued records were one-line visits).
CRM_MIN_TURNS = int(os.getenv("CRM_MIN_TURNS", "3"))


def crm_worthy(rec: dict) -> bool:
    if rec.get("requests"):                            # a filed request counts, also from the form alone, with nothing said
        return True
    if not rec.get("turns"):
        return False
    return bool(rec.get("phone") or rec.get("name") or str(rec.get("next_step") or "").startswith("service_request:")
                or rec["turns"] >= CRM_MIN_TURNS)


def toyota_lead_fields(s: "Session") -> dict:
    """What the filed requests of this call (llm/toyota._file) say, for the CRM record: the newest names the lead, all are listed."""
    leads = getattr(s, "toyota_leads", None) or []
    if not leads:
        return {}
    last = leads[-1]
    out = {"requests": leads, "phone": last.get("phone"), "name": last.get("name"), "car": last.get("model"), "registration": last.get("registration"),
           "problem": (last.get("service") or str(last.get("type") or "").replace("_", " ")), "next_step": "toyota_lead:" + str(last.get("type") or "")}
    return {k: v for k, v in out.items() if v}


def toyota_lead_filed(s: "Session") -> None:
    """2026-12-16: a test drive / service / insurance / callback request was only a line in data/toyota_leads.jsonl; now it is queued for
    Bitrix24 the moment it is filed, and the end of the call updates the same lead."""
    if not isinstance(s, Session):
        return
    s.crm_early = True
    if STORE:
        s.crm_early_sent = False                      # a second request in the call refreshes the lead
        threading.Thread(target=persist, args=(s,), daemon=True, name="lead-persist").start()
    elif LEAD_OUTBOX:
        LEAD_OUTBOX.enqueue({**booking_lead(s), **toyota_lead_fields(s)}, again=True)


toyota.ON_LEAD = toyota_lead_filed


def persist(s: Session, ended: bool = False) -> None:
    """Write the structured record (upsert). Called after every turn and at the end; never raises."""
    if not STORE:
        if LEAD_OUTBOX and s.crm_early and s.service_request and not getattr(s, "crm_early_sent", False):
            try:
                LEAD_OUTBOX.enqueue(booking_lead(s))
                s.crm_early_sent = True
            except Exception as ex:  # noqa: BLE001
                sys.stderr.write(f"[crm] booking lead not queued for {s.id}: {ex}\n")
        return
    with s.save_lock:  # the per-turn save thread and /end must not interleave (duplicate clip files)
        _persist(s, ended)


def _persist(s: Session, ended: bool) -> None:
    try:
        if ended and s.analysis is None:
            try:
                s.analysis = analyze(s.transcript)
            except Exception:  # noqa: BLE001
                s.analysis = None
        if s.audio_dir and RECORD:  # keep Neha's side too: clips are in the TTS cache by text
            for i, t in enumerate(s.transcript):
                if t.get("role") != "assistant" or t.get("audio"):
                    continue
                names = []
                for k, piece in enumerate(delivery_chunks(t["text"])):
                    clip = cached_clip(piece, emotion_of(piece))
                    if not clip and ended:
                        # the recording must be complete: wait for the clip still being made (or make it)
                        try:
                            clip = tts_get_or_make(piece, emotion=emotion_of(piece), wait_s=20)
                        except Exception:  # noqa: BLE001
                            clip = None
                    if clip:
                        name = f"a{i:03d}_{k}." + ("wav" if clip[:4] == b"RIFF" else "mp3")   # a live clip not yet MP3 again
                        (s.audio_dir / name).write_bytes(clip)
                        names.append(name)
                if names:
                    t["audio"] = names
                    s.audio_files += [n for n in names if n not in s.audio_files]
        rec = STORE.record(s, ended=ended)
        if s.service_request:  # what was filed with the workshop (dry/queued or the live lead id)
            rec["analysis"] = {**(rec.get("analysis") or {}), "service_request": s.service_request}
            rec["next_step"] = "service_request:" + (s.service_request.get("lead_id") or s.service_request.get("status", ""))
        for k in ("phone", "name", "car", "registration"):   # the step machine's own captures (Devanagari names...)
            if (s.bk or {}).get(k) and not rec.get(k):
                rec[k] = s.bk[k]
        if s.chosen:
            rec["problem"] = s.chosen.get("title") or rec.get("problem")
        rec.update(toyota_lead_fields(s))
        STORE.save(rec)
        # 2026-11-25 owner: the lead reaches Bitrix24 the moment the booking is filed (crm_early); the end-of-call
        # push then updates the same lead (matched by conversation id) with the whole transcript.
        early = s.crm_early and not getattr(s, "crm_early_sent", False)
        if (ended or early) and OUTBOX and crm_worthy(rec):
            OUTBOX.enqueue(rec, again=s.crm_early)  # pushed by the worker, never on the request path
            if early:
                s.crm_early_sent = True
        if ended and s.audio_dir and s.audio_files:
            ordered = [f for t in s.transcript for f in ([t["audio"]] if isinstance(t.get("audio"), str) else (t.get("audio") or []))]
            def _merge():
                name = STORE.merge_audio(s.audio_dir, ordered)
                if name:
                    rec["audio_files"] = list(rec["audio_files"]) + [name]
                    STORE.save(rec)
            threading.Thread(target=_merge, daemon=True, name="audio-merge").start()
    except Exception as ex:  # noqa: BLE001
        sys.stderr.write(f"[memory] save failed for {s.id}: {type(ex).__name__}: {ex}\n")


def persona_brief(p: dict) -> dict:
    return {
        "id": p.get("id"),
        "name": p.get("display_name"),
        "company": p.get("company"),
        "location": p.get("location"),
        "business_type": p.get("business_type") or "sales",
        # the card's listening reactions (embed.html hearingReact / setTurnMood), editable in persona.avatar.listening
        "listening": {k: v for k, v in ((p.get("avatar") or {}).get("listening") or {}).items()
                      if not k.startswith("_")} or None,
    }



# ------------------------------------------------------------------ production guards (2026-11-02 audit)
# Origins allowed to call the API from a browser (dealer sites). "*" keeps the dev behaviour.
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.getenv("HUMAN_BOT_ALLOWED_ORIGINS", "*").split(",") if o.strip()]
BEHIND_PROXY = os.getenv("HUMAN_BOT_BEHIND_PROXY", "").lower() in ("1", "true", "yes")
MAX_BODY = 64 * 1024                      # JSON bodies; audio goes through /stt with its own 8 MB cap
SESSION_IDLE_S = 30 * 60                  # a session unused this long is dropped
SESSION_MAX = 5000                        # hard cap, oldest first
RATE_PER_MIN = int(os.getenv("HUMAN_BOT_RATE_PER_MIN", "240"))      # API calls per IP per minute
SESSION_PER_MIN = int(os.getenv("HUMAN_BOT_SESSIONS_PER_MIN", "20"))  # /session and avatar tokens per IP per minute
TTS_OPEN = os.getenv("HUMAN_BOT_TTS_OPEN", "").lower() in ("1", "true", "yes")  # dev: /tts speaks any text
RATE: dict[str, list] = {}                # ip -> [window_start, api_calls, session_calls]
RATE_LOCK = threading.Lock()
KNOWN_TTS: "OrderedDict[str, None]" = OrderedDict()  # texts this server produced: the only ones /tts will speak
KNOWN_TTS_MAX = 20000
KNOWN_LOCK = threading.Lock()
LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def remember_tts_text(text: str) -> None:
    with KNOWN_LOCK:
        KNOWN_TTS[text] = None
        KNOWN_TTS.move_to_end(text)
        while len(KNOWN_TTS) > KNOWN_TTS_MAX:
            KNOWN_TTS.popitem(last=False)


def tts_text_allowed(text: str, voice: str | None) -> bool:
    if TTS_OPEN:
        return True
    with KNOWN_LOCK:
        if text in KNOWN_TTS:
            return True
    # The on-disk cache only contains server-produced synthesis (tts_get_or_make/prefetch/warm-up),
    # so a cache hit is the same trust boundary as KNOWN_TTS. This also covers fast-path answers
    # whose text was not explicitly remembered in this process (e.g. warmed before a restart).
    emo = emotion_of(text)
    for v in (voice, None, EDGE_VOICE_EN):
        with TTS_LOCK:
            if tts_cached(tts_key(text, v, emo)) or tts_cached(tts_key(text, v, "neutral")):
                remember_tts_text(text)
                return True
    return False


def rate_check(ip: str, session_call: bool = False) -> bool:
    """Fixed one-minute window per client IP. Loopback (the dev page, tests) is exempt."""
    if ip in LOOPBACK and not BEHIND_PROXY:
        return True
    now = time.time()
    with RATE_LOCK:
        rec = RATE.get(ip)
        if not rec or now - rec[0] > 60:
            rec = RATE[ip] = [now, 0, 0]
        rec[1] += 1
        if session_call:
            rec[2] += 1
        if len(RATE) > 10000:  # forget old windows
            for k in [k for k, v in RATE.items() if now - v[0] > 60][:5000]:
                RATE.pop(k, None)
        return rec[1] <= RATE_PER_MIN and rec[2] <= SESSION_PER_MIN


# Site mirror only (2026-11-27): this machine's resolver kept returning two CDN addresses of the dealer site that do
# not accept connections from this network, while other addresses of the same CDN answered in 0.3 s. When a mirror
# fetch fails, the host's current addresses are asked from public DNS (DNS-over-HTTPS), each gets a 1.5 s connect
# test, and lookups for that one host return the ones that answered. Nothing else is resolved differently.
_MIRROR_PIN: dict[str, tuple[float, list[str]]] = {}
_orig_getaddrinfo = socket.getaddrinfo


def _pinned_getaddrinfo(host, port, *a, **kw):
    pin = _MIRROR_PIN.get(host) if isinstance(host, str) else None
    if pin and time.time() - pin[0] < 600:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in pin[1]]
    return _orig_getaddrinfo(host, port, *a, **kw)


socket.getaddrinfo = _pinned_getaddrinfo


def mirror_pin_host(host: str) -> None:
    if not host or (host in _MIRROR_PIN and time.time() - _MIRROR_PIN[host][0] < 60):
        return
    ips: list[str] = []
    for doh in ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve"):
        try:
            req = urllib.request.Request(f"{doh}?name={host}&type=A", headers={"Accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=4) as r:
                ips += [a["data"] for a in json.loads(r.read()).get("Answer", []) if a.get("type") == 1]
        except Exception:  # noqa: BLE001
            continue
    good = []
    for ip in dict.fromkeys(ips):
        try:
            socket.create_connection((ip, 443), timeout=1.5).close()
            good.append(ip)
        except OSError:
            pass
    if good:
        _MIRROR_PIN[host] = (time.time(), good)
        print(f"[mirror] {host} pinned to {good} (system DNS gave unreachable addresses)", file=sys.stderr, flush=True)


def reap_sessions() -> None:
    """Drop idle sessions so memory is bounded (transcripts + offline brains live per session).
    An idle session is closed properly first: its record is finished and saved."""
    while True:
        time.sleep(60)
        now = time.time()
        with SESSIONS_LOCK:
            idle = [SESSIONS.pop(k) for k in [k for k, s in SESSIONS.items() if now - getattr(s, "last_seen", now) > SESSION_IDLE_S]]
            while len(SESSIONS) > SESSION_MAX:
                idle.append(SESSIONS.pop(next(iter(SESSIONS))))
        for s in idle:
            if s.transcript and any(t.get("role") == "user" for t in s.transcript):
                persist(s, ended=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "HumanBot/1.0"
    protocol_version = "HTTP/1.1"  # keep-alive + chunked /tts, so a proxy can stream and a cut clip is detectable
    # LATENCY 2026-12-05: TCP_NODELAY. /chat writes many small SSE events (meta, backchannel, sentence); with Nagle on, a
    # small write waits for the ACK of the previous one (delayed ACK), so the first sentence could sit in the kernel.
    disable_nagle_algorithm = FIRST_CHUNK_EARLY

    def log_message(self, fmt, *args):  # quieter logs: date, client, message
        sys.stderr.write("[%s] %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.client_ip(), fmt % args))

    def send_response(self, code, message=None):
        self._responded = True
        super().send_response(code, message)

    def end_headers(self):
        # embeddable from the dealer sites (all sites when the allow-list is "*") and from this origin
        # itself: the site mirror at "/" frames /embed same-origin, which a bare allow-list would block
        ancestors = "*" if "*" in ALLOWED_ORIGINS else " ".join(["'self'"] + ALLOWED_ORIGINS)
        self.send_header("Content-Security-Policy", f"frame-ancestors {ancestors}")
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    # ------------------------------------------------------------------ helpers
    def client_ip(self) -> str:
        if BEHIND_PROXY:
            # a proxy that sets its own trusted client-IP header (Cloudflare tunnel: Cf-Connecting-IP) is read first;
            # X-Forwarded-For's first entry can be written by the visitor (e.g. "127.0.0.1" to look like the box)
            trusted = os.getenv("HUMAN_BOT_IP_HEADER", "")
            if trusted and hasattr(self, "headers"):
                return (self.headers.get(trusted) or "0.0.0.0").strip()
            fwd = self.headers.get("X-Forwarded-For") if hasattr(self, "headers") else None
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "-"

    def _cors(self) -> None:
        """Reflect the caller's origin when it is allowed; no header otherwise (the browser then blocks)."""
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if "*" in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin and origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self.close_connection = True  # the unread body would poison the keep-alive connection
            raise BodyTooLarge()
        if not n:
            return {}
        try:
            obj = json.loads((self.rfile.read(n) or b"{}").decode("utf-8-sig") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return obj if isinstance(obj, dict) else {}

    def _sse_start(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")  # no length: the close marks the end of the stream
        self.send_header("X-Accel-Buffering", "no")
        self._cors()
        self.end_headers()
        self.close_connection = True

    def _sse(self, event: str, data) -> None:
        tm = getattr(self, "_tm", None)
        if tm is not None and event == "sentence" and isinstance(data, dict) and data.get("bridge"):
            tm.mark("bridge")                   # the thinking bridge: "sentence" / tm.first stay the model's answer
        elif tm is not None and event in ("sentence", "backchannel") and event not in tm.marks:
            tm.mark(event)
            if event == "sentence":
                tm.first = data                 # its clip's time to first audio goes into the turn's log line
        if event == "sentence" and data.get("index") == 0:
            # LATENCY 2026-12-02 (OpenAI voice: a fresh clip's first byte is ~1.0-1.3 s, whatever its length, measured
            # 12 vs 112 chars): the turn's first piece says whether its clip still has to be made. The card then
            # speaks the turn's backchannel ("haan ji", cached, same voice) at once instead of 1 s of silence.
            try:
                data = {**data, "cold": not first_clip_ready(data.get("text") or "", data.get("voice"),
                                                             data.get("emotion") or "neutral")}
            except Exception:  # noqa: BLE001 - only a hint
                pass
        try:
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            raise

    # ------------------------------------------------------------ site preview
    # /site shows the persona's real website with the launcher injected, before the client adds
    # the one-line embed. The site's own paths (/assets/..., SPA routes) are proxied through this
    # origin because its module bundles are served without CORS headers and would not load
    # cross-origin. Their analytics tags are stripped so previews never hit the real GA property.
    def _site_origin(self) -> str:
        p = getattr(self.server, "persona", PERSONA)
        return ((p.get("knowledge") or {}).get("website") or p.get("website") or "").rstrip("/")

    def _public_base(self) -> str:
        """This server as the browser reaches it. X-Forwarded-* is trusted only behind a configured proxy."""
        host = (self.headers.get("X-Forwarded-Host") if BEHIND_PROXY else None) or self.headers.get("Host") or "127.0.0.1"
        proto = (self.headers.get("X-Forwarded-Proto") if BEHIND_PROXY else None) or "http"
        return f"{proto}://{host}"

    def _inject_widget(self, html: str) -> str:
        import re
        p = getattr(self.server, "persona", PERSONA)
        base = self._public_base()
        html = re.sub(r'<script[^>]+googletagmanager\.com[^>]*>\s*</script>', "", html, flags=re.I)
        html = re.sub(r'<script>(?:(?!</script>).)*?\b(?:gtag|fbq)\((?:(?!</script>).)*?</script>', "", html, flags=re.S)
        html = re.sub(r'<noscript>(?:(?!</noscript>).)*?facebook\.com/tr(?:(?!</noscript>).)*?</noscript>', "", html, flags=re.S)
        # preview only: hide the site's existing chat/WhatsApp launcher so ours owns the corner
        w = p.get("widget") or {}
        hide = w.get("hide_css", ".fixed.right-4.bottom-24.z-40{display:none!important}")
        tag = ((f'<style data-hhbot-preview>{hide}</style>' if hide else '')
               + f'<script src="{base}/widget.js" data-persona="{p.get("id")}" '
               f'data-accent="{w.get("accent", "#0b2f6b")}" data-position="{os.getenv("HUMAN_BOT_WIDGET_SIDE", w.get("side", "left"))}"'
               # HUMAN_BOT_WIDGET_CLIPS=did -> the card opens the live Simli/D-ID stream (owner 2026-12-01); unset = neha
               + (f' data-clips="{re.sub(r"[^a-z0-9_]", "", os.getenv("HUMAN_BOT_WIDGET_CLIPS", "").lower())}"'
                  if os.getenv("HUMAN_BOT_WIDGET_CLIPS") else "")
               # HUMAN_BOT_WIDGET_CARD=rt -> the launcher opens the realtime speech-to-speech card /rt (2026-12-08)
               + (' data-card="rt"' if os.getenv("HUMAN_BOT_WIDGET_CARD", "").lower() == "rt" else "")
               + (' data-static-site="1"' if SITE_SNAPSHOT else '')
               # owner 2026-12-03: the launcher bubble plays Neha's living portrait (blinks, breathing, slight head
               # motion; face/assets/prepared/bubble.mp4) instead of a still photo. HUMAN_BOT_BUBBLE_VIDEO=0 turns it off.
               + ('' if os.getenv("HUMAN_BOT_BUBBLE_VIDEO", "1") == "0" else ' data-bubble-video="on"')
               + ' defer></script>')
        # owner 2026-11-25: bubble on the left (clear of the site's chat pill on phones); INSTALL_ON_WEBSITE.md uses the same
        return html.replace("</body>", tag + "</body>", 1) if "</body>" in html else html + tag

    def _rewrite_origin(self, text: str, origin: str) -> str:
        """The SPA bundle hardcodes its own absolute origin for API calls; point those at this
        server so they are same-origin and proxied instead of failing CORS."""
        mine = self._public_base()
        bare = origin.split("://", 1)[-1].removeprefix("www.")
        for o in (f"https://www.{bare}", f"https://{bare}", f"http://www.{bare}", f"http://{bare}"):
            text = text.replace(o, mine)
        return text

    def _proxy_site(self, path: str, query: str) -> bool:
        """GET fallback: fetch `path` from the persona website and relay it. Returns False when
        no website is configured so the caller can 404 as before."""
        import urllib.error
        import urllib.request
        origin = self._site_origin()
        if not origin:
            return False
        if SITE_SNAPSHOT:
            return self._snapshot_site(path, origin)
        url = origin + path + (f"?{query}" if query else "")
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (human_bot preview)",
            "Accept": self.headers.get("Accept") or "*/*",
        })
        # 2026-11-27: the site's CDN rotates its addresses and some of them do not answer from every network; one
        # 20 s timeout per dead address made the page a 40 s 502. Short tries; after a failed one the host is pinned
        # to addresses that answer (public DNS + a quick connect test, see mirror_pin_host).
        for attempt in range(3):
            if attempt:
                mirror_pin_host(urlparse(origin).hostname or "")
            try:
                with urllib.request.urlopen(req, timeout=6 if attempt < 2 else 15) as r:
                    body = r.read()
                    ctype = r.headers.get("Content-Type") or "application/octet-stream"
                break
            except urllib.error.HTTPError as ex:
                self._json(ex.code, {"error": f"upstream {ex.code} for {path}"})
                return True
            except (urllib.error.URLError, TimeoutError, OSError) as ex:
                if attempt == 2:
                    self._json(502, {"error": f"could not fetch {url}: {ex}"})
                    return True
        kind = ctype.split(";")[0].strip()
        if kind == "text/html":
            html = self._rewrite_origin(body.decode("utf-8", "replace"), origin)
            body = self._inject_widget(html).encode("utf-8")
            ctype = "text/html; charset=utf-8"
        elif kind in ("application/x-javascript", "application/javascript", "text/javascript"):
            body = self._rewrite_origin(body.decode("utf-8", "replace"), origin).encode("utf-8")
            ctype = "text/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if kind == "text/html":
            # 2026-11-25 demo safety: trackers are blocked; only site assets/API, this server and the Google Maps
            # embed are allowed. The live site is untouched.
            self.send_header("Content-Security-Policy",
                             f"default-src 'self' {origin} data: blob:; "
                             f"script-src 'self' 'unsafe-inline' 'unsafe-eval' {origin}; "
                             f"style-src 'self' 'unsafe-inline' {origin} https://fonts.googleapis.com; "
                             f"font-src 'self' {origin} https://fonts.gstatic.com data:; "
                             f"img-src 'self' {origin} data: blob:; media-src 'self' {origin} data: blob:; "
                             f"connect-src 'self' {origin}; frame-src 'self' https://www.google.com")
        self.end_headers()
        self.wfile.write(body)
        return True

    def _snapshot_site(self, path: str, origin: str) -> bool:
        """Galaxy Toyota (2026-12-03): galaxytoyota.in answers every server-side request with a Cloudflare browser
        check, so the mirror serves the captured pages (HUMAN_BOT_SITE_SNAPSHOT, .jsonl or .jsonl.gz of {url, html})
        with the widget injected. The site's module bundle is dropped (it would re-render the SPA and cannot load
        cross-origin); stylesheets, images and fonts come straight from the live site in the visitor's browser
        (assets are redirected there). Demo only: nothing is sent to the live site from this server."""
        page = _snapshot_pages().get(path.rstrip("/") or "/")
        # the site's own files (stylesheet, logo, car images) captured by a real browser into HUMAN_BOT_SITE_ASSETS
        # (same paths as on the site): the live CDN answers a cross-site / headless fetch with its browser check, so
        # the mirror looked unstyled (net::ERR_BLOCKED_BY_ORB on /assets/index-*.css, 2026-12-03)
        if page is None and SITE_ASSETS and re.search(r"\.[a-z0-9]{2,5}$", path, re.I):
            from urllib.parse import unquote as _unq  # noqa: PLC0415  ("Super%20White.png" is "Super White.png" on disk)
            f = (Path(SITE_ASSETS) / _unq(path.lstrip("/"))).resolve()
            if f.is_file() and str(f).startswith(str(Path(SITE_ASSETS).resolve())):
                data = f.read_bytes()
                ctype = STATIC_TYPES.get(f.suffix.lower()) or {".css": "text/css; charset=utf-8", ".png": "image/png",
                                                               ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                                                               ".svg": "image/svg+xml", ".woff2": "font/woff2"}.get(f.suffix.lower(), "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=3600")
                self.end_headers()
                self.wfile.write(data)
                return True
        if page is None and re.search(r"\.[a-z0-9]{2,5}$", path, re.I):
            self.send_response(302)
            self.send_header("Location", origin + path)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        if page is None:
            page = self._fallback_page(path, origin)
            if page is None:
                return False
        html = re.sub(r'<script[^>]*type="module"[^>]*>\s*</script>', "", page)
        html = re.sub(r'<link[^>]+rel="modulepreload"[^>]*>', "", html)
        # Vite marks its stylesheet crossorigin: fetched from another origin that sends no CORS headers it fails
        # (net::ERR_FAILED, the mirror showed unstyled pages); a plain stylesheet link needs no CORS
        html = re.sub(r'(<link[^>]*?)\s+crossorigin(?:="[^"]*")?', r"\1", html)
        def _abs(m):   # a file captured locally stays on this origin; anything else loads from the live site
            rest = html[m.end():m.end() + 300].split('"', 1)[0]
            if SITE_ASSETS and (Path(SITE_ASSETS) / __import__("urllib.parse").parse.unquote(rest.split("?")[0])).is_file():
                return m.group(0)
            return m.group(1) + origin + "/"
        html = re.sub(r'(\s(?:src|href|poster)=")/(?!/)', _abs, html)
        html = re.sub(r'(?<=href=")' + re.escape(origin) + r'(/(?!assets/)[^"#?.]*)(?=")', r"\1", html)  # page links stay here
        html = _snapshot_fix_location_fallbacks(html)
        body = self._inject_widget(html).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         f"default-src 'self' {origin} data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
                         f"style-src 'self' 'unsafe-inline' {origin} https://fonts.googleapis.com; "
                         f"font-src 'self' {origin} https://fonts.gstatic.com data:; img-src 'self' {origin} data: blob:; "
                         f"media-src 'self' {origin} data: blob:; connect-src 'self'; "
                         f"frame-src 'self' https://www.google.com")
        self.end_headers()
        self.wfile.write(body)
        return True

    def _fallback_page(self, path: str, origin: str) -> str | None:
        """A page the snapshot does not hold (galaxytoyota.in/insurance was blocked at both captures): the site's own
        header and footer (from the captured home page) around a plain section with the crawler's text for that page,
        or the persona catalogue's "mirror_text", and a link to the live page. Never the home page in its place: the
        visitor must see that the page changed (2026-12-03 owner: "insurance ka page nahi open ho raha")."""
        import html as _h  # noqa: PLC0415
        home = _snapshot_pages().get("/")
        key = path.rstrip("/") or "/"
        p = getattr(self.server, "persona", PERSONA)
        entry = next((x for x in (p.get("pages") or {}).get("list") or [] if x.get("path") == key), None)
        crawl = _crawl_pages().get(key)
        title = (entry or {}).get("title") or ((crawl or {}).get("title") or "").split("|")[0].strip() \
            or key.strip("/").split("/")[-1].replace("-", " ").title() or "Galaxy Toyota"
        lines = [x.strip() for x in ((crawl or {}).get("text") or "").splitlines() if x.strip()][:80] \
            or list((entry or {}).get("mirror_text") or [])
        body = "".join(f"<p style=\"margin:0 0 12px;line-height:1.6\">{_h.escape(x)}</p>" for x in lines) or (
            "<p style=\"margin:0 0 12px\">This page is available on the Galaxy Toyota website.</p>")
        main = (f'<main data-hhbot-fallback="1" style="max-width:960px;margin:0 auto;padding:140px 20px 60px;font-family:inherit">'
                f'<h1 style="font-size:32px;font-weight:700;margin:0 0 20px">{_h.escape(title)}</h1>{body}'
                f'<p style="margin-top:24px"><a href="{origin}{key}" target="_blank" rel="noopener" '
                f'style="color:#eb0a1e;font-weight:600">Open this page on galaxytoyota.in &rarr;</a></p></main>')
        if home:
            h_end = home.find("</header>")
            f_start = home.rfind("<footer")
            if h_end > 0 and f_start > h_end:
                return home[:h_end + 9].replace("<title>", f"<title>{_h.escape(title)} | ", 1) + main + home[f_start:]
            if not home:
                return None
        return (f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{_h.escape(title)} | Galaxy Toyota</title></head>"
                f"<body style=\"font-family:system-ui,sans-serif\">{main}</body></html>")

    def _site_mirror(self) -> None:
        if not self._proxy_site("/", ""):
            self._json(404, {"error": "persona has no website url (knowledge.website)"})

    def _mirror_on(self) -> bool:
        """The site preview/proxy is a dev tool: on by default only on loopback, never behind a proxy
        unless HUMAN_BOT_SITE_MIRROR=1 (it relays the dealer site through this origin)."""
        return bool(getattr(self.server, "mirror", False))

    # ------------------------------------------------------------------ routes
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")
        # a public https site embedding a bot on 127.0.0.1 is a "local network" request in Chrome;
        # the preflight must opt in (the user still sees a one-time Allow prompt)
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._responded = False
        _TTS_CTX.provider = None   # handler threads serve several keep-alive requests: no lock carried over
        try:
            return self._get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as ex:  # noqa: BLE001
            sys.stderr.write(f"[error] GET {self.path}: {type(ex).__name__}: {ex}\n")
            traceback.print_exc()
            self.close_connection = True
            if not self._responded:
                self._json(500, {"error": "internal error"})

    def do_POST(self):
        self._responded = False
        _TTS_CTX.provider = None
        try:
            return self._post()
        except BodyTooLarge:
            self._json(413, {"error": f"body too large (max {MAX_BODY // 1024} KB)"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as ex:  # noqa: BLE001
            sys.stderr.write(f"[error] POST {self.path}: {type(ex).__name__}: {ex}\n")
            traceback.print_exc()
            self.close_connection = True
            if not self._responded:
                self._json(500, {"error": "internal error"})

    def _get(self):
        path = urlparse(self.path).path
        if path == "/stt/stream":
            return self._stt_stream()
        if path == "/health":
            p = getattr(self.server, "persona", PERSONA)
            provider = provider_name()
            degraded = []
            if provider == "offline":
                degraded.append("no live LLM provider (offline script)")
            if TTS_LAST.get("error"):
                degraded.append("tts error")
            body = {"ok": not degraded, "degraded": degraded, "persona_id": p.get("id"), "brand": p.get("company"),
                    # The card picks its microphone path from these two: with server STT it records and
                    # posts to /stt; without it, it needs the browser recogniser, which iOS does not have
                    # and Android drops after one utterance. They were loopback-only, so every public
                    # deployment silently fell back to the browser and the mic died after the first turn.
                    # Provider names only; no keys and no operational counters.
                    "stt": stt_status(), "tts": tts_status(),
                    # streaming STT (/stt/stream WebSocket, llm/rt_stt.py): the card uses it when this is true
                    "stt_stream": _stt_stream_on(),
                    "s2s": S2S_DEFAULT,                 # speech-to-speech card by default (HUMAN_BOT_S2S, web/s2s.js)
                    # Avatar provider/ready status is public so the widget knows whether to initialise
                    # Simli live streaming or stay in puppet mode. No keys are exposed.
                    "avatar": {"provider": avatar_status().get("provider"), "ready": avatar_status().get("ready", False),
                               "face_id": avatar_status().get("face_id"), "note": avatar_status().get("note")}}
            if self._admin_ok():  # operational detail stays on the box (or X-Admin-Key)
                body.update({
                    "provider": provider, "persona": p["display_name"], "sessions": len(SESSIONS),
                    "tts_error": TTS_LAST.get("error"), "neha_voice": _neha_status(),
                    "kb": kb_status(), "intents": meaning.status(), "avatar": avatar_status(),
                    "crm": OUTBOX.status() if OUTBOX else {"sink": None, "note": "recording off"},
                    "leads": {"mode": acr_leads.mode(), "url": acr_leads.LEADS_URL, "dry_runs": len(acr_leads.LOG)},
                })
            # Always 200: "degraded" is information for the operator, not a reason for a host's health check
            # to kill the process (Render restarted the bot mid-conversation every time the free LLM keys hit
            # 429, which the offline script covers anyway). ?strict=1 keeps the 503 for a monitoring probe.
            strict = (parse_qs(urlparse(self.path).query).get("strict") or ["0"])[0] in ("1", "true")
            return self._json(503 if strict and not body["ok"] else 200, body)
        if path == "/conversations" or path.startswith("/conversations/"):
            return self._conversations(path)
        if path == "/personas":
            default = getattr(self.server, "persona", PERSONA)
            return self._json(200, {
                "default": default.get("id"),
                "personas": [persona_brief(p) for p in PERSONAS.values()],
            })
        if path == "/tts":
            return self._tts()
        if path == "/tts_voice" and self._is_local():
            # dev/test: which voice speaks this sentence (Neha clip, Edge voice, ElevenLabs). Loopback only.
            q = parse_qs(urlparse(self.path).query)
            self._tts_lock(q)
            text = (q.get("text") or [""])[0].strip()
            voice = (q.get("voice") or [""])[0].strip() or None
            from llm import client as _c  # noqa: PLC0415
            prov = current_tts_provider()
            if _neha_clip(tts_key(text, voice)):
                src = "neha-clip"
            elif prov == "edge":
                v = _c.locked_voice(voice, "edge")
                src = "edge:" + _c.edge_voice_and_text(text, v if v and "Neural" in v else None)[0]
            elif prov == "openai":
                src = f"openai:{_c._OPENAI['model']}/{_c.OPENAI_VOICE}"
            else:
                src = _c.TTS_PROVIDER
            return self._json(200, {"text": text, "voice_param": voice, "source": src})
        if path == "/tts_cues":
            # Lip timeline for a clip the server produced (same text/emo/voice as /tts). Waits briefly for a
            # synthesis in flight; [] means "no word timing, use the analyser".
            q = parse_qs(urlparse(self.path).query)
            self._tts_lock(q)
            text = (q.get("text") or [""])[0].strip()
            voice = (q.get("voice") or [""])[0].strip() or None
            emotion = (q.get("emo") or ["neutral"])[0].strip().lower()
            if emotion not in EMOTIONS:
                emotion = "neutral"
            if voice and voice not in ALLOWED_VOICES:
                voice = None
            if not text or len(text) > 600 or not tts_text_allowed(text, voice):
                return self._json(404, {"cues": []})
            key = tts_key(text, voice, emotion)
            deadline = time.monotonic() + 4.0
            while True:
                if key not in TTS_CUES:
                    tts_cached(key)                # a clip from the disk cache brings its cues along
                with TTS_LOCK:
                    cues = TTS_CUES.get(key)
                    inflight = TTS_INFLIGHT.get(key)
                if cues is not None or inflight is None or inflight.done or time.monotonic() > deadline:
                    break
                time.sleep(0.05)
            # 2026-12-01: voices without word timing (OpenAI). The card estimates each word's time from the clip's own
            # loudness (voiced stretches split by syllables, breaks snapped to pauses) and sends it as
            # &w=start:dur,... one pair per whitespace word of `text`; the viseme aligner turns it into mouth shapes.
            wq = (q.get("w") or [""])[0]
            # timing: "tts" = the voice's own word times (Edge; the card aligns them to the clip's audio), "est" = the
            # card's own estimate from the clip's loudness (already in clip time, never shifted)
            timing = "tts" if cues else ""
            # 2026-12-02 (voice-to-lip timing): better than &w=, the card sends the clip's own 10 ms loudness (&env=, one
            # char per frame) and the text is aligned to it per SYLLABLE (llm/envalign.py: nuclei = loudness peaks,
            # closures in the dips, rests in the pauses). "env" cues are in clip time like "est" (never shifted).
            eq = (q.get("env") or [""])[0]
            if not cues and eq and len(eq) <= 6000 and len(text.split()) <= 150:
                try:
                    from llm import envalign  # noqa: PLC0415
                    cues = envalign.cues(text, envalign.decode_env(eq))
                    timing = "env" if cues else ""
                except Exception:  # noqa: BLE001 - the &w= estimate below still works
                    cues = []
            if not cues and wq and len(wq) < 4000:
                toks = text.split()
                try:
                    pairs = [tuple(float(x) for x in p.split(":", 1)) for p in wq.split(",") if p]
                except ValueError:
                    pairs = []
                if pairs and len(pairs) == len(toks) and len(toks) <= 150 and all(0 <= s < 120 and 0 < d < 10 for s, d in pairs):
                    cues = viseme_cues(text, [(s, d, toks[i]) for i, (s, d) in enumerate(pairs)])
                    timing = "est" if cues else ""
            out = {"cues": cues or [], "map": _mouth_map(), "timing": timing}
            if AVATAR_V2 or (q.get("v2") or [""])[0] in ("1", "true"):
                out["v2"] = viseme_v2(key, cues or [])
            return self._json(200, out)
        if path == "/site":
            # the SPA router must see "/" or it renders its own 404; the mirror lives at "/"
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")   # keep-alive: without it the client waits for a body
            self.end_headers()
            return None
        if path == "/" and self._site_origin() and self._mirror_on():
            # persona has a website: "/" previews the real site with the launcher injected;
            # the legacy full-page UI stays reachable at /index.html
            return self._site_mirror()
        if path in ("/widget.js",):
            f = WEB / "widget.js"
        elif path in ("/embed", "/embed.html"):
            f = WEB / "embed.html"
        elif path in ("/rt", "/rt.html"):             # standalone speech-to-speech card (llm/rt_voice.py, 2026-12-08)
            f = WEB / "rt.html"
        elif path in ("/demo", "/demo.html"):
            f = WEB / "demo.html"
        elif path in ("/clips", "/clips.html"):
            f = WEB / "clips.html"
        elif path in ("/", "/index.html"):
            f = WEB / "index.html"
        elif path.startswith("/avatar_v2/"):
            return self._avatar_v2(path[len("/avatar_v2/"):])
        elif path.startswith("/avatar_3d/"):
            # 3D stage assets (tran_moment/avatar_3d/build_depth.py): depth grid, normal map, matte, backdrop plate
            name = path[len("/avatar_3d/"):]
            if name not in ("mesh.bin", "mesh.json", "normal.png", "matte.png", "bg.png"):
                return self._json(404, {"error": "no such asset"})
            f = FACE_DIR / "avatar_3d" / name
            if not f.is_file():
                return self._json(404, {"error": "no 3d assets built"})
            return self._audio(f.read_bytes(), "application/json; charset=utf-8" if name.endswith(".json") else
                               "image/png" if name.endswith(".png") else "application/octet-stream", cache="no-cache")
        elif path == "/avatar.jpg":   # launcher bubble + header thumbnail: the portrait on black when it exists
            f = FACE_DIR / "prepared" / "face_black.jpg"
            if not f.is_file():
                f = FACE_DIR / "prepared" / "face.jpg"
        elif path.startswith("/avatar_puppet/"):
            # 2D puppet assets (tran_moment/path_b): aligned mouth-shape layers + mouths.json, and the
            # landmark file for eyelids. Whitelisted names only.
            name = path[len("/avatar_puppet/"):]
            # <name>.png | <name>.json | <expression>/fNN.webp (morph frames)
            # jpg: the lip grid atlas; webp: the same layers at ~1-2% of the PNG size (2026-11-26 speed)
            if not re.fullmatch(r"[A-Za-z0-9_]+\.(png|json|jpg|webp)|[A-Za-z0-9_]+/f\d{2}\.webp", name):
                return self._json(404, {"error": "no such asset"})
            base = FACE_DIR
            if name == "face.json":
                f = base / "prepared" / "face.json"
            elif name in ("mouths.json", "reactions.json", "expressions.json"):
                f = base / "path_b" / name
            else:  # mouth shapes first, then expression layers (from the grid), then the warp reaction layers
                for sub in ("mouths", "expressions", "reactions"):
                    f = base / "path_b" / sub / name
                    if f.is_file():
                        break
            if not f.is_file():
                if name == "expressions.json":   # optional manifest (no expression grid for this portrait): no console 404
                    return self._json(200, {})
                return self._json(404, {"error": "no such asset"})
            body = f.read_bytes()
            if name.endswith(".json"):
                # The manifests carry the asset version: the card appends ?v=<version> to every image URL, so
                # a rebuilt portrait is never mixed with images a browser cached from the previous one
                # (seen 2026-11-03: old base.png under new expression layers).
                try:
                    obj = json.loads(body.decode("utf-8"))
                    obj["version"] = puppet_version()
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                except ValueError:
                    pass
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if name.endswith(".png") else "image/webp" if name.endswith(".webp") else "image/jpeg" if name.endswith(".jpg") else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if name.endswith(".json") or not parse_qs(urlparse(self.path).query).get("v"):
                self.send_header("Cache-Control", "no-cache, must-revalidate")   # manifests and unversioned images: revalidate
                self.send_header("ETag", '"%x-%x"' % (f.stat().st_mtime_ns, len(body)))
            else:
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")  # versioned image URL
            self._cors()  # the voice widget on another origin reads face.json for its blink/mouth placement
            self.end_headers()
            return self.wfile.write(body)
        elif path.startswith("/avatar_puppet_v2/"):
            # ?face=v2 TEST (embed.html FV2, 2026-12-09): the second mouth set, <FACE_DIR>/path_b_v2 (mouths.json + mouths/
            # <shape>.png|webp|jpg, same schema as path_b). Mouth layers only: every other puppet asset stays on
            # /avatar_puppet/. A 404 here makes the card fall back to path_b.
            name = path[len("/avatar_puppet_v2/"):]
            if not re.fullmatch(r"[A-Za-z0-9_]+\.(png|json|jpg|webp)", name):
                return self._json(404, {"error": "no such asset"})
            base = FACE_DIR / "path_b_v2"
            f = base / name if name == "mouths.json" else base / "mouths" / name
            if not f.is_file():
                if name == "mouths.json":   # no v2 set built: an empty manifest (the card uses path_b), no console 404
                    return self._json(200, {})
                return self._json(404, {"error": "no such asset"})
            body = f.read_bytes()
            if name.endswith(".json"):
                try:   # asset version = newest file of the set: a rebuilt set is never mixed with cached images
                    obj = json.loads(body.decode("utf-8"))
                    mt = max([f.stat().st_mtime_ns] + [p.stat().st_mtime_ns for p in (base / "mouths").glob("*") if p.is_file()])
                    obj["version"] = "v2-%x" % mt
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                except (ValueError, OSError):
                    pass
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if name.endswith(".png") else "image/webp" if name.endswith(".webp") else "image/jpeg" if name.endswith(".jpg") else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if name.endswith(".json") or not parse_qs(urlparse(self.path).query).get("v"):
                self.send_header("Cache-Control", "no-cache, must-revalidate")
            else:
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self._cors()
            self.end_headers()
            return self.wfile.write(body)
        elif path.startswith("/avatar_clips/"):
            # reaction clips + manifest (tran_moment/prepared/clips); names are whitelisted, no traversal
            name = path[len("/avatar_clips/"):]
            # <clip>.track.json: the per-frame mouth box of a talking-body take (embed.html always-video, 2026-11-28)
            # .webm: the motion-3D clips with an alpha channel (2026-12-01: her warm sunlight backdrop is CSS, animated)
            if not re.fullmatch(r"[a-z0-9_]+(\.track)?\.(mp4|json)|[a-z0-9_]+\.webm", name):
                return self._json(404, {"error": "no such clip"})
            # ?set=neha (default: synthesized from the CGI portrait) | ?set=sample (presenter footage, test only)
            clip_set = parse_qs(urlparse(self.path).query).get("set", ["neha"])[0]
            # neha_lp: the LivePortrait reaction videos over the puppet (liveportrait/scripts/lp_clips.py, 2026-11-26)
            folder = {"neha": "clips_neha", "neha_video": "clips_neha", "neha_render": "clips_neha_render", "sample": "clips",
                      "neha_lp": "clips_neha_lp"}.get(clip_set)
            if not folder:
                return self._json(404, {"error": "unknown clip set"})
            f = FACE_DIR / "prepared" / folder / name
            merged = None
            if clip_set == "neha_lp":   # LTX reaction takes over the lp set while clips_neha_ltx/ACTIVE exists
                f, merged = m3_overlay_resolve(HERE.parents[1], f, name)
            if merged is None and not f.is_file():
                return self._json(404, {"error": "no such clip"})
            if name.endswith(".webm"):   # Range support (the card seeks the parked take back to 0)
                return self._audio(f.read_bytes(), "video/webm", cache="public, max-age=3600")
            body = merged if merged is not None else f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4" if name.endswith(".mp4") else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            return self.wfile.write(body)
        elif path.startswith("/avatar_talk/"):
            # pre-rendered lip-sync videos (MuseTalk, 2026-11-28): tran_moment/prepared/talk_videos/<sha1(text)[:16]>.mp4
            # + index.json {text: file}; embed.html plays one muted, slaved to the sentence's /tts audio
            # 2026-12-02 neural clips (LatentSync, human_bot/tools/import_neural_clips.py): entries are objects
            # {"f": mp4, "a": VP9-alpha webm, "p": provider, "v": "" | "en", "prof": TTS settings profile}, keyed by the
            # normalised sentence (+ "|en"); an entry made on another voice profile is dropped here, so a voice change
            # never shows lips that do not match the audio. HUMAN_BOT_TALK_VIDEOS: another folder (test servers).
            name = path[len("/avatar_talk/"):]
            if not re.fullmatch(r"[a-f0-9]{16}\.(mp4|webm)|index\.json", name):
                return self._json(404, {"error": "no such video"})
            f = Path(os.getenv("HUMAN_BOT_TALK_VIDEOS") or FACE_DIR / "prepared" / "talk_videos") / name
            if not f.is_file():
                if name == "index.json":   # no videos rendered: an empty index, not a 404 the console logs on every load
                    return self._json(200, {})
                return self._json(404, {"error": "no such video"})
            if name.endswith(".json"):
                idx = json.loads(f.read_text(encoding="utf-8"))
                prof: dict = {}

                def _same_voice(e) -> bool:
                    if not isinstance(e, dict) or not e.get("prof"):
                        return True
                    p = e.get("p") or "openai"
                    if p not in prof:
                        try:
                            prof[p] = _tts_client.tts_cache_profile(p)
                        except Exception:  # noqa: BLE001
                            prof[p] = None
                    return prof[p] == e["prof"]
                return self._json(200, {k: v for k, v in idx.items() if _same_voice(v)} if isinstance(idx, dict) else {})
            return self._audio(f.read_bytes(), "video/webm" if name.endswith(".webm") else "video/mp4",
                               cache="public, max-age=3600")   # Range support: the card seeks
        elif path == "/avatar_idle.mp4":
            # optional pre-rendered idle loop (breathing, blinks, sway) of the same portrait;
            # the card falls back to CSS motion on the still when this 404s
            f = FACE_DIR / "prepared" / "idle.mp4"
            if not f.is_file():
                return self._json(404, {"error": "no idle loop rendered yet"})  # never fall through to the site proxy
        elif path == "/avatar_bubble.mp4":
            # the launcher bubble's living portrait: a 200x200 muted ping-pong loop of the same Neha portrait
            # (tran_moment/prepared/bubble.mp4, ~40 KB). widget.js shows the still /avatar.jpg when this 404s.
            f = FACE_DIR / "prepared" / "bubble.mp4"
            if not f.is_file():
                return self._json(404, {"error": "no bubble loop"})
            return self._audio(f.read_bytes(), "video/mp4", cache="public, max-age=3600")   # a re-render shows within the hour
        elif path == "/avatar_bubble_v2.mp4":
            # widget.js data-face="v2" (TEST 2026-12-09): a calm closed-lip loop cut from two whole-head idle takes
            # (prepared/bubble_v2.mp4, photo pose at both ends: no jump at the loop); 404 -> the widget uses the old loop
            f = FACE_DIR / "prepared" / "bubble_v2.mp4"
            if not f.is_file():
                return self._json(404, {"error": "no bubble loop"})
            return self._audio(f.read_bytes(), "video/mp4", cache="public, max-age=3600")   # a re-render shows within the hour
        else:
            # Anything else is a file inside human_bot/web only. The path is resolved and confined:
            # "/web/../../voice_clone/.env" used to be served (2026-11-02 audit).
            rel = path.lstrip("/").removeprefix("human_bot/").removeprefix("web/")
            f = (WEB_ROOT / rel).resolve()
            if not f.is_relative_to(WEB_ROOT) or f.suffix not in STATIC_TYPES or f.name.startswith("."):
                f = None
        if f is not None and f.is_file():
            body = f.read_bytes()
            if AVATAR_V2 and f.name == "embed.html":   # HUMAN_BOT_AVATAR_V2=1: v2 is the card's default (?avatar=v1 opts out)
                body = body.replace(b"/*AV2_DEFAULT*/false", b"true")
            if BODY_DEFAULT == "half" and f.name == "embed.html":   # HUMAN_BOT_BODY=half: the half-body framing by default
                body = body.replace(b'/*BODY_DEFAULT*/""', b'"half"')
            if UI_DEFAULT and f.name in ("embed.html", "widget.js"):
                body = body.replace(b'/*UI_DEFAULT*/""', ('"' + UI_DEFAULT + '"').encode("ascii"))
            if S2S_DEFAULT and f.name == "embed.html":   # HUMAN_BOT_S2S=1: speech-to-speech (web/s2s.js) by default
                body = body.replace(b'/*S2S_DEFAULT*/""', b'"1"')
            if AVATAR_DEFAULT and f.name in ("embed.html", "widget.js"):   # HUMAN_BOT_AVATAR_DEFAULT=th: the bubble opens that face
                body = body.replace(b'/*AVATAR_DEFAULT*/""', ('"' + AVATAR_DEFAULT + '"').encode("ascii"))
            if BLINK_DEFAULT and f.name == "embed.html":   # HUMAN_BOT_BLINK: the card's blink budget defaults
                body = body.replace(b'/*BLINK_DEFAULT*/""', ('"' + BLINK_DEFAULT + '"').encode("ascii"))
            ctype = STATIC_TYPES.get(f.suffix, "application/octet-stream")
            text = f.suffix in (".html", ".js", ".css", ".json", ".svg")
            etag = '"%x-%x"' % (f.stat().st_mtime_ns, len(body))
            # Widget code and pages change often during development: browsers revalidate on every load
            # (ETag -> 304, no body) so a reload always shows the current card. Media stays cacheable,
            # except the portrait itself, which must follow a rebuild immediately.
            if text or path == "/avatar.jpg":
                # weak compare: a proxy (Render) turns our ETag into W/"..." and the browser echoes that form
                inm = [t.strip().removeprefix("W/") for t in (self.headers.get("If-None-Match") or "").split(",")]
                if etag in inm:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "no-cache, must-revalidate")
                    self._cors()
                    self.end_headers()
                    return None
            # text assets gzip 3-4x (the 93 KB card is ~25 KB on the wire): less time on a phone network
            encoding = None
            if text and len(body) > 2048 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                body = gzip_static(str(f), etag, body)   # compressed once per file version, not per request
                encoding = "gzip"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            self._cors()
            if text or path == "/avatar.jpg":
                self.send_header("Cache-Control", "no-cache, must-revalidate")
                self.send_header("ETag", etag)
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            return self.wfile.write(body)
        if self._mirror_on() and self._proxy_site(path, urlparse(self.path).query):
            return None
        return self._json(404, {"error": "not found"})

    def _avatar_v2(self, name: str) -> None:
        """Avatar v2 reference pack (tran_moment/avatar_v2/pack): manifest, atlas, own base/landmarks for a new
        portrait, the per-viseme reference frames. Whitelisted names only; versioned image URLs are immutable."""
        if not re.fullmatch(r"(pack\.json|atlas\.jpg|base\.png|face\.json|sheet\.png|frames/[A-Za-z]{1,3}\.png)", name):
            return self._json(404, {"error": "no such asset"})
        f = AVATAR_V2_DIR / name
        if not f.is_file():
            return self._json(404, {"error": "no such asset"})
        body = f.read_bytes()
        if name == "pack.json":
            try:   # the card asks for the default only through here: HUMAN_BOT_AVATAR_V2
                obj = json.loads(body.decode("utf-8"))
                obj["default"] = AVATAR_V2
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            except ValueError:
                pass
        ctype = {".json": "application/json; charset=utf-8", ".jpg": "image/jpeg", ".png": "image/png"}[f.suffix]
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if f.suffix == ".json" or not parse_qs(urlparse(self.path).query).get("v"):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        else:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self._cors()
        self.end_headers()
        return self.wfile.write(body)

    def _avatar(self, path: str, body: dict) -> None:
        """Browser ↔ avatar-vendor relay for the live talking-head stream (keys stay here)."""
        if simli_avatar.enabled():
            # Simli: server mints a session token; the browser SDK does WebRTC and we stream PCM audio.
            # The face is the server's: a client-chosen face_id would bill minutes on any face.
            try:
                if path == "/avatar/start":
                    return self._json(200, simli_avatar.start_stream(None))
                if path in ("/avatar/stop", "/avatar/say", "/avatar/sdp", "/avatar/ice"):
                    return self._json(200, {"ok": True, "note": "handled in the browser SDK for simli"})
            except simli_avatar.AvatarUnavailable as ex:
                return self._json(503, {"error": str(ex)[:300], "fallback": "puppet"})
            return self._json(404, {"error": "not found"})
        if not did_avatar.enabled():
            return self._json(503, {"error": "avatar stream disabled", "fallback": "puppet"})
        sid, sess = str(body.get("id") or ""), str(body.get("session_id") or "")
        try:
            if path == "/avatar/start":
                return self._json(200, did_avatar.start_stream())
            if not sid:
                return self._json(400, {"error": "id required"})
            if path == "/avatar/sdp":
                return self._json(200, did_avatar.send_answer(sid, sess, body.get("answer") or {}))
            if path == "/avatar/ice":
                return self._json(200, did_avatar.send_ice(sid, sess, body.get("candidate") or {}))
            if path == "/avatar/say":
                text = str(body.get("text") or "").strip()
                if not text:
                    return self._json(400, {"error": "text required"})
                if not tts_text_allowed(text, None):
                    return self._json(403, {"error": "only text produced by this server can be spoken"})
                return self._json(200, did_avatar.say(sid, sess, text, None))  # server-side voice only (female)
            if path == "/avatar/stop":
                return self._json(200, did_avatar.stop_stream(sid, sess))
        except did_avatar.AvatarUnavailable as ex:
            return self._json(503, {"error": str(ex)[:300], "fallback": "puppet"})
        return self._json(404, {"error": "not found"})

    def _stt(self) -> None:
        """Raw audio body (webm/opus, mp4 or wav) -> {"text": ...}; 503 tells the card to use the browser recogniser."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        mime = (self.headers.get("Content-Type") or "audio/webm").split(";")[0].strip() or "audio/webm"
        if not n or n > 8_000_000:
            self.close_connection = True  # body not consumed
            return self._json(400, {"error": "audio body required (max 8 MB)"})
        audio = self.rfile.read(n)
        t0 = time.perf_counter()
        sid = (parse_qs(urlparse(self.path).query).get("session_id") or [""])[0]
        s = get_session(sid) if sid else None
        try:
            text = transcribe(audio, mime, _stt_prompt_for(s))
            if urdu_deva.has_urdu(text):
                text = urdu_deva.to_devanagari(text)
        except STTUnavailable as ex:
            return self._json(503, {"error": str(ex)[:200]})
        # Recording: the raw utterance is kept with the conversation when the card tells us which one it is.
        if s and text.strip():
            s.prefetch_knowledge(text)  # the kb lookup runs while the card is still deciding the turn has ended
        if s and s.audio_dir and text.strip():
            ext = "webm" if "webm" in mime else "mp4" if "mp4" in mime else "wav"
            name = f"u{len(s.audio_files):03d}.{ext}"
            try:
                (s.audio_dir / name).write_bytes(audio)
                s.audio_files.append(name)
                s.pending_audio = name
            except OSError:
                pass
        return self._json(200, {"text": text, "ms": int((time.perf_counter() - t0) * 1000), **eot_fields(text)})

    def _stt_stream(self) -> None:
        """WebSocket /stt/stream?session_id=...: the card streams the turn's PCM (24 kHz mono 16-bit) while the
        customer talks and commits at its own end-of-speech point; this relays to an OpenAI realtime transcription
        session (llm/rt_stt.py) and answers with the words in a few hundred ms. The API key stays here.
        Anything wrong (flag off, no key, bad session, OpenAI unreachable) and the card uses POST /stt as before."""
        if not _stt_stream_on():
            return self._json(404, {"error": "streaming stt is off"})
        if (self.headers.get("Upgrade") or "").lower() != "websocket" or not self.headers.get("Sec-WebSocket-Key"):
            return self._json(400, {"error": "websocket upgrade required"})
        sid = (parse_qs(urlparse(self.path).query).get("session_id") or [""])[0]
        s = get_session(sid) if sid else None
        if not s:
            return self._json(403, {"error": "unknown session"})
        if not rate_check(self.client_ip(), session_call=True):
            return self._json(429, {"error": "too many requests"})
        with _RT_LOCK:
            old = _RT_STREAMS.pop(sid, None)
            if len(_RT_STREAMS) >= RT_MAX_STREAMS:
                return self._json(503, {"error": "busy"})
        if old:                                    # one stream per conversation: a reconnect replaces the old one
            old.b.close()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", rt_stt.accept_key(self.headers["Sec-WebSocket-Key"]))
        BaseHTTPRequestHandler.end_headers(self)   # no CSP/CORP headers on a 101
        self.close_connection = True
        conn = self.connection
        conn.settimeout(RT_IDLE_S)                 # the card pings every 20 s; a dead tab frees the thread
        browser = rt_stt.WS(self.rfile.read, conn.sendall, lambda: None, client=False)

        def score(text: str, prefix: str, final: bool) -> tuple[str, dict]:
            if _STT_NOISE_RT.match(text) or _rt_echoes_phone_sample(text):
                return "", {}
            prompt = relay.up.prompt if relay.up else None
            if _rt_echoes_prompt(text, prompt):
                return "", {"batch": True}         # the prompt read back (a faint "haan"): the batch path decides
            if not final and _rt_prompt_run(text, prompt):
                return "", {}                      # unfinished words that read like the prompt: wait for the transcript
            if _rt_wrong_script(text):            # Urdu script: the batch path asks again with language=hi
                return "", {"batch": True}
            full = (prefix + " " + text).strip()
            if full and final is not None:
                s.prefetch_knowledge(full)         # same as /stt: the kb lookup starts before the turn has ended
            return text, eot_fields(full)

        relay = rt_stt.Relay(browser, _rt_key(), prompt_fn=lambda: _stt_prompt_for(s) or _RT_STT_PROMPT,
                             score=score, log=lambda m: sys.stderr.write(m + "\n"))
        with _RT_LOCK:
            _RT_STREAMS[sid] = relay
        t0 = time.time()
        try:
            relay.run()
        finally:
            with _RT_LOCK:
                if _RT_STREAMS.get(sid) is relay:
                    _RT_STREAMS.pop(sid, None)
            st = relay.stats
            sys.stderr.write(f"[rt-stt] stream closed after {time.time() - t0:.0f}s: {st['commits']} commits, "
                             f"{st['early']} early, {st['audio_bytes'] / 48000:.1f}s audio\n")

    def _is_local(self) -> bool:
        """A caller on this box. Never true behind a proxy (2026-11-30 audit): X-Forwarded-For: 127.0.0.1 from any
        visitor, or a same-host tunnel (cloudflared) whose socket is loopback, read every conversation (PII)."""
        return not BEHIND_PROXY and bool(self.client_address) and self.client_address[0] in LOOPBACK

    def _admin_ok(self) -> bool:
        import hmac  # noqa: PLC0415
        key = self.headers.get("X-Admin-Key") or ""
        return self._is_local() or (bool(ADMIN_KEY) and hmac.compare_digest(key.encode(), ADMIN_KEY.encode()))

    def _conversations(self, path: str) -> None:
        """Structured records for the CRM / dashboard. Loopback or X-Admin-Key only."""
        if not STORE:
            return self._json(404, {"error": "recording is off (HUMAN_BOT_RECORD=0)"})
        if not self._admin_ok():
            return self._json(403, {"error": "admin only"})
        q = parse_qs(urlparse(self.path).query)
        rest = path[len("/conversations"):].strip("/")
        if not rest:
            rows = STORE.list(limit=int((q.get("limit") or ["50"])[0] or 50), visitor_id=(q.get("visitor") or [None])[0],
                              phone=(q.get("phone") or [None])[0])
            return self._json(200, {"conversations": rows, "count": len(rows)})
        parts = rest.split("/")
        conv = STORE.get(parts[0])
        if not conv:
            return self._json(404, {"error": "no such conversation"})
        if len(parts) == 1:
            return self._json(200, conv)
        if len(parts) == 3 and parts[1] == "audio" and re.fullmatch(r"[A-Za-z0-9_.-]+", parts[2]) and conv.get("audio_dir"):
            f = Path(conv["audio_dir"]) / parts[2]
            if f.is_file():
                body = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", {"mp3": "audio/mpeg", "webm": "audio/webm", "mp4": "audio/mp4", "m4a": "audio/mp4", "wav": "audio/wav"}.get(f.suffix[1:], "application/octet-stream"))
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers()
                return self.wfile.write(body)
        return self._json(404, {"error": "not found"})

    def _post(self):
        path = urlparse(self.path).path
        ip = self.client_ip()
        if not rate_check(ip, session_call=(path in ("/session", "/avatar/start"))):
            self.close_connection = True
            return self._json(429, {"error": "too many requests"})
        if path == "/stt":
            return self._stt()
        body = self._body()

        if path == "/api/v1/leads" and self._mirror_on():
            # 2026-11-25 demo: in the LOCAL preview the dealer site's own form posts here (its origin is rewritten),
            # never to the live API. Answer like the site's API so the demo shows its real "request sent" screen;
            # nothing is forwarded (Neha's own lead goes through crm/acr_leads.py in its configured mode).
            demo_id = "DEMO-" + uuid.uuid4().hex[:8].upper()
            sys.stderr.write(f"[mirror] site form lead kept locally, NOT sent to the live site ({demo_id}, {len(body)} bytes)\n")
            return self._json(200, {"success": True, "lead_id": demo_id, "message": "Demo: request received locally (not sent)"})

        if path.startswith("/avatar/"):
            return self._avatar(path, body)
        if path == "/session":
            default = getattr(self.server, "persona", PERSONA)
            pid = body.get("persona")
            persona = (PERSONAS.get(pid) if isinstance(pid, str) else None) or default
            context = clean_context(body.get("sessionContext") or body.get("context") or {})
            s = new_session(context, persona)
            # ONE voice for the whole conversation: the provider is locked here (main voice unless it is known to be
            # down) and every clip of this call, greeting to goodbye, is made by it
            s.tts_provider = _TTS_CTX.provider = _tts_client.tts_session_provider()
            if s.tts_provider == "openai":   # the first sentence finds an open TLS connection to the speech API
                threading.Thread(target=_tts_client.openai_tts_prewarm, daemon=True, name="tts-prewarm").start()
            model = ((context.get("page") or {}).get("model") or "").strip()
            model = model.replace("Hyundai ", "").replace("hyundai ", "")
            # the loader derives "model" from the page slug; only a real car name may enter the greeting
            # ("Aapki Demo.Html mein kya kaam karwana hai?" was heard on the demo page)
            if model and not any(w in KNOWN_CARS for w in model.lower().split()):
                model = ""
            service = (persona.get("business_type") or "sales") == "service"
            # returning customer: earlier conversations by visitor id feed the prompt and the greeting
            s.visitor_id = context.get("visitor", "")
            if STORE and RECALL and s.visitor_id:
                s.recalled = STORE.recall(visitor_id=s.visitor_id, limit=3)
                s.recall_block = STORE.recall_block(s.recalled)
            last = s.recalled[0] if s.recalled else None
            if last and (last.get("car") or last.get("problem")):
                car = last.get("car") or "gaadi"
                if service and last.get("problem"):
                    opener = (f"Namaste, wapas swagat hai! Main {persona['display_name']}. Pichli baar aapki {car} ki "
                              f"{last['problem']} ki baat hui thi. Kya woh theek ho gayi?")
                elif service:
                    opener = (f"Namaste, wapas swagat hai! Main {persona['display_name']}. Pichli baar aapki {car} ki baat hui thi. "
                              "Aaj kya karwana hai?")
                else:
                    opener = (f"Namaste, wapas swagat hai! Main {persona['display_name']}. Pichli baar aap {car} dekh rahe the. "
                              "Wahin se aage baat karein?")
            elif model and service:
                opener = (f"Namaste! Main {persona['display_name']}, {persona['company']} se. "
                          f"Aapki {model} mein kya kaam karwana hai?")
            elif model:
                opener = (f"Namaste! Main {persona['display_name']}, {persona['company']} se. "
                          f"{model} ke baare mein hi baat karni hai?")
            elif service:
                opener = SERVICE_OPENER.format(name=persona["display_name"], company=persona["company"])
            elif persona.get("greeting"):   # the persona's own opening line (Galaxy Toyota: the brand greeting)
                opener = persona["greeting"]
            else:
                opener = (f"Namaste! Main {persona['display_name']}, {persona['company']} se. "
                          "Aap kaunsi car dekh rahe hain?")
            greeting = humanize(
                opener,
                # a returning-customer opener carries the recap sentence; the 14-word cap would cut it
                max_words=32 if last else (SERVICE_OPENER_WORDS if service and not model else persona["conversation"]["max_words_first_turn"]),
                language=s.language,
                female=is_female(persona),
            )
            chunks = [{"text": c, "emotion": emotion_of(c),
                       "gesture": pick_gesture(persona["avatar"]["gestures"], emotion_of(c), i, c)}
                      for i, c in enumerate(delivery_chunks(greeting))]
            if STORE:
                # Recording is disclosed in the first breath (DPDP): a separate short chunk after the greeting.
                if SPOKEN_DISCLOSURE:
                    line = DISCLOSURE["service" if service else "sales"]
                    chunks.append({"text": line, "emotion": "neutral", "gesture": "small_nod"})
                    greeting = greeting + " " + line
                s.consent = True  # disclosed (spoken, or the card's footer note); continuing is the customer's consent
                s.audio_dir = STORE.audio_dir_for(s.id)
            s.transcript.append({"role": "assistant", "text": greeting, "t": time.time()})
            # start the greeting's clips now; the card asks for them a few hundred ms from here
            for c in chunks:
                prefetch_tts([c["text"]], emotion=c["emotion"])
            return self._json(200, {
                "session_id": s.id,
                "greeting": greeting,
                "chunks": chunks,
                "provider": provider_name(),
                "persona": persona_brief(persona),
                "returning": bool(s.recalled),
                "recording": bool(STORE),
                # the card sends `p` back with every /tts and never falls back to the browser voice while it is set
                "tts": {"provider": s.tts_provider, "voice": tts_voice_label(s.tts_provider)},
            })

        if path == "/end":
            sid = body.get("session_id")
            s = get_session(sid) if isinstance(sid, str) else None
            if not s:
                return self._json(404, {"error": "unknown session"})
            with SESSIONS_LOCK:
                SESSIONS.pop(s.id, None)
            try:
                popup.settle(s)                          # a confirmed request form still on the screen: filed, once
            except Exception as ex:  # noqa: BLE001
                print(f"[popup] lead not filed at the end: {type(ex).__name__}", flush=True)
            if any(t.get("role") == "user" for t in s.transcript):
                try:
                    s.analysis = analyze(s.transcript)
                except Exception:  # noqa: BLE001
                    s.analysis = None
                # the record (clips, merge) completes in the background; the card is not kept waiting
                threading.Thread(target=persist, args=(s, True), daemon=True, name="memory-end").start()
                return self._json(200, {"ok": True, "conversation_id": s.id, "turns": sum(1 for t in s.transcript if t.get("role") == "user"),
                                        "lead": (s.analysis or {}).get("lead_status")})
            return self._json(200, {"ok": True, "conversation_id": None, "turns": 0})

        if path == "/chat":
            return self._chat(body)

        if path == "/rt/session":                    # speech-to-speech: a short-lived key for the browser's WebRTC call
            return self._rt_session(body)
        if path == "/rt/tool":
            return self._rt_tool(body)
        if path == "/rt/turn":                       # S2S card: a finished turn's words, into the conversation record
            return self._rt_turn(body)

        if path == "/lead":
            return self._lead(body)
        if path == "/popup":                         # web/popup.js: does this customer turn ask for a request form?
            return self._popup(body)
        if path == "/lead/popup":
            return self._lead_popup(body)
        if path == "/lead/site":
            return self._lead_site(body)

        if path == "/analyze":
            sid = body.get("session_id")
            s = get_session(sid) if isinstance(sid, str) else None
            if not s:
                return self._json(404, {"error": "unknown session"})
            return self._json(200, analyze(s.transcript))

        return self._json(404, {"error": "not found"})

    # ------------------------------------------------------------------ voice
    def _tts_lock(self, q: dict) -> None:
        """?p=<provider>: the conversation's locked voice (from /session). A card that does not send it (older
        page, widget) gets the server's current voice for that clip; never a mid-sentence fallback either way."""
        p = (q.get("p") or [""])[0].strip().lower()
        _TTS_CTX.provider = p if p in _tts_client.TTS_CHAIN else None

    def _tts(self) -> None:
        q = parse_qs(urlparse(self.path).query)
        self._tts_lock(q)
        text = (q.get("text") or [""])[0].strip()
        voice = (q.get("voice") or [""])[0].strip() or None
        if not text or len(text) > 600:
            return self._json(400, {"error": "text required (max 600 chars)"})
        if not rate_check(self.client_ip()):
            return self._json(429, {"error": "too many requests"})
        if voice and voice not in ALLOWED_VOICES:
            voice = None  # female Indian voices only; an unknown voice falls back to the server's
        emotion = (q.get("emo") or ["neutral"])[0].strip().lower()
        if emotion not in EMOTIONS:
            emotion = "neutral"
        if not tts_text_allowed(text, voice):
            # Only sentences this server produced are synthesized: /tts is not an open text-to-speech API.
            return self._json(403, {"error": "only text produced by this server can be spoken"})
        job = tts_job(text, voice, emotion)
        if (q.get("prefetch") or [""])[0]:
            return self._json(202, {"started": True})  # the card warms a sentence; it will play it from /tts later
        with TTS_LOCK:
            cached = tts_cached(tts_key(text, voice, emotion))
        # ONE VOICE (2026-12-02 owner: "in between it changes voice"): every clip says which voice made it, so the
        # card / a QA run can check that a conversation never mixes two (tests/test_one_voice.py)
        self._tts_voice_hdr = clip_voice_label(job.provider if not cached else current_tts_provider(), voice, emotion,
                                               "cache" if cached else "fresh")
        if cached:
            return self._audio(cached)  # whole clip: Content-Length + byte ranges (iOS probes with Range)
        # Stream: the first chunk arrives ~1 s in; the browser's <audio> starts playing it while the rest
        # is still being synthesized. Chunked framing lets a proxy pass it through and the browser tell a
        # finished clip from a cut one.
        # the locked voice retries for up to TTS_LOCKED_BUDGET_S; a little more for the stream itself, never 30 s
        chunks = job.stream(timeout_s=_tts_client.TTS_LOCKED_BUDGET_S + 4)
        try:
            first = next(chunks)
        except (TTSUnavailable, StopIteration) as ex:
            # "fallback": "none": a card with a locked voice shows the caption instead of using another voice
            return self._json(503, {"error": str(ex)[:220] or "empty audio",
                                    "fallback": "none" if _TTS_CTX.provider else "browser"})
        self.send_response(200)
        self.send_header("Content-Type", self._audio_type(first))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("X-TTS-Voice", clip_voice_label(job.info.get("provider") or job.provider, voice, emotion, "fresh"))
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("X-Accel-Buffering", "no")
        self._cors()
        self.end_headers()
        try:
            self._chunk(first)
            for chunk in chunks:
                self._chunk(chunk)
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TTSUnavailable):
            self.close_connection = True  # the card cut in (barge-in) or Edge died mid-clip: the stream ends unterminated

    def _chunk(self, data: bytes) -> None:
        self.wfile.write(b"%x\r\n" % len(data))
        self.wfile.write(data)
        self.wfile.write(b"\r\n")
        self.wfile.flush()

    @staticmethod
    def _audio_type(audio: bytes) -> str:
        return "audio/wav" if audio[:4] == b"RIFF" else "audio/mpeg" if audio[:3] == b"ID3" or audio[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2") else "application/octet-stream"

    def _audio(self, audio: bytes, ctype: str | None = None, cache: str = "private, max-age=86400") -> None:
        """A complete clip, with single-range support (iOS Safari probes media with Range: bytes=0-1).
        Also serves the launcher's bubble video (ctype video/mp4): iOS plays no <video> without ranges."""
        ctype = ctype or self._audio_type(audio)
        start, end = 0, len(audio) - 1
        rng = self.headers.get("Range") or ""
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
        partial = False
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), len(audio) - 1)
            else:  # suffix range: last N bytes
                start = max(0, len(audio) - int(m.group(2)))
            if start > end or start >= len(audio):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(audio)}")
                self.send_header("Content-Length", "0")
                self._cors()
                return self.end_headers()
            partial = True
        body = audio[start:end + 1]
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(audio)}")
        if getattr(self, "_tts_voice_hdr", None):
            self.send_header("X-TTS-Voice", self._tts_voice_hdr)
            self._tts_voice_hdr = None
        self.send_header("Cache-Control", cache)
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ chat
    def _file_service_request(self, s: Session, slots: dict) -> str:
        """Submit the collected request (dry or live) and return exactly what Neha says about it.
        Never a made-up reference: a number is spoken only when the backend returned one."""
        page = ((s.context or {}).get("page") or {}).get("url", "")
        en = s.language == "english"
        phone = slots.get("phone", "")
        digits = " ".join(phone) if phone else ""
        fill = site_form.payload(slots)
        s.crm_early = True     # Bitrix24 lead now, not at the end of the call
        t = threading.Timer(1.0, persist, args=(s,))   # after s.service_request is set below (same request, ~ms)
        t.daemon = True
        t.start()
        if site_form.usable(s.context) and site_form.complete(fill):
            # The launcher fills the website's own booking form and submits it (the site posts its usual lead);
            # the server does not post a second copy. /lead/site reports the outcome (or asks for the fallback).
            # Only with a known brand + model: the site cannot pass its vehicle step without them.
            s.site_fill = fill
            s.service_request = {"status": "site_form", "mode": "site_form", "slots": slots, "t": time.time()}
            s.sr_pending = False
            if en:
                return (f"Sure, I'm filling in the website's booking form with your details: {sr_summary(slots, english=True)}. "
                        f"Your request is registered; our team will call you on {digits} shortly.")
            # the last line carries the booked cue, so she ends the booking on a smile (2026-11-26 face check)
            return (f"Ji, main website ka booking form aapki details se bhar ke submit kar rahi hoon: {sr_summary(slots)}. "
                    f"Aapki request note ho gayi, team aapko {digits} par jaldi call karegi.")
        try:
            res = acr_leads.submit(slots, s.id, page)
        except acr_leads.LeadError as ex:
            sys.stderr.write(f"[leads] submit failed for {s.id}: {ex}\n")
            s.service_request = {"status": "failed", "error": str(ex)[:200], "slots": slots, "t": time.time()}
            s.sr_pending = False
            if en:
                return "Sorry, the request didn't go through just now. I'll have the team call you; your number is noted."
            return "Maaf kijiye, abhi request system mein nahi ja paayi. Main team se aapko call karwa deti hoon, aapka number note hai."
        s.service_request = {"status": "sent" if res["sent"] else "queued", "lead_id": res.get("lead_id"), "mode": res["mode"], "slots": slots, "t": time.time()}
        s.sr_pending = False
        if en:
            ref = f", your request number is {res['lead_id']}" if res.get("lead_id") else ""
            return (f"Done{ref}. Your request is noted: {sr_summary(slots, english=True)}. "
                    f"Our team will call you on {digits} shortly.")
        if res.get("lead_id"):
            return (f"Done ji, aapki request number {res['lead_id']} hai, note kar lijiye. "
                    f"{sr_summary(slots)}. Team aapko {digits} par jaldi call karegi.")
        return (f"Done ji. Aapki request note ho gayi: {sr_summary(slots)}. "
                f"Team aapko {digits} par jaldi call karegi.")

    def _rt_session(self, body: dict) -> None:
        """Speech-to-speech (llm/rt_voice.py): the full Toyota prompt (price list included) + the call rules."""
        from llm import rt_voice  # noqa: PLC0415
        from llm.client import OPENAI_BASE as _base, OPENAI_KEY as _key, STT_PROMPT as _stt_prompt  # noqa: PLC0415
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        persona = (s.persona if s and getattr(s, "persona", None) else None) or getattr(self.server, "persona", PERSONA)
        lang = (s.language if s and getattr(s, "language", None) else None) or "hinglish"
        s2s = body.get("mode") == "s2s"
        if s2s:
            # the card's S2S mode (web/s2s.js): only for a live conversation of this server, no figures in the prompt
            # (every fact through toyota_answer). The real key never leaves this process: the reply is the ek_ secret.
            if not s:
                return self._json(404, {"error": "unknown session"})
            greeting = next((t.get("text") or "" for t in s.transcript if t.get("role") == "assistant"), "")
            try:
                names = [m["name"] for m in toyota.data().models]
            except Exception:  # noqa: BLE001
                names = []
            system = rt_voice.s2s_instructions(persona, names, greeting) + popup.draft(s)   # a reconnected call goes on with the booking
            if any(t.get("role") == "user" for t in s.transcript):
                system += "\n\n" + talklang.RULE.get(s.language, "")   # ... and in the same language
        else:
            system = build_system_prompt(persona, lang).replace("{SESSION_CONTEXT}", "") + rt_voice.VOICE_RULES
        try:
            out = rt_voice.mint(_key, _base, system, [], _stt_prompt, s2s=s2s)
        except rt_voice.RealtimeUnavailable as ex:
            print(f"[rt] no session: {str(ex)[:160]}", flush=True)
            return self._json(503, {"error": str(ex)[:300]})
        return self._json(200, out)

    def _rt_tool(self, body: dict) -> None:
        """A tool call from the realtime model, relayed by the browser: Toyota facts or a booking."""
        name = str(body.get("name") or "")
        try:
            args = body.get("arguments")
            args = json.loads(args) if isinstance(args, str) else (args if isinstance(args, dict) else {})
        except ValueError:
            args = {}
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if name == "toyota_info":
            q = str(args.get("question") or "").strip()[:300]
            if not q:
                return self._json(200, {"output": "No question given."})
            text = ""
            try:                                      # the same fixed answers the chained card speaks
                r = toyota.info_answer(q, False, toyota.find_models(q))
                text = (r.line if r else "") or ""
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] toyota_info failed: {ex}", flush=True)
            if not text:                              # else the website knowledge base
                persona = getattr(self.server, "persona", PERSONA)
                kcfg = persona.get("knowledge") or {}
                try:
                    hits = retrieve(kcfg["website_id"], q, k=3, min_score=kcfg.get("min_score")) if kcfg.get("website_id") else []
                except Exception as ex:  # noqa: BLE001
                    print(f"[rt] knowledge lookup failed: {ex}", flush=True)
                    hits = []
                text = knowledge_block(hits, persona.get("company", "Galaxy Toyota"), max_chars=1500) if hits else ""
            return self._json(200, {"output": text or "Not in the dealership data. Offer a callback from the team."})
        if name == "toyota_answer":                   # S2S card: the chained card's exact data answer, else the KB
            q = str(args.get("question") or "").strip()[:300]
            if not q:
                return self._json(200, {"answer": "", "source": "none", "note": "No question given."})
            try:                                  # "which car do I need": from the customer's own turns, whatever the model wrote (2026-12-16)
                own, late = str(body.get("heard") or "").strip()[:300], body.get("recheck") is True
                nr = None
                if s is not None and not rt_safety(q, False, getattr(s, "persona", None)) and not (own and rt_safety(own, False, getattr(s, "persona", None))):
                    said = list(s.transcript)
                    mine = own or (str(said[-1].get("text") or "") if said and said[-1].get("role") == "user" else "")
                    nr = toyota.need_said(s, q, own, rt_english(q, said, own))
                if nr:
                    if late and (getattr(s, "rt_last", None) or ("", ""))[1] == nr.line:
                        return self._json(200, {"answer": "", "source": "none", "corrected": ""})
                    s.rt_last, s.rt_emi = (nr.kind, nr.line), ""
                    print(f"[rt] toyota_answer {nr.kind}", flush=True)
                    return self._json(200, {"answer": nr.line, "source": "dealer_data", "exact": True, "say": nr.line, **({"corrected": "the new car they need, no model chosen yet"} if late else {}),
                                            "note": "Say exactly this, its question included, and nothing else. No other car, no other question, no page."})
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] need flow failed: {ex}", flush=True)
            try:
                heard = str(body.get("heard") or "").strip()[:300]
                q0, corrected = q, ""
                if toyota.own_words(heard):           # "new car lena h" reached the tool as "Hycross new car": the customer's own words
                    q = heard
                    corrected = ("a new car in general, no model named" if toyota.wants_new_car(heard) else "no particular car") if toyota.find_models(q0) and not toyota.CIBIL_RE.search(q0) else ""
                else:
                    q = rt_heard_car(q, heard)
                    corrected = toyota.short_name(toyota.find_models(q)[0]) if q != q0 else ""
                if heard and q != heard and toyota.wants_lineup(heard) and not toyota.wants_lineup(q):
                    q = heard                         # "which cars do you have" reached the tool in other words: the customer's own count
            except Exception as ex:  # noqa: BLE001
                corrected = ""
                print(f"[rt] caption check failed: {ex}", flush=True)
            # no car in the question, and the caption's car is the one the talk is on: the first answer was right already
            if corrected and body.get("recheck") is True and s is not None and not toyota.find_models(q0) \
                    and (getattr(s, "rt_car", None) or [None])[0] == toyota.find_models(q)[0]:
                corrected = ""
            if body.get("recheck") is True and not corrected:   # a late caption that agrees: nothing to look up
                return self._json(200, {"answer": "", "source": "none", "corrected": ""})
            t0 = time.perf_counter()
            text, src, kind = "", "none", ""
            models = []
            try:
                said = list(s.transcript) if s is not None else []
                en = rt_english(q, said, heard)
                plan = not toyota.find_models(q) and RT_PRICE_ASK_RE.search(q) and (RT_PLAN_TALK_RE.search(q) or any(
                    RT_PLAN_TALK_RE.search(str(t.get("text") or "")) for t in [t for t in said if t.get("role") == "user"][-2:]))
                q = rt_topic(q, said)
                models = toyota.find_models(q)
                # "aur uski EMI?": the car the CUSTOMER talked about earlier in this call. 2026-12-10 owner: "doosra model
                # poochte hain to Glanza ka hi batati hai": her own lines counted too (once she said Glanza, every
                # question without a car became Glanza), and "dusra model" / a fuel or line-up question took it as well.
                safe = rt_safety(q0, en, getattr(s, "persona", None))
                r = None
                if s is not None and not safe and not plan:
                    r, q = rt_steps(s, q, en, (getattr(s, "rt_car", None) or toyota.car_in_talk(said) or [""])[0])
                # her own question, a loan answer, or the answer to "which part of the service?": about no car
                asked = not models and (r is not None or (getattr(s, "rt_last", None) or ("",))[0] in ("service_ask", "service_problem_ask", "insurance_ask")
                                        and not RT_CAR_FACT_RE.search(q))
                follow = not asked and not toyota.wants_lineup(q, []) and not models and s is not None and (RT_SAME_CAR_FUEL_RE.fullmatch(q.strip()) is not None or (
                    not RT_OTHER_CAR_RE.search(q) and not toyota.FUEL_RE.search(q) and not toyota.LINEUP_RE.search(q) and not toyota.CTX_OTHER_CAR_RE.search(q)))
                # "Aap kis area mein hain?" "Dwarka": the showroom there, not the car talked about before (real call 2026-12-16)
                # ... nor for "sabse mehngi kaunsi hai" and "ab service ke baare me batao" (Hyryder's facts, same calls)
                if not models and not RT_CAR_FACT_RE.search(q) and (toyota.find_area(q) and len(q.split()) <= 6 or toyota.superlative(q) or toyota.about_service(q) or RT_SEATS_WISH_RE.search(q)):
                    follow = False
                if models and s is not None:
                    s.rt_car = models[:1]             # the car the latest question was about ("Fortuner..." then "uski EMI")
                elif follow and getattr(s, "rt_car", None):
                    models = list(s.rt_car)
                if not models and follow:
                    models = toyota.car_in_talk(s.transcript)    # not past "nayi car leni hai", which starts afresh
                if r is None:
                    r = toyota.info_answer(q, en, models) if not plan and not safe else None
                    # "periodic service" / "claim" after a car talk got that car's introduction: the topic itself, without the car
                    if r and r.kind == "model" and follow and not toyota.find_models(q) and not RT_ABOUT_IT_RE.search(q):
                        if RT_OWNER_TOPIC_RE.search(q) or RT_NOT_CAR_RE.search(q):
                            models = []
                            r = toyota.info_answer(q, en, [])
                        else:                         # "top model": her facts of that car, not its introduction once more
                            r = None
                if safe:
                    text, src = safe, "safety"
                elif plan:                              # "Smiles package ... price kya hai iska?" got the car price list
                    text, src = ("The Smiles plan price is not on the website; the service team tells you the exact price for your car. Shall I arrange a call back?" if en else
                                 "Smiles plan ki price website par listed nahi hai; service team aapki gaadi ke hisaab se exact price batayegi. Callback karwa doon?"), "dealer_data"
                elif r and r.line:
                    text, src, kind = r.line, "dealer_data", r.kind or ""
                elif models and follow and RT_OWNER_TOPIC_RE.search(q):
                    models = []                       # service / insurance / accident after a car talk: the website, never that car's specs
                elif models:                          # no fixed answer: the verified facts of that car, and of no other, to answer from
                    text, src = "\n".join(toyota.model_fact_line(k) for k in models[:2]), "dealer_data_facts"
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] toyota_answer failed: {ex}", flush=True)
            if not text:
                text = rt_relevant(q, self._rt_kb(q, **{k: v for k, v in (("car", (models or [""])[0]), ("department", rt_department(q))) if v}))
                src = "website" if text else "none"
                if not text and toyota.is_question(toyota.norm(q)):     # said plainly, so the model does not go on to the nearest passage
                    text = ("I'll need to confirm that. Shall I have our team call you back?" if rt_english(q, s.transcript if s is not None else [], heard) else
                            "Yeh mujhe confirm karna padega. Team se callback karwa doon?")
                    kind = "confirm_ask"
            if s is not None:
                s.rt_last = (kind, text if src == "dealer_data" else "")
                if kind in ("emi", "emi_ask") and not getattr(s, "rt_emi", ""):
                    s.rt_emi = q                  # the variant she was asked about, for "2 lakh, 5 saal"
            text = toyota.lakh_words(text)
            asks = bool(RT_ASK_KIND_RE.search(kind))
            print(f"[rt] toyota_answer {src} {round((time.perf_counter() - t0) * 1000)} ms", flush=True)
            facts = ""                                # the car's verified data once per car: her next answers about it need no look-up (~1 s less)
            try:
                if s is not None and len(models) == 1 and getattr(s, "rt_facts", None) != models[0]:
                    facts = next((x for x in toyota.prompt_facts(s, toyota.short_name(models[0])).splitlines()
                                  if x.startswith("- " + toyota.data().by_key[models[0]]["name"] + ":")), "")[:900]
                    facts = toyota.lakh_words(facts)
                    s.rt_facts = models[0]
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] car facts skipped: {ex}", flush=True)
            # exact: this line answers these words; no filmed clip picked by the question alone (split_hg.js ASK) may stand in for it
            return self._json(200, {"answer": text or "", "source": src, **({"exact": True} if kind == "lineup" else {}), **({"car_facts": facts} if facts else {}), **({"corrected": corrected} if corrected else {}), "say": (text if asks else rt_say(text)) if src == "dealer_data" or asks else "",
                                    "note": "Safety first: say all of this, calmly, nothing left out." if src == "safety" else
                                            "Say exactly this, its question included, and nothing else. No other car, no other question." if asks else
                                            "Verified facts of this car only. Answer only what was asked, about this car and no other. If it is not in these facts, say \"Yeh mujhe confirm karna padega\" and offer a call back; never guess."
                                            if src == "dealer_data_facts" else
                                            "Background from our website, not an answer. Use it only if it really answers what was asked: then one short sentence, numbers exactly as written. "
                                            "Otherwise say \"Yeh mujhe confirm karna padega\" and offer a call back; never the nearest other thing."
                                            if src == "website" else "The whole line-up: say every model name, none left out, then ask their budget." if kind == "lineup" else "Say this, shortened, numbers exactly as written." if text else
                                            "Not in the dealership data: say the team will confirm and offer a call back."})
        if name == "initiate_phone_call":            # owner 2026-12-10: the dialer opens on that location's registered number
            loc = str(args.get("location") or "").strip()[:120]
            en = rt_english(loc, s.transcript if s is not None else [], "")
            r = None
            try:
                r = toyota.dial_answer(with_roman(loc) + " call karo", en) if loc else None
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] initiate_phone_call failed: {ex}", flush=True)
            dial = next((a for a in (r.actions if r else []) if a.get("kind") == "dial" and safe_action(a)), None)
            if not r or r.kind != "dial" or not dial:
                return self._json(200, {"ok": False, "say": (r.line if r else ""),
                                        "note": "Location not clear: ask once which Galaxy Toyota showroom or service centre to call."})
            print(f"[rt] initiate_phone_call {dial.get('location')} {dial['href'][-4:]}", flush=True)
            remember_tts_text(r.line)                 # the card may speak this fixed line itself (MuseTalk, 2026-12-10)
            return self._json(200, {"ok": True, "location": dial.get("location", ""), "number": dial["href"][4:],
                                    "say": r.line, "actions": [a for a in r.actions if safe_action(a)],
                                    "note": "The dialer is opening on the customer's phone. Say exactly `say`, nothing more."})
        if name == "kb_search":
            q = str(args.get("query") or args.get("question") or "").strip()[:300]
            if q and toyota.wants_lineup(q):          # the model skipped toyota_answer: the same list, never "the team will confirm"
                return self._json(200, {"passages": toyota.lineup_answer(rt_english(q, s.transcript if s is not None else [], "")).line,
                                        "source": "dealer_data", "note": "The whole line-up: say every model name, none left out, then ask their budget."})
            text = self._rt_kb(q) if q else ""
            return self._json(200, {"passages": text, "source": "website" if text else "none",
                                    "note": "" if text else "Nothing found: say the team will confirm and offer a call back."})
        if name == "book_request":
            kind = str(args.get("kind") or "callback")
            phone = re.sub(r"\D", "", str(args.get("phone") or ""))[-10:]
            if kind not in ("new_car", "test_drive", "service", "insurance", "callback"):
                kind = "callback"
            if not re.fullmatch(r"[6-9]\d{9}", phone):
                phone = ""
            if not phone and (not s or kind == "callback"):      # (a booking: popup.request knows the number the customer said)
                return self._json(200, {"ok": False, "error": "Need a valid 10 digit mobile number; ask the customer again."})
            models = toyota.find_models(str(args.get("model") or ""))
            st = {"flow": kind, "model": models[0] if models else None, "phone": phone,
                  "name": str(args.get("name") or "").strip()[:60],
                  "service": (str(args.get("service") or "").strip()[:60],) if args.get("service") else None,
                  "itype": str(args.get("insurance_type") or "").strip()[:30], "when": str(args.get("when") or "").strip()[:60],
                  "showroom": str(args.get("showroom") or "").strip()[:60],
                  "reg": str(args.get("registration") or "").strip()[:20], "budget": str(args.get("budget") or "").strip()[:40],
                  "lead_extra": {"via": "realtime", "model_said": str(args.get("model") or "")[:40]}}
            if re.search(r"\b(?:please|specify|preferred|unknown|not (?:given|specified|provided|mentioned)|n/?a|none|tbd)\b", st["when"], re.I):
                st["when"] = ""                   # the model wrote "Please specify preferred day and time" there (2026-12-16)
            rec = None
            out = None
            if s:                                     # the gate (llm/popup.py): refused until the read-back is confirmed, then the form opens
                try:
                    out, rec = popup.request(s, st)
                except Exception as ex:  # noqa: BLE001
                    print(f"[popup] form not opened: {type(ex).__name__}: {ex}", flush=True)
                    if kind != "callback":            # never filed unconfirmed
                        out = {"ok": False, "form_opened": False, "reason": "error",
                               "error": "The form could not be opened. Offer a call back; if they want it, call book_request with kind callback."}
            if out:
                return self._json(200, out)
            try:
                rec = rec or toyota._file(s if s else type("S", (), {"id": str(sid or "")})(), st)
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] lead not filed: {ex}", flush=True)
                return self._json(200, {"ok": False, "error": "Could not save; tell the customer the team will call back."})
            return self._json(200, {"ok": True, "filed": {k: rec.get(k) for k in ("type", "model", "name", "when", "showroom")},
                                    "say": "Ho gaya ji, aapki request note ho gayi. Galaxy Toyota team aapko jaldi call karegi."})
        return self._json(400, {"error": "unknown tool"})

    def _rt_kb(self, q: str, car: str = "", department: str = "") -> str:
        """Website knowledge passages for a realtime tool call ("" when nothing relevant / the KB is down). Capped at
        RT_KB_TIMEOUT_S (S2S hand-over 2026-12-09: a 2.5 s KB timeout held /rt/tool for seconds). `car`: the model key being
        talked about, added to a question that names none (as kb_query does); `department`: see RT_DEPARTMENTS."""
        if car and not toyota.find_models(q):
            q = f"{toyota.short_name(car)}: {q}"
        # passed on once llm/knowledge.retrieve takes it
        kw = {"department": department} if department and "department" in inspect.signature(retrieve).parameters else {}
        persona = getattr(self.server, "persona", PERSONA)
        kcfg = persona.get("knowledge") or {}
        try:
            if kcfg.get("website_id"):
                fut = _RT_KB_POOL.submit(retrieve, kcfg["website_id"], q, 3, kcfg.get("min_score"), **kw)
                hits = fut.result(timeout=RT_KB_TIMEOUT_S)
            else:
                hits = []
        except Exception as ex:  # noqa: BLE001  (a timeout too: answer without passages)
            print(f"[rt] knowledge lookup skipped: {type(ex).__name__}", flush=True)
            hits = []
        return knowledge_block(hits, persona.get("company", "Galaxy Toyota"), max_chars=1500) if hits else ""

    def _rt_turn(self, body: dict) -> None:
        """S2S card (web/s2s.js): one finished turn (the customer's words from the realtime transcription, or what Neha
        said) joins this conversation's transcript, so /end records and analyses it like a chained call. Stays local."""
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if not s:
            return self._json(404, {"error": "unknown session"})
        role = body.get("role")
        text = body.get("text") if isinstance(body.get("text"), str) else ""
        text = re.sub(r"\s+", " ", text).strip()[:2000]
        if role not in ("user", "assistant") or not text:
            return self._json(400, {"error": "role user|assistant and text required"})
        if len(s.transcript) >= 400:
            return self._json(429, {"error": "conversation too long"})
        turn = {"role": role, "text": text, "t": time.time(), "via": "s2s"}
        if role == "assistant" and body.get("interrupted") is True:
            turn["interrupted"] = True
        if role == "user" and body.get("cut") is True:      # spoken over her before she had finished (llm/popup.py: no yes to a read-back)
            turn["cut"] = True
        if role == "user":
            s.language = talklang.language([str(t.get("text") or "") for t in s.transcript if t.get("role") == "user"] + [text])   # kept for the whole talk
        s.last_seen = time.time()
        s.transcript.append(turn)
        out = {"ok": True, "turns": len(s.transcript)}
        if role == "user":
            out["language"], out["language_rule"] = s.language, talklang.RULE.get(s.language, "")
        if role == "user" and NAV_ON:            # 2026-12-08 owner: the website page opens in S2S too ("web crawler")
            try:
                nav = self._rt_nav(s, text)
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] page lookup failed: {ex}", flush=True)
                nav = None
            if nav:
                out["navigate"] = nav
        if role == "user":                       # "Shalimar se connect karao": that location's WhatsApp / Call / Map buttons
            try:
                en_t = s.language == "english"
                ca = toyota.connect_answer(text, en_t) or toyota.connect_answer(with_roman(text), en_t)
                if not ca:                       # "call lagao" -> (which one?) -> "Moti Nagar": dial it (2026-12-10)
                    prev = next((t.get("text") or "" for t in reversed(s.transcript[:-1]) if t.get("role") == "user"), "")
                    if prev and toyota.wants_call(with_roman(prev)):
                        da = toyota.dial_answer(with_roman(text), en_t, prev=with_roman(prev))
                        ca = da if da and da.kind == "dial" else None
                if not ca:                       # "Okhla mein insurance renewal" / a service centre: that place's buttons
                    ia = toyota.info_answer(with_roman(text), en_t, toyota.find_models(with_roman(text)))
                    ca = ia if ia and ia.kind in ("insurance", "service_location") and ia.actions else None
                acts = [a for a in (ca.actions if ca else []) if safe_action(a)]
                if acts:
                    out["actions"] = acts
            except Exception as ex:  # noqa: BLE001
                print(f"[rt] connect lookup failed: {ex}", flush=True)
        return self._json(200, out)

    def _rt_nav(self, s, text: str) -> dict | None:  # noqa: C901
        """S2S card: the website page the customer's words are about, as the chained card's `navigate` event opens it.
        A car -> /vehicle/<car>, a named service -> its /service/<type> page, service / insurance / finance / test
        drive / offers / showroom or car-list question -> the matching page. None when nothing fits or the customer is
        already on that page."""
        persona = getattr(self.server, "persona", PERSONA)
        site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
        rom = with_roman(text)
        page = None
        models = toyota.find_models(rom)
        need, step = toyota.need_replay(getattr(s, "transcript", None) or [])
        if need is not None and step and not toyota.wants_new_car(text):
            return None                            # "family ke liye", "petrol": an answer to her question, no page (one car's page opened)
        # "uska mileage kitna hai?" after Hycross: that car's page (2026-12-15: the crawl offered a Camry mileage article)
        if not models and getattr(s, "rt_car", None) and RT_CAR_FACT_RE.search(rom) and not toyota.find_area(rom) \
                and not (RT_OWNER_TOPIC_RE.search(rom) or RT_OTHER_CAR_RE.search(rom) or toyota.FUEL_RE.search(rom)
                         or toyota.LINEUP_RE.search(toyota.norm(rom)) or toyota.wants_new_car(text)):
            models = list(s.rt_car)
        if not models and toyota.find_area(rom) and (toyota.LOC_RE.search(toyota.norm(rom)) or toyota.wants_connect(rom)
                                                       or toyota.TIME_RE.search(toyota.norm(rom))):
            la = toyota.location_answer(rom, getattr(s, "language", "") == "english")   # D10: that place's own page
            if la and la.path and la.path.startswith("/locations/"):
                page = (la.path, la.title)
        if page:
            pass
        elif toyota.wants_lineup(rom, models) or toyota.wants_new_car(text):
            page = ("/toyota-cars", "Toyota Cars")
        elif _RT_COMPARE_RE.search(rom) or len(models) > 1:   # "Fortuner vs Innova": the site's compare page
            page = ("/compare-cars", "Compare Cars")
        elif len(models) == 1:                     # one car named: its own page
            r = toyota.info_answer(rom, getattr(s, "language", "") == "english", models)
            if r and r.path:
                page = (r.path, r.title)
        if not page:
            tp = topic_page(text, persona) or topic_page(rom, persona)   # with_roman spells "servicing" "serviceing"
            if tp and tp["path"] == "/service":    # "AC service karwani hai": that category's own page when it is named
                st = toyota.service_type(text) or toyota.service_type(rom)
                k = toyota._SERVICE_KEY_BY_NAME.get(st[0]) if st else None
                if k:
                    c = toyota.SERVICE_CATALOG[k]
                    page = (c[5], re.sub(r"\s*\([^)]*\)", "", c[1]))
            if not page and tp:
                page = (tp["path"], tp["title"])
        if not page and _RT_NEWCAR_RE.search(rom):
            page = ("/toyota-cars", "Toyota Cars")
        if not page:
            kcfg = persona.get("knowledge") or {}
            hits = []
            if kcfg.get("website_id") and page_terms(rom):
                try:
                    hits = _RT_KB_POOL.submit(
                        retrieve, kcfg["website_id"], rom, kcfg.get("top_k", 5), kcfg.get("min_score")
                    ).result(timeout=RT_KB_TIMEOUT_S)
                except Exception as ex:  # noqa: BLE001
                    print(f"[rt] page crawl skipped: {type(ex).__name__}", flush=True)
            fp = find_page(rom, persona, hits)
            if fp:
                page = (fp["path"], fp["title"])
            elif hits:
                crawled = from_kb(hits, site, rom)
                if crawled:
                    page = (crawled["path"], crawled["title"])
        if not page or not page[0].startswith("/"):
            return None
        if need is not None and toyota.find_models(re.sub(r"[-_/]+", " ", page[0]) + " . " + str(page[1] or "")):
            return None                            # no car is chosen yet: no page of one
        here = str(((s.context or {}).get("page") or {}).get("url") or "").rstrip("/")
        if here == (site + page[0]).rstrip("/"):
            return None
        try:
            s.context.setdefault("page", {})["url"] = site + page[0]
            s.context["page"]["title"] = page[1]
        except Exception:  # noqa: BLE001
            pass
        s.nav_opened.add(page[0])
        print(f"[rt] navigate {page[0]}", flush=True)
        return {"path": page[0], "title": page[1], "url": site + page[0]}

    def _popup(self, body: dict) -> None:
        """One customer turn -> the form to open beside the card, or values for the one on screen (llm/popup.py)."""
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        text = body.get("text") if isinstance(body.get("text"), str) else ""
        if not s or not getattr(self.server, "persona", PERSONA).get("toyota") or not (text.strip() or body.get("opened") or body.get("closed") or body.get("wait")):
            return self._json(200, {})
        try:
            return self._json(200, popup.turn(s, text.strip()[:400], str(body.get("opened") or ""),
                                              body.get("have") if isinstance(body.get("have"), dict) else None, str(body.get("closed") or ""), body.get("rt") is True,
                                              body.get("early") is True, str(body.get("wait") or ""), body.get("cut") is True))
        except Exception as ex:  # noqa: BLE001  (no form is better than a broken turn)
            print(f"[popup] {type(ex).__name__}: {ex}", flush=True)
            return self._json(200, {})

    def _lead_popup(self, body: dict) -> None:
        """The form beside the card was submitted: check, file it like a spoken booking, return Neha's line."""
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if not s:
            return self._json(404, {"error": "unknown session"})
        v, errors = popup.check(body)
        if errors:
            return self._json(400, {"error": "invalid", "fields": errors})
        s.last_seen = time.time()
        try:
            popup.file(s, v)
        except Exception as ex:  # noqa: BLE001
            print(f"[popup] lead not filed: {type(ex).__name__}", flush=True)
            return self._json(500, {"error": "not saved"})
        en = s.language == "english"
        say = popup.thanks(v, en)
        _TTS_CTX.provider = s.tts_provider
        remember_tts_text(say)                       # /tts speaks only server-produced text
        prefetch_tts([say], voice=EDGE_VOICE_EN if en else None, emotion="warm")
        s.transcript.append({"role": "user", "text": f"[form] {v['kind']}: " + ", ".join(str(x) for k, x in v.items() if x and k != "kind"), "t": time.time()})
        s.transcript.append({"role": "assistant", "text": say, "t": time.time()})
        return self._json(200, {"ok": True, "say": say, "voice": EDGE_VOICE_EN if en else None})

    def _lead(self, body: dict) -> None:
        """The card's request form was submitted: validate, file it like a spoken request, return Neha's line."""
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if not s:
            return self._json(404, {"error": "unknown session"})
        _TTS_CTX.provider = s.tts_provider             # Neha's line about the form: the conversation's voice
        if s.service_request:
            en = s.language == "english"
            return self._json(409, {"error": "already filed", "voice": EDGE_VOICE_EN if en else None,
                                    "say": "Your request is already noted; our team will call you shortly." if en else
                                           "Aapki request pehle hi note ho chuki hai, team aapko jaldi call karegi."})
        form, errors = validate_form(body if isinstance(body, dict) else {})
        if errors:
            return self._json(400, {"error": "invalid", "fields": errors})
        slots = {**sr_collect(s.transcript), **form}   # the form wins; facts said aloud fill the rest (when, pickup)
        s.last_seen = time.time()
        with s.lock:
            s.generation += 1                             # a reply still streaming is superseded by the submission
        say = self._file_service_request(s, slots)
        remember_tts_text(say)          # /tts speaks only server-produced text
        prefetch_tts([say], voice=EDGE_VOICE_EN if s.language == "english" else None, emotion="warm")
        s.transcript.append({"role": "user", "text": "[form] " + sr_summary(slots), "t": time.time()})
        s.transcript.append({"role": "assistant", "text": say, "t": time.time()})
        req = s.service_request or {}
        return self._json(200, {"ok": req.get("status") != "failed", "say": say, "mode": req.get("mode"),
                                "voice": EDGE_VOICE_EN if s.language == "english" else None,
                                "lead_id": req.get("lead_id"), "site_form": s.site_fill if req.get("status") == "site_form" else None})

    def _lead_site(self, body: dict) -> None:
        """The launcher's outcome for the website form: done (the site took the lead), or failed -> the server
        files the lead itself so the customer's request is never lost."""
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if not s or not s.service_request or s.service_request.get("status") != "site_form":
            return self._json(404, {"error": "no website form pending"})
        if body.get("ok") is True:
            s.service_request.update(status="sent", via="site_form", ref=str(body.get("ref") or "")[:40])
            persist(s)
            return self._json(200, {"ok": True})
        slots = s.service_request.get("slots") or {}
        err = str(body.get("error") or "")[:120]
        sys.stderr.write(f"[leads] website form failed for {s.id} ({err}); filing it from the server\n")
        page = ((s.context or {}).get("page") or {}).get("url", "")
        try:
            res = acr_leads.submit(slots, s.id, page)
            s.service_request = {"status": "sent" if res["sent"] else "queued", "lead_id": res.get("lead_id"), "mode": res["mode"],
                                 "slots": slots, "t": time.time(), "site_form_error": err}
        except acr_leads.LeadError as ex:
            s.service_request = {"status": "failed", "error": str(ex)[:200], "slots": slots, "t": time.time(), "site_form_error": err}
        persist(s)
        return self._json(200, {"ok": s.service_request["status"] != "failed", "fallback": True})

    def _chat(self, body: dict) -> None:
        sid = body.get("session_id")
        s = get_session(sid) if isinstance(sid, str) else None
        if not s:
            return self._json(404, {"error": "unknown session"})
        text_in = body.get("text")
        user_text = (text_in if isinstance(text_in, str) else "").strip()[:2000]
        if urdu_deva.has_urdu(user_text):         # Urdu-script STT text: phone / name / intents read Devanagari
            user_text = urdu_deva.to_devanagari(user_text)
        if not user_text:
            return self._json(400, {"error": "text required"})
        s.last_seen = time.time()
        _TTS_CTX.provider = s.tts_provider   # every clip of this turn in the conversation's one voice
        # the model's first token must come within LLM_TURN_BUDGET_S of the turn start, knowledge lookup included
        turn_deadline = time.monotonic() + LLM_TURN_BUDGET_S
        # LATENCY: the knowledge lookup starts NOW, in parallel with the turn's own analysis (booking slots, question
        # understanding, fast path, guardrails); /stt already started it for a spoken turn
        tm = self._tm = _TTS_CTX.tm = TurnTimer()
        # LATENCY 2026-12-04 (bench/latency): a Toyota persona answers ~90% of turns from its fixed data (llm/toyota.py)
        # in ~10 ms; the lookup thread started here competed with that turn for the GIL and the HTTP client and was
        # thrown away. It now starts only once the fixed answers have passed (_kb_start below), ~10 ms later on a turn
        # the model answers. A spoken turn's /stt prefetch is unaffected.
        kb_deferred = bool(s.persona.get("toyota")) and KB_DEFER
        if not kb_deferred:
            s.prefetch_knowledge(user_text)
        # LATENCY 2026-12-02: warm speech sockets (idle ones close after ~50 s); 2026-12-04: only on a turn that needs a
        # fresh clip from the model's words (see below), not on every fixed answer (the keep-warm loop runs anyway)
        tts_prewarm_due = s.tts_provider == "openai"

        with s.lock:
            s.generation += 1
            my_gen = s.generation
            # Barge-in: the card says the customer cut Neha off and what they actually heard. The model must not
            # think the unheard rest was said ("jaisa maine bataya…" about a price the customer never heard).
            heard = body.get("heard")
            if body.get("interrupted") is True and isinstance(heard, str):
                last = next((t for t in reversed(s.transcript) if t.get("role") == "assistant"), None)
                if last is not None and not last.get("interrupted"):
                    last["text_full"] = last.get("text", "")
                    last["text"] = (heard.strip()[:2000] + " — [customer ne yahan beech mein toka]").strip()
                    last["interrupted"] = True
        turn: dict = {"role": "user", "text": user_text, "t": time.time()}
        if s.pending_audio:  # the recording /stt just transcribed belongs to this utterance
            turn["audio"] = s.pending_audio
            s.pending_audio = None
        s.transcript.append(turn)

        self._sse_start()
        t0 = time.perf_counter()
        self._sse("meta", {"generation": my_gen, "provider": provider_name()})

        persona = s.persona
        female = is_female(persona)
        # Mirror the customer's language every turn: English in -> English out (Indian English voice), Hinglish ->
        # Hinglish, Hindi -> Hindi. A turn too short to tell ("Rahul", "ok", a number) keeps the current one.
        lang = detect_turn_language(user_text)
        # "grand i10, UP16 BX 2211" / "Swift DL01AB1234" inside the booking flow is not a switch to English
        if lang and not (getattr(s, "chosen", None) and len(re.findall(r"[A-Za-z]{4,}", user_text)) < 3):
            s.language = lang
        en = s.language == "english"
        voice = EDGE_VOICE_EN if en else None
        s.brain.en = en                      # the offline script (models down) answers in the same language
        mood = situation_of(user_text)       # the card's face for this turn: accident -> concerned, angry -> empathetic
        if not mood and SERVICE_COMPLAINT_RE.search(with_roman(user_text)):
            mood = "empathetic"              # "pichli baar service kharab ki thi": she apologises, the face too (2026-11-26)
        if mood:
            self._sse("mood", {"emotion": mood})
        # "arre" is offered only in Hinglish: it is warmed at start-up and reserved for an accident /
        # breakdown, while an English call keeps its English acknowledgement list.
        bc_options = EN_BACKCHANNELS if en else ["arre"] + list(persona["conversation"].get("backchannels") or [])
        bc = None if DIRECT_ANSWERS else pick_backchannel(user_text, len(s.transcript), options=bc_options)
        # The opener of her last turn: cached_opener rotates away from it so "Haan ji" is not said on every turn.
        prev_reply = next((_without_bridge(t) for t in reversed(s.transcript)
                           if t.get("role") == "assistant" and t.get("text")), "")
        prev_match = _OPENER.match(prev_reply)
        avoid_opener = prev_match.group(1).strip(" ,!").lower() if prev_match else ""
        if bc:
            self._sse("backchannel", {"text": bc, "voice": voice})
            prefetch_tts([bc], voice=voice)  # normally already warm; this covers a persona added after start-up

        buf, spoken, idx = "", [], 0
        clause_done = False  # the one early clause flush has happened (or a sentence made it unnecessary)
        # "explain in detail" lifts the per-sentence cap for this one turn; the prompt tells the model the same
        max_words = (persona["conversation"].get("max_words_detail", 70) if wants_detail(user_text)
                     else persona["conversation"]["max_words_turn"])
        # a customer writing in Devanagari reads the reply in Devanagari too (the voice reads it fine); the text sent,
        # the TTS key and the transcript are the same converted sentence
        # ("9876501234" / "हाँ 2" in a Devanagari call keeps Devanagari: no Roman letters in the turn)
        # rc15 (fixer B, 2026-12-09): a customer who has written Devanagari keeps getting Devanagari on mixed turns
        # ("मुझे sales executive से बात करना") until they switch to English
        if re.search(r"[ऀ-ॿ]", turn["text"] or ""):
            s.deva_script = True
        elif en:
            s.deva_script = False
        deva_out = ((getattr(s, "deva_script", False) and not en) or _mostly_devanagari(turn["text"])
                    or (s.language == "hindi" and not re.search(r"[A-Za-z]", turn["text"])))
        _script0 = to_devanagari_twin if deva_out else (lambda p: p)
        _script = lambda p: _script0(fill_placeholders(p, s))   # noqa: E731
        try:
            # 2026-11-28 QA, question understanding (understand_turn above): a fixed answer of its own, fixed facts said
            # before the flow's answer, or the part of the message the flow should answer ("AC service kitne ka" out of
            # "AC service kitne ka, pickup free, Sunday open?"). The transcript keeps the customer's words. Not when the
            # guardrails own the turn (injury, fire...): their check below sees the original message.
            u_turn: dict = {}
            # 2026-11-28 QA r3: a booking detail (name / number / time / walk-in or pickup) said while the booking is
            # collected is the step machine's, in any order: no understanding, fast path, page or non-safety guardrail
            bk_turn: dict = {}
            if (persona.get("business_type") or "sales") == "service" and FORM_ON:
                try:
                    bk_turn = booking_slot_turn(s, user_text, persona)
                except Exception as _ex:  # noqa: BLE001
                    print(f"[slots] {type(_ex).__name__}: {_ex}", flush=True)
                    bk_turn = {}
            if bk_turn:
                self._sse("meta", {"path": "booking_slots", "slots": sorted(bk_turn)})
            if (persona.get("business_type") or "sales") == "service" and FORM_ON and not bk_turn:
                try:
                    from persona import guardrails as _g0
                    if not _g0.check(with_roman(user_text), en, persona):
                        u_turn = understand_turn(s, user_text, en, persona)
                except Exception as _ex:  # noqa: BLE001
                    print(f"[understand] {type(_ex).__name__}: {_ex}", flush=True)
                    u_turn = {}
            if u_turn:
                self._sse("meta", {"path": "understand", "kind": u_turn.get("kind")})
            if u_turn.get("rewrite"):
                user_text = u_turn["rewrite"]
            tm.mark("understood")
            # Galaxy Toyota (llm/toyota.py): prices / EMI / offers / locations / timings from the structured data and the
            # test-drive and service booking flows, before the fast path and the knowledge lookup. A safety / privacy /
            # injection guardrail keeps the turn (checked first).
            toy = None
            toy_step_q = ""
            if persona.get("toyota"):
                try:
                    from persona import guardrails as _gt
                    _g = _gt.check(with_roman(user_text), en, persona)
                    if not (_g and _g.kind in toyota.GUARD_WINS):
                        toy = toyota.turn(s, user_text, en, persona)
                    if not toy:
                        toy_step_q = toyota.step_question(s, en)
                except Exception as _ex:  # noqa: BLE001
                    traceback.print_exc()
                    toy = None
                # the offline answer (no model in time, llm/client.ToyotaOfflineBrain) asks nothing when the booking step's
                # question follows it (2026-12-07 speed pass)
                s.brain.pending_ask = "-" if toy_step_q else ""
                # 2026-12-03 GT-call Q&A (qa_work -> data/fastpath_rows.json): for an information answer (insurance, warranty,
                # documents, service time, model facts) a call-grounded answer that fits the question exactly is said
                # instead ("NCB kya hota hai", "hybrid battery ki warranty"); the page still opens. Not when it asks for a
                # number / registration (that belongs to the booking flows), never for prices, offers or bookings.
                if (toy and toy.kind in toyota.SOFT_KINDS and FAST_ON and fastpath.get()
                        and not (toy.path or "").startswith("/vehicle/")):   # a model's own data stays (Hyryder 8 yr battery)
                    try:
                        _q = (fastpath.to_roman(user_text) if s.language == "hindi" else None) or user_text
                        _fm = fastpath.get().match(_q)
                        if (_fm and (_fm.kind == "exact" or _fm.score >= 0.85)
                                and not (s.language == "english" and not _fm.row.answer_en)
                                and (toy.kind.startswith("insurance")       # its number question feeds the insurance request
                                     or not re.search(r"registration|number|नंबर|mobile", _fm.text(s.language), re.I))):
                            toy = toyota.Reply(toy.kind + "_qa", _fm.text(s.language), toy.path, toy.title)
                    except Exception:  # noqa: BLE001
                        traceback.print_exc()
                if toy:
                    self._sse("meta", {"path": "toyota", "kind": toy.kind})
                    if toy.filed:
                        self._sse("meta", {"path": "toyota_lead", "type": toy.filed.get("type")})
                    # on-screen buttons under the line (brochure: WhatsApp click-to-chat + PDF link), embed.html
                    if getattr(toy, "actions", None):
                        self._sse("actions", {"items": [a for a in toy.actions if safe_action(a)]})
            if kb_deferred and not toy:
                s.prefetch_knowledge(user_text)   # no fixed answer: the lookup starts now (deferred above)
            # Fast path first (~1 ms): a question the customer-call answers already cover skips the knowledge lookup
            # and the model. Not while Neha waits for the customer's yes/no to a read-back, and an English customer
            # only gets an answer that has an English version.
            fast = None
            # (a Hindi-script customer gets Devanagari from the model; the stored answers are Roman Hinglish)
            # 2026-11-28 QA: a Hindi-script question the saved answers know ("आपका वर्कशॉप कितने बजे खुलता है") is
            # matched on its Roman rendering and answered at once (it took ~6 s on the model, with wrong passages);
            # only when every Devanagari word is known (fastpath.to_roman), else the model as before.
            hi_roman = fastpath.to_roman(user_text) if s.language == "hindi" and FAST_ON else None
            fp = (fastpath.get() if FAST_ON and not s.sr_pending and (s.language != "hindi" or hi_roman)
                  and not u_turn.get("reply") and not bk_turn and not toy else None)
            # a Hindi-script customer still gets the model's Devanagari answer; the saved answer is kept only as the
            # offline brain's reply for when every AI provider fails (2026-11-25 loop: "आपका ऑफिस कहाँ है" got
            # "samajh nahi paayi" while the free quota was out)
            s.brain.fast_hint = None
            if FAST_ON and not s.sr_pending and s.language == "hindi" and fastpath.get():
                _fh = fastpath.get().match(user_text)
                s.brain.fast_hint = _fh.text("hinglish") if _fh else None
            if fp:
                fast = fp.match(hi_roman or user_text)
                if fast and s.language == "english" and not fast.row.answer_en:
                    fast = None
                if fast and fast.kind != "exact" and kb_row_off_topic(fast.row, hi_roman or user_text, persona, fast.score):
                    fast = None          # another service's / car's row (2026-12-01 e2e QA: the clutch insurance row)
            if fast:
                self._sse("meta", {"path": "fast", "kind": fast.kind, "score": round(fast.score, 3), "match_ms": round(fast.ms, 3)})
                kb_extra, hits = "", [{"url": fast.row.url, "title": fast.row.questions[0], "score": round(fast.score, 3),
                                       "page_type": "qa", "heading": " | ".join(fast.row.questions), "text": fast.row.answer}]
            elif u_turn.get("reply") or bk_turn or toy:
                kb_extra, hits = "", []      # answered from fixed facts / a booking detail: no knowledge lookup (~1.4 s)
            else:
                # website knowledge for this turn (only personas with a `knowledge` block; empty block otherwise); a slow
                # lookup is finished below only when the model answers (fixed answers do not wait for it)
                kb_extra, hits = s.knowledge(user_text) if s.kb_quick(user_text, KB_FIRST_WAIT_S) else ("", [])
                tm.mark("kb")
            if hits:
                self._sse("sources", {"results": [
                    {"url": h.get("url"), "title": h.get("title"), "score": h.get("score"), "page_type": h.get("page_type")}
                    for h in hits
                ]})
            s.brain.context = hits  # offline script quotes the website passages instead of guessing
            # the retrieval's curated row when the strict fast path missed it but the turn is clearly about that row
            # ("brake lagane pe cheekhne ki awaaz", "gaadi ka temperature bahut badh gaya"): answered like a fast match
            if not fast and fp and hits and not u_turn and not s.form_sent and not BOOK_WORD_RE.search(with_roman(user_text)):
                # ("appointment book karni hai" got the kb row "Direct call karein..." instead of the booking, calls eval)
                fast = kb_row_match(hi_roman or user_text, hits, en, persona=persona)
                if fast:
                    self._sse("meta", {"path": "fast", "kind": "kb", "score": round(fast.score, 3),
                                       "margin": round(fast.margin, 3)})
            # a saved answer that fits this question: it outranks page explanations, booking prompts and intent rules
            fast_ok = fast_usable(fast, user_text, s.language)
            rescue_fast = fast           # (kept for the content-free rescue below, even if a rule drops `fast`)
            fast_keep = False    # the explanation deferred to the saved answer: keep it even for a non-question
            # Service request: the server collects the facts from the customer's words, tells the model what
            # is still missing, and files the request itself once the customer has said yes to the read-back.
            source = None
            # 2026-11-28 QA safety (persona/guardrails.py): injury (112 / 108 first), fire / smoke, unsafe breakdown,
            # injection, privacy, past records, legal threats, unconfirmed discounts, flirting, "naam kya hai",
            # competitors, off-topic: a fixed line before pages, booking and the model. Injury beats everything.
            from persona import guardrails as _guard
            gr = _guard.check(with_roman(user_text), en, persona)
            if gr and gr.kind not in SAFETY_GUARDS and fast_ok:
                # only injury / fire / unsafe breakdown / injection outrank a saved answer that fits (2026-11-28 QA
                # r2: "brake dabane pe awaaz, chalana safe hai kya" got the traffic-rules line over its fast match)
                self._sse("meta", {"path": "guardrail_yield", "kind": gr.kind})
                gr = None
            if gr and gr.kind not in SAFETY_GUARDS and bk_turn:
                # a booking answer ("naam Sunita", "my number is ...") is never a privacy / "naam kya hai" / off-topic
                # line; injury, fire, unsafe breakdown and injection still win (2026-11-28 QA r3)
                self._sse("meta", {"path": "guardrail_yield", "kind": gr.kind})
                gr = None
            if toy:
                gr = None                              # the Toyota answer owns this turn (its guard check ran above)
            safety_turn = bool(gr and gr.kind in SAFETY_GUARDS)   # its line is said whole (never trimmed)
            if gr:
                self._sse("meta", {"path": "guardrail", "kind": gr.kind})
                if gr.callback:
                    s.booking = True                  # the mobile number that follows goes to the team (HUMAN flow)
                g_sp = named_service(gr.service, persona) if gr.service and not s.form_sent else None
                if g_sp:                              # unsafe breakdown: the roadside booking carries on next turn
                    s.chosen = g_sp; s.interested = True
                    if NAV_ON and g_sp["path"] not in s.nav_opened:
                        s.nav_opened.add(g_sp["path"])
                        g_site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                        self._sse("navigate", {"path": g_sp["path"], "title": g_sp["title"], "url": g_site + g_sp["path"]})
                source = iter([gr.line])
            if source is None and toy:
                if NAV_ON and toy.path and toy.path not in s.nav_opened:
                    t_site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                    s.nav_opened.add(toy.path)
                    self._sse("navigate", {"path": toy.path, "title": toy.title, "url": t_site + toy.path})
                    try:
                        s.context.setdefault("page", {})["url"] = t_site + toy.path
                        s.context["page"]["title"] = toy.title
                    except Exception:  # noqa: BLE001
                        pass
                source = iter([toy.line])
            if source is None and u_turn.get("reply"):
                # understand_turn's own answer; the page that fits opens and is chosen (a "haan" then books it), and
                # inside the booking flow the step's question follows instead of the offer
                u_sp = None
                if u_turn.get("path") and not s.form_sent:
                    u_pg = next((p for p in (persona.get("pages") or {}).get("list") or [] if p.get("path") == u_turn["path"]), None)
                    if u_pg:
                        u_sp = {"path": u_pg["path"], "title": u_pg["title"], "about": u_pg.get("about", ""),
                                "words": u_pg.get("words", [])}
                if u_sp:
                    if not s.chosen or s.chosen.get("path") != u_sp["path"]:
                        s.chosen = u_sp; s.interested = False
                    if NAV_ON and u_sp["path"] not in s.nav_opened:
                        s.nav_opened.add(u_sp["path"])
                        u_site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                        self._sse("navigate", {"path": u_sp["path"], "title": u_sp["title"], "url": u_site + u_sp["path"]})
                u_step = booking_step(s, {**sr_collect(s.transcript), **s.bk})
                u_tail = (gentle_step(s, u_step, step_question(u_step, en, {**sr_collect(s.transcript), **s.bk}), en)
                          if u_step in ("car", "phone", "name", "confirm") else u_turn.get("offer", ""))
                source = iter([(u_turn["reply"] + " " + (u_tail or "")).strip()])
            # "insurance page dikhao": open that page of the website (llm/pages.py), the call keeps going
            # "walk me through the website" / "overview" / "what services do you offer": the persona's fixed overview,
            # with the services page opening. Correct even when the LLM is rate-limited or the KB is down.
            # a confident saved answer is not replaced by the overview ("waranty milegi kya kaam pe" got the services
            # overview over the right warranty answer, 2026-11-28 fast-path QA)
            fast_sure = bool(fast and (fast.kind == "exact" or fast.score >= 0.8))
            ov = (pages_overview(user_text, persona) if source is None and not fast_sure and not bk_turn
                  and not named_service(with_roman(turn["text"]), persona) else None)   # a named service is not the overview
            if ov:
                if NAV_ON and ov["path"]:
                    site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                    self._sse("navigate", {"path": ov["path"], "title": ov["title"], "url": site + ov["path"]})
                say = ov["say"]
                if en and "Auto Car Repair" in " ".join(say):   # English in, English out (OVERVIEW_EN is this persona's)
                    say = OVERVIEW_EN
                source = iter([" ".join(say)])   # one text: the sentence splitter keeps the spaces
            page = find_page(user_text, persona, hits) if NAV_ON and source is None and not bk_turn else None
            # a saved answer that fits: its own page (or none), never a keyword rule's ("ceramic coating vs wax"
            # opened Rubbing & Polish on "polish", 2026-11-28 QA r3)
            row_page = fast_row_page(fast, persona) if (fast_ok and NAV_ON) else None
            if fast_ok and page and (not row_page or row_page["path"] != page["path"]) and not PAGE_ASK_RE.search(user_text):
                page = None
            if page:
                site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                self._sse("navigate", {"path": page["path"], "title": page["title"], "url": site + page["path"]})
                source = iter([page_line(page)])
                try:   # later answers know which page the customer is looking at
                    s.context.setdefault("page", {})["url"] = site + page["path"]
                    s.context["page"]["title"] = page["title"]
                except Exception:  # noqa: BLE001
                    pass
            # "AC service book karni hai" / "denting karwana hai": the service's own page opens by itself and Neha
            # carries on with the booking (no extra sentence; the model's answer follows). Once per page per call,
            # and not when the customer is already on that page.
            sp = (row_page if fast_ok else service_page(with_roman(user_text), persona)) if (
                NAV_ON and source is None and not page and not bk_turn) else None
            if sp and fast_ok and sp is row_page and not any(
                    p.get("path") == sp["path"] and p.get("kind") == "service" for p in (persona.get("pages") or {}).get("list") or []):
                # a saved answer's info page gives way to the page the customer's words name (2026-12-02 e2e: "gurgaon
                # mein centre hai?" -> the Gurugram centre, not the centres list; "koi blog hai" -> Blog, not Offers)
                tp0 = topic_page(user_text, persona)
                if tp0 and tp0["path"] != sp["path"]:
                    sp = None
            if sp:
                site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                here = str(((s.context or {}).get("page") or {}).get("url") or "").rstrip("/")
                if sp["path"] not in s.nav_opened and here != (site + sp["path"]).rstrip("/"):
                    s.nav_opened.add(sp["path"])
                    self._sse("navigate", {"path": sp["path"], "title": sp["title"], "url": site + sp["path"]})
                    try:
                        s.context.setdefault("page", {})["url"] = site + sp["path"]
                        s.context["page"]["title"] = sp["title"]
                    except Exception:  # noqa: BLE001
                        pass
            # 2026-12-02 owner: a turn ABOUT an info page's topic ("koi offer chal raha hai", "aapka workshop kahan hai",
            # "reviews kaise hain") opens that page while Neha answers (llm/pages.py topic_page, persona "topics").
            # Once per page per call, one page per turn, never mid-booking or on a safety turn.
            tp = (topic_page(user_text, persona) if NAV_ON and not (page or sp or ov or u_turn.get("path") or bk_turn or toy
                  or safety_turn or (gr and gr.service) or s.form_sent or s.sr_pending) else None)
            if tp:
                site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                here = str(((s.context or {}).get("page") or {}).get("url") or "").rstrip("/")
                if tp["path"] not in s.nav_opened and here != (site + tp["path"]).rstrip("/"):
                    s.nav_opened.add(tp["path"])
                    self._sse("navigate", {"path": tp["path"], "title": tp["title"], "url": site + tp["path"]})
                    try:
                        s.context.setdefault("page", {})["url"] = site + tp["path"]
                        s.context["page"]["title"] = tp["title"]
                    except Exception:  # noqa: BLE001
                        pass
            in_request = False   # a service request is being collected: replies are this customer's own, never cached
            step_q = ""
            step = None          # the booking step this turn waits on (set by the step machine below)
            lead_in = ""         # "Screen par X ka page khul gaya hai." before the answer to a question about X
            service = (persona.get("business_type") or "sales") == "service"
            # a new service named after a filed request starts a new booking (it used to loop on the old read-back)
            if service and s.service_request and not is_question(with_roman(user_text)) and named_services(with_roman(user_text), persona):
                s.service_request = None; s.form_sent = False; s.sr_pending = False; s.booking = False
                s.chosen = None; s.asked_which = False; s.bk = {}; s.asked_name = False; s.interested = False
            if service and not s.service_request:
                slots = sr_collect(s.transcript)
                if not slots.get("car"):   # "वैगनआर DL8CAF2345": the Roman rendering carries the model the form needs
                    rs = sr_collect([{"role": "user", "text": with_roman(t.get("text", ""))}
                                     for t in s.transcript if t.get("role") == "user"])
                    if rs.get("car"):
                        slots["car"] = rs["car"]
                bk_before = dict(s.bk)   # what was read back before this turn (a correction is judged against it)
                for k in ("name", "phone", "car", "registration"):   # once known, kept: the extractors re-read the whole
                    if slots.get(k) and not s.bk.get(k):            # transcript and the read-back ("...naam Rahul.") hid
                        s.bk[k] = slots[k]                           # the name, so "haan" never filed (2026-11-24 sim)
                if slots.get("when"):
                    s.bk["when"] = slots["when"]
                for k in ("name", "phone"):   # collect() returns the LATEST name / phone: a correction wins (2026-11-28)
                    if slots.get(k):
                        s.bk[k] = slots[k]
                slots.update({k: v for k, v in s.bk.items() if v})
                for k, v in (bk_turn or {}).items():   # this turn's own words win (a correction, a late name)
                    s.bk[k] = slots[k] = v
                if bk_turn:
                    s.bk_wanted = True; s.paused = False
                # 2026-11-26 owner: "ek hi car ka number le rahi hai". "Once known, kept" also froze a misheard or
                # earlier car: "nahi, Creta hai, HR26DQ5678" was ignored and the first one was read back again. A car /
                # registration said in THIS message is the customer's latest word and replaces the stored one.
                now_said = sr_collect([{"role": "user", "text": with_roman(user_text)}])
                car_fixed = False   # a correction of an already-captured car / number (confirmed back, form re-filled)
                for k in ("car", "registration"):
                    if now_said.get(k) and now_said[k] != s.bk.get(k):
                        car_fixed = car_fixed or bool(s.bk.get(k))
                        s.bk[k] = slots[k] = now_said[k]
                if s.chosen:
                    if (slots.get("problem") == "periodic service" and slots.get("also")
                            and not re.search(r"periodic|regular|general", s.chosen["title"], re.I)):
                        slots["also"] = s.chosen["title"]  # "general service + AC check": both jobs (2026-11-28)
                    else:
                        slots["problem"] = s.chosen["title"]   # the chosen service is the job (read-back, form, CRM)
                was_pending = s.sr_pending        # the read-back was waiting (a "galat"/"cancel" clears the flag below)
                if s.sr_pending and sr_is_no(user_text):
                    s.sr_pending = False
                if s.sr_pending and not sr_missing(slots) and sr_is_yes(user_text):
                    source = iter([self._file_service_request(s, slots)])
                    if (s.service_request or {}).get("status") == "site_form":
                        self._sse("site_form", s.site_fill)   # the launcher fills + submits the website's own form
                # 2026-11-24 owner flow, a server-side step machine (same with the LLM up, rate-limited or down):
                #  which service -> its page + what we do + "model aur registration?" -> booking form + "mobile number?"
                #  -> "naam?" -> read-back -> "haan" files it. A question in between is answered (fast path / LLM) and
                #  the current step's question is asked again right after (step_q below).
                L = 1 if en else 0
                mt = with_roman(user_text)
                asking = is_question(mt) and not wants_booking(mt)
                specs = named_services(mt, persona)
                if len(specs) >= 2 and not re.search(r"\bextended\b", mt, re.I):   # "paint ki warranty" = the paint job's
                    specs = [x for x in specs if x["path"] != "/extended-warranty"] or specs   # warranty (2026-11-25)
                spec = specs[-1] if specs else named_service(mt, persona)   # "general service" = regular service (QA)
                # 2026-11-25 owner: the meaning matcher (llm/intents.py, persona/acr_intents.json) reads phrasings the
                # word lists miss ("road pe rukh gya h", "AC se garam hawa"). Only an extra signal: its service is used
                # only when the rules named none, its intent only when no rule regex fired; None below its thresholds.
                mres = meaning.classify(user_text) if not spec and not bk_turn else None
                # a rule's own reading of the turn (cancel / bye / complaint / out of scope / human / wait) keeps its branch
                # (the customer's own words too: understand_turn's rewrite "AC garam hawa" dropped "pichli baar service
                # kharab ki thi" and the complaint got a cheerful AC sales pitch, 2026-11-30 QA)
                service_complaint = bool(SERVICE_COMPLAINT_RE.search(mt) or SERVICE_COMPLAINT_RE.search(with_roman(turn["text"])))
                bye_turn = bool(is_bye(user_text) or BYE_TAIL_RE.search(mt))   # "acha ruko, baad mein karta hoon, bye"
                rule_turn = bool(service_complaint or CANCEL_RE.search(mt) or bye_turn or COMPLAINT_RE.search(mt)
                                 or OUT_OF_SCOPE_RE.search(mt) or HUMAN_RE.search(mt) or is_hold(user_text) or LATER_RE.search(mt))
                if (mres and mres.service and not rule_turn and not s.form_sent and not s.sr_pending and not (s.chosen and asking)
                        and not (s.chosen and (now_said.get("car") or now_said.get("registration")))):
                    # ("Creta" at the car step is the car, not the meaning matcher's Regular Car Service, QA r3)
                    pg = next((p for p in (persona.get("pages") or {}).get("list") or []
                               if p.get("path") == mres.service.label and p.get("kind") == "service"), None)
                    if pg:
                        spec = {"path": pg["path"], "title": pg["title"], "about": pg.get("about", "")}
                        specs = [spec]
                if (spec and spec["path"] == "/extended-warranty"
                        and not re.search(r"\b(extend\w*|plan|badha\w*|extra|lambi)\b", mt, re.I)):
                    spec = None                 # "repair pe warranty milegi?" is a question, not the plan (2026-11-25 loop)
                    specs = [x for x in specs if x["path"] != "/extended-warranty"]
                    spec = specs[-1] if specs else None
                if (any(x["path"] == "/category/car-lights-and-glass-work" for x in specs) and len(specs) >= 2
                        and re.search(r"\b(dashboard|warning|indicator|wali\s+light|light\s+jal\w*|light\s+aa\s+rahi)\b", mt, re.I)):
                    # "dashboard pe battery wali light jal rahi hai" is a warning lamp, not a headlight job (loop round 6)
                    specs = [x for x in specs if x["path"] != "/category/car-lights-and-glass-work"]
                    spec = specs[-1] if specs else None
                if (spec and spec["path"] == "/insurance-claim"
                        and re.search(r"\b(renew\w*|naya\s+insurance|new\s+insurance|policy\s+(?:lena|leni|kharid\w*))\b", mt, re.I)
                        and not ACCIDENT_RE.search(mt)):
                    specs = [x for x in specs if x["path"] != "/insurance-claim"]   # a renewal is not a claim (loop)
                    spec = specs[-1] if specs else None
                rule_hit = rule_turn or bool(PRICE_RE.search(mt) or wants_booking(mt) or sr_is_yes(user_text) or sr_is_no(user_text))
                mi = (mres.intent.label if mres and mres.intent and not spec and not rule_hit
                      and not (fast and fast.kind == "exact" and fast_ok)
                      and mres.intent.label in meaning.SERVER_INTENTS else "")
                if mi:
                    self._sse("meta", {"path": "intent", "intent": mi, "score": round(mres.intent.score, 3), "ms": round(mres.ms, 1)})
                elif mres and mres.service and spec:
                    self._sse("meta", {"path": "intent", "service": spec["path"], "score": round(mres.service.score, 3), "ms": round(mres.ms, 1)})
                if mi in ("price_question", "time_question"):
                    asking = True                 # "kitni der lagegi" without a "?": answered, the flow does not advance
                holding = (is_hold(user_text) or bool(LATER_RE.search(mt)) or mi == "hold") and not spec
                offtopic = bool(OFFTOPIC_RE.search(mt)) and not CAR_WORD_RE.search(mt)
                booking_now = (wants_booking(mt) or mi == "book") and not holding and not offtopic
                if booking_now:
                    s.bk_wanted = True          # a service named later books at once (no second "book karna hai?")
                if not spec and not s.chosen and (booking_now or wants_service(mt)) and not asking:
                    for t in reversed(s.transcript):               # "theek hai, karwani hai": the last service named
                        if t.get("role") == "user" and t.get("text") != user_text:
                            spec = named_service(with_roman(t.get("text", "")), persona)
                            if spec:
                                break
                if not spec and not s.chosen and not s.form_sent and not s.sr_pending and not asking and not rule_turn \
                        and not holding:
                    spec = generic_service_choice(s, user_text, mt, booking_now, persona)
                if (not spec and not s.chosen and not s.form_sent and not s.sr_pending and not rule_turn and not fast_ok
                        and (PRICE_RE.search(mt) or mi == "price_question") and GENERIC_SERVICE_RE.search(mt)):
                    # "swift ki service kitne ki hai" (2026-12-01 e2e QA: ~4.5 s on the model, then a call-back offer):
                    # a car's plain "service" is the Regular Car Service; its page, what it includes and the price line
                    spec = named_service("regular service", persona)
                if (not spec and s.chosen and "insurance" in s.chosen.get("path", "") and not s.form_sent and not s.sr_pending
                        and GENERIC_SERVICE_RE.search(mt) and (booking_now or wants_service(mt)) and not ACCIDENT_RE.search(mt)
                        and not re.search(r"\b(insurance|insurence|bima|beema|claim\w*|cashless)\b|बीमा|क्लेम", mt, re.I)):
                    # 2026-12-02 owner: "insurance claim kaise hota hai?" then "service book karni hai" got "main aapka
                    # insurance claim book kar deti hoon": the earlier page is not this request. A plain service = Regular.
                    spec = named_service("regular service", persona)
                site = ((persona.get("knowledge") or {}).get("website") or "").rstrip("/")
                # phone / name captured by the machine itself (Devanagari names, bare names, digits in any form)
                phone_digits = ""   # the digits heard this turn at the mobile step (a partial number is read back)
                if s.form_sent and not slots.get("phone"):
                    ph = phone_in(user_text)
                    phone_digits = re.sub(r"\D", "", user_text)
                    if not ph and s.phone_part and phone_digits:   # "98765 432" then "1098": the two halves together
                        both = s.phone_part + phone_digits
                        if len(both) == 10 and both[0] in "6789":
                            ph = both
                    if ph:
                        s.bk["phone"] = slots["phone"] = ph
                        s.paused = False; s.phone_miss = 0; s.phone_part = ""
                if booking_now and s.paused:
                    s.paused = False            # "booking kar do" again: the step machine carries on
                if s.paused and slots.get("phone") and not bk_before.get("phone"):
                    s.paused = False            # the number came after all (collect() read it): the booking goes on
                    s.phone_miss = 0; s.phone_part = ""
                if s.form_sent and s.asked_name and not slots.get("name") and not asking and not bk_turn:
                    words = user_text.strip(" .!?,।").split()
                    if (1 <= len(words) <= 3 and all(NAME_WORD.match(w) for w in words)
                            and not sr_is_yes(user_text) and not sr_is_no(user_text) and not holding):
                        nm = " ".join(w.title() if w.isascii() else w for w in words)
                        s.bk["name"] = slots["name"] = nm

                def open_form(choice: dict) -> None:
                    s.booking = True
                    s.form_sent = True
                    reason = "insurance" if "insurance" in choice["path"] else "service"
                    if site_form.usable(s.context):
                        s.site_form_opened = True
                        fill = site_form.payload({**slots, "problem": choice["title"], "service": choice["title"]})
                        self._sse("site_form_open", {k: v for k, v in fill.items() if v})   # widget.js opens + pre-fills it
                    else:
                        self._sse("form", {"reason": reason, "prefill": form_prefill({**slots, "problem": choice["title"]}, reason),
                                           "services": list(SERVICE_SLUG)})

                def form_line(choice: dict, confirm: bool = True) -> str:
                    if site_form.usable(s.context):
                        line = (DETAILS_FORM_LINE_EN if en else DETAILS_FORM_LINE).format(title=choice["title"])
                    else:
                        line = (DETAILS_CARD_LINE_EN if en else DETAILS_CARD_LINE).format(title=choice["title"])
                    if "insurance" in choice["path"]:          # 2026-11-25 QA: the claim said "servicing ke liye"
                        line = line.replace("servicing ke liye aapko call aa jayega", "claim ke liye team aapko call karegi")
                        line = line.replace("you'll get a call for the servicing", "the team will call you about the claim")
                    elif choice["path"] in URGENT_PATHS:
                        line = line.replace("servicing ke liye aapko call aa jayega", "team aapko turant call karegi")
                        line = line.replace("you'll get a call for the servicing", "the team will call you right away")
                    conf = car_confirm(slots, en) if confirm else ""
                    if conf:   # owner 2026-11-26: confirm THIS customer's model + number once, then ask the next thing
                        line = conf + " " + line.replace("Shukriya ji. ", "").replace("Thank you. ", "")
                    return line

                def after_form(choice: dict) -> str:
                    """The form just opened: ask only what is still missing (car + mobile in one message used to be
                    asked the mobile again, then every name was refused, 2026-11-25 QA)."""
                    if not slots.get("phone"):
                        return form_line(choice)
                    if not slots.get("name"):
                        s.asked_name = True
                        return (FORM_NAME_LINE[L]).format(title=choice["title"])
                    return form_line(choice, confirm=False).split(". ")[0] + ". " + readback()   # read-back says the car

                def go_form(choice: dict, thanks: bool = False, lead: bool = True) -> str:
                    """2026-12-02 owner: the booking goes service -> MOBILE -> name -> confirm. The model + registration
                    step before the mobile number is gone: the form opens as soon as the customer wants the service
                    booked and the number is asked first (a car / registration said along the way is still kept)."""
                    s.interested = True
                    show_page(choice)
                    open_form(choice)
                    line = after_form(choice)
                    if not thanks:   # nothing was just given: no "Shukriya ji" for a plain "book karni hai"
                        line = line.replace("Shukriya ji. ", "Ji zaroor. " if lead else "", 1).replace(
                            "Thank you. ", "Sure. " if lead else "", 1)
                    return line

                def show_page(choice: dict, again: bool = False) -> None:
                    # again: a service switched after the form opened ("page aur form dono update kar diye") goes back to
                    # its page even if it was opened earlier in the call (2026-12-02 e2e: AC -> denting -> AC stayed on denting)
                    here = str(((s.context or {}).get("page") or {}).get("url") or "").rstrip("/")
                    if again and here == (site + choice["path"]).rstrip("/"):
                        return                       # already on it (opened earlier this turn)
                    if NAV_ON and (choice["path"] not in s.nav_opened or again):
                        s.nav_opened.add(choice["path"])
                        self._sse("navigate", {"path": choice["path"], "title": choice["title"], "url": site + choice["path"]})
                        try:
                            s.context.setdefault("page", {})["url"] = site + choice["path"]
                            s.context["page"]["title"] = choice["title"]
                        except Exception:  # noqa: BLE001
                            pass

                def readback() -> str:
                    s.sr_pending = True
                    car = (" " + " ".join(x for x in (slots.get("car", ""), slots.get("registration", "")) if x)) if slots.get("car") else ""
                    title = slots.get("problem") or (s.chosen or {}).get("title", "")
                    if slots.get("also") and slots["also"] not in title:
                        title += (" aur " if not en else " and ") + slots["also"]
                    if slots.get("when"):            # the time the customer said, never one of Neha's own
                        car += ", " + slots["when"]
                    if slots.get("pickup") in ("yes", "no"):   # walk-in or pickup, as the customer said
                        car += {("yes", 0): ", pickup ke saath", ("no", 0): ", aap khud workshop aayenge",
                                ("yes", 1): ", with pickup", ("no", 1): ", you'll bring the car in"}[(slots["pickup"], L)]
                    return READBACK[L].format(title=title, car=car,
                                              digits=" ".join(slots.get("phone", "")), name=slots.get("name", ""))

                confirm_stage = was_pending or (s.form_sent and slots.get("phone") and slots.get("name"))
                fixed_name = (corrected_name(user_text) or name_correction(user_text)) if confirm_stage else ""
                fixed_phone = phone_in(user_text) if confirm_stage else ""
                # a side question about the chosen service ("warranty milti hai?", "seat ki dhulai bhi?", "PPF aur ceramic
                # mein fark?") stays on its page; only a different service on its own switches (2026-11-25 QA)
                chosen_words = {w for x in ((s.chosen or {}).get("words") or []) for w in str(x).lower().split()
                                if len(w) >= 4 and w not in ("service", "servicing", "karwani", "karwana", "change", "check", "repair")}
                stay = bool(asking and s.chosen and (len(specs) >= 2 or ATTR_RE.search(mt)
                                                     or chosen_words & set(re.findall(r"[a-z]+", mt.lower()))))
                # 2026-12-02 calls eval: a customer phrasing that IS a curated question (exact match, or a near-certain
                # one for a Hindi-script turn) gets that answer, not a rule's guess: "gaadi ki photo bhej doon damage
                # ki" got the worry line, "kal ki booking cancel karni hai" / "booking aage kar do" the booking flow (the
                # reschedule even opened the Suspension form), "hindi mein baat karo" the hand-off, "क्लेम के लिए कौन से
                # कागज़ लगेंगे" the service overview. Not inside a running booking, and never over safety / accident.
                exact_first = bool(fast and fast_ok and (fast.kind == "exact" or (hi_roman and fast.score >= 0.88))
                                   and not (s.form_sent or s.sr_pending or bk_turn) and not ACCIDENT_RE.search(mt)
                                   and not SAFETY_RE.search(mt)
                                   and not (booking_now and not (CANCEL_RE.search(mt) or RESCHEDULE_RE.search(mt)))
                                   # "insurance claim karna hai" names a service and wants it: the flow, not a FAQ row
                                   and not (spec and not asking and WANT_RE.search(mt)
                                            and not (CANCEL_RE.search(mt) or RESCHEDULE_RE.search(mt))))
                if exact_first:
                    self._sse("meta", {"path": "exact_first"})
                near = nearest_branch(mt) if not (s.form_sent or s.sr_pending or bk_turn) else None
                if source is None and near and not exact_first:
                    source = iter([NEAR_LINE[L].format(area=near[0], branch=near[1])])
                if source is None and FORM_ON and not exact_first:
                    if (was_pending or s.form_sent or s.interested) and (CANCEL_RE.search(mt) or mi == "cancel") and not spec:
                        s.sr_pending = False; s.form_sent = False; s.booking = False; s.interested = False
                        s.asked_name = False
                        source = iter([CANCEL_LINE[L]])
                    elif bk_turn and not spec:
                        # 2026-11-28 QA r3: a booking detail in any order. Say back what this turn gave, then ask the
                        # first thing still missing (service -> car -> form + mobile -> name -> read-back).
                        ack = slot_ack(bk_turn, bk_before, en)
                        stp = booking_step(s, slots)
                        if stp == "offer":                       # explained, and now a detail: that is a yes
                            s.interested = True
                            stp = "car"
                        if was_pending or stp == "confirm" or (s.form_sent and slots.get("phone") and slots.get("name")):
                            nxt = readback()                     # everything known (or corrected): read back again
                        elif stp == "car":                       # the car is optional: the form opens with what we have
                            show_page(s.chosen)
                            open_form(s.chosen)
                            if not slots.get("phone"):
                                nxt = form_line(s.chosen, confirm=False).replace("Shukriya ji. ", "").replace("Thank you. ", "")
                            elif not slots.get("name"):
                                s.asked_name = True
                                nxt = (FORM_NAME_LINE[L]).format(title=s.chosen["title"]).split(". ", 1)[-1]
                            else:
                                nxt = readback()
                        elif stp == "phone":              # a detail was given: the plain question, not the "optional" one
                            nxt = STEP_Q["phone"][L]
                        elif stp == "name":
                            s.asked_name = True
                            nxt = STEP_Q["name"][L]
                        else:                                    # no service yet: which one (the options once)
                            s.asked_which = True
                            q = gentle_step(s, "which", STEP_Q["which"][L], en)
                            if q == STEP_Q["which"][L]:
                                q += (" Jaise regular service, AC, battery, brakes ya denting-painting?" if not en else
                                      " For example regular service, AC, battery, brakes, or denting and painting?")
                            nxt = q
                        source = iter([(ack + " " + nxt).strip()])
                    elif confirm_stage and ((fixed_phone and fixed_phone != bk_before.get("phone")) or
                                            (fixed_name and fixed_name != bk_before.get("name"))):
                        if fixed_phone:
                            s.bk["phone"] = slots["phone"] = fixed_phone
                        if fixed_name:
                            s.bk["name"] = slots["name"] = fixed_name
                        source = iter([readback()])            # read back the corrected details, then "haan" files them
                    elif service_complaint and not s.form_sent and not s.sr_pending:
                        s.booking = True                    # the mobile number goes to a senior advisor (HUMAN flow)
                        source = iter([SORRY_LINE[L]])
                    elif (not s.form_sent and not s.sr_pending and not phone_in(user_text)
                          and CHANGE_NUMBER_RE.search(mt)):
                        s.booking = True                    # "booking mein number badalna hai": the next number is kept
                        source = iter([CHANGE_NUMBER_LINE[L]])
                    elif (SAFETY_RE.search(mt) and not s.sr_pending
                          and not (fast_ok and DRIVE_WARN_RE.search(fast.text(s.language)))):
                        # (a saved answer that itself says when not to drive, kb2-brake-noise-safe, is said instead)
                        # "kya ye dangerous hai? chala sakta hu?": never left to the model (it timed out into "samajh
                        # nahi paayi", 2026-11-28 QA). Brakes: don't drive, book an inspection; then the booking goes on.
                        line = safety_answer(user_text, s, en)
                        safety_turn = True              # a "don't drive" answer is said whole (no 3-sentence cap)
                        if not s.chosen and not s.form_sent and line == SAFETY_BRAKE[L]:
                            b = named_service("brake", persona)
                            if b:
                                s.chosen = b; s.interested = False
                                show_page(b)
                        stp = booking_step(s, slots)
                        q = (gentle_step(s, stp, step_question(stp, en, slots), en) if stp in ("car", "phone", "name", "confirm")
                             else SAFETY_OFFER[L])
                        source = iter([line + " " + q])
                    elif bye_turn or mi == "goodbye":
                        # bye / thanks also closes a booking in progress ("achha bye", "ठीक है, धन्यवाद" got the mobile
                        # question again, 2026-11-28 QA); a second goodbye is a short one
                        mid = bool(not s.service_request and (s.form_sent or s.interested or s.sr_pending))
                        if mid:
                            s.paused = True
                        source = iter([bye_line(s, L, booking=mid)])
                    elif TRUST_RE.search(mt) and not spec and not service_complaint:
                        source = iter([TRUST_LINE[L]])
                    elif (COMPLAINT_RE.search(mt) or mi == "complaint") and not spec:
                        source = iter([COMPLAINT_LINE[L]])
                    elif not spec and (offtopic or (not fast_ok and (OUT_OF_SCOPE_RE.search(mt) or mi == "out_of_scope"))):
                        g = persona.get("guardrails") or {}
                        source = iter([(g.get("out_of_scope_line_en") if en else g.get("out_of_scope_line")) or HOLD_LINE[L]])
                    elif not spec and (HOW_ARE_YOU_RE.search(mt) or HOW_ARE_YOU_RE.search(user_text)):
                        source = iter([HOW_ARE_YOU_LINE[L]])
                    elif not spec and IDENTITY_RE.search(mt):    # "aap insaan ho ya robot?" is not a handoff request
                        source = iter([IDENTITY_LINE[L]])
                    elif not spec and (HUMAN_RE.search(mt) or (mi == "human_handoff" and not INFO_Q_RE.search(mt))):
                        s.booking = True
                        s.form_sent = s.form_sent or False
                        source = iter([HUMAN_LINE[L]])
                    elif holding:
                        source = iter([HOLD_LINE[L]])
                    elif (not s.chosen and not s.form_sent and not spec and not asking and len(mt.split()) <= 4
                          and (sr_is_no(user_text) or NOT_INTERESTED_RE.search(mt))
                          and (s.asked_which or (last_bot(s, 1) or [""])[0].rstrip().endswith("?"))):
                        s.asked_which = False                    # "nahi" to "which service?": offer help, no re-ask
                        source = iter([NO_NEED_LINE[L]])
                    elif s.paused and ACK_RE.search(user_text):
                        source = iter([NO_MORE[L]])              # "ok" after the booking was put aside: no push
                    elif (s.form_sent and not slots.get("phone") and not s.sr_pending and not car_fixed
                          and SR_REG_RE.search(user_text)):
                        # the car's number said where the mobile was asked: noted, then the mobile again
                        reg = re.sub(r"[^A-Za-z0-9]", "", SR_REG_RE.search(user_text).group(1)).upper()
                        s.bk["registration"] = slots["registration"] = reg
                        s.paused = False
                        source = iter([REG_AT_PHONE[L].format(reg=" ".join(reg))])
                    elif (s.form_sent and not slots.get("phone") and not s.sr_pending and not s.paused and not spec
                          and not car_fixed and not ACK_RE.search(user_text)
                          and not asking and NOT_INTERESTED_RE.search(mt) and not re.search(r"\d", user_text)):
                        s.paused = True                          # "nahi" / "number nahi dena": acknowledged, not asked again
                        source = iter([REFUSE_LINE[L]])
                    elif (s.form_sent and not slots.get("phone") and not s.sr_pending and not s.paused and not spec
                          and not car_fixed and not ACK_RE.search(user_text)
                          and (6 <= len(phone_digits) <= 9 or (len(phone_digits) < 3 and not SIDE_Q_RE.search(mt)))):
                        if 6 <= len(phone_digits) <= 9:          # a partly heard number: read back what was heard
                            s.phone_part = phone_digits; s.phone_miss = 0
                            d = " ".join(phone_digits)
                            source = iter([PHONE_PART[L].format(d=d)])
                        else:                                    # STT garbage: the number was not heard
                            s.phone_miss += 1
                            if s.phone_miss >= 3:
                                s.paused = True
                                source = iter([REFUSE_LINE[L]])
                            else:
                                source = iter([(PHONE_UNCLEAR if s.phone_miss == 1 else PHONE_TYPE)[L]])
                    elif was_pending and sr_is_no(user_text) and car_fixed:
                        # "nahi, car Baleno hai" at the read-back: the fix is in the same sentence; re-fill the form
                        # and read back the corrected details at once instead of "kya badalna hai?"
                        if s.site_form_opened and site_form.usable(s.context):
                            fill = site_form.payload({**slots, "service": slots.get("problem", "")})
                            self._sse("site_form_open", {k: v for k, v in fill.items() if v})
                        source = iter([("Ji, theek kar diya. " if not en else "Corrected. ") + readback()])
                    elif was_pending and sr_is_no(user_text):
                        s.sr_pending = False
                        source = iter([NOT_YES[L]])
                    elif len(specs) >= 2 and not asking and not (s.chosen and s.chosen["path"] in {x["path"] for x in specs}):
                        s.asked_which = True
                        two = TWO_LINE[L].format(a=specs[-2]["title"], b=specs[-1]["title"])
                        if ACCIDENT_RE.search(mt) and not asking:   # 2026-12-02 QA: "accident ho gaya, bumper toot gaya"
                            two = ACCIDENT_LEAD[L] + " " + two.replace("Ji, dono", "Dono", 1)   # got "Ji, dono ho jayenge" only
                        source = iter([two])
                    elif spec and asking and s.form_sent and spec["path"] != (s.chosen or {}).get("path"):
                        show_page(spec)     # mid-booking question about another service: its page, the model answers
                    elif (spec and not stay and (not asking or not s.form_sent)
                          and (not s.chosen or spec["path"] != s.chosen["path"])):
                        # 2026-11-25 owner: a QUESTION about a service ("clutch ka kharcha kitna?", "suspension mein
                        # kya check karte ho?") also opens that service's page and explains it, the same as naming it
                        changed = s.form_sent
                        s.chosen = spec
                        slots["problem"] = spec["title"]
                        show_page(spec, again=changed)
                        if changed:                                  # a correction after the form opened
                            open_form(spec)
                            source = iter([CHANGE_LINE[L].format(title=spec["title"]) + " " + step_question(booking_step(s, slots), en, slots)])
                        elif booking_now and slots.get("car"):     # knows the car and asks to book: form at once
                            s.interested = True
                            open_form(spec)
                            source = iter([after_form(spec)])
                        else:
                            # step 2 (2026-11-25 owner): the page opens, Neha says what is done there and the price,
                            # then asks if there is anything else to know. Model + registration only once the customer
                            # wants to go ahead ("book karni hai" in the same breath counts).
                            about = about_line(spec) or spec["title"]
                            if en:
                                about = english_about(about)       # "flywheel ka kaam" leaked into English (QA)
                            line = (EXPLAIN_LINE_EN if en else EXPLAIN_LINE).format(title=spec["title"], about=about)
                            line = line.replace(" " + STEP_Q["car"][L], "") + price_line(spec, en, s)
                            if not asking and ACCIDENT_RE.search(mt):    # 2026-11-25 loop: "accident ho gaya" got a cheerful "Ji zaroor"
                                line = ACCIDENT_LEAD[L] + " " + line.replace("Ji zaroor, screen", "Screen").replace("Sure, the", "The")
                            elif not asking and PROBLEM_RE.search(mt):  # a problem told, not a request: "samajh gayi", not "zaroor"
                                line = line.replace("Ji zaroor, screen", "Ji, samajh gayi. Screen").replace("Sure, the", "I see. The")
                            said_now = sr_collect([{"role": "user", "text": with_roman(user_text)}])
                            # (2026-12-01 e2e QA: "gaadi raste mein band ho gayi, towing milegi?" is a breakdown NOW even
                            # with a question mark: it got the page line + "team confirm kar degi" from the model)
                            urgent_now = spec["path"] in URGENT_PATHS and (not asking or (STRANDED_RE.search(mt) and not PRICE_RE.search(mt)))
                            if urgent_now:
                                # a question ("roadside mein kya milta hai?", "fuel delivery karte ho?") gets its answer
                                s.interested = True
                                line = URGENT_LINE[L].format(title=spec["title"], about=about)
                            elif said_now.get("car") and phone_in(user_text) and not asking:
                                # "Main Vikas, i20 ka brake check karwana hai, kal 5 baje, number 99900..." (2026-11-30
                                # QA): everything in one breath got "aur kuch jaanna hai?"; the form opens, read-back next
                                s.interested = True
                                open_form(spec)
                                line = after_form(spec)
                            elif said_now.get("car") and said_now.get("registration") and not asking:
                                # "meri Alto hai DL1CX9999, AC thanda nahi": ready to book. Short: the page sentence + the form
                                line = line.split(". ")[0].rstrip(".") + ". " + go_form(spec, thanks=True)
                            elif (booking_now or s.interested or s.bk_wanted) and not asking:
                                # (a booking asked or a detail given before: no offer) -> the form, mobile number first
                                # (kept short, 2026-12-02: the page sentence, then the form's own line + the next question;
                                # the "what we do" + price sentences pushed the question past the 3-sentence cap)
                                form = go_form(spec, lead=False)
                                first = line.split(". ")[0].rstrip(".")
                                if first.startswith(("Ji zaroor, screen", "Sure, the")):   # the form line names the service
                                    first = "Sure" if en else "Ji zaroor"
                                line = form if s.sr_pending else first + ". " + form
                            else:
                                s.interested = False     # a question about it: offer again, "haan" then asks the car
                                line += " " + offer_question(spec, en, s)
                                if fast_ok and not (ACCIDENT_RE.search(mt) and not asking):
                                    # 2026-11-28 QA r2: a saved answer that fits ("bhai mujhe bas oil change karwana
                                    # hai" -> kb2-oil-change-only, "pre purchase inspection", "brake cheekhne ki
                                    # awaaz") is said after the page opens; the offer follows it, the overview of the
                                    # page no longer replaces it
                                    fast_keep = True
                            if not urgent_now and (fast_keep or (asking and not PRICE_RE.search(mt)
                                                                 and not ABOUT_Q_RE.search(mt))):
                                # a specific question ("Full AC service mein kitna time lagta hai?"): the page opens and
                                # the real answer follows (fast path / model), then the offer; the template used to
                                # replace the answer (2026-11-25 KB check)
                                lead_in = PAGE_OPEN_LINE[L].format(title=spec["title"])
                            else:
                                source = iter([line])
                    elif (s.chosen and not s.form_sent and (PRICE_RE.search(mt) or mi == "price_question")
                          and not (fast and fast.kind == "exact")   # "pickup ka alag charge?" has its own FAQ row
                          and (not spec or spec["path"] == s.chosen["path"])):
                        # the price of the chosen service: the owner's line or "estimate after inspection", never a
                        # number from another service (2026-11-25: battery got the annual-service price)
                        pl = price_line(s.chosen, en, s, asked=True).strip() or PRICE_UNKNOWN[L].strip()
                        source = iter([(pl + " " + (go_form(s.chosen) if s.interested else offer_question(s.chosen, en, s))).strip()])
                    elif s.chosen and not s.form_sent and not s.interested and not asking:
                        # explained, waiting: questions go to the model below (the offer is asked again after the
                        # answer); car details, "haan" / "book kar do" = interest; "nahi" = no push
                        said = sr_collect([{"role": "user", "text": with_roman(user_text)}])
                        ph_now = phone_in(user_text)
                        if ph_now:                                   # a volunteered mobile is kept (QA: it was ignored)
                            s.bk["phone"] = slots["phone"] = ph_now
                        if ph_now and not (said.get("car") or said.get("registration") or slots.get("car")):
                            source = iter([go_form(s.chosen, thanks=True)])   # a mobile given: the name is next
                        elif said.get("car") or said.get("registration") or (ph_now and slots.get("car")):
                            s.interested = True
                            show_page(s.chosen)
                            open_form(s.chosen)
                            source = iter([after_form(s.chosen)])
                        elif (shows_interest(mt, False) or (spec and spec["path"] == s.chosen["path"])
                              or (mi == "book" and not NOT_INTERESTED_RE.search(mt))):
                            s.interested = True
                            if slots.get("car") and slots.get("registration"):
                                show_page(s.chosen)
                                open_form(s.chosen)
                                source = iter([after_form(s.chosen)])
                            else:
                                source = iter([go_form(s.chosen)])
                        elif (sr_is_no(user_text) or NOT_INTERESTED_RE.search(mt) or CANCEL_RE.search(mt)
                              or mi in ("not_interested", "cancel")):
                            source = iter([NO_MORE[L]])      # "not interested" got "didn't catch" (QA)
                    elif (s.chosen and not s.form_sent and not asking and spec and spec["path"] == s.chosen["path"]
                          and not slots.get("car") and not slots.get("registration")):
                        # "haan, AC service karwani hai" only confirms the service: the form, mobile number first
                        source = iter([go_form(s.chosen)])
                    elif (s.chosen and not s.form_sent and not asking and sr_is_yes(user_text)
                          and len(mt.split()) <= 3 and not slots.get("car") and not slots.get("registration")):
                        # a bare "yes" (2026-12-02: the car step is gone, so this is a yes to booking it)
                        source = iter([go_form(s.chosen)])
                    elif s.chosen and not s.form_sent and not asking:
                        source = iter([go_form(s.chosen, thanks=True)])   # car details (or "pata nahi") -> form
                    elif s.form_sent and not asking and (car_fixed or (
                            (now_said.get("car") or now_said.get("registration")) and not phone_in(user_text)
                            and not s.sr_pending and not slots.get("phone"))):
                        # "nahi, number DL3CAB9876 hai": its digits are not a bad mobile number. Say the corrected
                        # car back, re-fill the open form, then the step that is still due (or a fresh read-back).
                        # 2026-12-02: the mobile is asked before the car now, so a car said at the mobile step
                        # ("Swift DL3CAB1234") is noted the same way, not read as a wrong mobile number.
                        if s.site_form_opened and site_form.usable(s.context):
                            fill = site_form.payload({**slots, "service": slots.get("problem", "")})
                            self._sse("site_form_open", {k: v for k, v in fill.items() if v})
                        fix = car_confirm(slots, en)
                        if car_fixed:
                            fix = fix.replace("note kar liya", "theek kar diya").replace("Got it", "Corrected")
                        if not slots.get("phone"):
                            nxt = STEP_Q["phone"][L]
                        elif not slots.get("name"):
                            s.asked_name = True
                            nxt = STEP_Q["name"][L]
                        else:
                            nxt = readback()
                        source = iter([fix.split(". ")[0] + ". " + nxt])
                    elif s.form_sent and not s.sr_pending and not asking and not s.paused:
                        if not slots.get("phone"):
                            said_digits = bool(re.search(r"\d{3,}", user_text))
                            if (not said_digits and ACK_RE.search(user_text)
                                    and STEP_Q_ALT["phone"][L] in (last_bot(s, 1) or [""])[0]):
                                s.paused = True     # "ok", "ok" to the number twice: no third ask (2026-11-28 QA loop)
                                source = iter([PHONE_LATER[L]])
                            else:
                                source = iter([PHONE_AGAIN[L] if said_digits else gentle_step(s, "phone", STEP_Q["phone"][L], en)])
                        elif not slots.get("name"):
                            s.asked_name = True
                            source = iter([gentle_step(s, "name", STEP_Q["name"][L], en)])
                        elif not s.sr_pending:
                            source = iter([readback()])
                    elif (not s.chosen and not spec and not asking and fast_ok
                          and (wants_some_service(mt) or booking_now or mi == "generic_service_wanted")):
                        # "Swift ki service karwani hai" -> what the Swift service includes, then step 1's "which
                        # service?" (the row's own closing question is dropped for it)
                        fast_keep = True
                        s.asked_which = True
                    elif (not s.chosen and not spec and not asking
                          and not (fast and fast.kind == "exact")   # a word-for-word FAQ answer beats "which service?" (loop)
                          and (wants_some_service(mt) or booking_now or mi == "generic_service_wanted")):
                        again = s.asked_which
                        s.asked_which = True                         # step 1
                        source = iter([(STEP_Q["which"][L] + (" Engine, battery, AC, brakes, tyres ya denting-painting?" if not en else
                                                              " Engine, battery, AC, brakes, tyres, or denting and painting?"))
                                       if again else (ASK_WHICH_EN if en else ASK_WHICH)])
                step = booking_step(s, slots)
                step_q = gentle_step(s, step, step_question(step, en, slots), en) if source is None else ""
                if step_q and step == "offer":
                    step_q = offer_question(s.chosen, en, s)     # "...insurance claim book kar doon?"; rotated, or none
                # the offline script (LLM down) follows the machine: nothing of its own when the step question is appended
                s.brain.pending_ask = "-" if step_q else (step_question("which", en) if not s.chosen and not s.form_sent else "")
                if s.chosen:
                    s.brain.slots["service"] = s.chosen["title"]
                if source is None and step:
                    kb_extra = (kb_extra + "\n\n" if kb_extra else "") + (
                        "## Booking in progress\nAnswer the customer's question in one or two short sentences from the "
                        "passages only. Do NOT ask any question and do not ask for name, number, car or mobile: the system "
                        "asks the next booking question itself right after your answer.")
                    if s.chosen:
                        known = service_price(s.chosen.get("path", ""), en)
                        kb_extra += (f"\nThe customer is looking at {s.chosen['title']}. "
                                     + (f"Owner's price for it: {known}. " if known else
                                        ("There is no fixed price list for it: never invent a number. You ALREADY told the "
                                         "customer the estimate comes after inspection: do not say it again unless they "
                                         "ask about the price now. " if price_said(s) else
                                         "There is no fixed price list for it: never invent a number; if the customer asks "
                                         "the price, say the exact estimate depends on the car and the work and the team "
                                         "gives it after inspection. "))
                                     + "Explain what is included, how long it takes and why it matters, from the passages.")
                    kb_extra += ("\nReply in " + ("English only." if en else "the customer's language (Hinglish / Hindi)."))
                    kb_extra += ("\nNever fix or confirm an appointment time yourself: "
                                 + (f"the customer asked for '{slots['when']}'; say the team will call to confirm it."
                                    if slots.get("when") else "the team calls to confirm the time."))
                if source is None and not step and not s.paused and (s.booking or s.sr_pending or s.form_sent):
                    kb_extra = (kb_extra + "\n\n" if kb_extra else "") + sr_prompt_block(slots, s.sr_pending, form_open=s.form_sent)
                elif source is None and not step and sr_wants(s.transcript, slots):
                    kb_extra = (kb_extra + "\n\n" if kb_extra else "") + SERVICE_GUIDE
                in_request = bool(s.sr_pending or s.form_sent or s.booking or sr_wants(s.transcript, slots))
            if source is None and fast:
                answer = fast.text(s.language).strip().replace("\ufffd", "")
                in_flow = bool(step_q) or bool(getattr(s, "chosen", None)) or bool(s.form_sent)
                if in_flow and not is_question(with_roman(user_text)) and not fast_keep:
                    fast = None                 # "number yaad nahi" is a booking answer, not an FAQ (2026-11-24 sim)
                elif not fast_ok:
                    # fast_usable(): no money from another service's call ("AC gas refill" got 1000, 2026-11-25), a
                    # price question gets a price (or "price depends ... estimate"), a "how long" question a duration
                    fast = None
                else:
                    if step_q or step:
                        answer = ("".join(drop_detail_asks([answer], when=s.bk.get("when") or "")).rstrip() + " " + step_q).strip()
                    elif not answer.endswith("?") and not ASKS_FOR_RE.search(answer):
                        answer += " " + fast_follow_up(sr_collect(s.transcript) if service else {}, en)
                    source = iter([answer])
            # chat response cache: exact-match, context-free questions skip the LLM entirely
            if source is None and not u_turn and chat_cacheable(user_text, in_request=in_request):
                cached = _chat_cache_get(user_text) or cached_reply(user_text)
                if cached and not content_free(cached, user_text):
                    source = iter([cached])
            # LATENCY 2026-12-01 (e2e bench): a lookup that was still running when the rules ran is waited for only now,
            # when the model is about to answer; its curated row (the strict fast path missed it) still answers first
            late = s.knowledge_late() if source is None else None
            if late is not None:
                l_block, l_hits = late
                tm.mark("kb_late")
                kb_extra = l_block + ("\n\n" + kb_extra if kb_extra else "")
                if l_hits:
                    hits = l_hits
                    s.brain.context = hits
                    self._sse("sources", {"results": [
                        {"url": h.get("url"), "title": h.get("title"), "score": h.get("score"), "page_type": h.get("page_type")}
                        for h in hits]})
                    fk = (kb_row_match(hi_roman or user_text, hits, en, persona=persona)
                          if fp and not u_turn and not s.form_sent and not bk_turn else None)
                    in_flow = bool(step_q) or bool(getattr(s, "chosen", None)) or bool(s.form_sent)
                    if fk and fast_usable(fk, user_text, s.language) and not (in_flow and not is_question(with_roman(user_text))):
                        self._sse("meta", {"path": "fast", "kind": "kb", "score": round(fk.score, 3), "late": True})
                        answer = fk.text(s.language).strip().replace("�", "")
                        if step_q or step:
                            answer = ("".join(drop_detail_asks([answer], when=s.bk.get("when") or "")).rstrip() + " " + step_q).strip()
                        elif not answer.endswith("?") and not ASKS_FOR_RE.search(answer):
                            answer += " " + fast_follow_up(sr_collect(s.transcript) if service else {}, en)
                        source = iter([answer])
            streamed = False     # the reply comes from the model as it writes (capped as it streams, not trimmed whole)
            _tg = getattr(s, "tg", None) or {}
            if source is None and _tg.get("phone"):   # owner 2026-12-04: the number was given, Neha asked for it again
                kb_extra = ((kb_extra or "") + "\n\nCustomer's mobile number (already given, do NOT ask for it again; "
                            f"say it digit by digit if you confirm it): {_tg['phone']}"
                            + (f". Customer's name: {_tg['name']}" if _tg.get("name") else "")
                            + ". Never write template slots like {phone} or {name}.").strip()
            if source is None and tts_prewarm_due:   # the model answers: its first clip is fresh, warm the sockets now
                threading.Thread(target=_tts_client.openai_tts_prewarm, daemon=True, name="tts-prewarm").start()
            if source is None and toy_step_q and not step_q:
                step_q = toy_step_q     # a Toyota booking is open: the model answers, then its step question
            if source is None and (step_q or step):
                import itertools
                streamed = True
                source = itertools.chain(drop_detail_asks(stream_reply(s.messages(extra=kb_extra), fallback=s.brain,
                                                                       deadline=turn_deadline),
                                                      when=s.bk.get("when") or ""), iter([" " + step_q]))
            if lead_in and source is not None:
                import itertools
                source = itertools.chain(iter([lead_in + " "]), source)
            if source is None:
                source = stream_reply(s.messages(extra=kb_extra), fallback=s.brain, deadline=turn_deadline)
                u_model = True
                streamed = True
            else:
                u_model = False
            if any(t.get("role") == "assistant" for t in s.transcript):
                source = no_regreet(source)    # never "Namaste! Main Neha..." again mid-call (offline brain, 2026-11-28 QA)
            source = drop_translation(source)   # a call note's "English: ..." line is never spoken (QA r2)
            if streamed and not session_has_phone(s, user_text):
                source = no_false_noted(source, en)   # the model never says "note kar liya" with no number (2026-12-09)
            if u_turn.get("prefix"):
                # several questions: the fixed facts first, then the flow's / model's answer to the rest
                import itertools
                source = itertools.chain(iter([u_turn["prefix"] + " "]), soften_start(source))
            # 2026-11-28 QA r3: at most MAX_SENTENCES spoken sentences (14% of turns had 5-7). A safety line is whole.
            if not safety_turn:
                multi = bool(u_turn.get("prefix"))    # several questions: one more sentence, the offer goes first
                source = (cap_stream(source, MAX_SENTENCES + multi) if streamed else
                          iter([trim_sentences("".join(source), MAX_SENTENCES + multi, multi=multi)]))
                # sales QA 2026-12-09 #6: not for a Galaxy Toyota booking step / read-back / location card ("Jaisa maine
                # abhi bataya, hamara okhla ..." broke the casing and re-said the step)
                _toy_flow = bool(toy) and (bool(toyota.state(s).get("flow")) or bool(re.search(
                    r"_(start|phone|name|model|when|showroom|service|reg|itype|confirm|filed|again|fix)$|^(location|timing|connect\w*|thanks_close|booking_cancel)$",
                    toy.kind or "")))
                if not streamed and not (s.sr_pending or s.form_sent or bk_turn or _toy_flow):
                    # a fixed answer already given in this call is not read out word for word again (2026-12-01 e2e QA)
                    _said_before = [t.get("text", "") for t in s.transcript if t.get("role") == "assistant"][-6:]
                    source = iter([vary_repeat("".join(source), _said_before, en)])
            tm.mark("pre")                      # everything before the reply's first word (rules, fast path, kb)
            bridge_said, bridge_strip = "", False
            if streamed:
                # hard per-turn deadline: no first words by TURN_HARD_S after the turn started -> the graceful line,
                # in the conversation's own voice (cached), instead of silence
                # (+ the thinking bridge when the model's first words are not there THINK_BRIDGE_MS from now)
                b_at = (max(tm.t0 + THINK_BRIDGE_MS / 1000.0, time.perf_counter() + THINK_BRIDGE_MIN_MS / 1000.0)
                        if bridge_wanted(user_text, model_turn=u_model, prefix=bool(u_turn.get("prefix")),
                                         safety=safety_turn) else None)
                source = first_by(source, tm.t0 + TURN_HARD_S, SLOW_LINES[1] if en else SLOW_LINES[0], bridge_at=b_at)
            for token in source:
                if token is BRIDGE:
                    if s.generation != my_gen:
                        self._sse("interrupted", {"generation": my_gen})
                        return
                    line = pick_bridge(s, en, female, bc)
                    if line and not spoken:
                        bridge_said = _script(line)
                        emo = emotion_of(bridge_said)
                        self._sse("sentence", {"voice": voice, "index": idx, "text": bridge_said, "emotion": emo,
                                               "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, bridge_said),
                                               "bridge": True})
                        # warm clip (start-up); not one of the turn's jobs, so the answer's first clip keeps its race
                        _tm_keep, _TTS_CTX.tm = _TTS_CTX.tm, None
                        try:
                            prefetch_tts([bridge_said], voice=voice)
                        finally:
                            _TTS_CTX.tm = _tm_keep
                        idx += 1
                        bridge_strip = True
                    continue
                tm.mark("tok")
                if s.generation != my_gen:  # barge-in: a newer turn superseded us
                    self._sse("interrupted", {"generation": my_gen})
                    return
                buf += token
                if bridge_strip:
                    # after the bridge her answer starts with its content, not a second "Acha," / "Ji," / "Haan ji,"
                    # ("Samajh gayi. Bilkul ji, Hilux..." -> "Hilux...": every leading acknowledgement goes)
                    m_b = _BRIDGE_DUP.match(buf)
                    while m_b:
                        buf = buf[m_b.end():]
                        buf = buf[:1].upper() + buf[1:]
                        m_b = _BRIDGE_DUP.match(buf)
                    if len(buf.split()) >= 3:
                        bridge_strip = False
                # First words first: an opening interjection ("Acha, ...", "Haan ji, ...") goes out on its own the
                # moment the comma arrives. Those clips are warm from start-up, so the customer hears her react
                # ~1 s before the first full sentence can be synthesized (Edge needs ~1 s per fresh clip).
                if idx == 0 and not spoken:
                    m_int = _OPENER.match(buf)
                    if m_int and (bc or DIRECT_ANSWERS):
                        # the backchannel already reacted ("hmm" / "haan ji" at +30 ms): a second interjection
                        # only delays the answer (2026-11-24: "hmm" + "haan ji" + "bilkul." = 4.6 s before content)
                        buf = buf[m_int.end(1):].lstrip(" ,!")
                        buf = buf[:1].upper() + buf[1:]
                        m_int = None
                    if m_int:
                        opener, buf = m_int.group(1), buf[m_int.end(1):].lstrip(" ,!")
                        # an English-speaking customer never hears "haan ji" / "acha", even if the model slips
                        word = opener.lower().strip(" ,!")
                        piece = _script((EN_OPENER.get(word, word.capitalize()) + opener[-1]) if en
                                        else cached_opener(opener, persona, avoid=avoid_opener))
                        spoken.append(piece)
                        emo = emotion_of(piece)
                        self._sse("sentence", {"voice": voice, "index": idx, "text": piece, "emotion": emo,
                                               "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, piece)})
                        prefetch_tts([piece], voice=voice, emotion=emo)
                        idx += 1
                # First clause first: 3-10 words are enough for the first clip, so audio starts while the
                # model is still writing the rest of that sentence. Once only; later flushes are sentences.
                if not clause_done:
                    cut = split_first_phrase(buf)
                    if cut:
                        head, buf = cut
                        piece = _script(humanize(head, max_words=max_words, language=s.language, female=female))
                        if piece:
                            spoken.append(piece)
                            emo = emotion_of(piece)
                            self._sse("sentence", {"voice": voice, 
                                "index": idx,
                                "text": piece,
                                "emotion": emo,
                                "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, piece),
                            })
                            prefetch_tts([piece], voice=voice, emotion=emo)
                            idx += 1
                        clause_done = True
                # flush at a sentence boundary so TTS can start before the reply ends
                while True:
                    m = split_sentences(buf)
                    if len(m) <= 1:
                        break
                    clause_done = True  # a full sentence is already granular
                    # keep the buffer's trailing space: the next token ("Screen par...") must not glue onto "hain."
                    head, buf = m[0], " ".join(m[1:]) + (" " if buf[-1:].isspace() else "")
                    piece = _script(humanize(head, max_words=max_words, language=s.language, female=female))
                    if not piece:
                        continue
                    spoken.append(piece)
                    emo = emotion_of(piece)
                    self._sse("sentence", {"voice": voice, 
                        "index": idx,
                        "text": piece,
                        "emotion": emo,
                        "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, piece),
                    })
                    prefetch_tts([piece], voice=voice, emotion=emo)  # synthesis runs while the model is still writing the next sentence
                    idx += 1
                # LATENCY 2026-12-01: a fixed piece that ends a sentence ("Ji, screen par Clutch Work ka page khul gaya
                # hai.", a step's lead-in) is said NOW. It used to sit in the buffer until the model's first token came
                # after it: 1.3-4.5 s of silence on page-opening turns. Model tokens are short, so they still wait.
                if len(token) >= 20 and buf.strip() and re.search(r"[.?!।]\s*$", buf):
                    piece = _script(humanize(buf.strip(), max_words=max_words, language=s.language, female=female))
                    buf = " "
                    clause_done = True
                    if piece:
                        spoken.append(piece)
                        emo = emotion_of(piece)
                        self._sse("sentence", {"voice": voice, "index": idx, "text": piece, "emotion": emo,
                                               "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, piece)})
                        prefetch_tts([piece], voice=voice, emotion=emo)
                        idx += 1

            tail = _script(humanize(buf, max_words=max_words, language=s.language, female=female))
            if tail:
                spoken.append(tail)
                emo = emotion_of(tail)
                self._sse("sentence", {"voice": voice, 
                    "index": idx, "text": tail, "emotion": emo,
                    "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, tail),
                })
                prefetch_tts([tail], voice=voice, emotion=emo)

            # 2026-12-02 calls eval: a turn that said nothing ("Bilkul.", "Offer.", "Nahi ji, scooty?", an echo) gets
            # the saved answer that matches it, else the offline script's answer, else the advisor call-back line
            # (Galaxy Toyota: a model reply that asks a clarifying question is not rescued; the sales offline script's
            # "city ya highway?" line was glued after it, 2026-12-03 calls eval)
            toy_clarify = bool(persona.get("toyota")) and " ".join(spoken).rstrip().endswith("?")
            if spoken and asks_something(user_text) and content_free(" ".join(spoken), user_text) and not s.sr_pending \
                    and not toy_clarify:
                rescue = ""
                for cand in (rescue_fast, ):
                    if cand is not None and (cand.kind == "exact" or cand.score >= 0.8):
                        rescue = cand.text(s.language).strip()
                if (not rescue or content_free(rescue, user_text)) and not persona.get("toyota"):
                    try:
                        rescue = s.brain.reply(user_text) or ""
                    except Exception:  # noqa: BLE001
                        rescue = ""
                if not rescue or content_free(rescue, user_text):
                    rescue = FILLER_RESCUE[1 if en else 0]
                rescue = _script(humanize(rescue, max_words=max_words, language=s.language, female=female))
                if rescue:
                    self._sse("meta", {"path": "filler_rescue"})
                    spoken.append(rescue)
                    emo = emotion_of(rescue)
                    self._sse("sentence", {"voice": voice, "index": idx, "text": rescue, "emotion": emo,
                                           "gesture": pick_gesture(persona["avatar"]["gestures"], emo, idx, rescue)})
                    prefetch_tts([rescue], voice=voice, emotion=emo)
                    idx += 1
            full = " ".join(spoken).strip()
            if u_model and not s.service_request:
                s.sr_pending = asked_confirmation(full)  # the model just read the request back and asked "bhej doon?"
            if not full:  # model produced nothing usable: answer from the persona rules
                full = _script(humanize(s.brain.reply(user_text), max_words=max_words, language=s.language, female=female))
            if not full:
                full = "Ek second, main check karti hoon." if female else "Ek second, main check karta hoon."
            # cache the LLM reply so the same question is instant next turn
            if u_model and not u_turn:
                try:
                    known_name = (sr_collect(s.transcript).get("name") or "",)
                except Exception:  # noqa: BLE001
                    known_name = ()
                if chat_cacheable(user_text, full, in_request=in_request, names=known_name) and not content_free(full, user_text):
                    _chat_cache_put(user_text, full)
                    cache_reply(user_text, full)
            # what she said: the thinking bridge (if any) and the answer; the model's history drops the bridge (messages)
            said = (bridge_said + " " + full).strip() if bridge_said else full
            # a Devanagari call stores the converted line; the Galaxy Toyota rules read the last line's Roman words
            # ("registration number", "service book kar doon?"), so the fixed answer's Roman original is kept beside it
            s.transcript.append({"role": "assistant", "text": said, "t": time.time(),
                                 **({"bridge": bridge_said} if bridge_said else {}),
                                 **({"roman": locals()["toy"].line} if (locals().get("toy") and deva_out
                                                                         and getattr(locals()["toy"], "line", "")) else {})})
            chunks = [{"text": c, "emotion": emotion_of(c),
                       "gesture": pick_gesture(persona["avatar"]["gestures"], emotion_of(c), i, c)}
                      for i, c in enumerate(delivery_chunks(said))]
            tm.mark("final")
            timing = {**tm.marks, "route": "llm" if (u_model or streamed) else "fixed", "tts": s.tts_provider}
            self._sse("final", {
                "text": said,
                "chunks": chunks,
                "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                "words": len(said.split()),
                "timing": timing,
            })
            log_turn_timing(s.id, tm, timing)
            if STORE:  # the record is current after every turn, so nothing is lost if the tab is closed
                threading.Thread(target=persist, args=(s,), daemon=True, name="memory-save").start()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as ex:  # noqa: BLE001
            try:
                self._sse("error", {"message": f"{type(ex).__name__}: {ex}"[:300]})
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._tm = _TTS_CTX.tm = None
            self.close_connection = True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8010)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--persona", default=None,
                    help="default persona id, e.g. auto-car-repair")
    a = ap.parse_args()

    persona = PERSONA
    if a.persona:
        pid = a.persona.strip().lower()
        match = PERSONAS.get(pid) or next(
            (p for k, p in PERSONAS.items() if pid in k or pid in (p.get("company") or "").lower().replace(" ", "-")),
            None,
        )
        if not match:
            print(f"unknown persona '{a.persona}'. available: {', '.join(PERSONAS)}", file=sys.stderr)
            return 2
        persona = match

    # One bot per port. ThreadingHTTPServer sets allow_reuse_address, and on Windows SO_REUSEADDR lets a second
    # process bind the same port, so two bots silently split the traffic (seen 2026-11-03: an old and a new
    # process both answering :4001). Probe first and refuse loudly; on Windows also drop the reuse flag.
    import socket
    probe_host = "127.0.0.1" if a.host in ("", "0.0.0.0") else a.host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((probe_host, a.port)) == 0:
            print(f"port {a.port} is already serving (another human_bot?): refusing to start a second one", file=sys.stderr)
            return 2
    if sys.platform == "win32":
        ThreadingHTTPServer.allow_reuse_address = False
    ThreadingHTTPServer.request_queue_size = 128  # default 5: a page load bursts ~15 requests via the tunnel, the rest got "refused"
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    srv.persona = persona
    # LATENCY 2026-12-04 (bench/latency): a fixed-answer turn is ~10-20 ms of Python, but with TTS / KB / keep-warm
    # threads busy it waited for the GIL in 5 ms slices (understood p50 130 ms on a loaded box). A shorter switch
    # interval hands the GIL to a waiting request thread sooner; throughput cost is negligible for this I/O-bound app.
    sys.setswitchinterval(float(os.getenv("HUMAN_BOT_GIL_SWITCH_S", "0.001")))
    mirror_env = os.getenv("HUMAN_BOT_SITE_MIRROR", "").lower()
    srv.mirror = mirror_env in ("1", "true", "yes") if mirror_env else (a.host in LOOPBACK and not BEHIND_PROXY)
    if "*" in ALLOWED_ORIGINS and a.host not in LOOPBACK:
        print("[warn] HUMAN_BOT_ALLOWED_ORIGINS is '*' on a non-loopback host: any site can call this API", file=sys.stderr, flush=True)
    print(f"human_bot on http://{a.host}:{a.port}  provider={provider_name()}  "
          f"persona={persona['display_name']} ({persona.get('company')})  mirror={'on' if srv.mirror else 'off'}", flush=True)
    if srv.mirror:   # check the dealer site's addresses once at start, so the first visitor never waits on a dead one
        _site = ((persona.get("knowledge") or {}).get("website") or persona.get("website") or "")
        _host = urlparse(_site).hostname or ""

        def _probe_site(host=_host):
            try:
                socket.create_connection((host, 443), timeout=3).close()
            except OSError:
                mirror_pin_host(host)
        if _host:
            threading.Thread(target=_probe_site, daemon=True, name="mirror-dns").start()
    threading.Thread(target=warm_tts, args=(PERSONAS,), daemon=True, name="tts-warm").start()
    threading.Thread(target=warm_bridge_clips, daemon=True, name="bridge-warm").start()   # thinking bridge, pitch-picked
    threading.Thread(target=keep_fallback_voice_warm, daemon=True, name="edge-keepwarm").start()
    # keep-alive connections to Groq (LLM + Whisper), Gemini and the speech API, re-opened before they go stale
    threading.Thread(target=_tts_client.keep_connections_warm, daemon=True, name="net-keepwarm").start()
    from llm.client import warm_local_stt  # noqa: PLC0415  (local Whisper: the mic keeps working when Groq rate-limits)
    threading.Thread(target=warm_local_stt, daemon=True, name="stt-warm").start()
    threading.Thread(target=wake_kb, daemon=True, name="kb-wake").start()
    threading.Thread(target=kb_keep_warm, args=(PERSONAS,), daemon=True, name="kb-keepwarm").start()
    threading.Thread(target=reap_sessions, daemon=True, name="session-reaper").start()
    if (persona.get("business_type") or "") == "service":   # the matcher's model + examples (~2-30 s, background)
        meaning.load(block=False)
    wid = (persona.get("knowledge") or {}).get("website_id")
    if FAST_ON and wid:   # customer-call answers for the no-LLM fast path (llm/fastpath.py), loaded in the background
        from llm.knowledge import KB_URL as _kb  # noqa: PLC0415
        fastpath.start(_kb, wid, os.getenv("KB_ADMIN_KEY", ""))
        threading.Thread(target=warm_fast, args=(persona,), daemon=True, name="fast-warm").start()
        if (persona.get("business_type") or "") == "service":   # the service booking machine's lines only
            threading.Thread(target=warm_flow, args=(persona,), daemon=True, name="flow-warm").start()

    def _term(*_):  # SIGTERM from systemd/Docker: leave serve_forever the same way Ctrl+C does
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, _term)
    except (ValueError, OSError):
        pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        print("human_bot stopped", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
