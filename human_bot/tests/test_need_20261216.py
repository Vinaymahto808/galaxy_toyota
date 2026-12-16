"""Real calls of 2026-12-16: the need before a car, the line-up, bare "service", a bare car name, CIBIL after an EMI."""
import contextlib
import io
import re
import unittest
from unittest import mock

from llm import toyota as T
from server import app

NEED = "Gaadi aapke apne liye chahiye, ya family ke liye?"
BUDGET, SEATS, FUEL = "Aapka budget lagbhag kitna hai?", "5-seater chahiye, ya 7-seater?", "Petrol, CNG ya hybrid, kaunsi pasand karenge?"
WISHES = ("new car lena h", "nayi car leni hai", "Ne car lena h", "mujhe nayi gaadi leni hai", "gaadi kharidni hai", "mujhe car dekhni hai", "नई कार लेनी है",
          "New car lena hai.", "Mujhe car leni hai.", "humko koi gaadi lena hai")
LINEUP = ("Kon kon sa car h apke pass", "Kon kon car h apke pas", "New car kon kon sa h apke pass", "Kon kon sa kar h",
          "Kon kon car h jaise glanza innova kon kon sa h", "kitni gaadi hai aapke paas", "Baat toh suno mujhe car leni hai, kon gonsi car hai tumhare paas?",
          "Jaise glanza innova or sb model", "kaun kaun si gaadi hai")


def ans(q, en=False):
    return T.info_answer(q, en, T.find_models(q))


class Base(unittest.TestCase):
    def session(self, *turns):
        s = app.new_session(None, app.PERSONAS["galaxy-toyota"])
        s.transcript += [{"role": r, "text": t, "t": 0} for r, t in turns]
        app.SESSIONS[s.id] = s
        return s

    def ask(self, s, q, heard="", **kw):
        """One customer turn through /rt/tool; what she says joins the transcript as /rt/turn does it."""
        out = []
        h = app.Handler.__new__(app.Handler)
        h.server = type("Srv", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        h._json = lambda code, obj: out.append(obj)
        h._rt_kb = lambda q, **k: "KB"
        with contextlib.redirect_stdout(io.StringIO()):
            h._rt_tool({"session_id": s.id, "name": "toyota_answer", "arguments": {"question": q}, "heard": heard, **kw})
        s.transcript += [{"role": "user", "text": heard or q, "t": 0}, {"role": "assistant", "text": out[0].get("say") or out[0]["answer"][:200], "t": 0}]
        return out[0]

    def chained(self, *qs):
        s, r = self.session(), None
        for q in qs:
            s.transcript.append({"role": "user", "text": q})                  # before the answer, as Handler._chat does
            r = T.turn(s, q, False, {})
            s.transcript.append({"role": "assistant", "text": r.line if r else ""})
        return s, r

    def named(self, line):
        return [m["model_key"] for m in T.data().models if re.search(r"(?<!\w)" + re.escape(T.short_name(m["model_key"])) + r"(?! Legender)", line)]


class Need(Base):
    def test_wish_asks_the_need(self):
        for q in WISHES:
            with self.subTest(q=q):
                self.assertEqual(ans(q).line, NEED)
                self.assertEqual(self.ask(self.session(), q)["say"], NEED)
                self.assertEqual(self.chained(q)[1].line, NEED)
        self.assertEqual(ans("I want to buy a new car", True).kind, "need_use")

    def test_not_a_wish(self):
        for q in ("Fortuner leni hai", "purani gaadi leni hai", "gaadi nahi leni", "car loan chahiye", "gaadi le li thi", "creta leni hai", "gaadi lene kab aaun",
                  "test drive leni hai", "electric car leni hai", "nayi gaadi ka insurance", "kaunsi gaadi leni chahiye", "gaadi service ke liye leni hai", "naya showroom kahan hai",
                  "Looking for the best Toyota car dealer in Delhi?", "सितंबर में गाड़ी ख़रीदी थी", "मैंने दो गाड़ी ले ली है"):
            self.assertFalse(T.wants_new_car(q), q)

    def test_earlier_car_is_not_taken_over(self):
        s = self.session(("user", "Innova Hycross ke baare mein batao"), ("assistant", "Innova Hycross 7-seater MPV hai."))
        s.rt_car = ["hycross"]
        o = self.ask(s, "new car lena h")
        self.assertEqual(o["answer"], NEED)
        self.assertNotIn("car_facts", o)
        self.assertNotIn("Hycross", self.ask(s, "price kya hai")["answer"])        # the earlier car is gone for the next question too
        s = self.session()
        self.ask(s, "Fortuner ki price")
        self.assertEqual(self.ask(s, "Fortuner new car leni hai", "New car lena hai.")["answer"], NEED)      # the model added the car
        _, r = self.chained("Fortuner ki price kya hai", "mujhe nayi gaadi leni hai", "uski price kya hai")
        self.assertNotIn("Fortuner", r.line)

    def test_late_caption_of_a_wish(self):
        o = self.ask(self.session(), "Hycross new car leni hai", "new car lena h", recheck=True)
        self.assertTrue(o["corrected"])
        self.assertEqual(o["answer"], NEED)

    def test_named_car_as_before(self):
        self.assertIn("Fortuner", self.ask(self.session(), "Fortuner leni hai")["answer"])
        line = self.chained("mujhe Fortuner leni hai")[1].line
        self.assertIn("Fortuner", line)
        self.assertNotIn("form", line)

    def both(self, *turns):
        """The same talk through the realtime tool and the chained card: the lines must be the same ones."""
        s, c, out = self.session(), self.session(), []
        for q in turns:
            c.transcript.append({"role": "user", "text": q})
            o, r = self.ask(s, q), T.turn(c, q, False, {})
            c.transcript.append({"role": "assistant", "text": r.line if r else ""})
            if o["answer"] or r:
                self.assertEqual(o["answer"], r.line if r else None, q)
            out.append(o["answer"])
        return out

    def test_owner_order_one_question_a_turn(self):
        for use, budget, seats, fuel, cars in (
                ("family ke liye", "10 se 15 lakh", "5-seater", "petrol", {"taisor", "hyryder"}), ("apne liye", "10 se 12 lakh", "7 seater", "CNG", {"rumion"}),
                ("family", "10-12lakh", "7", "koi bhi", {"rumion"}), ("mere liye", "10 se 12 me", "paanch", "petrol", {"taisor", "hyryder"}),
                ("परिवार के लिए", "दस से पंद्रह लाख", "सात", "पेट्रोल", {"rumion"}), ("family ke liye", "20 se 30 lakh", "7-seater", "hybrid", {"hycross"}),
                ("khud ke liye", "20 lakh tak", "5 seater chahiye", "hybrid", {"hyryder"})):
            with self.subTest(use=use, budget=budget, seats=seats, fuel=fuel):
                out = self.both("Mujhe nayi car leni hai", use, budget, seats, fuel)
                self.assertEqual(out[:4], [NEED, BUDGET, SEATS, FUEL])
                self.assertEqual(set(self.named(out[4])), cars, out[4])

    def test_refusals_move_on(self):
        out = self.both("new car lena h", "pata nahi", "koi bhi", "kuch bhi chalega", "koi bhi")
        self.assertEqual(out[:4], [NEED, BUDGET, SEATS, FUEL])
        self.assertIn(len(self.named(out[4])), (1, 2))

    def test_already_said_is_skipped(self):
        self.assertEqual(self.both("family ke liye gaadi leni hai"), [BUDGET])
        self.assertEqual(self.both("mujhe 7 seater CNG car leni hai", "family", "15 lakh tak")[:2], [NEED, BUDGET])
        self.assertEqual(self.both("10 lakh mein gaadi leni hai", "family"), [NEED, SEATS])
        self.assertIn("Rumion", self.both("family ke liye 7 seater CNG gaadi leni hai 12 lakh tak")[0])
        self.assertEqual(self.both("hum 6 log hain family mein", "mera budget 20 lakh hai", "mujhe nayi car leni hai")[-1], FUEL)      # two turns before the wish
        s = self.session()
        self.ask(s, "nayi car leni hai"); self.ask(s, "family ke liye")
        self.assertEqual(self.ask(s, "nayi car leni hai")["answer"], BUDGET)                                       # said again: goes on

    def test_prices_are_listed_ones(self):
        listed = {T.money(p) for m in T.data().models for _, p in T.data().model_prices(m["model_key"])}
        for use in ("family", "city", "highway", "luxury", "offroad", "mileage"):
            for seats in (None, 5, 7):
                for fuel in (None, "petrol", "cng", "hybrid", "diesel"):
                    for lo, hi in ((None, None), (None, 8), (10, 15), (None, 40)):
                        line = T.need_pick({"use": use, "seats": seats, "fuel": fuel, "lo": lo, "hi": hi}, False).line
                        self.assertLessEqual(len(self.named(line)), 2, line)
                        for p in re.findall(r"([\d.]+ (?:lakh|crore)) rupees", line):
                            self.assertIn(p, listed, line)
                        if seats:
                            self.assertNotIn(f"{12 - seats}-seater", line)

    def test_no_price_is_said(self):
        with mock.patch.object(T.Data, "model_prices", lambda self, k: []):
            line = T.need_pick({"use": "family", "seats": 7, "fuel": "cng", "hi": 15}, False).line
        self.assertIn("confirm", line)
        self.assertNotIn("lakh", line)

    def test_no_fit(self):
        line = self.both("nayi car leni hai", "family", "8 lakh", "7 seater", "CNG")[-1]
        self.assertIn("8 lakh ke budget mein 7-seater CNG gaadi nahi hai", line)
        self.assertIn("11.4 lakh", line)

    def test_other_topic_leaves_the_need(self):
        s = self.session()
        self.ask(s, "nayi car leni hai")
        self.assertIn("claim", self.ask(s, "family ki car ka insurance claim kaise karein")["answer"].lower())
        self.assertEqual(self.ask(s, "mera number 9876543210 hai")["answer"], "")


class Lineup(Base):
    def test_lineup(self):
        for q in LINEUP:
            with self.subTest(q=q):
                self.assertEqual(ans(q).kind, "lineup")
                s = self.session(("user", "Glanza kaisi hai"))
                self.assertIn("13 models", self.ask(s, q)["answer"])

    def test_not_the_lineup(self):
        for q in ("kon kon se colour", "kon kon sa showroom", "kon kon si service", "kaun kaun se showroom hain", "kaun kaun se colour hain", "Glanza kon kon se colour mein",
                  "kaun kaun se bank se loan hota hai", "Fortuner ke kaun kaun se variant hain", "kitne showroom hain"):
            r = ans(q)
            self.assertNotEqual(r and r.kind, "lineup", q)


class Topics(Base):
    def test_bare_topic_after_a_car(self):
        for q, w in (("service", "Periodic service"), ("servicing", "Periodic service"), ("insurance", "renewal"), ("finance", "kisi aur model"), ("test drive", "kisi aur model"),
                     ("service karwani hai", "Periodic service")):
            with self.subTest(q=q):
                s = self.session()
                self.ask(s, "Innova Hycross ki price")
                o = self.ask(s, q)
                self.assertIn(w, o["say"])
                self.assertTrue(o["say"].endswith("?"))
                self.assertNotRegex(o["answer"], r"\d")
        s = self.session()
        self.ask(s, "Innova Hycross ki price"); self.ask(s, "service")
        self.assertNotIn("Hycross", self.ask(s, "periodic")["answer"])

    def test_car_name_keeps_the_question(self):
        for asked, w in (("Kaunse model ki EMI calculate karun?", "Glanza ki EMI ke liye, down payment kitna"), ("Kis model ki price chahiye?", "9.64 lakh"), ("Kis car ke features chahiye aapko, Taisor ya Hyryder?", "jaise features"),
                         ("Kaunse model ka mileage bataun?", "22.94")):
            with self.subTest(asked=asked):
                s = self.session(("user", "batao"), ("assistant", asked))
                self.assertIn(w, self.ask(s, "glanza")["answer"])
                self.assertIn(w, T.turn(self.session(("user", "batao"), ("assistant", asked)), "Glanza", False, {}).line)
        self.assertIn("test drive ke liye aapka naam", self.ask(self.session(("assistant", "Kaunse model ki test drive leni hai?")), "Glanza")["answer"])
        self.assertIn("5-seater Hatchback", self.ask(self.session(("assistant", "Aapko kis mein madad chahiye?")), "glanza")["answer"])      # alone: as before
        s = self.session()
        for q in ("Hyryder ki EMI kitni hogi", "1 lakh, 7 saal"):
            self.ask(s, q)
        want = f"{T.emi_amount(T.data().range_of('glanza')[0] - 1_00_000, 7.99, 7):,}"                             # the same terms, the other car
        self.assertIn(want, self.ask(s, "Agar glanza le to")["answer"])
        self.assertIn(want, self.chained("Hyryder ki EMI kitni hogi", "1 lakh, 7 saal", "Agar glanza le to")[1].line)

    def test_loan_questions_are_not_the_emi_again(self):
        s = self.session()
        emi = self.ask(s, "Hyryder ki EMI kitni hogi")["answer"]
        c = self.session()
        T.turn(c, "Hyryder ki EMI kitni hogi", False, {})
        for q, w in (("cibil score kitna chaiye", "minimum CIBIL score nahi likha"), ("Mera cibil h 750 to", "CIBIL 750"), ("SBI h to", "SBI"), ("Finance kaise hota h", "20 se zyada banks"),
                     ("Finance ho jaiga", "20 se zyada banks")):
            with self.subTest(q=q):
                a, b = self.ask(s, q)["answer"], T.turn(c, q, False, {}).line
                self.assertEqual(a, b)
                self.assertIn(w, a)
                self.assertNotIn("19,900", a)
        self.assertEqual(self.ask(s, "emi kitni hogi")["answer"], emi)                     # asked for again: given again
        self.assertNotIn("loan", self.ask(self.session(("assistant", "Insurance kis company ka hai?")), "SBI general insurance")["source"])

    def test_this_cars_features(self):
        for q in ("Feature eksa", "Safety features kya h eska"):
            s = self.session()
            self.ask(s, "Hyryder ke baare mein batao")
            self.assertIn("Hyryder", self.ask(s, q)["answer"])

    def test_band_without_lakh(self):
        self.assertEqual(ans("10 se 12 me").kind, "budget")
        for q in ("10 se 12 baje", "10 se 12 km", "10 se 12"):
            r = ans(q)
            self.assertNotEqual(r and r.kind, "budget", q)


class Brief(Base):
    """The owner's points 2-6."""

    def test_2_one_car_only(self):
        for q in ("Toyota Hyryder ke features batao", "Hyryder mein wireless charger kitne watt ka hai", "mujhe Hyryder leni hai"):
            o = self.ask(self.session(("user", "Fortuner kaisi hai")), q)
            self.assertIn("Hyryder", o["answer"])
            for other in ("Fortuner", "Glanza", "Taisor", "Rumion", "Innova"):
                self.assertNotIn(other, o["answer"], q)

    def test_3_lineup(self):
        line = self.ask(self.session(), "Toyota mein kaun-kaun si cars available hain?")["answer"]
        for m in T.data().models:
            self.assertIn(T.short_name(m["model_key"]), line)

    def test_4_service_only(self):
        for q in ("Mujhe car ki servicing karwani hai", "car service karani hai"):
            s = self.session()
            self.ask(s, "Innova Hycross ki price")
            self.assertEqual(self.ask(s, q)["answer"], "Periodic service karwani hai, ya gaadi mein koi problem hai?")
            self.assertIn("ervice", self.chained("Innova Hycross ki price", q)[1].line)
            self.assertNotIn("Hycross", self.chained("Innova Hycross ki price", q)[1].line)

    def test_5_emi_asks_then_states_its_assumptions(self):
        ask = "Urban Cruiser Hyryder ki EMI ke liye, down payment kitna karenge aur loan kitne saal ka chahiye?"
        price = T.data().range_of("hyryder")[0]
        self.assertEqual(T.loan_rate(), 7.99)                                # never below the config's own minimum
        for turns, loan, years in ((("2 lakh, 5 saal",), price - 2_00_000, 5), (("pata nahi",), price * 0.9, 5), (("7 saal",), price * 0.9, 7), (("20 percent",), price * 0.8, 5),
                                   (("2 lakh", "7 saal ke liye"), price - 2_00_000, 7), (("pata nahi", "3 lakh down payment"), price - 3_00_000, 5), (("60 mahine, 2 lakh",), price - 2_00_000, 5)):
            with self.subTest(turns):
                s = self.session()
                self.assertEqual(self.ask(s, "Hyryder ki EMI kitni hogi?")["answer"], ask)
                for q in turns:
                    a = self.ask(s, q)["answer"]
                for w in (f"{T.emi_amount(loan, 7.99, years):,}", "10.99 lakh", f"{years} saal", "7.99%", "andaaza", "confirm"):
                    self.assertIn(w, a)
                self.assertIn(f"{T.emi_amount(loan, 7.99, years):,}", self.chained("Hyryder ki EMI kitni hogi?", *turns)[1].line)
        a = self.ask(self.session(), "Hyryder ki EMI zero down payment")["answer"]
        self.assertIn("Bina down payment ke nahi", a)
        s = self.session()
        self.ask(s, "Hyryder ki EMI kitni hogi?")
        self.assertNotIn("EMI", self.ask(s, "10 lakh mein kaunsi gaadi aayegi")["answer"])

    def test_contradictory_facts_are_confirmed(self):
        for q, no in (("Land Cruiser mein kitni seat hain", "[57]-seat"), ("Crysta 8 seater hai kya", "^Haan"), ("8 seater gaadi kaunsi hai", "^Haan"), ("Legender mein kitne airbags hain", r"\d"),
                      ("Ebella mein kitne airbags hain", r"\d"), ("LC300 mein airbags kitne hain", r"\d airbags")):
            with self.subTest(q):
                a = self.ask(self.session(), q)["answer"]
                self.assertRegex(a, "confirm kar")
                self.assertNotRegex(a, no)
                self.assertRegex(self.chained(q)[1].line, "confirm kar")
        for k in ("legender", "ebella", "lc300"):
            self.assertNotIn("airbags ", T.model_fact_line(k))
        self.assertNotIn("5-seater", T.model_fact_line("lc300"))

    def test_yes_to_the_callback_is_not_the_car_again(self):
        s = self.session()
        self.ask(s, "Crysta 8 seater hai kya")
        self.assertEqual(self.ask(s, "haan")["say"], "Callback ke liye aapka naam bata dijiye?")
        self.assertEqual(self.chained("Crysta 8 seater hai kya", "haan")[1].kind, "callback_phone")

    def test_chained_booking_is_read_back_before_it_is_filed(self):
        from llm import popup
        with mock.patch.object(popup.toyota, "_file", lambda s, st: filed.append(st["flow"]) or {}):
            filed = []
            s, r = self.chained("mera naam Rahul Sharma hai, number 9876543210, mujhe Glanza leni hai", "Dwarka", "haan")
            self.assertEqual((r.kind, filed), ("new_car_form", []))
            s2, r = self.chained("mera naam Rahul Sharma hai, number 9876543210, mujhe Glanza leni hai", "Dwarka")
            popup.settle(s2)
            self.assertEqual(filed, [])                       # no yes, nothing filed
            popup.settle(s); popup.settle(s)
            self.assertEqual(filed, ["new_car"])              # once

    def test_lists_come_from_models_json(self):
        a = self.ask(self.session(), "7 seater kaun kaun si hai")["answer"]
        for m in T.data().models:
            self.assertEqual(m["seating_capacity"] == 7, m["model_key"] in self.named(a), m["model_key"])
        a = self.ask(self.session(), "CNG mein kaun kaun si gaadi hai")["answer"]
        for m in T.data().models:
            self.assertEqual("cng" in m["fuel_types"], m["model_key"] in self.named(a), m["model_key"])

    def test_kb_gets_the_car_and_the_department(self):
        seen = []
        def retrieve(w, q, k=5, min_score=None, page_type=None, department=None):
            seen.append((q, department))
            return []
        h = object.__new__(app.Handler)
        h.server = type("S", (), {"persona": {"knowledge": {"website_id": "x"}}})()
        with mock.patch.object(app, "retrieve", retrieve):
            self.assertEqual(h._rt_kb("towing kitna hai", car="hyryder"), "")
            h._rt_kb("claim ke kaagaz", department="insurance")
        self.assertEqual(seen, [("Urban Cruiser Hyryder: towing kitna hai", None), ("claim ke kaagaz", "insurance")])
        with mock.patch.object(app, "retrieve", lambda w, q, k, m: []):
            self.assertEqual(h._rt_kb("claim", department="insurance"), "")             # the KB client without the new argument
        self.assertEqual(app.rt_department("bima claim ke liye kya chahiye"), "insurance")
        self.assertEqual(app.rt_department("sunroof hai kya"), "")

    def test_6_not_in_the_kb(self):
        rules = "## rules: warranty, parts, labour\n\n[1] Book service - https://x\nBook a service appointment online."
        with mock.patch.object(app.Handler, "_rt_kb", lambda self, q, **k: rules):
            self.assertEqual(app.rt_relevant("helicopter booking hai kya", rules), "")
            self.assertEqual(app.rt_relevant("warranty labour", rules), "")             # the rules above the passages are not a passage
            self.assertEqual(app.rt_relevant("service appointment kaise", rules), rules)
        o = self.ask(self.session(), "gaadi mein fridge lagta hai kya")
        self.assertEqual((o["answer"], o["source"]), ("Yeh mujhe confirm karna padega. Team se callback karwa doon?", "none"))
        self.assertNotIn("Camry", self.ask(self.session(), "aaj weather kaisa hai")["answer"])


class RealCall(Base):
    """The realtime model rewrites the customer's words, skips tool calls and calls before the transcript is there (port 4061, 2026-12-16)."""
    TALK = (("Mujhe nayi car leni hai", "Family ke liye chahiye ya roz office ke liye?", ""),
            ("Family ke liye", "Budget lagbhag kitna hai?", ""),
            ("10 se 15 lakh", SEATS, "Family ke liye 10 se 15 lakh budget mein kaun si Toyota car sahi rahegi?"),
            ("5-seater", FUEL, "Family ke liye 10 se 15 lakh budget mein 5-seater Toyota options kaun si hain?"),
            ("petrol", "", "Family ke liye 10 se 15 lakh mein 5-seater petrol car kaun si hai?"))

    def tool(self, s, q, **kw):
        out = []
        h = app.Handler.__new__(app.Handler)
        h.server = type("Srv", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        h._json = lambda code, obj: out.append(obj)
        h._rt_kb = lambda q, **k: "KB"
        with contextlib.redirect_stdout(io.StringIO()):
            h._rt_tool({"session_id": s.id, "name": "toyota_answer", "arguments": {"question": q}, **kw})
        return out[0]

    def nav(self, s, q):
        h = app.Handler.__new__(app.Handler)
        h.server = type("Srv", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        hit = [{"score": 0.9, "url": "https://www.galaxytoyota.in/blog/is-the-toyota-vellfire-suitable-for-family-travel", "title": "Is the Toyota Vellfire suitable for family travel?", "page_type": "blog", "heading": "", "text": q}]
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(app, "retrieve", lambda *a, **k: hit):
            return h._rt_nav(s, q)

    def test_the_real_call(self):
        for early in (False, True):                       # the tool call after / before the customer's transcript
            with self.subTest(early=early):
                s = self.session()
                for said, want, tool in self.TALK:
                    if early and tool:
                        a = self.tool(s, tool)["say"]
                    s.transcript.append({"role": "user", "text": said})
                    page = self.nav(s, said)
                    self.assertIn((page or {}).get("path"), (None, "/toyota-cars"), said)
                    if tool and not early:
                        a = self.tool(s, tool)["say"]
                    if not tool:
                        a = want                          # she asked by herself, no tool call
                    elif early:                           # the late caption agrees: nothing is said again
                        self.assertEqual(self.tool(s, tool, heard=said, recheck=True)["corrected"], "")
                    if want:
                        self.assertEqual(a, want)
                    s.transcript.append({"role": "assistant", "text": a})
                self.assertEqual(set(self.named(a)), {"taisor", "hyryder"})

    def test_a_wrong_rewriting_is_corrected_by_the_caption(self):
        s = self.session(("user", "nayi car leni hai"), ("assistant", NEED))
        self.assertEqual(self.tool(s, "family ke liye 7-seater CNG 12 lakh tak")["answer"][:9], "Aapke liy")   # the model made that up
        o = self.tool(s, "family ke liye 7-seater CNG 12 lakh tak", heard="family ke liye", recheck=True)
        self.assertEqual(o["answer"], BUDGET)
        self.assertTrue(o["corrected"])

    def test_other_talk_is_left_alone(self):
        s = self.session(("user", "nayi car leni hai"), ("assistant", NEED), ("user", "Fortuner ki price kya hai"))
        self.assertIn("Fortuner", self.tool(s, "Fortuner ki price kya hai")["answer"])
        s = self.session(("user", "nayi car leni hai"), ("assistant", NEED), ("user", "car ki servicing karwani hai"))
        self.assertIn("service", self.tool(s, "car ki servicing karwani hai")["answer"])
        self.assertIsNone(T.need_replay(s.transcript)[0])
        self.assertEqual(T.need_replay([{"role": "user", "text": "family ke liye"}]), (None, False))
        s = self.session(("user", "nayi car leni hai"), ("assistant", NEED), ("user", "haan"))
        self.assertEqual(self.tool(s, "haan")["answer"], NEED)

    def test_english(self):
        s = self.session(("user", "I want to buy a new car"), ("assistant", "Is it for yourself or your family?"), ("user", "for my family"))
        self.assertEqual(self.tool(s, "Which Toyota car is good for a family?")["answer"], "What's your rough budget?")
        s.transcript += [{"role": "assistant", "text": "What's your rough budget?"}, {"role": "user", "text": "around 15 lakh"}]
        self.assertEqual(self.tool(s, "Best family Toyota around 15 lakh")["answer"], "Would you like a 5-seater or a 7-seater?")


class Page(Base):
    def test_page_of_a_wish(self):
        h = app.Handler.__new__(app.Handler)
        h.server = type("Srv", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        for q in ("new car lena h", "Ne car lena h", "Kon kon sa car h apke pass", "Kon kon car h jaise glanza innova kon kon sa h"):
            s = self.session()
            s.rt_car = ["hycross"]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(h._rt_nav(s, q)["path"], "/toyota-cars", q)


if __name__ == "__main__":
    unittest.main()
