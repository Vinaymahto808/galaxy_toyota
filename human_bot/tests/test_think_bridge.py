"""Thinking bridge + hedge / Groq-quota routing (2026-12-07, owner: "thinking me time le rhi h, response late aa raha
h, speed kro"). No network.
    python -m pytest human_bot/tests/test_think_bridge.py -q

Bridge: a model turn whose first words are not there THINK_BRIDGE_MS after the route was decided starts with ONE short
cached line ("Ek second, dekh leti hoon."), rotated, never repeating the backchannel, and the model's own opener after
it is dropped. Fast model turns, fixed answers and HUMAN_BOT_THINK_BRIDGE=0 get none.
Hedge: a provider that already sent its 2xx headers is not hedged at LLM_HEDGE_S; a resting Groq model (per-minute
quota) sends the turn straight to the next provider; Groq's quota wait follows its continuous refill."""
import sys
import threading
import time
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

import app  # noqa: E402
from llm import client  # noqa: E402


class _S:
    def __init__(self):
        self.transcript = []


class PickBridge(unittest.TestCase):
    def test_rotates_and_never_twice_in_a_row(self):
        s = _S()
        said = [app.pick_bridge(s, en=False, female=True) for _ in range(9)]
        self.assertTrue(all(x in app.BRIDGE_LINES_F for x in said), said)
        self.assertTrue(all(a != b for a, b in zip(said, said[1:])), said)
        self.assertEqual(set(said), set(app.BRIDGE_LINES_F))      # every line gets its turn

    def test_never_repeats_the_backchannel(self):
        for bc in ("haan ji", "acha", "Acha", "ji"):
            for _ in range(6):
                line = app.pick_bridge(_S(), en=False, female=True, bc=bc)
                self.assertFalse(app._bridge_head(line).startswith(bc.lower().split()[0]) and
                                 app._bridge_head(line).split()[0] == bc.lower().split()[0], (bc, line))
        s = _S()
        s.bridge_last = "Ek second, dekh leti hoon."
        self.assertNotEqual(app.pick_bridge(s, en=False, bc="haan ji"), "Haan ji, batati hoon.")

    def test_first_bridge_differs_across_conversations(self):
        firsts = {app.pick_bridge(_S(), en=False) for _ in range(4)}
        self.assertGreater(len(firsts), 1)            # not "Acha, ek minute." for every new caller

    def test_duplicate_opener_patterns(self):
        for text, rest in (("Acha, Hilux strong hai.", "Hilux"), ("Bilkul ji, Glanza perfect hai.", "Glanza"),
                           ("Haan ji, Rumion 7-seater hai.", "Rumion"), ("Ji haan, Hycross mein", "Hycross"),
                           ("Sure, the hybrid is smooth.", "the"), ("Samajh gayi. Rumion mein", "Rumion"),
                           ("Got it. The Fortuner", "The"),("जी, फॉर्च्यूनर अच्छी है।", "फॉर्च्यूनर")):
            m = app._BRIDGE_DUP.match(text)
            self.assertIsNotNone(m, text)
            self.assertTrue(text[m.end():].startswith(rest), text)
        for text in ("Hilux off-road mein strong hai.", "Jitna aap chalayenge", "Okayish hai"):
            self.assertIsNone(app._BRIDGE_DUP.match(text), text)

    def test_english_and_male_lines(self):
        s = _S()
        self.assertIn(app.pick_bridge(s, en=True, bc="sure"), app.BRIDGE_LINES_EN)
        self.assertFalse(s.bridge_last.lower().startswith("sure"))
        self.assertIn(app.pick_bridge(_S(), en=False, female=False), app.BRIDGE_LINES_M)

    def test_only_on_model_questions(self):
        saved = app.THINK_BRIDGE
        try:
            app.THINK_BRIDGE = True
            self.assertTrue(app.bridge_wanted("Hilux off-road mein kaisi hai?", model_turn=True))
            self.assertFalse(app.bridge_wanted("Hilux off-road mein kaisi hai?", model_turn=False))   # fixed answer / flow
            self.assertFalse(app.bridge_wanted("ok", model_turn=True))                                # not a question
            self.assertFalse(app.bridge_wanted("Hilux kaisi hai?", model_turn=True, prefix=True))      # fixed facts first
            self.assertFalse(app.bridge_wanted("Hilux kaisi hai?", model_turn=True, safety=True))
            app.THINK_BRIDGE = False
            self.assertFalse(app.bridge_wanted("Hilux off-road mein kaisi hai?", model_turn=True))
        finally:
            app.THINK_BRIDGE = saved

    def test_history_for_the_model_drops_the_bridge(self):
        t = {"role": "assistant", "text": "Acha, ek minute. Hilux off-road mein bahut strong hai.", "bridge": "Acha, ek minute."}
        self.assertEqual(app._without_bridge(t), "Hilux off-road mein bahut strong hai.")
        self.assertEqual(app._without_bridge({"text": "Ji."}), "Ji.")


class FirstByBridge(unittest.TestCase):
    @staticmethod
    def _src(delay, toks=("Hilux ", "strong hai.")):
        def gen():
            time.sleep(delay)
            yield from toks
        return gen()

    def test_slow_first_token_gets_the_bridge_then_the_answer(self):
        t0 = time.perf_counter()
        out = list(app.first_by(self._src(0.3), t0 + 5, "slow", bridge_at=t0 + 0.05))
        self.assertIs(out[0], app.BRIDGE)
        self.assertEqual(out[1:], ["Hilux ", "strong hai."])

    def test_fast_first_token_has_no_bridge(self):
        t0 = time.perf_counter()
        out = list(app.first_by(self._src(0.0), t0 + 5, "slow", bridge_at=t0 + 0.3))
        self.assertNotIn(app.BRIDGE, out)

    def test_bridge_then_hard_deadline_still_gives_the_graceful_line(self):
        t0 = time.perf_counter()
        out = list(app.first_by(self._src(1.0), t0 + 0.2, "slow", bridge_at=t0 + 0.05))
        self.assertEqual(out, [app.BRIDGE, "slow"])


class BridgeInATurn(unittest.TestCase):
    """A whole model turn through Handler._chat with a model that is slow to its first token."""

    def _turn(self, text, model_delay, reply, *, bridge_on=True, en_session=False):
        events = []

        def model(messages, fallback=None, deadline=None):
            self.seen_messages = messages
            time.sleep(model_delay)
            for w in reply.split(" "):
                yield w + " "

        p = app.PERSONAS["galaxy-toyota"]
        s = app.new_session(None, p)
        s.tts_provider = "edge"
        s.transcript.append({"role": "assistant", "text": "Namaste! Main Neha, Galaxy Toyota se.", "t": 0})
        if en_session:
            s.language = "english"
        app.SESSIONS[s.id] = s
        h = app.Handler.__new__(app.Handler)
        h._sse_start = lambda: None
        h._sse = lambda ev, data: events.append((ev, data))
        h._json = lambda code, obj: events.append(("json", obj))
        old = (app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts,
               app.THINK_BRIDGE, app.THINK_BRIDGE_MS, app._chat_cache_get, app.cached_reply, app._chat_cache_put,
               app.cache_reply)
        # every case asks the (fake) model, and nothing is left in the reply caches for other test files
        app._chat_cache_get = app.cached_reply = app._chat_cache_put = app.cache_reply = lambda *a, **k: None
        app.prefetch_tts = lambda *a, **k: None
        app.stream_reply = model
        app.Session.knowledge = lambda self_, q: ("", [])
        app.fastpath.get = lambda: None
        app.STORE = None
        app.THINK_BRIDGE, app.THINK_BRIDGE_MS = bridge_on, 80
        try:
            h._chat({"session_id": s.id, "text": text})
        finally:
            (app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts,
             app.THINK_BRIDGE, app.THINK_BRIDGE_MS, app._chat_cache_get, app.cached_reply, app._chat_cache_put,
             app.cache_reply) = old
        return s, events

    def test_slow_model_turn_starts_with_the_bridge_and_drops_the_duplicate_opener(self):
        s, ev = self._turn("hybrid car city mein kaisi chalti hai", 0.45,
                           "Samajh gayi. Acha, hybrid gaadiyan city mein achi chalti hain. Mileage bhi behtar hota hai.")
        sents = [d for e, d in ev if e == "sentence"]
        final = [d for e, d in ev if e == "final"][-1]
        self.assertEqual(final["timing"].get("route"), "llm")
        self.assertTrue(sents[0].get("bridge"), sents)
        self.assertIn(sents[0]["text"], app.BRIDGE_LINES_F)
        self.assertFalse(any(d.get("bridge") for d in sents[1:]))
        self.assertTrue(sents[1]["text"].startswith("Hybrid"), sents[1])     # "Acha," after the bridge is dropped
        bc = next((d["text"] for e, d in ev if e == "backchannel"), "")
        if bc:
            self.assertNotEqual(app._bridge_head(sents[0]["text"]), bc.lower())
        self.assertTrue(final["text"].startswith(sents[0]["text"]))         # captions: what she said
        self.assertEqual(s.transcript[-1]["bridge"], sents[0]["text"])
        hist = s.messages()[-1]["content"]
        self.assertFalse(hist.startswith(sents[0]["text"]))                 # the model never sees its own bridge
        self.assertTrue(hist.startswith("Hybrid"))

    def test_fast_model_turn_has_no_bridge(self):
        _, ev = self._turn("hybrid car city mein kaisi chalti hai", 0.0, "Hybrid gaadiyan city mein achi chalti hain.")
        sents = [d for e, d in ev if e == "sentence"]
        self.assertFalse(any(d.get("bridge") for d in sents), sents)
        self.assertTrue(sents[0]["text"].startswith("Hybrid"))

    def test_switch_off(self):
        _, ev = self._turn("hybrid car city mein kaisi chalti hai", 0.3, "Hybrid gaadiyan city mein achi chalti hain.",
                           bridge_on=False)
        self.assertFalse(any(d.get("bridge") for e, d in ev if e == "sentence"))

    def test_english_customer_gets_an_english_bridge(self):
        _, ev = self._turn("How does the hybrid car drive in city traffic?", 0.45,
                           "Sure, the hybrid is very smooth in city traffic and saves fuel.", en_session=True)
        sents = [d for e, d in ev if e == "sentence"]
        self.assertTrue(sents[0].get("bridge"), sents)
        self.assertIn(sents[0]["text"], app.BRIDGE_LINES_EN)
        self.assertTrue(sents[1]["text"].lower().startswith("the hybrid"), sents[1])


class BridgeClipsPitch(unittest.TestCase):
    def test_closest_render_to_the_reference_is_cached(self):
        renders, f0s = [], iter([230.0, 205.0, 197.0])

        def render(text, voice):
            renders.append(text)
            return b"R%d" % len(renders)

        saved = (app.clip_f0, app._disk_put, app.tts_cached, app.current_tts_provider, app._ffmpeg, app.TTS_DISK,
                 app.BRIDGE_TRIES)
        put = {}
        bridge_was = app.THINK_BRIDGE
        app.THINK_BRIDGE = True                # off by default since 2026-12-08 (DIRECT_ANSWERS); the warm-up itself is tested
        self.addCleanup(setattr, app, "THINK_BRIDGE", bridge_was)
        try:
            app.clip_f0 = lambda audio: next(f0s, 196.0)
            app._disk_put = lambda key, audio, cues, words=None: put.__setitem__(key, audio)
            app.tts_cached = lambda key: None
            app.current_tts_provider = lambda p=None: "openai"
            app._ffmpeg = lambda: "ffmpeg"
            import tempfile
            app.TTS_DISK = Path(tempfile.mkdtemp())
            app.BRIDGE_TRIES = 4
            saved_phr = app.bridge_phrases
            app.bridge_phrases = lambda: [("Ek second, dekh leti hoon.", None)]
            try:
                out = app.warm_bridge_clips(render=render)
            finally:
                app.bridge_phrases = saved_phr
        finally:
            (app.clip_f0, app._disk_put, app.tts_cached, app.current_tts_provider, app._ffmpeg, app.TTS_DISK,
             app.BRIDGE_TRIES) = saved
        # 230 Hz (+18 %) and 205 Hz (+5 %, inside 8 %) -> stops at the first one inside the window
        self.assertEqual(len(renders), 2)
        self.assertEqual(out["Ek second, dekh leti hoon."], 205.0)
        self.assertEqual(list(put.values()), [b"R2"])


class BridgeTailTrim(unittest.TestCase):
    @unittest.skipUnless(app._ffmpeg(), "ffmpeg not installed")
    def test_trailing_silence_is_cut_voice_kept(self):
        import math
        import struct
        tone = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 200 * i / 24000))) for i in range(24000))
        body = tone + b"\x00\x00" * 12000                     # 1 s of voice + 0.5 s of silence
        wav = (b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16)
               + b"data" + struct.pack("<I", len(body)) + body)
        mp3 = app.wav_to_mp3(wav)
        cut = app.trim_tail_silence(mp3)
        self.assertIsNotNone(cut)
        n_before, n_after = len(app.mp3_to_pcm(mp3)) / 48000, len(app.mp3_to_pcm(cut)) / 48000
        self.assertGreater(n_before - n_after, 0.3)
        self.assertGreater(n_after, 1.0)                       # the voiced second is all there
        self.assertIsNone(app.trim_tail_silence(cut))          # nothing left to cut


class HedgeAndGroqQuota(unittest.TestCase):
    ATTRS = ("OPENAI_KEY", "GROQ_KEY", "CEREBRAS_KEY", "GEMINI_KEY", "GROQ_MODELS", "LLM_ORDER", "LLM_DISABLED",
             "stream_openai", "stream_gemini", "LLM_HEDGE_S", "LLM_HEDGE_HDR_S", "LLM_BUDGET_S", "LLM_LAST_BUDGET_S")

    def setUp(self):
        self.saved = {a: getattr(client, a) for a in self.ATTRS}
        self.saved_by = dict(client.LLM_HEDGE_BY)
        for d in (client._DEAD, client._FAILS, client._GROQ_SKIP):
            d.clear()
        client.OPENAI_KEY, client.GROQ_KEY, client.GEMINI_KEY, client.CEREBRAS_KEY = "o", "g", "m", None
        client.GROQ_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
        client.LLM_ORDER = ["groq", "openai-compatible", "cerebras", "gemini"]
        client.LLM_DISABLED = set()
        client.LLM_HEDGE_S, client.LLM_HEDGE_HDR_S = 0.2, 0.6
        client.LLM_BUDGET_S, client.LLM_LAST_BUDGET_S = 3.0, 4.0
        client.LLM_HEDGE_BY["openai-compatible"] = 0.5
        self.calls = []
        self.plan = {}   # provider -> (headers_after_s or None, first_token_after_s)

        def fake_openai(messages, base, key, model):
            prov = "groq" if "groq.com" in base else "openai-compatible"
            self.calls.append((prov, model))
            if isinstance(self.plan.get(f"{prov}:{model}"), Exception):
                raise self.plan[f"{prov}:{model}"]
            hdr, tok = self.plan.get(prov, (0.0, 0.0))
            t0 = time.monotonic()
            if hdr is not None:
                time.sleep(hdr)
                threading.current_thread().llm_headers_at = time.monotonic()
            time.sleep(max(0.0, tok - (time.monotonic() - t0)))
            yield f"{prov} answer."

        def fake_gemini(messages):
            self.calls.append(("gemini", "g"))
            yield "gemini answer."

        client.stream_openai = fake_openai
        client.stream_gemini = fake_gemini

    def tearDown(self):
        for a, v in self.saved.items():
            setattr(client, a, v)
        client.LLM_HEDGE_BY.clear()
        client.LLM_HEDGE_BY.update(self.saved_by)
        for d in (client._DEAD, client._FAILS, client._GROQ_SKIP):
            d.clear()

    def _reply(self):
        return "".join(client.stream_reply([{"role": "user", "content": "Hilux kaisi hai?"}], fallback=None))

    def test_groq_with_headers_is_not_hedged_before_its_first_token(self):
        self.plan["groq"] = (0.05, 0.4)            # headers at 50 ms, first token at 400 ms (> LLM_HEDGE_S 200 ms)
        self.assertEqual(self._reply(), "groq answer.")
        self.assertEqual([p for p, _ in self.calls], ["groq"])        # OpenAI never asked

    def test_groq_without_headers_is_hedged_at_hedge_s(self):
        self.plan["groq"] = (None, 1.5)            # stuck: no headers, no token
        self.plan["openai-compatible"] = (0.0, 0.05)
        t0 = time.monotonic()
        self.assertEqual(self._reply(), "openai-compatible answer.")
        self.assertLess(time.monotonic() - t0, 0.6)
        self.assertEqual([p for p, _ in self.calls], ["groq", "openai-compatible"])

    def test_groq_with_headers_but_no_token_is_hedged_at_hdr_s(self):
        self.plan["groq"] = (0.05, 2.0)
        self.plan["openai-compatible"] = (0.0, 0.05)
        t0 = time.monotonic()
        self.assertEqual(self._reply(), "openai-compatible answer.")
        took = time.monotonic() - t0
        self.assertGreater(took, 0.55)
        self.assertLess(took, 1.0)

    def test_resting_groq_model_goes_straight_to_openai(self):
        client._GROQ_SKIP["qwen/qwen3.8-27b"] = time.time() + 20
        self.assertEqual(self._reply(), "openai-compatible answer.")
        self.assertEqual(self.calls[0][0], "openai-compatible")      # no wait on Groq's slower fallback model
        order = [n for n, _ in client._order_for_turn([(n, None) for n in ("groq", "openai-compatible", "gemini")])]
        self.assertEqual(order, ["openai-compatible", "groq", "gemini"])

    def test_main_groq_model_429_goes_straight_to_openai(self):
        import urllib.error
        self.plan["groq:qwen/qwen3.8-27b"] = urllib.error.HTTPError(
            "https://x", 429, "Rate limit reached. Please try again in 4.2s", {}, None)
        self.assertEqual(self._reply(), "openai-compatible answer.")
        self.assertEqual(self.calls, [("groq", "qwen/qwen3.8-27b"), ("openai-compatible", "gpt-4o-mini")
                                      if client.OPENAI_MODEL == "gpt-4o-mini" else ("openai-compatible", client.OPENAI_MODEL)])
        self.assertIn("qwen/qwen3.8-27b", client._GROQ_SKIP)

    def test_resting_groq_still_answers_when_openai_is_down(self):
        client._GROQ_SKIP["qwen/qwen3.8-27b"] = time.time() + 20
        client._mark_dead("openai-compatible", "HTTP 401")
        client.GEMINI_KEY = None
        self.assertEqual(self._reply(), "groq answer.")
        self.assertEqual(self.calls, [("groq", "openai/gpt-oss-20b")])

    def test_quota_wait_follows_the_refill_not_the_full_reset(self):
        h = {"x-ratelimit-remaining-tokens": "4031", "x-ratelimit-reset-tokens": "29.5s", "x-ratelimit-limit-tokens": "8000"}
        client._groq_note_quota("qwen/qwen3.8-27b", h, 4640)
        wait = client._GROQ_SKIP["qwen/qwen3.8-27b"] - time.time()
        self.assertGreater(wait, (4640 - 4031) / (8000 / 60))           # ~4.6 s of refill ...
        self.assertLess(wait, 8.0)                                        # ... not the 29.5 s to a full bucket
        client._GROQ_SKIP.clear()
        client._groq_note_quota("qwen/qwen3.8-27b", {**h, "x-ratelimit-remaining-tokens": "7000"}, 4640)
        self.assertNotIn("qwen/qwen3.8-27b", client._GROQ_SKIP)           # fits: not skipped


if __name__ == "__main__":
    unittest.main()
