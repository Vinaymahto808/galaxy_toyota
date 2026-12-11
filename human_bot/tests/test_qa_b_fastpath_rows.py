"""2026-12-09 QA (fixer B): call-note fast answers must not state facts the structured data does not have.

Ground truth: data/structured/dealers.json, service_kb.json, insurance_kb.json (its do_not_say list). One bodyshop
(Moti Nagar); free pick & drop only inside the Elite Protection package; no insurer names; no promise Neha cannot keep.
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROWS = Path(__file__).resolve().parents[1] / "data" / "fastpath_rows.json"
FILLER = re.compile(r"^\s*(?:achha ji|acha ji|accha ji|haan ji|ji haan|ji zaroor|zaroor|bilkul|theek hai|dekhti hoon|"
                    r"chinta mat kijiye|koi baat nahi)\b", re.I)
UNVERIFIED = re.compile(
    r"Moti Nagar (?:aur|ya) Okhla\b|Okhla body ?shop|pick ?up (?:aur|and) drop facility (?:zaroor )?available|"
    r"warranty (?:period )?mein (?:bhi )?(?:roadside|RSA)|customer lounge mein wait|UPI, card ya cash se kar sakte|"
    r"bill WhatsApp par bhej diya jaata|reschedule kar deti|note kar li|manager call kar|confirm karke bata|"
    r"\bICICI\b|\bHDFC\b|Go ?Digit|\bBajaj\b|15 se 25|slot book kar|check karwa deti|baat karwa deti|"
    r"towing arrange karwa|evaluation free|free valuation", re.I)


@unittest.skipUnless(ROWS.exists(), "data/fastpath_rows.json is local (git-ignored)")
class FastRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(ROWS.read_text(encoding="utf-8"))["rows"]

    def test_no_unverified_claims(self):
        for r in self.rows:
            self.assertIsNone(UNVERIFIED.search(r["answer"]), (r["url"], r["answer"]))

    def test_short_no_filler_question_last(self):
        for r in self.rows:
            a = r["answer"].strip()
            self.assertLessEqual(len(re.findall(r"[.?!](?:\s|$)", a)), 3, (r["url"], a))
            self.assertIsNone(FILLER.search(a), (r["url"], a))
            self.assertTrue(a.endswith("?"), (r["url"], a))

    def test_bodyshop_and_pickup_rows_match_the_data(self):
        by = {r["url"].rsplit("/", 1)[-1]: r["answer"] for r in self.rows}
        for rid in ("V022", "V058", "I006"):
            self.assertIn("Moti Nagar", by[rid])
            self.assertNotIn("Okhla", by[rid].replace("Moti Nagar, Azadpur, Okhla, Narela", ""))
        self.assertIn("Elite Protection", by["V003"])
        self.assertNotIn("reschedule kar deti", by["V051"])


if __name__ == "__main__":
    unittest.main()
