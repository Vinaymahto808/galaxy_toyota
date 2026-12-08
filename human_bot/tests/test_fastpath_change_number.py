"""2026-11-30 go-live QA: "aapka phone number kya hai?" (the workshop's number) got the saved "change my booking
number" answer ("naya mobile number bata dijiye ... booking update"). A change-number row needs a change word."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm.fastpath import FastPath, Row  # noqa: E402

ROWS = [
    Row("loop-change-number", ["Booking mein mobile number badalna hai", "Mera number change karna hai",
                               "I want to change my phone number in the booking"],
        "Ji, naya mobile number bata dijiye, main team ko note karwa deti hoon taaki booking update ho jaaye.", ""),
    Row("u1", ["Kya pickup aur drop free hai?", "Is pickup and drop free?"], "Haan ji, pickup-drop complimentary hai.", ""),
    Row("u2", ["Workshop kitne baje khulta hai?", "What are your workshop timings?"], "Subah 9 se shaam 7.", ""),
]


class ChangeNumberRow(unittest.TestCase):
    def setUp(self):
        self.fp = FastPath(ROWS)

    def test_asking_our_number_is_not_a_change(self):
        for q in ("aapka phone number kya hai?", "aapka contact number kya hai", "What is your phone number?"):
            m = self.fp.match(q)
            self.assertTrue(m is None or m.row.url != "loop-change-number", (q, m and m.row.url))

    def test_change_request_still_matches(self):
        for q in ("Mera number change karna hai", "booking mein mobile number badalna hai"):
            m = self.fp.match(q)
            self.assertIsNotNone(m, q)
            self.assertEqual(m.row.url, "loop-change-number")


if __name__ == "__main__":
    unittest.main()
