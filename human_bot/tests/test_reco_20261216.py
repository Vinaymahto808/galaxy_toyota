"""2026-12-16 owner: "Aap sahi option batao" must get real cars, never "Main sahi gaadi suggest karti hoon" again and again."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm import toyota as T  # noqa: E402


class S:
    def __init__(self):
        self.transcript = []


def talk(*said):
    s, out = S(), []
    for x in said:
        r = T.need_said(s, x, x, False)
        s.transcript += [{"role": "user", "text": x}, {"role": "assistant", "text": r.line if r else "ok"}]
        out.append(r)
    return out


class Reco(unittest.TestCase):
    def cars(self, r, lo=None, hi=None):
        """An answer with cars, each price one that is listed for that car."""
        self.assertIsNotNone(r)
        self.assertEqual(r.kind, "need_pick")
        self.assertNotRegex(r.line, r"suggest karti hoon|5-seater chahiye, ya|apne liye chahiye")
        ks = T.find_models(r.line)
        self.assertTrue(ks, r.line)
        self.assertIn("ex-showroom", r.line)
        for k in ks:
            ps = [p for _, p in T.data().model_prices(k) if T.rupees(p, False) in r.line]
            self.assertTrue(ps, (k, r.line))
            if hi:
                self.assertTrue(any((lo or 0) <= p <= hi for p in ps), (k, r.line))
        return ks

    def test_the_owners_call(self):
        r = talk("Mujhe nayi car leni hai", "10-12 lakh", "Apne aur family both.", "Aap sahi option batao is range mein.", "Mere price range mein aap sahi option batao is range mein.")
        self.assertEqual([x.kind for x in r[:3]], ["need_use", "need_use", "need_seats"])
        self.assertEqual(len(self.cars(r[3], 1000000, 1200000)), 2)
        self.assertEqual(len(self.cars(r[4], 1000000, 1200000)), 1)          # asked again: one clear pick, not the same line
        self.assertNotEqual(r[3].line, r[4].line)

    def test_a_to_d(self):
        self.cars(talk("Mera budget 10-12 lakh hai. Aap best car suggest karo.")[0], 1000000, 1200000)
        self.cars(talk("Family aur personal dono use ke liye chahiye. Aap hi suitable option batao.")[0])
        c = self.cars(talk("Mera budget 12 lakh hai", "5-seater ya 7-seater koi bhi chalegi. Budget ke andar best batao.")[1], 0, 1200000)
        self.assertEqual({T.data().by_key[k]["seating_capacity"] for k in c}, {5, 7})
        self.cars(talk("Mujhe nayi car leni hai", "Family ke liye", "Mujhe baar-baar question mat puchiye, aap best option bataiye.")[2])

    def test_e_the_cars_in_the_budget(self):
        r = talk("10-12 lakh budget hai", "Is budget mein Toyota ki kaun-kaun si gaadi mil sakti hai?", "haan batao")
        self.assertEqual(r[1].kind, "need_list")
        self.assertEqual(set(T.find_models(r[1].line)), {m["model_key"] for m in T.data().models if T.data().range_of(m["model_key"])[0] <= 1200000})
        self.cars(r[2], 1000000, 1200000)

    def test_every_wording(self):
        for t in ("Aap sahi option batao.", "Mere budget mein gaadi suggest karo.", "Aap hi decide karo.", "Jo best ho woh batao.", "Mere price range mein option bataiye.", "aap hi bataiye", "you decide"):
            self.cars(talk("Mujhe nayi car leni hai", "15 lakh, family ke liye", t)[2], 0, 1500000)

    def test_too_small_a_budget_is_said(self):
        self.assertIn("nahi hai", talk("5 lakh budget hai, aap best car suggest karo")[0].line)

    def test_not_for_other_questions(self):
        for t in ("Hyryder ki price kya hai", "best service center batao", "iska mileage batao", "sahi number bata do", "best insurance batao", "EMI bata do", "koi achha offer batao"):
            self.assertFalse(T.leaves_choice(t), t)


if __name__ == "__main__":
    unittest.main()
