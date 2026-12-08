"""Anam.ai real-time avatar (TEST integration, 2026-12-02): Neha's face lip-synced to OUR audio.

The browser never sees the API key. The server mints a short-lived session token for an "audio passthrough"
persona (POST https://api.anam.ai/v1/auth/session-token, personaConfig.enableAudioPassthrough = true): Anam's own
LLM, TTS and microphone are not used. The card keeps our answer text, our booking flow and our page navigation, and
streams the same OpenAI "marin" clip it would play locally as PCM16 24 kHz mono into the Anam session
(@anam-ai/js-sdk createAgentAudioInputStream), so the conversation keeps ONE voice.

Off by default. It answers only when the server is started with one of:
    HUMAN_BOT_AVATAR_PROVIDER=anam      or      HUMAN_BOT_ANAM_TEST=1
and the card asks for it (/embed?...&avatar=anam). Keys (voice_clone/.env, git-ignored, never printed):
    ANAM_API_KEY=...   ANAM_AVATAR_ID=58ca7b75-...   (Neha, face1, black ACR polo; created in Anam Lab)
Free plan: 30 min/month, 1 concurrent session, 3-min sessions, "Powered by Anam" badge, no commercial use.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.anam.ai/v1"
ENV_FILE = Path(__file__).resolve().parents[2] / "voice_clone" / ".env"
# Galaxy Toyota copy: its keys live in the project's root .env (D:\galaxy_toyota_bot\.env, git-ignored), incl. its own
# ANAM_AVATAR_ID (Neha in the Toyota uniform). Never the ACR avatar.
ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
# free plan: sessions end at 3 min; stay under it so the card, not Anam, decides when the face goes back to 2D
MAX_SESSION_S = 170
MIN_GAP_S = 8.0          # one session at a time on the free plan: a burst of /avatar/start calls must not mint many
_LOCK = threading.Lock()
_STATE: dict[str, object] = {"last_error": None, "sessions": 0, "last_start": 0.0}


class AvatarUnavailable(RuntimeError):
    pass


def _env(name: str) -> str:
    """Environment first, then voice_clone/.env (the value is never logged or returned to a client)."""
    v = os.getenv(name)
    if v:
        return v.strip()
    for env_file in (ROOT_ENV_FILE, ENV_FILE):
        try:
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, val = line.split("=", 1)
                    if k.strip() == name:
                        return val.strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def enabled() -> bool:
    """Server-side switch: without it a visitor adding ?avatar=anam cannot spend the account's minutes."""
    return (os.getenv("HUMAN_BOT_AVATAR_PROVIDER") or "").lower() == "anam" or os.getenv("HUMAN_BOT_ANAM_TEST") == "1"


def avatar_id() -> str:
    return _env("ANAM_AVATAR_ID")


def status() -> dict:
    if not enabled():
        return {"provider": "anam", "ready": False, "note": "set HUMAN_BOT_ANAM_TEST=1 (or HUMAN_BOT_AVATAR_PROVIDER=anam)"}
    if not _env("ANAM_API_KEY"):
        return {"provider": "anam", "ready": False, "note": "ANAM_API_KEY missing"}
    if not avatar_id():
        return {"provider": "anam", "ready": False, "note": "ANAM_AVATAR_ID missing"}
    return {"provider": "anam", "ready": True, "avatar_id": avatar_id(), "sessions": _STATE["sessions"], "last_error": _STATE["last_error"]}


def token_body(avatar: str, max_s: int | None = None) -> dict:
    """Session-token request for an audio-passthrough persona: Anam renders the face, we supply every word of audio."""
    secs = int(max_s or os.getenv("HUMAN_BOT_ANAM_MAX_S") or MAX_SESSION_S)
    return {
        "personaConfig": {
            "avatarId": avatar,
            "enableAudioPassthrough": True,
            "maxSessionLengthSeconds": max(20, min(secs, MAX_SESSION_S)),
        },
        "expiresInSeconds": 120,   # the shortest allowed: the token only has to reach this card and start once
        "maxSessions": 1,
        "clientLabel": "toyota-neha-test",
        # 2026-12-03 owner "9:16 jaise Neha": Cara 4 models also render PORTRAIT 768x1152 (docs: introduction/models)
        # - the card's 9:16 crop is then 648x1152 px of a portrait frame instead of 432x768 of a landscape one.
        # HUMAN_BOT_ANAM_PORTRAIT=0 → the landscape 1152x768. Top bitrate pinned (adaptive dropped to 576x384).
        "sessionOptions": {**({"videoWidth": 1152, "videoHeight": 768} if os.getenv("HUMAN_BOT_ANAM_PORTRAIT") == "0"
                               else {"videoWidth": 768, "videoHeight": 1152}),
                           "videoQuality": os.getenv("HUMAN_BOT_ANAM_QUALITY", "high")},
    }


_PHASE = re.compile(r"[a-z_]{1,24}")


def start_log_line(body: dict) -> str:
    """One sanitised log line from the card's /avatar/log report: result, short reason, phase timings."""
    body = body if isinstance(body, dict) else {}
    phases = body.get("phases") if isinstance(body.get("phases"), dict) else {}
    parts = []
    for k, v in list(phases.items())[:20]:
        if isinstance(k, str) and _PHASE.fullmatch(k) and isinstance(v, (int, float)) and 0 <= v < 1e7:
            parts.append(f"{k}={int(v)}")
    result = body.get("result") if body.get("result") in ("ok", "failed") else "?"
    reason = re.sub(r"[^A-Za-z0-9 _.:,()/-]", "", str(body.get("reason") or ""))[:120]
    return (f"start {result} warm={1 if body.get('warm') is True else 0} mobile={1 if body.get('mobile') is True else 0} "
            f"{' '.join(parts)}" + (f" reason={reason!r}" if reason else ""))


def _post(url: str, body: dict, key: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "human_bot/1.0 (+avatar)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        raise AvatarUnavailable(f"Anam HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise AvatarUnavailable(f"Anam unreachable: {type(e).__name__}") from e


def start_stream() -> dict:
    """→ {provider:'anam', session_token, avatar_id, max_s}; the browser connects with @anam-ai/js-sdk."""
    if not enabled():
        raise AvatarUnavailable("Anam avatar is off on this server")
    key, avatar = _env("ANAM_API_KEY"), avatar_id()
    if not key or not avatar:
        raise AvatarUnavailable("ANAM_API_KEY / ANAM_AVATAR_ID missing")
    with _LOCK:
        now = time.monotonic()
        if now - float(_STATE["last_start"]) < MIN_GAP_S:
            raise AvatarUnavailable("Anam session just started; try again shortly")
        _STATE["last_start"] = now
    body = token_body(avatar)
    try:
        try:
            res = _post(f"{API}/auth/session-token", body, key)
        except AvatarUnavailable as e:
            if not any(f"HTTP {c}" in str(e) for c in (400, 403, 422)):
                raise
            body.pop("sessionOptions", None)   # an option this plan refuses: the default video, not no video
            res = _post(f"{API}/auth/session-token", body, key)
    except AvatarUnavailable as e:
        _STATE["last_error"] = str(e).replace(key, "***")[:300]
        raise AvatarUnavailable(_STATE["last_error"]) from e
    tok = res.get("sessionToken") if isinstance(res, dict) else None
    if not tok:
        _STATE["last_error"] = "Anam returned no session token"
        raise AvatarUnavailable(_STATE["last_error"])
    _STATE["sessions"] = int(_STATE["sessions"]) + 1
    _STATE["last_error"] = None
    return {"provider": "anam", "session_token": tok, "avatar_id": avatar,
            "max_s": body["personaConfig"]["maxSessionLengthSeconds"]}
