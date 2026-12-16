"""Voice mode like a person (owner 2026-12-16): patience rules, the car's facts handed over once, "petrol hai ya diesel?"."""
import re
import unittest

from llm import rt_voice
from server import app


class Human(unittest.TestCase):
    def test_fuel_question_about_the_same_car(self):
        for q in ("petrol hai ya diesel?", "isme diesel aati hai?", "diesel hai kya", "is it petrol or diesel?"):
            self.assertTrue(app.RT_SAME_CAR_FUEL_RE.fullmatch(q), q)
        for q in ("CNG mein kaun si gaadi aati hai", "diesel SUV dikhao", "hybrid cars", "koi aur diesel gaadi hai"):
            self.assertFalse(app.RT_SAME_CAR_FUEL_RE.fullmatch(q), q)

    def test_rules(self):
        ins = rt_voice.s2s_instructions({"display_name": "Neha", "company": "Galaxy Toyota"}, ["Toyota Glanza"])
        for x in ("never call the customer Neha", "car_facts", "Ji, aaram se.", "Never ask for a day or time"):
            self.assertIn(x, ins)
        self.assertFalse(re.search(r"\d+(?:\.\d+)? lakh rupees (?:hai|se)", ins))      # no real price in the prompt


if __name__ == "__main__":
    unittest.main()
