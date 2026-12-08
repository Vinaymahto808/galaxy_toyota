"""Owner 2026-11-26: Neha says this customer's model + number back once, spaced for the voice, so a misheard
number is caught at once (not carried to the read-back)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


class CarConfirm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app  # noqa: PLC0415
        cls.f = staticmethod(app.car_confirm)

    def test_model_and_number_spaced(self):
        self.assertEqual(self.f({"car": "Swift", "registration": "DL 3C AB-1234"}, False),
                         "Ji, note kar liya: aapki Swift, number D L 3 C A B 1 2 3 4. Kuch galat ho toh bata dijiye.")

    def test_only_model(self):
        self.assertIn("aapki Creta.", self.f({"car": "Creta"}, False))

    def test_english(self):
        self.assertEqual(self.f({"car": "Creta", "registration": "HR26DQ5678"}, True),
                         "Got it: your Creta, number H R 2 6 D Q 5 6 7 8. If anything is wrong, just tell me.")

    def test_nothing_known_says_nothing(self):
        self.assertEqual(self.f({}, False), "")


if __name__ == "__main__":
    unittest.main()
