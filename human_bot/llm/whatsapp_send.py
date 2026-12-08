"""Send a model's brochure to the customer's WhatsApp (Galaxy Toyota, owner request 2026-12-04).

    r = whatsapp_send.send_brochure(phone="9876543210", model="Toyota Fortuner",
                                    brochure_url="https://www.galaxytoyota.in/assets/brochure/toyota-fortuner.pdf",
                                    filename="Toyota-Fortuner-Brochure.pdf", name="Rahul")
    r.ok        # True only when the provider accepted the message (Neha then says "bhej diya hai")

Providers (env, normally from the project's root .env, which is git-ignored; see WHATSAPP_SETUP.md):
    WA_PROVIDER=dry      (default) nothing is sent; the would-be message is logged to data/whatsapp_outbox.jsonl.
                          r.ok is False, so Neha says "team bhej degi" and the lead is filed.
    WA_PROVIDER=meta     Meta WhatsApp Cloud API: POST https://graph.facebook.com/<WA_GRAPH_VERSION>/<WA_PHONE_NUMBER_ID>/messages
                          an approved template with a DOCUMENT header (the brochure PDF link) and body parameters.
                          WA_TOKEN (permanent system-user token), WA_PHONE_NUMBER_ID, WA_TEMPLATE_NAME,
                          WA_TEMPLATE_LANG (default "en"), WA_TEMPLATE_BODY (comma list of the template's body
                          variables in order, from: name, model; default "model"; "" = none),
                          WA_GRAPH_VERSION (default v21.0).
    WA_PROVIDER=webhook  a BSP's API (Interakt / AiSensy / Gallabox / Wati style) or the dealer's own automation:
                          POST WA_WEBHOOK_URL with JSON {phone, model, brochure_url, filename, name, source}
                          and the key WA_API_KEY as "Authorization: Bearer <key>" (or, with WA_API_KEY_HEADER=X-Api-Key,
                          that header with the bare key).

Keys are never logged or printed; logs show the provider, the masked number and the HTTP status only.
No network in dry mode; every call has a short timeout so a slow provider cannot hold the conversation.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
OUTBOX = Path(os.getenv("HUMAN_BOT_WA_OUTBOX") or BOT / "data" / "whatsapp_outbox.jsonl")
TIMEOUT_S = float(os.getenv("WA_TIMEOUT_S", "8"))
_LOCK = threading.Lock()


def _load_root_env() -> None:
    """The project's root .env (git-ignored) for the WA_* keys; a variable already set wins."""
    env = BOT.parent / ".env"
    try:
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            k, sep, v = line.partition("=")
            if sep and not line.strip().startswith("#") and k.strip().upper().startswith("WA_"):
                os.environ.setdefault(k.strip().upper(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_root_env()


@dataclass
class Result:
    ok: bool                 # the provider accepted the message
    provider: str            # dry | meta | webhook
    status: int = 0          # HTTP status (0: no call)
    message_id: str = ""
    error: str = ""

    @property
    def dry(self) -> bool:
        return self.provider == "dry"


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def provider() -> str:
    p = _env("WA_PROVIDER", "dry").lower()
    return p if p in ("dry", "meta", "webhook") else "dry"


def missing() -> list[str]:
    """The settings the chosen provider still needs ([] = ready to send)."""
    p = provider()
    need = {"meta": ("WA_TOKEN", "WA_PHONE_NUMBER_ID", "WA_TEMPLATE_NAME"),
            "webhook": ("WA_WEBHOOK_URL", "WA_API_KEY")}.get(p, ())
    return [k for k in need if not _env(k)]


def live() -> bool:
    """A real provider with every setting present: Neha may promise "main bhej deti hoon"."""
    return provider() != "dry" and not missing()


def wa_number(phone: str) -> str:
    """An Indian mobile as WhatsApp wants it: 91XXXXXXXXXX, or "" when it is not a valid Indian mobile."""
    d = re.sub(r"\D", "", phone or "")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return "91" + d if re.fullmatch(r"[6-9]\d{9}", d) else ""


def masked(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return (d[:-6] + "xxxx" + d[-2:]) if len(d) >= 8 else "x" * len(d)


def meta_payload(to: str, model: str, brochure_url: str, filename: str, name: str = "") -> dict:
    vals = {"name": name or "Customer", "model": model}
    fields = [f.strip().lower() for f in _env("WA_TEMPLATE_BODY", "model").split(",") if f.strip()]
    comps: list[dict] = [{"type": "header", "parameters": [
        {"type": "document", "document": {"link": brochure_url, "filename": filename}}]}]
    if fields:
        comps.append({"type": "body", "parameters": [{"type": "text", "text": vals.get(f, "")} for f in fields]})
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
            "template": {"name": _env("WA_TEMPLATE_NAME"), "language": {"code": _env("WA_TEMPLATE_LANG", "en")},
                         "components": comps}}


def webhook_payload(to: str, model: str, brochure_url: str, filename: str, name: str = "") -> dict:
    return {"phone": to, "model": model, "brochure_url": brochure_url, "filename": filename, "name": name,
            "source": "galaxy-toyota-bot"}


def _post(url: str, body: dict, headers: dict) -> tuple[int, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:   # noqa: S310 (https URL from the owner's .env)
            return r.status, r.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as ex:
        return ex.code, ex.read(2000).decode("utf-8", "replace")


def _log(rec: dict) -> None:
    try:
        OUTBOX.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, OUTBOX.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as ex:
        print(f"[whatsapp] outbox not written: {ex}", flush=True)


def send_brochure(phone: str, model: str, brochure_url: str, filename: str = "", name: str = "",
                  session: str = "") -> Result:
    """Send the brochure template to a customer-confirmed number. Never raises."""
    p = provider()
    to = wa_number(phone)
    filename = filename or (re.sub(r"[^A-Za-z0-9]+", "-", model).strip("-") + "-Brochure.pdf")
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "session": session, "provider": p, "to": to,
           "model": model, "brochure_url": brochure_url, "filename": filename, "name": name}
    if not to or not brochure_url:
        res = Result(False, p, error="bad number" if not to else "no brochure url")
    elif p == "dry" or missing():
        res = Result(False, p, error="dry run" if p == "dry" else "not configured: " + ", ".join(missing()))
        rec["would_send"] = (meta_payload if p == "meta" else webhook_payload)(to, model, brochure_url, filename, name)
    else:
        try:
            if p == "meta":
                url = (f"https://graph.facebook.com/{_env('WA_GRAPH_VERSION', 'v21.0')}/"
                       f"{_env('WA_PHONE_NUMBER_ID')}/messages")
                code, text = _post(url, meta_payload(to, model, brochure_url, filename, name),
                                   {"Authorization": "Bearer " + _env("WA_TOKEN")})
                mid = ""
                try:
                    mid = (json.loads(text).get("messages") or [{}])[0].get("id", "")
                except (ValueError, AttributeError, IndexError):
                    pass
                ok = 200 <= code < 300 and bool(mid)
                res = Result(ok, p, code, mid, "" if ok else _short_error(text))
            else:
                hdr = _env("WA_API_KEY_HEADER", "Authorization")
                key = _env("WA_API_KEY")
                code, text = _post(_env("WA_WEBHOOK_URL"), webhook_payload(to, model, brochure_url, filename, name),
                                   {hdr: ("Bearer " + key) if hdr.lower() == "authorization" else key})
                ok = 200 <= code < 300
                res = Result(ok, p, code, "", "" if ok else _short_error(text))
        except Exception as ex:  # noqa: BLE001 (network down, timeout, bad URL): the team sends it instead
            res = Result(False, p, error=type(ex).__name__)
    rec.update({"ok": res.ok, "status": res.status, "message_id": res.message_id, "error": res.error})
    _log(rec)
    print(f"[whatsapp] brochure {model} -> {masked(to)} via {p}: "
          f"{'sent' if res.ok else 'not sent (' + res.error + ')'}", flush=True)
    return res


def _short_error(text: str) -> str:
    try:
        e = json.loads(text).get("error") or {}
        return f"{e.get('code', '')} {e.get('message', '')}".strip()[:200] if isinstance(e, dict) else str(e)[:200]
    except (ValueError, AttributeError):
        return (text or "")[:200]
