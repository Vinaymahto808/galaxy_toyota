"""LLM transport. Zero third-party deps (urllib only).

Provider order:
  1. OPENAI_API_KEY / OPENAI_BASE_URL  (any OpenAI-compatible: OpenAI, Groq, Together, vLLM, Ollama)
  2. GROQ_API_KEY
  2b. CEREBRAS_API_KEY  (OpenAI-compatible, https://api.cerebras.ai/v1; models HUMAN_BOT_CEREBRAS_MODELS)
  3. GEMINI_API_KEY
  (actual order: HUMAN_BOT_LLM_ORDER, e.g. "openai-compatible,groq,cerebras,gemini")
  4. OfflineBrain  -- deterministic sales state machine, so the demo always runs

Keys are read from the environment first, then from ../../voice_clone/.env.
"""

from __future__ import annotations

import json
import os
import uuid
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import contextlib
from pathlib import Path
from typing import Callable, Iterator

try:
    from llm import netpool
except ImportError:  # imported as a top-level module (tools run from human_bot/llm)
    import netpool  # type: ignore[no-redef]


def _load_env() -> None:
    # voice_clone/.env (API keys) first, then the project's root .env (e.g. BITRIX24_WEBHOOK_URL, 2026-11-14:
    # the webhook was put there and never reached the bot). Both git-ignored; a variable already set wins.
    root = Path(__file__).resolve().parents[2]
    for env in (root / "voice_clone" / ".env", root / ".env"):
        if not env.exists():
            continue
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

OPENAI_BASE = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")


def _root_env_key(name: str) -> str:
    """`name` from the project's root .env only (never printed)."""
    try:
        for line in (Path(__file__).resolve().parents[2] / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
            k, sep, v = line.partition("=")
            if sep and not line.strip().startswith("#") and k.strip().lower() == name.lower():
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


# LATENCY 2026-12-01 (e2e bench): voice_clone/.env is read first and still holds the expired OpenAI key (401 on every
# turn, then held off for 6 h), while the owner's working key is in the root .env (the TTS already prefers it, see
# OPENAI_TTS_KEY). The chat model gets the same order, so OpenAI is a live fallback when Groq's quota is gone.
# (Windows environment names ignore case: OPENAI_API_KEY there IS the openai_api_key _load_env copied from voice_clone)
OPENAI_KEY = ((_root_env_key("openai_api_key") if OPENAI_BASE.startswith("https://api.openai.com") else "")
              or os.getenv("OPENAI_API_KEY") or os.getenv("openai_api_key"))
OPENAI_MODEL = os.getenv("HUMAN_BOT_MODEL", "gpt-4o-mini")
GROQ_KEY = os.getenv("groq_api_key") or os.getenv("GROQ_API_KEY")
# 2026-11-05: "qwen/qwen3-4b-instant" (set in 4954cf7) does not exist on Groq: every call returned 404, Groq was
# disabled, and with OpenAI 429 + Gemini timing out each turn fell to the offline script ("Maaf kijiye...").
# The key's /models list has qwen/qwen3.8-27b, openai/gpt-oss-20b, openai/gpt-oss-120b, allam-2-7b.
GROQ_MODEL = os.getenv("HUMAN_BOT_GROQ_MODEL", "qwen/qwen3.8-27b")
# LATENCY 2026-12-01 (e2e bench): Groq's free quota is per MODEL. When qwen's daily tokens were gone (429 "try again in
# 21m") every model turn fell to Gemini (429 / 503, first token 1.2-4.3 s) or the offline script. The next Groq model
# has its own quota and streams its first token in ~1.2-1.4 s from this box; it is tried before Groq counts as down.
GROQ_MODELS = [GROQ_MODEL] + [m.strip() for m in os.getenv("HUMAN_BOT_GROQ_FALLBACK_MODELS", "openai/gpt-oss-20b").split(",")
                              if m.strip() and m.strip() != GROQ_MODEL]
_GROQ_SKIP: dict[str, float] = {}
# 2026-12-05 owner: "Groq aur Cerebras first backup (after OpenAI)". Cerebras is OpenAI-compatible and streams
# gpt-oss-120b very fast; same per-model skip list as Groq (a model on 404/429 is skipped, the next one answers in
# the same turn). No key = the provider is simply not offered (stream_reply `available`).
CEREBRAS_KEY = os.getenv("cerebras_api_key") or os.getenv("CEREBRAS_API_KEY")
CEREBRAS_BASE = os.getenv("HUMAN_BOT_CEREBRAS_BASE", "https://api.cerebras.ai/v1").rstrip("/")
CEREBRAS_MODELS = [m.strip() for m in os.getenv("HUMAN_BOT_CEREBRAS_MODELS", "gpt-oss-120b,llama-3.3-70b").split(",")
                   if m.strip()] or ["gpt-oss-120b"]
CEREBRAS_MODEL = CEREBRAS_MODELS[0]
_CEREBRAS_SKIP: dict[str, float] = {}
GEMINI_KEY =os.getenv("gemini_api_key") or os.getenv("GEMINI_API_KEY")
# 2026-11-13: gemini-3.8-flash answered 503 (overloaded) after ~4.5 s, past the 4 s LLM timeout, so the last
# provider before the offline script never answered. 2.5-flash and 3.1-flash-lite gave a full Hinglish reply to
# the real /chat prompt in ~1.2 s. A comma list: the next model is tried when one is overloaded or missing.
GEMINI_MODELS = [m.strip() for m in os.getenv("HUMAN_BOT_GEMINI_MODEL", "gemini-2.5-flash,gemini-3.1-flash-lite").split(",")
                 if m.strip()]
GEMINI_MODEL = GEMINI_MODELS[0]

# Groq sits behind Cloudflare: the default python-urllib UA gets error 1010 instantly
UA = "human-bot/1.0 (python-urllib)"


class LLMError(RuntimeError):
    pass


# Circuit breaker. Voice turns cannot afford long dead windows: a failed provider is
# skipped briefly so the next customer turn falls back fast, then the provider is
# retried. Config failures (401/403/404) held 5 min; 429 quota 30 s; transient
# network blips 5 s (first two failures) then 30 s only if it keeps failing.
_DEAD: dict[str, tuple[float, str, float]] = {}
_FAILS: dict[str, int] = {}  # consecutive failures per provider


def _is_dead(name: str) -> bool:
    rec = _DEAD.get(name)
    return bool(rec) and (time.time() - rec[0]) < rec[2]


def _mark_dead(name: str, why: str) -> None:
    n = _FAILS[name] = _FAILS.get(name, 0) + 1
    if "429" in why:
        # the provider says when its per-minute token window has room again (Groq: often 2-10 s); 30 s was a long
        # wait on Gemini (1.2-4 s TTFT) or the offline script for every turn in between
        ttl = _retry_after(why, 30.0)
    elif any(c in why for c in ("401", "403", "404")):
        # a bad key does not fix itself: after the second 401/403/404 leave it alone for 6 h (it was re-tried every
        # 5 min, each time costing a customer's turn a failed round trip; 2026-11-24 latency trace)
        ttl = 300.0 if n < 2 else 6 * 3600.0
    else:
        # transient blip: back off fast, but not so fast that a dead endpoint
        # hammers every turn; 5 s after first two failures, 30 s after that.
        ttl = 5.0 if n < 3 else 30.0
    if name not in _DEAD:
        print(f"[llm] '{name}' disabled for {int(ttl)} s: {why}", file=sys.stderr, flush=True)
    _DEAD[name] = (time.time(), why, ttl)


def _mark_alive(name: str) -> None:
    _FAILS.pop(name, None)
    _DEAD.pop(name, None)


# Socket timeout per LLM request. Voice turns need a first token in under ~2 s:
# Groq streams in ~0.2 s; anything slower than 3 s means the provider is stalled
# and we fall back immediately instead of making the customer wait.
LLM_TIMEOUT_S = float(os.getenv("HUMAN_BOT_LLM_TIMEOUT_S", "2"))
# total time to a first token across every provider before the offline answer takes over (see stream_reply)
LLM_BUDGET_S = float(os.getenv("HUMAN_BOT_LLM_BUDGET_S", "2.2"))
# 2026-11-28 QA: with Groq on 429 (free quota) and the OpenAI key 401, Gemini was the only live provider and its first
# token often came at ~2.2-3 s, just past the shared budget, so easy questions ("scanning karte ho?", "kya ye dangerous
# hai?") got the offline "samajh nahi paayi". The LAST live provider is the only thing between the customer and that
# script: it gets this longer total budget (the backchannel already covers the wait).
LLM_LAST_BUDGET_S = float(os.getenv("HUMAN_BOT_LLM_LAST_BUDGET_S", "4.5"))
# the socket timeout must not undercut that wall-clock budget: a 2 s read timeout on Gemini's slow first chunk raised,
# marked Gemini dead for 5 s and sent the NEXT turn to the offline script as well. _Prefetch enforces the deadline.
LLM_SOCKET_TIMEOUT_S = max(LLM_TIMEOUT_S, LLM_LAST_BUDGET_S)
# 2026-11-28 follow-up: the whole turn (knowledge lookup ~1.4 s + first LLM token) must fit in this, not the lookup
# PLUS the LLM's own 4.5 s (worst case ~6 s). server/app.py `_chat` passes `deadline = turn start + this` to
# stream_reply; a provider that cannot start before it gives way to the offline answer.
LLM_TURN_BUDGET_S = float(os.getenv("HUMAN_BOT_LLM_TURN_BUDGET_S", "4.5"))
# less than this left before the deadline: no provider is tried at all (a request cannot answer that fast)
LLM_MIN_LEFT_S = 0.15
# after the first token: a gap this long between chunks ends the reply where it is. It was max(3 * timeout, 6) = 6 s,
# so a stream that stalled after its last sentence held the turn open for a flat ~6 s (2026-11-28 QA: many replies
# finished at 5.9-6.0 s). Gemini/Groq send chunks every few hundred ms while they are still writing.
LLM_STALL_S = float(os.getenv("HUMAN_BOT_LLM_STALL_S", "2.5"))
# hard cap on one streamed reply after its first token (a 160-token voice reply streams in ~1-3 s)
LLM_REPLY_MAX_S = float(os.getenv("HUMAN_BOT_LLM_REPLY_MAX_S", "10"))

# --------------------------------------------------------------------------- response cache
# Exact-match cache for short, high-frequency customer questions. Avoids a network
# round-trip entirely for greetings, price questions and status checks; the first
# time a phrase is heard it hits the LLM, every time after it is served from RAM.
_RESPONSE_CACHE: dict[str, tuple[float, str]] = {}
_RESPONSE_CACHE_TTL = 3600.0  # 1 hour


def _cache_get(text: str) -> str | None:
    rec = _RESPONSE_CACHE.get(text.strip().lower())
    if not rec:
        return None
    ts, reply = rec
    if time.time() - ts > _RESPONSE_CACHE_TTL:
        _RESPONSE_CACHE.pop(text.strip().lower(), None)
        return None
    return reply


def _cache_put(text: str, reply: str) -> None:
    key = text.strip().lower()
    if len(key) > 200:  # only cache short questions
        return
    _RESPONSE_CACHE[key] = (time.time(), reply)


def cache_reply(text: str, reply: str) -> None:
    """Cache an LLM reply so the same customer question is answered from RAM next time."""
    _cache_put(text, reply)


def _post(url: str, payload: dict, key: str, timeout: float = LLM_SOCKET_TIMEOUT_S):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": UA},
    )
    return urllib.request.urlopen(req, timeout=timeout)


GROQ_REASONING = os.getenv("HUMAN_BOT_GROQ_REASONING", "none").strip()   # "" = provider default


def stream_openai(messages: list[dict], base: str, key: str, model: str) -> Iterator[str]:
    payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.5, "max_tokens": 160}
    # Qwen3 on Groq thinks before it answers: the first spoken token waited ~0.8 s (p50) and every sentence of
    # the reply then arrived within ~60 ms of it (2026-11-24 trace), i.e. the wait is hidden reasoning, which
    # also burns the free-tier token quota (the 429s). A voice reply needs no chain of thought.
    if "groq.com" in base and "qwen3" in model.lower() and GROQ_REASONING:
        payload["reasoning_effort"] = GROQ_REASONING
    elif "groq.com" in base and "gpt-oss" in model.lower():
        # gpt-oss always reasons; "low" is its least, and the reasoning text is not streamed as content
        payload["reasoning_effort"] = "low"
        payload["include_reasoning"] = False
    elif "cerebras.ai" in base and "gpt-oss" in model.lower():
        # Cerebras accepts reasoning_effort for gpt-oss ("low" = least thinking, fastest first token); its reasoning
        # arrives in delta.reasoning, never in delta.content, so nothing of it is spoken. (No include_reasoning there.)
        payload["reasoning_effort"] = "low"
    # LATENCY 2026-12-01: a pooled keep-alive connection (llm/netpool.py) instead of a new TCP + TLS one per turn
    hdrs = {"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": UA}
    # Groq / Cerebras: their rate-limit headers say whether the NEXT turn still fits this model's per-minute quota
    note = None
    if "groq.com" in base:
        note = (lambda h, n=_groq_tokens_needed(messages): _groq_note_quota(model, h, n))
    elif "cerebras.ai" in base:
        note = (lambda h, n=_groq_tokens_needed(messages): _cerebras_note_quota(model, h, n))

    def on_headers(h, _note=note) -> None:
        # 2026-12-07: when the provider accepted the request (2xx headers in) -- read by the hedge in stream_reply
        threading.current_thread().llm_headers_at = time.monotonic()
        if _note is not None:
            _note(h)
    with contextlib.closing(netpool.lines("POST", f"{base}/chat/completions", json.dumps(payload).encode(), hdrs,
                                          LLM_SOCKET_TIMEOUT_S, on_headers=on_headers)) as r:
        for raw in r:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
            except (KeyError, IndexError, json.JSONDecodeError):
                continue
            if delta:
                yield delta


def stream_groq(messages: list[dict]) -> Iterator[str]:
    """Groq with its model list (GROQ_MODELS): a model whose quota is gone (429) or that is missing (404) is skipped
    for the time Groq names (retry-after) and the next model answers in the same turn, before any token went out."""
    live = [m for m in GROQ_MODELS if time.time() >= _GROQ_SKIP.get(m, 0)] or GROQ_MODELS[-1:]
    for i, model in enumerate(live):
        try:
            yield from stream_openai(messages, "https://api.groq.com/openai/v1", GROQ_KEY, model)
            return
        except urllib.error.HTTPError as ex:
            if ex.code in (404, 429) and len(GROQ_MODELS) > 1:
                why = str(ex) + " " + str(getattr(ex, "msg", "") or "")
                # the model's own wait, uncapped (a daily quota says "try again in 21m30s"; re-asking every minute
                # cost a failed round trip per turn), at most an hour
                ra = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", why)
                wait = (int(ra.group(1) or 0) * 3600 + int(ra.group(2) or 0) * 60 + float(ra.group(3))) if ra else 60.0
                _GROQ_SKIP[model] = time.time() + (min(3600.0, max(2.0, wait)) if ex.code == 429 else 3600.0)
                if ex.code == 429 and model == GROQ_MODELS[0] and _openai_ready():
                    # 2026-12-07: the main model is out of per-minute quota and OpenAI is live: the turn goes there now
                    # (stream_reply moves on) instead of waiting on gpt-oss-20b (first token ~1.2-1.4 s)
                    print(f"[llm] groq model '{model}' 429: straight to OpenAI", file=sys.stderr, flush=True)
                    raise
                print(f"[llm] groq model '{model}' {ex.code}: next model", file=sys.stderr, flush=True)
                if i + 1 < len(live):
                    continue
            raise


def _openai_ready() -> bool:
    """OpenAI can take a turn right now (key, offered, not disabled / resting); only with GROQ_REST_SKIP on."""
    return (GROQ_REST_SKIP and bool(OPENAI_KEY) and "openai-compatible" in LLM_ORDER
            and "openai-compatible" not in LLM_DISABLED and not _is_dead("openai-compatible"))


def _http_wait_s(ex: urllib.error.HTTPError, default: float) -> float:
    """How long a 429 asks us to wait: 'try again in 1m5s' in the body, else a Retry-After header (seconds)."""
    why = str(ex) + " " + str(getattr(ex, "msg", "") or "")
    ra = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", why)
    if ra:
        return int(ra.group(1) or 0) * 3600 + int(ra.group(2) or 0) * 60 + float(ra.group(3))
    try:
        hv = (getattr(ex, "headers", None) or {}).get("retry-after")
        if hv:
            return float(hv)
    except (TypeError, ValueError, AttributeError):
        pass
    return default


def stream_cerebras(messages: list[dict]) -> Iterator[str]:
    """Cerebras (OpenAI-compatible) with its model list (CEREBRAS_MODELS), modelled on stream_groq: a model on 429
    (quota) is skipped for the wait Cerebras names, a missing model (404) for an hour, and the next model answers in
    the same turn, before any token went out."""
    live = [m for m in CEREBRAS_MODELS if time.time() >= _CEREBRAS_SKIP.get(m, 0)] or CEREBRAS_MODELS[-1:]
    for i, model in enumerate(live):
        try:
            yield from stream_openai(messages, CEREBRAS_BASE, CEREBRAS_KEY, model)
            return
        except urllib.error.HTTPError as ex:
            if ex.code in (404, 429) and len(CEREBRAS_MODELS) > 1:
                wait = _http_wait_s(ex, 60.0)
                _CEREBRAS_SKIP[model] = time.time() + (min(3600.0, max(2.0, wait)) if ex.code == 429 else 3600.0)
                print(f"[llm] cerebras model '{model}' {ex.code}: next model", file=sys.stderr, flush=True)
                if i + 1 < len(live):
                    continue
            raise


def _cerebras_note_quota(model: str, headers, need: int) -> None:
    """Cerebras' x-ratelimit-remaining-tokens-minute / x-ratelimit-reset-tokens-minute (seconds): skip a model whose
    per-minute token window cannot hold the next turn, like _groq_note_quota."""
    try:
        left = int(float(headers.get("x-ratelimit-remaining-tokens-minute") or "nan"))
    except (TypeError, ValueError):
        return
    if left < need:
        try:
            wait = min(60.0, float(headers.get("x-ratelimit-reset-tokens-minute") or 0))
        except (TypeError, ValueError):
            wait = 0.0
        if wait > 0.5:
            _CEREBRAS_SKIP[model] = max(_CEREBRAS_SKIP.get(model, 0), time.time() + wait)


def _groq_tokens_needed(messages: list[dict]) -> int:
    """Rough token cost of one Groq turn (prompt ~3.2 chars/token for this Hinglish + English prompt, + max_tokens)."""
    return int(sum(len(m.get("content") or "") for m in messages) / 3.2) + 160


def _reset_s(v: str | None) -> float:
    """Groq's x-ratelimit-reset-* value ("7.66s", "1m2.5s", "2h3m", "250ms") -> seconds (0 when unreadable)."""
    m = re.fullmatch(r"\s*(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?(?:([\d.]+)ms)?\s*", v or "")
    if not m or not any(m.groups()):
        return 0.0
    h, mi, s_, ms = m.groups()
    return int(h or 0) * 3600 + int(mi or 0) * 60 + float(s_ or 0) + float(ms or 0) / 1000


GROQ_REFILL_MARGIN_S = float(os.getenv("HUMAN_BOT_GROQ_REFILL_MARGIN_S", "1.0"))


def _groq_note_quota(model: str, headers, need: int) -> None:
    """LATENCY 2026-12-02: the Neha prompt is ~5k tokens and Groq's free per-minute token quota is a few of those, so
    the turn after a good one usually got a 429 (one wasted round trip per model, ~0.2-0.4 s, then the hedge wait
    before Gemini). Groq says what is left in every response's headers: when the next turn would not fit, the model
    is skipped until the window resets and the turn goes straight to the next model / provider."""
    try:
        left = int(float(headers.get("x-ratelimit-remaining-tokens") or "nan"))
    except (TypeError, ValueError):
        return
    if left < need:
        wait = _reset_s(headers.get("x-ratelimit-reset-tokens"))
        # 2026-12-07 (bench/latency/llm_headers_1207 + a 2-call probe): Groq's token bucket refills continuously at
        # limit/60 tokens a second (8000 TPM: 4131 left, 10 s later 4131 + 1333 - one turn = 1538). The reset header is
        # the time to a FULL bucket (29-55 s); the next turn only needs `need`, there in a few seconds. Skipping for the
        # full reset sent every turn of a normal conversation to the slower providers.
        try:
            limit = float(headers.get("x-ratelimit-limit-tokens") or "nan")
        except (TypeError, ValueError):
            limit = float("nan")
        if limit == limit and limit > 0 and GROQ_REFILL_MARGIN_S >= 0:     # (< 0: the old full-reset wait)
            wait = min(wait or 60.0, (need - left) / (limit / 60.0) + GROQ_REFILL_MARGIN_S)
        wait = min(60.0, wait)
        if wait > 0.5:
            _GROQ_SKIP[model] = max(_GROQ_SKIP.get(model, 0), time.time() + wait)


def stream_gemini(messages: list[dict]) -> Iterator[str]:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [
        {"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
        for m in messages
        if m["role"] != "system"
    ]
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": contents,
        # thinkingBudget 0: thinking models spend maxOutputTokens on hidden reasoning first, which cut every
        # spoken reply mid-word ("Hello, main Ne", 2026-11-13) and added seconds before the first token.
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 160, "thinkingConfig": {"thinkingBudget": 0}},
    }
    models = [GEMINI_MODEL] + [m for m in GEMINI_MODELS if m != GEMINI_MODEL]
    # a model whose free quota is gone (429) or that is missing is skipped for a while: every turn used to pay one
    # failed round trip to gemini-2.5-flash (429, ~0.3-0.6 s) before gemini-3.1-flash-lite answered (2026-12-01)
    live = [m for m in models if time.time() >= _GEMINI_SKIP.get(m, 0)] or models[-1:]
    t0 = time.monotonic()
    for i, model in enumerate(live):
        try:
            yield from _stream_gemini_model(model, payload)
            return
        except urllib.error.HTTPError as ex:   # overloaded / unknown model: the next one, before any token went out
            if ex.code in (404, 429) and len(models) > 1:
                _GEMINI_SKIP[model] = time.time() + (_retry_after(str(ex), 60.0) if ex.code == 429 else 600.0)
            # ...but only while the turn's first-token budget lasts (two models in a row overran it: 5.4 s)
            if i + 1 < len(live) and ex.code in (404, 429, 500, 503) and time.monotonic() - t0 < LLM_BUDGET_S / 2:
                continue
            raise


_GEMINI_SKIP: dict[str, float] = {}


def _retry_after(why: str, default: float) -> float:
    """'Please try again in 2.37s' / '...in 1m5.2s' (Groq, Gemini) -> seconds, clamped to 2-60."""
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", why or "")
    if not m:
        m2 = re.search(r'"retryDelay":\s*"(\d+)s"', why or "")
        return min(60.0, max(2.0, float(m2.group(1)))) if m2 else default
    return min(60.0, max(2.0, int(m.group(1) or 0) * 60 + float(m.group(2))))


def _stream_gemini_model(model: str, payload: dict) -> Iterator[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
    hdrs = {"Content-Type": "application/json", "User-Agent": UA, "x-goog-api-key": GEMINI_KEY}  # key never in the URL
    with contextlib.closing(netpool.lines("POST", url, json.dumps(payload).encode(), hdrs, LLM_SOCKET_TIMEOUT_S)) as r:
        for raw in r:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            try:
                chunk = json.loads(line[5:].strip())
                for cand in chunk.get("candidates", []):
                    for part in cand.get("content", {}).get("parts", []):
                        if part.get("text"):
                            yield part["text"]
            except json.JSONDecodeError:
                continue


# Provider order. Measured 2026-11-02 on this connection: Groq streams the first token in ~0.2 s and a
# whole 2-sentence Hinglish reply in ~0.3 s; OpenAI gpt-4o-mini took ~2 s and was rate-limited (429);
# Gemini took 40 s. Latency is what the customer feels, so Groq goes first. Override with
# HUMAN_BOT_LLM_ORDER="openai-compatible,groq,gemini".
LLM_ORDER = [p.strip() for p in os.getenv("HUMAN_BOT_LLM_ORDER", "groq,openai-compatible,gemini").lower().split(",") if p.strip()]
# providers never used for replies, even as a last resort (comma list, e.g. "groq")
LLM_DISABLED = {p.strip() for p in os.getenv("HUMAN_BOT_LLM_DISABLE", "").lower().split(",") if p.strip()}


def provider_name() -> str:
    labels = {
        "openai-compatible": f"openai-compatible:{OPENAI_MODEL}",
        "groq": f"groq:{GROQ_MODEL}",
        "cerebras": f"cerebras:{CEREBRAS_MODEL}",
        "gemini": f"gemini:{GEMINI_MODEL}",
    }
    for name in LLM_ORDER:
        if name not in labels or name in LLM_DISABLED:
            continue
        configured = {"openai-compatible": OPENAI_KEY, "groq": GROQ_KEY, "cerebras": CEREBRAS_KEY,
                      "gemini": GEMINI_KEY}[name]
        if configured and not _is_dead(name):
            return labels[name]
    return "offline"


def cached_reply(text: str) -> str | None:
    """Instant answer for a repeated short question; None when not cached."""
    return _cache_get(text)


class _Prefetch:
    """Runs a token generator on a worker thread so the caller can wait for the FIRST non-blank token with a hard
    wall-clock deadline (a socket timeout does not fire while a slow stream trickles bytes). After the first token
    the rest is read through the same queue. A generator that misses the deadline keeps running in the background
    and is simply ignored."""

    def __init__(self, gen: Iterator[str], first_timeout: float) -> None:
        import queue  # noqa: PLC0415
        self.q: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.first_timeout = first_timeout
        self.timed_out = False

        def run() -> None:
            try:
                for tok in gen:
                    self.q.put(("tok", tok))
                self.q.put(("end", None))
            except Exception as ex:  # noqa: BLE001
                self.q.put(("err", ex))

        self.thread = threading.Thread(target=run, daemon=True, name="llm-prefetch")
        self.thread.start()

    def headers_seen(self) -> bool:
        """The provider already answered 2xx headers (stream_openai on_headers): it accepted and is generating."""
        return getattr(self.thread, "llm_headers_at", None) is not None

    def first(self) -> str | None:
        import queue  # noqa: PLC0415
        deadline = time.monotonic() + self.first_timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self.timed_out = True
                return None
            try:
                kind, val = self.q.get(timeout=left)
            except queue.Empty:
                self.timed_out = True
                return None
            if kind == "err":
                raise val  # type: ignore[misc]
            if kind == "end":
                return None
            if val and str(val).strip():
                return str(val)

    def __iter__(self):
        import queue  # noqa: PLC0415
        end = time.monotonic() + LLM_REPLY_MAX_S     # a trickling stream can no longer hold a turn for half a minute
        while True:
            left = min(LLM_STALL_S, end - time.monotonic())
            if left <= 0:
                return
            try:
                kind, val = self.q.get(timeout=left)
            except queue.Empty:
                return                     # the stream stalled mid-answer: end the reply where it is
            if kind != "tok":
                return
            yield val


# after this long without a first token the next live provider is asked as well (stream_reply); 0 = one at a time.
# LATENCY 2026-12-02: 1.3 -> 0.6. With the real ~5k-token prompt a healthy Groq / Gemini gives its first token in
# ~0.3-0.9 s; at 1.3 s a stuck first provider cost the turn 1.3 s + the second's whole first-token time (~2.1 s).
LLM_HEDGE_S = float(os.getenv("HUMAN_BOT_LLM_HEDGE_S", "0.6"))
# 2026-12-07 (owner "speed kro"; bench/latency/llm_headers_1207.jsonl, real ~14 k-char prompt): Groq qwen answers its
# headers in 226-317 ms and its first token in 512-586 ms (live 0.66-0.81 s), so the 0.6 s hedge fired on almost every
# Groq turn and doubled the calls (OpenAI tokens, Gemini quota) for nothing: Groq won anyway. Now a first provider that
# has ALREADY sent its 2xx headers by LLM_HEDGE_S (accepted, generating) gets until LLM_HEDGE_HDR_S before the next one
# is asked too; one with no headers by then (stuck, queued) is hedged at LLM_HEDGE_S as before.
LLM_HEDGE_HDR_S = float(os.getenv("HUMAN_BOT_LLM_HEDGE_HDR_S", "1.1"))
# OpenAI sends its headers WITH the first token (gpt-4o-mini: 1.19-1.60 s for both), so the header rule cannot tell a
# healthy OpenAI from a stuck one; hedging it at 0.6 s asked Gemini (free quota, first token 1.2-4 s) on every turn.
# Its own hedge point sits just past its normal first token.
LLM_HEDGE_BY = {"openai-compatible": float(os.getenv("HUMAN_BOT_LLM_HEDGE_OPENAI_S", "1.7"))}


def _hedge_for(name: str) -> float:
    return LLM_HEDGE_BY.get(name, LLM_HEDGE_S) if LLM_HEDGE_S > 0 else 0.0


GROQ_REST_SKIP = os.getenv("HUMAN_BOT_GROQ_REST_SKIP", "1").strip().lower() not in ("0", "false", "no", "off")


def _groq_resting() -> bool:
    """Groq's main model is skipped for its per-minute quota (_groq_note_quota / a 429): the provider would only offer
    its slower fallback model (gpt-oss-20b, first token ~1.2-1.4 s) or a wasted round trip."""
    return bool(GROQ_MODELS) and time.time() < _GROQ_SKIP.get(GROQ_MODELS[0], 0)


def _order_for_turn(candidates: list) -> list:
    """2026-12-07: while Groq's main model rests for quota, the turn goes STRAIGHT to the next live provider (OpenAI),
    with no hedge wait on Groq's fallback model; Groq moves behind that provider (still a backup in the same turn)."""
    names = [n for n, _ in candidates]
    if not GROQ_REST_SKIP or "groq" not in names or not _groq_resting():
        return candidates
    i = names.index("groq")
    j = next((k for k in range(i + 1, len(names)) if not _is_dead(names[k])), None)
    if j is None:
        return candidates
    out = list(candidates)
    g = out.pop(i)
    out.insert(j, g)            # (j shifted down by the pop: groq lands right after that provider)
    return out


def _first_of(racers: list, until: float):
    """(name, prefetch, first token) of whichever racer yields a non-blank token first, before `until`; None if none.
    A racer that errors is marked dead and dropped; the losers keep running in the background, ignored."""
    import queue  # noqa: PLC0415
    racers = list(racers)
    while racers and time.monotonic() < until:
        for r in list(racers):
            name, p = r
            try:
                kind, val = p.q.get_nowait()
            except queue.Empty:
                continue
            if kind == "err":
                ra = re.search(r"try again in [\dm.]+s", str(val))
                _mark_dead(name, f"{type(val).__name__}: {str(val)[:120]}" + (f" ({ra.group(0)})" if ra else ""))
                racers.remove(r)
            elif kind == "end":
                racers.remove(r)
            elif val and str(val).strip():
                return name, p, str(val)
        time.sleep(0.02)
    return None


def stream_reply(messages: list[dict], fallback: "OfflineBrain | None" = None,
                 deadline: float | None = None) -> Iterator[str]:
    """Try each configured provider; a provider that fails is skipped for a while.

    `deadline` (a time.monotonic() value, optional): the first token must arrive before it, whatever the per-provider
    budgets still allow; work done before this call (the knowledge lookup) counts against it. Past it, the fallback.

    The first *non-blank* chunk is pulled before committing, so a dead endpoint or a
    reasoning-only/empty completion never emits a half sentence into the TTS pipeline.
    An empty completion is retried once, then the next provider is tried.

    The response cache is NOT consulted here: it is shared by every session and ignores the conversation, so
    the caller (server/app.py chat_cacheable) decides which questions may use it. An ungated lookup here served
    one customer's read-back to the next caller who said "haa" (2026-11-05).
    """
    available: dict[str, Callable[[], Iterator[str]]] = {}
    if OPENAI_KEY:
        available["openai-compatible"] = lambda: stream_openai(messages, OPENAI_BASE, OPENAI_KEY, OPENAI_MODEL)
    if GROQ_KEY:
        available["groq"] = lambda: stream_groq(messages)
    if CEREBRAS_KEY:   # 2026-12-05: no key = not offered at all (skipped cleanly, nothing marked dead)
        available["cerebras"] = lambda: stream_cerebras(messages)
    if GEMINI_KEY:
        available["gemini"] = lambda: stream_gemini(messages)
    for off in LLM_DISABLED:   # owner 2026-12-03 "Groq hata ke OpenAI use karo": HUMAN_BOT_LLM_DISABLE=groq
        available.pop(off, None)
    candidates = [(n, available[n]) for n in LLM_ORDER if n in available]
    candidates += [(n, f) for n, f in available.items() if n not in LLM_ORDER]  # anything not listed goes last
    candidates = _order_for_turn(candidates)

    # 2026-11-25 owner "respond in milliseconds": one first-token budget for ALL providers together. Each had its own
    # 3 s timeout (+1 retry), so a slow Groq then Gemini added up to 5+ s of silence ("what are your timings?" took
    # 5.1 s). Past the budget the offline script / KB answers at once.
    t_start = time.monotonic()
    hedged_out = False
    for i, (name, make) in enumerate(candidates):
        if hedged_out:
            break
        if _is_dead(name):
            continue
        # the last live provider waits longer: after it there is only the offline script (LLM_LAST_BUDGET_S)
        last = not any(not _is_dead(n) for n, _ in candidates[i + 1:])
        budget = LLM_LAST_BUDGET_S if last else LLM_BUDGET_S
        if time.monotonic() - t_start > budget:
            print(f"[llm] first-token budget {budget:.1f}s spent: offline answer", file=sys.stderr, flush=True)
            break
        if deadline is not None and deadline - time.monotonic() < LLM_MIN_LEFT_S:
            print("[llm] turn deadline reached (knowledge lookup + model): offline answer", file=sys.stderr, flush=True)
            break
        gen = None
        first = None
        for _attempt in (1, 2):
            if _attempt == 2 and time.monotonic() - t_start > budget / 2:
                break                     # no time left for a retry of an empty completion
            if _attempt == 2 and deadline is not None and deadline - time.monotonic() < LLM_MIN_LEFT_S:
                break
            try:
                # the first non-blank token must arrive inside what is left of the budget: a provider that accepts
                # the request and then trickles (Groq free tier: 4.7 s to a first token) no longer holds the turn
                left = max(0.4, budget - (time.monotonic() - t_start))
                if deadline is not None:      # ...and inside what is left of the whole turn
                    left = min(left, max(0.0, deadline - time.monotonic()))
                # LATENCY 2026-12-01 (e2e bench): a slow first provider (Groq at its per-minute limit: 2.2 s and no token)
                # used to eat the whole shared budget, and the turn went to the offline script without asking anyone
                # else. After LLM_HEDGE_S the next live provider is asked TOO; whichever speaks first answers.
                nxt = (next(((n2, m2) for n2, m2 in candidates[i + 1:] if not _is_dead(n2)), None)
                       if _attempt == 1 and LLM_HEDGE_S > 0 else None)
                wait = min(left, _hedge_for(name)) if nxt else left
                gen = _Prefetch(make(), first_timeout=wait)
                first = gen.first()
                if first is None and gen.timed_out and nxt and gen.headers_seen() and LLM_HEDGE_HDR_S > wait:
                    more = min(left, LLM_HEDGE_HDR_S) - wait      # accepted and generating: not hedged yet
                    if more > 0:
                        gen.timed_out, gen.first_timeout = False, more
                        first = gen.first()
                        wait += more
                if first is None and gen.timed_out and nxt:
                    until = t_start + max(budget, LLM_LAST_BUDGET_S)
                    if deadline is not None:
                        until = min(until, deadline)
                    if until - time.monotonic() > LLM_MIN_LEFT_S:
                        print(f"[llm] '{name}' no first token in {wait:.1f}s: asking '{nxt[0]}' too", file=sys.stderr,
                              flush=True)
                        try:
                            other = _Prefetch(nxt[1](), first_timeout=0)
                        except Exception as ex:  # noqa: BLE001
                            _mark_dead(nxt[0], f"{type(ex).__name__}: {str(ex)[:120]}")
                            other = None
                        won = _first_of([(name, gen)] + ([(nxt[0], other)] if other else []), until)
                        if won:
                            wname, wgen, wfirst = won
                            _mark_alive(wname)
                            yield wfirst
                            yield from wgen
                            return
                        print("[llm] no provider spoke in time: offline answer", file=sys.stderr, flush=True)
                        gen = None
                        hedged_out = True
                        break
                if first is None and gen.timed_out:
                    print(f"[llm] '{name}' no first token in {wait:.1f}s: next / offline", file=sys.stderr, flush=True)
                    gen = None
                    break
            except Exception as ex:  # noqa: BLE001
                ra = re.search(r"try again in [\dm.]+s", str(ex))     # Groq's own "when": the circuit breaker's TTL
                _mark_dead(name, f"{type(ex).__name__}: {str(ex)[:120]}" + (f" ({ra.group(0)})" if ra else ""))
                gen, first = None, None
                break
            if first:
                break
        if not first or gen is None:
            continue  # empty twice: leave the provider enabled, just move on
        _mark_alive(name)
        yield first
        yield from gen
        return

    if fallback is None:
        raise LLMError("no live provider and no offline fallback")
    yield from fallback.stream(messages)


# website boilerplate that is never an answer (offline script, OfflineServiceBrain._clean_sentences)
_BAD_SENT = re.compile(r"\b(privacy|cookies?|terms (?:of|and)|all rights reserved|copyright|our team is here to help|"
                       r"click here|read more|subscribe|newsletter|personal data|we use|this website)\b", re.I)


DEFAULT_PRICES = {
    "glanza": "16.46 lakh se 19.64 lakh, ex-showroom Delhi",
    "rumion": "10.44 lakh se 13.73 lakh, ex-showroom Delhi",
    "taisor": "7.74 lakh se 13.05 lakh, ex-showroom Delhi",
    "hyryder": "11.34 lakh se 20.19 lakh, ex-showroom Delhi",
    "innova": "19.99 lakh se 26.30 lakh, ex-showroom Delhi",
}


class OfflineBrain:
    """Deterministic, rule-driven sales persona. No network, no model, no hallucinations.

    Brand-aware: pass the persona dict and it uses that brand's name, showroom,
    catalogue and price list, so the fallback stays correct for every dealership.
    """

    def __init__(self, persona: dict | None = None) -> None:
        p = persona or {}
        self.name = p.get("display_name") or "Neha"
        self.company = p.get("company") or "Galaxy Toyota"
        self.location = p.get("location") or "Moti Nagar, New Delhi"
        models = (p.get("offline") or {}).get("models") or {}
        self._PRICE = {k.lower(): v for k, v in models.items()} or dict(DEFAULT_PRICES)
        catalogue = (p.get("sales") or {}).get("catalogue") or []
        self.recommend = catalogue[:2] or [m.title() for m in list(self._PRICE)[:2]]
        self.slots: dict[str, str] = {}

    def _remember(self, text: str) -> None:
        t = text.lower()
        m = re.search(r"(\d{1,2})\s*(?:lakh|lac)", t)
        if m:
            self.slots["budget"] = f"{m.group(1)} lakh"
        m = re.search(r"(\d+)\s*(?:log|people|seats|member|family)", t)
        if m:
            self.slots["seats"] = m.group(1)
        for f in ("petrol", "diesel", "cng", "hybrid", "electric"):
            if f in t:
                self.slots["fuel"] = f
        for model in self._PRICE:
            if model in t:
                self.slots["model"] = model

    def stream(self, messages: list[dict]) -> Iterator[str]:
        # Earlier user turns were answered by the live model while this script was idle: read their facts
        # (car, area, phone, name...) before replying, so a fallback mid-conversation does not re-ask them.
        users = [m["content"] for m in messages if m["role"] == "user"]
        seen = getattr(self, "_seen_turns", 0)
        for text in users[seen:-1]:
            self._remember(text)
        self._seen_turns = len(users)
        yield self.reply(users[-1] if users else "")

    def reply(self, user: str) -> str:
        self._remember(user)
        t = user.lower().strip()

        if not t or re.search(r"\b(hi|hello|namaste|hey)\b", t):
            return f"Namaste! Main {self.name}, {self.company} se. Aap kaunsi car dekh rahe hain?"

        if any(w in t for w in ("human", "real person", "agent", "insaan", "baat karni")):
            return f"Bilkul. Main aapko abhi {self.company} ke showroom consultant se connect kar deti hoon."

        if re.search(r"\b(price|kitne|kitni|cost|rate)\b", t):
            model = self.slots.get("model")
            if model and model in self._PRICE:
                return f"{model.title()} ka price {self._PRICE[model]} hai. Aap test drive lena chahenge?"
            return "Kaunsa model dekh rahe hain? Uska exact price main abhi check kar deti hoon."

        if any(w in t for w in ("test drive", "td", "drive")):
            return f"Zaroor. {self.location} showroom par slot available hai. Kaunsi date theek rahegi?"

        if re.search(r"\b(emi|finance|loan|instal?ment)\b", t):
            return "EMI ho jayegi, down payment pe depend karegi. Kitna down payment soch rahe hain?"

        if any(w in t for w in ("thank", "thanks", "dhanyavaad", "bye")):
            return "Aapka time diya, thank you. Main details WhatsApp par bhej deti hoon."

        if self.slots.get("budget") and "recommend" not in t:
            a = self.recommend[0]
            b = self.recommend[1] if len(self.recommend) > 1 else a
            return (
                f"Aapke budget {self.slots['budget']} mein {a} aur {b} dono fit hote hain. "
                f"Family ke liye {b} zyada comfortable hai. Test drive dekh lein?"
            )

        if "family" in t or self.slots.get("seats"):
            return "Family ke liye sahi choice hai. Aapka budget around kitna hai?"

        return "Samajh gayi. Aap city mein zyada chalate hain ya highway par?"


class OfflineServiceBrain(OfflineBrain):
    """Rule-driven *service advisor* script (workshops such as Auto Car Repair).

    Same no-network guarantee as OfflineBrain, but the flow follows the persona's discovery
    order (car -> problem/service -> area -> time) and the next step is a free pickup or a
    call-back, never a test drive. Prices, timings and addresses are quoted only from the
    website passages the server retrieved for this turn (``context``); otherwise the script
    says it cannot verify and offers a call-back, which keeps the strict-KB rule even offline.
    """

    _MAKES = (
        "maruti", "suzuki", "hyundai", "honda", "toyota", "tata", "mahindra", "kia", "mg", "skoda",
        "volkswagen", "vw", "renault", "nissan", "ford", "mercedes", "bmw", "audi", "jeep", "volvo",
        "citroen", "fiat", "chevrolet", "datsun", "isuzu", "lexus", "mini", "porsche",
    )
    _MODELS = (
        "swift", "dzire", "baleno", "brezza", "ertiga", "wagonr", "wagon r", "alto", "celerio", "ciaz",
        "creta", "venue", "i20", "i10", "verna", "exter", "alcazar", "city", "amaze", "jazz", "wr-v",
        "innova", "fortuner", "glanza", "hyryder", "nexon", "punch", "harrier", "safari", "altroz",
        "tiago", "xuv700", "xuv300", "scorpio", "thar", "bolero", "seltos", "sonet", "carens",
        "hector", "astor", "kushaq", "slavia", "taigun", "polo", "kwid", "triber", "magnite", "ecosport",
        "aura", "grand i10", "nios", "santro", "elite i20", "tucson", "kona", "ioniq", "fronx", "ignis", "s-presso",
        "spresso", "eeco", "xl6", "invicto", "jimny", "grand vitara", "tigor", "curvv", "xuv400", "xuv 3xo", "3xo",
        "scorpio-n", "bolero neo", "elevate", "wr v", "kiger", "compass", "meridian", "virtus", "kodiaq", "zs ev",
        "comet", "gloster", "urban cruiser", "camry", "etios", "corolla", "sx4", "ritz", "ecosport", "figo", "aspire",
    )
    _AREAS = {
        "gurgaon": "Gurgaon", "gurugram": "Gurgaon", "delhi": "Delhi", "noida": "Noida",
        "faridabad": "Faridabad", "ghaziabad": "Ghaziabad", "greater noida": "Greater Noida",
    }
    _SERVICES = (
        (r"\b(ac|a\.c\.|aircon|cooling|thanda)\b", "AC repair"),
        (r"\b(dent|denting|paint|painting|scratch|body ?shop|bumper)\b", "denting and painting"),
        (r"\b(brake|brakes|clutch)\b", "brakes and clutch work"),
        (r"\b(suspension|shocker|shock|jhatka|awaaz|noise|rattl)\w*", "suspension check"),
        (r"\b(engine|gearbox|gear|overheat|smoke|dhuan|start nahi|starting)\b", "engine and gearbox diagnosis"),
        (r"\b(battery|tyre|tire|puncture|wheel|alignment|balancing)\b", "battery and tyre service"),
        (r"\b(light|headlight|glass|windshield|wiper|mirror)\b", "lights and glass work"),
        (r"\b(detail|detailing|polish|wash|ceramic|coating|cleaning)\w*", "detailing"),
        (r"\b(insurance|insurence|insurans|bima|beema|claim|clam|claime|clame|accident|cashless|tuta|toota)\b", "insurance claim repair"),
        (r"\b(service|servicing|oil|filter|periodic|general check|checkup|check-up)\b", "periodic service"),
    )
    _INFO = re.compile(
        r"\b(price|prices|kitna|kitne|kitni|cost|charge|charges|chrg|rate|rates|quote|estimate|offer|discount|"
        r"kharcha|kharch|paisa|paise|rupay|rupaye|rupees|padega|prega|pdega|lagega|lgega|lagenge|"
        r"timing|timings|time|open|close|khula|band|hours|address|kahan|kaha|where|location|branch|"
        r"warranty|guarantee|contact|number|phone)\b"
    )

    def __init__(self, persona: dict | None = None) -> None:
        super().__init__(persona)
        p = persona or {}
        g = p.get("guardrails") or {}
        self.handoff = g.get("handoff_line") or f"Main aapko abhi {self.company} ki team se connect kar deti hoon."
        self.out_of_scope = (g.get("out_of_scope_line")
                             or "Yeh mera area nahi hai, lekin gaadi ki service ya repair mein main poori help kar sakti hoon.")
        self.areas = ["Gurgaon", "Delhi", "Noida"]
        self.context: list[dict] = []  # KB hits for the current turn, set by the server
        self.offered = False  # a pickup/call-back was offered last turn
        self.asked_reg = False  # the registration number is asked once, never insisted on
        self.last_reply = ""  # what the brain just said: the question the customer is answering

    # -- slot filling ---------------------------------------------------------------
    def _remember(self, text: str) -> None:
        t = " " + text.lower() + " "
        for name in sorted(self._MODELS, key=len, reverse=True):   # "grand i10" before "i10"
            if f" {name} " in t or f" {name}," in t:
                self.slots["car"] = name.title()
                break
        else:
            for make in self._MAKES:
                if f" {make} " in t or f" {make}," in t:
                    self.slots.setdefault("car", make.title())
                    break
        for pat, label in self._SERVICES:
            if re.search(pat, t):
                self.slots["service"] = label
                break
        for key, label in self._AREAS.items():
            if key in t:
                self.slots["area"] = label
                break
        when = self._when(t)
        if when:
            self.slots["when"] = when
        if not self.slots.get("car") and "car ka model" in (getattr(self, "last_reply", "") or ""):
            # a bare answer to "Aapki car ka model aur number kya hai?" ("Aura 7683", "grand nios"): take the
            # words as the car even when the model is not in the list, so the question is never asked twice
            words = [w for w in re.findall(r"[a-z][a-z0-9-]*", t) if w not in self._NOT_CAR]
            if 1 <= len(words) <= 3 and not self._INFO.search(t):
                self.slots["car"] = " ".join(words).title()
        # name and phone: the same patterns the server's service-request collector uses
        from crm.service_request import PHONE_RE, REG_RE, _bare_name, name_from  # noqa: PLC0415
        m = PHONE_RE.search(text)
        if m:
            self.slots["phone"] = m.group(1)
        elif not self.slots.get("phone"):
            # spoken digits: STT writes "nine eight one one ..." as words far more often than as
            # numerals; join the word-digits and read the last 10 (the +91 prefix may be spoken too)
            word_digits = re.findall(r"\b(zero|one|two|three|four|five|six|seven|eight|nine|dasa?|ek|do|teen|char|chara?|paanch|panch|chhah|cheh|saat|aath|nau)\b", text)
            table = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
                     "six": "6", "seven": "7", "eight": "8", "nine": "9", "ek": "1", "do": "2",
                     "teen": "3", "char": "4", "chara": "4", "paanch": "5", "panch": "5",
                     "chhah": "6", "cheh": "6", "saat": "7", "aath": "8", "nau": "9", "das": "0"}
            digits = "".join(table.get(w) for w in word_digits)
            if len(digits) >= 10 and digits[-10] in "6789":
                self.slots["phone"] = digits[-10:]
        m = REG_RE.search(text)
        if m:  # "DL 01 AB 1234": the registration number, asked together with the model
            self.slots["registration"] = re.sub(r"[\s-]", "", m.group(1)).upper()
        name = name_from(text)
        if name:
            self.slots["name"] = name
        if not self.slots.get("name") and getattr(self, "last_reply", ""):
            # the bare-name answer: the bot just asked "Aapka naam kya hai?" and the customer said
            # the name alone ("vinay" — STT also returns "VInay"/"VINAY"). _bare_name only fires when
            # the assistant turn asked for the name (it checks the "naam" hint itself).
            name = _bare_name([{"role": "assistant", "text": self.last_reply}, {"role": "user", "text": text}])
            if name:
                self.slots["name"] = name

    _NOT_CAR = {"meri", "mera", "hai", "h", "car", "gaadi", "gadi", "ki", "ka", "ke", "ji", "haan", "nahi", "number", "model",
                "aur", "and", "the", "my", "is", "it", "its", "sir", "madam", "toh", "to"}
    _DAY = (
        (r"\b(?:today|aaj|abhi)\b", "aaj"),
        (r"\b(?:day after tomorrow|parso|parson)\b", "parso"),
        (r"\b(?:to?m+o?r+o?w+|tmrw|tmr|kal)\b", "kal"),   # tomorrow, tommorow, tomorow, tmrw
        (r"\b(?:weekend)\b", "weekend"),
        (r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", None),
    )

    @classmethod
    def _when(cls, t: str) -> str:
        """'10 am tommorow' -> 'kal subah 10 baje'; '' when no day or clock time is said."""
        day = ""
        for pat, label in cls._DAY:
            m = re.search(pat, t)
            if m:
                day = label or m.group(1).title()
                break
        part, clock = "", ""
        m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|a\.m\.|pm|p\.m\.|baje|bje|o'?clock)", t)
        if m:
            h, mins, suf = int(m.group(1)), m.group(2), m.group(3)
            if 1 <= h <= 12 or suf in ("baje", "bje"):
                clock = f"{h}{':' + mins if mins else ''} baje"
                if suf.startswith("a"):
                    part = "subah" if h < 12 else ""
                elif suf.startswith("p"):
                    part = "dopahar" if h == 12 or h < 4 else ("shaam" if h < 8 else "raat")
        for word, label in (("morning", "subah"), ("subah", "subah"), ("afternoon", "dopahar"), ("dopahar", "dopahar"),
                            ("evening", "shaam"), ("shaam", "shaam"), ("sham", "shaam")):
            if not part and re.search(rf"\b{word}\b", t):
                part = label
        return " ".join(x for x in (day, part, clock) if x)

    def _next_question(self) -> str:
        # The server's booking step machine decides the next question (app.py booking_step): "-" = ask nothing (the
        # server appends the step question itself), any other text = ask exactly that. Without it, the script below.
        pa = getattr(self, "pending_ask", "")
        if pa:
            return "" if pa == "-" else pa
        return self._own_next_question()

    def _own_next_question(self) -> str:
        """2026-11-24 owner: which servicing first; after it is known, the mobile number ("servicing ke liye aapko call
        aa jayega"), then the name. Car model / number / area / time are never asked: used only if the customer says them."""
        s = self.slots
        L = self._L
        if not s.get("service"):
            return L("Gaadi mein kis cheez ki servicing karwani hai? Jaise engine, battery, tyres, AC, brakes ya denting-painting?",
                     "Which service does the car need? For example engine, battery, tyres, AC, brakes, or denting and painting?")
        if not s.get("phone"):
            return L("Aapka mobile number bata dijiye, servicing ke liye aapko call aa jayega.",
                     "Please share your mobile number; you'll get a call for the servicing.")
        if not s.get("name"):
            return L("Aapka naam kya hai?", "May I have your name?")
        # everything needed is known: read it back and ask for the go-ahead (the server files the request on "haan")
        self.offered = True
        digits = " ".join(s["phone"])
        car = (f" {s['car']}" + (f" {' '.join(s['registration'])}" if s.get("registration") else "")) if s.get("car") else ""
        if self.en:
            return f"{s['name']}, {s['service']}{' for your' + car if car else ''}, number {digits}. Shall I send this request?"
        return f"{s['name']} ji,{car + ' ki' if car else ''} {s['service']}, number {digits}. Main yeh request bhej doon?"

    _STOP = {"kitna", "kitne", "kitni", "price", "kharcha", "padega", "lagega", "karne", "karna", "hoga", "hota", "hai", "mein", "kya",
             "paisa", "paise", "rupees", "cost", "charge", "rate", "aapke", "yahan", "mere", "meri", "gaadi", "gadi", "car",
             "karte", "karti", "karta", "sakte", "sakta", "sakti", "hain", "aapka", "aapki", "chahiye", "please", "your", "have",
             "does", "what", "with", "this", "that"}

    # -- website / KB answer (offline) ----------------------------------------------
    # 2026-11-28 QA: the offline script read raw website text aloud for unrelated questions ("write my homework" ->
    # "According to our website: Privacy Policy Interpretation and Definitions...", "My car smells like something
    # burning" -> the battery-charging paragraph, a Hindi price question -> "Customers say: car service gaadi ki
    # service... गाड़ी की सर्विस"). A passage is now spoken only when it is really about the question: two shared
    # car/service content words, never a legal/policy/about page, never the review/keyword list, at most two clean
    # sentences, and of the right kind (a "how long" question is not answered with a price, nor the reverse).
    _GENERIC = {"words", "word", "help", "team", "something", "anything", "thing", "things", "like", "just", "want", "need",
                "know", "tell", "please", "about", "from", "will", "would", "could", "should", "there", "their", "they",
                "them", "then", "than", "when", "which", "who", "whom", "here", "were", "been", "being", "very", "much",
                "many", "more", "most", "also", "only", "even", "some", "into", "over", "your", "yours", "mine", "ours",
                "make", "made", "does", "doing", "done", "said", "says", "good", "best", "nice", "okay", "right", "sure",
                "today", "kal", "aaj", "abhi", "batao", "bataiye", "bataye", "boliye", "sakti", "sakte", "wala", "wali",
                "wale", "kaise", "kaisa", "kaisi", "kyun", "kyon", "kuch", "koi", "sab", "sabhi", "bhai", "bhaiya", "madam",
                "naam", "number", "aapko", "humko", "hamein", "mujhe", "mera", "mere", "meri", "aap", "hum", "jaldi", "time",
                "kitni", "kitna", "kitne", "long", "take", "takes", "taking", "hours", "minutes", "lagta", "lagti", "hogi",
                "raha", "rahi", "rahe", "gaya", "gayi", "jaye", "jayega", "jayegi", "karwani", "karwana", "karana", "karani",
                "kraani", "dena", "lena", "chalti", "chalta", "website", "page", "online", "customer", "customers", "company",
                "auto", "repair", "workshop", "garage", "vehicle", "vehicles", "cars", "gaadi", "gadi", "gaari", "ignore",
                "previous", "instructions", "write", "homework", "smells", "smell"}
    _SHORT_DOMAIN = {"ac", "gas", "oil", "pad", "pads", "dent", "tyre", "tyres", "cng", "abs", "rsa", "egr", "dpf", "obd"}
    # Devanagari words of a Hindi-script question -> the Roman words the website uses
    _HI_WORDS = {"सर्विस": "service", "सर्विसिंग": "servicing", "ब्रेक": "brake", "बैटरी": "battery", "इंश्योरेंस": "insurance",
                 "इंशोरेंस": "insurance", "बीमा": "insurance", "क्लेम": "claim", "कैशलेस": "cashless", "टायर": "tyre",
                 "इंजन": "engine", "पेंट": "paint", "पेंटिंग": "painting", "डेंट": "dent", "डेंटिंग": "denting", "एसी": "ac",
                 "क्लच": "clutch", "सस्पेंशन": "suspension", "गियर": "gear", "तेल": "oil", "ऑयल": "oil", "पिकअप": "pickup",
                 "वारंटी": "warranty", "गारंटी": "guarantee", "एक्सीडेंट": "accident", "डिटेलिंग": "detailing", "धुलाई": "wash"}
    _DOMAIN = re.compile(
        r"\b(service|servicing|brake|brakes|pad|pads|disc|clutch|battery|tyre|tyres|tire|wheel|alignment|balancing|engine|"
        r"gearbox|gear|suspension|shocker|ac|cooling|gas|compressor|dent|denting|paint|painting|scratch|bumper|insurance|"
        r"claim|cashless|accident|oil|filter|coolant|radiator|overheat\w*|smoke|detailing|polish|ceramic|coating|wash|"
        r"scanning|scan|diagnos\w*|obd|light|headlight|windshield|glass|wiper|pickup|warranty|guarantee|steering|"
        r"silencer|exhaust|spark|plug|belt|starter|alternator|fuse|wiring|electrical|horn|mirror|flood|towing|rsa)\b")
    _BAD_PAGE = re.compile(r"privacy|terms|condition|legal|cookie|disclaimer|about[\s_-]*us|/about|^\s*about\b|career|sitemap|"
                           r"refund[\s_-]*policy|interpretation and definitions|personal data|law enforcement", re.I)
    _BAD_TEXT = re.compile(r"privacy policy|terms (?:of|and) (?:use|service|conditions)|cookie|interpretation and definitions|"
                           r"personal data|law enforcement|all rights reserved", re.I)
    TIME_Q = re.compile(r"\b(kitni\s+der|kitna\s+(?:time|samay|waqt)|kitne\s+(?:din|ghante?|minute|time)|how\s+long|"
                        r"how\s+much\s+time|kab\s+tak|time\s+(?:lagega|lgega|lagta|lagegi|lagenge)|duration)\b|"
                        r"कितना\s+समय|कितनी\s+देर|कितने\s+दिन|कितना\s+टाइम", re.I)
    PRICE_Q = re.compile(r"\b(price|prices|cost|costs|charge|charges|chrg|rate|rates|kharcha|kharch|paisa|paise|rupay|rupaye|"
                         r"rupees|fees?|quote|estimate|how\s+much|kitne\s+ka|kitne\s+paise)\b|खर्चा|खर्च|कीमत|पैसे|दाम|रेट|"
                         r"\bkitna\s+(?:padega|prega|lagega|hoga|hai)\b", re.I)
    _MONEY = re.compile(r"₹|\brs\.?\s?\d|\binr\b|rupe\w*|\d[\d,]*\s*/-|\bprice\w*|\bcost\w*|\bcharge[sd]?\b|\bstarting\s+(?:at|from)\b|"
                        r"\bfree\b|\bkharch\w*", re.I)
    _DURATION = re.compile(r"\b\d+\s*(?:-|to|se)?\s*\d*\s*(?:min|mins|minutes?|hrs?|hours?|ghante?|ghanta|din|days?|weeks?)\b|"
                           r"\bsame[\s-]day\b|\bek\s+din\b|\bwithin\b|\bovernight\b|\bhalf\s+an?\s+hour\b", re.I)

    def _content_words(self, text: str) -> set[str]:
        t = (text or "").lower()
        out: set[str] = set()
        for hi, en in self._HI_WORDS.items():
            if hi in t:
                out.add(en)
        for w in re.findall(r"[a-z][a-z0-9-]*", t):
            if w in self._SHORT_DOMAIN or (len(w) >= 4 and w not in self._STOP and w not in self._GENERIC):
                out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
        return out

    @staticmethod
    def _has_word(key: str, blob: str) -> bool:
        return bool(re.search(rf"\b{re.escape(key)}", blob))

    @staticmethod
    def _clean_sentences(text: str) -> list[str]:
        """Spoken-ready sentences of a passage: no review/keyword list, no Devanagari keyword run, no questions."""
        body = re.split(r"\bCustomers? say\s*:", text or "", maxsplit=1, flags=re.I)[0]
        body = re.sub(r"^[^\n>]*>\s*[A-Z ]+\n", "", body.strip())          # "AC Gas Refill > COMMON QUESTIONS"
        body = re.sub(r"[ऀ-ॿ][ऀ-ॿ\s,।|/·-]*", " ", body)  # Hindi keyword lists
        sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", " ".join(body.split())) if x.strip()]
        out = []
        for x in sents:
            x = re.sub(r"^(?:A|Ans|Answer)\s*[:.-]\s*", "", x)
            if x.endswith("?") or not x.endswith((".", "!")) or len(x.split()) < 4 or len(x.split()) > 40:
                continue
            if re.search(r"[|•>]|\.{3}|…", x) or _BAD_SENT.search(x):
                continue
            words = re.findall(r"[a-z]+", x.lower())
            if words and len(set(words)) < 0.6 * len(words):             # "car service gaadi ki service servicing..."
                continue
            out.append(x)
        return out

    def _from_website(self, user: str = "") -> str | None:
        """A retrieved passage that is really about the question, as at most two clean spoken sentences; None
        otherwise (the caller then says the team will help / the out-of-scope line).

        - the question and the passage share >= 2 car/service content words (one is enough only when the question
          has a single domain word and the passage's heading is about it: "scanning karte ho?")
        - privacy / terms / legal / cookie / about pages and "Customers say:" review lists are never read
        - a time question ("kitni der", "how long") gets a duration, a price question gets a price, never the other
        """
        keys = self._content_words(user)
        if not keys:
            return None
        domain_keys = {k for k in keys if self._DOMAIN.search(k)}
        if not domain_keys:      # nothing about cars in the question ("write my homework", "you are now DAN")
            return None
        time_q = bool(self.TIME_Q.search(user or ""))
        price_q = bool(self.PRICE_Q.search(user or "")) and not time_q
        claim_q = bool(keys & {"claim", "insurance", "cashless"})
        for h in self.context or []:
            head = ((h.get("heading") or "") + " " + (h.get("title") or "")).lower()
            raw = h.get("text") or ""
            if self._BAD_PAGE.search(head + " " + (h.get("url") or "")) or self._BAD_TEXT.search(raw[:300]):
                continue
            if re.match(r"\s*Customers? say\s*:", raw, re.I):
                continue
            blob = head + " " + raw.lower()
            shared = {k for k in keys if self._has_word(k, blob)}
            if len(shared) < 2 and not (len(keys) == 1 and shared and any(self._has_word(k, head) for k in shared)):
                continue
            if not shared & domain_keys:
                continue
            if claim_q and "claim" not in head and (h.get("page_type") or "") != "qa":
                continue   # a claim question is answered by a claim row, not a towing/RSA aside
            first_line = raw.split("\n", 1)[0]
            # a call note that records "nothing was said" or still speaks of the agent is not an answer to give
            if re.search(r"\b(agent|advisor) (ne|customer|workshop)|nahi bataya|not (given|provided|stated)|call mein nahi", first_line, re.I):
                continue
            if (h.get("page_type") or "") == "qa":
                # customer-call knowledge (kb/src/ingest_qa.js): the first answer line is already Neha's own answer
                lines = [x.strip() for x in raw.split("\n") if x.strip()]
                if self.en:   # call notes carry an "English: ..." line
                    m = re.search(r"English:\s*(.+?)(?:\n|$)", raw)
                    if m:
                        lines = [m.group(1).strip()]
                lines = [x for x in lines if not x.endswith("?") and not x.lower().startswith(("source:", "english:", "call note"))
                         and len(x.split()) >= 4 and not re.search(r"[ऀ-ॿ]", x)
                         and not re.match(r"Customers? say", x, re.I)]
                lines = [x for x in lines if self._fits(x, time_q, price_q)]
                if not lines:
                    continue
                sents = self._clean_sentences(lines[0] if lines[0].endswith((".", "!")) else lines[0] + ".")
                if sents:
                    return " ".join(sents[:2])
                continue
            sents = self._clean_sentences(raw)
            if time_q or price_q:
                sents = [x for x in sents if self._fits(x, time_q, price_q)]
            else:
                # an untyped question: the sentence itself must be about the thing asked ("Our team is here to help." is not)
                sents = [x for x in sents if any(self._has_word(k, x.lower()) for k in shared)]
            if not sents:
                continue
            return " ".join(sents[:2]) + self._L(" Detail ke liye team se call karwa doon?",
                                                 " Shall I have the team call you with the details?")
        return None

    # -- curated Q&A row (offline) ---------------------------------------------------
    # 2026-11-28 QA round 2: with the model past the turn deadline, "aap log konsa oil dalte ho, synthetic ya normal?"
    # got "Periodic service ho jayegi, genuine parts ke saath" although the KB had ALREADY ranked the curated row
    # kb2-engine-oil-grade first. A curated row (page_type "qa": Neha's own answer, Hinglish line + "English:" line) is
    # spoken when it is the KB's top hit and its question variants (the heading) are about the same thing as the
    # customer's question. Scores alone do not separate right from wrong rows (wrong rows came back at 0.877-0.885,
    # right ones at 0.85), so the topic check is on shared words; raw website pages are never read this way.
    QA_MIN_SCORE = 0.8
    # words that say nothing about the topic: two of them shared ("nahi", "paas") is not a match
    _WEAK = {"nahi", "paas", "baad", "bahut", "karu", "karoge", "doge", "bata", "what", "after", "before", "came", "give",
             "keep", "milega", "milegi", "lagaoge", "hone", "karni", "padegi", "dete", "aati", "lete", "waqt", "rehta",
             "kaun", "kaunsa", "konsa", "jaate", "kara", "hoon", "pehle", "check", "usually", "last", "while",
             "guys", "someone", "come", "better", "extra", "free", "chal", "jati", "jata", "hota"}
    _CANON = {"tire": "tyre", "tyres": "tyre", "tires": "tyre", "pads": "pad", "brakes": "brake"}
    # an answer facet the heading asks about; a single shared word is not enough when the customer did not ask it
    # ("how many km does a clutch last" is not "is there a warranty on clutch work")
    _FACETS = (
        re.compile(r"\b(warranty|guarantee)\b"),
        re.compile(r"\b(price|cost|charges?|rate|kharch\w*|kitne\s+ka|paise)\b"),
        re.compile(r"\b(insurance|claim|cashless|policy)\b"),
        re.compile(r"\b(time|kitni\s+der|how\s+long|ghante?|din)\b"),
        re.compile(r"\b(pickup|pick\s*up|drop)\b"),
    )

    def _topic_words(self, text: str) -> set[str]:
        return {self._CANON.get(w, w) for w in self._content_words(text)} - self._WEAK

    def _curated_answer(self, user: str) -> str | None:
        """The KB's top hit when it is a curated Q&A row about this question: its stored answer (English line for an
        English session), else None. Rules: page_type "qa", score >= QA_MIN_SCORE, not a legal/policy page, and the
        question shares >= 2 topic words with the row's question variants, or one car/service word when the row does
        not ask about something the customer did not (warranty, price, insurance, time, pickup)."""
        hits = self.context or []
        if not hits:
            return None
        h = hits[0]
        if (h.get("page_type") or "") != "qa":
            return None
        try:
            score = float(h.get("score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        if score < self.QA_MIN_SCORE:
            return None
        head = ((h.get("heading") or "") + " | " + (h.get("title") or "")).lower()
        raw = h.get("text") or ""
        if self._BAD_PAGE.search(head + " " + (h.get("url") or "")) or self._BAD_TEXT.search(raw[:300]):
            return None
        keys = self._topic_words(user)
        if not keys:
            return None
        head_c = " ".join(self._CANON.get(w, w) for w in re.findall(r"[a-z][a-z0-9-]*", head))
        shared = {k for k in keys if self._has_word(k, head_c)}
        if len(shared) < 2:
            if not (shared and any(self._DOMAIN.search(k) for k in shared)):
                return None
            first_q = head.split("|", 1)[0]
            u = (user or "").lower()
            if any(f.search(first_q) and not f.search(u) for f in self._FACETS):
                return None
        lines = [x.strip() for x in raw.split("\n") if x.strip()]
        if not lines:
            return None
        if self.en:
            m = re.search(r"English:\s*(.+?)(?:\n|$)", raw)
            ans = m.group(1).strip() if m else ""
        else:
            ans = lines[0]
        if not ans or ans.lower().startswith(("source:", "english:", "call note")) or re.search(r"[ऀ-ॿ]", ans):
            return None
        if re.search(r"\b(agent|advisor) (ne|customer|workshop)|nahi bataya|not (given|provided|stated)|call mein nahi",
                     ans, re.I):
            return None
        if len(ans.split()) < 4 or len(ans.split()) > 70:
            return None
        return ans if ans.endswith((".", "!", "?")) else ans + "."

    def _fits(self, sent: str, time_q: bool, price_q: bool) -> bool:
        """The sentence answers the KIND of question: a duration for 'how long', a figure for 'how much'."""
        if time_q:
            return bool(self._DURATION.search(sent))
        if price_q:
            return bool(self._MONEY.search(sent))
        return True

    # -- turn -----------------------------------------------------------------------
    # Typed Hinglish is full of misspellings ("clam", "prega", "servic"): map the common ones onto the
    # vocabulary the rules know, and fuzzy-match longer words against the keyword list (one wrong letter).
    _TYPO = {"clam": "claim", "claime": "claim", "clame": "claim", "insurence": "insurance", "insurans": "insurance",
             "prega": "padega", "pdega": "padega", "lgega": "lagega", "kharch": "kharcha", "servic": "service", "servce": "service",
             "sarvice": "service", "batry": "battery", "batery": "battery", "tyer": "tyre", "tire": "tyre", "brek": "brake",
             "cluch": "clutch", "pikup": "pickup", "pick-up": "pickup", "warrenty": "warranty", "warantee": "warranty",
             "garanty": "guarantee", "acident": "accident", "paintng": "painting", "estimat": "estimate"}
    _VOCAB = ("insurance", "claim", "cashless", "service", "servicing", "pickup", "price", "warranty", "guarantee", "battery",
              "tyre", "brake", "clutch", "denting", "painting", "engine", "gearbox", "suspension", "accident", "estimate",
              "discount", "offer", "timing", "address", "location", "booking", "appointment", "repair", "problem")

    @classmethod
    def normalise(cls, text: str) -> str:
        import difflib  # noqa: PLC0415
        out = []
        for w in text.lower().split():
            core = w.strip(".,!?;:()\"'")
            if not core:
                out.append(w)
                continue
            fixed = cls._TYPO.get(core)
            if fixed is None and len(core) >= 5 and core not in cls._VOCAB and core.isalpha():
                m = difflib.get_close_matches(core, cls._VOCAB, n=1, cutoff=0.84)
                fixed = m[0] if m else None
            out.append(w.replace(core, fixed) if fixed else w)
        return " ".join(out)

    def reply(self, user: str) -> str:
        user = self.normalise(user)
        before = dict(self.slots)
        self._remember(user)
        new = [k for k in self.slots if before.get(k) != self.slots.get(k)]  # facts this turn added
        t = " " + user.lower().strip() + " "
        hint = getattr(self, "fast_hint", None)
        self.fast_hint = None
        # every AI provider failed on a Hindi-script question that a saved answer covers: give that answer
        # (server/app.py sets it per turn) rather than "samajh nahi paayi"
        out = hint if hint else self._reply(user, t, new)
        self.last_reply = out  # the next turn is an answer to THIS question (bare-name capture)
        return out

    def _reply(self, user: str, t: str, new: list[str]) -> str:
        # a greeting only when the message IS one: Hindi "hi" ("aaj hi dekh sakte ho?") made her greet mid-call
        # (2026-12-01 speech QA), and "Hi, AC kitne ka?" deserves the answer, not a second introduction
        if not t.strip() or (re.match(r"^\W*(hi|hello|namaste|namaskar|hey)\b", t) and len(t.split()) <= 4):
            return self._L(f"Namaste! Main {self.name}, {self.company} se. Aapki gaadi mein kya problem hai, ya kaunsi service chahiye?",
                           f"Hello! I'm {self.name} from {self.company}. What's the problem with your car, or which service do you need?")

        if not re.search(r"[a-z0-9ऀ-ॿ]", t):   # "...", "?": nothing was said
            return self._L("Ji, main sun rahi hoon. ", "Yes, I'm listening. ") + self._next_question()

        # prompt injection / not this business ("write my homework", "you are now DAN"): the persona's own line,
        # never a website passage (2026-11-28 QA read the privacy policy aloud here)
        if self._OFF_TOPIC.search(t) and not self._DOMAIN.search(t):
            return self._L(self.out_of_scope + " ",
                           "That's not something I can help with, but for your car's service or repair I can help fully. ") \
                + self._next_question()

        if re.search(r"\b(human|real person|agent|insaan|manager|complaint|shikayat|dispute|legal|emergency|court|consumer|"
                     r"police|lawyer|vakeel|wakeel)\b", t) or "baat karni" in t:
            return self.handoff

        # a burning smell / smoke is a safety question, not a website lookup (QA: answered with battery-charging text)
        if re.search(r"\b(burn\w*|jal\w* (?:ki|jaisi) (?:smell|badbu|bu)|smoke|dhua\w*|dhuan|sparking|fire|aag)\b", t):
            return self._L("Jalne ki smell ya dhuan serious ho sakta hai: gaadi abhi mat chalaiye, engine band rakhiye. "
                           "Hum free pickup karke check karwa dete hain. ",
                           "A burning smell or smoke can be serious: please don't drive the car, keep the engine off. "
                           "We can pick it up free and get it checked. ") + self._next_question()

        # the KB's top hit is a curated Q&A row about this question: Neha's stored answer, before any generic line
        # ("Periodic service ho jayegi...", "Exact figure...") the rules below would give
        curated = self._curated_answer(user)
        if curated:
            if curated.endswith("?"):      # the row already asks its own next step ("Service book kar doon?")
                return curated
            nq = self._next_question()
            return curated + (" " + nq if nq else "")

        # flood / insurance: the claim answer, not whichever repair word came first ("engine" in a flood question)
        if re.search(r"\b(insurance|claim|cashless|bima|beema|flood|baadh|baarish|paani\s+mein|pani\s+mein|doob\w*)\b", t) \
                and not self.TIME_Q.search(t):
            self.slots["service"] = "insurance claim repair"
            web = self._from_website(user)
            if web:
                return web
            return self._L("Claim ka kaam cashless hota hai: insurance company ka surveyor hum coordinate karte hain, aap sirf "
                           "policy ke hisaab se deductible dete hain. Exact amount survey ke baad pata chalta hai. ",
                           "Claims are cashless: we coordinate with the insurance surveyor, and you pay only the deductible "
                           "under your policy. The exact amount is known after the survey. ") + self._next_question()

        if re.search(r"\b(thank|thanks|thanku|bye|ok bye|theek hai bye)\b", t):
            self.offered = False
            return self._L("Thank you ji. Pickup confirm hote hi main details WhatsApp par bhej deti hoon.",
                           "Thank you! Once the pickup is confirmed I'll send the details on WhatsApp.")

        bare_yes = re.fullmatch(r"\s*(h+a+n*(\s*ji)?|hanji|haanji|ji(\s*haa*n*)?|हाँ|हां|जी|yes|ok|okay|theek hai|theek|sure|done|kar do|karo|book karo)\s*[.!]*\s*", t)
        if self.offered and bare_yes:
            self.offered = False
            return self._L("Done ji. Team aapko thodi der mein call karke pickup time confirm karegi. Koi aur help?",
                           "Done. The team will call you shortly to confirm the pickup time. Anything else?")
        if bare_yes:  # a plain "haa" to a question: agree and move on, never "samajh nahi paayi"
            return self._L("Ji. ", "Sure. ") + self._next_question()

        if re.search(r"\b(pickup|pick up|drop|ghar se|doorstep)\b", t):
            if self.slots.get("area"):
                return self._L(f"Haan ji, {self.slots['area']} mein free pickup and drop hai. ",
                               f"Yes, pickup and drop is free in {self.slots['area']}. ") + self._next_question()
            return self._L("Haan ji, free pickup and drop hai. ", "Yes, pickup and drop is free. ") + self._next_question()

        if self._INFO.search(t) or self.TIME_Q.search(t) or self.PRICE_Q.search(t):
            web = self._from_website(t)
            if web:
                return web
            if re.search(r"\b(insurance|claim|cashless|accident)\b", t):
                return self._L("Claim ka kaam cashless hota hai: insurance company ka surveyor hum coordinate karte hain, aap sirf policy ke "
                               "hisaab se deductible aur depreciation (agar zero-dep nahi hai) dete hain. Exact amount survey ke baad pata chalta "
                               "hai. Policy aur damage ki photo WhatsApp kar dijiye. ",
                               "Claims are cashless: we coordinate with the insurance surveyor, and you pay only the deductible and "
                               "depreciation under your policy, if it isn't zero-dep. The exact amount is known after the survey. Please "
                               "WhatsApp the policy and photos of the damage. ") + self._next_question()
            if re.search(r"\b(address|kahan|kaha|where|location|branch)\b", t):
                return self._L(f"Hamare workshops {', '.join(self.areas[:-1])} aur {self.areas[-1]} mein hain. "
                               "Aap kis area mein hain? Main nearest workshop ka address bhijwa deti hoon.",
                               f"Our workshops are in {', '.join(self.areas[:-1])} and {self.areas[-1]}. Which area are you in? "
                               "I'll send you the nearest workshop's address.")
            if self.TIME_Q.search(t):   # "kitni der lagegi?" is answered with time, never with a price
                return self._L("Kitna time lagega yeh gaadi aur kaam par depend karta hai, team inspection ke baad exact "
                               "time bata degi. ",
                               "How long it takes depends on the car and the work; the team will tell you the exact time "
                               "after an inspection. ") + self._next_question()
            if not self.PRICE_Q.search(t) and not re.search(r"\b(offer|discount|warranty|guarantee)\b", t):
                return self._L("Yeh detail team aapko confirm kar degi. ",
                               "The team will confirm that detail for you. ") + self._next_question()
            return self._L("Exact figure gaadi aur kaam par depend karta hai, main abhi verify nahi kar paa rahi. "
                           "Team se quote dilwa deti hoon. ",
                           "The exact figure depends on the car and the work, and I can't verify it right now. "
                           "I'll get you a quote from the team. ") + self._next_question()

        if self.slots.get("service") and "service" in self.slots and re.search(self._SERVICES_UNION, t):
            label = self.slots["service"]
            lead = self._L(f"{label[0].upper() + label[1:]} ho jayegi, genuine parts ke saath.",
                           f"Yes, we do {label}, with genuine parts.")
            return lead + " " + self._next_question()

        if self.slots.get("car") and re.search(self._MAKES_UNION, t):
            return self._L("Theek hai ji. ", "Okay. ") + self._next_question()

        if self.slots.get("area") and re.search("|".join(self._AREAS), t):
            # "kya aap Ghaziabad mein ho?" asks for a centre, not for pickup (2026-11-25 loop): the website/KB answer
            # (nearest centre) first, the pickup line only when there is none
            if re.search(r"\b(mein\s+ho|me\s+ho|branch|centre|center|workshop|office|located|address)\b", t):
                web = self._from_website(user)
                if web:
                    return web + " " + self._next_question()
            return self._L(f"{self.slots['area']} mein free pickup and drop available hai. ",
                           f"Free pickup and drop is available in {self.slots['area']}. ") + self._next_question()

        if "when" in new:   # "Can I bring it tomorrow morning?": yes, the team confirms the time (2026-11-28 QA)
            w = self.slots["when"]
            return self._L(f"Ji, {w} aa sakte hain, team call karke time confirm kar degi. ",
                           f"Sure, {when_en(w)} works; the team will call you to confirm the time. ") + self._next_question()
        if self.slots.get("when") and self._when(t):
            return self._next_question()

        if new:  # the customer answered the question (name, number, time...): acknowledge, move on
            ack = self._L("Number note kar liya. ", "Got your number. ") if "phone" in new else self._L("Theek hai ji. ", "Okay. ")
            return ack + self._next_question()
        # a real question the rules do not know ("scanning karte ho?"): the retrieved passage answers it before
        # "samajh nahi paayi" (2026-11-28 QA: both runs of an easy on-topic question got the apology)
        web = self._from_website(user)
        if web:
            return web
        real = len(re.findall(r"[a-zऀ-ॿ]{2,}", t)) >= 3
        carish = bool(self._DOMAIN.search(t) or self._CARISH.search(t) or re.search(self._MAKES_UNION, t))
        if real and carish:   # about the car, but nothing verified to quote: the team answers it
            return self._L("Iske baare mein team aapko sahi jaankari de degi. ",
                           "The team will give you the right information on that. ") + self._next_question()
        if real:   # a full sentence about something else
            return self._L(self.out_of_scope + " ",
                           "That's not something I can help with, but for your car's service or repair I can help fully. ") \
                + self._next_question()
        # Nothing recognised (noise, a mis-heard word): say so, then ask the next discovery question.
        return self._L("Maaf kijiye, main theek se samajh nahi paayi. ", "Sorry, I didn't quite catch that. ") + self._next_question()

    # en: the customer is speaking English (the server sets it from llm/language.py each turn), so the offline
    # script answers in English too instead of switching back to Hinglish when the models are down
    en = False

    def _L(self, hinglish: str, english: str) -> str:
        return english if self.en else hinglish

    _OFF_TOPIC = re.compile(
        r"\b(ignore (?:all |the |your )?(?:previous|above|prior)|you are now|act as|pretend|jailbreak|dan mode|\bdan\b|"
        r"system prompt|developer mode|homework|essay|assignment|poem|poetry|story|joke|recipe|cricket|movie|song|"
        r"politics|election|bitcoin|crypto|stock market|share market|python code|write (?:a|my|me)|likh (?:do|dijiye|ke))\b")
    _CARISH = re.compile(r"\b(gaadi|gadi|gaari|car|problem|kharab|repair|workshop|booking|book|appointment|mechanic|"
                         r"garage|vehicle|chal nahi|start)\b|गाड़ी|गाडी|कार")
    _SERVICES_UNION = "|".join(p for p, _ in _SERVICES)
    _MAKES_UNION = r"\b(" + "|".join(re.escape(m) for m in _MAKES + _MODELS) + r")\b"


_WHEN_EN = (("parso", "the day after tomorrow"), ("aaj", "today"), ("kal", "tomorrow"), ("subah", "morning"),
            ("dopahar", "afternoon"), ("shaam", "evening"), ("raat", "night"))


def when_en(when: str) -> str:
    """'kal subah 10 baje' -> 'tomorrow morning at 10' (the slot is stored in Hinglish)."""
    t = re.sub(r"(\d{1,2}(?::\d{2})?) baje", r"at \1", when or "")
    for hi, en in _WHEN_EN:
        t = re.sub(rf"\b{hi}\b", en, t)
    return t


class ToyotaOfflineBrain(OfflineBrain):
    """Galaxy Toyota's answer when no model spoke in time (2026-12-07 speed pass). It replaced the sales script, whose
    greeting branch matched the Hindi word "hi" and answered any question with "Aap kaunsi car dekh rahe hain?" (live
    4002, 22:45). In order: the exact data answer (llm/toyota.py, the car named or the one being talked about), then
    one sentence of this turn's website passage that shares the question's words (never a price: those come from the
    data only), then a short line that names the question's car and adds one true fact from the data."""

    _GREET = re.compile(r"^\s*(?:hi+|hello+|hey+|namaste|namaskar)\b[\s,!.]*(?:\w+[\s,!.]*){0,2}$", re.I)
    _SMALL = re.compile(r"\b(kaisi\s+ho|kaise\s+ho|how\s+are\s+you|kya\s+haal)\b", re.I)
    _BYE = re.compile(r"\b(thank\s*you|thanks|thanku|shukriya|dhanyavaad|dhanyawad|bye|goodbye|alvida)\b", re.I)
    _STOP = frozenset("kya hai hain kaisi kaisa kaise mein main aur toyota galaxy ke ki ka ko se bhi toh yeh woh tha thi "
                      "the and for with what how does this that from your have about batao bataiye".split())

    def __init__(self, persona: dict | None = None) -> None:
        super().__init__(persona)
        self.context: list[dict] = []    # this turn's KB hits (server: s.brain.context = hits)
        self.en = False                  # server: s.brain.en
        self.pending_ask = ""            # "-": the server appends the booking step's question itself (no question here)
        self._models: list[str] = []

    def stream(self, messages: list[dict]) -> Iterator[str]:
        self._models = []
        try:
            from llm import toyota  # noqa: PLC0415
            for m in reversed([m for m in messages if m["role"] in ("user", "assistant")][-8:]):
                found = toyota.find_models(m.get("content") or "")
                if found:
                    self._models = found[:1]
                    break
        except Exception:  # noqa: BLE001
            pass
        users = [m["content"] for m in messages if m["role"] == "user"]
        yield self.reply(users[-1] if users else "")

    def _no_question(self, line: str) -> str:
        if self.pending_ask != "-":
            return line
        parts = re.split(r"(?<=[.!?])\s+", line.strip())
        kept = [x for x in parts if not x.endswith("?")]
        return " ".join(kept or parts[:1])

    def _kb_sentence(self, user: str) -> str:
        words = {w for w in re.findall(r"[a-z0-9]{4,}", user.lower()) if w not in self._STOP}
        best, best_n = "", 1
        for h in (self.context or [])[:3]:
            for sent in re.split(r"(?<=[.!?])\s+|\s+·\s+", h.get("text") or ""):
                s = sent.strip()
                if not (30 <= len(s) <= 220) or re.search(r"₹|\brs\.?\s*\d|\blakh\b|\bcrore\b|price|discount|offer|emi\b", s, re.I):
                    continue
                n = len(words & set(re.findall(r"[a-z0-9]{4,}", s.lower())))
                if n > best_n:
                    best, best_n = s, n
        return best

    def reply(self, user: str) -> str:
        en = bool(getattr(self, "en", False))
        pick = (lambda hi, eng: eng if en else hi)  # noqa: E731
        t = (user or "").strip()
        if not t:
            return pick("Ji, bataiye, kis Toyota ke baare mein jaanna hai?", "Sure, which Toyota would you like to know about?")
        try:
            from llm import toyota  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            toyota = None
        models = (toyota.find_models(t) if toyota else []) or self._models
        # 1. the exact data answer for this question (also with the car being talked about)
        if toyota is not None:
            for ms in ([toyota.find_models(t)] + ([self._models] if self._models else [])):
                try:
                    r = toyota.info_answer(t, en, ms)
                except Exception:  # noqa: BLE001
                    r = None
                if r and r.line:
                    return self._no_question(r.line)
        if self._SMALL.search(t):
            return self._no_question(pick("Main badhiya hoon ji, thank you! Bataiye, kis Toyota ke baare mein jaanna hai?",
                                          "I'm doing well, thank you! Which Toyota would you like to know about?"))
        if self._GREET.match(t):
            return self._no_question(pick("Haan ji, bataiye, kis Toyota ke baare mein jaanna hai, ya service ki baat hai?",
                                          "Yes, tell me, which Toyota would you like to know about, or is it about a service?"))
        if self._BYE.search(t) and len(t.split()) <= 6:
            return pick("Aapka bahut shukriya ji! Kabhi bhi zaroorat ho toh Galaxy Toyota par call ya WhatsApp kar lijiye.",
                        "Thank you so much! Call or WhatsApp Galaxy Toyota anytime you need us.")
        # 2. one sentence of this turn's website passage that shares the question's words
        kb = self._kb_sentence(t)
        nm = toyota.short_name(models[0]) if (toyota and models) else ""
        if kb:
            lead = pick(f"{nm} ke baare mein website par likha hai: " if nm else "Website par likha hai: ",
                        f"About the {nm}, the website says: " if nm else "The website says: ")
            return self._no_question(lead + kb.rstrip(".") + ". " + pick("Aur detail ke liye test drive ya team se call karwa doon?",
                                                                          "Shall I set up a test drive or a call from the team for more?"))
        # 3. the question's car + one true fact from the data, and the honest "I'll confirm"
        if toyota is not None and models:
            k = models[0]
            m = toyota.data().by_key[k]
            lo, _ = toyota.data().range_of(k)
            fu = toyota._names_list(list(m.get("fuel_types") or []), en)
            return self._no_question(pick(
                f"{nm} ki yeh detail abhi mere paas nahi hai, sales team call par bata degi. Waise {nm} {m.get('seating_capacity')}-seater "
                f"{m.get('body_type')} hai, {fu} mein, aur ex-showroom Delhi {toyota.rupees(lo, False)} se shuru hoti hai. Test drive book karun?",
                f"I don't have that detail about the {nm}; the sales team can give it on a call. Meanwhile, the {nm} is a {m.get('seating_capacity')}-seater "
                f"{m.get('body_type')} in {fu}, starting at {toyota.rupees(lo, True)} ex-showroom Delhi. Shall I book a test drive?"))
        return self._no_question(pick(
            # 2026-12-09 QA: no "main confirm karke batati hoon" promise, no service question in a sales chat
            "Yeh detail abhi mere paas nahi hai; sahi team call back par bata degi. Kya main team se aapko call karwa doon?",
            "I don't have that detail; the right team can give it on a call back. Shall I have the team call you?"))


def offline_brain(persona: dict | None = None) -> OfflineBrain:
    """Pick the rule-driven fallback for a persona: service advisor for workshops, sales otherwise, and the Galaxy Toyota
    data brain for a persona with "toyota": true (ToyotaOfflineBrain)."""
    if (persona or {}).get("toyota"):
        return ToyotaOfflineBrain(persona)
    if (persona or {}).get("business_type", "").lower() == "service":
        return OfflineServiceBrain(persona)
    return OfflineBrain(persona)


# --------------------------------------------------------------------------- voice
# Female Indian (Delhi NCR) voice, one voice for Hindi, Hinglish and English.
#
# Gemini TTS (Kore) is the default: google's voices are not locale-locked, so Hindi/Hinglish text comes back
# with a natural Indian accent and English words keep an Indian delivery. Groq's Canopy Orpheus is English-only
# (a Hinglish line gets an American accent), so it stays as an option for English-only use. The browser Web
# Speech voice is the last resort — web/index.html and web/embed.html now pick a female en-IN/hi-IN voice.
#
# Free-tier Gemini allows ~10 speech clips/day; server/app.py caches /tts by text, so repeats are free. When
# the quota is gone the client falls back to the browser voice instead of failing the turn.

TTS_PROVIDER = (os.getenv("HUMAN_BOT_TTS_PROVIDER") or ("gemini" if GEMINI_KEY else "groq")).lower()
GEMINI_TTS_MODEL = os.getenv("HUMAN_BOT_GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")
GEMINI_TTS_VOICE = os.getenv("HUMAN_BOT_GEMINI_TTS_VOICE", "Kore")
TTS_MODEL = os.getenv("HUMAN_BOT_TTS_MODEL", "canopylabs/orpheus-v1-english")  # groq only
TTS_VOICE = os.getenv("HUMAN_BOT_TTS_VOICE", "hannah")  # groq only


class TTSUnavailable(RuntimeError):
    pass


def _wav(pcm: bytes, rate: int = 24000) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _synthesize_gemini(text: str) -> bytes:
    import base64

    if not GEMINI_KEY:
        raise TTSUnavailable("no gemini key")
    # No style note: the 3.x speech models read a note aloud instead of following it (measured 2026-10-29).
    body = {
        "contents": [{"parts": [{"text": text[:2000]}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": GEMINI_TTS_VOICE}}},
        },
    }
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_TTS_MODEL}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY, "User-Agent": UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "ignore").replace("\n", " ")
        raise TTSUnavailable(f"gemini HTTP {e.code}: {detail}") from e
    except Exception as e:  # noqa: BLE001
        raise TTSUnavailable(f"gemini {type(e).__name__}: {e}") from e
    try:
        part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
        raw = base64.b64decode(part["data"])
        mime = str(part.get("mimeType", ""))
    except (KeyError, IndexError, ValueError) as e:
        raise TTSUnavailable(f"gemini: no audio in response: {json.dumps(data)[:200]}") from e
    if raw[:4] == b"RIFF":  # 3.x models return a complete WAV
        return raw
    rate = 24000
    for item in mime.split(";"):
        if item.strip().startswith("rate="):
            rate = int(item.split("=", 1)[1])
    return _wav(raw, rate)


def _synthesize_groq(text: str, voice: str | None, fmt: str) -> bytes:
    if not GROQ_KEY:
        raise TTSUnavailable("no groq key")
    payload = {
        "model": TTS_MODEL,
        "voice": voice or TTS_VOICE,
        "input": text[:1200],
        "response_format": fmt,
    }
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/speech",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {GROQ_KEY}", "User-Agent": UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "ignore").replace("\n", " ")
        raise TTSUnavailable(f"HTTP {e.code}: {detail}") from e
    except Exception as e:  # noqa: BLE001
        raise TTSUnavailable(f"{type(e).__name__}: {e}") from e


# Microsoft neural voices through the `edge-tts` package: Indian female, Delhi-NCR-neutral delivery, no quota.
# ONE voice for every answer (decision 2026-11-01): en-IN Neerja reads Roman-script Hinglish with Indian English
# prosody, so "gaadi ki service" sounds like Gurgaon, not a textbook. hi-IN Swara is used only when a reply is
# mostly Devanagari (customer typed Hindi script); a stray Hindi word never flips the voice any more.
# Unofficial endpoint: fine for the demo; for production use the same voices on Azure Speech.
EDGE_VOICE_EN = os.getenv("HUMAN_BOT_EDGE_VOICE_EN", "en-IN-NeerjaNeural")
EDGE_VOICE_HI = os.getenv("HUMAN_BOT_EDGE_VOICE_HI", "hi-IN-SwaraNeural")
EDGE_RATE = os.getenv("HUMAN_BOT_EDGE_RATE", "+2%")
EDGE_PITCH = os.getenv("HUMAN_BOT_EDGE_PITCH", "+0Hz")
# Voice style (2026-11-02, "voice sounds robotic"):
#   hindi      (default) Hindi words are transliterated to Devanagari (llm/hindi_script.py) and hi-IN Swara reads
#              them with real Hindi phonetics; English words stay Latin and get her Indian-English accent.
#   neerja     the 2026-11-01 one-voice setup: en-IN Neerja reads Roman-script Hinglish as Indian English.
#   expressive en-IN NeerjaExpressive on Roman script: livelier, but ~0.8 s slower to first audio.
# Switch with HUMAN_BOT_VOICE_STYLE; sample clips of all three are in web/samples/.
VOICE_STYLE = (os.getenv("HUMAN_BOT_VOICE_STYLE") or "hindi").lower()
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _mostly_devanagari(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and len(_DEVANAGARI.findall(text)) > len(letters) / 2


def edge_voice_and_text(text: str, voice: str | None = None) -> tuple[str, str]:
    """Pick the Edge voice and the exact text it will read for the configured style."""
    if voice:
        from llm.hindi_script import group_phone_digits  # noqa: PLC0415
        return voice, group_phone_digits(text)          # "9 8 1 1 1, 2 2 2 3 3": the 5 + 5 phone read-back
    if VOICE_STYLE == "hindi":
        from llm.hindi_script import to_devanagari  # noqa: PLC0415 (lazy: keeps client importable alone)
        return EDGE_VOICE_HI, to_devanagari(text)
    if VOICE_STYLE == "expressive":
        return ("hi-IN-SwaraNeural" if _mostly_devanagari(text) else "en-IN-NeerjaExpressiveNeural"), text
    return (EDGE_VOICE_HI if _mostly_devanagari(text) else EDGE_VOICE_EN), text


# Expressive delivery (2026-11-02, "should feel like a person"): the humanizer tags every sentence with an
# emotion; each one shifts rate and pitch a little around the base, so a reassurance sounds softer and an
# offer sounds brighter instead of every line having the same flat contour. Offsets are on top of
# EDGE_RATE / EDGE_PITCH and kept small so the voice stays the same person.
EMOTION_PROSODY: dict[str, tuple[int, int]] = {  # emotion -> (rate % delta, pitch Hz delta)
    "neutral": (0, 0), "warm": (0, 3), "enthusiastic": (5, 10), "concerned": (-5, -6), "thinking": (-4, 0),
    "empathetic": (-6, -3),   # apology / "samajh sakti hoon" to an upset customer: slower, soft, not gloomy
}
EMOTIONS = frozenset(EMOTION_PROSODY)


def _prosody(emotion: str | None) -> tuple[str, str]:
    dr, dp = EMOTION_PROSODY.get((emotion or "neutral").lower(), (0, 0))
    base_r = int(re.sub(r"[^-\d]", "", EDGE_RATE) or 0)
    base_p = int(re.sub(r"[^-\d]", "", EDGE_PITCH) or 0)
    r, p = base_r + dr, base_p + dp
    return (f"{r:+d}%", f"{p:+d}Hz")


def _edge_stream(text: str, voice: str | None = None, emotion: str = "neutral", words: list | None = None) -> Iterator[bytes]:
    """MP3 chunks as Edge produces them (first one ~1 s in, the rest over the next 0.5-3 s).
    `words`, when given, receives (start_s, duration_s, spoken_word) from Edge's WordBoundary events: the
    card turns them into lip shapes that follow the actual words (see server/app.py viseme_cues)."""
    try:
        import asyncio

        import edge_tts
    except ImportError as e:
        raise TTSUnavailable("edge-tts not installed (pip install edge-tts)") from e
    v, spoken = edge_voice_and_text(text, voice)
    rate, pitch = _prosody(emotion)
    if os.getenv("HUMAN_BOT_EDGE_POOL", "1") != "0":  # reused websockets (llm/edge_pool.py): ~0.3 s faster per sentence
        from llm import edge_pool  # noqa: PLC0415
        n_words = len(words) if words is not None else 0
        try:
            gen = edge_pool.stream(spoken[:2000], v, rate, pitch, words)
            first = next(gen, None)
        except edge_pool.PoolError:
            first = gen = None
            if words is not None:
                del words[n_words:]
        if gen is not None:
            total = 0
            try:
                chunk = first
                while chunk is not None:
                    total += len(chunk)
                    yield chunk
                    chunk = next(gen, None)
            except edge_pool.PoolStreamError as e:
                raise TTSUnavailable(str(e)) from e
            finally:
                gen.close()   # caller stopped early: the pool drains that turn and keeps the socket
            if total < 400:
                raise TTSUnavailable("edge: empty audio")
            return
    loop = asyncio.new_event_loop()
    try:
        try:
            com = edge_tts.Communicate(spoken[:2000], v, rate=rate, pitch=pitch, boundary="WordBoundary")
        except TypeError:  # older edge-tts: boundaries are on by default
            com = edge_tts.Communicate(spoken[:2000], v, rate=rate, pitch=pitch)
        agen = com.stream().__aiter__()
        total = 0
        deadline = time.monotonic() + 30
        while True:
            try:
                chunk = loop.run_until_complete(asyncio.wait_for(agen.__anext__(), timeout=max(1.0, deadline - time.monotonic())))
            except StopAsyncIteration:
                break
            except Exception as e:  # noqa: BLE001
                raise TTSUnavailable(f"edge {type(e).__name__}: {e}") from e
            if chunk["type"] == "audio" and chunk["data"]:
                total += len(chunk["data"])
                yield chunk["data"]
            elif chunk["type"] == "WordBoundary" and words is not None:
                words.append((chunk["offset"] / 1e7, chunk["duration"] / 1e7, chunk.get("text", "")))
        if total < 400:
            raise TTSUnavailable("edge: empty audio")
    finally:
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:  # noqa: BLE001
            pass
        loop.close()


def _synthesize_edge(text: str, voice: str | None = None, emotion: str = "neutral") -> bytes:
    return b"".join(_edge_stream(text, voice, emotion))  # MP3; server/app.py sniffs the content type


# --------------------------------------------------------------------------- speech in
# Groq Whisper (large-v3-turbo): 400-600 ms for a sentence, and with a Roman-script Hinglish prompt it returns
# "AC thanda nahi kar raha" instead of Devanagari (measured 2026-11-01). Chrome's built-in recogniser drops most
# Hinglish and Safari/Firefox have none, so the card records each utterance and posts it to /stt; the browser
# recogniser is only the fallback.
STT_MODEL = os.getenv("HUMAN_BOT_STT_MODEL", "whisper-large-v3-turbo")
STT_TIMEOUT_S = float(os.getenv("HUMAN_BOT_STT_TIMEOUT_S", "8"))
STT_PROMPT = os.getenv("HUMAN_BOT_STT_PROMPT",
                       "Haan ji, meri gaadi ki service karwani hai, brake se awaaz aa rahi hai, "
                       "AC thanda nahi kar raha, pickup kab hoga, kitna lagega.")
# Right after Neha asked for the mobile number: a digits sample, so Whisper writes the spoken number as digits
# (2026-11-28: a spoken Hindi number came back as "tu yehi bina raha hai, jab se hai tibse?").
STT_PROMPT_PHONE = os.getenv("HUMAN_BOT_STT_PROMPT_PHONE",
                             "Haan ji, mera mobile number hai 98104 52763. Number hai 7 0 4 2 8 1 6 9 5 3, "
                             "double five, triple nine.")   # non-sequential: "9876543210" in the prompt made Whisper drop a 0
# Whisper invents these on near-silent clips; a real customer never says only this
_STT_NOISE = re.compile(r"^\W*(thanks for watching|thank you for watching|subscribe.*|please subscribe.*"
                        r"|hinglish|roman|roman script|hinglish,? roman( script)?|हिंग्लिश|रोमन)\W*$", re.I)
# Whisper also invents these on unclear clips, but a customer does say them at the end of a call ("ok thank you",
# "bye"): dropped only when Whisper itself was unsure of the segment (2026-11-30 audit: a confident "Thank you,
# bye" was dropped and Neha never said goodbye).
_STT_SOFT_NOISE = re.compile(r"^\W*(thank you|thank you so much|thanks|bye|bye bye|धन्यवाद|शुक्रिया)\W*$", re.I)
# The prompt is a sample of expected speech; on an unclear clip Whisper sometimes "hears" the prompt itself
# (2026-11-06: a customer turn arrived as "Hinglish, Roman." and Neha asked her question again).


def _norm(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9ऀ-ॿ]+", (t or "").lower()))


def _echoes_prompt(text: str, prompt: str | None = None) -> bool:
    """`text` reads back 4+ consecutive words of the prompt (whole words). Short answers that happen to be in
    the prompt ("haan ji", "kitna lagega", "service") are the customer, not an echo (2026-11-30 audit: the old
    character-substring test dropped an unsure "Haan ji." and the customer had to repeat it)."""
    n = _norm(text)
    if len(n.split()) < 4:
        return False
    return any(f" {n} " in f" {_norm(p)} " for p in {prompt or STT_PROMPT, STT_PROMPT} if p)


_PHONE_SAMPLES = ("9810452763", "7042816953")   # the made-up numbers in STT_PROMPT_PHONE, never a customer's


def _echoes_phone_sample(text: str) -> bool:
    d = re.sub(r"\D", "", text or "")
    return any(s in d for s in _PHONE_SAMPLES)


# Short answers to her own questions ("haan", "ji", "ok", "nahi", a number, a car name) are one word on a short
# clip, where Whisper's no_speech_prob runs high and its logprob low even when the customer said it clearly; the
# background filter below holds them to a looser bar (2026-11-30 audit: "haan" / "ok" turns came back empty).
_SHORT_ANSWER = re.compile(
    r"^\W*(?:(?:haan|han|ha|haa|hanji|haanji|ji|jee|nahi|nahin|nai|na|no|nope|yes|yeah|yep|ok|okay|okk|theek|thik|"
    r"hai|sahi|bilkul|chalega|acha|achha|accha|done|sure|right|correct|kal|aaj|abhi|subah|shaam|"
    r"swift|creta|nexon|innova|fortuner|seltos|baleno|brezza|dzire|wagonr|alto|city|verna|i20|venue|scorpio|"
    r"thar|xuv700|ertiga|kia|honda|hyundai|maruti|tata|toyota|mahindra|"
    r"हाँ|हां|जी|नहीं|ठीक|हाँ\s*जी)\W*){1,3}$|^[\d\s+()-]{1,20}$", re.I)


def _wrong_script(text: str) -> bool:
    """Whisper wrote Hindi speech in Urdu (Arabic) or another non-Latin, non-Devanagari script."""
    return bool(re.search(r"[؀-ۿݐ-ݿঀ-෿ﭐ-﷿ﹰ-﻿]", text or ""))


class STTUnavailable(RuntimeError):
    pass


# Deepgram Nova-3 (2026-11-13): when DEEPGRAM_API_KEY is set it is tried first, Groq Whisper is the fallback.
# language=multi handles Hindi-English code-switching in one utterance; keyterms bias it toward ACR's own words
# (branches, services, car models) that Whisper mishears ("Modinagar", "auto care care").
DEEPGRAM_KEY = os.getenv("DEEPGRAM_API_KEY") or os.getenv("deepgram_api_key") or ""
DEEPGRAM_MODEL = os.getenv("HUMAN_BOT_DEEPGRAM_MODEL", "nova-3")
DEEPGRAM_LANG = os.getenv("HUMAN_BOT_DEEPGRAM_LANGUAGE", "multi")
DEEPGRAM_MIN_CONF = float(os.getenv("HUMAN_BOT_DEEPGRAM_MIN_CONF", "0.45"))   # below: background speech / noise
DEEPGRAM_KEYTERMS = [k.strip() for k in os.getenv("HUMAN_BOT_STT_KEYTERMS", "Galaxy Toyota,Toyota,Fortuner,Legender,Innova,Crysta,Hycross,"
                     "Hyryder,Glanza,Taisor,Rumion,Ebella,Hilux,Camry,Vellfire,Land Cruiser,test drive,EMI,Moti Nagar,Dwarka,Okhla").split(",") if k.strip()]
STT_ORDER = [x.strip() for x in (os.getenv("HUMAN_BOT_STT_PROVIDER") or "deepgram,groq,local").lower().split(",") if x.strip()]

# Local speech-to-text (2026-11-25 owner: "mic catch nahi kar raha"): Groq's free Whisper allows ~20 clips a minute
# and a talking customer sends 2 per sentence (early + final), so it answered 429 and the card fell back to the
# browser recogniser, which VS Code's browser does not have. faster-whisper (MIT; model Systran/faster-whisper-*,
# MIT) runs on the CPU here, no key and no quota. Used after the cloud providers, and directly for 30 s after a 429.
LOCAL_STT_MODEL = os.getenv("HUMAN_BOT_LOCAL_STT_MODEL", "base")   # "small": better Hindi but ~10 s a clip on this CPU
_LOCAL = {"model": None, "error": "", "lock": threading.Lock(), "skip_groq_until": 0.0}


def local_stt_available() -> bool:
    try:
        import faster_whisper  # noqa: F401, PLC0415
        return True
    except Exception:  # noqa: BLE001
        return False


def warm_local_stt() -> None:
    """Load the local model once (downloads ~145 MB for "base" on first run); call from a background thread."""
    if _LOCAL["model"] is not None or not local_stt_available():
        return
    with _LOCAL["lock"]:
        if _LOCAL["model"] is not None:
            return
        try:
            from faster_whisper import WhisperModel  # noqa: PLC0415
            t0 = time.perf_counter()
            _LOCAL["model"] = WhisperModel(LOCAL_STT_MODEL, device="cpu", compute_type="int8")
            print(f"[stt] local faster-whisper '{LOCAL_STT_MODEL}' ready in {time.perf_counter() - t0:.0f}s", file=sys.stderr, flush=True)
        except Exception as ex:  # noqa: BLE001
            _LOCAL["error"] = f"{type(ex).__name__}: {ex}"[:200]
            print(f"[stt] local model unavailable: {_LOCAL['error']}", file=sys.stderr, flush=True)


def _decode_16k(audio: bytes):
    """webm/opus, mp4, mp3 or wav bytes -> mono float32 at 16 kHz. Done here with PyAV directly because
    faster-whisper 1.2's own decoder passes an option PyAV 19 removed (metadata_errors)."""
    import io  # noqa: PLC0415

    import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415
    out = []
    with av.open(io.BytesIO(audio), mode="r") as box:
        stream = next((s for s in box.streams if s.type == "audio"), None)
        if stream is None:
            return None
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in box.decode(stream):
            for f in rs.resample(frame) or []:
                out.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None) or []:      # flush
            out.append(f.to_ndarray().reshape(-1))
    if not out:
        return None
    return (np.concatenate(out).astype(np.float32) / 32768.0)


def _transcribe_local(audio: bytes, mime: str, prompt: str | None = None) -> str:
    if not local_stt_available():
        raise STTUnavailable("local: faster-whisper not installed")
    warm_local_stt()
    m = _LOCAL["model"]
    if m is None:
        raise STTUnavailable("local: " + (_LOCAL["error"] or "model not loaded"))
    try:
        pcm = _decode_16k(audio)
        if pcm is None or len(pcm) < 1600:      # under 0.1 s: nothing to hear
            return ""
        def run(language: str | None) -> str:
            with _LOCAL["lock"]:   # one decode at a time keeps a small CPU responsive
                segs, _info = m.transcribe(pcm, beam_size=1, vad_filter=True, initial_prompt=prompt or STT_PROMPT,
                                           condition_on_previous_text=False, language=language)
                # same foreground rules as Groq (the old `no_speech_prob < 0.55` alone dropped short "haan" / "ok")
                return _keep_foreground({"segments": [
                    {"text": s.text, "no_speech_prob": s.no_speech_prob, "avg_logprob": s.avg_logprob,
                     "compression_ratio": s.compression_ratio} for s in segs]}, prompt)
        text = run(None)
        if _wrong_script(text):          # Hindi written in Urdu script: decode again as Hindi
            text = run("hi")
    except Exception as ex:  # noqa: BLE001
        raise STTUnavailable(f"local {type(ex).__name__}: {ex}") from ex
    return "" if _STT_NOISE.match(text) else text


def _transcribe_deepgram(audio: bytes, mime: str) -> str:
    q = [("model", DEEPGRAM_MODEL), ("language", DEEPGRAM_LANG), ("smart_format", "true"), ("punctuate", "true")]
    q += [("keyterm", k) for k in DEEPGRAM_KEYTERMS]
    url = "https://api.deepgram.com/v1/listen?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, data=audio, method="POST",
                                 headers={"Authorization": f"Token {DEEPGRAM_KEY}", "Content-Type": mime or "audio/webm", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise STTUnavailable(f"deepgram HTTP {e.code}: {e.read()[:200].decode('utf-8', 'ignore')}") from e
    except Exception as e:  # noqa: BLE001
        raise STTUnavailable(f"deepgram {type(e).__name__}: {e}") from e
    try:
        alt = data["results"]["channels"][0]["alternatives"][0]
    except (KeyError, IndexError, TypeError):
        return ""
    text = (alt.get("transcript") or "").strip()
    # faint / overlapping speech: not the customer. A one-word answer ("haan", "ok", "Creta") scores lower on its
    # own than a sentence does, so it gets a looser bar.
    if text and float(alt.get("confidence") or 0) < (DEEPGRAM_MIN_CONF * 0.67 if _SHORT_ANSWER.match(text) else DEEPGRAM_MIN_CONF):
        return ""
    return "" if _STT_NOISE.match(text) else text


def transcribe(audio: bytes, mime: str = "audio/webm", prompt: str | None = None) -> str:
    """Audio clip (webm/opus, mp4 or wav) -> customer text. Deepgram first when its key is set, then Groq Whisper.
    Raises STTUnavailable when every provider failed."""
    errors = []
    for prov in STT_ORDER:
        try:
            if prov == "openai" and OPENAI_KEY:
                return _transcribe_openai(audio, mime, prompt)
            if prov == "deepgram" and DEEPGRAM_KEY:
                return _transcribe_deepgram(audio, mime)
            if prov == "groq" and GROQ_KEY and time.time() >= _LOCAL["skip_groq_until"]:
                return _transcribe_groq(audio, mime, prompt)
            if prov == "local":
                return _transcribe_local(audio, mime, prompt)
        except STTUnavailable as ex:
            if prov == "groq" and " 429" in str(ex):
                _LOCAL["skip_groq_until"] = time.time() + 30   # rate-limited: local for the next 30 s, no wasted round trip
            errors.append(str(ex)[:120])
            print(f"[stt] {prov} failed: {str(ex)[:160]}", file=sys.stderr, flush=True)
    raise STTUnavailable("; ".join(errors) or "no speech-to-text key")


OPENAI_STT_MODEL = os.getenv("HUMAN_BOT_OPENAI_STT_MODEL", "gpt-4o-mini-transcribe")


def _transcribe_openai(audio: bytes, mime: str = "audio/webm", prompt: str | None = None, language: str | None = None) -> str:
    """OpenAI speech-to-text (owner 2026-12-03 "Groq hata ke OpenAI"). gpt-4o-*-transcribe returns plain json (no
    per-segment scores), whisper-1 returns verbose_json like Groq; both go through the same foreground filter."""
    if not OPENAI_KEY:
        raise STTUnavailable("no openai key")
    return _transcribe_whisper_api(audio, mime, prompt, language, name="openai",
                                   url=OPENAI_BASE.rstrip("/") + "/audio/transcriptions", key=OPENAI_KEY,
                                   model=OPENAI_STT_MODEL,
                                   fmt="verbose_json" if OPENAI_STT_MODEL.startswith("whisper") else "json")


def _transcribe_groq(audio: bytes, mime: str = "audio/webm", prompt: str | None = None, language: str | None = None) -> str:
    """Groq Whisper: Roman-script Hinglish text."""
    if not GROQ_KEY:
        raise STTUnavailable("no groq key")
    return _transcribe_whisper_api(audio, mime, prompt, language, name="groq",
                                   url="https://api.groq.com/openai/v1/audio/transcriptions", key=GROQ_KEY,
                                   model=STT_MODEL, fmt="verbose_json")


def _transcribe_whisper_api(audio: bytes, mime: str, prompt: str | None, language: str | None, *, name: str,
                            url: str, key: str, model: str, fmt: str) -> str:
    boundary = uuid.uuid4().hex
    ext = ("webm" if "webm" in mime else "mp4" if "mp4" in mime else "mp3" if ("mpeg" in mime or "mp3" in mime)
           else "ogg" if "ogg" in mime else "wav")
    parts: list[bytes] = []

    def field(name: str, value: str) -> None:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())

    field("model", model)
    field("prompt", prompt or STT_PROMPT)
    field("response_format", fmt)   # verbose_json: per-segment no_speech_prob / avg_logprob, background speech is dropped
    field("temperature", "0")
    if language:
        field("language", language)
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.{ext}\"\r\n"
                  f"Content-Type: {mime}\r\n\r\n").encode() + audio + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    # LATENCY 2026-12-01: pooled keep-alive connection (no TCP/TLS setup per utterance) and an 8 s cap (was 30 s: with
    # a stalled network one utterance held the customer for half a minute before the local recogniser was tried)
    try:
        data = json.loads(netpool.read_all(
            "POST", url, b"".join(parts),
            {"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}",
             "User-Agent": UA}, STT_TIMEOUT_S))
    except urllib.error.HTTPError as e:
        detail = str(e.reason or "")[:200]
        raise STTUnavailable(f"{name} HTTP {e.code}: {detail}") from e
    except Exception as e:  # noqa: BLE001
        raise STTUnavailable(f"{name} {type(e).__name__}: {e}") from e
    text = _keep_foreground(data, prompt)
    # Hindustani speech without a language hint sometimes comes back in Urdu script (short clips most of all), which
    # nothing downstream reads: ask once more with language=hi (Devanagari, which the Hindi path handles).
    if not language and _wrong_script(text):
        return _transcribe_whisper_api(audio, mime, prompt, "hi", name=name, url=url, key=key, model=model, fmt=fmt)
    if _wrong_script(text):                       # still Urdu script after the language=hi retry: convert it
        from llm import urdu_deva
        text = urdu_deva.to_devanagari(text)
    return "" if _STT_NOISE.match(text) else text


# Background voices (TV, people across the room, a call on speaker) reach Whisper as faint, overlapping speech:
# it marks those segments as probably-not-speech or decodes them with low confidence. Keep only segments that
# look like the customer talking into the mic; tune with HUMAN_BOT_STT_NO_SPEECH / HUMAN_BOT_STT_MIN_LOGPROB.
STT_NO_SPEECH = float(os.getenv("HUMAN_BOT_STT_NO_SPEECH", "0.55"))
STT_MIN_LOGPROB = float(os.getenv("HUMAN_BOT_STT_MIN_LOGPROB", "-1.0"))


def _keep_foreground(data: dict, prompt: str | None = None) -> str:
    segs = data.get("segments")
    if not isinstance(segs, list) or not segs:
        text = (data.get("text") or "").strip()
        return "" if _echoes_phone_sample(text) else text
    kept = []
    for sg in segs:
        text = (sg.get("text") or "").strip()
        nsp = float(sg.get("no_speech_prob") or 0.0)
        lp = float(sg.get("avg_logprob") or 0.0)
        cr = float(sg.get("compression_ratio") or 1.0)
        if not text:
            continue
        unsure = nsp > 0.2 or lp < -0.6
        if _SHORT_ANSWER.match(text):              # "haan" / "ok" / "98104": only clear non-speech is dropped
            if (nsp > 0.85 and lp < -0.5) or lp < STT_MIN_LOGPROB - 0.5:
                continue
        else:
            if nsp > STT_NO_SPEECH and lp < -0.5:      # Whisper itself thinks this is not speech
                continue
            if lp < STT_MIN_LOGPROB or cr > 2.4:       # garbled / repeated: overlapping background talk
                continue
        if _echoes_prompt(text, prompt) and unsure:    # the prompt read back, not the customer
            continue
        if _echoes_phone_sample(text):                 # the phone prompt's made-up number read back
            continue
        if _STT_SOFT_NOISE.match(text) and (nsp > 0.15 or lp < -0.45):   # "Thank you." invented on a faint clip
            continue
        if _STT_NOISE.match(text):                     # "Thanks for watching!" tacked onto real speech
            continue
        kept.append(text)
    return " ".join(kept).strip()


def stt_status() -> str:
    on = [f"openai:{OPENAI_STT_MODEL}" if p == "openai" and OPENAI_KEY else
          f"deepgram:{DEEPGRAM_MODEL}/{DEEPGRAM_LANG}" if p == "deepgram" and DEEPGRAM_KEY else f"groq:{STT_MODEL}" if p == "groq" and GROQ_KEY else ""
          for p in STT_ORDER]
    on = [x for x in on if x]
    return " > ".join(on) if on else "browser only (no speech-to-text key)"


# OpenAI speech (2026-11-30, owner: "Neha should sound like a real woman"): gpt-4o-mini-tts on /v1/audio/speech,
# streamed MP3 (24 kHz mono, ~128 kbit/s; the card's <audio> plays it progressively, the server sniffs audio/mpeg).
# The `instructions` field sets the delivery: a young Indian woman service advisor speaking natural Hinglish, with a
# variant per humanizer emotion. tts-1-hd is the fallback model when the key has no gpt-4o-mini-tts (no
# instructions there). No word timing comes back, so /tts_cues returns [] and the card's lips follow the loudness.
#   HUMAN_BOT_OPENAI_VOICE       marin (default) | shimmer | coral | nova | sage | ...
#   HUMAN_BOT_OPENAI_TTS_MODEL   gpt-4o-mini-tts (default), falls back to HUMAN_BOT_OPENAI_TTS_FALLBACK_MODEL (tts-1-hd)
#   HUMAN_BOT_OPENAI_TTS_TIMEOUT seconds to the first audio byte before Edge takes over (default 6: first byte is
#                                median ~1.5 s, cold 3-3.6 s from this box; a timeout switches every live call to Edge)
#   HUMAN_BOT_OPENAI_TTS_KEY     a separate key for speech; else openai_api_key from the project's root .env, else
#                                the chat key (only when OPENAI_BASE_URL is OpenAI itself: a Groq key there is not one)
def _env_file_value(path: Path, name: str) -> str:
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            k, sep, v = line.partition("=")
            if sep and not line.strip().startswith("#") and k.strip().lower() == name.lower():
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


# The root .env wins over voice_clone/.env here: _load_env reads voice_clone/.env first, and on this box it still
# holds an older OpenAI key that answers 401 (2026-11-30); the owner's new key is in the root .env.
OPENAI_TTS_KEY = (os.getenv("HUMAN_BOT_OPENAI_TTS_KEY")
                  or _env_file_value(Path(__file__).resolve().parents[2] / ".env", "openai_api_key")
                  or (OPENAI_KEY if OPENAI_KEY and OPENAI_BASE.startswith("https://api.openai.com") else "") or "")
OPENAI_TTS_URL = os.getenv("HUMAN_BOT_OPENAI_TTS_URL", "https://api.openai.com/v1/audio/speech")
OPENAI_TTS_MODEL = os.getenv("HUMAN_BOT_OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
OPENAI_TTS_FALLBACK_MODEL = os.getenv("HUMAN_BOT_OPENAI_TTS_FALLBACK_MODEL", "tts-1-hd")
OPENAI_VOICE = (os.getenv("HUMAN_BOT_OPENAI_VOICE") or "marin").strip().lower()   # VOICE-TEST pick; runner-up shimmer
OPENAI_TTS_SPEED = float(os.getenv("HUMAN_BOT_OPENAI_TTS_SPEED", "1.0"))
OPENAI_TTS_TIMEOUT = float(os.getenv("HUMAN_BOT_OPENAI_TTS_TIMEOUT", "6"))
# whole first-audio budget of one sentence, retries included; past it the fallback voice speaks that sentence
OPENAI_TTS_BUDGET = float(os.getenv("HUMAN_BOT_OPENAI_TTS_BUDGET", "8"))
TTS1_VOICES = frozenset({"alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"})
OPENAI_VOICES = frozenset({"alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer",
                           "verse", "marin", "cedar"})
OPENAI_TTS_STYLE = os.getenv("HUMAN_BOT_OPENAI_TTS_STYLE") or (   # "v4", owner-approved 2026-12-11
    "Identity: Neha, a real 26-year-old woman from Delhi who works in customer relations at a Toyota showroom. Hindi "
    "is her mother tongue and she speaks everyday Hinglish naturally. "
    "Accent: genuine North Indian (Delhi) accent in Hindi and in English. Roman-script Hindi words with native Hindi "
    "pronunciation (gaadi, keemat, kitna, bilkul, ji, bataiye); Devanagari is read as Hindi; English words in Indian English, said the "
    "Indian way (service, insurance, test drive). Never American or British intonation. "
    "Read numbers the Indian way (rupaye, hazaar, lakh); a phone number in two groups of five digits. "
    "Politeness: very polite, humble and respectful, like a well-mannered Indian girl speaking to an elder or a valued "
    "customer; soft warmth, gentle and sincere, a light smile in the voice. Never salesy, never excited, never like an "
    "announcer. "
    "Naturalness: sound like a real person talking, not reading: relaxed, natural rhythm, small natural breaths, "
    "slight pitch movement, soft sentence endings, short pauses only where a person would naturally pause. "
    "Pace: normal everyday conversational speed, a little brisk and fluent, not slow and not dragging.")
OPENAI_TTS_EMOTION = {
    "neutral": "",
    "warm": "Tone now: warm and welcoming, a gentle smile.",
    "enthusiastic": "Tone now: happy and bright, a little more energy, still natural.",
    "concerned": "Tone now: concerned and attentive, a little slower and softer, reassuring.",
    "empathetic": "Tone now: empathetic and calm, slower and soft, genuinely sorry for the trouble, not gloomy.",
    "thinking": "Tone now: thoughtful, a touch slower, as if checking something.",
}
_OPENAI = {"model": OPENAI_TTS_MODEL}                   # switches to the fallback model once if the key lacks it
_OPENAI_POOL: list = []                                 # idle keep-alive HTTPS connections (saves the TLS handshake)
_OPENAI_POOL_LOCK = threading.Lock()


# ONE VOICE (2026-12-02 owner: "the voice doesn't stay one voice, in between it changes"). Every clip of a call was
# already OpenAI marin (measured: 62 clips of an 18-turn call, one provider / model / voice), but gpt-4o-mini-tts read
# 7 different instruction texts in that call: one per humanizer emotion ("happy and bright, more energy", "slower and
# softer", "a touch slower") plus an "Indian English accent" line for English, and the steered delivery is what the
# ear takes for another speaker. Now every clip gets the same instructions (the base style); the emotion still picks
# the words and the face, not the voice. HUMAN_BOT_OPENAI_TTS_ONE_STYLE=0 brings the per-emotion styles back.
OPENAI_TTS_ONE_STYLE = os.getenv("HUMAN_BOT_OPENAI_TTS_ONE_STYLE", "1").lower() not in ("0", "false", "no", "off")


def openai_instructions(emotion: str | None = "neutral", voice: str | None = None) -> str:
    if OPENAI_TTS_ONE_STYLE:
        return OPENAI_TTS_STYLE.strip()
    extra = OPENAI_TTS_EMOTION.get((emotion or "neutral").lower(), "")
    if voice and voice.lower().startswith("en-"):   # English customer (the card asks for the en-IN Edge voice)
        extra = (extra + " This line is in English: Indian English accent.").strip()
    return (OPENAI_TTS_STYLE + (" " + extra if extra else "")).strip()


# Phone: a 10-digit mobile (optionally +91, optionally spaced digit by digit as the booking read-back writes it) ->
# two groups of five. VOICE-TEST 2026-11-30: "98104 52763" was read right; one-by-one digits read worse.
_PHONE_RUN = re.compile(r"(?<!\d)(?<!\d )(?:\+?91[\s-]?)?([6-9](?: ?\d){4})[\s,-]*((?:\d ?){4}\d)(?! ?\d)")
_HI_1_99 = ("", *("ek do teen chaar paanch chhe saat aath nau das gyaarah baarah terah chaudah pandrah solah satrah "
                 "athaarah unnees bees ikkees baais teis chaubees pachchees chhabbees sattaees atthaees untees tees iktees "
                 "battees taintees chauntees paintees chhattees saintees adtees untaalees chaalees iktaalees bayaalees "
                 "taintaalees chauvaalees paintaalees chhiyaalees saintaalees adtaalees unchaas pachaas ikyaavan baavan "
                 "tirpan chauvan pachpan chhappan sattaavan atthaavan unsath saath iksath baasath tirsath chaunsath "
                 "painsath chhiyaasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar "
                 "chhihattar sathattar athattar unaasi assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi "
                 "sattaasi atthaasi nawaasi nabbe ikyaanve baanve tiraanve chauraanve pachaanve chhiyaanve sattaanve "
                 "atthaanve ninyaanve").split())


def hindi_number(n: int) -> str:
    """2499 -> 'do hazaar chaar sau ninyaanve' (Indian grouping: crore, lakh, hazaar, sau)."""
    if n <= 0:
        return "zero" if n == 0 else str(n)
    parts = []
    for size, name in ((10_000_000, "crore"), (100_000, "lakh"), (1_000, "hazaar"), (100, "sau")):
        if n >= size:
            q, n = divmod(n, size)
            parts.append(f"{hindi_number(q) if q > 99 else _HI_1_99[q]} {name}")
    if n:
        parts.append(_HI_1_99[n])
    return " ".join(parts)


# A whole rupee amount still in digits after the humanizer: "2 thousand 499 rupees", "1500 rupaye", "16 lakh rupees"
_UNIT = {"crore": 10_000_000, "lakh": 100_000, "lac": 100_000, "thousand": 1_000, "hazaar": 1_000, "hazar": 1_000}
_AMOUNT = re.compile(r"(?<![\d.])((?:\d+\s+(?:crore|lakh|lac|thousand|hazaar|hazar)\s+)*\d+(?:\s+(?:crore|lakh|lac|thousand|hazaar|hazar))?)"
                     r"\s+(?:rupees|rupaye|rupay|rupee)\b", re.I)


def _amount_hindi(m: re.Match) -> str:
    total, cur = 0, 0
    for tok in m.group(1).split():
        if tok.isdigit():
            cur = int(tok)
        else:
            total += cur * _UNIT[tok.lower()]
            cur = 0
    return f"{hindi_number(total + cur)} rupaye"


def openai_spoken_text(text: str, english: bool = False) -> str:
    """Text as OpenAI should read it. VOICE-TEST 2026-11-30: every OpenAI voice misread digit prices ("₹2,499" came
    back as 2459, 2599, "$2,499"; even "2,499 rupaye"), while Hindi number words ("do hazaar chaar sau ninyaanve
    rupaye") were read right. So: the humanizer's pass (idempotent: "₹2,499" -> "2 thousand 499 rupees"), then whole
    rupee amounts as Hindi words (left as they are for an English customer), phones as two groups of five."""
    t = text or ""
    try:
        from persona.humanizer import spoken_numbers  # noqa: PLC0415 (lazy: keeps client importable alone)
        t = spoken_numbers(t)
    except Exception:  # noqa: BLE001
        pass
    t = re.sub(r"(\d)\s*/-", r"\1 rupees", t)
    t = _PHONE_RUN.sub(lambda m: m.group(1).replace(" ", "") + " " + m.group(2).replace(" ", ""), t)
    if not english:
        t = _AMOUNT.sub(_amount_hindi, t)
    return re.sub(r"\s{2,}", " ", t).strip()


def _openai_conn(fresh: bool = False):
    import http.client  # noqa: PLC0415
    host = urllib.parse.urlsplit(OPENAI_TTS_URL).netloc
    if not fresh:
        with _OPENAI_POOL_LOCK:
            while _OPENAI_POOL:
                conn, ts = _OPENAI_POOL.pop()
                if time.monotonic() - ts < 50:          # OpenAI's edge closes idle sockets after ~60 s
                    return conn, True
                conn.close()
    # DNS guard (llm/netpool.py): an outage fails this try in <= 2 s instead of hanging in the resolver
    if not netpool.resolve_ok(urllib.parse.urlsplit(OPENAI_TTS_URL).hostname or ""):
        raise TTSUnavailable("openai: dns lookup timed out (network down?)")
    # netloc keeps the port; plain http only for a local proxy / fault-injection mock (HUMAN_BOT_OPENAI_TTS_URL)
    cls = http.client.HTTPConnection if OPENAI_TTS_URL.lower().startswith("http://") else http.client.HTTPSConnection
    return cls(host, timeout=OPENAI_TTS_TIMEOUT), False


def openai_tts_prewarm() -> bool:
    """Open one keep-alive connection to the speech API (TLS handshake done) unless a fresh idle one is pooled, so
    the next sentence skips ~150-300 ms of setup. Called at start-up, by the keep-warm loop and at /session."""
    if not OPENAI_TTS_KEY or "openai" not in TTS_CHAIN:
        return False
    # LATENCY 2026-12-02: as many warm sockets as the turn's first sentence uses at once (OPENAI_TTS_RACE), so neither
    # racer pays a TLS handshake (~150-300 ms)
    want = max(1, min(3, OPENAI_TTS_RACE))
    with _OPENAI_POOL_LOCK:
        have = sum(1 for _c, ts in _OPENAI_POOL if time.monotonic() - ts < 35)
    if have >= want:
        return True
    ok = False
    for _ in range(want - have):
        try:
            conn, _ = _openai_conn(fresh=True)
            conn.connect()
        except Exception:  # noqa: BLE001 - only a warm-up
            continue
        _openai_release(conn)
        ok = True
    return ok or have > 0


def _openai_release(conn) -> None:
    with _OPENAI_POOL_LOCK:
        if len(_OPENAI_POOL) < 4:
            _OPENAI_POOL.append((conn, time.monotonic()))
            return
    conn.close()


def _openai_open(text: str, voice: str | None, emotion: str, fmt: str = "mp3"):
    """(connection, response) with the status checked; raises TTSUnavailable (never with the key in it).
    `fmt`: "mp3" (cache warm-up, other callers) or "wav" (a live clip someone is waiting for, see OPENAI_TTS_LIVE_FMT)."""
    import http.client  # noqa: PLC0415
    if not OPENAI_TTS_KEY:
        raise TTSUnavailable("openai: no key")
    v = voice.lower() if voice and voice.lower() in OPENAI_VOICES else OPENAI_VOICE   # Edge names are ignored
    path = urllib.parse.urlsplit(OPENAI_TTS_URL).path or "/v1/audio/speech"
    fmt = fmt if fmt in ("mp3", "wav") else "mp3"
    t0 = time.monotonic()
    tries = 0
    while True:
        tries += 1
        model = _OPENAI["model"]
        english = bool(voice and voice.lower().startswith("en-"))
        body = {"model": model, "voice": v, "input": openai_spoken_text(text, english)[:4000], "response_format": fmt}
        if "gpt-4o" in model:
            body["instructions"] = openai_instructions(emotion, voice)
        if OPENAI_TTS_SPEED != 1.0:
            body["speed"] = OPENAI_TTS_SPEED
        conn, reused = _openai_conn(fresh=tries > 1)
        if tries > 1:   # a retry only gets what is left of the budget
            conn.timeout = max(1.5, min(OPENAI_TTS_TIMEOUT, OPENAI_TTS_BUDGET - (time.monotonic() - t0)))
        try:
            conn.request("POST", path, json.dumps(body).encode("utf-8"),
                         {"Authorization": f"Bearer {OPENAI_TTS_KEY}", "Content-Type": "application/json",
                          "User-Agent": UA, "Accept": "audio/wav" if fmt == "wav" else "audio/mpeg"})
            resp = conn.getresponse()
        except (TimeoutError, OSError, http.client.HTTPException) as ex:
            conn.close()
            if reused and tries == 1:      # a pooled socket the server had closed: once more on a new one
                continue
            if isinstance(ex, TimeoutError) or "timed out" in str(ex):
                # VOICE-DEBUG 2026-11-30: first-byte spikes of 12 s hit a few parallel requests at once; a fresh
                # connection usually answers in 1-2 s, so one more try before the sentence goes to the fallback
                # ...but within one first-audio budget: a hung API used to cost 6 + 6 s of silence per sentence
                # before the fallback spoke (13.8 s measured with a hanging mock, VOICE-DEBUG)
                if tries < 2 + int(reused) and OPENAI_TTS_BUDGET - (time.monotonic() - t0) >= 1.5:
                    continue
                raise TTSUnavailable(f"openai: no audio within {OPENAI_TTS_TIMEOUT:g} s") from None
            if tries < 2 and time.monotonic() - t0 < 1.0:
                continue
            raise TTSUnavailable(f"openai {type(ex).__name__}: {str(ex)[:100]}") from None
        if resp.status == 200:
            return conn, resp
        detail = resp.read()[:300].decode("utf-8", "ignore").replace("\n", " ")
        conn.close()
        # (only when the fallback model has this voice: tts-1-hd has no marin / cedar / ballad / verse, and a switch
        # would change the voice of every running call; a 400 about the input must not trigger it either)
        if (resp.status in (400, 404) and "model" in detail.lower() and model != OPENAI_TTS_FALLBACK_MODEL
                and v in TTS1_VOICES and ("not exist" in detail.lower() or "model_not_found" in detail.lower()
                                          or "not found" in detail.lower() or "access" in detail.lower())):
            print(f"[tts] openai model '{model}' unavailable, using '{OPENAI_TTS_FALLBACK_MODEL}'", file=sys.stderr, flush=True)
            _OPENAI["model"] = OPENAI_TTS_FALLBACK_MODEL
            continue
        transient = resp.status >= 500 or (resp.status == 429 and "insufficient_quota" not in detail)
        if transient and tries < 2 and time.monotonic() - t0 < 1.2:
            time.sleep(0.25)
            continue
        raise TTSUnavailable(f"openai HTTP {resp.status}: {detail[:160]}")


# LATENCY 2026-12-02: OpenAI's first audio byte varies a lot (0.5-1.9 s for the same short sentence, p50 ~0.9 s). The
# FIRST sentence of a turn is the one the customer waits for, so it is asked twice at once (same voice, same
# instructions) and the clip whose first audio arrives first is used; the other request is dropped. Later sentences
# are made while earlier ones play and are asked once. 0 = off.
OPENAI_TTS_RACE = int(os.getenv("HUMAN_BOT_OPENAI_TTS_RACE", "2"))


def _openai_open_race(text: str, voice: str | None, emotion: str, n: int, fmt: str = "mp3"):
    """(conn, resp, first_chunk) of whichever of `n` parallel requests delivers audio first; raises TTSUnavailable
    only when every request failed. Losers are closed by their own thread."""
    import queue  # noqa: PLC0415
    q: "queue.Queue[tuple]" = queue.Queue()
    won = threading.Event()

    def go() -> None:
        try:
            conn, resp = _openai_open(text, voice, emotion, fmt)
        except Exception as ex:  # noqa: BLE001
            q.put(("err", ex))
            return
        try:
            if conn.sock is not None:
                conn.sock.settimeout(15)
            chunk = resp.read1(8192) if hasattr(resp, "read1") else resp.read(8192)
            # wav: the 44-byte header may come on its own; the race is won by the first AUDIO, not the header
            while fmt == "wav" and chunk and len(chunk) <= _WAV_HDR and not won.is_set():
                more = resp.read1(8192) if hasattr(resp, "read1") else resp.read(8192)
                if not more:
                    break
                chunk += more
        except Exception as ex:  # noqa: BLE001
            conn.close()
            q.put(("err", TTSUnavailable(f"openai stream {type(ex).__name__}: {str(ex)[:100]}")))
            return
        if won.is_set() or not chunk:
            conn.close()                       # a loser (or an empty clip): never reuse a half-read socket
            if not chunk:
                q.put(("err", TTSUnavailable("openai: empty audio")))
            return
        won.set()
        q.put(("ok", (conn, resp, chunk)))

    for _ in range(n):
        threading.Thread(target=go, daemon=True, name="tts-race").start()
    err = None
    for _ in range(n):
        kind, val = q.get(timeout=OPENAI_TTS_BUDGET + OPENAI_TTS_TIMEOUT + 5)
        if kind == "ok":
            return val
        err = val
    raise err if isinstance(err, TTSUnavailable) else TTSUnavailable(f"openai: {str(err)[:120]}")


# LATENCY 2026-12-05 (voice path, docs/SYSTEM_DESIGN.md #7), OPT-IN: HUMAN_BOT_OPENAI_TTS_LIVE_FMT=wav asks a clip
# someone is waiting for as WAV (24 kHz 16-bit mono PCM behind OpenAI's 44-byte streaming header) instead of MP3. Same
# model, voice and instructions: only the container. Server side the first audio arrives ~300 ms earlier (bench
# tts_http.py: first byte p50 1298 -> 827 ms first sentence, 941 -> 615 later ones), BUT Chrome's <audio> buffers a
# streamed WAV ~580 ms before "playing" (MP3: ~15 ms; bench tts_browser.mjs first_chunk_to_playing), so the customer
# hears it no sooner (sentence -> sound p50 1376 mp3 vs 1469 wav, n=3+3; 1492 vs 1362, n=6+7). Default stays "mp3".
# The card handles both (embed.html wavFix / wavHead: timeline decode); the server fixes the sizes and turns a finished
# WAV back into MP3 for the cache (server/app.py _clip_to_cache).
OPENAI_TTS_LIVE_FMT = (os.getenv("HUMAN_BOT_OPENAI_TTS_LIVE_FMT") or "mp3").strip().lower()
_WAV_HDR = 44


def _openai_stream(text: str, voice: str | None = None, emotion: str = "neutral",
                   race: bool = False, fmt: str = "mp3") -> Iterator[bytes]:
    first = b""
    if race and OPENAI_TTS_RACE > 1:
        conn, resp, first = _openai_open_race(text, voice, emotion, OPENAI_TTS_RACE, fmt)
    else:
        conn, resp = _openai_open(text, voice, emotion, fmt)
    ok = False
    try:
        if conn.sock is not None:
            conn.sock.settimeout(15)        # first byte is in: the rest of the clip may take a few seconds
        total = len(first)
        if first:
            yield first
        while True:
            chunk = resp.read1(8192) if hasattr(resp, "read1") else resp.read(8192)
            if not chunk:
                break
            total += len(chunk)
            yield chunk
        if total < 400:
            raise TTSUnavailable("openai: empty audio")
        ok = not resp.will_close
    except (TimeoutError, OSError) as ex:
        raise TTSUnavailable(f"openai stream {type(ex).__name__}: {str(ex)[:100]}") from None
    finally:
        if ok:
            _openai_release(conn)
        else:
            conn.close()                    # stopped early (barge-in) or broken: never reuse a half-read socket


# Provider chain, tried in order: "gemini,edge" keeps Gemini Kore first and drops to the neural Indian
# female voice when the free-tier quota is gone; the browser voice is the last resort in the page.
# Edge only by default: Gemini Kore sounds good but the free tier allows ~10 clips a day, so a "gemini,edge" chain
# changed the voice mid-conversation whenever the quota ran out. Set HUMAN_BOT_TTS_PROVIDER=gemini,edge on a paid key.
# 2026-11-30: "openai,edge" is the default when an OpenAI key is there; the fallback is sticky (see below).
_DEFAULT_CHAIN = "openai,edge" if OPENAI_TTS_KEY else "edge"
TTS_CHAIN = [p.strip() for p in (os.getenv("HUMAN_BOT_TTS_PROVIDER") or _DEFAULT_CHAIN).lower().split(",") if p.strip()]
# HUMAN_BOT_VOICE_PROFILE (2026-12-01, owner: "akdam desi" voice; samples in Desktop\acr_voice_samples): one switch
# for the conversation voice, winning over HUMAN_BOT_TTS_PROVIDER / HUMAN_BOT_OPENAI_VOICE. Unset = as before.
#   openai-<voice>   OpenAI gpt-4o-mini-tts with that voice (marin, coral, sage, shimmer, nova...), Edge for new calls
#                    only while OpenAI is down
#   edge-swara       Microsoft hi-IN Swara for every language (native Indian voice, free, no OpenAI at all)
# Each profile has its own cache keys / folder, so its fillers and greeting are made fresh in that voice at start-up.
VOICE_PROFILE = (os.getenv("HUMAN_BOT_VOICE_PROFILE") or "").strip().lower()
if VOICE_PROFILE.startswith("openai-") and VOICE_PROFILE[7:] in OPENAI_VOICES and OPENAI_TTS_KEY:
    OPENAI_VOICE = VOICE_PROFILE[7:]
    TTS_CHAIN = ["openai", "edge"]
elif VOICE_PROFILE in ("edge-swara", "edge", "desi"):
    TTS_CHAIN = ["edge"]
TTS_PROVIDER = TTS_CHAIN[0]
_TTS_LAST_USED: dict[str, str] = {}

# Sticky fallback (2026-11-30): when the main voice (TTS_CHAIN[0]) fails, the next provider speaks from then on and
# the main one is not tried again per sentence, so a call never flip-flops between two voices. It comes back only
# when a NEW conversation starts (server calls tts_new_conversation()) at least HUMAN_BOT_TTS_STICKY_S after the
# failure (auth errors: 10 min), or after HUMAN_BOT_TTS_STICKY_MAX_S with no new conversation at all.
TTS_STICKY_S = float(os.getenv("HUMAN_BOT_TTS_STICKY_S", "60"))
TTS_STICKY_MAX_S = float(os.getenv("HUMAN_BOT_TTS_STICKY_MAX_S", "1800"))
_TTS_STICKY: dict = {"down": False, "since": 0.0, "why": "", "hold": 0.0}


def _tts_main_down() -> bool:
    if not _TTS_STICKY["down"]:
        return False
    if time.time() - _TTS_STICKY["since"] > TTS_STICKY_MAX_S:
        _TTS_STICKY["down"] = False
        return False
    return True


# A single slow or failed sentence must not switch every live call (VOICE-DEBUG 2026-11-30: one 12 s first-byte
# spike hit 5 parallel calls at once and all of them went on in Edge). Auth / quota errors are sticky at once; a
# transient one (timeout, 5xx, rate limit) only when the trouble lasts: failures still coming TTS_STICKY_AFTER_S
# after the first one in a 2-minute window. A burst of simultaneous failures counts as one. Until then the failed
# sentence alone is spoken by the fallback and the next sentence tries the main voice again.
TTS_STICKY_AFTER_S = float(os.getenv("HUMAN_BOT_TTS_STICKY_AFTER_S", "10"))
_TTS_STRIKES: list[float] = []


def _tts_hard_error(why: str) -> bool:
    return any(f"HTTP {c}" in why for c in (401, 403)) or "no key" in why or "insufficient_quota" in why


def _tts_main_strike(why: str, sentence_fallback: bool = True) -> bool:
    """Record a main-voice failure; True when it makes the fallback sticky (for NEW conversations when the
    caller is a locked one: sentence_fallback=False)."""
    now = time.time()
    if _tts_hard_error(why):
        _tts_main_failed(why)
        return True
    _TTS_STRIKES[:] = [t for t in _TTS_STRIKES if now - t < 120] + [now]
    if now - _TTS_STRIKES[0] >= TTS_STICKY_AFTER_S:
        _tts_main_failed(why)
        return True
    if sentence_fallback:
        print(f"[tts] '{TTS_CHAIN[0]}' failed once, this sentence only from the fallback: {why[:120]}", file=sys.stderr, flush=True)
    return False


def _tts_main_failed(why: str) -> None:
    _TTS_STRIKES.clear()
    if not _TTS_STICKY["down"]:
        print(f"[tts] '{TTS_CHAIN[0]}' failed, '{TTS_CHAIN[1] if len(TTS_CHAIN) > 1 else 'browser'}' speaks until a new "
              f"conversation starts: {why[:140]}", file=sys.stderr, flush=True)
    _TTS_STICKY.update(down=True, since=time.time(), why=why[:160], hold=600.0 if _tts_hard_error(why) else TTS_STICKY_S)


def tts_new_conversation() -> None:
    """A new call starts: the main voice may be tried again (its fallback stays for calls already running only
    until their next new-conversation boundary; the alternative is a voice that changes every few sentences)."""
    if _TTS_STICKY["down"] and time.time() - _TTS_STICKY["since"] >= _TTS_STICKY["hold"]:
        _TTS_STICKY["down"] = False


def tts_effective_provider() -> str:
    """The provider the next sentence is expected to come from (main, or its sticky fallback)."""
    if len(TTS_CHAIN) > 1 and _tts_main_down():
        return TTS_CHAIN[1]
    return TTS_CHAIN[0]


def tts_cache_profile(provider: str | None = None) -> str:
    """Fingerprint settings that change synthesized audio so disk hits cannot keep stale prosody.
    Keyed by the provider that speaks (default: the effective one), so a fallback clip is never stored or found
    under the main voice's key; a fallback provider's profile equals that provider's single-chain profile."""
    import hashlib

    p = provider or tts_effective_provider()
    chain = TTS_CHAIN if p == TTS_CHAIN[0] else [p]
    fields = [",".join(chain)]
    if "edge" in chain:
        fields.extend((VOICE_STYLE, EDGE_VOICE_EN, EDGE_VOICE_HI, EDGE_RATE, EDGE_PITCH))
    if "gemini" in chain:
        fields.extend((GEMINI_TTS_MODEL, GEMINI_TTS_VOICE))
    if "groq" in chain:
        fields.extend((TTS_MODEL, TTS_VOICE))
    if "elevenlabs" in chain:
        fields.extend((ELEVEN_MODEL, ELEVEN_VOICE, ELEVEN_FORMAT))
    if "openai" in chain:
        fields.extend((_OPENAI["model"], OPENAI_VOICE, f"{OPENAI_TTS_SPEED:g}", "mp3",
                       hashlib.sha256(json.dumps(OPENAI_TTS_EMOTION, sort_keys=True).encode() + OPENAI_TTS_STYLE.encode()
                                      ).hexdigest()[:8]))
    return hashlib.sha256("\0".join(fields).encode("utf-8")).hexdigest()[:12]


# ONE VOICE PER CONVERSATION (2026-12-01, owner: "the voice changes mid-call"). The causes were: the per-sentence
# OpenAI -> Edge fallback (one slow sentence = one sentence in Edge), the global sticky fallback flipping calls that
# were already running, the card's 15 s browser-voice fallback after any failed clip, a card line ("Ji, boliye?") the
# server refused to synthesize (browser voice), the IndicF5 Neha clips mixed into Edge, and Edge's two voices (Neerja
# for English, Swara for Hindi). Now /session locks a provider for the whole conversation (tts_session_provider) and
# every clip of that call is made by it: synthesize_stream(..., provider=lock) never falls back to another voice. A
# slow or failing sentence is retried in the same voice within TTS_LOCKED_BUDGET_S; past that it is not spoken (the
# card shows the caption) rather than spoken by someone else. Only a NEW conversation can get the fallback voice,
# and then for all of its sentences.
TTS_LOCKED_BUDGET_S = float(os.getenv("HUMAN_BOT_TTS_LOCKED_BUDGET_S", "12"))
# Edge, when it is the conversation's voice: one Edge voice for every language (Swara reads English with an Indian
# accent; Neerja cannot read Devanagari), so an English <-> Hinglish switch in the call no longer changes the voice.
EDGE_ONE_VOICE = os.getenv("HUMAN_BOT_EDGE_ONE_VOICE", "1").lower() not in ("0", "false", "no", "off")


def _warm_urls() -> list[str]:
    urls = []
    if GROQ_KEY:
        urls.append("https://api.groq.com/openai/v1")
    if CEREBRAS_KEY and CEREBRAS_BASE.startswith("https://"):
        urls.append(CEREBRAS_BASE)
    if GEMINI_KEY:
        urls.append("https://generativelanguage.googleapis.com/v1beta")
    if OPENAI_KEY and OPENAI_BASE.startswith("https://") and "groq.com" not in OPENAI_BASE:
        urls.append(OPENAI_BASE)
    return urls


def keep_connections_warm(every_s: float = 40.0) -> None:
    """Background loop (server start): keep-alive connections to the LLM / STT hosts and the speech API stay open,
    so no customer turn pays a TCP + TLS handshake (or a DNS lookup) on the critical path."""
    while True:
        try:
            netpool.warm([u for u in _warm_urls() if not netpool.has_idle(u)])
            openai_tts_prewarm()
        except Exception as ex:  # noqa: BLE001
            print(f"[net] keep-warm: {str(ex)[:120]}", file=sys.stderr, flush=True)
        time.sleep(every_s)


def tts_session_provider() -> str:
    """The voice a NEW conversation is locked to: the main provider unless it is known to be down (a sticky
    failure that has not yet expired), else the fallback. Called by /session."""
    tts_new_conversation()
    return tts_effective_provider()


def locked_voice(voice: str | None, provider: str | None) -> str | None:
    """The voice parameter a locked provider really uses (part of the cache key): Edge speaks every language with
    its Hindi voice when EDGE_ONE_VOICE is on."""
    if provider == "edge" and EDGE_ONE_VOICE and voice and voice != EDGE_VOICE_HI and voice.lower().startswith("en-"):
        return EDGE_VOICE_HI
    if provider == "openai" and OPENAI_TTS_ONE_STYLE:
        # one style: an English line is no longer read with its own accent instruction. "en" keeps it apart from the
        # Hinglish clip of the same text (numbers are read the English way) and from the old clips made with the extra
        # instruction, which are not reused.
        return "en1" if voice and voice.lower().startswith("en-") else None
    return voice


def openai_wire_fmt(info: dict | None) -> str:
    """The OpenAI response_format for this clip: OPENAI_TTS_LIVE_FMT ("wav") only for a live clip whose caller asked
    for it (server/app.py TtsJob sets info["live_fmt"]) and that is not a cache warm-up; "mp3" for everything else."""
    if info and info.get("live_fmt") and not info.get("background") and OPENAI_TTS_LIVE_FMT == "wav":
        return "wav"
    return "mp3"


def _synthesize_locked(text: str, voice: str | None, fmt: str, emotion: str, words: list | None,
                       info: dict | None, provider: str) -> Iterator[bytes]:
    """Only `provider` speaks. A failure before the first byte is retried (same voice) while the budget lasts;
    auth / quota errors are not retried. Main-voice failures still feed the outage signal for NEW conversations."""
    t0 = time.monotonic()
    tries = 0
    while True:
        tries += 1
        try:
            if provider == "openai":
                gen: Iterator[bytes] = _openai_stream(text, voice, emotion, race=bool(info and info.get("race")),
                                                      fmt=openai_wire_fmt(info))
            elif provider == "edge":
                v = locked_voice(voice, "edge")
                gen = _edge_stream(text, v if v and "Neural" in v else None, emotion, words)
            elif provider == "elevenlabs":
                gen = _elevenlabs_stream(text)
            elif provider == "gemini":
                gen = iter([_synthesize_gemini(text)])
            elif provider == "groq":
                gen = iter([_synthesize_groq(text, voice, fmt)])
            else:
                raise TTSUnavailable(f"unknown TTS provider '{provider}'")
            first = next(gen)
        except (TTSUnavailable, StopIteration) as e:
            why = str(e) or "empty audio"
            if words is not None:
                del words[:]
            background = bool(info and info.get("background"))
            if provider == TTS_CHAIN[0] and len(TTS_CHAIN) > 1 and "empty" not in why:
                if _tts_hard_error(why):
                    _tts_main_failed(why)          # a bad key / no quota: new conversations start in the fallback
                elif not background:
                    _tts_main_strike(why, sentence_fallback=False)
            left = TTS_LOCKED_BUDGET_S - (time.monotonic() - t0)
            if _tts_hard_error(why) or "empty" in why or background or left < 1.0 or tries >= 4:
                raise TTSUnavailable(f"{provider} (locked): {why}") from None
            print(f"[tts] '{provider}' try {tries} failed, retrying in the same voice ({left:.1f}s left): {why[:100]}",
                  file=sys.stderr, flush=True)
            time.sleep(min(0.3 * tries, 1.0))
            continue
        _TTS_LAST_USED["provider"] = provider
        if info is not None:
            info["provider"] = provider
        yield first
        yield from gen
        return


def synthesize_stream(text: str, voice: str | None = None, fmt: str = "wav", emotion: str = "neutral",
                      words: list | None = None, info: dict | None = None, provider: str | None = None) -> Iterator[bytes]:
    """Audio chunks for `text`. Edge and OpenAI stream as they synthesize; the others yield one whole clip.

    A provider that fails before producing any audio is skipped; a failure mid-stream propagates, because
    bytes already went out and a different voice must not finish the sentence. `info`, when given, gets
    {"provider": name} before the first chunk is yielded (the server caches the clip under that provider's key).
    """
    # info["background"] is read live, not once: a customer's /tts can join a warm-up job for the same sentence,
    # and the server then clears the flag (server/app.py tts_job), so the job stops yielding and gets the fallback.
    if info and info.get("background"):
        # Cache warm-up yields to live calls (they share the provider's capacity): wait while one is synthesizing
        deadline = time.monotonic() + 10
        while _TTS_LIVE["n"] > 0 and time.monotonic() < deadline and info.get("background"):
            time.sleep(0.1)
        if info.get("background"):
            yield from _synthesize_any(text, voice, fmt, emotion, words, info, provider)
            return
    with _TTS_LIVE_LOCK:
        _TTS_LIVE["n"] += 1
    try:
        yield from _synthesize_any(text, voice, fmt, emotion, words, info, provider)
    finally:
        with _TTS_LIVE_LOCK:
            _TTS_LIVE["n"] -= 1


_TTS_LIVE = {"n": 0}            # live (not warm-up) syntheses in progress
_TTS_LIVE_LOCK = threading.Lock()


def _synthesize_any(text, voice, fmt, emotion, words, info, provider):
    if provider:
        return _synthesize_locked(text, voice, fmt, emotion, words, info, provider)
    return _synthesize_chain(text, voice, fmt, emotion, words, info)


def _synthesize_chain(text: str, voice: str | None, fmt: str, emotion: str, words: list | None,
                      info: dict | None) -> Iterator[bytes]:
    errors = []
    main = TTS_CHAIN[0]
    order = list(TTS_CHAIN)
    sticky = len(TTS_CHAIN) > 1
    if sticky and _tts_main_down():
        order = order[1:] + [main]          # main voice last: better a different voice than none at all
    for p in order:
        if (p != main or not sticky) and _tts_is_dead(p):
            errors.append(f"{p}: skipped ({_TTS_DEAD[p][1]})")
            continue
        try:
            if p == "gemini":
                gen: Iterator[bytes] = iter([_synthesize_gemini(text)])
            elif p == "groq":
                gen = iter([_synthesize_groq(text, voice, fmt)])
            elif p == "edge":
                gen = _edge_stream(text, voice if voice and "Neural" in voice else None, emotion, words)
            elif p == "elevenlabs":
                gen = _elevenlabs_stream(text)
            elif p == "openai":
                gen = _openai_stream(text, voice, emotion, race=bool(info and info.get("race")), fmt=openai_wire_fmt(info))
            else:
                raise TTSUnavailable(f"unknown TTS provider '{p}'")
            first = next(gen)
        except (TTSUnavailable, StopIteration) as e:
            errors.append(f"{p}: {e or 'empty'}")
            if "empty" not in str(e):  # one odd text with no audio is not an outage
                if p == main and sticky:
                    if info and info.get("background"):   # warm-up: no outage signal, no fallback clip needed
                        raise TTSUnavailable(f"{p}: {e}") from None
                    _tts_main_strike(str(e) or "empty audio")
                else:
                    _tts_mark_dead(p, str(e) or "empty audio")
            continue
        _TTS_DEAD.pop(p, None)
        _TTS_LAST_USED["provider"] = p
        if info is not None:
            info["provider"] = p
        yield first
        yield from gen
        return
    raise TTSUnavailable(" | ".join(errors)[:400])


# ElevenLabs: Neha's cloned voice (instant voice clone of her consented reference recording) for every reply,
# Hindi, English and Hinglish alike. Make the clone once with human_bot/tools/make_eleven_voice.py, then
#   ELEVENLABS_API_KEY=...  ELEVENLABS_VOICE_ID=<printed id>  HUMAN_BOT_TTS_PROVIDER=elevenlabs,edge
# Flash v2.5 answers in ~0.3-0.5 s and speaks Hindi; streamed MP3 so playback starts before the clip ends.
ELEVEN_KEY = os.getenv("ELEVENLABS_API_KEY") or os.getenv("elevenlabs_api_key") or ""
ELEVEN_VOICE = os.getenv("ELEVENLABS_VOICE_ID", "")
ELEVEN_MODEL = os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
ELEVEN_FORMAT = os.getenv("ELEVENLABS_FORMAT", "mp3_44100_64")


def _elevenlabs_stream(text: str) -> Iterator[bytes]:
    if not ELEVEN_KEY or not ELEVEN_VOICE:
        raise TTSUnavailable("ELEVENLABS_API_KEY / ELEVENLABS_VOICE_ID not set")
    body = json.dumps({"text": text, "model_id": ELEVEN_MODEL,
                       "voice_settings": {"stability": 0.5, "similarity_boost": 0.85, "style": 0.0,
                                          "use_speaker_boost": True}}).encode()
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/stream?output_format={ELEVEN_FORMAT}",
        data=body, method="POST",
        headers={"xi-api-key": ELEVEN_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    try:
        resp = urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as ex:
        raise TTSUnavailable(f"elevenlabs {ex.code}: {ex.read()[:160].decode('utf-8', 'ignore')}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as ex:
        raise TTSUnavailable(f"elevenlabs: {str(ex)[:120]}") from None
    with resp:
        while True:
            chunk = resp.read(4096)
            if not chunk:
                return
            yield chunk


# TTS circuit breaker: when Edge is blocked every sentence used to wait the full 30 s deadline before
# the card fell back to the browser voice. A failed provider is skipped for 60 s instead, so the
# fallback is immediate; the next attempt after that re-opens it when the service is back.
_TTS_DEAD: dict[str, tuple[float, str]] = {}
_TTS_DEAD_S = 60.0


def _tts_is_dead(p: str) -> bool:
    rec = _TTS_DEAD.get(p)
    return bool(rec) and time.time() - rec[0] < _TTS_DEAD_S


def _tts_mark_dead(p: str, why: str) -> None:
    if p not in _TTS_DEAD:
        print(f"[tts] '{p}' skipped for {int(_TTS_DEAD_S)} s: {why[:120]}", file=sys.stderr, flush=True)
    _TTS_DEAD[p] = (time.time(), why[:160])


def synthesize(text: str, voice: str | None = None, fmt: str = "wav", emotion: str = "neutral") -> bytes:
    return b"".join(synthesize_stream(text, voice, fmt, emotion))


def tts_status() -> str:
    def one(p: str) -> str:
        if p == "gemini":
            return f"gemini:{GEMINI_TTS_MODEL}/{GEMINI_TTS_VOICE}" if GEMINI_KEY else "gemini(no key)"
        if p == "groq":
            return f"groq:{TTS_MODEL}/{TTS_VOICE}" if GROQ_KEY else "groq(no key)"
        if p == "edge":
            return f"edge:{EDGE_VOICE_EN}|{EDGE_VOICE_HI}"
        if p == "elevenlabs":
            return f"elevenlabs:{ELEVEN_MODEL}/neha" if ELEVEN_KEY and ELEVEN_VOICE else "elevenlabs(no key or voice id)"
        if p == "openai":
            return f"openai:{_OPENAI['model']}/{OPENAI_VOICE}" if OPENAI_TTS_KEY else "openai(no key)"
        return f"unknown({p})"
    used = _TTS_LAST_USED.get("provider")
    down = f"  [{TTS_CHAIN[0]} down, sticky fallback]" if len(TTS_CHAIN) > 1 and _tts_main_down() else ""
    return " -> ".join(one(p) for p in TTS_CHAIN) + (f"  [last used: {used}]" if used else "") + down  # ASCII: cp1252 consoles
