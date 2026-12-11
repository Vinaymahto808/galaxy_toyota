"""Location-wise service answers (llm/toyota_service_kb.py): the right centre per area, the nearest one for areas without
a centre, None for turns that are not 'service at a place', and no number that is not in dealers.json.

    python -m pytest human_bot/tests/test_service_kb.py -q
"""
import json
import re
import sys
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))

from llm import toyota as T  # noqa: E402
from llm import toyota_service_kb as S  # noqa: E402

DEALERS = json.loads((T.DATA / "dealers.json").read_text(encoding="utf-8"))
KNOWN_PHONES = {re.sub(r"\D", "", p)[-10:] for d in DEALERS for p in d.get("phones") or []}
KB = json.loads((T.DATA / "service_kb.json").read_text(encoding="utf-8"))

MN, AZ, OK, NR, BS = ("/locations/galaxy-toyota-service-moti-nagar", "/locations/galaxy-toyota-service-azadpur",
                      "/locations/galaxy-toyota-service-okhla", "/locations/galaxy-toyota-service-narela",
                      "/locations/galaxy-toyota-moti-nagar-bodyshop")

CASES = [  # (turn, en, expected page)
    ("Okhla mein service karwani hai", False, OK),
    ("Narela service centre kahan hai", False, NR),
    ("Dwarka ke paas service", False, MN),
    ("bodyshop Moti Nagar", False, BS),
    ("AC service Azadpur mein hoti hai?", False, AZ),
    ("Rajapuri se hoon, gaadi ki servicing karwani hai", False, MN),
    ("Shalimar ke paas service centre batao", False, AZ),
    ("Rohini mein rehta hoon, car service kahan karwaun", False, AZ),
    ("Chattarpur mein service karwani hai", False, OK),
    ("Lajpat Nagar ke paas express service", False, OK),
    ("Moti Nagar mein T-Gloss hota hai?", False, MN),
    ("Where is the service center in Narela?", True, NR),
    ("I want to get my car serviced near Dwarka", True, MN),
    ("Is there a Toyota workshop in Azadpur?", True, AZ),
    ("ओखला में सर्विस करवानी है", False, OK),
    ("नरेला में सर्विस सेंटर कहाँ है", False, NR),
    ("मोती नगर बॉडी शॉप", False, BS),
    ("Gurgaon se hoon, service kahan karwaun", False, OK),
    ("Shalimar mein accident wali gaadi theek karwani hai", False, BS),
]

NOT_SERVICE = ["Okhla showroom ka address", "Fortuner ka price kya hai", "service karwani hai", "Dwarka mein test drive chahiye",
               "hello Neha", "Moti Nagar showroom kab tak khula hai", "What is the on-road price of Glanza in Dwarka?",
               "Innova Hycross ki mileage kitni hai"]


def numbers(line: str) -> list[str]:
    """Every phone-like number in a spoken line ('95829 40202' -> '9582940202')."""
    return [re.sub(r"\D", "", m) for m in re.findall(r"(?<!\d)\d{5}\s?\d{5}(?!\d)", line)]


class ServiceLocation(unittest.TestCase):
    def test_right_location_per_phrasing(self):
        for text, en, page in CASES:
            with self.subTest(text=text):
                r = S.service_location_answer(text, en)
                self.assertIsNotNone(r, text)
                self.assertEqual(r.kind, "service_location")
                self.assertEqual(r.path, page)

    def test_phone_address_hours_and_booking_offer(self):
        for text, en, page in CASES:
            with self.subTest(text=text):
                r = S.service_location_answer(text, en)
                d = next(x for x in DEALERS if f"/locations/{x['slug']}" == page)
                self.assertIn(T.spoken_phone(d["phones"][0]), r.line)
                self.assertIn(d["address"].split(",")[0], r.line)
                self.assertRegex(r.line, r"\d{1,2}:\d{2}")
                self.assertRegex(r.line, r"\?\s*[^?]*$")            # ends with the booking question (+ advisor line)
                self.assertRegex(r.line.lower(), r"booking")

    def test_no_invented_numbers(self):
        for text, en, _ in CASES + [("Moti Nagar mein service ka price kya hai", False, MN),
                                    ("Okhla service centre pick up drop dete ho?", False, OK)]:
            r = S.service_location_answer(text, en)
            for n in numbers(r.line):
                self.assertIn(n, KNOWN_PHONES, f"{text}: {n} not in dealers.json")
            self.assertNotRegex(r.line, r"(₹|rs\.?\s*\d|\brupees?\b|\d+\s*%|\boff\b)", text)

    def test_nearest_fallback_says_so(self):
        r = S.service_location_answer("Dwarka ke paas service", False)
        self.assertIn("Dwarka ke sabse paas", r.line)
        r = S.service_location_answer("I want to get my car serviced near Dwarka", True)
        self.assertIn("nearest to Dwarka", r.line)
        r = S.service_location_answer("Rohini mein rehta hoon, car service kahan karwaun", False)
        self.assertIn("Rohini", r.line)
        self.assertEqual(r.filed["service_location"], "galaxy-toyota-service-azadpur")

    def test_not_service_turns_are_none(self):
        for text in NOT_SERVICE:
            with self.subTest(text=text):
                self.assertIsNone(S.service_location_answer(text, False))

    def test_unknowns_stay_unknown(self):
        r = S.service_location_answer("Moti Nagar mein service ka price kya hai", False)
        self.assertIn("website par nahi", r.line)
        r = S.service_location_answer("Okhla service centre pick up drop dete ho?", False)
        self.assertIn("zikr nahi", r.line)
        r = S.service_location_answer("Azadpur mein express service milti hai?", True)
        self.assertIn("does not list Express Maintenance", r.line)
        r = S.service_location_answer("Okhla mein express service hoti hai?", False)
        self.assertIn("Express Maintenance listed hai", r.line)

    def test_english_is_english(self):
        r = S.service_location_answer("Where is the service center in Narela?", True)
        self.assertTrue(r.line.startswith("Our Narela service centre"))
        self.assertNotIn("Hamara", r.line)

    def test_actions_are_connect_buttons_or_empty(self):
        r = S.service_location_answer("Okhla mein service karwani hai", False)
        self.assertIsInstance(r.actions, list)
        if getattr(T, "connect_actions", None):
            self.assertTrue(any("9582940202" in a.get("href", "") for a in r.actions))


class KBFile(unittest.TestCase):
    def test_kb_locations_match_dealers(self):
        locs = {x["slug"]: x for x in KB["service_locations"]}
        self.assertEqual(set(locs), {p.rsplit("/", 1)[1] for p in (MN, AZ, OK, NR, BS)})
        by = {d["slug"]: d for d in DEALERS}
        for slug, x in locs.items():
            self.assertEqual(x["phones"], by[slug]["phones"])
            self.assertEqual(x["address"], by[slug]["address"])
            self.assertTrue(x["page_url"].startswith("https://www.galaxytoyota.in/locations/"))
            self.assertTrue(x["services_listed"]["source_url"])
            self.assertFalse(x["pickup_drop"]["stated"])

    def test_general_has_sources_and_no_prices(self):
        g = KB["general"]
        for f in g["how_to_book"] + g["faq_service"]:
            self.assertTrue(f["source_url"].startswith("https://www.galaxytoyota.in"))
        self.assertTrue(all(p["price"] is None for p in g["service_packages"]["packages"]))
        self.assertEqual(len(g["service_categories"]), 11)

    def test_facts_block(self):
        f = S.service_kb_facts("Dwarka ke paas service")
        self.assertLessEqual(len(f), 1200)
        self.assertIn("nearest: Moti Nagar", f)
        self.assertIn("9643101006", f)
        g = S.service_kb_facts("kuch bhi")
        self.assertLessEqual(len(g), 1200)
        self.assertIn("Never invent", g)
        for n in re.findall(r"(?<!\d)\d{10}(?!\d)", f + g):
            self.assertIn(n, KNOWN_PHONES)


if __name__ == "__main__":
    unittest.main()
