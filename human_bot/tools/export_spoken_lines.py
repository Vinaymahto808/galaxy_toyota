"""Dump every fixed sentence the bot can speak, exactly as the server hands it to TTS.

Imports the server (no HTTP server is started) and runs its own warm-up functions -- warm_tts (backchannels,
fillers, guardrail lines, openers, form lines, listen cues, English backchannels), warm_greetings, warm_flow (the
booking flow) and warm_fast (every fast-path answer from the kb, in popularity order) -- with the TTS calls swapped
for a recorder, so nothing is synthesized and the texts are the exact cache keys the live server would use.
On top of the warm-ups it also cuts the other fixed reply constants of server/app.py (bye, refuse, safety, offer
variants, step questions, price lines, ...) with the server's own static_pieces().

    python human_bot/tools/export_spoken_lines.py [out.json]     (default: human_bot/data/spoken_lines.json)

Needs the kb (KB_URL, default http://127.0.0.1:4100) for the fast answers. Output: a JSON list, ranked
(Hinglish first: greeting, backchannels, booking flow, guardrails, fast answers by popularity; then English):
    {"text": <exact sentence>, "lang": "hinglish"|"english", "source": "greeting"|"warm_tts"|"flow"|"fixed"|"fast",
     "rank": n}
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

import importlib.util  # noqa: E402
# loaded by path: a pip-installed package named "server" (server/src) shadows "from server import app"
_spec = importlib.util.spec_from_file_location("human_bot_app", HERE.parent / "server" / "app.py")
app = importlib.util.module_from_spec(_spec)
sys.modules["human_bot_app"] = app
_spec.loader.exec_module(app)  # module import only: main() is not called, no HTTP server starts
from llm import fastpath  # noqa: E402
from llm.knowledge import KB_URL  # noqa: E402

SOURCE_ORDER = {"greeting": 0, "warm_tts": 1, "flow": 2, "fixed": 3, "fast": 4}
_rec: dict[tuple[str, str], dict] = {}          # (text, lang) -> row, insertion order = order spoken by the warm-ups
_ctx = {"source": "warm_tts", "lang": None}


def _add(text: str, voice: str | None = None) -> None:
    t = (text or "").strip()
    if not t:
        return
    lang = _ctx["lang"] or ("english" if voice == app.EDGE_VOICE_EN else "hinglish")
    key = (t, lang)
    if key not in _rec:
        _rec[key] = {"text": t, "lang": lang, "source": _ctx["source"], "order": len(_rec)}


class _Job:
    done = True


def _key(text, voice=None, emotion="neutral"):
    return ("K", text, voice)


def _cached(key):
    if isinstance(key, tuple) and key and key[0] == "K":
        _add(key[1], key[2])
    return b"x"                         # "already cached": the warm-ups move on without synthesizing or sleeping


def _get_or_make(text, voice=None, wait_s=30.0, emotion="neutral"):
    _add(text, voice)
    return b"x"


def _job(text, voice=None, emotion="neutral"):
    _add(text, voice)
    return _Job()


def _remember(text):
    pass                                 # every remembered text also passes one of the hooks above


def _cached_clip(text, emotion="neutral"):
    return b"x"                          # the live server has the backchannel clips warmed: openers resolve to them


def _source(name: str, lang: str | None = None):
    _ctx["source"], _ctx["lang"] = name, lang


def fixed_lines(persona: dict) -> list[tuple[str, str]]:
    """(text, lang) for the fixed replies of app.py that no warm-up covers. Templates are filled for every service
    page ({title}/{about}); templates with customer data ({car}, {digits}, {name}, {reg}, {d}, {a}/{b}) are skipped."""
    pages = [pg for pg in ((persona.get("pages") or {}).get("list") or []) if pg.get("kind") == "service"]
    out: list[tuple[str, str]] = []

    def fill(tpl: str, en: bool) -> list[str]:
        if "{" not in tpl:
            return [tpl]
        if any(f"{{{k}}}" in tpl for k in ("car", "digits", "name", "reg", "d", "a", "b")):
            return []
        res = []
        for pg in pages:
            about = app.about_line(pg) or pg["title"]
            try:
                res.append(tpl.format(title=pg["title"], about=app.english_about(about) if en else about))
            except (KeyError, IndexError):   # a template with another customer field ({area}, ...): not a fixed line
                return []
        return res

    def pair(v) -> bool:
        return isinstance(v, tuple) and len(v) == 2 and all(isinstance(x, str) and " " in x.strip() for x in v)

    for name, v in vars(app).items():
        if not name.isupper() or name.startswith("_"):
            continue
        items: list[tuple[str, bool]] = []
        if pair(v):
            items = [(v[0], False), (v[1], True)]
        elif isinstance(v, dict) and v and all(pair(x) for x in v.values()):
            items = [(x[i], bool(i)) for x in v.values() for i in (0, 1)]
        elif isinstance(v, tuple) and v and all(pair(x) for x in v):
            items = [(x[i], bool(i)) for x in v for i in (0, 1)]
        elif isinstance(v, str) and name.endswith("_EN") and " " in v:
            items = [(v, True)]
        elif isinstance(v, list) and name.endswith("_EN") and all(isinstance(x, str) for x in v):
            items = [(x, True) for x in v]
        elif isinstance(v, str) and name.endswith("_LINE") and " " in v:
            items = [(v, False)]
        for tpl, en in items:
            for line in fill(tpl.strip(), en):
                out.append((line, "english" if en else "hinglish"))
    for key, hi, en in app.FAST_FOLLOW:
        out += [(hi, "hinglish"), (en, "english")]
    out += [("Aur kuch jaanna chahenge?", "hinglish"), ("Anything else you'd like to know?", "english")]
    for pg in pages:                                    # owner price lines (persona/acr_prices.json)
        for en in (False, True):
            p = app.service_price(pg.get("path", ""), en).strip()
            if p:
                out.append((p.rstrip(".") + ".", "english" if en else "hinglish"))
    ov = ((persona.get("pages") or {}).get("overview") or {}).get("say")
    for s in (ov if isinstance(ov, list) else [ov] if ov else []):
        out.append((s, "hinglish"))
    return out


def main() -> int:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "data" / "spoken_lines.json"
    for name, fn in (("tts_key", _key), ("tts_cached", _cached), ("tts_get_or_make", _get_or_make), ("tts_job", _job),
                     ("remember_tts_text", _remember), ("cached_clip", _cached_clip)):
        setattr(app, name, fn)
    persona = app.PERSONA
    female = app.is_female(persona)
    max_words = persona["conversation"]["max_words_turn"]

    # greeting first (every call starts with it), then the start-up warm-up, the booking flow, the other fixed lines
    _source("greeting")
    app.warm_greetings(app.PERSONAS)
    _source("warm_tts")
    real_greet, app.warm_greetings = app.warm_greetings, (lambda personas: None)
    app.warm_tts(app.PERSONAS)
    app.warm_greetings = real_greet
    _source("flow")
    app.warm_flow(persona)
    for text, lang in fixed_lines(persona):
        en = lang == "english"
        _source("fixed", lang)
        for piece in app.static_pieces(text, persona, lang, female, max_words, en):
            _add(piece)
    # fast answers: the server's own loader and warm-up loop (popularity order, FAST_WARM_N rows)
    wid = (persona.get("knowledge") or {}).get("website_id")
    fp = fastpath.load(KB_URL, wid, os.getenv("KB_ADMIN_KEY", "")) if wid else None
    if fp:
        _source("fast")
        app.warm_fast(persona)
    else:
        print("[export] kb not reachable: fast answers left out", file=sys.stderr)

    rows = sorted(_rec.values(), key=lambda r: (r["lang"] != "hinglish", SOURCE_ORDER[r["source"]], r["order"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        del r["order"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
    by: dict[str, int] = {}
    for r in rows:
        by[f"{r['lang']}/{r['source']}"] = by.get(f"{r['lang']}/{r['source']}", 0) + 1
    print(f"[export] {len(rows)} fixed lines -> {out_path}")
    for k in sorted(by):
        print(f"  {k}: {by[k]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
