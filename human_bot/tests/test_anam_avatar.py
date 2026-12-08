"""Anam TEST integration: off by default, audio-passthrough token body, key never leaks, card wiring stays small."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from llm import anam_avatar  # noqa: E402


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("HUMAN_BOT_ANAM_TEST", raising=False)
    monkeypatch.delenv("HUMAN_BOT_AVATAR_PROVIDER", raising=False)
    anam_avatar._STATE.update(last_error=None, sessions=0, last_start=0.0)


def test_off_by_default():
    assert anam_avatar.enabled() is False
    assert anam_avatar.status()["ready"] is False
    with pytest.raises(anam_avatar.AvatarUnavailable):
        anam_avatar.start_stream()


def test_token_body_is_audio_passthrough_and_capped():
    b = anam_avatar.token_body("av-1", max_s=999)
    pc = b["personaConfig"]
    assert pc["avatarId"] == "av-1" and pc["enableAudioPassthrough"] is True
    assert "voiceId" not in pc and "llmId" not in pc          # our voice and our LLM, never Anam's
    assert pc["maxSessionLengthSeconds"] <= 170                # free plan cuts sessions at 3 min
    assert b["expiresInSeconds"] == 120 and b["maxSessions"] == 1
    # 9:16 card: the portrait cara-4 frame (768x1152) is asked for so the crop stays sharp
    assert b["sessionOptions"]["videoWidth"] == 768 and b["sessionOptions"]["videoHeight"] == 1152


def test_refused_video_options_retry_without_them(monkeypatch):
    monkeypatch.setenv("HUMAN_BOT_ANAM_TEST", "1")
    monkeypatch.setenv("ANAM_API_KEY", "sk-secret-123")
    monkeypatch.setenv("ANAM_AVATAR_ID", "av-1")
    bodies = []

    def fake_post(url, body, key, timeout=15.0):
        bodies.append(dict(body))
        if "sessionOptions" in body:
            raise anam_avatar.AvatarUnavailable("Anam HTTP 403: plan does not permit option")
        return {"sessionToken": "jwt.tok"}

    monkeypatch.setattr(anam_avatar, "_post", fake_post)
    assert anam_avatar.start_stream()["session_token"] == "jwt.tok"
    assert len(bodies) == 2 and "sessionOptions" not in bodies[1]


def test_start_log_line_is_sanitised():
    line = anam_avatar.start_log_line({"result": "failed", "reason": "timed out <script>", "warm": True, "mobile": False,
                                       "phases": {"token": 120.4, "first_frame": 9000, "Bad Key!": 5, "x": "str", "neg": -1}})
    assert line.startswith("start failed warm=1 mobile=0")
    assert "token=120" in line and "first_frame=9000" in line
    assert "Bad Key" not in line and "x=" not in line and "neg=" not in line and "<" not in line
    assert anam_avatar.start_log_line("junk").startswith("start ? warm=0")


def test_widget_prewarms_anam_card_and_unloads_it():
    js = (ROOT / "web" / "widget.js").read_text(encoding="utf-8")
    assert "function prewarm()" in js and '"&warm=1"' in js and "autostart=0" in js
    assert "45000" in js and 'frame.src = "about:blank"' in js          # unused warm session closed (free minutes)
    html = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
    assert 'ANAM_WARM && !state.active) { anamUnmute(); start(); }' in html
    assert "if (LIVE.anam) return false;" in html                       # never two Anam sessions at once
    assert ".stage.anamwait video.live { display:block !important;" in html   # frames render while connecting


def test_card_streams_audio_to_anam():
    html = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
    # progressive MP3 decode while /tts streams, next sentence prefetched, sentences joined in one Anam sequence
    assert "new AudioDecoder(" in html and "function anamJob(" in html and "function anamArmEnd(" in html
    assert "if (ANAM_STREAM && LIVE.anam && LIVE.on && text && ttsAvailable())" in html
    assert 'get("anamstream") !== "0"' in html                 # A/B + kill switch: the old whole-clip path
    # 9:16: the 3:2 frame fills the portrait card (cover), the credit stays visible
    assert ".stage.live.anam video.live { inset:0; width:100%; height:100%;" in html and "Powered by Anam" in html


def test_start_mints_token_without_leaking_key(monkeypatch):
    monkeypatch.setenv("HUMAN_BOT_ANAM_TEST", "1")
    monkeypatch.setenv("ANAM_API_KEY", "sk-secret-123")
    monkeypatch.setenv("ANAM_AVATAR_ID", "av-1")
    seen = {}

    def fake_post(url, body, key, timeout=15.0):
        seen.update(url=url, body=body, key=key)
        return {"sessionToken": "jwt.tok"}

    monkeypatch.setattr(anam_avatar, "_post", fake_post)
    out = anam_avatar.start_stream()
    assert out == {"provider": "anam", "session_token": "jwt.tok", "avatar_id": "av-1", "max_s": 170}
    assert seen["url"].endswith("/auth/session-token") and seen["key"] == "sk-secret-123"
    assert "sk-secret-123" not in str(out)
    # a burst of starts does not mint a second session (free plan: one at a time)
    with pytest.raises(anam_avatar.AvatarUnavailable):
        anam_avatar.start_stream()


def test_error_text_never_contains_key(monkeypatch):
    monkeypatch.setenv("HUMAN_BOT_ANAM_TEST", "1")
    monkeypatch.setenv("ANAM_API_KEY", "sk-secret-123")
    monkeypatch.setenv("ANAM_AVATAR_ID", "av-1")

    def boom(url, body, key, timeout=15.0):
        raise anam_avatar.AvatarUnavailable("Anam HTTP 401: bad key sk-secret-123")

    monkeypatch.setattr(anam_avatar, "_post", boom)
    with pytest.raises(anam_avatar.AvatarUnavailable) as e:
        anam_avatar.start_stream()
    assert "sk-secret-123" not in str(e.value)


def test_card_loads_anam_only_on_flag():
    html = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
    assert 'get("live") === "anam"' in html and "anam-avatar.bundle.js" in html
    assert 'const wantLive = CLIP_SET === "did" || ANAM' in html
    assert "ANAM_API_KEY" not in html
    assert (ROOT / "web" / "anam-avatar.bundle.js").is_file()
