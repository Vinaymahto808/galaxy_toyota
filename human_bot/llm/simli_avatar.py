"""Mint a short-lived Simli browser token through the official npm SDK."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

KEY = os.getenv("SIMLI_API_KEY") or os.getenv("simli_api_key") or ""
PROVIDER = (os.getenv("HUMAN_BOT_AVATAR_PROVIDER") or "").lower()
FACE_ID = os.getenv("SIMLI_FACE_ID", "14c60d62-6ebf-424d-b626-1f4f91c33b04")
TOKEN_HELPER = Path(__file__).resolve().parents[1] / "server" / "simli_token.mjs"
NODE_BIN = os.getenv("SIMLI_NODE_BIN", "node")
_STATE: dict[str, object] = {"last_error": None, "sessions": 0}


class AvatarUnavailable(RuntimeError):
    pass


def enabled() -> bool:
    return PROVIDER == "simli"


def status() -> dict:
    if not enabled():
        return {"provider": "puppet", "ready": False, "note": "set HUMAN_BOT_AVATAR_PROVIDER=simli to enable the Simli stream"}
    if not KEY:
        return {"provider": "simli", "ready": False, "note": "SIMLI_API_KEY missing"}
    if not shutil.which(NODE_BIN):
        return {"provider": "simli", "ready": False, "note": "Node.js is required to mint Simli session tokens"}
    if not TOKEN_HELPER.is_file():
        return {"provider": "simli", "ready": False, "note": "Simli token helper is missing"}
    return {"provider": "simli", "ready": True, "face_id": FACE_ID, "sessions": _STATE["sessions"], "last_error": _STATE["last_error"]}


def _token(face_id: str) -> dict:
    if not KEY:
        raise AvatarUnavailable("SIMLI_API_KEY missing")
    env = os.environ.copy()
    env["SIMLI_API_KEY"] = KEY
    env["SIMLI_FACE_ID"] = face_id
    try:
        result = subprocess.run(
            [NODE_BIN, str(TOKEN_HELPER)],
            capture_output=True,
            check=False,
            env=env,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        _STATE["last_error"] = f"Simli token helper failed: {e}"
        raise AvatarUnavailable(_STATE["last_error"]) from e
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "Simli token helper returned no error detail"
        _STATE["last_error"] = detail[:300]
        raise AvatarUnavailable(_STATE["last_error"])
    try:
        response = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        _STATE["last_error"] = "Simli token helper returned invalid JSON"
        raise AvatarUnavailable(_STATE["last_error"]) from e
    if not isinstance(response, dict):
        _STATE["last_error"] = "Simli token helper returned an invalid response"
        raise AvatarUnavailable(_STATE["last_error"])
    if not response.get("session_token") or response["session_token"] == "FAIL TOKEN":
        _STATE["last_error"] = "Simli did not return a session token"
        raise AvatarUnavailable(_STATE["last_error"])
    return response


def start_stream(face_id: str | None = None) -> dict:
    """→ {provider:'simli', session_token, face_id}; the browser connects with simli-client."""
    fid = (face_id or FACE_ID).strip()
    res = _token(fid)
    _STATE["sessions"] = int(_STATE["sessions"]) + 1
    _STATE["last_error"] = None
    return {
        "provider": "simli",
        "session_token": res["session_token"],
        "face_id": fid,
        "warnings": res.get("warnings", []),
    }
