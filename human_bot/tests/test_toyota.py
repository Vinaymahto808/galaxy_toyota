"""Galaxy Toyota: data answers never invent numbers, booking flows file the right lead, pages open by topic.

    python -m pytest human_bot/tests/test_toyota.py -q

Unit tests on llm/toyota.py plus whole turns through server/app.py Handler._chat with the model, knowledge lookup,
fast path and voice stubbed (the model's line is a sentinel, so a test sees when a turn fell through to it)."""
import base64
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

from llm import toyota as T  # noqa: E402

LLM_SENTINEL = "MODEL-ANSWER."


class FakeSession:
    def __init__(self):
        self.transcript = []
        self.id = "test"


def converse(lines, en=False):
    s, out = FakeSession(), []
    for u in lines:
        s.transcript.append({"role": "user", "text": u})         # before the answer, as Handler._chat does
        r = T.turn(s, u, en, {})
        line = r.line if r else ""
        out.append((r, line))
        s.transcript.append({"role": "assistant", "text": line})
    return s, out


def numbers_in(text):
    return {n for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


class Data(unittest.TestCase):
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def allowed_prices(self):
        d = T.data()
        vals = set()
        for (k, _), p in d.prices.items():
            v = int(p["price"])
            vals |= numbers_in(T.money(v))
        return vals

    def test_model_price_is_the_price_list(self):
        r = T.turn(FakeSession(), "Fortuner ki price kya hai?", False, {})
        self.assertEqual(r.kind, "price")
        lo, hi = T.data().range_of("fortuner")
        self.assertIn(T.money(lo), r.line)
        self.assertIn(T.money(hi), r.line)
        self.assertIn("ex-showroom", r.line)
        self.assertEqual(r.path, "/vehicle/fortuner")

    def test_variant_price(self):
        r = T.turn(FakeSession(), "Glanza V AMT kitne ki hai", False, {})
        price = dict(T.data().model_prices("glanza"))["V AMT"]
        self.assertIn(T.money(price), r.line)

    def test_no_invented_numbers_in_price_answers(self):
        allowed = self.allowed_prices() | {"0", "1", "2", "3", "5", "6", "7", "8", "9", "13"}
        for q in ["Fortuner ki price", "innova ki price", "Hycross ZX(O) Hybrid kitne ka hai", "price list dikhao",
                  "What is the price of the Vellfire?", "Land cruiser kitne ki hai"]:
            r = T.turn(FakeSession(), q, "?" in q and q[0].isupper() and "What" in q, {})
            line = r.line.replace("Land Cruiser 300", "Land Cruiser")   # a model name, not a price
            for n in numbers_in(line):
                self.assertIn(n, allowed, f"{q!r}: {n} not from the price list in {r.line!r}")

    def test_on_road_and_discount_go_to_the_team(self):
        r = T.turn(FakeSession(), "Camry ka on road price kitna padega?", False, {})
        self.assertEqual(r.kind, "price_onroad")
        self.assertIn("team", r.line)
        r = T.turn(FakeSession(), "Fortuner pe kitna discount milega?", False, {})
        self.assertNotRegex(r.line, r"\d")
        self.assertIn("team", r.line)

    def test_service_interval_and_accident_are_answers_not_bookings(self):
        r = T.turn(FakeSession(), "service kitne km par karani chahiye?", False, {})
        self.assertEqual(r.kind, "service_interval")
        self.assertIn("10,000 km", r.line)
        self.assertEqual(T.turn(FakeSession(), "gaadi ka accident ho gaya kya karu?", False, {}).kind, "accident")
        self.assertEqual(T.turn(FakeSession(), "mujhe service karwani hai", False, {}).kind, "service_start")

    def test_emi_is_computed_from_the_website_figures(self):
        s = FakeSession()
        self.assertEqual(T.turn(s, "Hyryder ki EMI kitni banegi?", False, {}).kind, "emi_ask")      # down payment + tenure first (2026-12-16)
        r = T.turn(s, "pata nahi", False, {})
        lo = T.data().range_of("hyryder")[0]
        e = T.emi_amount(lo * 0.9, 7.99, 5)
        self.assertIn(f"{e:,}", r.line)
        self.assertIn("andaaza", r.line)

    def test_waiting_period_never_invented(self):
        r = T.turn(FakeSession(), "Fortuner ki delivery kab tak milegi?", False, {})
        self.assertEqual(r.kind, "waiting")
        self.assertNotRegex(r.line, r"\d")

    def test_feature_only_if_the_model_page_says_so(self):
        r = T.turn(FakeSession(), "Fortuner mein sunroof aata hai kya?", False, {})
        self.assertIn("zikr nahi", r.line)
        r = T.turn(FakeSession(), "Hyryder mein sunroof hai?", False, {})
        self.assertIn("milta hai", r.line)

    def test_urban_cruiser_is_not_cruise_control(self):
        r = T.turn(FakeSession(), "What is the price of the Urban Cruiser Hyryder?", True, {})
        self.assertEqual(r.kind, "price")

    def test_locations_and_nearest(self):
        r = T.turn(FakeSession(), "Dwarka showroom ka address kya hai?", False, {})
        self.assertIn("Sector 20", r.line)
        self.assertEqual(r.path, "/locations/galaxy-toyota-dwarka")
        r = T.turn(FakeSession(), "Janakpuri ke paas showroom", False, {})
        self.assertIn("Rajapuri", r.line)
        r = T.turn(FakeSession(), "service center kahan kahan hai?", False, {})
        for a in ("Moti Nagar", "Azadpur", "Okhla", "Narela"):
            self.assertIn(a, r.line)

    def test_competitor_and_exchange(self):
        r = T.turn(FakeSession(), "Maruti ka showroom kahan hai?", False, {})
        self.assertEqual(r.kind, "competitor")
        r = T.turn(FakeSession(), "Meri purani Swift exchange ho jayegi?", False, {})
        self.assertEqual(r.kind, "exchange")

    def test_hindi_innova_hycross_is_one_model(self):
        self.assertEqual(T.find_models("इनोवा हाइक्रॉस की कीमत"), ["hycross"])
        self.assertEqual(set(T.find_models("innova ki price")), {"hycross", "crysta"})


class Flows(unittest.TestCase):
    def setUp(self):
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def lead(self, s=None):
        if s is not None:                                 # 2026-12-16 (owner): read-back + yes opens the form, nothing is filed yet
            from llm import popup
            self.assertFalse(T.LEADS.exists())
            popup.settle(s)                               # sent: its button, "bhej do" or the end of the call
        return [json.loads(x) for x in T.LEADS.read_text(encoding="utf-8").splitlines()][-1]

    def test_test_drive_flow(self):
        s, out = converse(["Mujhe Fortuner ki test drive leni hai", "98765 43210", "Rahul", "kal shaam 5 baje Dwarka", "haan"])
        self.assertIn("mobile number", out[0][1])
        self.assertIn("naam", out[1][1])
        self.assertIn("showroom", out[2][1])
        self.assertIn("bhej doon", out[3][1])
        self.assertIn("98765 43210", out[3][1])
        self.assertEqual(out[4][0].kind, "test_drive_form")
        lead = self.lead(s)
        self.assertEqual((lead["type"], lead["model"], lead["phone"], lead["name"], lead["showroom"]),
                         ("test_drive", "Toyota Fortuner", "9876543210", "Rahul", "Dwarka"))
        self.assertNotIn("confirm ho gayi", out[4][1])     # the team confirms the slot, never the bot

    def test_test_drive_asks_model_first(self):
        s, out = converse(["test drive book karni hai", "Hycross", "iski price kya hai?", "9876543210"])
        self.assertIn("model", out[0][1].lower())
        self.assertIn("mobile", out[1][1])
        self.assertIn("lakh", out[2][1])                   # side question answered ...
        self.assertIn("mobile number", out[2][1])          # ... then the step question again
        self.assertIn("naam", out[3][1])

    def test_service_flow(self):
        s, out = converse(["meri Glanza ki service book karni hai", "periodic service", "Moti Nagar", "kal 11 baje", "9988776655", "Sunita", "haan"])
        self.assertIn("Periodic service", out[0][1])     # short type question (service QA 2026-12-09)
        self.assertNotIn("Ji zaroor", out[0][1])
        self.assertIn("bhej doon", out[5][1])
        self.assertIn("Moti Nagar", out[5][1])
        lead = self.lead(s)
        # the website's category name (owner 2026-12-05), not a generic workshop label
        self.assertEqual((lead["type"], lead["service"], lead["name"]), ("service", "Scheduled Maintenance (periodic service)", "Sunita"))

    def test_service_catalog_is_the_websites(self):
        """owner 2026-12-05: Neha read ACR's generic service list; it must be galaxytoyota.in/service's categories."""
        # the start asks a short type question (service QA 2026-12-09); "koi aur option?" reads the site's list
        s, out = converse(["meri Glanza ki service book karni hai", "koi aur option hai?"])
        q = out[1][1]
        for name in ("express", "T-Gloss", "Smiles", "ceramic", "beautification"):
            self.assertIn(name.lower(), q.lower())
        for acr in ("awaaz ki problem", "car cleaning"):
            self.assertNotIn(acr, q)
        cases = {"periodic service": "scheduled", "EM60 express": "express", "T-Gloss detailing": "tgloss",
                 "ceramic coating": "durability", "underbody coating": "durability", "Smiles AMC plan": "value_added",
                 "PM 2.5 air filter": "hygiene", "interior cleaning": "interior", "car wash": "exterior",
                 "denting painting": "body_paint", "brake ki awaaz": "repair", "AC thanda nahi karta": "repair",
                 "engine oil change": "repair", "battery health check": "other", "tyre rotation": "other",
                 "general service": "scheduled"}
        for said, key in cases.items():
            self.assertEqual(T.service_type(said)[0], T.SERVICE_CATALOG[key][0], said)

    def test_budget_range_mid_booking_is_answered_not_a_time(self):
        # owner 2026-12-07: "10se 12lakh ke bich me car bta do" while the number was asked got the number question again
        lines = ["Fortuner ki test drive book karni hai", "10se 12lakh ke bich me car bta do"]
        s, out = converse(lines)
        r, line = out[1]
        self.assertEqual(r.kind, "budget")
        self.assertIn("mobile number", line)
        self.assertFalse(T.state(s).get("when"))
        for name in ("Taisor", "Hyryder"):
            self.assertIn(name, line)
        self.assertNotIn("Fortuner", line.split("Aapka")[0])
        # every quoted price sits inside the asked band
        for v in re.findall(r"(\d+(?:\.\d+)?) lakh rupees", line):
            self.assertTrue(10 <= float(v) <= 12, line)

    def test_budget_range_outside_flow(self):
        _, out = converse(["10 se 12 lakh ke beech mein car batao"])
        self.assertEqual(out[0][0].kind, "budget")
        # a real time range still books the slot
        s, _ = converse(["test drive kal 10 se 12 ke beech"])
        self.assertTrue(T.state(s).get("when"))

    def test_services_list_and_detail(self):
        for q in ("aap kaun kaun si services dete ho?", "kya kya service hai?", "service ke baare mein batao",
                  "what services do you offer?"):
            r = T.info_answer(q, False, [])
            self.assertEqual(r.kind, "services_list", q)
            self.assertEqual(r.path, "/service")
        r = T.info_answer("T-Gloss kya hai?", False, [])
        self.assertEqual((r.kind, r.path), ("service_detail", "/service/t-gloss"))
        self.assertEqual(T.info_answer("kaun kaun si cars hain", False, []).kind, "lineup")   # cars stay cars
        # mid-flow the list is read once, then a short question (not the long list again)
        s, out = converse(["service book karni hai", "kya kya service hai?"])
        self.assertEqual(out[1][1].count("T-Gloss"), 1)
        self.assertIn("Inmein se kaunsi service", out[1][1])

    def test_cancel_and_refusal(self):
        s, out = converse(["Camry ki test drive chahiye", "rehne do"])
        self.assertEqual(out[1][0].kind, "booking_cancel")
        s, out = converse(["Camry ki test drive chahiye", "number nahi dunga"])
        self.assertEqual(out[1][0].kind, "phone_refused")
        self.assertFalse(T.LEADS.exists())

    def test_insurance_typo_starts_the_insurance_request(self):
        # 2026-12-03 owner test: "insurace krna h" got "insurance ka process meri taraf se nahi hota" from the model
        s, out = converse(["hii", "insurace krna h", "renewal", "DL 8C AB 1234", "9876543210", "Amit", "haan", "Glanza", "haan"])
        r = out[1][0]
        self.assertEqual((r.kind, r.path), ("insurance_start", "/insurance"))
        self.assertNotIn("nahi hota", r.line)
        self.assertIn("registration", out[2][1])          # GT insurance calls: the car number comes first
        self.assertIn("bhej doon", out[5][1])
        self.assertIn("DL8CAB1234", out[5][1])
        lead = self.lead(s)
        self.assertEqual((lead["type"], lead["insurance"], lead["name"], lead["registration"]),
                         ("insurance", "renewal", "Amit", "DL8CAB1234"))

    def test_insurance_answers_never_quote_a_premium(self):
        for q in ["insurance ka premium kitna hoga?", "zero dep insurance milta hai?", "NCB transfer ho jayega?",
                  "accident ho gaya, claim kaise hoga?", "insurance ke documents kya chahiye", "बीमा के बारे में बताइए"]:
            r = T.turn(FakeSession(), q, False, {})
            self.assertEqual(r.path, "/insurance", q)
            self.assertNotRegex(r.line, r"\d{3,}|lakh|rupe", q)

    def test_claim_mid_test_drive_switches_flow(self):
        s, out = converse(["Fortuner ki test drive leni hai", "insurance clam krna h", "baad mein", "9876501234", "Ravi", "haan", "Glanza", "haan"])
        self.assertEqual(out[1][0].kind, "insurance_start")
        self.assertIn("bodyshop", out[1][1])
        self.assertEqual(self.lead(s)["insurance"], "claim")

    def test_yes_to_the_insurance_offer(self):
        s, out = converse(["insurance ka premium kitna hoga?", "haan", "renewal", "HR26DQ5678", "9811122233", "Karan", "haan", "Glanza", "haan"])
        self.assertEqual(out[1][0].kind, "insurance_start")
        self.assertEqual(self.lead(s)["insurance"], "renewal")

    def test_complaint_becomes_a_callback_request(self):
        s, out = converse(["मैंने इसकी complaint पहले भी की थी", "9876543210", "Rakesh", "haan"])
        self.assertEqual(out[0][0].kind, "complaint")
        self.assertEqual(out[3][0].kind, "callback_filed")
        self.assertEqual(self.lead()["type"], "callback")

    def test_eval_call_fragments(self):
        # 2026-12-03 calls eval: "कितने साल की ... की" is not a price; Devanagari waiting; service due; ASR "hybrider";
        # the bodyshop is ours (the model said "yeh mera area nahi")
        # (2026-12-04 latency: no longer the model; the battery warranty answer from the data, still not a price)
        self.assertEqual(T.turn(FakeSession(), "अच्छा कितने साल की होती है battery की?", False, {}).kind, "battery")
        self.assertEqual(T.turn(FakeSession(), "कब तक मिल जाएगी?", False, {}).kind, "waiting")
        self.assertEqual(T.turn(FakeSession(), "यह जो गाड़ी की service due है मेरी", False, {}).kind, "service_start")
        self.assertEqual(T.turn(FakeSession(), "जैसे हां hybrider है?", False, {}).path, "/vehicle/hyryder")
        self.assertEqual(T.turn(FakeSession(), "alignment का price क्या होगा?", False, {}).kind, "service_price")
        self.assertEqual(T.turn(FakeSession(), "zero dep lena chahiye kya", False, {}).kind, "insurance_zero_dep")   # its own KB answer (QA 2026-12-09)
        self.assertEqual(T.turn(FakeSession(), "यह body से बात हो रही है body shop से?", False, {}).kind, "bodyshop")

    def test_call_qa_number_question_feeds_the_insurance_request(self):
        # a GT-call Q&A answer asks for the registration number; the reply starts the insurance request with it
        s = FakeSession()
        s.transcript = [{"role": "user", "text": "ncb kya hota hai"},
                        {"role": "assistant", "text": "Exact NCB aapki pichli policy se check hoga - kya aap registration number share karenge?"}]
        r = T.turn(s, "DL 3C AB 1234", False, {})
        self.assertEqual(r.kind, "insurance_start")
        self.assertEqual(T.state(s)["reg"], "DL3CAB1234")

    def test_number_after_any_number_question_is_kept(self):
        # the model / a Q&A row asked for the number; the reply starts a callback request instead of being lost
        s = FakeSession()
        s.transcript = [{"role": "user", "text": "mujhe call back chahiye"},
                        {"role": "assistant", "text": "Main abhi callback arrange karwa deti hoon - aapka mobile number kya hai?"}]
        r = T.turn(s, "9876543210", False, {})
        self.assertEqual(r.kind, "callback_name")

    def test_crawl_data_answers(self):
        r = T.turn(FakeSession(), "Fortuner kaun kaun se colour mein aati hai?", False, {})
        self.assertEqual(r.kind, "colours")
        self.assertIn("Super White", r.line)
        self.assertEqual(T.turn(FakeSession(), "Hilux ka brochure milega?", False, {}).path, "/brochure")
        self.assertEqual(T.turn(FakeSession(), "free service kab hoti hai", False, {}).kind, "free_service")
        self.assertEqual(T.turn(FakeSession(), "gaadi andar se saaf karwani hai", False, {}).kind, "service_start")
        # the site's API prices are the ones Neha says (2026-12-03 crawl)
        self.assertEqual(T.data().range_of("hyryder"), (1099000, 2019000))

    def test_english_flow(self):
        s, out = converse(["I'd like to test drive the Innova Hycross", "my number is 9811122233", "Priya",
                           "Saturday morning at Moti Nagar", "yes please"], en=True)
        self.assertIn("Shall I send", out[3][1])
        self.assertEqual(self.lead(s)["showroom"], "Moti Nagar")


class Server(unittest.TestCase):
    """Whole turns through Handler._chat with the Galaxy Toyota persona."""

    @classmethod
    def setUpClass(cls):
        import app  # noqa: PLC0415
        cls.app = app
        app.NAV_ON = True
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"

    def say(self, s, text):
        app, events = self.app, []
        h = app.Handler.__new__(app.Handler)
        h._sse_start = lambda: None
        h._sse = lambda ev, data: events.append((ev, data))
        h._json = lambda code, obj: events.append(("json", obj))
        old = (app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts)
        app.prefetch_tts = lambda *a, **k: None
        app.stream_reply = lambda messages, fallback=None, deadline=None: iter([LLM_SENTINEL])
        app.Session.knowledge = lambda self_, q: ("", [])
        app.fastpath.get = lambda: None
        app.STORE = None
        try:
            h._chat({"session_id": s.id, "text": text})
        finally:
            app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts = old
        final = [d for ev, d in events if ev == "final"]
        nav = [d for ev, d in events if ev == "navigate"]
        return (final[-1]["text"] if final else ""), nav

    def session(self):
        p = self.app.PERSONAS["galaxy-toyota"]
        s = self.app.new_session(None, p)
        self.app.SESSIONS[s.id] = s
        return s

    def test_persona_loaded(self):
        p = self.app.PERSONAS["galaxy-toyota"]
        self.assertEqual(p["company"], "Galaxy Toyota")
        self.assertNotIn("auto-car-repair", self.app.PERSONAS)

    def test_price_turn_opens_model_page(self):
        s = self.session()
        out, nav = self.say(s, "Fortuner ki price kya hai?")
        self.assertIn("34.76 lakh", out)
        self.assertEqual(nav[0]["path"], "/vehicle/fortuner")
        self.assertTrue(nav[0]["url"].startswith("https://www.galaxytoyota.in/"))

    def test_topic_page_navigation(self):
        s = self.session()
        out, nav = self.say(s, "koi offer chal raha hai?")
        self.assertEqual(nav[0]["path"], "/offers")
        s = self.session()
        out, nav = self.say(s, "EMI kitni banegi")
        self.assertEqual(nav[0]["path"], "/finance")

    def test_lineup_question_opens_the_car_list_page(self):
        s = self.session()
        out, nav = self.say(s, "Website pe kaun kaun si car list hai")
        self.assertIn("13 models", out)
        self.assertEqual(nav[0]["path"], "/toyota-cars")

    def test_location_question_opens_the_matching_location_page(self):
        s = self.session()
        out, nav = self.say(s, "Dwarka showroom ka address kya hai?")
        self.assertIn("Sector 20", out)
        self.assertEqual(nav[0]["path"], "/locations/galaxy-toyota-dwarka")

    def test_booking_through_the_server_and_side_question_to_model(self):
        s = self.session()
        self.say(s, "Glanza ki test drive leni hai")
        out, _ = self.say(s, "Glanza ka boot space kitna bada hai aur family ke liye theek hai kya?")
        self.assertIn(LLM_SENTINEL, out)                   # an open question goes to the model ...
        self.assertIn("mobile number", out)                # ... and the open step's question follows
        out, _ = self.say(s, "9876543210")
        self.assertIn("naam", out)

    def test_insurance_turn_opens_the_insurance_page(self):
        s = self.session()
        out, nav = self.say(s, "insurance renew karwana hai")
        self.assertEqual(nav[0]["path"], "/insurance")
        self.assertNotIn(LLM_SENTINEL, out)

    def test_every_catalogue_page_has_a_mirror_page(self):
        app = self.app
        snap = BOT.parent / "data" / "site_snapshot" / "galaxytoyota_pages.jsonl.gz"
        if not snap.exists():
            self.skipTest("no site snapshot")
        app.SITE_SNAPSHOT, app._SNAPSHOT = str(snap), None
        p = app.PERSONAS["galaxy-toyota"]
        h = app.Handler.__new__(app.Handler)
        h.server = type("S", (), {"persona": p})()
        pages = app._snapshot_pages()
        self.assertNotIn("/insurance", pages)            # the blocked 403 capture is not served as a page
        for pg in p["pages"]["list"]:
            key = pg["path"].rstrip("/") or "/"
            html = pages.get(key) or h._fallback_page(key, "https://www.galaxytoyota.in")
            self.assertTrue(html and len(html) > 1000, pg["path"])
        ins = h._fallback_page("/insurance", "https://www.galaxytoyota.in")
        self.assertIn("Bodyshop, Moti Nagar", ins)
        self.assertIn('data-hhbot-fallback="1"', ins)

    def test_location_mirror_fixes_hero_placeholder_and_allows_map(self):
        app = self.app
        snap = BOT.parent / "data" / "site_snapshot" / "galaxytoyota_pages.jsonl.gz"
        app.SITE_SNAPSHOT, app._SNAPSHOT = str(snap), None
        h = app.Handler.__new__(app.Handler)
        h.server = type("S", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        h.headers = {"Host": "127.0.0.1:8001"}
        h.wfile = io.BytesIO()
        headers = {}
        h.send_response = lambda status: None
        h.send_header = lambda name, value: headers.__setitem__(name, value)
        h.end_headers = lambda: None

        self.assertTrue(h._snapshot_site("/locations/galaxy-toyota-dwarka", "https://www.galaxytoyota.in"))
        body = h.wfile.getvalue().decode("utf-8")
        self.assertIn("https://www.google.com/maps/embed", body)
        self.assertIn("frame-src 'self' https://www.google.com", headers["Content-Security-Policy"])
        images = re.findall(r'src="data:image/svg\+xml;base64,([^"]+)"', body)
        svgs = [base64.b64decode(image).decode("utf-8") for image in images]
        self.assertTrue(any("Dwarka, New Delhi" in svg and "loc.area" not in svg for svg in svgs))

    def test_safety_guard_beats_the_flow(self):
        s = self.session()
        self.say(s, "Fortuner ki test drive leni hai")
        out, _ = self.say(s, "accident ho gaya hai, ek aadmi ko chot lagi hai")
        self.assertIn("112", out)

    def test_greeting_is_the_brand_greeting(self):
        p = self.app.PERSONAS["galaxy-toyota"]
        self.assertEqual(p["greeting"], "Namaste ji! Main Neha, Galaxy Toyota se bol rahi hoon. Aapko nayi car leni hai, "
                                        "test drive book karni hai, ya service aur insurance mein madad chahiye?")   # owner 2026-12-12

    def test_yes_to_the_greeting_menu_starts_no_booking(self):
        s = self.session()
        s.transcript = [{"role": "assistant", "text": self.app.PERSONAS["galaxy-toyota"]["greeting"], "t": 0}]
        self.say(s, "haan")
        self.assertIsNone(self.app.toyota.state(s).get("flow"))


if __name__ == "__main__":
    unittest.main()


class SpeedData(unittest.TestCase):
    """2026-12-07 speed pass: more questions answered straight from the data, never with invented figures."""

    def ask(self, text, en=False):
        return T.info_answer(text, en, T.find_models(text))

    def spec_values(self, k):
        vals = set()
        for row in T.data().spec_by.get(k, []):
            vals |= numbers_in(json.dumps(row, ensure_ascii=False))
        return vals

    def test_variants_list_with_price_range(self):
        r = self.ask("Fortuner ke kitne variants hain")
        self.assertEqual(r.kind, "variants")
        lo, hi = T.data().range_of("fortuner")
        self.assertIn(T.money(lo), r.line)

    def test_top_and_base_variant_price(self):
        r = self.ask("Hycross ka top variant kitne ka")
        self.assertEqual(r.kind, "price")
        self.assertIn(T.money(T.data().range_of("hycross")[1]), r.line)
        r = self.ask("Taisor ka base model kitne ka hai")
        self.assertEqual(r.kind, "price")
        self.assertIn(T.money(T.data().range_of("taisor")[0]), r.line)

    def test_spec_found_comes_from_the_spec_list(self):
        r = self.ask("Glanza ki fuel tank capacity")
        self.assertEqual(r.kind, "spec")
        self.assertIn("37", r.line)
        r = self.ask("Taisor ki ground clearance kitni hai")
        self.assertEqual(r.kind, "spec")
        self.assertIn("198", r.line)

    def test_spec_missing_never_guesses(self):
        r = self.ask("What is the ground clearance of the Fortuner?", en=True)
        self.assertEqual(r.kind, "spec_missing")
        self.assertIn("won't guess", r.line)
        self.assertNotRegex(r.line, r"\d+\s*mm")

    def test_turbo_answer_from_data(self):
        r = self.ask("Does the Taisor have a turbo engine?", en=True)
        self.assertEqual(r.kind, "turbo")
        self.assertIn("Turbo", r.line)
        r = self.ask("Fortuner turbo hai kya")
        self.assertEqual(r.kind, "turbo")
        self.assertIn("zikr nahi", r.line)

    def test_safety_gives_airbags_never_a_star_rating(self):
        for q in ("Fortuner ki NCAP rating kitni hai", "Glanza safe hai kya"):
            r = self.ask(q)
            self.assertEqual(r.kind, "safety", q)
            self.assertIn("airbags", r.line)
            self.assertNotRegex(r.line, r"\d\s*-?\s*star", q)
        r = self.ask("Fortuner ki NCAP rating kitni hai")
        self.assertRegex(r.line, r"website|showroom")

    def test_features_list(self):
        r = self.ask("Fortuner ke features batao")
        self.assertEqual(r.kind, "features")
        self.assertIn("Website ke hisaab se", r.line)

    def test_compare_two_models_uses_both_price_lists(self):
        r = self.ask("Glanza vs Taisor")
        self.assertEqual(r.kind, "compare")
        for k in ("glanza", "taisor"):
            self.assertIn(T.money(T.data().range_of(k)[0]), r.line)

    def test_recommendations_are_data_only(self):
        r = self.ask("family ke liye 7 seater kaunsi hai")
        self.assertEqual(r.kind, "reco")
        self.assertIn("Rumion", r.line)
        r = self.ask("city ke liye kaunsi car achhi hai")
        self.assertEqual(r.kind, "reco")
        r = self.ask("sabse sasti car kaunsi hai")
        self.assertEqual(r.kind, "reco")
        self.assertIn("Glanza", r.line)
        r = self.ask("highway ke liye best gaadi kaunsi")
        self.assertEqual(r.kind, "reco")

    def test_budget_mein_is_a_budget(self):
        r = self.ask("15 lakh mein kaunsi car aayegi")
        self.assertIsNotNone(r)
        self.assertIn("15 lakh", r.line)

    def test_descriptive_questions_go_to_the_model(self):
        for q in ("Hilux off-road mein kaisi hai?", "Hycross hybrid ka driving experience kaisa hai?",
                  "hybrid car city mein kaisi chalti hai", "Fortuner ka maintenance zyada hai kya?",
                  "Hyryder hybrid shahar mein kaisi chalti hai?"):
            self.assertIsNone(self.ask(q), q)

    def test_follow_up_uses_the_last_model(self):
        s, out = converse(["Glanza ki price kya hai?", "aur mileage?"])
        r, line = out[1]
        self.assertIsNotNone(r)
        self.assertIn("km", line)


class OfflineFallback(unittest.TestCase):
    def brain(self, en=False):
        from llm.client import offline_brain
        b = offline_brain({"toyota": True})
        b.en = en
        return b

    def say(self, b, *users):
        msgs = [{"role": "system", "content": "x"}] + [{"role": "user", "content": u} for u in users]
        return "".join(b.stream(msgs))

    def test_never_the_old_canned_question(self):
        b = self.brain()
        for q in ("Hi, Fortuner ka maintenance kitna aata hai?", "hi neha, Hycross ki service kab hoti hai",
                  "Camry lambi drive ke liye kaisi hai?", "Hilux kitni powerful hai bhai"):
            line = self.say(b, q)
            self.assertNotIn("Aap kaunsi car dekh rahe hain", line, q)
            self.assertTrue(line.strip(), q)

    def test_answers_from_the_data(self):
        b = self.brain()
        line = self.say(b, "Glanza ki price kya hai?")
        self.assertIn(T.money(T.data().range_of("glanza")[0]), line)

    def test_unknown_question_gives_a_true_fact_of_the_car(self):
        b = self.brain()
        line = self.say(b, "Fortuner ka maintenance zyada hai kya?")
        self.assertIn("mere paas nahi", line)          # 2026-12-09: honest, no "main confirm karke batati hoon" promise
        self.assertNotIn("confirm karke", line)
        self.assertIn(T.money(T.data().range_of("fortuner")[0]), line)

    def test_no_question_while_a_booking_step_asks(self):
        b = self.brain()
        b.pending_ask = "-"
        line = self.say(b, "Fortuner ka maintenance zyada hai kya?")
        self.assertNotIn("?", line)


class LeanPrompt(unittest.TestCase):
    def test_facts_are_compact_and_exact(self):
        facts = T.prompt_facts(None, "Fortuner aur Hycross mein kya fark hai")
        self.assertLess(len(facts), 3500)
        self.assertIn(T.money(T.data().range_of("fortuner")[0]), facts)

    def test_lean_prompt_is_small(self):
        from persona.prompting import build_toyota_prompt
        p = json.loads((BOT / "persona" / "persona_galaxy_toyota.json").read_text(encoding="utf-8")) \
            if (BOT / "persona" / "persona_galaxy_toyota.json").exists() else {"name": "Neha", "business": "Galaxy Toyota"}
        txt = build_toyota_prompt(p, "hinglish", facts=T.prompt_facts(None, ""))
        self.assertLess(len(txt), 7000)
        self.assertIn("Car facts", txt)
        self.assertIn("You cannot see the customer", txt)         # 2026-12-15: reactions, but no invented camera
        self.assertIn("say you are the AI assistant", txt)
        self.assertIn("Never open with an acknowledgement or filler", txt)


class ConnectLocation(unittest.TestCase):
    """2026-12-08 owner: "Shalimar se connect karao" -> that location's details + its own WhatsApp / Call buttons."""

    def test_connect_named_location(self):
        import json as _j
        from pathlib import Path as _P
        dealers = _j.loads((_P(__file__).resolve().parents[2] / "data" / "structured" / "dealers.json").read_text(encoding="utf-8"))
        phones = {p for d in (dealers if isinstance(dealers, list) else dealers.get("dealers", [])) for p in d.get("phones", [])}
        for q, area in [("Shalimar se connect karao", "Shalimar"), ("salema se connect kara do", "Shalimar"),
                        ("Chhatarpuri wale showroom ko call karo", "Chattarpur"), ("Okhla service centre se baat karni hai", "Okhla"),
                        ("Moti Nagar bodyshop ko call karo", "Moti Nagar"), ("शालीमार से कनेक्ट कराओ", "Shalimar")]:
            with self.subTest(q=q):
                r = T.info_answer(q, False, T.find_models(q))
                self.assertEqual(r.kind, "dial")             # 2026-12-10 owner: a call / connect request dials that location
                self.assertIn(area, r.line)
                self.assertIn("dial kar rahi hoon", r.line)
                hrefs = [a["href"] for a in r.actions]
                self.assertTrue(any(h.startswith("https://wa.me/91") for h in hrefs))
                tel = [h for h in hrefs if h.startswith("tel:+91")]
                self.assertEqual(len(tel), 1)
                self.assertIn(tel[0][-10:], phones)

    def test_service_word_picks_service_centre(self):
        r = T.info_answer("Okhla service centre se baat karni hai", False, [])
        self.assertIn("service centre", r.line)

    def test_no_location_asks_which(self):
        r = T.info_answer("showroom se connect karao", False, [])
        self.assertEqual(r.kind, "connect_which")

    def test_not_a_connect_turn(self):
        self.assertIsNone(T.connect_answer("Fortuner ki price kya hai", False))


class DirectDial(unittest.TestCase):
    """Owner 2026-12-10: "Moti Nagar call lagao" -> "Ji bilkul, main abhi aapke liye Moti Nagar showroom ka number dial kar
    rahi hoon." + a dial action on the exact registered number; no location -> ask which; number / WhatsApp / a call back
    to the customer -> no dial."""

    def _dial(self, q, en=False):
        r = T.connect_answer(q, en)
        return r, [a for a in (r.actions if r else []) if a.get("kind") == "dial"]

    def test_moti_nagar(self):
        r, d = self._dial("Moti Nagar call lagao")
        self.assertEqual(r.kind, "dial")
        self.assertEqual(r.line, "Ji bilkul, main abhi aapke liye Moti Nagar showroom ka number dial kar rahi hoon.")
        self.assertEqual(d[0]["href"], "tel:+919643101006")
        self.assertTrue(d[0]["auto"])

    def test_registered_numbers(self):
        for q, tel in [("Chattarpur showroom ko call karo", "tel:+919313928302"), ("Azadpur service centre call kar do", "tel:+919313928302"),
                       ("Okhla service centre se connect kara do", "tel:+919582940202"), ("मोती नगर कॉल लगाओ", "tel:+919643101006"),
                       ("Call the Dwarka showroom", "tel:+919643102001")]:
            with self.subTest(q=q):
                r, d = self._dial(q, q.startswith("Call the"))
                self.assertEqual(r.kind, "dial")
                self.assertEqual(d[0]["href"], tel)

    def test_no_location_asks_which(self):
        r, d = self._dial("call lagao")
        self.assertEqual(r.kind, "connect_which")
        self.assertFalse(d)

    def test_follow_up_names_location(self):
        r = T.dial_answer("Moti Nagar", False, prev="call lagao")
        self.assertEqual(r.kind, "dial")
        self.assertIn("Moti Nagar", r.line)

    def test_not_a_dial(self):
        for q in ("Moti Nagar ka number do", "Moti Nagar ka WhatsApp do", "mujhe call karo", "Moti Nagar ka address"):
            with self.subTest(q=q):
                r, d = self._dial(q)
                self.assertFalse(d)
