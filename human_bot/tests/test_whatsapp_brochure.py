"""Brochure on WhatsApp (owner 2026-12-04): click-to-chat button + PDF link, and the automatic send after the
customer's confirmed number (llm/whatsapp_send.py). No network: the provider's HTTP call is stubbed.

    python -m pytest human_bot/tests/test_whatsapp_brochure.py -q
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

from llm import toyota as T  # noqa: E402
from llm import whatsapp_send as W  # noqa: E402

WA_KEYS = ("WA_PROVIDER", "WA_TOKEN", "WA_PHONE_NUMBER_ID", "WA_TEMPLATE_NAME", "WA_TEMPLATE_LANG", "WA_TEMPLATE_BODY",
           "WA_WEBHOOK_URL", "WA_API_KEY", "WA_API_KEY_HEADER", "WA_GRAPH_VERSION")


class FakeSession:
    def __init__(self):
        self.transcript = []
        self.id = "test-wa"


class Base(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        T.LEADS = d / "leads.jsonl"
        W.OUTBOX = d / "outbox.jsonl"
        self._env = {k: os.environ.pop(k, None) for k in WA_KEYS}
        os.environ["WA_PROVIDER"] = "dry"
        self.calls = []
        self._post = W._post
        W._post = lambda url, body, headers: (_ for _ in ()).throw(AssertionError("network in a dry test"))

    def tearDown(self):
        W._post = self._post
        for k in WA_KEYS:
            os.environ.pop(k, None)
            if self._env[k] is not None:
                os.environ[k] = self._env[k]

    def converse(self, lines, en=False, s=None):
        s, out = s or FakeSession(), []
        for u in lines:
            r = T.turn(s, u, en, {})
            out.append(r)
            s.transcript += [{"role": "user", "text": u}, {"role": "assistant", "text": r.line if r else ""}]
        return s, out

    def leads(self):
        return [json.loads(l) for l in T.LEADS.read_text(encoding="utf-8").splitlines()] if T.LEADS.exists() else []

    def outbox(self):
        return [json.loads(l) for l in W.OUTBOX.read_text(encoding="utf-8").splitlines()] if W.OUTBOX.exists() else []

    def live_meta(self, status=200, body='{"messages":[{"id":"wamid.X"}]}'):
        os.environ.update({"WA_PROVIDER": "meta", "WA_TOKEN": "SECRET-TOKEN-123", "WA_PHONE_NUMBER_ID": "111222333",
                           "WA_TEMPLATE_NAME": "brochure_send", "WA_TEMPLATE_LANG": "en"})

        def post(url, body_, headers):
            self.calls.append((url, body_, headers))
            return status, body
        W._post = post


class Detection(Base):
    POSITIVE = ["Fortuner ka brochure chahiye", "broucher milega", "brosher chahiye", "brochur bhejo", "broshar do",
                "ब्रोशर भेज दो", "ब्रोचर चाहिए", "catalogue dikhao", "catalog bhejo", "कैटलॉग", "pdf bhejo", "details bhej do",
                "detail send karo", "poori jaankari bhejo", "specs bhejo", "specification bhej do", "features list bhejo",
                "price list bhejo", "rate list bhej do", "whatsapp par details bhej do", "whatsapp par brochure bhej do",
                "model ki info bhejo", "mujhe Hycross ke baare mein sab kuch bhejo", "photos aur details bhejo",
                "variants ki list bhejo", "kuch bhejo padhne ke liye", "send me the details", "send me the brochure",
                "send me the spec sheet"]
    NEGATIVE = ["service ka bill bhejo", "invoice bhej do", "booking confirmation bhejo", "location bhejo",
                "showroom ka address bhejo", "Fortuner ki price kya hai", "whatsapp number kya hai",
                "service details bhejo", "test drive book karni hai", "Glanza ke features kya hain",
                "insurance policy ki pdf bhejo"]

    def test_positives(self):
        for q in self.POSITIVE:
            with self.subTest(q=q):
                self.assertTrue(T.is_brochure_ask(q))
                self.assertTrue(T.turn(FakeSession(), q, False, {}).kind.startswith("brochure"))

    def test_negatives(self):
        for q in self.NEGATIVE:
            with self.subTest(q=q):
                self.assertFalse(T.is_brochure_ask(q))
                r = T.turn(FakeSession(), q, False, {})
                self.assertFalse(r and r.kind.startswith("brochure"))
        self.assertEqual(T.turn(FakeSession(), "location bhejo", False, {}).kind, "location")

    def test_model_spellings(self):
        for q, k in [("high rider ka brochure", "hyryder"), ("hybrider brochure", "hyryder"), ("icross ki details bhejo", "hycross"),
                     ("crysta brochure", "crysta"), ("fortuner ka pdf", "fortuner"), ("legender ka catalog", "legender")]:
            with self.subTest(q=q):
                r = T.turn(FakeSession(), q, False, {})
                self.assertEqual(r.kind, "brochure")
                self.assertIn(T.short_name(k), r.line)


class ClickToChat(Base):
    def test_model_brochure_has_whatsapp_button_and_pdf(self):
        r = T.turn(FakeSession(), "Fortuner ka brochure chahiye", False, {})
        self.assertEqual(r.kind, "brochure")
        wa, pdf = r.actions[0], r.actions[1]
        self.assertEqual(wa["label"], "📄 WhatsApp par brochure paayein")
        u = urlparse(wa["href"])
        self.assertEqual((u.netloc, u.path), ("wa.me", "/918796618734"))   # owner 2026-12-07: brochure number
        self.assertEqual(unquote(parse_qs(u.query)["text"][0]), "Hi, please send me the Toyota Fortuner brochure.")
        self.assertTrue(wa["alt"].startswith("https://api.whatsapp.com/send?phone=918796618734&text="))
        self.assertEqual(pdf["href"], "https://www.galaxytoyota.in/assets/brochure/toyota-fortuner.pdf")
        self.assertIn("WhatsApp", r.line)
        self.assertIn("number", r.line)
        self.assertNotIn("bhej diya", r.line)

    def test_every_model_but_ebella_has_a_pdf(self):
        for k in T.data().by_key:
            with self.subTest(k=k):
                if k == "ebella":
                    self.assertIsNone(T.brochure_pdf(k))
                else:
                    self.assertTrue(T.brochure_pdf(k)["url"].startswith("https://www.galaxytoyota.in/"))
        r = T.turn(FakeSession(), "Ebella ka brochure", False, {})
        self.assertEqual(len(r.actions), 1)
        self.assertIn("website par nahi", r.line)

    def test_no_model_asks_which(self):
        s, out = self.converse(["brochure bhejo", "Hycross"])
        self.assertEqual(out[0].kind, "brochure_which")
        self.assertIn("Kaunse model", out[0].line)
        self.assertEqual(out[1].kind, "brochure")
        self.assertIn("innova-hycross.pdf", out[1].actions[1]["href"])

    def test_english(self):
        r = T.turn(FakeSession(), "send me the Camry brochure", True, {})
        self.assertIn("Camry", r.line)
        self.assertIn("WhatsApp", r.line)

    def test_last_model_is_used(self):
        s, out = self.converse(["Fortuner ki price kya hai?", "brochure bhej do"])
        self.assertEqual(out[1].kind, "brochure")
        self.assertIn("Fortuner", out[1].line)


class AutoSend(Base):
    def test_dry_run_number_readback_confirm_logs_and_files(self):
        s, out = self.converse(["Fortuner ka brochure chahiye", "9876543210"])
        self.assertEqual(out[1].kind, "brochure_confirm")
        self.assertIn("98765 43210", out[1].line)
        self.assertIn("bhej doon", out[1].line)
        self.assertEqual(self.outbox(), [])                  # nothing before the customer's yes
        out += self.converse(["haan"], s=s)[1]
        self.assertEqual(out[2].kind, "brochure_filed")
        self.assertIn("team", out[2].line)
        self.assertNotIn("bhej diya", out[2].line)           # a dry run is not a send
        ob = self.outbox()
        self.assertEqual(len(ob), 1)
        self.assertEqual((ob[0]["provider"], ob[0]["to"], ob[0]["ok"]), ("dry", "919876543210", False))
        self.assertIn("would_send", ob[0])
        lead = self.leads()[-1]
        self.assertEqual((lead["type"], lead["model"], lead["phone"]), ("brochure", "Toyota Fortuner", "9876543210"))
        self.assertEqual(lead["whatsapp"], "dry_run")

    def test_no_means_no_send(self):
        s, out = self.converse(["Fortuner ka brochure chahiye", "9876543210", "nahi"])
        self.assertEqual(out[2].kind, "brochure_fix")
        self.assertEqual(self.outbox(), [])
        self.assertEqual(self.leads(), [])
        s, out = self.converse(["9811122233", "haan"], s=s)
        self.assertIn("98111 22233", out[0].line)
        self.assertEqual(self.outbox()[-1]["to"], "919811122233")

    def test_yes_then_number(self):
        s, out = self.converse(["Glanza brochure", "haan bhej do", "mera number 98123 45678 hai", "ji haan"])
        self.assertEqual(out[1].kind, "brochure_phone")
        self.assertEqual(out[2].kind, "brochure_confirm")
        self.assertEqual(out[3].kind, "brochure_filed")
        self.assertEqual(self.leads()[-1]["model"], "Toyota Glanza")

    def test_number_in_the_ask(self):
        s, out = self.converse(["Hycross ka brochure 9876543210 par whatsapp kar do", "yes"])
        self.assertEqual(out[0].kind, "brochure_confirm")
        self.assertEqual(out[1].kind, "brochure_filed")

    def test_other_question_drops_the_offer(self):
        s, out = self.converse(["Fortuner ka brochure chahiye", "showroom kahan hai"])
        self.assertEqual(out[1].kind, "location")
        self.assertEqual(self.outbox(), [])

    def test_meta_success_says_sent_and_hides_token(self):
        self.live_meta()
        s, out = self.converse(["Fortuner ka brochure chahiye", "9876543210", "haan"])
        self.assertIn("seedha aapke WhatsApp", out[0].line)
        self.assertEqual(out[2].kind, "brochure_sent")
        self.assertIn("bhej diya hai", out[2].line)
        url, body, headers = self.calls[0]
        self.assertEqual(url, "https://graph.facebook.com/v21.0/111222333/messages")
        self.assertEqual(headers["Authorization"], "Bearer SECRET-TOKEN-123")
        self.assertEqual(body["to"], "919876543210")
        self.assertEqual(body["type"], "template")
        self.assertEqual(body["template"]["name"], "brochure_send")
        doc = body["template"]["components"][0]["parameters"][0]
        self.assertEqual(doc["type"], "document")
        self.assertEqual(doc["document"]["link"], "https://www.galaxytoyota.in/assets/brochure/toyota-fortuner.pdf")
        self.assertEqual(body["template"]["components"][1]["parameters"][0]["text"], "Toyota Fortuner")
        self.assertNotIn("SECRET-TOKEN", W.OUTBOX.read_text(encoding="utf-8"))
        self.assertNotIn("SECRET-TOKEN", T.LEADS.read_text(encoding="utf-8"))
        self.assertEqual(self.leads()[-1]["whatsapp"], "sent")
        # once per model and number per session
        out2 = self.converse(["Fortuner ka brochure whatsapp par bhej do", "haan"], s=s)[1]
        self.assertEqual(out2[-1].kind, "brochure_already_sent")
        self.assertEqual(len(self.calls), 1)

    def test_meta_failure_falls_back_to_team(self):
        self.live_meta(status=400, body='{"error":{"code":132001,"message":"Template name does not exist"}}')
        s, out = self.converse(["Camry brochure", "9876543210", "haan"])
        self.assertEqual(out[2].kind, "brochure_filed")
        self.assertIn("team", out[2].line)
        self.assertEqual(self.leads()[-1]["whatsapp"], "not_sent")
        self.assertIn("132001", self.outbox()[-1]["error"])

    def test_meta_missing_settings_is_not_live(self):
        os.environ.update({"WA_PROVIDER": "meta", "WA_TOKEN": "x"})
        self.assertFalse(W.live())
        self.assertEqual(set(W.missing()), {"WA_PHONE_NUMBER_ID", "WA_TEMPLATE_NAME"})
        r = W.send_brochure("9876543210", "Toyota Glanza", "https://x/y.pdf", "a.pdf")
        self.assertFalse(r.ok)

    def test_webhook_payload(self):
        os.environ.update({"WA_PROVIDER": "webhook", "WA_WEBHOOK_URL": "https://bsp.example/send", "WA_API_KEY": "K1"})
        W._post = lambda url, body, headers: (self.calls.append((url, body, headers)) or (202, "{}"))
        r = W.send_brochure("+91 98765 43210", "Toyota Glanza", "https://x/glanza.pdf", "Glanza.pdf", "Ravi")
        self.assertTrue(r.ok)
        url, body, headers = self.calls[0]
        self.assertEqual(body, {"phone": "919876543210", "model": "Toyota Glanza", "brochure_url": "https://x/glanza.pdf",
                                "filename": "Glanza.pdf", "name": "Ravi", "source": "galaxy-toyota-bot"})
        self.assertEqual(headers["Authorization"], "Bearer K1")

    def test_bad_number_never_sent(self):
        self.live_meta()
        self.assertEqual(W.wa_number("12345"), "")
        self.assertEqual(W.wa_number("09876543210"), "919876543210")
        r = W.send_brochure("5876543210", "Toyota Glanza", "https://x/y.pdf")
        self.assertFalse(r.ok)
        self.assertEqual(self.calls, [])


class Server(unittest.TestCase):
    """The card gets the buttons as an SSE "actions" event."""

    def test_actions_event(self):
        import app  # noqa: PLC0415
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"
        s = app.new_session(None, app.PERSONAS["galaxy-toyota"])
        app.SESSIONS[s.id] = s
        events = []
        h = app.Handler.__new__(app.Handler)
        h._sse_start = lambda: None
        h._sse = lambda ev, data: events.append((ev, data))
        h._json = lambda code, obj: events.append(("json", obj))
        old = (app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts)
        app.prefetch_tts = lambda *a, **k: None
        app.stream_reply = lambda messages, fallback=None, deadline=None: iter(["MODEL."])
        app.Session.knowledge = lambda self_, q: ("", [])
        app.fastpath.get = lambda: None
        app.STORE = None
        try:
            h._chat({"session_id": s.id, "text": "Fortuner ka brochure chahiye"})
        finally:
            app.stream_reply, app.Session.knowledge, app.fastpath.get, app.STORE, app.prefetch_tts = old
        acts = [d for ev, d in events if ev == "actions"]
        self.assertEqual(len(acts), 1)
        hrefs = [a["href"] for a in acts[0]["items"]]
        self.assertTrue(hrefs[0].startswith("https://wa.me/918796618734?text="))
        self.assertIn("https://www.galaxytoyota.in/assets/brochure/toyota-fortuner.pdf", hrefs)
        final = [d for ev, d in events if ev == "final"][-1]["text"]
        self.assertIn("WhatsApp", final)


if __name__ == "__main__":
    unittest.main()
