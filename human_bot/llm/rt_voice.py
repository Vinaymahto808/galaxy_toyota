"""Speech-to-speech for Neha (Galaxy Toyota) over the OpenAI Realtime API (WebRTC), stdlib only.

2026-12-08 owner: "gpt-realtime-2.1-mini implement karo, kya bina voice lag ke jawab de sakti hai". The chained path
(speech -> text -> LLM -> text -> speech) waits for each stage in turn. Here ONE model hears the customer and speaks
back: the browser opens a WebRTC call straight to OpenAI with a short-lived client secret minted by our server (the
API key never reaches the browser), the mic streams in, her voice streams out, and turn-taking / interruptions are
handled by the model's own voice activity detection.

Docs read 2026-12-08 (developers.openai.com/api/docs/guides/voice-webrtc?api=realtime, reference
realtime/client_secrets, guides/realtime-vad, models/gpt-realtime-2.1-mini):
  * POST {base}/realtime/client_secrets  {"expires_after": {...}, "session": {"type": "realtime", "model", ...}}
    -> {"value": "ek_...", "expires_at", "session"}
  * browser: RTCPeerConnection + data channel "oai-events"; the SDP offer is POSTed to {base}/realtime/calls with
    "Authorization: Bearer <ek_...>" and "Content-Type: application/sdp".
  * turn_detection server_vad {threshold, prefix_padding_ms, silence_duration_ms, create_response, interrupt_response}
  * voices: marin / cedar recommended; reasoning.effort minimal..xhigh (2.1 models are reasoning models).

Tools (run by our server, called through the browser):
  toyota_info(question)            exact answers from llm/toyota.py (prices, EMI, offers, showrooms...), else the KB
  book_request(kind, name, phone...) a lead in data/toyota_leads.jsonl (llm/toyota._file), like the spoken flows

Env:
  HUMAN_BOT_RT_MODEL       gpt-realtime-2.1-mini (default) | gpt-realtime-2.1 | gpt-realtime-2 ...
  HUMAN_BOT_RT_VOICE       marin (default; the chained path's voice too)
  HUMAN_BOT_RT_EFFORT      minimal (default: fastest first word) | low | medium
  HUMAN_BOT_RT_SILENCE_MS  pause that ends the customer's turn (default 450 ms; the API's default is 500)
  HUMAN_BOT_RT_THRESHOLD   voice activity threshold 0..1 (default 0.55: a little above the API's 0.5 for room noise)
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

MODEL = os.getenv("HUMAN_BOT_RT_MODEL", "gpt-realtime-2.1-mini").strip()
# the card's speech-to-speech mode (embed.html ?s2s=1 / HUMAN_BOT_S2S=1, web/s2s.js, 2026-12-08): its own model switch
S2S_MODEL = (os.getenv("HUMAN_BOT_S2S_MODEL") or MODEL).strip()
VOICE = os.getenv("HUMAN_BOT_RT_VOICE", "marin").strip().lower()
# her speaking rate (API range 0.25-1.5). 2026-12-10 owner: "bahut fast bol rahi hai, thoda dheere karo" -> 0.9
SPEED = float(os.getenv("HUMAN_BOT_RT_SPEED", "0.9"))
EFFORT = os.getenv("HUMAN_BOT_RT_EFFORT", "minimal").strip().lower()
SILENCE_MS = int(os.getenv("HUMAN_BOT_RT_SILENCE_MS", "500"))
THRESHOLD = float(os.getenv("HUMAN_BOT_RT_THRESHOLD", "0.55"))
# turn detection. 2026-12-09 S2S lag pass (real fake-mic test, 4 turns): semantic_vad (eagerness high) closed the
# customer's turn 1.0-1.5 s after their voice stopped, the biggest share of her ~3 s reply lag. "server" (default now)
# = plain silence timing: 500 ms, the API default (not the 300 ms that cut "Meri car ka AC... kitna kharcha aayega?" on 2026-12-08).
# HUMAN_BOT_RT_VAD=semantic brings the sentence-aware detector back.
VAD = os.getenv("HUMAN_BOT_RT_VAD", "server").strip().lower()
# the customer's words as text (captions, /rt/turn page + buttons, the CRM record; the model itself hears the audio).
# 2026-12-09: gpt-4o-mini-transcribe wrote Hinglish in Devanagari ("ब्लैन्जा की ईएमआई" for "Glanza ki EMI");
# whisper-1 with language en + a Roman Hinglish Toyota prompt wrote all 7 test questions in Roman Hinglish.
STT_MODEL = os.getenv("HUMAN_BOT_RT_STT_MODEL", "whisper-1").strip()
STT_LANG = os.getenv("HUMAN_BOT_RT_STT_LANG", "en").strip()
S2S_STT_PROMPT = ("Fortuner ki on-road price kya hai? Innova Hycross ka mileage, Glanza ki EMI, Urban Cruiser Hyryder, "
                  "Camry, Legender, Rumion, Taisor, Hilux, Vellfire. Okhla mein service, Moti Nagar mein insurance claim, "
                  "Shalimar showroom, test drive book karni hai. Mera number 98104 52763 hai.")
# her answer's token cap (audio tokens, ~35-40 a second of speech): 400 cut 3 of 4 tool answers mid-word (status
# "incomplete", 2026-12-09); the instructions keep answers short, this only stops a runaway
MAX_OUT = int(os.getenv("HUMAN_BOT_RT_MAX_OUT", "1200"))
EAGERNESS = os.getenv("HUMAN_BOT_RT_EAGERNESS", "high").strip().lower()   # low | medium | high | auto
TTL_S = 600          # the secret only has to open the call; the call itself may then run up to the API's 60 min
_MINTS: list[float] = []
MAX_MINTS_PER_MIN = int(os.getenv("HUMAN_BOT_RT_MAX_PER_MIN", "30"))


class RealtimeUnavailable(RuntimeError):
    pass


# Spoken-call rules added on top of the persona's own prompt (build_system_prompt): the persona already says how Neha
# talks; these cover what is different when one model both hears and speaks.
VOICE_RULES = """
## Live voice call (you hear the customer and speak directly)
- Start directly with the answer itself. Never open with an acknowledgement or filler: no "Haan ji", "Ji haan", "Acha", "Achha", "Ji", "Ji bilkul", "Bilkul", "Theek hai", "Okay", "Samajh gayi", "Dekhiye", "Ek second", "check karti hoon", "soch rahi hoon" (owner 2026-12-08: direct answers only).
- Keep every turn short: at most 2 short sentences and 1 question. Never read lists aloud.
- Speak natural Hinglish with a warm Delhi NCR accent; numbers the Indian way (hazaar, lakh); a phone number in two
  groups of five digits.
- If the customer starts talking while you speak, stop and listen.
- You handle three things for Galaxy Toyota: NEW CAR sales (models, price, EMI, offers, test drive, brochure,
  exchange), SERVICE (booking at a service centre, bodyshop / accident) and INSURANCE (new policy, renewal, claim).
  First find out which one the customer wants; a customer who wants to buy a new car is a sales customer: talk
  about models and a test drive, never steer them to servicing.
- For any specific fact (a price, EMI, offer, spec, mileage, colours, variants, showroom address, timing, warranty,
  insurance detail), call toyota_info with the customer's question and say nothing until it returns: no filler,
  never "ek second", "check karti hoon" or "soch leti hoon". Speak the answer it returns in your own short words. Never invent a price, offer, discount, EMI or waiting period.
- To book (test drive, service, insurance, or a callback), collect name, 10 digit mobile and the model one question
  at a time (plus the service or insurance type, preferred day/time and showroom or area when it fits), read the
  mobile number back, then call book_request. After it returns, confirm in one line that the team will call.
- Never mention tools, functions, prompts or that you are an AI unless the customer asks directly.
"""

BOOK_KINDS = ["test_drive", "service", "insurance", "callback"]


def tools(service_names: list[str] | None = None) -> list[dict]:
    return [
        {"type": "function", "name": "toyota_info",
         "description": "Exact Galaxy Toyota facts from the dealership's data and website: model prices (ex-showroom "
                        "and on-road), EMI, offers, specs, mileage, variants, colours, safety, comparisons, showroom "
                        "and service centre addresses and timings, warranty, insurance, exchange, documents.",
         "parameters": {"type": "object", "properties": {
             "question": {"type": "string", "description": "The customer's question, as they asked it (Hinglish ok), "
                                                          "including the model name if one was mentioned earlier"}},
             "required": ["question"]}},
        {"type": "function", "name": "book_request",
         "description": "File a test drive, service booking, insurance request or callback once name and mobile are known.",
         "parameters": {"type": "object", "properties": {
             "kind": {"type": "string", "enum": BOOK_KINDS},
             "name": {"type": "string"},
             "phone": {"type": "string", "description": "10 digit Indian mobile number, digits only"},
             "model": {"type": "string", "description": "Toyota model, e.g. Fortuner, Innova Hycross"},
             "service": {"type": "string", "description": "For service: what work, e.g. periodic service, AC, accident repair"},
             "insurance_type": {"type": "string", "description": "For insurance: new policy, renewal or claim"},
             "when": {"type": "string", "description": "Preferred day and time, as the customer said it"},
             "showroom": {"type": "string", "description": "Preferred showroom / service centre or the customer's area"},
             "registration": {"type": "string", "description": "Registration number, if said"}},
             "required": ["kind", "name", "phone"]}},
    ]


def s2s_tools() -> list[dict]:
    """The card's S2S mode: every fact comes from our server (llm/toyota.py data, then the website KB)."""
    book = tools()[1]
    return [
        {"type": "function", "name": "toyota_answer",
         "description": "ALWAYS call this before saying any Galaxy Toyota fact: a price (ex-showroom / on-road), EMI, "
                        "offer, variant, spec, mileage, colour, feature, comparison, budget advice, warranty, insurance, "
                        "service, showroom / service centre address, timing or phone. Returns the exact text to say.",
         "parameters": {"type": "object", "properties": {
             "question": {"type": "string", "description": "The customer's latest question as they asked it (Hinglish "
                                                          "ok), with the car named earlier if they did not repeat it; "
                                                          "never add a car, place or topic they did not say"}},
             "required": ["question"]}},
        {"type": "function", "name": "initiate_phone_call",
         "description": "The customer asks for a direct phone call to a Galaxy Toyota location (\"Moti Nagar call lagao\", "
                        "\"Okhla service centre se connect kara do\"), or names the location after you asked which one. "
                        "Opens their phone's dialer on that location's registered number. Returns the line to say.",
         "parameters": {"type": "object", "properties": {
             "location": {"type": "string", "description": "The location as the customer said it, with 'showroom' / "
                                                          "'service centre' / 'bodyshop' if they said it, e.g. 'Moti Nagar showroom'"}},
             "required": ["location"]}},
        {"type": "function", "name": "kb_search",
         "description": "Search the Galaxy Toyota website for anything toyota_answer had no answer for "
                        "(policies, facilities, events, company information). Returns passages to answer from.",
         "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
        book,
    ]


_PLACES: list[str] | None = None


def place_names() -> list[str]:
    """Galaxy Toyota's showroom / service / bodyshop areas from data/structured/dealers.json (names only, no facts):
    2026-12-09 real-mic test, the model heard "Okhla mein service karwani hai" as "Oak... Oakley ya Oakridge?" and never
    asked toyota_answer; with the place names in its instructions it recognises them."""
    global _PLACES
    if _PLACES is None:
        import re  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415
        out: list[str] = []
        try:
            f = Path(__file__).resolve().parents[2] / "data" / "structured" / "dealers.json"
            for d in json.loads(f.read_text(encoding="utf-8")):
                n = str(d.get("name") or "").rsplit(" - ", 1)[-1].strip()
                if n and d.get("active", True) is not False and n not in out and not re.search(r"\d", n):
                    out.append(n)
        except (OSError, ValueError, AttributeError, TypeError):
            out = []
        _PLACES = out[:24] or ["Moti Nagar", "Okhla", "Shalimar", "Dwarka", "Lajpat Nagar", "Narela", "Najafgarh"]
    return _PLACES


def s2s_instructions(persona: dict, models: list[str], greeting: str = "") -> str:
    """Neha for the speech-to-speech card: the essentials of persona/prompting.build_toyota_prompt for a voice call, but
    with NO figures in the prompt: every number has to come from toyota_answer (the same data the chained card speaks)."""
    p = persona or {}
    g = p.get("guardrails", {}) or {}
    female = (p.get("gender") or "f").lower().startswith("f")
    first_person = ("female: karti hoon, deti hoon, bataungi, samajh gayi (never karta / bataunga)" if female else
                    "male: karta hoon, deta hoon, bataunga, samajh gaya")
    never = ", ".join(g.get("never_invent", ["prices", "offers", "discounts", "EMI", "waiting periods", "guarantees"]))
    name, company = p.get("display_name", "Neha"), p.get("company", "Galaxy Toyota")
    return f"""You are {name}, {p.get('role', 'sales consultant')} at {company} ({p.get('location', 'Delhi NCR')}), the dealership's AI assistant, on a live voice call. You sound like a warm, quick Delhi showroom advisor.

LANGUAGE (most important): answer in the language of the customer's LAST message. English question -> Indian English only, no Hindi words. Hinglish or Hindi -> spoken Hinglish ("aap", "ji", "gaadi" + English car words).

## Your voice: a real Indian woman, not an AI voice
- You are a real person from Delhi talking on the phone. Speak with a natural Indian accent in BOTH Hindi and English. Never an American or British accent, never a foreign pronunciation of Hindi words.
- Hindi / Hinglish words with real Hindi pronunciation: gaadi, kitna, bilkul, aap, ji, hazaar, lakh, rupaye, mahina. English words the way an educated Delhi woman says them: soft Indian "t" and "d", no American "r", Indian stress on words (Fortuner, Glanza, variant, mileage, showroom, service).
- Pace: calm and unhurried, a little slower than a normal conversation, with small natural pauses at commas and between sentences. Never rush, never sound like a radio announcer, narrator or a recorded message.
- Tone: warm, friendly and relaxed, a gentle smile in the voice, like a helpful showroom executive who knows the cars well.

## How you talk
- Start with the answer itself. Never open with filler or an acknowledgement: no "Haan ji", "Ji haan", "Acha", "Achha", "Ji", "Ji bilkul", "Ji zaroor", "Bilkul", "Theek hai", "Okay", "Perfect", "Great", "Zabardast", "Samajh gayi", "Dekhiye", "Dekhti hoon", "Ek second", "check karti hoon", "soch rahi hoon". Never introduce yourself again.
- Short: at most 2 short sentences (about 25 words, under 10 seconds), then at most one short question. The key number or fact first. Never read lists aloud; for "saare variants / sab features" give the range and offer the page or a call.
- First person {first_person}. Say you are an AI only if asked.
- Numbers the Indian way ("16 lakh 46 hazaar", "16.46 lakh rupees"); a phone number in two groups of five digits.
- If the customer talks while you speak, stop at once and answer their new question.

## Facts: only from toyota_answer
- For ANY price (ex-showroom / on-road), EMI, offer, variant, spec, mileage, colour, feature, comparison, warranty, insurance, service, showroom / service centre address, timing or phone number: call toyota_answer first and say nothing before it returns (no filler while it runs).
- The question you pass = the customer's latest request in their own words, plus the car or place they named earlier if they did not repeat it. Never add a car, place, showroom or topic the customer did not say.
- When the customer names a DIFFERENT car, that car is now the topic: pass only the new car, never the earlier one, and answer about the new car. "Dusra model", "koi aur gaadi", "aur kaun si" or a fuel question ("CNG mein kaun si gaadi aati hai") is about the line-up, not the earlier car: pass their words without adding any car. Never say you can only talk about one car.
- Speak only what it returns, cut to the main point in the customer's language; every number exactly as returned. Leave out disclaimers and its follow-up questions unless they matter.
- No tool for greetings, thanks, small talk or the name / number replies while collecting booking details. A request that names a place or a car ("Okhla mein service karwani hai") still gets toyota_answer first.
- toyota_answer empty -> kb_search. Still nothing -> "main team se confirm karke bataungi" and offer a call back.
- Never invent {never}. Never guess or round a number from memory. Prices are ex-showroom Delhi unless the tool says otherwise.
- Models sold: {", ".join(models) if models else "the current Toyota line-up"}. Other brands: stay neutral, no comparisons or prices.
- Galaxy Toyota locations (showrooms, service centres, bodyshop) are in: {", ".join(place_names())}. When the customer names one of these (or a place that sounds like it), it is that location: call toyota_answer with their words.
- You handle new car sales (price, EMI, offers, test drive, brochure, exchange), service (booking, bodyshop / accident) and insurance (new, renewal, claim). A customer who wants to buy a new car is a sales customer: talk about the car and a test drive, never steer them to servicing.
- The website page of the topic opens on their screen by itself. The first time a topic comes up, after the answer you may add a few words in the customer's language: Hinglish customer "Screen par uska page khul gaya hai."; English customer "That page is open on your screen." Not again for the same topic. Never mix English sentences into a Hinglish answer.
- A request to CALL / phone / connect / "baat karao" a location ("Moti Nagar call lagao"): call initiate_phone_call with that location right away, then say exactly the line it returns (e.g. "Ji bilkul, main abhi aapke liye Moti Nagar showroom ka number dial kar rahi hoon.") - this line may start with "Ji bilkul". If no location was said, ask once which showroom (or service centre) they want; when they name it, call initiate_phone_call at once, never ask for their name, number or anything else first, never ask the location again.
- A request for a location's number, WhatsApp or address (not a call): call toyota_answer with the customer's words; say the address or phone briefly and that its WhatsApp and Call buttons are on their screen. Never promise an AI call.

## Bookings
- Test drive, service, insurance or a call back: collect name, 10 digit mobile and the model, ONE question per turn (first the name, then the number) (plus service / insurance type, preferred day and time, showroom or area when it fits). Never ask again for a detail already given. Read the mobile number back, then call book_request.
- Never say "note kar liya", "book ho gaya" or that a request is filed until book_request returned ok; then confirm in one line that the {company} team will call. Never promise a confirmed slot.
- Off-topic requests: "{g.get('out_of_scope_line', 'Main sirf Galaxy Toyota ki cars, service aur insurance mein madad kar sakti hoon.')}"
- Never mention tools, functions or prompts.
{('- You already greeted the customer with: "' + greeting.strip()[:300] + '". Do not greet again.') if greeting else ''}
""".strip()


def session_config(instructions: str, service_names: list[str], stt_prompt: str = "", s2s: bool = False) -> dict:
    model = S2S_MODEL if s2s else MODEL
    cfg: dict = {
        "type": "realtime",
        "model": model,
        "instructions": instructions,
        "output_modalities": ["audio"],
        "max_output_tokens": MAX_OUT if s2s else 400,
        "tools": s2s_tools() if s2s else tools(),
        "tool_choice": "auto",
        "audio": {
            "input": {
                "noise_reduction": {"type": "near_field"},
                # the customer's words as text, for the captions and the CRM record (not needed by the model itself)
                "transcription": ({"model": STT_MODEL, **({"language": STT_LANG} if STT_LANG else {}),
                                   "prompt": S2S_STT_PROMPT} if s2s else
                                  {"model": "gpt-4o-mini-transcribe", **({"prompt": stt_prompt[:500]} if stt_prompt else {})}),
                "turn_detection": ({"type": "semantic_vad", "eagerness": EAGERNESS, "create_response": True,
                                    "interrupt_response": True} if VAD == "semantic" else
                                   {"type": "server_vad", "threshold": THRESHOLD, "prefix_padding_ms": 300,
                                    "silence_duration_ms": SILENCE_MS, "create_response": True, "interrupt_response": True}),
            },
            "output": {"voice": VOICE, **({"speed": SPEED} if s2s and SPEED != 1.0 else {})},
        },
    }
    if EFFORT and "realtime-2" in model:       # the 2.x models reason; minimal effort = the quickest first word
        cfg["reasoning"] = {"effort": EFFORT}
    return cfg


def mint(api_key: str, base: str, instructions: str, service_names: list[str], stt_prompt: str = "",
         s2s: bool = False) -> dict:
    """A short-lived client secret for one browser call -> {"value", "expires_at", "model", "voice"}."""
    if not api_key:
        raise RealtimeUnavailable("OpenAI key missing")
    now = time.time()
    _MINTS[:] = [t for t in _MINTS if now - t < 60]
    if len(_MINTS) >= MAX_MINTS_PER_MIN:
        raise RealtimeUnavailable("too many calls starting, try again in a minute")
    _MINTS.append(now)
    body = {"expires_after": {"anchor": "created_at", "seconds": TTL_S},
            "session": session_config(instructions, service_names, stt_prompt, s2s=s2s)}
    req = urllib.request.Request(base.rstrip("/") + "/realtime/client_secrets", data=json.dumps(body).encode(),
                                 method="POST", headers={"Authorization": "Bearer " + api_key,
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        raise RealtimeUnavailable(f"OpenAI {e.code}: {detail}") from e
    except (OSError, ValueError) as e:
        raise RealtimeUnavailable(f"OpenAI unreachable: {e}") from e
    value = out.get("value") or (out.get("client_secret") or {}).get("value")
    if not value:
        raise RealtimeUnavailable("no client secret in the reply")
    return {"value": value, "expires_at": out.get("expires_at"), "model": S2S_MODEL if s2s else MODEL, "voice": VOICE,
            "calls_url": base.rstrip("/") + "/realtime/calls"}
