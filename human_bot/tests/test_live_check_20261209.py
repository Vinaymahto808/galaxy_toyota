"""Regressions from the coordinator's live check on 4001 after the QA fix pass (2026-12-09)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "server")]

from llm import toyota as T  # noqa: E402
from llm.pages import with_roman  # noqa: E402


def ans(q: str):
    return T.info_answer(q, False, T.find_models(q))


class CarNameIsNotAVariantAsk(unittest.TestCase):
    """"Camry Hybrid ka price" said "Camry Hybrid ka hybrid variant listed nahi hai" (the name carries "Hybrid")."""

    def test_camry_hybrid_price(self):
        r = ans("Camry Hybrid ka price")
        self.assertNotIn("listed nahi", r.line)
        self.assertIn("47.48", r.line)

    def test_camry_hybrid_top_model(self):
        r = ans("Camry Hybrid top model ka price")
        self.assertNotIn("listed nahi", r.line)
        self.assertIn("47.62", r.line)

    def test_real_variant_miss_still_said(self):
        self.assertIn("listed nahi", ans("Rumion CNG automatic price").line)

    def test_hybrid_ask_on_other_car_still_narrows(self):
        self.assertIn("20.19", ans("Hyryder hybrid top model ka price").line)


class SymptomGetsServiceLine(unittest.TestCase):
    """A Devanagari noise complaint went to the fallback model, which answered with the Glanza price."""

    def test_devanagari_noise(self):
        r = T.info_answer(with_roman("गड्ढे में से निकलते समय आगे से खट खट की आवाज़ आती है"), False, [])
        self.assertEqual(r.kind, "service_problem")
        self.assertIn("service booking", r.line)   # a "haan" then starts the service flow
        self.assertNotIn("lakh", r.line)

    def test_roman_symptoms(self):
        for q in ("gaadi mein se awaaz aa rahi hai", "AC thanda nahi kar raha", "check engine light aa rahi hai"):
            self.assertEqual(ans(q).kind, "service_problem", q)

    def test_price_ask_untouched(self):
        self.assertEqual(ans("Glanza price kya hai").kind, "price")


class DevanagariWhenWholeWords(unittest.TestCase):
    """"कल" inside "निकलते" was read as "kal" and filed on the booking."""

    def test_no_kal_inside_a_word(self):
        self.assertEqual(T.when_of("गड्ढे में से निकलते समय आगे से खट खट की आवाज़ आती है"), "")

    def test_real_days_still_read(self):
        self.assertEqual(T.when_of("कल सुबह 10 बजे"), "kal subah 10 baje")
        self.assertEqual(T.when_of("परसों सुबह दस बजे"), "parso subah 10 baje")


if __name__ == "__main__":
    unittest.main()
