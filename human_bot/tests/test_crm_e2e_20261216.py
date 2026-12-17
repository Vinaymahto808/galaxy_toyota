"""Bitrix24 delivery against a local stand-in (never the real CRM): create, update, duplicate, outage and retry."""
import json
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crm.bitrix24 import Bitrix24Sink  # noqa: E402
from crm.outbox import Outbox  # noqa: E402
from llm import toyota  # noqa: E402


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        srv, form = self.server, dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        method = self.path.rsplit("/", 1)[1].removesuffix(".json")
        srv.calls.append(method)
        code, out = 200, {"result": True}
        if srv.down:
            code, out = 503, {"error": "down"}
        elif method == "crm.lead.add":
            f = {k[7:-1]: v for k, v in form.items() if k.startswith("fields[") and k.count("[") == 1}
            f.update(ID=str(len(srv.leads) + 1), PHONE=[{"VALUE": form.get("fields[PHONE][0][VALUE]", "")}])
            srv.leads.append(f)
            out = {"result": int(f["ID"])}
        elif method == "crm.lead.list":
            out = {"result": srv.leads}          # like the real one: an unknown filter is ignored
        elif method == "crm.lead.update":
            srv.leads[int(form["id"]) - 1].update({k[7:-1]: v for k, v in form.items() if k.startswith("fields[") and k.count("[") == 1})
        body = json.dumps(out).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def crm(tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    srv.leads, srv.calls, srv.down = [], [], False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    box = Outbox(tmp_path / "o.sqlite", Bitrix24Sink(f"http://127.0.0.1:{srv.server_port}/rest/1/x/", timeout=5), start_worker=False)
    yield srv, box
    box.close(); srv.shutdown(); srv.server_close()


REC = {"id": "c1", "turns": 4, "phone": "9000000001", "name": "Test", "car": "Glanza", "problem": "test drive",
       "requests": [{"type": "test_drive", "model": "Glanza", "when": "kal 4 baje"}], "transcript": [{"role": "user", "text": "hi"}]}


def test_create_then_update_is_one_lead(crm):
    srv, box = crm
    box.enqueue(REC); assert box.process_once() == 1
    box.enqueue({**REC, "turns": 9}, again=True); assert box.process_once() == 1
    assert len(srv.leads) == 1 and srv.leads[0]["TITLE"] == "Galaxy Toyota web call: Glanza test drive"
    assert "kal 4 baje" in srv.leads[0]["COMMENTS"] and "ACR" not in json.dumps(srv.leads)


def test_outage_keeps_the_lead_and_retries(crm):
    srv, box = crm
    srv.down = True
    box.enqueue(REC); assert box.process_once() == 0
    assert box.status()["pending"] == 1 and "503" in box.status()["last_error"]
    srv.down = False
    box.db.execute("UPDATE crm_outbox SET next_at=0"); box.db.commit()
    assert box.process_once() == 1 and len(srv.leads) == 1


def test_foreign_lead_is_never_overwritten(crm):
    srv, box = crm
    srv.leads.append({"ID": "1", "TITLE": "Website form", "PHONE": [{"VALUE": "9000000001"}]})
    box.enqueue(REC); box.process_once()
    assert srv.leads[0]["TITLE"] == "Website form" and len(srv.leads) == 2


def test_a_filed_request_calls_the_queue(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(toyota, "LEADS", tmp_path / "l.jsonl")
    monkeypatch.setattr(toyota, "ON_LEAD", got.append)
    s = SimpleNamespace(id="s1")
    st = {"flow": "test_drive", "model": "glanza", "phone": "9000000001", "name": "Test"}
    toyota._file(s, st); toyota._file(s, st)         # the form's button and the voice at once: one lead
    assert len(got) == 1 and s.toyota_leads[0]["model"].endswith("Glanza") and len((tmp_path / "l.jsonl").read_text().splitlines()) == 1


def test_old_backlog_is_held(tmp_path):
    """520 untried rows (test talks among them) must not flood the CRM the day the webhook is set."""
    a = Outbox(tmp_path / "o.sqlite"); a.enqueue(REC); a.enqueue({**REC, "id": "tried"})
    a.db.execute("UPDATE crm_outbox SET created=created-9000"); a.db.execute("UPDATE crm_outbox SET attempts=1 WHERE conversation_id='tried'")
    a.db.commit(); a.close()
    b = Outbox(tmp_path / "o.sqlite", SimpleNamespace(name="x", push=lambda r: {"id": 1}), start_worker=False)
    b.enqueue({**REC, "id": "new"})
    assert b.held() == 1 and b.process_once() == 2 and b.status()["held"] == 1
    b.close()
