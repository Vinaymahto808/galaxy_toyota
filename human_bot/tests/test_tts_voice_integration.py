"""VOICE-DEBUG 2026-11-30: end-to-end findings with OpenAI as the main voice and Edge as the fallback.

- a hung OpenAI cost 6 + 6 s of silence per sentence before the fallback spoke: retries stay inside one budget
- Edge, only the fallback now, was cold (14-22 s to first audio): the server keeps it warm
- two servers sharing data/tts_cache_openai collided on one ".tmp" name (WinError 32): unique temp names
- one voice per call: the IndicF5 clips stay out of an OpenAI call; the cache key changes with the OpenAI voice
"""
import importlib
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from llm import client  # noqa: E402

FAKE_KEY = "sk-test-NOT-A-REAL-KEY-1234567890"


class TimeoutConn:
    made: list = []

    def __init__(self, host, timeout=None):
        self.host, self.timeout, self.sock = host, timeout, None
        TimeoutConn.made.append(self)

    def request(self, *a, **k):
        raise TimeoutError("timed out")

    def close(self):
        pass


class OpenAIBudget(unittest.TestCase):
    def setUp(self):
        TimeoutConn.made = []
        self.ps = [patch("http.client.HTTPSConnection", TimeoutConn), patch.object(client, "OPENAI_TTS_KEY", FAKE_KEY),
                   patch.object(client, "_OPENAI_POOL", []), patch.object(client, "OPENAI_TTS_TIMEOUT", 6.0)]
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()

    def test_no_retry_when_budget_is_spent(self):
        with patch.object(client, "OPENAI_TTS_BUDGET", 1.0):
            with self.assertRaises(client.TTSUnavailable):
                client._openai_open("Ji, aapki gaadi ready hai.", None, "neutral")
        self.assertEqual(len(TimeoutConn.made), 1)

    def test_retry_gets_only_the_rest_of_the_budget(self):
        with patch.object(client, "OPENAI_TTS_BUDGET", 8.0):
            with self.assertRaises(client.TTSUnavailable):
                client._openai_open("Ji, aapki gaadi ready hai.", None, "neutral")
        self.assertEqual(len(TimeoutConn.made), 2)
        self.assertLessEqual(TimeoutConn.made[1].timeout, 6.0)
        self.assertGreaterEqual(TimeoutConn.made[1].timeout, 1.5)

    def test_default_budget_is_bounded(self):
        self.assertLessEqual(client.OPENAI_TTS_BUDGET, 2 * client.OPENAI_TTS_TIMEOUT)


class FallbackKeepWarm(unittest.TestCase):
    def setUp(self):
        import app
        self.app = app

    def _run(self, chain):
        calls = []

        class Stop(Exception):
            pass

        def fake_edge(text, voice=None, emotion="neutral", words=None):
            calls.append(text)
            yield b"\xff\xf3" + b"\0" * 500

        def stop(_s):
            raise Stop

        with patch.object(client, "TTS_CHAIN", chain), patch.object(client, "_edge_stream", fake_edge), \
                patch.dict("os.environ", {"HUMAN_BOT_EDGE_POOL": "0"}), patch.object(self.app.time, "sleep", stop):
            try:
                self.app.keep_fallback_voice_warm()
            except Stop:
                pass
        return calls

    def test_edge_is_kept_warm_when_it_is_only_the_fallback(self):
        self.assertEqual(len(self._run(["openai", "edge"])), 1)

    def test_nothing_to_do_when_edge_is_main_or_absent(self):
        self.assertEqual(self._run(["edge"]), [])
        self.assertEqual(self._run(["openai"]), [])
        self.assertEqual(self._run(["edge", "openai"]), [])


class DiskCacheTempNames(unittest.TestCase):
    def test_parallel_writers_of_one_key_all_land(self):
        import tempfile

        import app
        with tempfile.TemporaryDirectory() as d, patch.object(app, "TTS_DISK", Path(d)), patch.object(app, "TTS_DISK_ON", True):
            errs = []
            real_print = print

            def spy(*a, **k):
                if a and "disk cache write failed" in str(a[0]):
                    errs.append(a[0])
                real_print(*a, **k)

            with patch("builtins.print", spy):
                ts = [threading.Thread(target=app._disk_put, args=("k|same", b"\xff\xf3" + bytes([i]) * 900, [])) for i in range(8)]
                [t.start() for t in ts]
                [t.join() for t in ts]
            files = sorted(p.name for p in Path(d).iterdir())
            self.assertFalse([f for f in files if f.endswith(".tmp")], files)
            self.assertEqual(sum(f.endswith(".mp3") for f in files), 1)
            self.assertFalse([e for e in errs if "WinError 32" in e or "being used" in e], errs)


class OneVoicePerCall(unittest.TestCase):
    def test_neha_clips_off_when_openai_speaks(self):
        from llm import neha_clips
        with patch.object(client, "TTS_CHAIN", ["openai", "edge"]), patch.dict("os.environ", {}, clear=False) as env:
            env.pop("HUMAN_BOT_NEHA_VOICE", None)
            mod = importlib.reload(neha_clips)
            self.assertFalse(mod.ON)
        importlib.reload(neha_clips)

    def test_cache_profile_changes_with_openai_voice(self):
        with patch.object(client, "TTS_CHAIN", ["openai", "edge"]):
            with patch.object(client, "OPENAI_VOICE", "marin"):
                a = client.tts_cache_profile("openai")
            with patch.object(client, "OPENAI_VOICE", "coral"):
                b = client.tts_cache_profile("openai")
            self.assertNotEqual(a, b)
            self.assertNotEqual(a, client.tts_cache_profile("edge"))


if __name__ == "__main__":
    unittest.main()
