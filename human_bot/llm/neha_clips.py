"""Neha's cloned voice (IndicF5, made on Colab) for the bot's fixed sentences.

The clips are pre-made for known sentences only (backchannels, flow lines, fast answers). When the bot speaks a
sentence that has a clip, that clip is played; every other sentence still goes to Edge TTS.

    HUMAN_BOT_NEHA_CLIPS=<dir>   folder with index.json + *.mp3 (default human_bot/data/neha_clips)
    HUMAN_BOT_NEHA_VOICE=0       switch the clips off (default on when index.json exists)

Fill the folder with: python human_bot/tools/import_neha_clips.py <neha_out_lines.zip or folder>
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path

DIR = Path(os.getenv("HUMAN_BOT_NEHA_CLIPS") or Path(__file__).resolve().parents[1] / "data" / "neha_clips")
# With ElevenLabs as the main voice every reply already is Neha's clone; mixing in the IndicF5 clips would make
# her sound like two people, so they are off then unless HUMAN_BOT_NEHA_VOICE=1 asks for them.
# Same for OpenAI (2026-11-30): the clips are only mixed into the Edge voice. The chain's default depends on the
# keys (openai,edge when an OpenAI key is set), so it is read from llm.client, not from the env var alone.
try:
    from llm.client import TTS_CHAIN as _CHAIN  # noqa: PLC0415
    _MAIN = (_CHAIN or ["edge"])[0]
except Exception:  # noqa: BLE001
    _MAIN = (os.getenv("HUMAN_BOT_TTS_PROVIDER") or "edge").split(",")[0].strip().lower()
# 2026-12-01 owner: ONE voice for the whole conversation. The IndicF5 clips are a third voice next to Edge (they played
# for the fixed sentences, Edge for the rest), so they are off by default with every provider; HUMAN_BOT_NEHA_VOICE=1
# turns them back on (only sensible once every sentence can be made in the cloned voice).
ON = os.getenv("HUMAN_BOT_NEHA_VOICE", "0").lower() not in ("0", "false", "no", "off")

_LOCK = threading.Lock()
_EXACT: dict[str, str] = {}
_NORM: dict[str, str] = {}
_AUDIO: dict[str, bytes] = {}
_LOADED = False


def norm(text: str) -> str:
    """Case, spacing and end punctuation do not change what Neha says."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    return t.rstrip(" .,!?;:।")


def _load() -> None:
    global _LOADED
    with _LOCK:
        if _LOADED:
            return
        _LOADED = True
        if not ON:
            return
        try:
            index = json.loads((DIR / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for text, file in index.items():
            if (DIR / file).is_file():
                _EXACT[text] = file
                _NORM.setdefault(norm(text), file)
        if _EXACT:
            print(f"[neha] {len(_EXACT)} cloned-voice clips from {DIR}", file=sys.stderr, flush=True)


def clip(text: str) -> bytes | None:
    """Neha's MP3 for this exact sentence, or None (then Edge speaks it)."""
    if not _LOADED:
        _load()
    file = _EXACT.get(text) or _NORM.get(norm(text))
    if not file:
        return None
    hit = _AUDIO.get(file)
    if hit is None:
        try:
            hit = (DIR / file).read_bytes()
        except OSError:
            return None
        _AUDIO[file] = hit
    return hit


def status() -> dict:
    if not _LOADED:
        _load()
    return {"on": ON, "clips": len(_EXACT), "dir": DIR.name}
