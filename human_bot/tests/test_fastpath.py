import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm.fastpath import BloomFilter, FastPath, Row, normalise  # noqa: E402

ROWS = [
    Row("u1", ["Kya pickup aur drop free hai?", "Is pickup and drop free?"], "Haan ji, pickup-drop complimentary hai.",
        "Yes, pickup and drop is complimentary."),
    Row("u2", ["Warranty kitni milti hai?", "How much warranty do you give?"], "Parts par 6-12 mahine, labour par 3 mahine.",
        "Parts 6-12 months, labour 3 months."),
    Row("u3", ["Workshop kitne baje khulta hai? Sunday ko khula hai?", "What are your workshop timings?"],
        "Hum 7 din khule hain, subah 9 se shaam 6 baje tak.", "We are open 7 days, 9 am to 6 pm."),
    Row("u4", ["Insurance claim cashless hota hai?", "Do you do cashless insurance claims?"], "Haan, cashless claim hota hai.", ""),
    Row("u5", ["Agent ne kya bataya?"], "Agent ne call mein nahi bataya.", ""),        # a note, not an answer
]


class BloomTests(unittest.TestCase):
    def test_no_false_negatives_and_about_the_false_positive_rate(self):
        b = BloomFilter(2000, fp=0.01)
        words = [f"word{i}" for i in range(2000)]
        for w in words:
            b.add(w)
        self.assertTrue(all(w in b for w in words))
        fps = sum(f"other{i}" in b for i in range(20000)) / 20000
        self.assertLess(fps, 0.03)


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.fp = FastPath(ROWS)

    def test_notes_are_not_answers(self):
        self.assertEqual(len(self.fp.rows), 4)

    def test_paraphrases_and_typos_find_the_answer(self):
        for q, url in (("pikup drop free hai kya?", "u1"), ("is the pick up free", "u1"),
                       ("warrenty kitne mahine ki hai", "u2"), ("sunday ko workshop khula hai?", "u3"),
                       ("cashless claim hota hai kya", "u4")):
            m = self.fp.match(q)
            self.assertIsNotNone(m, q)
            self.assertEqual(m.row.url, url, q)

    def test_language_of_the_answer(self):
        m = self.fp.match("Is pickup and drop free?")
        self.assertEqual(m.text("english"), "Yes, pickup and drop is complimentary.")
        self.assertTrue(m.text("hinglish").startswith("Haan ji"))

    def test_turns_that_must_go_to_the_model(self):
        for t in ("Rahul", "9876500000", "haan ji", "mera naam Rahul hai", "What is the capital of France?",
                  "kal subah 10 baje", ""):
            self.assertIsNone(self.fp.match(t), t)

    def test_hindi_script_is_understood_for_the_offline_fallback(self):
        # 2026-11-25: the server still sends Hindi-script turns to the model (Devanagari answer); the match is only
        # the offline brain's reply when every provider fails, instead of "samajh nahi paayi"
        m = self.fp.match("क्या पिकअप फ्री है?")
        self.assertIsNotNone(m)
        self.assertTrue(m.text("hinglish").startswith("Haan ji"))
        self.assertIsNone(self.fp.match("मेरी गाड़ी का ब्रेक पैडल नीचे तक जा रहा है"))   # unknown words: no guess

    def test_fast(self):
        t0 = time.perf_counter()
        for _ in range(1000):
            self.fp.match("pickup drop free hai kya")
        self.assertLess((time.perf_counter() - t0) / 1000 * 1000, 5.0)   # ms per lookup, far under 5 ms

    def test_mixed_script_from_speech_to_text(self):
        m = self.fp.match("अच्छा pickup drop free hai kya?")     # STT writes the Hindi words in Devanagari
        self.assertIsNotNone(m)
        self.assertEqual(m.row.url, "u1")

    def test_context_follow_ups_go_to_the_model(self):
        # 2026-11-28 QA: "kitne din lagenge" in a clutch call got the paint timeline, "explain in English what that
        # could mean" after an engine light got the cashless answer: no topic word -> no canned answer
        fp = FastPath(ROWS + [
            Row("t1", ["Denting painting mein kitne din lagte hain?", "kitne din lagenge"], "Ek panel mein 3 se 4 din.", ""),
            Row("t2", ["Gaadi kitne din mein mil jayegi?", "kitne din mein mil jayegi gaadi"], "Routine kaam 2 se 3 ghante.", ""),
            Row("t3", ["What does cashless mean?", "explain what that means"], "Cashless ka matlab...", "Cashless means...")])
        for t in ("kitne din lagenge", "kitne din mein mil jayegi gaadi", "Can you explain in English what that could mean?",
                  "kitna time lagega", "what does that mean", "explain", "gaadi kab tak milegi", "How long will the work take?"):
            self.assertIsNone(fp.match(t), t)
        self.assertEqual(fp.match("denting painting mein kitne din lagte hain").row.url, "t1")   # a topic word: matched
        self.assertEqual(fp.match("what does cashless mean").row.url, "t3")
        self.assertEqual(fp.match("What are your workshop timings?").row.url, "u3")               # timings is a topic

    def test_no_answer_claims_a_booking(self):
        fp = FastPath([
            Row("b1", ["Do you do wheel alignment?"], "Wheel alignment ke liye appointment book kiya jata hai.",
                "An appointment is booked for wheel alignment."),
            Row("b2", ["Weekend pe service ho sakti hai?"], "Haan, weekend ke liye appointment book kar sakte hain.",
                "Your appointment has been confirmed for Saturday."),
            Row("b3", ["Booking kaise karein?"], "Main booking kar doon? Bas gaadi ka model bata dijiye.",
                "Shall I book it? Just tell me the car model.")])
        self.assertEqual([r.url for r in fp.rows], ["b2", "b3"])     # the Hinglish claim drops the row
        self.assertEqual(fp.rows[0].answer_en, "")                    # the English claim drops only the English line
        self.assertTrue(fp.rows[1].answer_en)                         # an offer to book is not a claim

    def test_normalise(self):
        self.assertEqual(normalise("Gadi ka Pick up FREE hai?"), ["gaadi", "pickup", "free"])

    def test_typos_and_slang_normalise_to_the_topic_word(self):
        # 2026-11-28 paraphrase QA: misspelt topic words sent the turn to the 4-centres list
        self.assertEqual(normalise("srvice ka prise kitna hai bhaiya"), ["service", "kharcha", "kitna"])
        self.assertEqual(normalise("srvice me kitna tym lgta h"), ["service", "kitna", "time"])
        self.assertIn("warranty", normalise("waranty milegi kya"))
        self.assertIn("workshop", normalise("wrkshop kahan hai"))
        self.assertIn("insurance", normalise("insurnace claim"))           # fuzzy: one swapped letter
        self.assertEqual(normalise("paisa kaise dena hai bhai")[:1], ["payment"])   # how to pay, not the price
        self.assertIn("kharcha", normalise("paisa kitna lagega"))

    def test_intent_word_must_be_in_the_matched_question(self):
        fp = FastPath([
            Row("c1", ["Sabse nazdeek workshop kaunsa hai?", "Service ke liye kaunsa workshop nazdeek hai?"], "Hamare 4 centre hain.", ""),
            Row("p1", ["Service ka kharcha kitna hai?", "Kitna kharcha aayega?"], "Price car par depend karta hai.", ""),
            Row("pay", ["Payment kaise kar sakte hain?", "UPI se payment hota hai?"], "UPI, card, cash sab chalta hai.", ""),
            Row("w1", ["Kya kaam par warranty milti hai?"], "Warranty kaam aur part par depend karti hai.", "")])
        self.assertEqual(fp.match("srvice ka prise kitna hai bhaiya").row.url, "p1")
        m = fp.match("srvice me kitna tym lgta h")
        self.assertTrue(m is None or m.row.url not in ("c1",), m)          # never the centres list
        self.assertEqual(fp.match("paisa kaise dena hai bhai").row.url, "pay")
        self.assertEqual(fp.match("waranty milegi kya kaam pe").row.url, "w1")

    def test_off_topic_personal_emergency_and_fillers_never_match(self):
        fp = FastPath(ROWS + [
            Row("n1", ["Gaadi mere naam par nahi hai, claim hoga?"], "Owner ka Aadhaar aur PAN chahiye.", ""),
            Row("s1", ["Shocker kitne din mein badlega?", "suspension single din mein hoga?"], "Ek shocker usi din.", ""),
            Row("l1", ["Okhla workshop kahan hai? coffee shop ke paas?"], "Okhla Phase 2 mein.", ""),
            Row("i1", ["Accident hua hai, insurance claim karna hai", "accident ho gaya claim"], "Claim cashless hota hai.", ""),
            Row("pk", ["Pickup aur drop ka kharcha kitna hai?", "petrol ka kharcha pickup mein"], "Koi alag charge nahi.", ""),
            Row("ag", ["Kya aap aggregator hain? hmm"], "Hum aggregator nahi hain.", ""),
            Row("ce", ["Check engine light aa rahi hai, driving safe hai?"], "Scan karwa lijiye.", "")])
        for t in ("tumhara naam kya hai", "Tumhara naam kya hai?", "What's your name?", "ladki ho? single ho?",
                  "coffee pe chalogi", "politics ke baare mein kya sochti ho", "biryani ki recipe batao",
                  "best pizza recipe", "stock tips do", "share market tips do", "bitcoin price today",
                  "aaj petrol ka rate kya hai", "petrol price kitna hai pickup mein", "PUC certificate banwana hai",
                  "driving sikhni hai", "driving lessons dete ho", "GoMechanic se sasta hai kya", "challan bharna hai",
                  "homework mein help karo", "hmm hmm", "hmm", "umm ok", "accident hua hai, ek aadmi ghayal hai",
                  "accident ho gaya, someone is injured, claim karna hai", "gaadi mein aag lag gayi"):
            self.assertIsNone(fp.match(t), t)
        self.assertEqual(fp.match("Gaadi mere naam par nahi hai, claim hoga?").row.url, "n1")   # "naam" itself is fine
        self.assertEqual(fp.match("accident ho gaya claim karna hai").row.url, "i1")           # no injury: matched

    def test_guard_kinds(self):
        from llm.fastpath import guard
        self.assertEqual(guard("accident hua hai, ek aadmi ghayal hai"), "emergency")
        self.assertEqual(guard("tumhara naam kya hai"), "personal")
        self.assertEqual(guard("PUC karwana hai"), "off_topic")
        self.assertEqual(guard("hmm hmm"), "filler")
        for t in ("battery dead ho gayi hai", "ek single panel paint karwana hai", "part stock mein hai kya",
                  "petrol gaadi hai", "driving licence chahiye claim ke liye", "pickup free hai kya"):
            self.assertIsNone(guard(t), t)

    def test_meaning_matcher_shares_the_guard(self):
        from llm import intents
        self.assertEqual(intents.turn_guard("accident hua hai, ek aadmi ghayal hai"), "emergency")
        self.assertEqual(intents.turn_guard("GoMechanic se sasta hai kya"), "off_topic")
        self.assertEqual(intents.turn_guard("hmm hmm"), "filler")
        self.assertIsNone(intents.turn_guard("haan"))            # yes / no stay with the yes / no intents
        self.assertTrue(intents.WARNING_LAMP_RE.search("yellow light on dashboard"))
        self.assertFalse(intents.WARNING_LAMP_RE.search("headlight toot gayi hai"))

    def test_qa_round3_centre_coating_model_and_warranty(self):
        # 2026-11-28 QA round 3: "noida wala center kahan pe hai exactly" -> a suspension page, "ceramic coating vs wax"
        # -> the PPF-vs-ceramic answer, "Swift ki service karwani hai" -> the Swift item list, "Do you offer any
        # warranty on repairs?" -> nothing (the verb "offer" was taken for "koi offer hai")
        rows = [
            Row("all", ["Aapka workshop kahan hai?", "Where is your workshop?"], "Hamare 4 centre hain: Moti Nagar, Okhla, Noida, Gurugram.", ""),
            Row("noida", ["ACR ka Noida branch kaha hai?", "Where is the ACR Noida branch?"], "Noida centre H-142, Sector 63 mein hai.", ""),
            Row("okhla", ["Okhla mein centre hai?", "Okhla wala address"], "Okhla centre Pocket W, Okhla Phase 2 mein hai.", ""),
            Row("moti", ["Moti Nagar ka address kya hai?", "Moti Nagar wala workshop kahan hai"], "Moti Nagar centre Rama Road par hai.", ""),
            Row("ggn", ["Gurgaon branch ka location kahan hai?", "Where is the Gurgaon branch located?"], "Gurugram centre Sector 72A mein hai.", ""),
            Row("ppf", ["PPF aur ceramic coating mein kya fark hai?", "What is the difference between PPF and ceramic coating?"],
                "PPF film hai, ceramic coating ek layer hai.", ""),
            Row("wax", ["Ceramic coating aur wax mein kya fark hai?", "ceramic coating vs wax"], "Wax kuch hafte, ceramic zyada der.", ""),
            Row("swift", ["Swift ki service me kya kya hota hai?", "What does the Swift service include?"], "Engine oil, filters, brakes...", ""),
            Row("model", ["Creta ki service karwani hai", "I want to get my Swift serviced"], "Ji bilkul, periodic service karte hain.", ""),
            Row("warranty", ["Kya aapke yahan kaam ki warranty milti hai?", "Is there a warranty on repairs?"], "Team warranty confirm karegi.", ""),
            Row("offer", ["Koi offer chal raha hai?", "Do you have any offers?"], "Abhi koi offer listed nahi hai.", ""),
        ]
        fp = FastPath(rows)
        for q, url in (("aapka noida wala center kahan pe hai exactly", "noida"), ("noyda center kaha hai", "noida"),
                       ("okla wala center exactly kahan hai", "okhla"), ("motinagar wala workshop kidhar hai", "moti"),
                       ("gurugram wala centre kahan hai", "ggn"), ("gurgoan branch kaha hai", "ggn"),
                       ("wax ya ceramic coating, kya fark hai", "wax"), ("PPF vs ceramic coating kya fark hai", "ppf"),
                       ("Swift ki service karwani hai", "model"), ("Baleno ki service karwani hai", "model"),
                       ("Creta ki service me kya kya hota hai", "swift"),
                       ("Do you offer any warranty on repairs?", "warranty"), ("koi offer chal raha hai kya", "offer")):
            m = fp.match(q)
            self.assertIsNotNone(m, q)
            self.assertEqual(m.row.url, url, q)
        for q in ("meri gaadi Creta hai", "Creta hai", "Swift petrol hai"):   # tells the car, asks nothing
            self.assertIsNone(fp.match(q), q)

    def test_no_blocking_calls_in_a_match(self):
        # 2026-11-28: "repair ke baad warranty milti hai kya?" once took 26.5 s on the fast path; the match itself is
        # pure CPU (no I/O, no lock): far under 50 ms even for an unseen misspelt turn
        fp = FastPath(ROWS)
        t0 = time.perf_counter()
        for i in range(200):
            fp.match(f"repair ke baad warrnty milti hai kya srvce{i}")
        self.assertLess((time.perf_counter() - t0) / 200 * 1000, 50.0)


if __name__ == "__main__":
    unittest.main()


class SnapshotTests(unittest.TestCase):
    """A slow or cold kb at start-up must not leave the fast path empty (2026-11-30: '[fast] not loaded (TimeoutError)')."""

    def setUp(self):
        import tempfile
        from llm import fastpath
        self.fp = fastpath
        self.saved = fastpath._FAST
        self.dir = tempfile.mkdtemp()
        self.path = str(Path(self.dir) / "rows.json")

    def tearDown(self):
        import shutil
        self.fp._FAST = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def _data(self):
        return {"rows": [{"url": r.url, "questions": r.questions, "answer": r.answer, "answer_en": r.answer_en} for r in ROWS]}

    def test_snapshot_round_trip_installs_an_index_without_the_kb(self):
        self.fp._save_snapshot(self._data(), self.path)
        self.fp._FAST = None
        got = self.fp.load_snapshot(self.path)
        self.assertIs(got, self.fp.get())
        self.assertEqual(got.match("Is pickup and drop free?").row.url, "u1")

    def test_missing_snapshot_is_none(self):
        self.assertIsNone(self.fp.load_snapshot(str(Path(self.dir) / "nope.json")))

    def test_failed_kb_fetch_keeps_the_snapshot_index(self):
        self.fp._save_snapshot(self._data(), self.path)
        snap = self.fp.load_snapshot(self.path)
        self.assertIsNone(self.fp.load("http://127.0.0.1:9", "x", timeout=0.5, snapshot=self.path))   # nothing listens
        self.assertIs(self.fp.get(), snap)
