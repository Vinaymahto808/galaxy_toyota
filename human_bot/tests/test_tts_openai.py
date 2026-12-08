"""2026-11-30: OpenAI gpt-4o-mini-tts as Neha's main voice, Edge as a STICKY fallback (the voice must not flip
back and forth inside one call), clips cached under the voice that spoke them. All HTTP is mocked."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from llm import client  # noqa: E402

FAKE_KEY = "sk-test-NOT-A-REAL-KEY-1234567890"
MP3 = b"\xff\xf3" + b"\x00" * 3000


class FakeResp:
    def __init__(self, status=200, body=MP3, chunk=1024):
        self.status, self._body, self._chunk, self.will_close = status, body, chunk, False

    def read(self, n=None):
        if n is None:
            out, self._body = self._body, b""
            return out
        out, self._body = self._body[:n], self._body[n:]
        return out

    def read1(self, n=8192):
        return self.read(min(n, self._chunk))


class FakeConn:
    """Stands in for http.client.HTTPSConnection; `script` is a list of FakeResp (or exceptions) in call order."""
    script: list = []
    requests: list = []

    def __init__(self, host, timeout=None):
        self.host, self.timeout, self.sock = host, timeout, None

    def request(self, method, path, body, headers):
        FakeConn.requests.append({"path": path, "body": json.loads(body), "headers": headers})
        self._next = FakeConn.script.pop(0)
        if isinstance(self._next, Exception):
            raise self._next

    def getresponse(self):
        return self._next

    def close(self):
        pass


class OpenAITTSBase(unittest.TestCase):
    def setUp(self):
        FakeConn.script, FakeConn.requests = [], []
        self.patches = [
            patch("http.client.HTTPSConnection", FakeConn),
            patch.object(client, "OPENAI_TTS_KEY", FAKE_KEY),
            patch.object(client, "OPENAI_VOICE", "marin"),
            patch.dict(client._OPENAI, {"model": "gpt-4o-mini-tts"}),
            patch.object(client, "_OPENAI_POOL", []),
            patch.dict(client._TTS_STICKY, {"down": False, "since": 0.0, "why": "", "hold": 0.0}),
            patch.dict(client._TTS_DEAD, {}, clear=True),
            patch.object(client, "_TTS_STRIKES", []),
            patch.dict(client._TTS_LIVE, {"n": 0}),
            patch.object(client.netpool, "resolve_ok", lambda *a, **k: True),   # no real DNS in unit tests
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()


class SpokenText(unittest.TestCase):
    def test_prices_become_hindi_words_and_phone_two_groups(self):
        t = client.openai_spoken_text("AC service ₹2,499 se, call 9810452763 par.")
        self.assertIn("do hazaar chaar sau ninyaanve rupaye", t)
        self.assertIn("98104 52763", t)
        self.assertNotIn("₹", t)

    def test_slash_dash_amount_and_idempotent(self):
        t = client.openai_spoken_text("Wash 1,500/- mein.")
        self.assertIn("ek hazaar paanch sau rupaye", t)
        self.assertEqual(client.openai_spoken_text(t), t)

    def test_english_customer_keeps_english_amount(self):
        self.assertIn("2 thousand 499 rupees", client.openai_spoken_text("₹2,499", english=True))

    def test_phone_forms(self):
        self.assertEqual(client.openai_spoken_text("+91 70428 16953"), "70428 16953")
        self.assertEqual(client.openai_spoken_text("number 9 8 1 0 4 5 2 7 6 3 sahi?"), "number 98104 52763 sahi?")
        self.assertEqual(client.openai_spoken_text("order 12345678901234"), "order 12345678901234")

    def test_hindi_number(self):
        self.assertEqual(client.hindi_number(2499), "do hazaar chaar sau ninyaanve")
        self.assertEqual(client.hindi_number(250000), "do lakh pachaas hazaar")
        self.assertEqual(client.hindi_number(12345678), "ek crore teis lakh paintaalees hazaar chhe sau athattar")
        self.assertEqual(len(client._HI_1_99), 100)

    @patch.object(client, "OPENAI_TTS_ONE_STYLE", False)   # the per-emotion styles, opt-in since 2026-12-02 (one voice)
    def test_emotion_instructions_differ(self):
        base = client.openai_instructions("neutral")
        self.assertIn("Indian", base)
        for emo in ("concerned", "empathetic", "enthusiastic"):
            self.assertNotEqual(client.openai_instructions(emo), base)
            self.assertTrue(client.openai_instructions(emo).startswith(base))


class OpenAIStream(OpenAITTSBase):
    def test_http_url_uses_plain_connection(self):
        import http.client  # noqa: PLC0415
        with patch.object(client, "OPENAI_TTS_URL", "http://127.0.0.1:4999/v1/audio/speech"):
            conn, _ = client._openai_conn(fresh=True)
        self.assertIs(type(conn), http.client.HTTPConnection)
        self.assertEqual((conn.host, conn.port), ("127.0.0.1", 4999))

    @patch.object(client, "OPENAI_TTS_ONE_STYLE", False)
    def test_streams_mp3_with_model_voice_and_instructions(self):
        FakeConn.script = [FakeResp()]
        chunks = list(client._openai_stream("Haan ji, boliye.", None, "empathetic"))
        self.assertGreater(len(chunks), 1)                  # streamed, not one blob
        self.assertEqual(b"".join(chunks), MP3)
        req = FakeConn.requests[0]
        self.assertEqual(req["path"], "/v1/audio/speech")
        body = req["body"]
        self.assertEqual((body["model"], body["voice"], body["response_format"]), ("gpt-4o-mini-tts", "marin", "mp3"))
        self.assertIn("empathetic", body["instructions"])
        self.assertEqual(req["headers"]["Authorization"], f"Bearer {FAKE_KEY}")

    def test_edge_voice_name_is_ignored(self):
        FakeConn.script = [FakeResp()]
        list(client._openai_stream("Sure, I can help.", "en-IN-NeerjaNeural", "neutral"))
        body = FakeConn.requests[0]["body"]
        self.assertEqual(body["voice"], "marin")
        self.assertIn("Indian English", body["instructions"])

    def test_401_fails_fast_without_leaking_key(self):
        FakeConn.script = [FakeResp(401, b'{"error":{"message":"Incorrect API key"}}')]
        with self.assertRaises(client.TTSUnavailable) as cm:
            list(client._openai_stream("Haan ji.", None, "neutral"))
        self.assertIn("401", str(cm.exception))
        self.assertNotIn(FAKE_KEY, str(cm.exception))
        self.assertEqual(len(FakeConn.requests), 1)         # no retry on auth errors

    def test_rate_limit_retried_once(self):
        FakeConn.script = [FakeResp(429, b'{"error":{"code":"rate_limit_exceeded"}}'), FakeResp()]
        with patch.object(client.time, "sleep"):
            self.assertEqual(b"".join(client._openai_stream("Haan ji.", None, "neutral")), MP3)
        self.assertEqual(len(FakeConn.requests), 2)

    def test_insufficient_quota_not_retried(self):
        FakeConn.script = [FakeResp(429, b'{"error":{"code":"insufficient_quota"}}')]
        with self.assertRaises(client.TTSUnavailable):
            list(client._openai_stream("Haan ji.", None, "neutral"))
        self.assertEqual(len(FakeConn.requests), 1)

    def test_timeout_retried_once_on_fresh_connection(self):
        FakeConn.script = [TimeoutError("timed out"), FakeResp()]
        self.assertEqual(b"".join(client._openai_stream("Haan ji.", None, "neutral")), MP3)
        self.assertEqual(len(FakeConn.requests), 2)

    def test_two_timeouts_are_unavailable(self):
        FakeConn.script = [TimeoutError("timed out"), TimeoutError("timed out")]
        with self.assertRaises(client.TTSUnavailable) as cm:
            list(client._openai_stream("Haan ji.", None, "neutral"))
        self.assertIn("no audio within", str(cm.exception))

    def test_model_missing_falls_back_to_tts1hd(self):
        FakeConn.script = [FakeResp(404, b'{"error":{"message":"The model gpt-4o-mini-tts does not exist","code":"model_not_found"}}'),
                           FakeResp()]
        with patch.object(client, "OPENAI_VOICE", "shimmer"):   # a voice tts-1-hd has
            self.assertEqual(b"".join(client._openai_stream("Haan ji.", None, "neutral")), MP3)
        second = FakeConn.requests[1]["body"]
        self.assertEqual(second["model"], "tts-1-hd")
        self.assertNotIn("instructions", second)            # tts-1-hd takes none

    def test_model_never_switched_for_a_voice_the_fallback_lacks(self):
        # 2026-12-01: tts-1-hd has no marin; a switch would change the voice of every running call
        FakeConn.script = [FakeResp(404, b'{"error":{"message":"The model gpt-4o-mini-tts does not exist","code":"model_not_found"}}')]
        with self.assertRaises(client.TTSUnavailable):
            list(client._openai_stream("Haan ji.", None, "neutral"))
        self.assertEqual(client._OPENAI["model"], "gpt-4o-mini-tts")
        self.assertEqual(len(FakeConn.requests), 1)

    def test_input_error_with_model_word_does_not_switch(self):
        FakeConn.script = [FakeResp(400, b'{"error":{"message":"input too long for this model"}}')]
        with patch.object(client, "OPENAI_VOICE", "shimmer"), self.assertRaises(client.TTSUnavailable):
            list(client._openai_stream("Haan ji.", None, "neutral"))
        self.assertEqual(client._OPENAI["model"], "gpt-4o-mini-tts")


class StickyFallback(OpenAITTSBase):
    def setUp(self):
        super().setUp()
        self.edge_calls = []

        def fake_edge(text, voice=None, emotion="neutral", words=None):
            self.edge_calls.append(text)
            yield b"EDGE" * 200

        for p in (patch.object(client, "TTS_CHAIN", ["openai", "edge"]), patch.object(client, "_edge_stream", fake_edge)):
            p.start()
            self.patches.append(p)

    def test_openai_first_and_info_reports_it(self):
        FakeConn.script = [FakeResp()]
        info = {}
        self.assertEqual(b"".join(client.synthesize_stream("Haan ji.", info=info)), MP3)
        self.assertEqual(info["provider"], "openai")
        self.assertEqual(self.edge_calls, [])

    def test_one_transient_failure_is_not_sticky(self):
        FakeConn.script = [FakeResp(500, b"oops"), FakeResp(503, b"oops")] * 2   # a burst: two sentences at once
        for _ in range(2):
            info = {}
            with patch.object(client.time, "sleep"):
                self.assertTrue(b"".join(client.synthesize_stream("Ek sentence.", info=info)).startswith(b"EDGE"))
            self.assertEqual(info["provider"], "edge")          # that sentence only
        self.assertEqual(client.tts_effective_provider(), "openai")
        FakeConn.script = [FakeResp()]
        info = {}
        self.assertEqual(b"".join(client.synthesize_stream("Agla sentence.", info=info)), MP3)
        self.assertEqual(info["provider"], "openai")

    def test_background_failure_never_switches_live_calls(self):
        FakeConn.script = [FakeResp(500, b"oops"), FakeResp(503, b"oops")]
        info = {"background": True}
        with patch.object(client.time, "sleep"), self.assertRaises(client.TTSUnavailable):
            b"".join(client.synthesize_stream("Warm clip.", info=info))
        self.assertEqual(self.edge_calls, [])                    # no wasted fallback clip either
        self.assertEqual(client._TTS_STRIKES, [])
        self.assertEqual(client.tts_effective_provider(), "openai")

    def test_background_cleared_by_a_live_joiner_gets_the_fallback(self):
        FakeConn.script = [FakeResp(500, b"oops"), FakeResp(503, b"oops")]
        info = {"background": True}
        gen = client.synthesize_stream("Fast answer.", info=info)
        info.pop("background")                                   # a customer's /tts joined this job
        with patch.object(client.time, "sleep"):
            self.assertTrue(b"".join(gen).startswith(b"EDGE"))
        self.assertEqual(info["provider"], "edge")

    def test_failure_sticks_to_edge_until_new_conversation(self):
        FakeConn.script = [FakeResp(500, b"oops"), FakeResp(503, b"oops")] * 2
        with patch.object(client.time, "sleep"):
            b"".join(client.synthesize_stream("Pehla sentence."))
        client._TTS_STRIKES[0] -= client.TTS_STICKY_AFTER_S + 1   # the trouble is still there 10 s later
        info = {}
        with patch.object(client.time, "sleep"):
            out = b"".join(client.synthesize_stream("Phir se.", info=info))
        self.assertTrue(out.startswith(b"EDGE"))
        self.assertEqual(info["provider"], "edge")
        self.assertEqual(client.tts_effective_provider(), "edge")
        n = len(FakeConn.requests)
        FakeConn.script = [FakeResp()]                       # OpenAI is back, but this call keeps Edge
        info = {}
        b"".join(client.synthesize_stream("Doosra sentence.", info=info))
        self.assertEqual(info["provider"], "edge")
        self.assertEqual(len(FakeConn.requests), n)          # not even tried
        client.tts_new_conversation()                        # too soon (hold not over): still Edge
        self.assertEqual(client.tts_effective_provider(), "edge")
        client._TTS_STICKY["since"] -= client._TTS_STICKY["hold"] + 1
        client.tts_new_conversation()                        # next call: OpenAI again
        info = {}
        self.assertEqual(b"".join(client.synthesize_stream("Naya call.", info=info)), MP3)
        self.assertEqual(info["provider"], "openai")

    def test_auth_error_holds_longer(self):
        FakeConn.script = [FakeResp(401, b"bad key")]
        b"".join(client.synthesize_stream("Haan ji."))
        self.assertGreaterEqual(client._TTS_STICKY["hold"], 600)
        self.assertTrue(client._TTS_STICKY["down"])               # sticky at once: a bad key is no blip

    def test_cache_profile_per_provider(self):
        main = client.tts_cache_profile("openai")
        edge = client.tts_cache_profile("edge")
        self.assertNotEqual(main, edge)
        with patch.object(client, "TTS_CHAIN", ["edge"]):
            self.assertEqual(client.tts_cache_profile(), edge)   # fallback clips = the plain Edge cache keys
        self.assertEqual(client.tts_cache_profile(), main)
        client._tts_main_failed("openai HTTP 500")
        self.assertEqual(client.tts_cache_profile(), edge)
        with patch.object(client, "OPENAI_VOICE", "shimmer"):
            self.assertNotEqual(client.tts_cache_profile("openai"), main)

    def test_status_names_openai(self):
        self.assertIn("openai:gpt-4o-mini-tts/marin", client.tts_status())


class ServerCachesUnderSpeaker(OpenAITTSBase):
    def test_edge_fallback_clip_not_stored_under_openai_key(self):
        import app  # noqa: PLC0415

        def fake_synth(text, voice=None, emotion="neutral", words=None, info=None, provider=None):
            client._tts_main_failed("openai HTTP 500")
            info["provider"] = "edge"
            yield b"EDGE" * 200

        text = "Ek test sentence jo cache mein jayega."
        with patch.object(client, "TTS_CHAIN", ["openai", "edge"]), patch.object(app, "synthesize_stream", fake_synth), \
                patch.object(app, "_disk_put"), patch.object(app, "TTS_CACHE", {}), patch.object(app, "TTS_CUES", {}), \
                patch.object(app, "TTS_WORDS", {}):
            okey = app.tts_key(text, None, "neutral", provider="openai")
            ekey = app.tts_key(text, None, "neutral", provider="edge")
            job = app.TtsJob(text, None, "neutral")
            job.run()
            self.assertNotIn(okey, app.TTS_CACHE)
            self.assertIn(ekey, app.TTS_CACHE)
            self.assertEqual(app.TTS_CUES.get(okey), [])      # /tts_cues answers at once: loudness lips

    def test_warm_thread_jobs_are_background(self):
        import threading  # noqa: PLC0415

        import app  # noqa: PLC0415
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("job", app.TtsJob("x", None, "neutral")), name="fast-warm")
        t.start()
        t.join()
        self.assertTrue(out["job"].info.get("background"))
        self.assertFalse(app.TtsJob("x", None, "neutral").info.get("background"))

    def test_live_join_clears_background(self):
        import threading  # noqa: PLC0415

        import app  # noqa: PLC0415
        key = app.tts_key("join me", None, "neutral")
        job = app.TtsJob("join me", None, "neutral")
        job.info["background"] = True
        with patch.dict(app.TTS_INFLIGHT, {key: job}), patch.object(app, "_neha_clip", return_value=None),                 patch.object(app, "tts_cached", return_value=None):
            t = threading.Thread(target=lambda: app.tts_job("join me"), name="flow-warm")
            t.start()
            t.join()
            self.assertTrue(job.info.get("background"))          # another warm thread: still background
            self.assertIs(app.tts_job("join me"), job)
            self.assertNotIn("background", job.info)             # a live caller: priority + fallback

    def test_openai_stream_has_no_tail_hold(self):
        import app  # noqa: PLC0415
        job = app.TtsJob("x", None, "neutral")
        job.info["provider"] = "openai"
        job.chunks = [b"\xff\xf3" + b"a" * 500]               # far less than Edge's 7.2 KB tail hold
        first = next(job.stream(timeout_s=0.5))
        self.assertEqual(len(first), 502)


class OneVoicePerConversation(OpenAITTSBase):
    """2026-12-01 owner: "the voice changes mid-call". A conversation is locked to one provider at /session and no
    clip of it is ever made by another one."""

    def setUp(self):
        super().setUp()
        self.edge_calls = []

        def fake_edge(text, voice=None, emotion="neutral", words=None):
            self.edge_calls.append((text, voice))
            yield b"EDGE" * 200

        for p in (patch.object(client, "TTS_CHAIN", ["openai", "edge"]), patch.object(client, "_edge_stream", fake_edge),
                  patch.object(client.time, "sleep")):
            p.start()
            self.patches.append(p)

    def test_locked_openai_never_falls_back_to_edge(self):
        FakeConn.script = [FakeResp(500, b"oops"), FakeResp(503, b"oops"), FakeResp(500, b"oops"), FakeResp(503, b"oops"),
                           FakeResp(500, b"oops"), FakeResp(503, b"oops"), FakeResp(500, b"oops"), FakeResp(503, b"oops")]
        with self.assertRaises(client.TTSUnavailable):
            b"".join(client.synthesize_stream("Ek sentence.", provider="openai"))
        self.assertEqual(self.edge_calls, [])

    def test_locked_openai_retries_in_the_same_voice(self):
        FakeConn.script = [TimeoutError("timed out"), TimeoutError("timed out"), FakeResp()]
        info = {}
        self.assertEqual(b"".join(client.synthesize_stream("Ek sentence.", info=info, provider="openai")), MP3)
        self.assertEqual(info["provider"], "openai")
        self.assertEqual(self.edge_calls, [])

    def test_auth_error_not_retried_and_next_conversation_gets_edge(self):
        FakeConn.script = [FakeResp(401, b"bad key")]
        with self.assertRaises(client.TTSUnavailable):
            b"".join(client.synthesize_stream("Haan ji.", provider="openai"))
        self.assertEqual(len(FakeConn.requests), 1)
        self.assertEqual(self.edge_calls, [])                 # this call: no other voice
        self.assertEqual(client.tts_session_provider(), "edge")   # a NEW call starts (and stays) in Edge

    def test_session_provider_is_main_when_healthy(self):
        self.assertEqual(client.tts_session_provider(), "openai")

    def test_locked_edge_conversation_stays_edge_even_when_openai_is_back(self):
        client._tts_main_failed("openai HTTP 401")
        lock = client.tts_session_provider()
        self.assertEqual(lock, "edge")
        client._TTS_STICKY["down"] = False                    # OpenAI recovers mid-call
        b"".join(client.synthesize_stream("Doosra sentence.", provider=lock))
        self.assertEqual(len(FakeConn.requests), 0)
        self.assertEqual(len(self.edge_calls), 1)

    def test_edge_lock_uses_one_voice_for_every_language(self):
        b"".join(client.synthesize_stream("Sure, I can help.", voice="en-IN-NeerjaNeural", provider="edge"))
        b"".join(client.synthesize_stream("Haan ji, boliye.", voice=None, provider="edge"))
        self.assertEqual(self.edge_calls[0][1], client.EDGE_VOICE_HI)   # English read by the same Swara voice
        self.assertIsNone(self.edge_calls[1][1])                         # Hinglish: Swara (default), as before
        # OpenAI, one style (2026-12-02): no accent instruction any more; "en1" only keeps the English clip's own key
        self.assertEqual(client.locked_voice("en-IN-NeerjaNeural", "openai"), "en1")
        self.assertIsNone(client.locked_voice(None, "openai"))

    def test_background_warm_hard_error_marks_main_down(self):
        FakeConn.script = [FakeResp(401, b"bad key")]
        with self.assertRaises(client.TTSUnavailable):
            b"".join(client.synthesize_stream("Warm.", info={"background": True}, provider="openai"))
        self.assertEqual(client.tts_effective_provider(), "edge")


class ServerVoiceLock(OpenAITTSBase):
    def test_tts_key_follows_the_thread_lock(self):
        import app  # noqa: PLC0415
        with patch.object(client, "TTS_CHAIN", ["openai", "edge"]):
            o = app.tts_key("x", None, "neutral", provider="openai")
            e = app.tts_key("x", None, "neutral", provider="edge")
            self.assertNotEqual(o, e)
            app._TTS_CTX.provider = "edge"
            try:
                self.assertEqual(app.tts_key("x", None, "neutral"), e)
                self.assertEqual(app.TtsJob("x", None, "neutral").provider, "edge")
            finally:
                app._TTS_CTX.provider = None
            self.assertEqual(app.tts_key("x", None, "neutral"), o)
            # the English Edge voice is keyed as the one voice that really speaks it
            self.assertEqual(app.tts_key("Hi.", "en-IN-NeerjaNeural", "neutral", provider="edge"),
                             app.tts_key("Hi.", client.EDGE_VOICE_HI, "neutral", provider="edge"))

    def test_card_lines_are_server_lines(self):
        import app  # noqa: PLC0415
        embed = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")
        self.assertIn(f'"{app.RESUME_LINE}"', embed)          # resumeBarge's line is warmed + allowed on the server
        for line in app.SLOW_LINES:
            self.assertIn(line, embed)

    def test_card_never_uses_browser_voice_when_locked(self):
        embed = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")
        self.assertIn('state.ttsP = (s.tts && s.tts.provider) || null', embed)
        self.assertRegex(embed, r'const ttsQ = [^\n]*\n\s*\+ \(state\.ttsP \? "&p="')
        i = embed.index("if (state.ttsP) {")
        self.assertLess(i, embed.index("return sayBrowser(c);"))


if __name__ == "__main__":
    unittest.main()
