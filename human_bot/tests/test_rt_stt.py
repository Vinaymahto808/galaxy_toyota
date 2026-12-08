"""Streaming STT (llm/rt_stt.py + GET /stt/stream, LATENCY 2026-12-03): WebSocket framing, the OpenAI realtime
transcription session it opens, the relay's early/final messages, the guards, and the card's batch fallback.
No network: the upstream is a fake."""
import json
import socket
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from llm import rt_stt  # noqa: E402

EMBED = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")


def _pair():
    a, b = socket.socketpair()
    fa, fb = a.makefile("rb"), b.makefile("rb")
    client = rt_stt.WS(fa.read, a.sendall, a.close, client=True)     # the browser end masks what it sends
    server = rt_stt.WS(fb.read, b.sendall, b.close, client=False)
    return client, server


class FakeUpstream:
    """Stands in for the OpenAI socket: a commit is answered with committed + streamed words + completed."""
    instances: list = []
    transcript = "AC service mein kitna time lagega?"

    def __init__(self, key, model=None, prompt=None, on_event=None, url=None):
        self.prompt, self.on_event, self.pending, self.alive, self.cleared = prompt, on_event, 0, True, 0
        self.n = 0
        FakeUpstream.instances.append(self)

    def set_prompt(self, p):
        self.prompt = p

    def append(self, pcm):
        self.pending += len(pcm)

    def commit(self):
        if self.pending < rt_stt.MIN_COMMIT_BYTES:
            self.clear()
            return False
        self.pending = 0
        self.n += 1
        iid = f"item_{self.n}"
        self.on_event({"type": "input_audio_buffer.committed", "item_id": iid})
        self.on_event({"type": "conversation.item.input_audio_transcription.delta", "item_id": iid, "delta": "AC service"})
        self.on_event({"type": "conversation.item.input_audio_transcription.completed", "item_id": iid,
                       "transcript": FakeUpstream.transcript})
        return True

    def clear(self):
        self.pending = 0
        self.cleared += 1

    def close(self):
        self.alive = False


class Framing(unittest.TestCase):
    def test_accept_key_rfc6455_example(self):
        self.assertEqual(rt_stt.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_roundtrip_masked_text_binary_and_large(self):
        c, s = _pair()
        c.send_json({"type": "commit", "seq": 3})
        c.send(b"\x01\x02" * 40000)                         # > 65535 bytes: 64-bit length
        self.assertEqual(s.recv(), (rt_stt.OP_TEXT, b'{"type": "commit", "seq": 3}'))
        op, data = s.recv()
        self.assertEqual((op, len(data), data[:4]), (rt_stt.OP_BIN, 80000, b"\x01\x02\x01\x02"))
        s.send_json({"type": "final", "text": "हाँ"})       # server -> browser: unmasked, UTF-8
        self.assertEqual(json.loads(c.recv()[1]), {"type": "final", "text": "हाँ"})
        c.close()
        with self.assertRaises(rt_stt.WSClosed):
            s.recv()

    def test_ping_is_answered(self):
        c, s = _pair()
        c.send(b"hi", rt_stt.OP_PING)
        c.send_json({"x": 1})
        self.assertEqual(json.loads(s.recv()[1]), {"x": 1})   # the ping was answered (pong) inside recv


class Session(unittest.TestCase):
    def test_session_update_is_a_transcription_session_without_server_vad(self):
        u = rt_stt.session_update("gpt-4o-mini-transcribe", "Haan ji, meri gaadi")
        self.assertEqual(u["type"], "session.update")
        a = u["session"]["audio"]["input"]
        self.assertEqual(u["session"]["type"], "transcription")
        self.assertEqual(a["format"], {"type": "audio/pcm", "rate": 24000})
        self.assertIsNone(a["turn_detection"])               # the card's VAD commits
        self.assertEqual(a["transcription"], {"model": "gpt-4o-mini-transcribe", "prompt": "Haan ji, meri gaadi"})

    def test_delay_only_for_live_model(self):
        with patch.object(rt_stt, "RT_DELAY", "minimal"):
            self.assertEqual(rt_stt.session_update("gpt-live-transcribe", None)["session"]["audio"]["input"]["transcription"],
                             {"model": "gpt-live-transcribe", "delay": "minimal"})
            self.assertNotIn("delay", rt_stt.session_update("gpt-4o-mini-transcribe", None)["session"]["audio"]["input"]["transcription"])


class RelayFlow(unittest.TestCase):
    def setUp(self):
        FakeUpstream.instances = []
        FakeUpstream.transcript = "AC service mein kitna time lagega?"
        self.c, s = _pair()
        self.scored = []

        def score(text, prefix, final):
            self.scored.append((text, final))
            return text, {"eot": 0.9, "eot_threshold": 0.5}

        with patch.object(rt_stt, "Upstream", FakeUpstream):
            self.relay = rt_stt.Relay(s, "k", prompt_fn=lambda: "P", score=score)
            self.t = threading.Thread(target=self.relay.run, daemon=True)
            self.t.start()
            self.assertEqual(json.loads(self.c.recv()[1])["type"], "ready")

    def tearDown(self):
        self.c.close()
        self.t.join(2)

    def _msgs(self, n):
        return [json.loads(self.c.recv()[1]) for _ in range(n)]

    def _until_final(self):
        out = []
        while not out or out[-1]["type"] != "final":
            out.append(json.loads(self.c.recv()[1]))
        return out

    def test_commit_gives_final_with_score(self):
        self.c.send(bytes(24000 * 2 * 3))                    # 3 s of audio
        self.c.send_json({"type": "commit", "seq": 7, "prefix": ""})
        m = self._until_final()[-1]
        self.assertEqual((m["seq"], m["text"], m["eot"]), (7, "AC service mein kitna time lagega?", 0.9))
        self.assertIn(("AC service mein kitna time lagega?", True), self.scored)

    def test_too_little_audio_answers_empty_at_once(self):
        self.c.send(bytes(1000))
        self.c.send_json({"type": "commit", "seq": 1})
        self.assertEqual(self._msgs(1)[0], {"type": "final", "seq": 1, "text": "", "ms": 0})

    def test_invented_long_text_is_dropped(self):
        # 2026-12-03: a 0.3 s "haan" came back as the whole 20-word prompt
        FakeUpstream.transcript = ("Haan ji, meri gaadi ki service karwani hai, brake se awaaz aa rahi hai, AC thanda "
                                   "nahi kar raha, pickup kab hoga, kitna lagega.")
        self.c.send(bytes(int(24000 * 2 * 0.8)))
        self.c.send_json({"type": "commit", "seq": 2})
        msgs = self._until_final()
        self.assertEqual(msgs[-1]["text"], "")
        self.assertFalse([m for m in msgs if m["type"] == "early"])     # 0.8 s of audio: no streamed guess either

    def test_start_updates_prompt_and_clear_clears(self):
        self.c.send_json({"type": "start"})
        self.c.send_json({"type": "clear"})
        self.c.send(bytes(10))
        self.c.send(bytes(24000 * 2))
        self.c.send_json({"type": "commit", "seq": 4})
        self._until_final()
        up = FakeUpstream.instances[-1]
        self.assertEqual(up.prompt, "P")
        self.assertGreaterEqual(up.cleared, 1)


class Route(unittest.TestCase):
    def setUp(self):
        import app  # noqa: PLC0415
        self.app = app

    def _h(self, headers, path="/stt/stream?session_id=nope"):
        app = self.app
        h = app.Handler.__new__(app.Handler)
        h.client_address = ("10.0.0.5", 50000)
        h.headers = headers
        h.path = path
        out = {}
        h._json = lambda code, body: out.update(code=code, body=body)
        return h, out

    def test_off_flag_404(self):
        h, out = self._h({"Upgrade": "websocket", "Sec-WebSocket-Key": "x"})
        with patch.object(self.app.rt_stt, "STREAM_ON", False):
            h._stt_stream()
        self.assertEqual(out["code"], 404)

    def test_needs_upgrade_and_known_session(self):
        with patch.object(self.app, "_stt_stream_on", lambda: True):
            h, out = self._h({})
            h._stt_stream()
            self.assertEqual(out["code"], 400)
            h, out = self._h({"Upgrade": "websocket", "Sec-WebSocket-Key": "x"})
            h._stt_stream()
            self.assertEqual(out["code"], 403)               # no live conversation: no OpenAI socket

    def test_health_names_the_flag_without_keys(self):
        self.assertIn('"stt_stream": _stt_stream_on()', Path(self.app.__file__).read_text(encoding="utf-8"))


class Card(unittest.TestCase):
    def test_batch_switch_and_fallback_stay(self):
        self.assertIn('q.get("stt") === "batch"', EMBED)          # ?stt=batch forces the old path
        self.assertIn('"/stt/stream?session_id="', EMBED)
        self.assertIn("RT.turn && RT.on ? rtCommit() : sttUpload(curBlob(), true)", EMBED)
        self.assertIn("text = await sttUpload(b)", EMBED)          # a streamed turn without words still gets /stt

    def test_no_key_in_card(self):
        self.assertNotIn("api.openai.com", EMBED)            # the browser talks to our relay only
        self.assertNotIn("Bearer", EMBED)


if __name__ == "__main__":
    unittest.main()


class EchoGuards(unittest.TestCase):
    def test_early_prompt_run_is_held_back(self):
        import app  # noqa: PLC0415
        self.assertTrue(app._rt_prompt_run("Haan, meri gaadi ki service karwani", None))
        self.assertFalse(app._rt_prompt_run("AC service and repair mein kitna time", None))
        self.assertFalse(app._rt_prompt_run("Haan,", None))

    def test_early_words_need_more_audio_than_final(self):
        c = {"audio_s": 1.05}                            # pre-roll + a 0.3 s "haan" + 0.25 s quiet
        self.assertTrue(rt_stt.Relay._too_long(c, "Haan meri gaadi ki service karwani", early=True))
        self.assertTrue(rt_stt.Relay._too_long({"audio_s": 1.0}, "Haan, ji, meri ga", early=True))
        self.assertTrue(rt_stt.Relay._too_long(c, "Haan", early=True))          # short: wait for the transcript
        self.assertFalse(rt_stt.Relay._too_long(c, "Haan ji"))                  # ...which is used
        self.assertFalse(rt_stt.Relay._too_long({"audio_s": 2.5}, "Haan ji, Creta hai", early=True))
        self.assertFalse(rt_stt.Relay._too_long({"audio_s": 4.0}, "AC service and repair mein kitna time lagega?"))
