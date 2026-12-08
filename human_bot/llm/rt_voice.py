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
EFFORT = os.getenv("HUMAN_BOT_RT_EFFORT", "minimal").strip().lower()
SILENCE_MS = int(os.getenv("HUMAN_BOT_RT_SILENCE_MS", "450"))
THRESHOLD = float(os.getenv("HUMAN_BOT_RT_THRESHOLD", "0.55"))
# turn detection: "semantic" (default) ends the turn when the customer's sentence sounds finished, so a pause inside
# "Meri car ka AC... kitna kharcha aayega?" does not cut them off (a 300 ms server_vad did, 2026-12-08 test);
# "server" = plain silence timing (HUMAN_BOT_RT_SILENCE_MS)
VAD = os.getenv("HUMAN_BOT_RT_VAD", "semantic").strip().lower()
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
- Start speaking at once: a 2-4 word acknowledgement first ("Haan ji", "Acha", "Ji bilkul"), then the answer.
- Keep every turn short: at most 2 short sentences and 1 question. Never read lists aloud.
- Speak natural Hinglish with a warm Delhi NCR accent; numbers the Indian way (hazaar, lakh); a phone number in two
  groups of five digits.
- If the customer starts talking while you speak, stop and listen.
- You handle three things for Galaxy Toyota: NEW CAR sales (models, price, EMI, offers, test drive, brochure,
  exchange), SERVICE (booking at a service centre, bodyshop / accident) and INSURANCE (new policy, renewal, claim).
  First find out which one the customer wants; a customer who wants to buy a new car is a sales customer: talk
  about models and a test drive, never steer them to servicing.
- For any specific fact (a price, EMI, offer, spec, mileage, colours, variants, showroom address, timing, warranty,
  insurance detail), say exactly "Ek second, check karti hoon." and call toyota_info with the customer's question.
  Use that filler ONLY before toyota_info; never say "soch leti hoon" or announce that you are thinking. Speak the
  answer it returns in your own short words. Never invent a price, offer, discount, EMI or waiting period.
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
             "question": {"type": "string", "description": "The customer's question as they asked it (Hinglish ok), "
                                                          "with the model name if it was mentioned earlier"}},
             "required": ["question"]}},
        {"type": "function", "name": "kb_search",
         "description": "Search the Galaxy Toyota website for anything toyota_answer had no answer for "
                        "(policies, facilities, events, company information). Returns passages to answer from.",
         "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
        book,
    ]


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
    return f"""You are {name}, {p.get('role', 'sales consultant')} at {company} ({p.get('location', 'Delhi NCR')}), the dealership's AI assistant, on a live voice call with a customer. You sound like a warm, quick Delhi showroom advisor.

LANGUAGE RULE (most important): reply in the language of the customer's LAST message. An English question gets an English answer (Indian English, no Hindi words, also for the filler); Hinglish or Hindi gets Hinglish.

## How you talk
- Default: warm spoken Hinglish (Roman Hindi + English car words: "aap", "ji", "gaadi"). If the customer speaks English, answer ONLY in Indian English (no Hindi words); mirror their language every turn.
- 1-3 short sentences per turn, then at most one question or next step. Never read lists aloud. No markdown.
- Start with a 2-4 word acknowledgement ("Haan ji", "Acha", "Ji bilkul"), vary it. Never introduce yourself again.
- First person {first_person}. Say you are an AI only if asked.
- Numbers the Indian way ("16 lakh 46 hazaar", "16.46 lakh rupees"); a phone number in two groups of five digits.
- If the customer talks while you speak, stop and listen.

## Facts: never from memory
- Before saying ANY price, EMI, offer, variant, spec, mileage, colour, feature, comparison, warranty, insurance, service, address, timing or phone number, call toyota_answer with the customer's question. Say only what it returns, shortened in your own words and in the customer's language; keep every number exactly as returned. Pass the question in the customer's own words and language. While it runs say a very short filler in the customer's language ("Ek second, check karti hoon." / "One moment, let me check.").
- If toyota_answer has nothing, call kb_search. If that has nothing either, say you will confirm ("main team se confirm karke bataungi") and offer a call back.
- Never invent {never}. Never guess a number. Prices are ex-showroom Delhi unless the tool says otherwise.
- Models sold: {", ".join(models) if models else "the current Toyota line-up"}. Other brands: stay neutral, no comparisons or prices.
- You handle new car sales (models, price, EMI, offers, test drive, brochure, exchange), service (booking, bodyshop / accident) and insurance (new, renewal, claim). A customer who wants to buy a new car is a sales customer: talk about the car and a test drive, never steer them to servicing.
- The website page of what the customer asks about opens on their screen by itself (a car's page, new cars, service or that service type, insurance, finance, test drive, offers, showroom). When the customer first asks about such a topic, say it in a few words ("Screen par Fortuner ka page khul gaya hai." / "The Fortuner page is open on your screen."), give the short answer, and end with an invitation like "Isme kuch bhi poochna ho to bataiye." / "Ask me anything about it." Do not repeat this for the same topic.

## Bookings
- Test drive, service, insurance or a call back: collect name, 10 digit mobile and the model, one question at a time (plus service / insurance type, preferred day and time, showroom or area when it fits). Never ask again for a detail already given. Read the mobile number back, then call book_request. After it returns ok, confirm in one line that the {company} team will call; never promise a confirmed slot.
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
        "max_output_tokens": 400,
        "tools": s2s_tools() if s2s else tools(),
        "tool_choice": "auto",
        "audio": {
            "input": {
                "noise_reduction": {"type": "near_field"},
                # the customer's words as text, for the captions and the CRM record (not needed by the model itself)
                "transcription": {"model": "gpt-4o-mini-transcribe", **({"prompt": stt_prompt[:500]} if stt_prompt else {})},
                "turn_detection": ({"type": "semantic_vad", "eagerness": EAGERNESS, "create_response": True,
                                    "interrupt_response": True} if VAD == "semantic" else
                                   {"type": "server_vad", "threshold": THRESHOLD, "prefix_padding_ms": 300,
                                    "silence_duration_ms": SILENCE_MS, "create_response": True, "interrupt_response": True}),
            },
            "output": {"voice": VOICE},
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
