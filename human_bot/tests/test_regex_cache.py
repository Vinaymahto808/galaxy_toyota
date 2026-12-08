"""LATENCY 2026-12-05: per-turn regex work uses patterns compiled once (pages.word_re, toyota._alias_re,
service_request._spellfix). re's own cache holds 512 patterns; the catalog words, Toyota aliases and car spellings are
more than that, so every turn recompiled them (~100-150 ms CPU per turn, bench/latency/prof_model.py).
    python -m pytest human_bot/tests/test_regex_cache.py -q"""
import re
import sys
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))

from crm import service_request as sr  # noqa: E402
from llm import pages, toyota  # noqa: E402


def _old_has(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])", text) is not None


class WordRe(unittest.TestCase):
    def test_same_answers_as_the_uncached_pattern(self):
        texts = [" fortuner ki price kya hai ", " hycross-hybrid ", " i10 aur i20 ", " ac service ", " a.c. gas ",
                 " brake pad(s) ", " c++ ", " 4x4 off road "]
        phrases = ["fortuner", "hycross", "i10", "i20", "ac", "a.c.", "pad(s)", "c++", "4x4", "price kya", "road"]
        for t in texts:
            for p in phrases:
                self.assertEqual(pages._has(t, p), _old_has(t, p), (t, p))

    def test_compiled_once(self):
        a = pages.word_re("hyryder")
        self.assertIs(a, pages.word_re("hyryder"))

    def test_find_models_unchanged(self):
        self.assertEqual(toyota.find_models("innova crysta aur hycross mein kya fark hai"), ["crysta", "hycross"])
        self.assertEqual(toyota.find_models("Legender aur Fortuner mein difference batao")[:1], ["legender"])
        self.assertIn("fortuner", toyota.find_models("फॉर्च्यूनर की कीमत"))
        self.assertEqual(toyota.find_models("mujhe ek car chahiye"), [])

    def test_find_models_does_not_recompile_every_turn(self):
        toyota.find_models("Hyryder ki EMI kitni banegi")
        before = toyota._alias_re.cache_info().misses
        for _ in range(5):
            toyota.find_models("Hyryder ki EMI kitni banegi")
        self.assertEqual(toyota._alias_re.cache_info().misses, before)


class SpellFix(unittest.TestCase):
    def test_spellings_fixed_as_before(self):
        self.assertIn("creta", sr._spellfix("meri kreta ki service"))
        self.assertIn("swift", sr._spellfix("suift hai"))
        self.assertEqual(sr._spellfix("swiftly"), "swiftly")          # whole words only

    def test_a_new_spelling_is_picked_up(self):
        sr.CAR_SPELLINGS["zzqar"] = "zzcar"
        try:
            self.assertEqual(sr._spellfix("meri zzqar"), "meri zzcar")
        finally:
            sr.CAR_SPELLINGS.pop("zzqar", None)
        self.assertEqual(sr._spellfix("meri zzqar"), "meri zzqar")


if __name__ == "__main__":
    unittest.main()
