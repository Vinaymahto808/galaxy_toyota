"""2026-11-30 go-live QA: a price question answered by a saved row that has no price in it ("service kitne ki hai?"
-> the duration row, "PPF kitne ki hai?" -> the PPF warranty row, "AC gas refill cost?" -> refill frequency)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


class _Fast:
    def __init__(self, text):
        self._t = text

    def text(self, language):
        return self._t


class FastPriceFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app  # noqa: PLC0415
        cls.app = app

    def ok(self, q, a, lang="hinglish"):
        return self.app.fast_usable(_Fast(a), q, lang)

    def test_non_price_rows_refused_for_price_questions(self):
        self.assertFalse(self.ok("service kitne ki hai?", "Oil change ya battery replacement jaisa routine kaam 2 se 3 "
                                 "ghante mein ho jata hai... estimate ke saath exact timeline bata dete hain."))
        self.assertFalse(self.ok("PPF coating kitne ki hai Creta ke liye?", "PPF ke saath E-warranty certificate milta "
                                 "hai. Warranty kitne saal ki hogi ye film brand par depend karta hai, team confirm karegi."))
        self.assertFalse(self.ok("How much does AC gas refill cost for a Honda City?",
                                 "No, a healthy sealed system shouldn't need a refill for years. If you refill every season "
                                 "there is a leak; we trace and fix it so you stop paying for gas that escapes.", "english"))

    def test_price_rows_still_fit(self):
        self.assertTrue(self.ok("dent paint kitne ka?", "Price aapki car aur kaam par depend karta hai, isliye exact "
                                "estimate team inspection ke baad deti hai."))
        self.assertTrue(self.ok("pickup ka charge kitna hai?", "Pickup aur drop complimentary hai, poore Delhi NCR mein."))


if __name__ == "__main__":
    unittest.main()
