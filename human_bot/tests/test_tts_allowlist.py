"""2026-11-30: a warmed fast-path answer was refused by /tts after a restart because KNOWN_TTS is in-memory
only. A clip in the on-disk cache is just as server-produced as a remembered text, so it must be speakable."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


class TtsTextAllowed(unittest.TestCase):
    def setUp(self):
        import app  # noqa: PLC0415
        self.app = app

    def test_known_text_and_open_mode(self):
        app = self.app
        with patch.object(app, "KNOWN_TTS", {"haan ji": None}):
            self.assertTrue(app.tts_text_allowed("haan ji", None))
            self.assertFalse(app.tts_text_allowed("not produced here", None))
        with patch.object(app, "TTS_OPEN", True):
            self.assertTrue(app.tts_text_allowed("anything", None))

    def test_cached_clip_is_allowed_and_remembered(self):
        app = self.app
        text = "pickup aur drop complimentary hai, poore Delhi NCR mein."
        cached = app.tts_key(text, None, app.emotion_of(text))
        remembered = []

        def hit(key):
            return b"mp3" if key == cached else None

        with patch.object(app, "KNOWN_TTS", {}), patch.object(app, "tts_cached", side_effect=hit), \
                patch.object(app, "remember_tts_text", side_effect=remembered.append):
            self.assertTrue(app.tts_text_allowed(text, None))
        self.assertEqual(remembered, [text])

    def test_uncached_unknown_text_is_rejected(self):
        app = self.app
        with patch.object(app, "KNOWN_TTS", {}), patch.object(app, "tts_cached", return_value=None):
            self.assertFalse(app.tts_text_allowed("a sentence nobody produced", None))

    def test_tts_cache_key_tracks_edge_prosody_and_preserves_text(self):
        from llm import client

        app = self.app
        text = "Haan ji, main check karti hoon."
        with patch.object(client, "TTS_CHAIN", ["edge"]), patch.object(client, "EDGE_RATE", "+12%"):
            fast_key = app.tts_key(text)
        with patch.object(client, "TTS_CHAIN", ["edge"]), patch.object(client, "EDGE_RATE", "+0%"):
            natural_key = app.tts_key(text)
        self.assertNotEqual(fast_key, natural_key)
        self.assertEqual(app._tts_text_from_key(natural_key), text)


if __name__ == "__main__":
    unittest.main()
