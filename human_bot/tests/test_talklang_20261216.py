"""2026-12-16 owner: Neha must not switch from Hindi to English by herself (llm/talklang.py)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm.talklang import language, wish  # noqa: E402
from server import app  # noqa: E402

HI = ["Mujhe nahi car leni hai.", "Family ke liye chahiye."]


class Talk(unittest.TestCase):
    def test_the_caption_that_caused_it(self):
        """Spoken "Service cost kitni hogi?", as whisper-1 really wrote it."""
        self.assertEqual(language(["Meri car ka engine noise kar raha hai.", "Service cost, get MiHoBi."]), "hinglish")

    def test_words_that_never_change_it(self):
        for t in ("Hyryder", "Okay", "Dwarka", "2 Lakh 5 Years", "automatic please", "Hyryder features please", "test drive", "What about Glanza", "thank you so much", "9876543210"):
            self.assertEqual(language(HI + [t]), "hinglish", t)
            self.assertEqual(language(HI + [t, "Petrol", "Okay"]), "hinglish", t)

    def test_english_stays(self):
        c = ["I want to book a service appointment.", "What are the available timings?", "Okay, Dwarka.", "2 Lakh 5 Years", "Hyryder", "haan", "Is pickup available?"]
        for i in range(1, len(c) + 1):
            self.assertEqual(language(c[:i]), "english", c[i - 1])

    def test_one_english_sentence_is_not_a_change_two_are(self):
        self.assertEqual(language(HI + ["What is the price of it?"]), "hinglish")
        self.assertEqual(language(HI + ["What is the price of it?", "And how much is the EMI?"]), "english")
        self.assertEqual(language(HI + ["What is the price of it?", "Iska mileage kitna hai?", "How much is the EMI?"]), "hinglish")

    def test_english_to_hindi(self):
        self.assertEqual(language(["What is the price of the Glanza?", "Iska mileage kitna hai?"]), "hinglish")

    def test_asked_for(self):
        for t, w in (("Please explain this in English.", "english"), ("english mein boliye", "english"), ("Can you speak English?", "english"), ("Hindi mein boliye", "hindi"),
                     ("please talk in hindi", "hindi"), ("English mein mat boliye", "hindi"), ("mujhe english nahi aati", "hindi"), ("हिंदी में बताइए", "hindi"), ("hinglish me bolo", "hinglish"),
                     ("What is the price?", None), ("indian car", None), ("Mujhe Hyryder dikhaiye", None)):
            self.assertEqual(wish(t), w, t)
        self.assertEqual(language(HI + ["Please explain this in English."]), "english")
        self.assertEqual(language(HI + ["Please explain this in English.", "theek hai", "Hyryder", "Iska mileage kitna hai?"]), "english")   # they asked for it: held
        self.assertEqual(language(["What is the price?", "Hindi mein boliye", "okay", "What is this?"]), "hindi")

    def test_the_model_wording_says_nothing(self):
        said = [{"role": "user", "text": t} for t in HI] + [{"role": "assistant", "text": "Aapka budget lagbhag kitna hai?"}]
        self.assertFalse(app.rt_english("What is the price of the Hyryder in Delhi?", said, ""))
        self.assertFalse(app.rt_english("How much time does the service take?", said, "Service cost, get MiHoBi."))
        self.assertTrue(app.rt_english("Hyryder EMI", [{"role": "user", "text": "I want to book a service appointment."}], "Okay"))

    def test_long_talk(self):
        self.assertEqual(language(HI + ["Hyryder", "Okay", "EMI", "What about Glanza"] * 40), "hinglish")


if __name__ == "__main__":
    unittest.main()
