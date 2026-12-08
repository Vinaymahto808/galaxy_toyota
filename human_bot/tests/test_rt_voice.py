"""Galaxy Toyota speech-to-speech card (llm/rt_voice.py, /rt, /rt/session, /rt/tool, Anam passthrough)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from llm import rt_voice  # noqa: E402


class ToyotaRealtimeConfig(unittest.TestCase):
    def test_config_shape(self):
        cfg = rt_voice.session_config("You are Neha.", [], "prompt")
        self.assertEqual(cfg["model"], "gpt-realtime-2.1-mini")
        self.assertEqual(cfg["audio"]["output"]["voice"], "marin")
        self.assertEqual([t["name"] for t in cfg["tools"]], ["toyota_info", "book_request"])
        book = cfg["tools"][1]["parameters"]
        self.assertEqual(book["properties"]["kind"]["enum"], ["test_drive", "service", "insurance", "callback"])
        self.assertEqual(book["required"], ["kind", "name", "phone"])
        json.dumps(cfg)

    def test_sales_rule(self):
        # 2026-12-08 owner: "naya gaadi kharidna hai" was steered to servicing
        self.assertIn("a customer who wants to buy a new car is a sales customer", rt_voice.VOICE_RULES)
        self.assertIn("never steer them to servicing", rt_voice.VOICE_RULES)

    def test_routes_and_page(self):
        app = (ROOT / "server" / "app.py").read_text(encoding="utf-8")
        for s in ('elif path in ("/rt", "/rt.html"):', 'if path == "/rt/session":', 'if path == "/rt/tool":',
                  "toyota.info_answer(q, False, toyota.find_models(q))", "rec = toyota._file("):
            self.assertIn(s, app)
        page = (ROOT / "web" / "rt.html").read_text(encoding="utf-8")
        self.assertIn('pc.createDataChannel("oai-events")', page)
        self.assertIn('post("/avatar/start", { provider: "anam" })', page)
        self.assertIn("new AudioContext({ sampleRate: 24000 })", page)       # Anam's PCM16 24 kHz input
        self.assertIn("RT.anam.interrupt()", page)                           # barge-in stops the face too
        self.assertIn("voice.muted = !!RT.anam", page)                       # one voice: Anam plays it
        self.assertNotIn("api_key", page.lower())


if __name__ == "__main__":
    unittest.main()
