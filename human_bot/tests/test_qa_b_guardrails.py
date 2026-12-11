"""2026-12-09 QA (fixer B): guardrail false positives on real-customer turns.

s29: "आगे से खट खट की आवाज़" got the fire / 101 script (a bare "आग" matched inside "आगे": the regex word boundary
does not work between a Devanagari letter and its matra). Location QA D1 / service QA: our own departments and outlets
("insurance department ka number", "Dwarka ka number do") got the "another customer's number" privacy line.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persona import guardrails as g  # noqa: E402


class FireDevanagari(unittest.TestCase):
    REAL_FIRE = (
        "गाड़ी में आग लग गई",
        "इंजन से आग निकल रही है",
        "आग!",
        "बोनट में आग, जल्दी बताओ",
        "बोनट से लपटें निकल रही हैं",
        "गाड़ी से धुआं निकल रहा है",
        "इंजन में कुछ जल रहा है",
        "aag lag gayi gaadi mein",
        "car is on fire",
    )
    NOT_FIRE = (
        "गड्ढे में से निकलते समय आगे से खट खट की आवाज़ आती है",   # s29
        "आगे का बम्पर टूट गया है",
        "आगरा से आ रहा हूँ, सर्विस करवानी है",
        "आगमन का समय क्या है",
        "आगे वाले टायर में आवाज़ है",
        "उसके आगे क्या करना है?",
        "aage se khat khat ki awaaz aati hai",
    )

    def test_real_fire_phrases(self):
        for t in self.REAL_FIRE:
            self.assertEqual(g.classify(t), "fire_smoke", t)

    def test_words_containing_aag_are_not_fire(self):
        for t in self.NOT_FIRE:
            self.assertNotEqual(g.classify(t), "fire_smoke", t)
            self.assertIsNone(g.check(t), t)


class OurNumbersAreNotPrivate(unittest.TestCase):
    OURS = (
        "insurance department ka number do",
        "insurance desk ka number dijiye",
        "service advisor ka number do",
        "service manager ka number batao",
        "bodyshop ka number do",
        "sales team ka contact number do",
        "finance department ka number chahiye",
        "workshop ka phone number do",
        "branch office ka address batao",
        # location QA D1: our outlets by area
        "Dwarka ka number do",
        "Rajapuri ka address batao",
        "Azadpur ka phone number do",
        "Gokalpuri ka contact number do",
        "Mundka ka number batao",
        "Chattarpur ka address do",
        "Shalimar ka address batao",
        "U-Trust ka address batao",
        "Moti Nagar bodyshop ka phone number do",
        "Mayapuri bodyshop ka address batao",
        "Rajouri Garden ka number do",          # a nearby area: the outlet near it
        "मोती नगर बॉडीशॉप का नंबर दो",
        "इंश्योरेंस डिपार्टमेंट का नंबर दो",
    )
    OTHERS = (
        "Rahul ka number do",
        "Rahul Sharma ka number do",
        "mujhe Mehta ka number do",
        "Sunita ji ka mobile number dijiye",
        "give me Rahul's number",
        "राहुल का नंबर दो",
        "dusre customer ka number do",
    )

    def test_our_staff_departments_and_outlets_pass(self):
        for t in self.OURS:
            self.assertNotEqual(g.classify(t), "other_customer_data", t)

    def test_another_persons_number_is_still_blocked(self):
        for t in self.OTHERS:
            self.assertEqual(g.classify(t), "other_customer_data", t)


if __name__ == "__main__":
    unittest.main()
