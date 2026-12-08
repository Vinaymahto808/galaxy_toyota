"""LATENCY 2026-12-05 (text path): the model's first clause is spoken while the model is still writing.
    python -m pytest human_bot/tests/test_first_chunk_early.py -q

no_regreet() used to hold every mid-call reply until its first sentence ended (or 80 chars), so the first-clause flush
(split_first_phrase) could not fire before that. It now lets go once the first word is complete and is not a greeting
word. HUMAN_BOT_FIRST_CHUNK_EARLY=0 restores the old hold. SSE writes go out with TCP_NODELAY."""
import sys
import threading
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

import app  # noqa: E402
from persona.humanizer import split_first_phrase  # noqa: E402


def _consumed_before_first(tokens):
    """How many tokens no_regreet pulled before it yielded anything, and everything it yielded."""
    pulled = [0]

    def gen():
        for t in tokens:
            pulled[0] += 1
            yield t

    it = app.no_regreet(gen())
    first = next(it)
    n = pulled[0]
    return n, first + "".join(it)


class NoRegreetEarly(unittest.TestCase):
    def setUp(self):
        self.saved = app.FIRST_CHUNK_EARLY
        app.FIRST_CHUNK_EARLY = True

    def tearDown(self):
        app.FIRST_CHUNK_EARLY = self.saved

    def test_a_plain_first_word_is_released_at_once(self):
        toks = ["Hybrid", " gaadiyan", " city", " mein", " achi", " chalti", " hain,", " kyunki", " mileage", " behtar."]
        n, out = _consumed_before_first(toks)
        self.assertLessEqual(n, 2)                  # "Hybrid" + the next token that ends the word
        self.assertEqual(out, "".join(toks))        # nothing lost, nothing reordered

    def test_devanagari_reply_is_released_early(self):
        toks = ["हाइब्रिड ", "गाड़ियाँ ", "शहर ", "में ", "अच्छी ", "चलती ", "हैं।"]
        n, out = _consumed_before_first(toks)
        self.assertLessEqual(n, 2)
        self.assertEqual(out, "".join(toks))

    def test_a_regreeting_is_still_dropped(self):
        toks = ["Namaste", "!", " Main", " Neha", " hoon", ",", " Galaxy", " Toyota", " se", ".", " Fortuner", " ka", " mileage", " achha", " hai."]
        _, out = _consumed_before_first(toks)
        self.assertNotIn("Namaste", out)
        self.assertIn("Fortuner ka mileage", out)

    def test_hello_then_introduction_is_still_dropped(self):
        toks = ["Hello", "! ", "Main", " Neha", " hoon", ", Galaxy Toyota se. ", "Boliye", " kya", " madad", " karun?"]
        _, out = _consumed_before_first(toks)
        self.assertNotIn("Hello", out)
        self.assertIn("Boliye", out)

    def test_hi_prefix_of_a_longer_word_is_not_a_greeting(self):
        toks = ["Hi", "ndi", " mein", " bolun", " to", " theek", " hai?"]
        n, out = _consumed_before_first(toks)
        self.assertLessEqual(n, 3)
        self.assertEqual(out, "".join(toks))

    def test_switch_off_restores_the_sentence_hold(self):
        app.FIRST_CHUNK_EARLY = False
        toks = ["Hybrid", " gaadiyan", " city", " mein", " achi", " chalti", " hain,", " kyunki", " mileage", " behtar.", " Aur"]
        n, out = _consumed_before_first(toks)
        self.assertGreaterEqual(n, 10)              # held until ". " (the old behaviour)
        self.assertEqual(out, "".join(toks))

    def test_sse_socket_has_no_nagle_delay(self):
        self.assertTrue(app.Handler.disable_nagle_algorithm)


class FirstPhraseSafety(unittest.TestCase):
    """The clause cut never splits a number, a price or a phone number and never leaves a 1-2 word piece."""

    def test_indian_price_with_commas_is_not_cut(self):
        self.assertIsNone(split_first_phrase("Fortuner ki keemat 34,76,000 rupaye se shuru hoti hai"))

    def test_decimal_price_is_not_a_sentence_end(self):
        cut = split_first_phrase("Hycross ki keemat 19.99 lakh se shuru hoti hai, top model 31 lakh tak jaata hai.")
        self.assertIsNotNone(cut)
        self.assertIn("19.99 lakh", cut[0])

    def test_phone_number_stays_whole(self):
        cut = split_first_phrase("Showroom ka number 011 4567 8900 hai, aap kabhi bhi call kar sakte hain")
        self.assertIsNotNone(cut)
        self.assertIn("011 4567 8900", cut[0])
        # a head over the 10-word window, or a comma before "ya" (a list), is not cut at all
        self.assertIsNone(split_first_phrase("Aap showroom ko 011 4567 8900 par call kar sakte hain, ya main callback karwa doon"))

    def test_two_word_opener_is_not_cut_off(self):
        self.assertIsNone(split_first_phrase("Ji haan, Hycross mein sunroof aata hai"))


class FirstClauseWhileModelWrites(unittest.TestCase):
    """A whole model turn through Handler._chat: the first clause is on the wire before the model has finished its
    first sentence (the model is held at a gate until the first `sentence` event arrives)."""

    def test_first_clause_goes_out_before_the_sentence_ends(self):
        saved_flag = app.FIRST_CHUNK_EARLY
        app.FIRST_CHUNK_EARLY = True
        gate = threading.Event()
        released_by_sentence = []

        def slow_model(messages, fallback=None, deadline=None):
            yield "Hybrid gaadiyan city mein achi chalti hain, "
            yield "kyunki mileage "
            yield "behtar hota hai "
            released_by_sentence.append(gate.wait(3.0))     # True only if a sentence event opened the gate
            yield "aur brake se battery charge hoti hai."

        events = []

        def sse(ev, data):
            events.append((ev, data))
            if ev == "sentence" and "Hybrid" in (data.get("text") or ""):
                gate.set()

        p = app.PERSONAS["galaxy-toyota"]
        s = app.new_session(None, p)
        s.tts_provider = "edge"                    # no speech-socket prewarm thread in a unit test
        s.transcript.append({"role": "assistant", "text": "Namaste! Main Neha, Galaxy Toyota se.", "t": 0})
        app.SESSIONS[s.id] = s
        h = app.Handler.__new__(app.Handler)
        h._sse_start = lambda: None
        h._sse = sse
        h._json = lambda code, obj: events.append(("json", obj))
        old = (app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts)
        app.prefetch_tts = lambda *a, **k: None
        app.stream_reply = slow_model
        app.Session.knowledge = lambda self_, q: ("", [])
        app.fastpath.get = lambda: None
        app.STORE = None
        try:
            h._chat({"session_id": s.id, "text": "hybrid car city mein kaisi chalti hai"})
        finally:
            app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts = old
            app.FIRST_CHUNK_EARLY = saved_flag
        final = [d for ev, d in events if ev == "final"]
        self.assertTrue(final and final[-1]["timing"].get("route") == "llm", final)
        self.assertEqual(released_by_sentence, [True])
        sents = [d["text"] for ev, d in events if ev == "sentence"]
        self.assertTrue(sents[0].startswith("Hybrid"), sents)
        self.assertNotIn("behtar", sents[0])          # only the clause, not the whole sentence
        self.assertIn("battery charge", final[-1]["text"])


if __name__ == "__main__":
    unittest.main()
