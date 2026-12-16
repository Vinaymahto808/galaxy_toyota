"""2026-12-09 QA pass (calls eval over all 414 rows + live testers): regressions for each fix.

    python -m pytest human_bot/tests/test_qa_20261209.py -q
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

from llm import toyota as T  # noqa: E402

GREET = ("Namaste! Main Neha, Galaxy Toyota ki AI assistant baat kar rahi hoon. Main car lene, test drive aur servicing "
         "mein aapki madad kar sakti hoon. Bataiye, main aapki kya madad karoon?")


class S:
    def __init__(self):
        self.transcript = [{"role": "assistant", "text": GREET}]
        self.id = "qa"


def talk(*lines):
    s, out = S(), []
    for u in lines:
        r = T.turn(s, u, False, {})
        out.append(r)
        s.transcript += [{"role": "user", "text": u}, {"role": "assistant", "text": r.line if r else "MODEL"}]
    return s, out


class Routing(unittest.TestCase):
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def kind(self, text):
        r = T.turn(S(), text, False, {})
        return r.kind if r else None

    def test_roman_word_between_hindi_words_is_not_dropped(self):
        # "कितना waiting है" was read as "kitna hai" (a price question)
        self.assertIn("kitna _ hai", T.norm("कितना waiting है?"))
        self.assertEqual(self.kind("कितना waiting है?"), "waiting")
        self.assertEqual(self.kind("कितना waiting period है?"), "waiting")
        self.assertEqual(self.kind("Fortuner कितने की है"), "price")

    def test_time_question_is_not_the_price_list(self):
        self.assertEqual(self.kind("कितना time लगेगा?"), "service_time")

    def test_booking_amount(self):
        for q in ("booking amount कितना है?", "booking kitne mein hoti hai"):
            r = T.turn(S(), q, False, {})
            self.assertEqual(r.kind, "booking_amount", q)
            self.assertNotRegex(r.line, r"\d")          # no invented amount

    def test_hybrid_and_cng_mileage_without_a_model(self):
        r = T.turn(S(), "hybrid ka average kitna hai", False, {})
        self.assertEqual(r.kind, "mileage_fuel")
        self.assertIn("27.97", r.line)                   # Hyryder hybrid, models.json
        self.assertNotIn("22.16", r.line)                # Hycross's figure is labelled petrol: not said as hybrid
        r = T.turn(S(), "cng ka average", False, {})
        self.assertIn("km per kg", r.line)

    def test_seven_seaters_from_data(self):
        r = T.turn(S(), "7 seater kaun kaun si hai", False, {})
        self.assertEqual(r.kind, "seater")
        want = [T.short_name(m["model_key"]) for m in T.data().models if int(m.get("seating_capacity") or 0) == 7]
        for n in want:
            self.assertIn(n, r.line)
        self.assertEqual(self.kind("family ke liye 7 seater kaunsi hai"), "reco")

    def test_battery_cost_csd_price_hike(self):
        self.assertEqual(self.kind("क्या cost है नई battery की?"), "battery_cost")
        self.assertEqual(self.kind("strong hybrid canteen में कितना है?"), "csd")
        self.assertEqual(self.kind("यह नहीं price बढ़े हैं क्या?"), "price_hike")

    def test_pata_alone_is_not_an_address(self):
        self.assertNotEqual(self.kind("देख मतलब महंगा पता रहेगा महंगा लग रहा है?"), "location")
        self.assertEqual(self.kind("मोती नगर शोरूम का पता बताइए"), "location")

    def test_registration_status_is_not_a_mobile_number(self):
        self.assertEqual(self.kind("registration गाड़ी का registration number आ गई?"), "registration_status")

    def test_refund_same_problem_no_call_go_to_complaint_callback(self):
        for q in ("तो मेरा amount वह refund नहीं आया", "service ke baad bhi wahi problem hai", "नहीं मेरी कोई call नहीं आई"):
            r = T.turn(S(), q, False, {})
            self.assertEqual(r.kind, "complaint", q)
        s, out = talk("refund nahi aaya abhi tak", "9876543210")
        self.assertTrue(out[1].kind.startswith("callback"))

    def test_missed_call(self):
        r = T.turn(S(), "मेरे गाड़ी का यह service के लिए call आया था दो दिन पहले", False, {})
        self.assertEqual(r.kind, "missed_call")
        self.assertTrue(r.line.endswith("Service book kar doon?"))

    def test_insurer_names_are_not_expanded(self):
        r = T.turn(S(), "liberty का नहीं है?", False, {})
        self.assertEqual(r.kind, "insurance")
        r2 = T.insurance_answer("kaunsi insurance company se renewal hota hai", False)
        for x in (r, r2):
            self.assertNotRegex(x.line, r"ICICI|HDFC|Digit")
        self.assertNotEqual(self.kind("HDFC bank se loan milega?"), "insurance")

    def test_bare_innova_is_not_assumed_hycross(self):
        r = T.turn(S(), "मेरे पास toyota है, toyota innova", False, {})
        self.assertIn("Crysta", r.line)
        self.assertIn("Hycross", r.line)
        r = T.turn(S(), "mere paas innova crysta hai", False, {})
        self.assertNotIn("Hycross", r.line)

    def test_outside_delhi(self):
        for q in ("हरियाणा में कहां पर?", "up में कहां?"):
            r = T.turn(S(), q, False, {})
            self.assertEqual(r.kind, "outside_delhi", q)
            self.assertIn("Delhi", r.line)


class Flows(unittest.TestCase):
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_negated_test_drive_does_not_start_a_booking(self):
        _, out = talk("नहीं test drive की ज़रूरत नहीं है गाड़ी ली हुई थी मैंने पहले")
        self.assertEqual(out[0].kind, "td_declined")
        _, out = talk("test drive nahi chahiye, service book karni hai")
        self.assertEqual(out[0].kind, "service_start")
        _, out = talk("Fortuner ka test drive chahiye")
        self.assertEqual(out[0].kind, "test_drive_start")

    def test_yes_after_the_greeting_is_not_a_test_drive(self):
        s, out = talk("हां भेज दो")
        self.assertFalse(out[0] and out[0].kind.startswith("test_drive"))
        _, out = talk("Fortuner", "haan")                 # "... Test drive book karun?" -> haan books it
        self.assertEqual(out[1].kind, "test_drive_start")

    def test_body_shop_service_intro(self):
        _, out = talk("bumper mein dent hai theek karwana hai")
        self.assertEqual(out[0].kind, "service_start")
        self.assertIn("body shop", out[0].line)
        self.assertIn("estimate", out[0].line)

    def test_service_centre_is_kept_and_read_back(self):
        s, out = talk("Okhla mein periodic service book karni hai", "Innova Crysta", "kal subah 10 baje", "9876543210", "Ramesh")
        self.assertIn("Okhla", out[0].line)
        self.assertNotIn("Ji zaroor", out[0].line)
        self.assertEqual(out[1].kind, "service_when")     # the centre was given: not asked again
        self.assertEqual(out[4].kind, "service_confirm")
        self.assertIn("Okhla", out[4].line)              # the read-back

    def test_service_details_in_any_order_one_turn(self):
        _, out = talk("Fortuner DL1CAB9999 ki periodic service kal 11 baje Azadpur mein karwani hai, pickup chahiye")
        self.assertEqual(out[0].kind, "service_start")
        for w in ("Fortuner", "Azadpur"):
            self.assertIn(w, out[0].line)
        self.assertIn("number", out[0].line)             # only the missing phone is asked

    def test_yes_to_service_offer_carries_previous_turn(self):
        _, out = talk("Fortuner DL1CAB9999 ki service kal Azadpur", "haan")
        self.assertEqual(out[1].kind, "service_start")
        for w in ("Fortuner", "Azadpur", "kal"):
            self.assertIn(w, out[1].line)

    def test_test_drive_uses_the_car_in_context(self):
        _, out = talk("Hyryder ka price", "test drive book karni hai")
        self.assertEqual(out[1].kind, "test_drive_start")
        self.assertIn("Hyryder", out[1].line)
        self.assertNotIn("Ji zaroor", out[1].line)

    def test_test_drive_keeps_the_asked_showroom(self):
        _, out = talk("Dwarka mein test drive milegi?")
        self.assertEqual(out[0].kind, "test_drive_start")
        self.assertIn("Dwarka", out[0].line)

    def test_yes_to_a_call_offer_starts_the_callback(self):
        for first in ("offers kya hain", "Fortuner ki EMI 5 saal", "kitna waiting hai", "strong hybrid canteen mein kitna hai"):
            s, out = talk(first, "haan", "9876543210", "Ramesh", "haan")
            self.assertEqual(out[1].kind, "callback_phone", first)
            self.assertEqual(out[4].kind, "callback_filed", first)
            self.assertEqual(out[4].filed["phone"], "9876543210")


class CarContext(unittest.TestCase):
    """sales QA 2026-12-09 #1 / #2: the car in context and variant words decide the price."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def last(self, *lines):
        return talk(*lines)[1][-1]

    def test_follow_up_uses_the_car_in_context(self):
        cases = [(("Hycross dikhao", "top model ka price"), "32.95"), (("Innova Crysta", "VX ka price"), "24.37"),
                 (("Land Cruiser", "iski price"), "2.41 crore"), (("Camry ke baare mein batao", "on road price kitna hai"), "47.48"),
                 (("Fortuner", "offer kya hai"), "Fortuner"), (("Hyryder", "sunroof hai kya"), "Hyryder")]
        for lines, want in cases:
            r = self.last(*lines)
            self.assertIn(want, r.line, lines)
            self.assertNotEqual(r.kind, "price_list", lines)

    def test_bare_top_or_base_is_the_variant_price(self):
        self.assertIn("20.19", self.last("Hyryder", "hybrid top model").line)
        self.assertIn("18.7", self.last("Hycross", "base model").line)

    def test_used_car_purchase_goes_to_utrust(self):
        r = self.last("used Fortuner chahiye certified")
        self.assertEqual(r.kind, "utrust_buy")
        self.assertIn("92055 82202", r.line)
        self.assertNotIn("lakh", r.line)
        self.assertEqual(self.last("meri purani Innova exchange karni hai").kind, "exchange")

    def test_no_zaroor_openers(self):
        for q in ("Hyryder ka brochure bhej do", "best gaadi batao"):
            r = self.last(q)
            self.assertFalse(re.match(r"(Ji\s+)?zaroor", r.line, re.I), q)

    def test_price_list_ask_still_opens_the_list(self):
        self.assertEqual(self.last("Glanza", "price list dikhao").kind, "price_list")

    def test_variant_words(self):
        cases = {"Legender 4x4 ka price": ("45.08", "48.29"), "Hilux 4x4 automatic kitne ka hai": ("35.3", "36 lakh"),
                 "Hyryder hybrid top price": ("20.19",), "Hycross hybrid ka base price": ("26.76",),
                 "Hycross GX(O) price": ("20.84",), "Vellfire VIP lounge price": ("1.29 crore",),
                 "Hyryder G automatic ka price": ("15.74",), "Glanza CNG G ka price": ("9.14",)}
        for q, wants in cases.items():
            r = self.last(q)
            for w in wants:
                self.assertIn(w, r.line, q)

    def test_variant_that_does_not_exist(self):
        r = self.last("Rumion CNG automatic price")
        self.assertIn("listed nahi", r.line)
        r = self.last("Crysta automatic price")
        self.assertIn("listed nahi", r.line)

    def test_service_context_does_not_pull_the_car_price(self):
        s, out = talk("meri Glanza ki service karwani hai", "battery ka price kitna hai")
        self.assertNotIn("6.46", out[1].line if out[1] else "")


class FixerBItems(unittest.TestCase):
    """fixer B's hand-over + the avatar run (2026-12-09)."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_routing(self):
        self.assertEqual(talk("सर्विस सेंटर कितने बजे तक खुलता है?")[1][0].kind, "timing")
        r = talk("मोती नगर शोरूम का पता और टाइमिंग")[1][0]
        self.assertIn("110015", r.line)
        self.assertIn("9:30", r.line)
        self.assertIsNone(talk("appointment reschedule karna hai")[1][0])
        self.assertEqual(talk("मुझे sales executive से बात करना")[1][0].kind, "sales_contact")
        self.assertEqual(talk("agency ka number")[1][0].kind, "connect_which")

    def test_unverified_wording_is_gone(self):
        for q in ("service ka price kitna hai", "gaadi band ho gayi towing chahiye", "Okhla showroom se connect karao"):
            r = talk(q)[1][0]
            line = r.line if r else ""
            for bad in ("15 se 25", "generally cover", "jaldi shuru hogi", "saaton din"):
                self.assertNotIn(bad, line, q)

    def test_thanks_inside_a_flow_closes_politely(self):
        _, out = talk("service book karni hai", "Thank you Neha, bahut help mili!")
        self.assertEqual(out[1].kind, "thanks_close")
        self.assertIn("swagat", out[1].line)
        self.assertNotIn("Periodic service", out[1].line)


class ConversationContext(unittest.TestCase):
    """service QA 2026-12-09 #4-#6, #8, #13: the same short follow-up means different things in each context."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_bare_area_after_service_is_the_service_centre(self):
        _, out = talk("service centres kahan hain", "Okhla")
        self.assertIn("service centre", out[1].line)
        self.assertNotIn("test drive", out[1].line)

    def test_part_price_is_a_service_estimate(self):
        _, out = talk("meri gaadi ki service kitne ki hogi", "Glanza ki battery kitne ki hai")
        self.assertEqual(out[1].kind, "battery_cost")
        self.assertNotIn("6.46", out[1].line)

    def test_old_models_are_serviced(self):
        _, out = talk("service ka kitna time lagta hai", "Corolla Altis ki bhi hoti hai?")
        self.assertEqual(out[1].kind, "service_old_model")
        self.assertNotIn("test drive", out[1].line.lower())

    def test_follow_up_after_a_centre_card(self):
        _, out = talk("Okhla service centre kahan hai", "kitne baje tak khula hai")
        self.assertEqual(out[1].kind, "timing")
        self.assertIn("Okhla", out[1].line)
        _, out = talk("Okhla service centre kahan hai", "location whatsapp kar do")
        self.assertIn("Okhla", out[1].line)
        self.assertTrue(out[1].actions)

    def test_own_car_in_a_service_or_insurance_talk(self):
        _, out = talk("मायापुरी वाले service center में गाड़ी देनी है", "Fortuner hai")
        self.assertEqual(out[1].kind, "service_start")
        self.assertIn("Moti Nagar", out[1].line)
        self.assertNotIn("test drive", out[1].line.lower())
        _, out = talk("insurance renew karwana hai", "Hyryder hai DL8CAB1234")
        self.assertTrue(out[1].kind.startswith("insurance"))
        self.assertNotIn("lakh", out[1].line)

    def test_service_cost_is_not_the_car_price(self):
        for lines in (("Hyryder hybrid ki service kitne ki hoti hai?",),
                      ("AC thanda nahi kar raha Innova ka", "kitna kharcha aayega gas bharne ka")):
            r = talk(*lines)[1][-1]
            self.assertNotIn("ex-showroom", r.line, lines)

    def test_bare_price_after_a_service_or_warranty_answer(self):
        for lines, kind in ((("Smiles package kya hota hai?", "price kya hai iska?"), "service_price"),
                            (("extended warranty ke baare mein information chahiye", "kitne ki padegi"), "warranty_price"),
                            (("bumper pe dent hai, denting painting karwani hai", "kitna lagega"), "service_price")):
            r = talk(*lines)[1][-1]
            self.assertEqual(r.kind, kind, lines)
            self.assertNotIn("6.46", r.line, lines)
        self.assertEqual(talk("Fortuner", "price kya hai")[1][-1].kind, "price")   # a sales talk still gets the car price

    def test_devanagari_call_reads_the_roman_original(self):
        s = S()
        s.transcript += [{"role": "user", "text": "गाड़ी का insurance renew करना था"},
                         {"role": "assistant", "text": "इंश्योरेंस रिन्यूअल... रजिस्ट्रेशन नंबर क्या है?",
                          "roman": "Insurance renewal Galaxy Toyota par ho jaata hai. Aapki gaadi ka registration number kya hai?"}]
        self.assertIn("registration number", T._last_bot(s))

    def test_body_work_days_is_a_duration(self):
        self.assertEqual(talk("body work mein kitne din")[1][0].kind, "service_time")

    def test_body_shop_number(self):
        r = talk("हां जी, हां जी मैं बोल रहा कि body shop का number देंगे आप?")[1][0]
        self.assertIn("Moti Nagar", r.line)
        self.assertEqual(talk("service centre ka number do")[1][0].line.count("Chattarpur"), 0)


class InsuranceTopics(unittest.TestCase):
    """service+insurance QA 2026-12-09 #7 / #12: each topic its own answer, KB facts only."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_topics(self):
        cases = {"NCB kya hota hai": "insurance_ncb", "NCB transfer ho jayega nayi gaadi mein": "insurance_ncb_transfer",
                 "gaadi chori ho gayi insurance claim kaise hoga": "insurance_theft", "surveyor nahi aaya abhi tak": "insurance_claim_status",
                 "engine mein paani chala gaya claim hoga": "insurance_water", "chhota dent hai claim karun ya nahi": "insurance_small_claim",
                 "renewal premium badh gaya kyun": "insurance_hike", "claim pass nahi ho raha": "insurance_claim_status",
                 "zero dep kya hota hai": "insurance_zero_dep"}
        for q, kind in cases.items():
            r = talk(q)[1][0]
            self.assertEqual(r.kind, kind, q)
            for bad in ("ICICI", "HDFC", "Digit", "%", "approve ho jaayega", "pakka"):
                self.assertNotIn(bad, r.line, q)

    def test_renewal_documents_are_not_loan_documents(self):
        r = talk("renewal ke liye documents kya chahiye")[1][0]
        self.assertNotIn("salary", r.line.lower())
        self.assertIn("RC", r.line)

    def test_bare_document_question_is_not_the_loan_list(self):
        for q in ("अच्छा, लेकिन आधार card दिल्ली का होना चाहिए", "भाई अभी तो मेरे पास document नहीं है भाई"):
            r = talk(q)[1][0]
            self.assertNotIn("salary", (r.line if r else "").lower(), q)
        self.assertIn("salary", talk("car loan ke documents kya chahiye")[1][0].line)

    def test_new_policy_line_does_not_bundle_on_road(self):
        r = T.insurance_answer("nayi policy chahiye", False)
        self.assertNotIn("on-road", r.line)


class OffersAndEmi(unittest.TestCase):
    """sales QA 2026-12-09 #7 / #8."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_offers(self):
        r = talk("offers kya hain")[1][0]
        self.assertIn("Hyryder", r.line)                     # no longer cut off after four
        self.assertNotIn("free fuel", r.line)                # the stale "This August" row is hidden
        _, out = talk("offers kya hain", "Taisor")
        self.assertIn("1 lakh tak", out[1].line)              # site offers re-read 2026-12-15 (was 45,000)
        self.assertIn("year-end benefits", talk("Glanza pe offer hai?")[1][0].line)
        self.assertIn("koi alag offer listed nahi", talk("Camry pe offer hai?")[1][0].line)

    def test_down_payment_amount_is_not_the_loan(self):
        r = talk("Hycross VX hybrid ki EMI 5 lakh down payment")[1][0]
        self.assertIn("21.76 lakh", r.line)
        self.assertIn("44,100", r.line)

    def test_emi_follow_ups_keep_the_car_and_variant(self):
        _, out = talk("Hycross VX hybrid", "EMI kitni banegi", "7 saal ki", "5 lakh down payment ho toh")
        self.assertIn("VX Hybrid", out[1].line)
        self.assertIn("7 saal", out[2].line)
        self.assertIn("21.76 lakh", out[3].line)
        self.assertIn("7 saal", out[3].line)

    def test_zero_down_and_long_tenure(self):
        self.assertIn("kam se kam 10%", talk("Fortuner ki EMI zero down payment")[1][0].line)
        self.assertIn("7 saal tak", talk("Glanza EMI 10 saal")[1][0].line)


class S2SHandOver(unittest.TestCase):
    """the S2S agent's items (2026-12-09)."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_hybrid_mileage_is_not_a_price_or_the_petrol_figure(self):
        r = talk("Innova Hycross Hybrid ka mileage kitna hai?")[1][0]
        self.assertNotEqual(r.kind, "price")
        self.assertNotIn("22.16", r.line)
        self.assertNotIn("lakh", r.line)
        self.assertIn("27.97", talk("Hyryder hybrid mileage")[1][0].line)

    def test_on_road_leads_with_the_number(self):
        r = talk("Fortuner on road price")[1][0]
        self.assertTrue(r.line.startswith("Fortuner ki ex-showroom Delhi price 34.76"), r.line)
        self.assertLessEqual(len(r.line.split()), 45)

    def test_rt_say_is_short(self):
        import app
        line = ("Hamara Okhla service centre F-84, Okhla Industrial Estate par hai; timing subah 8:30 se shaam 7:30. "
                "Website par wahan Service listed hai. Kya main booking request daal doon?")
        say = app.rt_say(line)
        self.assertNotIn("?", say)
        self.assertLessEqual(len([x for x in say.split(". ") if x]), 2)


class CallbackOfferFromTheModel(unittest.TestCase):
    """rc62: the model asked "call back note karun?"; the number / "haan" that followed must start the callback."""
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def test_number_and_yes(self):
        for reply, kind in (("9876543210", "callback_name"), ("haan", "callback_phone")):
            s = S()
            s.transcript += [{"role": "user", "text": "Fortuner ki waiting kitni hai"},
                             {"role": "assistant", "text": "Waiting sales team batayegi. Kya main aapke liye call back note karun?"}]
            r = T.turn(s, reply, False, {})
            self.assertEqual(r.kind, kind, reply)


class NoFalseNoted(unittest.TestCase):
    def test_claims_without_a_number_become_the_number_ask(self):
        import app
        out = "".join(app.no_false_noted(iter(["Aapka number note kar liya hai, ji. ", "Kya main test drive schedule kar doon?"]), False))
        self.assertNotIn("note kar liya", out)
        self.assertIn("10 digit mobile number", out)
        out = "".join(app.no_false_noted(iter(["मैं note कर रही हूँ, team आपको jald कॉल करेगी. मैं team को बता देती हूँ."]), False))
        self.assertEqual(out.count("10 digit"), 1)
        clean = "Fortuner 7-seater SUV hai. Test drive book karun?"
        self.assertEqual("".join(app.no_false_noted(iter([clean]), False)).strip(), clean)

    def test_claim_after_a_streamed_start_is_cut_cleanly(self):
        import app
        out = "".join(app.no_false_noted(iter(["सर्विस का स्टेटस मैं यहाँ नहीं देख सकती. आपका mobile", " नंबर दे दीजिए, मैं नोट कर लेती हूँ."]), False))
        self.assertNotIn("mobileAbhi", out)
        self.assertNotIn("नोट कर", out)
        self.assertTrue(out.rstrip().endswith("."))

    def test_known_number(self):
        import app

        class Sess:
            tg = {"phone": "9876543210"}
            bk = {}
        self.assertTrue(app.session_has_phone(Sess()))
        Sess.tg = {}
        self.assertFalse(app.session_has_phone(Sess(), "haan theek hai"))
        self.assertTrue(app.session_has_phone(Sess(), "mera number 98765 43210 hai"))


if __name__ == "__main__":
    unittest.main()
