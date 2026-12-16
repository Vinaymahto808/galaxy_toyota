"""2026-12-15: wrong answers found by asking 92 single questions and 14 conversations (llm/toyota.py), and the filmed expression bodies."""
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from llm import toyota as T

ROOT = Path(__file__).resolve().parents[1]


def ask(*turns):
    s, r = SimpleNamespace(tg={}, transcript=[], id="t"), None
    for t in turns:
        r = T.turn(s, t, False, {})
        s.transcript += [{"role": "user", "text": t}, {"role": "assistant", "text": r.line if r else ""}]
    return r


class Single(unittest.TestCase):
    def test_waiting_is_not_a_price(self):
        r = ask("Fortuner ka waiting period kitna hai")
        self.assertEqual(r.kind, "waiting")
        self.assertNotIn("lakh", r.line)

    def test_extended_warranty_price_is_not_the_price_list(self):
        self.assertEqual(ask("extended warranty kitne ki hai").kind, "warranty_price")

    def test_safe_car(self):
        self.assertEqual(ask("Fortuner safe gaadi hai?").kind, "safety")

    def test_cancel_is_not_a_new_booking(self):
        self.assertEqual(ask("booking cancel karni hai").kind, "booking_cancel")

    def test_petrol_pump_is_not_a_showroom(self):
        self.assertEqual(ask("petrol pump kahan hai").kind, "off_topic")


class Context(unittest.TestCase):
    def test_service_cost_after_warranty(self):
        self.assertEqual(ask("warranty kitne saal ki hai", "service ka kharcha kitna aata hai").kind, "service_price")

    def test_family_car_after_another_car(self):
        self.assertEqual(ask("Camry ka mileage kitna hai", "family ke liye kaunsi gaadi sahi rahegi").kind, "reco")

    def test_follow_up_still_means_the_car(self):
        self.assertIn("Camry", ask("Camry ka mileage kitna hai", "iska price kya hai").line)

    def test_question_inside_a_booking(self):
        r = ask("service book karni hai", "Glanza ka mileage")
        self.assertIn("22.35", r.line)
        self.assertIn("Periodic", r.line)

    def test_electric_car_is_the_ebella(self):
        for q in ("electric car hai kya Toyota ki", "Toyota ki electric car hai?", "electric gaadi hai kya", "इलेक्ट्रिक कार है क्या"):
            self.assertIn("Ebella", getattr(ask(q), "line", ""), q)
        self.assertNotEqual(getattr(ask("meri CNG gaadi kharab hai"), "kind", ""), "fuel_lineup")
        self.assertNotEqual(getattr(ask("meri petrol car start nahi ho rahi hai"), "kind", ""), "fuel_lineup")

    def test_place_after_which_service_centre(self):
        """"Gaadi ready hui kya" -> "... kahan hai?" -> "Okhla" got the showroom and a test drive offer."""
        for bot, want in (("Woh service centre batata hai. Gaadi Moti Nagar, Azadpur, Okhla ya Narela mein se kahan hai?", "service_location"),
                          ("Hamare showrooms Delhi mein hain. Aap kis area se hain?", "location")):
            s = SimpleNamespace(tg={}, id="t", transcript=[{"role": "user", "text": "Meri gaadi ready hui kya?"}, {"role": "assistant", "text": bot}])
            self.assertEqual(T.turn(s, "Okhla", False, {}).kind, want)


class Bodies(unittest.TestCase):
    D = ROOT.parent / "face/assets_red/prepared/clips_neha_lp"

    def test_every_expression_has_its_clips_and_track(self):
        names = set(re.findall(r'"(\w+)"', re.search(r"for \(const n of \[([^\]]*?\"apologetic\"[^\]]*)\]", (ROOT / "web/split_hg.js").read_text(encoding="utf-8")).group(1)))
        self.assertEqual(len(names), 11)
        track = json.loads((self.D / "hg_bodies.json").read_text())
        for n in names:
            self.assertIn("x_" + n, track)
            for q, kb in (("hd", 3000), ("lo", 300)):
                self.assertLess((self.D / f"hg_{q}_x_{n}.webm").stat().st_size, kb * 1024)


if __name__ == "__main__":
    unittest.main()
