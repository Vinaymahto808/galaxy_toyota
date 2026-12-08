"""2026-12-02 latency: the turn's first sentence event says whether its clip still has to be synthesized ("cold"), so
the card can say the turn's cached backchannel at once instead of ~1 s of silence (OpenAI first byte)."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


class FirstClipCold(unittest.TestCase):
    def setUp(self):
        import app  # noqa: PLC0415
        self.app = app

    def test_ready_only_when_cached_or_streaming(self):
        app = self.app
        text = "Steering bhaari lagne ka matlab power steering fluid kam ho sakta hai."
        key = app.tts_key(text, None, "neutral")
        with patch.object(app, "TTS_CACHE", {}), patch.object(app, "TTS_INFLIGHT", {}), \
                patch.object(app, "tts_cached", return_value=None):
            self.assertFalse(app.first_clip_ready(text, None))
        with patch.object(app, "TTS_CACHE", {key: b"mp3"}):
            self.assertTrue(app.first_clip_ready(text, None))

        class Job:
            first_ms = None
        job = Job()
        with patch.object(app, "TTS_CACHE", {}), patch.object(app, "TTS_INFLIGHT", {key: job}), \
                patch.object(app, "tts_cached", return_value=None):
            self.assertFalse(app.first_clip_ready(text, None))      # still waiting for its first byte
            job.first_ms = 900
            self.assertTrue(app.first_clip_ready(text, None))

    def test_sentence_event_carries_the_flag(self):
        app = self.app
        h = app.Handler.__new__(app.Handler) if hasattr(app, "Handler") else None
        if h is None:
            self.skipTest("no Handler class")
        h.wfile = io.BytesIO()
        h._tm = None
        with patch.object(app, "first_clip_ready", return_value=False):
            h._sse("sentence", {"text": "Daal sakte hain.", "index": 0, "emotion": "neutral", "voice": None})
        with patch.object(app, "first_clip_ready", return_value=True):
            h._sse("sentence", {"text": "Ji, samajh gayi.", "index": 0, "emotion": "neutral", "voice": None})
            h._sse("backchannel", {"text": "haan ji", "voice": None})
        events = [json.loads(b.split("data: ", 1)[1]) for b in h.wfile.getvalue().decode().split("\n\n") if "data: " in b]
        self.assertIs(events[0]["cold"], True)
        self.assertIs(events[1]["cold"], False)
        self.assertNotIn("cold", events[2])


if __name__ == "__main__":
    unittest.main()
