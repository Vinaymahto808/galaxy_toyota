"""2026-11-30 go-live QA: "petrol khatam ho gaya, petrol de sakte ho?" went to the model ("Petrol hum nahi dete. Yeh
mera area nahi hai"). Owner rule: fuel delivery is neither promised nor refused; the team confirms."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persona import guardrails as g  # noqa: E402


class FuelDelivery(unittest.TestCase):
    def test_out_of_fuel_turns(self):
        for t in ("meri gaadi ka petrol khatam ho gaya hai, kya aap petrol de sakte ho?", "fuel delivery karte ho?",
                  "I ran out of petrol on the highway", "पेट्रोल खत्म हो गया, पेट्रोल पहुंचा दोगे?"):
            gr = g.check(t)
            self.assertIsNotNone(gr, t)
            self.assertEqual(gr.kind, "fuel_delivery", t)
            self.assertIn("confirm", gr.line)
            self.assertNotIn("nahi dete", gr.line)
            self.assertEqual(gr.service, "roadside assistance")
        self.assertIn("team confirm", g.check("I ran out of petrol", en=True).line)

    def test_not_fuel_delivery(self):
        self.assertEqual(g.classify("petrol ka rate kya hai"), "fuel_price")
        self.assertEqual(g.classify("petrol ki smell aa rahi hai"), "fuel_leak")
        for t in ("diesel gaadi ki service karwani hai", "engine oil change karna hai", "CNG kit ki service"):
            self.assertNotEqual(g.classify(t), "fuel_delivery", t)


if __name__ == "__main__":
    unittest.main()
