"""Streaming speech-to-text over the OpenAI Realtime API (transcription sessions), stdlib only.

LATENCY 2026-12-03 (owner: "answer within a second or two after I stop speaking"). The batch path uploads the whole
utterance after the card decided the customer stopped, and gpt-4o-mini-transcribe took 1.1-2.1 s on it. Here the card
streams the turn's PCM while the customer is still talking (browser -> our /stt/stream WebSocket -> OpenAI), and at the
card's own end-of-speech point it sends a commit: the transcript of audio the model has already heard comes back in a
few hundred ms.

Docs (developers.openai.com/api/docs/guides/realtime-transcription, read 2026-12-03):
  * "wss://api.openai.com/v1/realtime?intent=transcription. Omit `model` from the URL."
  * session.update {"type": "transcription", "audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000},
    "transcription": {"model": ...}, "turn_detection": null}}}
  * "Use client-side VAD to detect the end of speech, then send `input_audio_buffer.commit`."
  * events: input_audio_buffer.append / .commit / .committed, conversation.item.input_audio_transcription.delta /
    .completed / .failed; "Match events to committed items by `item_id`".
The browser never sees the API key: our server holds the upstream socket (a relay), and it adds what /stt gives the
batch path (the end-of-turn score, the knowledge prefetch, the per-turn prompt).

Env:
  HUMAN_BOT_STT_STREAM            1 (default) offers /stt/stream to the card; 0 turns it off (the card uses /stt)
  HUMAN_BOT_RT_STT_MODEL          gpt-4o-mini-transcribe (default: the batch path's model, prompt and price; its
                                  words come after the commit, ~0.7-1.2 s from this box) | gpt-live-transcribe (words
                                  stream while the customer talks, but Devanagari/mixed script and digits as words on
                                  Hinglish test clips, $0.017/min)
  HUMAN_BOT_RT_STT_DELAY          gpt-live-transcribe "delay": minimal (default) | low | medium | high | xhigh
  HUMAN_BOT_RT_STT_MAX_S          longest one stream may stay open (default 1800 s)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlparse

STREAM_ON = os.getenv("HUMAN_BOT_STT_STREAM", "1").strip().lower() not in ("0", "false", "off", "no")
RT_MODEL = os.getenv("HUMAN_BOT_RT_STT_MODEL", "gpt-4o-mini-transcribe").strip()
MAX_S = float(os.getenv("HUMAN_BOT_RT_STT_MAX_S", "1800"))
# gpt-live-transcribe only: how long the model may wait for context before it writes words (minimal|low|medium|high|xhigh)
RT_DELAY = os.getenv("HUMAN_BOT_RT_STT_DELAY", "minimal").strip()
RT_URL = os.getenv("HUMAN_BOT_RT_STT_URL", "wss://api.openai.com/v1/realtime?intent=transcription")
RATE = 24000                       # PCM16 mono little-endian, what the session is told
MIN_COMMIT_BYTES = RATE * 2 // 10  # the API refuses a commit of under 100 ms of audio
# committed audio under this (pre-roll ~0.5 s + voice + ~0.25 s quiet: a voice under ~0.85 s) gets no "early" words:
# on a 0.3 s "haan" the model streamed the start of its own prompt ("Haan, meri gaadi ...") in 3 of 6 test runs
SHORT_S = float(os.getenv("HUMAN_BOT_RT_STT_SHORT_S", "1.6"))
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


class WSClosed(Exception):
    pass


def _xor(data: bytes, mask: bytes) -> bytes:
    if not data:
        return data
    n = len(data)
    m = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(m, "little")).to_bytes(n, "little")


def encode_frame(op: int, payload: bytes, mask: bool) -> bytes:
    n = len(payload)
    head = bytes([0x80 | op])
    mbit = 0x80 if mask else 0
    if n < 126:
        head += bytes([mbit | n])
    elif n < 65536:
        head += bytes([mbit | 126]) + struct.pack("!H", n)
    else:
        head += bytes([mbit | 127]) + struct.pack("!Q", n)
    if mask:
        key = os.urandom(4)
        return head + key + _xor(payload, key)
    return head + payload


class WS:
    """One WebSocket end over a blocking stream. `read(n)` must return exactly n bytes (or fewer at EOF);
    `write(b)` sends all of b. Client ends mask what they send (RFC 6455 5.3)."""

    def __init__(self, read, write, close, client: bool):
        self._read, self._write, self._close, self.client = read, write, close, client
        self._wlock = threading.Lock()
        self.closed = False

    def _exact(self, n: int) -> bytes:
        b = self._read(n) if n else b""
        if len(b) < n:
            raise WSClosed("eof")
        return b

    def send(self, data, op: int | None = None) -> None:
        if self.closed:
            raise WSClosed("closed")
        if isinstance(data, str):
            data, op = data.encode("utf-8"), OP_TEXT if op is None else op
        frame = encode_frame(OP_BIN if op is None else op, data, self.client)
        with self._wlock:
            try:
                self._write(frame)
            except OSError as ex:
                self.closed = True
                raise WSClosed(str(ex)) from ex

    def send_json(self, obj: dict) -> None:
        self.send(json.dumps(obj, ensure_ascii=False))

    def recv(self) -> tuple[int, bytes]:
        """Next whole message as (opcode, payload); pings are answered here; a close raises WSClosed."""
        buf, first_op = b"", None
        while True:
            b0, b1 = self._exact(2)
            fin, op, masked, n = b0 & 0x80, b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._exact(8))[0]
            if n > 16_000_000:
                raise WSClosed("frame too large")
            key = self._exact(4) if masked else b""
            payload = self._exact(n)
            if masked:
                payload = _xor(payload, key)
            if op == OP_CLOSE:
                try:
                    self.send(payload[:2], OP_CLOSE)
                except WSClosed:
                    pass
                self.closed = True
                raise WSClosed("close")
            if op == OP_PING:
                self.send(payload, OP_PONG)
                continue
            if op == OP_PONG:
                continue
            if op != OP_CONT:
                first_op, buf = op, payload
            else:
                buf += payload
            if fin:
                return first_op or OP_BIN, buf

    def close(self) -> None:
        if not self.closed:
            try:
                self.send(b"\x03\xe8", OP_CLOSE)
            except WSClosed:
                pass
        self.closed = True
        try:
            self._close()
        except OSError:
            pass


def accept_key(client_key: str) -> str:
    return base64.b64encode(hashlib.sha1((client_key.strip() + _GUID).encode()).digest()).decode()


def connect(url: str, headers: dict, timeout: float = 6.0) -> WS:
    """Client WebSocket (wss/ws) with extra request headers. Raises OSError / WSClosed on failure."""
    u = urlparse(url)
    port = u.port or (443 if u.scheme == "wss" else 80)
    raw = socket.create_connection((u.hostname, port), timeout=timeout)
    sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname) if u.scheme == "wss" else raw
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    key = base64.b64encode(os.urandom(16)).decode()
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    req = [f"GET {path} HTTP/1.1", f"Host: {u.hostname}", "Upgrade: websocket", "Connection: Upgrade",
           f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
    req += [f"{k}: {v}" for k, v in headers.items()]
    sock.sendall(("\r\n".join(req) + "\r\n\r\n").encode())
    f = sock.makefile("rb")
    status = f.readline().decode("latin-1")
    hdrs = {}
    while True:
        line = f.readline().decode("latin-1")
        if line in ("\r\n", "\n", ""):
            break
        k, _, v = line.partition(":")
        hdrs[k.strip().lower()] = v.strip()
    if " 101 " not in status + " ":
        body = b""
        try:
            n = int(hdrs.get("content-length") or 0)
            body = f.read(min(n, 2000)) if n else b""
        except (OSError, ValueError):
            pass
        sock.close()
        raise WSClosed(f"upgrade refused: {status.strip()} {body[:300].decode('utf-8', 'ignore')}")
    if hdrs.get("sec-websocket-accept") != accept_key(key):
        sock.close()
        raise WSClosed("bad accept key")
    sock.settimeout(None)
    return WS(f.read, sock.sendall, sock.close, client=True)


def session_update(model: str, prompt: str | None) -> dict:
    tr: dict = {"model": model}
    if RT_DELAY and model.startswith("gpt-live"):
        tr["delay"] = RT_DELAY
    if prompt:
        tr["prompt"] = prompt
    return {"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
        "format": {"type": "audio/pcm", "rate": RATE},
        "transcription": tr,
        "turn_detection": None,          # the card's own VAD decides the end of a turn and commits
    }}}}


class Upstream:
    """One OpenAI realtime transcription session. on_event(dict) runs on the reader thread."""

    def __init__(self, key: str, model: str = RT_MODEL, prompt: str | None = None, on_event=None, url: str = RT_URL):
        self.model, self.prompt, self.on_event = model, prompt, on_event
        self.ws = connect(url, {"Authorization": f"Bearer {key}", "User-Agent": "acr-bot/1.0"})
        self.ws.send_json(session_update(model, prompt))
        self.pending = 0            # bytes appended since the last commit / clear
        self.alive = True
        self.t = threading.Thread(target=self._reader, daemon=True, name="rt-stt-up")
        self.t.start()

    def _reader(self) -> None:
        try:
            while True:
                op, data = self.ws.recv()
                if op != OP_TEXT:
                    continue
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                if self.on_event:
                    self.on_event(ev)
        except (WSClosed, OSError):
            pass
        finally:
            self.alive = False
            if self.on_event:
                self.on_event({"type": "_closed"})

    def set_prompt(self, prompt: str | None) -> None:
        if prompt != self.prompt:
            self.prompt = prompt
            self.ws.send_json(session_update(self.model, prompt))

    def append(self, pcm16: bytes) -> None:
        if pcm16:
            self.pending += len(pcm16)
            self.ws.send_json({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm16).decode()})

    def commit(self) -> bool:
        """False when there is too little audio for a commit (the caller answers "" itself)."""
        if self.pending < MIN_COMMIT_BYTES:
            self.clear()
            return False
        self.pending = 0
        self.ws.send_json({"type": "input_audio_buffer.commit"})
        return True

    def clear(self) -> None:
        self.pending = 0
        self.ws.send_json({"type": "input_audio_buffer.clear"})

    def close(self) -> None:
        self.alive = False
        self.ws.close()


class Relay:
    """Browser socket <-> one Upstream.
    Browser -> server: binary = PCM16 24 kHz mono LE; text {"type":"commit","seq":n,"prefix":"words of this turn
    before this segment"} | {"type":"clear"} | {"type":"start"} (a new turn: the prompt may change) | {"type":"ping"}.
    Server -> browser: {"type":"ready","model"}; {"type":"delta","text"} (the live segment so far, for display);
    {"type":"early","seq","text",...} right at a commit: the words the model already streamed for that segment
    (gpt-live-transcribe writes them while the customer talks; nothing is sent when there are none);
    {"type":"final","seq","text","ms",...} the committed segment's transcript ("batch": true = use /stt instead);
    {"type":"error","error"}.
    `score(seg_text, prefix, final)` filters the words and returns (text, extra dict) on the server's side (the
    end-of-turn score of prefix + text, the knowledge prefetch); text "" = nothing to hear, extra {"batch": True}
    = this segment needs the batch recogniser. final: True = the transcript, False = the words at the commit,
    None = a later streamed update (scored, no knowledge prefetch)."""

    def __init__(self, browser: WS, key: str, *, prompt_fn=None, score=None, model: str = RT_MODEL, log=None):
        self.b, self.key, self.model = browser, key, model
        self.prompt_fn, self.score, self.log = prompt_fn, score, log or (lambda *_: None)
        self.lock = threading.Lock()
        self.queue: list[dict] = []        # commits waiting for their item_id: {"seq","prefix","t"}
        self.items: dict[str, dict] = {}   # item_id -> commit
        self.deltas: dict[str, str] = {}   # item_id -> words streamed so far
        self.done_items: set[str] = set()  # live items already handed to a commit (late deltas are not "live")
        self.live_item = ""                # the segment being spoken (deltas before its commit)
        self.by_live: dict[str, dict] = {} # item_id of a committed segment's streamed words -> its commit
        self.up: Upstream | None = None
        self.t0 = time.time()
        self.stats = {"commits": 0, "finals": 0, "early": 0, "audio_bytes": 0}

    def _send(self, obj: dict) -> None:
        try:
            self.b.send_json(obj)
        except WSClosed:
            pass

    @staticmethod
    def _too_long(c: dict, text: str, early: bool = False) -> bool:
        """More words than the committed audio can hold (~4 words a second; streamed, unfinished words 2.5): the model
        wrote its prompt or invented a sentence (2026-12-03 test: a 0.3 s "haan" came back as the whole 20-word
        Hinglish prompt; its streamed start "Haan, ji, meri ga" was 4 words from 1.0 s). The committed audio has ~0.5 s of pre-roll and ~0.25 s of quiet around the voice."""
        a = float(c.get("audio_s") or 0)
        if early and a < SHORT_S:
            return True        # a short answer ("haan", "ok"): its streamed start is never trusted, the transcript is
        return len(text.split()) > (2.5 * a + 1 if early else 4 * a + 3)

    def _final(self, c: dict, text: str, ms: int, batch: bool = False) -> None:
        if text and self._too_long(c, text):
            # not the batch path: the same model with the same prompt invents the same sentence there (seen in the
            # batch run of that test); nothing heard, the customer says it again
            self.log(f"[rt-stt] {len(text.split())} words from {c.get('audio_s', 0):.1f}s of audio: dropped")
            text = ""
        extra: dict = {}
        if text and self.score:
            text, extra = self.score(text, c.get("prefix") or "", True)
        if batch:
            extra["batch"] = True
        self.stats["finals"] += 1
        self._send({"type": "final", "seq": c["seq"], "text": text, "ms": ms, **extra})

    def _on(self, ev: dict) -> None:
        t = ev.get("type", "")
        if t == "input_audio_buffer.committed":
            with self.lock:
                c = self.queue.pop(0) if self.queue else {"seq": -1, "prefix": "", "t": time.perf_counter()}
                self.items[ev.get("item_id", "")] = c
        elif t == "conversation.item.input_audio_transcription.delta":
            iid = ev.get("item_id", "")
            with self.lock:
                self.deltas[iid] = self.deltas.get(iid, "") + (ev.get("delta") or "")
                c = self.by_live.get(iid) or self.items.get(iid)   # a committed segment (gpt-4o-*: all its words)
                live = c is None and iid not in self.done_items
                if live:
                    self.live_item = iid
                text = self.deltas[iid].strip()
            if live:
                self._send({"type": "delta", "text": text})
            elif c is not None and not c.get("final") and not self._too_long(c, text, True):
                # words of a committed segment still streaming in (the model runs ~0.3-0.5 s behind the voice):
                # the card judges the turn again with them, before the exact transcript is there
                extra: dict = {}
                if self.score:
                    text, extra = self.score(text, c["prefix"], None)
                if text and not extra.get("batch"):
                    self._send({"type": "early", "seq": c["seq"], "text": text, **extra})
        elif t in ("conversation.item.input_audio_transcription.completed",
                   "conversation.item.input_audio_transcription.failed"):
            iid = ev.get("item_id", "")
            with self.lock:
                c = self.items.pop(iid, None)
                self.deltas.pop(iid, None)
                self.by_live.pop(iid, None)
            if c is None:
                return
            c["final"] = True
            ms = int((time.perf_counter() - c["t"]) * 1000)
            if t.endswith("failed"):
                self.log(f"[rt-stt] transcription failed: {str(ev.get('error'))[:200]}")
                return self._final(c, "", ms, batch=True)
            self._final(c, (ev.get("transcript") or "").strip(), ms)
        elif t == "error":
            err = ev.get("error") or {}
            msg = str(err.get("message") or err)[:300]
            self.log(f"[rt-stt] upstream error: {msg}")
            # a commit the API refused (an empty / too short buffer): answer that commit with nothing
            if "buffer" in msg.lower() and "commit" in msg.lower():
                with self.lock:
                    c = self.queue.pop(0) if self.queue else None
                if c:
                    self._final(c, "", 0)
                return
            self._send({"type": "error", "error": msg[:160]})
        elif t == "_closed":
            with self.lock:
                left = self.queue + list(self.items.values())
                self.queue, self.items = [], {}
            for c in left:                    # anything still waiting goes to the batch path
                self._final(c, "", 0, batch=True)
            self._send({"type": "error", "error": "upstream closed"})

    def _commit(self, msg: dict) -> None:
        c = {"seq": msg.get("seq", -1), "prefix": str(msg.get("prefix") or "")[:2000], "t": time.perf_counter()}
        with self.lock:
            c["audio_s"] = self.up.pending / (RATE * 2)
            enough = self.up.pending >= MIN_COMMIT_BYTES
            live_iid, self.live_item = self.live_item, ""
            early = self.deltas.get(live_iid, "").strip() if live_iid else ""
            if live_iid:
                if len(self.done_items) > 200:
                    self.done_items = set()
                self.done_items.add(live_iid)
                if enough:
                    self.by_live[live_iid] = c
            if enough:
                self.queue.append(c)
        if not self.up.commit():
            return self._final(c, "", 0)
        self.stats["commits"] += 1
        if early and not self._too_long(c, early, True):
            extra: dict = {}
            if self.score:
                early, extra = self.score(early, c["prefix"], False)
            if early and not extra.get("batch"):
                self.stats["early"] += 1
                self._send({"type": "early", "seq": c["seq"], "text": early, **extra})

    def run(self) -> None:
        try:
            self.up = Upstream(self.key, self.model, self.prompt_fn() if self.prompt_fn else None, self._on)
        except (OSError, WSClosed) as ex:
            self.log(f"[rt-stt] upstream connect failed: {str(ex)[:200]}")
            self._send({"type": "error", "error": "upstream unavailable"})
            self.b.close()
            return
        try:
            self._send({"type": "ready", "model": self.model, "rate": RATE})
            while time.time() - self.t0 < MAX_S:
                op, data = self.b.recv()
                if not self.up.alive:
                    break
                if op == OP_BIN:
                    self.stats["audio_bytes"] += len(data)
                    self.up.append(data)
                    continue
                try:
                    msg = json.loads(data)
                except ValueError:
                    continue
                kind = msg.get("type")
                if kind == "commit":
                    self._commit(msg)
                elif kind == "clear":
                    with self.lock:
                        if self.live_item:
                            self.done_items.add(self.live_item)
                        self.live_item = ""
                    self.up.clear()
                elif kind == "start" and self.prompt_fn:
                    self.up.set_prompt(self.prompt_fn())
        except (WSClosed, OSError):
            pass
        finally:
            if self.up:
                self.up.close()
            self.b.close()
