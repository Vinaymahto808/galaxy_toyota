"""2026-12-10 owner: "CNG mein kaun kaun si gaadi aati hai, ye bata nahi pa rahi", Hindi-script model questions got no
answer, "Glanza ka model kaun sa hai" got nothing, and a new car asked about got the earlier Glanza."""
import sys
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

from llm import toyota as T  # noqa: E402


def ask(q: str, en: bool = False):
    return T.info_answer(q, en, T.find_models(q))


class FuelLineup(unittest.TestCase):
    def test_cng_list_is_the_cng_models_only(self):
        cng = [T.short_name(m["model_key"]) for m in T.data().models if "cng" in (m.get("fuel_types") or [])]
        self.assertTrue(cng)
        for q in ("CNG mein kaun kaun si gaadi aati hai", "mere ko CNG mein kaun kaun sa gaadi aata hai batao",
                  "CNG में कौन कौन सी गाड़ी आती है", "CNG cars", "CNG wali gaadi batao"):
            r = ask(q)
            self.assertIsNotNone(r, q)
            self.assertEqual(r.kind, "fuel_lineup", q)
            for n in cng:
                self.assertIn(n, r.line, q)
            self.assertNotIn("Fortuner", r.line, q)

    def test_english_and_other_fuels(self):
        r = ask("which cars come in hybrid", en=True)
        self.assertEqual(r.kind, "fuel_lineup")
        self.assertIn("Hycross", r.line)
        self.assertNotIn("Glanza", r.line)
        r = ask("diesel mein kaun si gaadi aati hai")
        self.assertIn("Fortuner", r.line)
        self.assertNotIn("Glanza", r.line)

    def test_a_question_about_the_fuel_itself_is_not_the_list(self):
        for q in ("hybrid car city mein kaisi chalti hai", "CNG ka fayda kya hai", "petrol ya diesel kaun si better hai"):
            r = ask(q)
            self.assertTrue(r is None or r.kind != "fuel_lineup", q)

    def test_a_named_car_keeps_its_own_cng_answer(self):
        self.assertNotEqual(ask("Glanza CNG price").kind, "fuel_lineup")


class HindiScriptModelQuestions(unittest.TestCase):
    def test_about_a_car_in_devanagari(self):
        for q, name in (("फॉर्च्यूनर के बारे में बताओ", "Fortuner"), ("हाइराइडर के बारे में बताओ", "Hyryder"),
                        ("इनोवा हाईक्रॉस के बारे में बताओ", "Hycross"), ("रूमियन के बारे में बताओ", "Rumion")):
            r = ask(q)
            self.assertIsNotNone(r, q)
            self.assertIn(name, r.line, q)

    def test_model_kaun_sa_is_the_variants(self):
        for q in ("Glanza ka model kaun sa hai", "ग्लैंजा का मॉडल कौन सा है"):
            r = ask(q)
            self.assertIsNotNone(r, q)
            self.assertIn("variants", r.line, q)

    def test_cng_is_spoken_in_capitals(self):
        self.assertIn("CNG", ask("Taisor ke baare mein batao").line)


if __name__ == "__main__":
    unittest.main()
