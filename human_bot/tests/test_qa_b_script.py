"""2026-12-09 QA (fixer B): Devanagari replies with Roman / English leftovers.

"Timing 09:30 am तो 07:30 pm" ("to" turned into तो = "so"), "New दिल्ली", "saaton दिन", "khulte हैं", "bechti",
"rakhti", "laiye", "surakshit", "yaad", "bata saken", "Kripya", "Plot – आई आई", "Shalimar District सेंटर",
and a capitalised address read letter by letter ("GALI" -> "जी ए एल आई").
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from llm import hindi_script as hs  # noqa: E402

LATIN = re.compile(r"[A-Za-z]")


class Times(unittest.TestCase):
    def test_time_range_is_said_the_hindi_way(self):
        self.assertIn("सुबह 9:30 से शाम 7:30 तक", hs.to_devanagari("Timing 09:30 am to 07:30 pm"))
        self.assertIn("सुबह 9:30 से शाम 7:30 तक", hs.to_devanagari("Timing 09:30 AM – 07:30 PM"))
        self.assertIn("सुबह 8:30 से शाम 7:30 तक", hs.to_devanagari("8:30 am se 7:30 pm tak khulte hain"))
        self.assertNotIn("तक तक", hs.to_devanagari("8:30 am se 7:30 pm tak khulte hain"))
        self.assertIn("सुबह 9 से शाम 7 तक", hs.to_devanagari("9 to 7 pm"))
        self.assertIn("दोपहर 12", hs.to_devanagari("12 pm"))
        self.assertIn("रात 8", hs.to_devanagari("8 pm"))

    def test_to_never_becomes_to_meaning_so_between_numbers(self):
        out = hs.to_devanagari("2 to 3 din lagte hain, packages se up to 25% bachat")
        self.assertIn("2 से 3", out)
        self.assertIn("25% तक", out)
        self.assertNotIn("तो", out)

    def test_sentence_full_stop_kept(self):
        self.assertTrue(hs.to_devanagari("Timing 9:30 am to 7:30 pm.").endswith("तक."))


class Words(unittest.TestCase):
    def test_romanized_hindi_words(self):
        for roman, deva in (("saaton din", "सातों दिन"), ("khulte hain", "खुलते हैं"), ("bechti hoon", "बेचती हूँ"),
                            ("nahi rakhti", "नहीं रखती"), ("laiye", "लाइए"), ("surakshit", "सुरक्षित"),
                            ("yaad", "याद"), ("bata saken", "बता सकें"), ("Kripya", "कृपया"), ("seedhi", "सीधी"),
                            ("suvidha", "सुविधा"), ("request daal doon", "रिक्वेस्ट डाल दूँ"),
                            ("kaunse model ki test drive leni hai", "कौनसे मॉडल की टेस्ट ड्राइव लेनी है"),
                            ("price bataun", "प्राइस बताऊँ")):
            self.assertEqual(hs.to_devanagari(roman), deva, roman)

    def test_place_names(self):
        self.assertEqual(hs.to_devanagari("New Delhi"), "नई दिल्ली")
        self.assertEqual(hs.to_devanagari("Shalimar District Centre"), "शालीमार डिस्ट्रिक्ट सेंटर")
        out = hs.to_devanagari("Galaxy Toyota ke service centres Moti Nagar, Azadpur, Okhla aur Narela mein hain")
        self.assertFalse(LATIN.search(out), out)

    def test_hindi_word_main_is_not_the_english_main(self):
        self.assertTrue(hs.to_devanagari("main bata deti hoon").startswith("मैं"))
        self.assertIn("मेन", hs.to_devanagari("K-35, MAIN RAJAPURI RD"))


class Addresses(unittest.TestCase):
    def test_capitalised_address_words_are_words(self):
        out = hs.to_devanagari("GALI NO-1, NEAR WATER TANK, NARELA")
        self.assertEqual(out, "गली नंबर 1, नियर वॉटर टैंक, नरेला")

    def test_real_acronyms_stay_spelt(self):
        out = hs.to_devanagari("TSG Complex, RTO aur EMI")
        self.assertIn("टी एस जी", out)
        self.assertIn("आर टी ओ", out)
        self.assertIn("ई एम आई", out)

    def test_roman_numerals_and_plot_numbers(self):
        self.assertEqual(hs.to_devanagari("A – Block, Plot – II"), "ए – ब्लॉक, प्लॉट 2")
        self.assertIn("फ़ेज़ 1", hs.to_devanagari("Okhla Phase I"))
        self.assertIn("प्लॉट नंबर 23", hs.to_devanagari("Plot No. 23, Sector 20"))


class MixedTwin(unittest.TestCase):
    def setUp(self):
        import app  # noqa: PLC0415
        self.app = app

    def test_fixed_location_reply_fully_devanagari(self):
        roman = ("Hamara Moti Nagar showroom 69/1A, TSG Complex 69, Najafgarh Rd, Moti Nagar Crossing, New Delhi 110015 "
                 "par hai. Timing 09:30 am to 07:30 pm.")
        out = self.app.to_devanagari_twin(roman)
        self.assertFalse(LATIN.search(out), out)
        self.assertIn("नई दिल्ली", out)
        self.assertIn("सुबह 9:30 से शाम 7:30 तक", out)
        self.assertEqual(self.app.DEVA_TWIN.get(out.strip()), roman)     # the voice still reads the cached Roman clip

    def test_mixed_reply_leftovers(self):
        out = self.app.to_devanagari_mixed("हमारे showrooms subah 9:30 se shaam 7:30 tak khule रहते हैं, saaton दिन.")
        self.assertFalse(LATIN.search(out), out)
        out = self.app.to_devanagari_mixed("शोरूम सुबह 9:30 am to 7:30 pm खुला है")
        self.assertNotIn("सुबह सुबह", out)

    def test_common_fixed_lines_have_no_latin_left(self):
        for line in ("Ji zaroor, test drive book kar deti hoon. Kaunse model ki test drive leni hai?",
                     "Main nayi Toyota gaadiyan bechti hoon, isliye mileage ka data nahi rakhti.",
                     "Hamare service centres Moti Nagar, Azadpur aur Okhla mein subah 8:30 se shaam 7:30 tak khulte hain.",
                     "Gaadi Moti Nagar bodyshop par laiye, aur surakshit jagah par rokiye."):
            out = self.app.to_devanagari_twin(line)
            self.assertFalse(LATIN.search(out), out)


if __name__ == "__main__":
    unittest.main()
