"""Galaxy Toyota insurance KB: site-only facts, location-wise routing, real phone numbers, no invented premiums.

    python -m pytest human_bot/tests/test_insurance_kb.py -q
"""
import json
import re
import sys
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))

from llm import toyota as T  # noqa: E402
from llm import toyota_insurance_kb as K  # noqa: E402

DEALERS = json.loads((T.DATA / "dealers.json").read_text(encoding="utf-8"))
PHONES = {re.sub(r"\D", "", p)[-10:] for d in DEALERS for p in d.get("phones") or []}
BODYSHOP = "/locations/galaxy-toyota-moti-nagar-bodyshop"
# money / discount figures, and insurer names: the site states none of them
MONEY_RE = re.compile(r"₹|\brs\.?\s?\d|rupe\w*|\d+\s*%|percent|\blakh\b|hazaar|thousand|\d{1,3},\d{3}|\bdiscount\b", re.I)
INSURERS_RE = re.compile(r"\b(icici|hdfc|ergo|go\s+digit|digit|bajaj|allianz|tata\s+aig|new\s+india|reliance|sbi\s+general|oriental|"
                         r"united\s+india|iffco|tokio|cholamandalam|kotak|royal\s+sundaram|acko|liberty)\b", re.I)
# premium / discount amounts in the KB ("100% genuine parts", "100% Cashless Claims" are site wording, not figures)
FIGURE_RE = re.compile(r"₹|\brs\.?\s?\d|rupe\w*|(?<!\d)(?!100\s*%)\d+\s*%|percent|\blakh\b|\d{1,3},\d{3}(?!\s*km)", re.I)
PROMISE_RE = re.compile(r"guarantee|best\s+rate|surely|pakka|definitely\s+approved|within\s+60|60\s+min", re.I)

PHRASES = [   # (text, en, expected path or None for /insurance, must-contain words)
    ("Moti Nagar mein insurance claim kahan hota hai", False, BODYSHOP, ["claim", "96431 02001"]),
    ("Okhla ke paas insurance renewal", False, "/locations/galaxy-toyota-okhla", ["renewal", "Toyota Protect", "83739 16483"]),
    ("insurance renew karwana hai", False, "/insurance", ["renewal", "No Claim Bonus"]),
    ("what documents do I need for car insurance", True, "/insurance", ["RC", "address proof"]),
    ("zero dep kya hota hai", False, "/insurance", ["Zero depreciation", "10 saal"]),
    ("मोती नगर में बीमा क्लेम कहाँ होता है", False, BODYSHOP, ["claim", "Moti Nagar bodyshop"]),
    ("बीमा के लिए कौन से कागज चाहिए", False, "/insurance", ["RC"]),
    ("इंश्योरेंस रिन्यू करवाना है", False, "/insurance", ["renewal"]),
    ("Chattarpur mein cashless claim karna hai", False, "/locations/galaxy-toyota-service-okhla", ["Okhla service centre", "96431 02001"]),
    ("insurance premium kitna hai Fortuner ka", False, "/insurance", ["website par nahi", "Quote"]),
    ("is cashless claim available?", True, "/insurance", ["cashless", "genuine Toyota parts"]),
    ("Dwarka me insurance kahan milega", False, "/locations/galaxy-toyota-dwarka", ["Dwarka showroom"]),
    ("new car insurance chahiye", False, "/insurance", ["Toyota Protect"]),
    ("insurance ke liye number do", False, "/insurance", ["96431 01006", "info@galaxytoyota.in"]),
    ("add-ons kya kya hain insurance mein", False, "/insurance", ["engine protector", "return to invoice"]),
    ("Return to invoice cover milta hai?", True, "/insurance", ["8 years"]),
    ("how do I claim insurance after an accident", True, "/insurance", ["inform your insurer", "surveyor"]),
    ("claim ke liye kya documents lagte hain", False, "/insurance", ["police report", "FIR"]),
    ("Azadpur ke paas gaadi ka bima claim", False, "/locations/galaxy-toyota-service-azadpur", ["Azadpur service centre"]),
]


class InsuranceKBFile(unittest.TestCase):
    def test_kb_has_topics_locations_sources_and_missing(self):
        kb = K.kb()
        for t in ("new_insurance", "renewal", "claim_process", "cashless", "documents", "add_ons", "contact"):
            self.assertTrue(kb["topics"][t], t)
            for f in kb["topics"][t]:
                self.assertTrue(f["source_url"].startswith("https://www.galaxytoyota.in/"), f)
        self.assertTrue(kb["missing_on_site"])
        locs = kb["locations"]["claims"] + kb["locations"]["accident_repair_body_paint"] + kb["locations"]["toyota_protect_listed"]
        for loc in locs:
            d = next(x for x in DEALERS if x["slug"] == loc["slug"])
            self.assertEqual(loc["phones"], d["phones"])
            self.assertEqual(loc["address"], d["address"])
            self.assertEqual(loc["hours"], d["hours"])
            self.assertTrue(loc["source_url"].startswith("https://www.galaxytoyota.in/locations/"))
        self.assertFalse(FIGURE_RE.search(json.dumps(kb["topics"], ensure_ascii=False)))


class InsuranceKBAnswer(unittest.TestCase):
    def check_line(self, line):
        for m in re.finditer(r"\b(\d{5}) (\d{5})\b", line):
            self.assertIn(m.group(1) + m.group(2), PHONES, line)
        for m in re.finditer(r"(?<!\d)\d{10}(?!\d)", line):
            self.assertIn(m.group(0), PHONES, line)
        self.assertFalse(MONEY_RE.search(line), line)
        self.assertFalse(INSURERS_RE.search(line), line)
        self.assertFalse(PROMISE_RE.search(line), line)
        self.assertLessEqual(len(re.findall(r"[.?!](?:\s|$)", line)), 3, line)

    def test_phrasings(self):
        for text, en, path, words in PHRASES:
            with self.subTest(text=text):
                r = K.insurance_kb_answer(text, en)
                self.assertIsNotNone(r)
                self.assertEqual(r.kind, "insurance")
                self.assertEqual(r.path, path)
                for w in words:
                    self.assertIn(w.lower(), r.line.lower())
                self.check_line(r.line)
                self.assertTrue(r.line.rstrip().endswith("?"), r.line)   # closes with the callback offer

    def test_english_answers_are_english(self):
        r = K.insurance_kb_answer("Where can I renew my insurance near Okhla?", True)
        self.assertIn("Shall I have the team call you", r.line)
        self.assertNotRegex(r.line, r"\b(hai|hamara|karwa)\b")

    def test_location_actions(self):
        has = callable(getattr(T, "connect_actions", None))
        for text, slug in (("Moti Nagar mein insurance claim kahan hota hai", "galaxy-toyota-moti-nagar-bodyshop"),
                           ("Okhla ke paas insurance renewal", "galaxy-toyota-okhla")):
            r = K.insurance_kb_answer(text, False)
            self.assertEqual(r.path, f"/locations/{slug}")
            if has:
                self.assertTrue(r.actions)
                ph = re.sub(r"\D", "", next(d for d in DEALERS if d["slug"] == slug)["phones"][0])
                self.assertTrue(any(ph in a.get("href", "") for a in r.actions), r.actions)
            else:
                self.assertEqual(r.actions, [])

    def test_actions_guarded_when_connect_actions_missing(self):
        orig = getattr(T, "connect_actions", None)
        try:
            if orig is not None:
                delattr(T, "connect_actions")
            r = K.insurance_kb_answer("Okhla ke paas insurance renewal", False)
            self.assertEqual(r.actions, [])
            self.assertEqual(r.path, "/locations/galaxy-toyota-okhla")
        finally:
            if orig is not None:
                T.connect_actions = orig

    def test_nearest_location_fallback(self):
        cases = [   # area that is not a Galaxy location -> toyota.NEAR's nearest one
            ("Janakpuri ke paas accident claim", False, BODYSHOP, "Janakpuri ke sabse paas"),
            ("Saket se hoon, insurance claim kahan karun", False, "/locations/galaxy-toyota-service-okhla", "Saket ke sabse paas"),
            ("Noida near insurance renewal", True, "/locations/galaxy-toyota-okhla", "Closest to Noida"),
            ("Rohini mein insurance renew karna hai", False, "/locations/galaxy-toyota-shalimar-place", "Rohini ke sabse paas"),
            ("Pitampura ke paas bima claim", False, "/locations/galaxy-toyota-service-azadpur", "Pitampura ke sabse paas"),
        ]
        for text, en, path, lead in cases:
            with self.subTest(text=text):
                r = K.insurance_kb_answer(text, en)
                self.assertEqual(r.path, path)
                self.assertIn(lead, r.line)
                self.check_line(r.line)

    def test_claim_without_area_names_the_bodyshop(self):
        r = K.insurance_kb_answer("insurance claim karna hai", False)
        self.assertEqual(r.path, "/insurance")
        self.assertIn("Moti Nagar bodyshop", r.line)
        self.assertIn("96431 02001", r.line)

    def test_non_insurance_turns_return_none(self):
        for text in ("Fortuner ka price kya hai", "service book karna hai", "Moti Nagar showroom kahan hai", "hello",
                     "test drive book karo", "privacy policy dikhao", "warranty kitni hai", "accident ho gaya", "",
                     "Innova Hycross ka mileage", "फॉर्च्यूनर की कीमत"):
            with self.subTest(text=text):
                self.assertIsNone(K.insurance_kb_answer(text, False))


class InsuranceKBFacts(unittest.TestCase):
    def test_fact_block(self):
        for text in [p[0] for p in PHRASES] + ["insurance", "Okhla ke paas claim"]:
            with self.subTest(text=text):
                f = K.insurance_kb_facts(text)
                self.assertLessEqual(len(f), 1200)
                self.assertIn("NOT ON SITE", f)
                self.assertFalse(INSURERS_RE.search(f), f)
                for m in re.finditer(r"(?<!\d)\d{10}(?!\d)", f):
                    self.assertIn(m.group(0), PHONES)

    def test_fact_block_location(self):
        f = K.insurance_kb_facts("Okhla ke paas claim")
        self.assertIn("/locations/galaxy-toyota-service-okhla", f)
        self.assertIn("9643102001", f)   # the Moti Nagar bodyshop: cashless claims assistance
        f = K.insurance_kb_facts("Okhla ke paas insurance renewal")
        self.assertIn("/locations/galaxy-toyota-okhla", f)


if __name__ == "__main__":
    unittest.main()
