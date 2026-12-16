"""Speech-to-speech card mode (embed.html ?s2s=1, web/s2s.js, /rt/session mode s2s, /rt/tool, /rt/turn), 2026-12-08.

    python -m pytest human_bot/tests/test_s2s.py -q

The OpenAI call is stubbed: no network. Checks that the real key never reaches the browser, that the tools answer from
llm/toyota.py data (the chained card's numbers), that turns land in the transcript, and the server default switch."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOT))
sys.path.insert(0, str(BOT / "server"))

from llm import rt_voice  # noqa: E402
from llm import toyota as T  # noqa: E402

SECRET = "sk-test-THIS-MUST-NOT-LEAK-0123456789"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class S2S(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app  # noqa: PLC0415
        cls.app = app
        T.LEADS = Path(tempfile.mkdtemp()) / "leads.jsonl"
        app.STORE = None                              # /end must not save a test talk among the real conversations

    def call(self, method, body):
        app, out = self.app, []
        h = app.Handler.__new__(app.Handler)
        h.server = type("Srv", (), {"persona": app.PERSONAS["galaxy-toyota"]})()
        h._json = lambda code, obj: out.append((code, obj))
        getattr(h, method)(body)
        return out[-1]

    def session(self):
        s = self.app.new_session(None, self.app.PERSONAS["galaxy-toyota"])
        s.transcript.append({"role": "assistant", "text": "Namaste! Main Neha, Galaxy Toyota ki AI assistant.", "t": 0})
        self.app.SESSIONS[s.id] = s
        return s

    # ---- token endpoint
    def test_mint_returns_only_the_ephemeral_secret(self):
        import llm.client as C  # noqa: PLC0415
        seen = {}

        def fake_urlopen(req, timeout=0):
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data)
            seen["url"] = req.full_url
            return _Resp(json.dumps({"value": "ek_test_123", "expires_at": 1, "session": {"model": "x"}}).encode())

        old = (C.OPENAI_KEY, rt_voice.urllib.request.urlopen)
        C.OPENAI_KEY, rt_voice.urllib.request.urlopen = SECRET, fake_urlopen
        rt_voice._MINTS.clear()
        try:
            code, obj = self.call("_rt_session", {"session_id": self.session().id, "mode": "s2s"})
        finally:
            C.OPENAI_KEY, rt_voice.urllib.request.urlopen = old
        self.assertEqual(code, 200)
        self.assertEqual(obj["value"], "ek_test_123")
        self.assertNotIn(SECRET, json.dumps(obj))                 # the browser never sees the API key
        self.assertEqual(seen["auth"], "Bearer " + SECRET)        # ... it is only used server-side
        self.assertTrue(seen["url"].endswith("/realtime/client_secrets"))
        sess = seen["body"]["session"]
        self.assertEqual(sess["model"], rt_voice.S2S_MODEL)
        self.assertEqual(sess["audio"]["output"]["voice"], "marin")
        self.assertEqual([t["name"] for t in sess["tools"]], ["toyota_answer", "initiate_phone_call", "kb_search", "book_request"])
        self.assertTrue(sess["audio"]["input"]["turn_detection"]["interrupt_response"])
        ins = sess["instructions"]
        self.assertIn("call toyota_answer", ins)
        self.assertIn("Do not greet again", ins)
        self.assertNotIn("34.76", ins)                            # no figures in the prompt: facts come from the tool

    def test_voice_prompt_has_the_reaction_rules(self):
        from persona.prompting import REACTION_RULES  # noqa: PLC0415
        ins = rt_voice.s2s_instructions({"display_name": "Neha", "company": "Galaxy Toyota"}, ["Toyota Fortuner"])
        self.assertEqual(ins.count(REACTION_RULES), 1)
        self.assertIn("You cannot see the customer", ins)          # the card sends no customer video
        self.assertIn("say you are the AI assistant", ins)
        self.assertIn("Never open with filler", ins)               # owner 2026-12-08 still holds

    def test_s2s_mint_needs_a_live_session(self):
        code, obj = self.call("_rt_session", {"session_id": "nope", "mode": "s2s"})
        self.assertEqual(code, 404)

    def test_mint_error_does_not_echo_the_key(self):
        import llm.client as C  # noqa: PLC0415

        def boom(req, timeout=0):
            raise OSError("down")
        old = (C.OPENAI_KEY, rt_voice.urllib.request.urlopen)
        C.OPENAI_KEY, rt_voice.urllib.request.urlopen = SECRET, boom
        rt_voice._MINTS.clear()
        try:
            code, obj = self.call("_rt_session", {"session_id": self.session().id, "mode": "s2s"})
        finally:
            C.OPENAI_KEY, rt_voice.urllib.request.urlopen = old
        self.assertEqual(code, 503)                                # the card falls back to the chained pipeline
        self.assertNotIn(SECRET, json.dumps(obj))

    # ---- tools
    def test_toyota_answer_is_the_data_answer(self):
        s = self.session()
        code, obj = self.call("_rt_tool", {"session_id": s.id, "name": "toyota_answer",
                                           "arguments": json.dumps({"question": "Fortuner ki price kya hai?"})})
        self.assertEqual(code, 200)
        self.assertEqual(obj["source"], "dealer_data")
        want = T.info_answer("Fortuner ki price kya hai?", False, T.find_models("Fortuner ki price kya hai?")).line
        self.assertEqual(obj["answer"], want)
        self.assertIn("34.76 lakh", obj["answer"])

    def test_toyota_answer_follows_the_car_in_the_call(self):
        s = self.session()
        s.transcript.append({"role": "user", "text": "Innova Hycross ke baare mein batao", "t": 1})
        code, obj = self.call("_rt_tool", {"session_id": s.id, "name": "toyota_answer",
                                           "arguments": {"question": "uski price kya hai"}})
        self.assertIn("Hycross", obj["answer"])

    def test_caption_corrects_a_misheard_car(self):
        ask = lambda q, heard: self.call("_rt_tool", {"session_id": self.session().id, "name": "toyota_answer",
                                                       "arguments": {"question": q}, "heard": heard})[1]["answer"]
        self.assertEqual(ask("Fortuner par koi offer chal raha hai?", "Taisor par koi offer chal raha hai kya?"),
                         ask("Taisor par koi offer chal raha hai?", ""))
        self.assertIn("Fortuner", ask("Fortuner ki price kya hai?", "uski price kya hai"))        # no car in the caption
        self.assertIn("Fortuner", ask("Fortuner ki price kya hai?", "Fortuner ya Glanza ki price"))   # two: not a correction

    def test_late_caption_recheck(self):
        ask = lambda heard: self.call("_rt_tool", {"session_id": self.session().id, "name": "toyota_answer", "recheck": True,
                                                    "arguments": {"question": "Fortuner par koi offer hai?"}, "heard": heard})[1]
        self.assertEqual(ask("Fortuner par koi offer hai?")["corrected"], "")       # the caption agrees: nothing to say again
        self.assertIn("Taisor", ask("Taisor par koi offer hai?")["corrected"])

    def test_unknown_spelling_takes_the_captions_car(self):
        s = self.session()
        def ask(q, heard="", **kw):
            return self.call("_rt_tool", {"session_id": s.id, "name": "toyota_answer", "arguments": {"question": q}, "heard": heard, **kw})[1]
        ask("Innova Hycross ki price")
        self.assertIn("Taisor", ask("Taizor par koi offer hai?")["answer"])
        ask("Innova Hycross ki price")
        self.assertIn("Taisor", ask("Thaijar par koi offer hai?", "Taisor par koi offer hai?", recheck=True)["corrected"])
        ask("Innova Hycross ki price")
        self.assertEqual(ask("uska mileage", "Innova Hycross ka mileage", recheck=True)["corrected"], "")

    def test_follow_up_question_keeps_the_cars_page(self):
        s = self.session()
        self.call("_rt_tool", {"session_id": s.id, "name": "toyota_answer", "arguments": {"question": "Innova Hycross ki price"}})
        nav = self.call("_rt_turn", {"session_id": s.id, "role": "user", "text": "Uska mileage kitna hai?"})[1].get("navigate")
        self.assertIn("hycross", nav["path"])

    def test_toyota_answer_english(self):
        code, obj = self.call("_rt_tool", {"session_id": self.session().id, "name": "toyota_answer",
                                           "arguments": {"question": "What is the price of the Glanza?"}})
        self.assertEqual(obj["source"], "dealer_data")
        self.assertIn("lakh", obj["answer"])

    def test_kb_search_and_unknown(self):
        old = self.app.Handler._rt_kb
        self.app.Handler._rt_kb = lambda self_, q: "PASSAGE about " + q
        try:
            code, obj = self.call("_rt_tool", {"session_id": "x", "name": "kb_search", "arguments": {"query": "CSR"}})
            self.assertEqual(obj["passages"], "PASSAGE about CSR")
            code, obj = self.call("_rt_tool", {"session_id": "x", "name": "toyota_answer", "arguments": {"question": "zzqx flurb"}})
            self.assertEqual(obj["source"], "website")
        finally:
            self.app.Handler._rt_kb = old
        code, obj = self.call("_rt_tool", {"name": "rm_rf", "arguments": {}})
        self.assertEqual(code, 400)

    def test_book_request_files_a_lead_like_the_flows(self):
        s = self.session()
        def say(role, text):
            self.call("_rt_turn", {"session_id": s.id, "role": role, "text": text})
            return self.call("_popup", {"session_id": s.id, "text": text, "opened": "", "rt": True})[1] if role == "user" else None
        ask = {"session_id": s.id, "name": "book_request", "arguments": json.dumps(
            {"kind": "test_drive", "name": "Priya", "phone": "98111 22233", "model": "Fortuner", "showroom": "Dwarka", "when": "Saturday"})}
        had = T.LEADS.exists() and T.LEADS.read_text(encoding="utf-8")
        say("user", "Fortuner ki test drive karni hai, Saturday ko")
        code, obj = self.call("_rt_tool", ask)        # 2026-12-16: refused until everything was read back and confirmed
        self.assertEqual((code, obj["ok"], obj["reason"]), (200, False, "not_read_back"))
        say("assistant", obj["say"])
        self.assertEqual(say("user", "haan sahi hai")["open"]["prefill"],
                         {"name": "Priya", "phone": "9811122233", "model": "Fortuner", "place": "Dwarka", "want": "test_drive", "when": "saturday"})
        code, obj = self.call("_rt_tool", ask)
        self.assertTrue(obj["ok"] and obj["form_opened"])
        self.assertEqual(T.LEADS.exists() and T.LEADS.read_text(encoding="utf-8"), had)
        self.call("_rt_turn", {"session_id": s.id, "role": "user", "text": "bhej do"})
        code, obj = self.call("_rt_tool", ask)
        self.assertTrue(obj["ok"] and obj["filed"])
        rec = json.loads(T.LEADS.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((rec["type"], rec["phone"], rec["model"], rec["session"], rec["via"]),
                         ("test_drive", "9811122233", "Toyota Fortuner", s.id, "realtime"))
        code, obj = self.call("_rt_tool", {"session_id": s.id, "name": "book_request",
                                           "arguments": {"kind": "service", "name": "A", "phone": "12345"}})
        self.assertFalse(obj["ok"])

    def test_end_files_the_confirmed_form_once(self):
        """POST /end (also the page's sendBeacon) while the filled form is still open."""
        import threading  # noqa: PLC0415
        import urllib.error  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415
        s = self.session()
        ask = {"session_id": s.id, "name": "book_request", "arguments": {
            "kind": "test_drive", "name": "Asha", "phone": "9811122244", "model": "Glanza", "showroom": "Dwarka"}}
        s.transcript += [{"role": "user", "text": "Glanza ki test drive", "t": 0},
                         {"role": "assistant", "text": self.call("_rt_tool", ask)[1].get("say") or "Glanza ki test drive, Asha ji", "t": 0}]
        s.transcript.append({"role": "assistant", "text": "Asha ji, Glanza ki test drive, Dwarka showroom, number 98111 22244. Kya ye details sahi hain?", "t": 0})
        s.transcript.append({"role": "user", "text": "haan", "t": 0})
        self.assertTrue(self.call("_rt_tool", ask)[1]["form_opened"])
        srv = self.app.ThreadingHTTPServer(("127.0.0.1", 0), self.app.Handler)
        srv.persona = self.app.PERSONAS["galaxy-toyota"]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        codes = []
        for _ in range(2):
            try:
                codes.append(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/end", json.dumps({"session_id": s.id}).encode(), timeout=10).status)
            except urllib.error.HTTPError as ex:
                codes.append(ex.code)
        srv.shutdown(); srv.server_close()
        self.assertEqual(codes, [200, 404])
        mine = [r for r in map(json.loads, T.LEADS.read_text(encoding="utf-8").splitlines()) if r["session"] == s.id]
        self.assertEqual([(r["via"], r["name"], r["showroom"]) for r in mine], [("popup_auto", "Asha", "Dwarka")])

    # ---- transcript
    def test_turns_join_the_transcript(self):
        s = self.session()
        self.assertEqual(self.call("_rt_turn", {"session_id": s.id, "role": "user", "text": "What is the Fortuner price?"})[0], 200)
        self.assertEqual(s.language, "english")
        self.call("_rt_turn", {"session_id": s.id, "role": "assistant", "text": "It starts at 34.76 lakh.", "interrupted": True})
        self.assertEqual([(t["role"], t.get("via")) for t in s.transcript[-2:]], [("user", "s2s"), ("assistant", "s2s")])
        self.assertTrue(s.transcript[-1]["interrupted"])
        self.assertEqual(self.call("_rt_turn", {"session_id": s.id, "role": "system", "text": "x"})[0], 400)
        self.assertEqual(self.call("_rt_turn", {"session_id": "nope", "role": "user", "text": "x"})[0], 404)

    def test_s2s_user_turn_returns_the_crawled_page_to_the_widget(self):
        s = self.session()
        results = [{"url": "https://www.galaxytoyota.in/ownership-benefits#data",
                    "title": "Toyota Ownership Benefits", "heading": "Genuine Accessories", "page_type": "page"}]
        with mock.patch.object(self.app, "topic_page", return_value=None), mock.patch.object(self.app, "retrieve", return_value=results):
            code, out = self.call("_rt_turn", {"session_id": s.id, "role": "user",
                                                "text": "Toyota genuine accessories details"})
        self.assertEqual(code, 200)
        self.assertEqual(out["navigate"]["path"], "/ownership-benefits")

    # ---- default switch + page wiring
    def test_default_substitution_and_hooks(self):
        app = (BOT / "server" / "app.py").read_text(encoding="utf-8")
        self.assertIn("""body.replace(b'/*S2S_DEFAULT*/""', b'"1"')""", app)
        self.assertIn('os.getenv("HUMAN_BOT_S2S", "1")', app)            # on unless HUMAN_BOT_S2S=0
        page = (BOT / "web" / "embed.html").read_text(encoding="utf-8")
        self.assertIn('const SD = /*S2S_DEFAULT*/"";', page)
        self.assertIn('import("/s2s.js")', page)
        self.assertIn("if (S2SX.on || S2SX.p) return;", page)            # the chained mic stays off in S2S mode
        js = (BOT / "web" / "s2s.js").read_text(encoding="utf-8")
        self.assertIn('mode: "s2s"', js)
        self.assertIn('const { state, MIC, $ } = H;', js)
        self.assertIn("if (S.el) S.el.muted = false;", js)
        self.assertNotIn("anam", js.lower())
        self.assertNotIn("AudioWorklet", js)
        self.assertIn('"/rt/turn"', js)
        self.assertNotIn("api_key", js.lower())
        ps = (BOT.parent / "run_toyota.ps1").read_bytes()
        self.assertTrue(ps.startswith(b"\xef\xbb\xbf"))                  # the launcher keeps its UTF-8 BOM
        self.assertIn(b"[switch]$S2S", ps)
        self.assertNotIn("anam", page.lower())

    def test_model_override(self):
        import importlib  # noqa: PLC0415
        import os  # noqa: PLC0415
        old = os.environ.get("HUMAN_BOT_S2S_MODEL")
        os.environ["HUMAN_BOT_S2S_MODEL"] = "gpt-realtime-2.1"
        try:
            m = importlib.reload(rt_voice)
            self.assertEqual(m.session_config("x", [], s2s=True)["model"], "gpt-realtime-2.1")
        finally:
            if old is None:
                os.environ.pop("HUMAN_BOT_S2S_MODEL", None)
            else:
                os.environ["HUMAN_BOT_S2S_MODEL"] = old
            importlib.reload(rt_voice)


if __name__ == "__main__":
    unittest.main()


class S2SPageNav(unittest.TestCase):
    """2026-12-08 owner: in the S2S card too, the website page of what the customer asks about opens ("web crawler")."""

    def nav(self, text, here=""):
        import app as A  # noqa: PLC0415

        class Srv:
            persona = A.PERSONAS["galaxy-toyota"]

        class Hd:
            server = Srv()

        class S:
            pass
        s = S(); s.context = {"page": {"url": here}} if here else {}; s.nav_opened = set()
        r = A.Handler._rt_nav(Hd(), s, text)
        return r and r["path"]

    def test_pages(self):
        for q, want in [("mujhe new car leni hai", "/toyota-cars"),
                        ("Website pe kaun kaun si car list hai", "/toyota-cars"),
                        ("Dwarka showroom ka address kya hai", "/locations/galaxy-toyota-dwarka"),
                        ("Fortuner ke baare mein batao", "/vehicle/fortuner"),
                        ("servicing karwani hai", "/service"), ("AC service karwani hai", "/service/repair"),
                        ("ceramic coating karwani hai", "/service/durability"), ("insurance ke baare mein batao", "/insurance"),
                        ("finance available hai?", "/finance"), ("test drive book karna hai", "/book-test-drive"),
                        ("Fortuner vs Innova Hycross", "/compare-cars"), ("मुझे नई कार लेनी है", "/toyota-cars")]:
            with self.subTest(q=q):
                self.assertEqual(self.nav(q), want)

    def test_no_page_for_small_talk_or_details(self):
        for q in ("haan ji", "mera number 98765 43210", "theek hai"):
            with self.subTest(q=q):
                self.assertIsNone(self.nav(q))

    def test_not_reopened_when_already_there(self):
        import app as A  # noqa: PLC0415
        site = ((A.PERSONAS["galaxy-toyota"].get("knowledge") or {}).get("website") or "").rstrip("/")
        self.assertIsNone(self.nav("Fortuner ki price", here=site + "/vehicle/fortuner"))

    def test_auto_opens_matching_crawled_page_for_an_unmapped_topic(self):
        import app as A  # noqa: PLC0415
        results = [
            {"url": "https://www.galaxytoyota.in/service-packages", "title": "Toyota Service Packages",
             "page_type": "service"},
            {"url": "https://www.galaxytoyota.in/ownership-benefits#data", "title": "Toyota Ownership Benefits",
             "heading": "Genuine Accessories", "page_type": "page"},
        ]
        with mock.patch.object(A, "topic_page", return_value=None), mock.patch.object(A, "retrieve", return_value=results):
            self.assertEqual(self.nav("Toyota genuine accessories details"), "/ownership-benefits")

    def test_crawler_never_opens_a_different_website(self):
        import app as A  # noqa: PLC0415
        results = [{"url": "https://other.example/genuine-accessories", "title": "Genuine Accessories",
                    "page_type": "page"}]
        with mock.patch.object(A, "topic_page", return_value=None), mock.patch.object(A, "retrieve", return_value=results):
            self.assertIsNone(self.nav("genuine accessories details"))

    def test_crawler_does_not_guess_from_a_generic_page_request(self):
        import app as A  # noqa: PLC0415
        results = [{"url": "https://www.galaxytoyota.in/offers", "title": "Offers",
                    "page_type": "page"}]
        site = A.PERSONAS["galaxy-toyota"]["knowledge"]["website"]
        self.assertIsNone(A.from_kb(results, site, "please show me the page"))

    def test_crawler_skips_smalltalk_and_contact_details(self):
        import app as A  # noqa: PLC0415
        with mock.patch.object(A, "retrieve") as retrieve:
            for text in ("Mera number 98104 52763", "what can you do", "haan ji"):
                with self.subTest(text=text):
                    self.assertIsNone(self.nav(text))
        retrieve.assert_not_called()

    def test_card_opens_the_page(self):
        js = (ROOT / "web" / "s2s.js").read_text(encoding="utf-8") if "ROOT" in globals() else \
            (Path(__file__).resolve().parents[1] / "web" / "s2s.js").read_text(encoding="utf-8")
        self.assertIn("H.showPage(d.navigate)", js); self.assertIn("H.showActions(d.actions)", js)
        html = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")
        self.assertIn("setStatus, showPage,", html)
