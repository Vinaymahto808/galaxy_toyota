"""Request forms beside the card (llm/popup.py, owner 2026-12-16)."""
import json
import threading
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from llm import popup, toyota


class S:
    def __init__(self):
        self.id, self.transcript, self.language = "t", [], "hinglish"


def args(**k):
    """What the model passes to book_request, as server/app.py hands it on."""
    return {"flow": "test_drive", "model": None, "phone": "9876543210", "name": "Rahul Sharma", "showroom": "", "itype": "", "service": None, "when": "",
            "reg": "", "lead_extra": {"via": "realtime"}, **k}


ASKS = {
    "car": ["mujhe gaadi leni hai", "humko koi gaadi lena hai", "Fortuner leni hai", "test drive book karni hai", "I want to buy a car",
            "हमको गाड़ी लेना है", "मुझे फॉर्च्यूनर लेनी है", "टेस्ट ड्राइव बुक करनी है"],
    "service": ["hamko service karana hai", "car service book karni hai", "सर्विस कराना है", "denting painting karwani hai"],
    "insurance": ["insurance karwana hai", "insurance renew karna hai", "insurance ke baare mein batao", "इंश्योरेंस कराना है"],
    "": ["Fortuner ki price kya hai", "kaunsi car lein?", "gaadi nahi leni", "test drive nahi chahiye", "Glanza ka brochure chahiye", "NCB kya hota hai",
         "gaadi le li thi", "on road price mein insurance include hai?", "service centre kahan hai", "purani gaadi bechni hai", "thank you"],
}


class Popup(unittest.TestCase):
    def test_which_form(self):
        for kind, qs in ASKS.items():
            for q in qs:
                with self.subTest(q=q):
                    self.assertEqual(popup.detect(q), kind)

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(toyota, "LEADS", Path(d.name) / "l.jsonl")
        p.start()
        self.addCleanup(p.stop)
        w = mock.patch.object(popup, "WAIT_S", 0.6)
        w.start()
        self.addCleanup(w.stop)

    def leads(self):
        return [json.loads(x) for x in toyota.LEADS.read_text(encoding="utf-8").splitlines()] if toyota.LEADS.exists() else []

    def talk(self, s, *qs, up="", rt=True):
        """Customer turns as the voice call posts them: /rt/turn, then /popup."""
        o = {}
        for q in qs:
            s.transcript.append({"role": "user", "text": q})
            o = popup.turn(s, q, up, rt=rt)
        return o

    def neha(self, s, *lines):
        s.transcript += [{"role": "assistant", "text": x} for x in lines]

    def booking(self, *qs):
        s = S()
        self.addCleanup(lambda: popup._unshow(s))
        self.assertEqual(self.talk(s, *(qs or ("mujhe Fortuner leni hai", "mera naam Rahul Sharma hai", "number 9876543210", "Dwarka"))), {})
        return s

    def refused(self, s, reason, **a):
        out, rec = popup.request(s, args(**a))
        self.assertEqual((rec, out["ok"], out["form_opened"], out["reason"], "open" in out, getattr(s, "popup_shown", "")), (None, False, False, reason, False, ""))
        return out

    def opened(self, *qs, **a):
        """A voice call up to the customer's yes to the read-back: the form is on the screen."""
        s = self.booking(*qs)
        self.neha(s, self.refused(s, "not_read_back", **a)["say"])
        s.transcript.append({"role": "user", "text": "haan sahi hai"})
        out, rec = popup.request(s, args(**a))
        self.assertIsNone(rec)
        self.assertTrue(out["form_opened"], out)
        return s, out

    # ---- the gate (owner 2026-12-16): read back -> "Kya ye details sahi hain?" -> yes -> only then the form
    def test_gate_too_early_gets_the_line_to_say(self):
        s = self.booking()
        self.neha(s, "Dhanyavaad Rahul ji.")
        out = self.refused(s, "not_read_back")
        self.assertEqual(out["say"], "Rahul Sharma ji, nayi Fortuner, Dwarka showroom, mobile number 98765 43210. Kya ye details sahi hain?")
        self.neha(s, out["say"])
        self.refused(s, "no_answer_yet")                                            # she calls again without waiting for the answer
        self.assertIn("prefill", self.talk(s, "haan")["open"])                       # the yes alone opens it, also when the model forgets its tool
        self.assertEqual(self.leads(), [])

    def test_gate_missing_details(self):
        for qs, a, first in ((("mujhe Fortuner leni hai",), dict(name="", phone=""), "name"), (("gaadi leni hai", "Dwarka"), {}, "model"),
                             (("Fortuner leni hai",), {}, "showroom"), (("Fortuner leni hai", "Dwarka"), dict(phone=""), "phone"),
                             (("insurance karwana hai", "Glanza hai"), dict(flow="insurance"), "itype"), (("car service book karni hai", "Okhla"), dict(flow="service"), "service")):
            s = self.booking(*qs)
            for _ in range(2):                                                      # not once only, as before
                out = self.refused(s, "missing_details", **a)
                self.assertEqual(out["missing"][0], first, qs)
                self.assertIn("Ask only for the " + {"service": "kind of service"}.get(first, popup.LABEL[first]), out["error"])

    def test_gate_yes_to_something_else(self):
        s = self.booking()
        self.neha(s, "Rahul Sharma ji, nayi Fortuner, Dwarka showroom, mobile number 98765 43210. Kya main offers bhi bataun?")
        self.assertEqual(self.talk(s, "haan"), {})
        self.refused(s, "not_read_back")
        self.neha(s, "Kya ye details sahi hain?")                                   # the question without the details
        self.assertEqual(self.talk(s, "ok"), {})
        self.refused(s, "not_read_back")
        self.neha(s, self.refused(s, "not_read_back")["say"], "Aur Fortuner ka mileage bhi bataun?")
        self.assertEqual(self.talk(s, "haan"), {})                                  # the yes belongs to the last question
        self.refused(s, "not_read_back")

    def test_gate_only_a_clear_yes(self):
        for q in ("haan lekin number galat hai", "nahi", "hmm", "haan price kya hai?", "ek minute ruko", "haan number 9876543211 hai", "haan Okhla showroom"):
            s = self.booking()
            self.neha(s, self.refused(s, "not_read_back")["say"])
            self.assertEqual(self.talk(s, q), {}, q)
            self.assertFalse(popup.request(s, args())[0]["ok"], q)
        for q in ("haan", "ji sahi hai", "sab sahi hai", "yes correct", "theek hai kar do", "हाँ सही है", "haan booking kar do"):
            s = self.booking()
            self.neha(s, self.refused(s, "not_read_back")["say"], "Ji.")
            self.assertIn("open", self.talk(s, q), q)

    def test_gate_one_wrong_value(self):
        s = self.booking("budget 45 lakh hai, Fortuner ki test drive karni hai", "naam Rahul Sharma", "number 9876543211", "Dwarka", "kal subah")
        say = self.refused(s, "not_read_back", phone="9876543211", flow="test_drive")["say"]
        self.assertEqual(say, "Rahul Sharma ji, Fortuner ki test drive, Dwarka showroom, kal subah, budget 45 lakh, mobile number 98765 43211. Kya ye details sahi hain?")
        self.neha(s, say)
        self.assertEqual(self.talk(s, "nahi, number galat hai"), {})
        out = self.refused(s, "missing_details", phone="9876543211")                # the model still has the old number
        self.assertEqual(out["missing"], ["phone"])
        self.neha(s, "Sahi mobile number bata dijiye?")
        self.talk(s, "9876543210")
        out = self.refused(s, "not_read_back", phone="9876543211")                  # a changed value: a new read-back, all the others kept
        self.assertEqual(out["say"], say.replace("98765 43211", "98765 43210"))
        self.neha(s, out["say"])
        pre = self.talk(s, "haan ab sahi hai")["open"]["prefill"]
        self.assertEqual(pre, {"name": "Rahul Sharma", "phone": "9876543210", "model": "Fortuner", "place": "Dwarka", "want": "test_drive", "when": "kal subah", "budget": "45 lakh"})
        v, e = popup.check({**pre, "kind": "car"})
        popup.file(s, v)
        r = self.leads()[0]
        self.assertEqual((e, len(self.leads()), r["phone"], r["when"], r["budget"]), ({}, 1, "9876543210", "kal subah", "45 lakh"))

    def test_gate_other_corrections(self):
        for said, key, value in (("naam galat hai, mera naam Rakesh Verma hai", "name", "Rakesh Verma"), ("nahi, Moti Nagar showroom", "place", "Moti Nagar"),
                                 ("gaadi galat hai, Innova Hycross chahiye", "model", "Innova Hycross")):
            s = self.booking()
            self.neha(s, self.refused(s, "not_read_back")["say"])
            self.assertEqual(self.talk(s, said), {})
            self.neha(s, self.refused(s, "not_read_back")["say"])
            want = {"name": "Rahul Sharma", "phone": "9876543210", "model": "Fortuner", "place": "Dwarka", "want": "buy", key: value}
            self.assertEqual(self.talk(s, "haan")["open"]["prefill"], want, said)

    def test_gate_cut_short(self):
        s = self.booking()
        self.neha(s, self.refused(s, "not_read_back")["say"])
        self.assertEqual(popup.turn(s, "haan", rt=True, cut=True), {})
        s.transcript.append({"role": "user", "text": "haan", "cut": True})
        self.refused(s, "read_back_interrupted")

    def test_gate_is_per_conversation(self):
        a, b = self.booking(), self.booking()
        self.neha(a, self.refused(a, "not_read_back")["say"])
        self.talk(b, "haan")
        self.refused(b, "not_read_back")
        self.assertIn("open", self.talk(a, "haan"))

    def test_gate_tool_before_the_transcript(self):
        """The model answers the voice; the words reach the server a moment later, and both open one form."""
        s = self.booking()
        self.neha(s, self.refused(s, "not_read_back")["say"])
        threading.Timer(0.3, lambda: s.transcript.append({"role": "user", "text": "haan booking kar do"})).start()
        out, _ = popup.request(s, args())
        self.assertTrue(out["form_opened"])
        self.assertEqual(popup.turn(s, "haan booking kar do", "car", rt=True), {"fill": {}})      # the same words: no second form, no lead
        self.assertEqual(popup.request(s, args())[0]["open"]["prefill"], out["open"]["prefill"])
        self.assertEqual(self.leads(), [])

    def test_gate_no_way_round_with_a_call_back(self):
        s = self.booking("Fortuner leni hai", "Dwarka")
        self.refused(s, "not_read_back", flow="callback")
        s = self.booking("Fortuner leni hai", "bas mujhe call karwa do")
        st = args(flow="callback")
        self.assertEqual((popup.request(s, st), st["flow"]), ((None, None), "callback"))

    def test_gate_hindi_script(self):
        s = self.booking()
        self.neha(s, "राहुल शर्मा जी, नई Fortuner, Dwarka showroom, नंबर ९८७६५ ४३२१०। क्या ये details सही हैं?")
        self.assertIn("open", self.talk(s, "हाँ"))

    def test_reconnected_call_knows_the_booking(self):
        s = self.booking("Fortuner leni hai", "naam Rahul Sharma", "number 9876543210")
        d = popup.draft(s)
        for x in ("Rahul Sharma", "9876543210", "Fortuner"):
            self.assertIn(x, d)
        self.assertEqual(popup.draft(S()), "")
        s, _ = self.opened()
        self.assertIn("on the customer's screen", popup.draft(s))

    def test_chained_card_with_the_hook(self):
        """llm/toyota._filed calling popup.hold first (the hook is not in toyota.py yet): typed chat goes the same way."""
        real = toyota._filed
        def filed(s, st, en):
            h = popup.hold(s, st, en)
            return toyota.Reply(*h) if h else real(s, st, en)
        with mock.patch.object(toyota, "_filed", filed):
            s, lines = S(), []
            self.addCleanup(lambda: popup._unshow(s))
            def say(q):
                s.transcript.append({"role": "user", "text": q})
                r = toyota.turn(s, q, False, {})
                o = popup.turn(s, q, getattr(s, "popup_shown", ""))
                s.transcript.append({"role": "assistant", "text": r.line})
                lines.append((r.kind, r.line))
                return o
            say("mera naam Rahul Sharma hai, number 9876543210, mujhe Glanza leni hai")
            say("booking kar do")                                                   # filed without a read-back before
            say("Dwarka")
            self.assertEqual((self.leads(), lines[-1][0]), ([], "new_car_confirm"))
            self.assertIn("Kya ye details sahi hain?", lines[-1][1])
            self.assertEqual(popup.turn(s, "", wait="car"), {})
            say("haan")
            self.assertEqual((self.leads(), lines[-1][0]), ([], "new_car_form"))
            self.assertEqual(popup.turn(s, "", wait="car")["open"]["prefill"], {"name": "Rahul Sharma", "phone": "9876543210", "model": "Glanza", "place": "Dwarka", "want": "buy"})
            say("booking kar do")
            self.assertEqual((len(self.leads()), lines[-1][0]), (1, "new_car_filed"))
            popup.settle(s)
            self.assertEqual(len(self.leads()), 1)

    def test_intent_opens_nothing(self):
        for q, kind in (("mujhe gaadi leni hai", "car"), ("car service book karni hai", "service"), ("insurance renew karna hai", "insurance"),
                        ("Fortuner ki test drive book karni hai Dwarka mein, naam Rahul Sharma, number 9876543210", "car")):
            s = S()
            self.assertEqual(popup.turn(s, q, rt=True), {}, q)
            self.assertEqual((s.popup_open, getattr(s, "popup_shown", "")), (kind, ""))
            self.assertEqual(popup.turn(S(), q), {"wait": kind})

    def test_details_over_several_turns_then_the_filled_form(self):
        s, out = self.opened()
        self.assertEqual(out["open"]["prefill"], {"name": "Rahul Sharma", "phone": "9876543210", "model": "Fortuner", "place": "Dwarka", "want": "buy"})
        self.assertEqual((out["ok"], out["form_opened"], out["open"]["kind"], self.leads()), (True, True, "car", []))
        self.assertIn("Dwarka", out["open"]["options"]["place"])
        json.dumps(out)
        self.assertEqual(popup.turn(s, "nahi, Innova Hycross chahiye", "car", rt=True), {"fill": {"model": "Innova Hycross"}})

    def test_service_and_insurance_forms(self):
        _, out = self.opened("car service book karni hai", "periodic service", "naam Rahul Sharma", "Okhla", flow="service", service=("periodic service",))
        self.assertEqual(out["open"]["prefill"], {"name": "Rahul Sharma", "phone": "9876543210", "service": "Scheduled Maintenance", "place": "Okhla"})
        _, out = self.opened("hello", flow="insurance", itype="renewal of policy", model="glanza")      # the words named no form: the model's details, read back
        self.assertEqual(out["open"]["prefill"], {"name": "Rahul Sharma", "phone": "9876543210", "model": "Glanza", "itype": "Renewal"})

    def test_button_files_once(self):
        s, out = self.opened()
        v, e = popup.check({**out["open"]["prefill"], "kind": "car"})
        self.assertEqual(e, {})
        popup.file(s, v); popup.file(s, v)
        self.assertIsNone(popup.settle(s))                                         # /end after it
        self.assertEqual([(r["type"], r["via"]) for r in self.leads()], [("new_car", "popup_form")])

    def test_voice_files_once(self):
        s, _ = self.opened()
        o = self.talk(s, "haan bhej do", up="car")
        self.assertEqual((o["done"], o["number"]), (True, "9876543210"))
        out, rec = popup.request(s, args())                                        # the model calls its tool for the same words
        self.assertEqual((out, rec["via"]), (None, "popup_voice"))
        self.assertEqual(popup.request(s, args(flow="callback"))[1], rec)
        self.assertEqual(popup.turn(s, "haan bhej do", "car", rt=True), {"done": True})
        self.assertEqual(len(self.leads()), 1)
        s, _ = self.opened()                                                       # the other way round
        self.assertTrue(popup.request(s, args())[0]["form_opened"])                # called again, but nobody said to send it
        s.transcript.append({"role": "user", "text": "submit kar do"})
        self.assertEqual(popup.request(s, args())[1]["via"], "realtime")
        self.assertEqual(popup.turn(s, "submit kar do", "car", rt=True), {"done": True})
        self.assertEqual(popup.turn(s, "test drive book kar do", "", rt=True), {})
        self.assertIsNone(popup.settle(s))
        self.assertEqual(len(self.leads()), 2)

    def test_nobody_presses_it(self):
        with mock.patch.object(popup, "AUTO_S", 0.5):
            s, _ = self.opened()
            time.sleep(0.3)
            popup.turn(s, "", "car", {"name": "Rahul Verma", "phone": "9876543210", "want": "test_drive"})      # a change: the clock starts again
            time.sleep(0.3)
            self.assertEqual(self.leads(), [])
            time.sleep(0.6)
        self.assertEqual([(r["type"], r["name"], r["via"]) for r in self.leads()], [("test_drive", "Rahul Verma", "popup_auto")])
        self.assertEqual(popup.turn(s, "", "car"), {"done": True})
        v, _ = popup.check({"kind": "car", "name": "Rahul Verma", "phone": "9876543210", "model": "Fortuner", "place": "Dwarka"})
        s.filed_recent = {k: (t - 999, r) for k, (t, r) in s.filed_recent.items()}   # toyota._file's own guard is over
        popup.file(s, v); popup.settle(s)
        self.assertEqual(len(self.leads()), 1)

    def test_call_ends(self):
        s, _ = self.opened()
        self.assertEqual(popup.settle(s)["via"], "popup_auto")
        self.assertIsNone(popup.settle(s))
        self.assertEqual((len(self.leads()), s.popup_timer), (1, None))
        s = S(); self.talk(s, "mujhe Fortuner leni hai", "number 9876543210")      # never confirmed
        self.assertIsNone(popup.settle(s))
        self.assertEqual(len(self.leads()), 1)

    def test_cross_or_cancel_files_nothing(self):
        with mock.patch.object(popup, "AUTO_S", 0.2):
            a, _ = self.opened()
            popup.turn(a, "", closed="car")
            b, _ = self.opened()
            self.assertEqual(popup.turn(b, "cancel kar do", "car", rt=True), {"close": True})
            time.sleep(0.4)
            popup.settle(a); popup.settle(b)
        self.assertEqual(self.leads(), [])

    def test_a_second_request_files_the_first(self):
        s, _ = self.opened()
        self.assertEqual(popup.turn(s, "insurance renew karna hai", "car", rt=True), {})
        s.transcript.append({"role": "user", "text": "insurance renew karna hai"})
        a = dict(flow="insurance", itype="renewal", model="glanza")
        self.neha(s, popup.request(s, args(**a))[0]["say"])
        s.transcript.append({"role": "user", "text": "haan"})
        self.assertEqual(popup.request(s, args(**a))[0]["open"]["kind"], "insurance")
        self.assertEqual([r["type"] for r in self.leads()], ["new_car"])
        popup.settle(s)
        self.assertEqual([r["type"] for r in self.leads()], ["new_car", "insurance"])

    def test_chained_card_files_by_itself(self):
        s, o = S(), {}
        for q in ("mera naam Rahul Sharma hai, number 9876543210, mujhe Glanza leni hai", "Dwarka", "haan"):
            o = popup.turn(s, q, "")
            self.assertEqual(o, {"wait": "car"}, q)
            self.assertEqual(popup.turn(s, "", wait="car"), {})                    # nothing on the screen during the questions
            s.transcript.append({"role": "user", "text": q})
            r = toyota.turn(s, q, False, {})
            s.transcript.append({"role": "assistant", "text": r.line})
        self.assertEqual(r.kind, "new_car_form")                                   # her yes opens the form; the lead goes out when it is sent
        self.assertEqual(self.leads(), [])
        o = popup.turn(s, "", wait="car")
        print("CH", o)
        self.assertEqual(o["open"]["prefill"], {"name": "Rahul Sharma", "phone": "9876543210", "model": "Glanza", "place": "Dwarka", "want": "buy"})
        popup.settle(s)
        self.assertEqual(len(self.leads()), 1)

    def test_booking_kar_do_alone_opens_nothing(self):
        s = self.booking("mujhe Fortuner leni hai", "mera naam Rahul Sharma hai aur number 9876543210", "Dwarka", "booking kar do")
        self.refused(s, "not_read_back")
        self.assertEqual(self.leads(), [])

    def test_the_number_she_read_back_counts(self):
        s = self.booking("Fortuner ki test drive chahiye", "naam Rahul Sharma", "number 9876543211", "Dwarka")      # the transcriber misheard a digit
        self.neha(s, "Rahul Sharma ji, Fortuner ki test drive, Dwarka, number 98765 43210. Sab sahi hai?")
        s.transcript.append({"role": "user", "text": "haan"})
        self.assertEqual(popup.request(s, args())[0]["open"]["prefill"]["phone"], "9876543210")

    def test_call_back_files_directly(self):
        s = S()
        self.assertEqual(popup.request(s, args(flow="callback")), (None, None))
        self.talk(s, "insurance ke baare mein batao")
        st = args(flow="callback")
        self.assertEqual((popup.request(s, st), st["flow"], getattr(s, "popup_shown", "")), ((None, None), "callback", ""))

    def test_the_real_call_of_0915(self):
        """Glanza talked about, then the test drive; the model heard "Vineet" and filed before the showroom."""
        s = S()
        s.transcript += [{"role": "user", "text": "Glanza le na."}, {"role": "assistant", "text": "Glanza ka mileage 22.35 hai."}, {"role": "user", "text": "Test drive."}]
        popup.turn(s, "Test drive.", "", rt=True)
        self.assertEqual(popup.values("car", s.popup_st["car"]), {"model": "Glanza", "want": "test_drive"})
        s.transcript.append({"role": "user", "text": "Naam Vinay Kumar, number 9876543210."})
        popup.turn(s, "Naam Vinay Kumar, number 9876543210.", "", rt=True)
        out = self.refused(s, "missing_details", name="Vineet Kumar")
        self.assertEqual(out["missing"], ["showroom"])
        self.talk(s, "Dwarka")
        self.assertEqual(self.refused(s, "not_read_back", name="Vineet Kumar")["say"],
                         "Vinay Kumar ji, Glanza ki test drive, Dwarka showroom, mobile number 98765 43210. Kya ye details sahi hain?")

    def test_what_the_request_is_for(self):
        for q, said, want in (("mujhe Fortuner leni hai", "test_drive", "buy"), ("mujhe Fortuner leni hai", "new_car", "buy"), ("Fortuner ki test drive chahiye", "new_car", "test_drive")):
            _, out = self.opened(q, "naam Rahul Sharma", "Dwarka", flow=said)
            self.assertEqual(out["open"]["prefill"]["want"], want, q)
        s = self.booking("mujhe Fortuner leni hai")
        self.neha(s, "Fortuner ki test drive book kar doon?")
        self.talk(s, "haan")
        self.assertEqual(s.popup_st["car"]["flow"], "test_drive")

    def test_transcriber_echo_opens_nothing(self):
        self.assertEqual(popup.turn(S(), "Okhla mein service, Moti Nagar mein insurance claim, Shalimar showroom, test drive book karni"), {})
        self.assertEqual(popup.turn(S(), "test drive book karni hai"), {"wait": "car"})

    def test_closed_form_stops_the_asking(self):
        s = S()
        toyota.turn(s, "mujhe gaadi leni hai", False, {}); popup.turn(s, "mujhe gaadi leni hai")
        popup.turn(s, "", closed="car")
        self.assertIsNone(toyota.state(s)["flow"])

    def test_check(self):
        good = {"kind": "insurance", "name": "Asha Rani", "phone": "+91 98765 43210", "model": "Glanza", "itype": "Renewal", "reg": "dl 8c ab 1234", "email": ""}
        v, e = popup.check(good)
        self.assertEqual(e, {})
        self.assertEqual((v["phone"], v["reg"]), ("9876543210", "DL8CAB1234"))
        _, e = popup.check({"kind": "service", "name": "1", "phone": "12345", "service": "<b>", "place": "Mumbai"})
        self.assertEqual(set(e), {"name", "phone", "service", "place"})
        self.assertIn("kind", popup.check({"kind": "x"})[1])

    def test_file_once_and_spoken_flow_ends(self):
        s = S()
        toyota.turn(s, "Fortuner ki test drive book karni hai", False, {})
        self.assertEqual(toyota.state(s)["flow"], "test_drive")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(toyota, "LEADS", Path(d) / "l.jsonl"):
            v, e = popup.check({"kind": "car", "name": "Asha", "phone": "9876543210", "model": "Fortuner", "place": "Dwarka"})
            self.assertEqual(e, {})
            popup.file(s, v); rec = popup.file(s, v)
            self.assertEqual(len((Path(d) / "l.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual((rec["type"], rec["model"], rec["showroom"], rec["via"]), ("test_drive", "Toyota Fortuner", "Dwarka", "popup_form"))
        self.assertIsNone(toyota.state(s)["flow"])
        self.assertEqual(popup.turn(s, "", "car"), {"done": True})

    def test_spoken_lines(self):
        self.assertIn("Fortuner", toyota.turn(S(), "mujhe Fortuner leni hai", False, {}).line)
        s = S()
        toyota.turn(s, "hamko service karana hai", False, {})
        self.assertEqual(toyota.turn(s, "insurance renew karna hai DL8CAB1234", False, {}).kind, "insurance_start")
        self.assertEqual(toyota.state(s)["reg"], "DL8CAB1234")


if __name__ == "__main__":
    unittest.main()
