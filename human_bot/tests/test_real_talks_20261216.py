"""12 real customer talks through the voice model (2026-12-16): the answers that were wrong, and what must stay as it was."""
import unittest

from llm import toyota
from server import app


def ans(q, models=()):
    return toyota.info_answer(q, False, list(models) or toyota.find_models(q)).line


def said(*t):
    return [{"role": "user", "text": x} for x in t]


class RealTalks(unittest.TestCase):
    def test_talk_about_a_car_is_not_a_phone_call(self):
        self.assertFalse(toyota.wants_call("Hello ma'am, Fortuner ke liye baat karni thi"))
        self.assertFalse(toyota.wants_call("Glanza ke baare mein baat karni hai"))
        for q in ("Moti Nagar showroom se baat karni hai", "Okhla se connect kara do", "showroom se baat karni hai"):
            self.assertTrue(toyota.wants_call(q), q)

    def test_selling_the_old_car(self):
        self.assertIn("bech sakte", ans("purani gaadi bechni hai, U Trust mein"))
        self.assertNotIn("bech sakte", ans("U-Trust Shalimar ka address"))

    def test_variant_price(self):
        self.assertIn("24.37", ans("price kya hai VX ka", ["crysta"]))
        self.assertNotIn("34.76", ans("uska price kya hai four by four ka?", ["fortuner"]))

    def test_topic_of_the_talk(self):
        t = app.rt_topic
        self.assertIn("service centre", t("Okhla le aaun?", said("brake lagane par awaaz aa rahi hai", "Corolla Altis hai")))
        self.assertIn("service centre", t("aur Janakpuri se?", said("Dwarka se nearest service center kaunsa hai?")))
        self.assertIn("evaluation", t("inspection kahan hoga", said("purani gaadi bechni hai")))
        self.assertIn("evaluation", t("Innova Crysta 2018 hai", said("purani gaadi bechni hai")))
        for q, talk in (("Okhla showroom kahan hai", "service karwani hai"), ("Dwarka mein hai?", "test drive karni hai"), ("Fortuner ki price", "purani gaadi bechni hai")):
            self.assertEqual(q, t(q, said(talk)))

    def test_language_and_seats_carry_on(self):
        self.assertTrue(app.rt_english("Petrol automatic preferred", said("I need a 7 seater for my family of 6, budget around 20 lakh")))
        self.assertFalse(app.rt_english("Taisor", said("koi offer chal raha hai abhi")))
        self.assertFalse(app.rt_english("haan book kar do", said("What is the price of the Fortuner?")))
        self.assertIn("7 seater", app.rt_topic("Petrol automatic preferred", said("Hi, I need a 7 seater")))
        self.assertEqual("CNG mein hai?", app.rt_topic("CNG mein hai?", said("5 seater chahiye", "Glanza kaisi hai")))

    def test_danger_first_and_no_towing_promise(self):
        for q, w in (("Gaadi se dhuan aa raha hai, kya karun", "engine band"), ("accident mein chot lagi hai", "112"), ("brake fail ho gaya", "mat chalaiye"),
                     ("engine garam ho gaya hai", "radiator"), ("gaadi raste mein band ho gayi", "hazard")):
            line = app.rt_safety(q, False, None)
            self.assertIn(w, line, q)
            self.assertNotRegex(line.lower(), "towing|pickup")
        for q in ("Fortuner ki price", "brake lagane par awaaz aa rahi hai", "insurance claim kaise kare", "AC garam hawa de raha hai", "showroom band kab hota hai"):
            self.assertEqual("", app.rt_safety(q, False, None), q)


if __name__ == "__main__":
    unittest.main()
