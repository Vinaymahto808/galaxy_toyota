"""Persistent Edge TTS websockets (2026-11-28, "every sentence pays a TLS handshake").

edge-tts opens a new aiohttp session + websocket for every Communicate(); the TLS + ws handshake costs
0.48-0.54 s per sentence. A reused socket answers in 0.16-0.22 s to first audio, survives ~30 s idle and is
closed by Edge after ~60 s idle. This module keeps a few sockets open on one background asyncio loop and
speaks the same protocol edge-tts 7.x does (speech.config once per socket, one SSML turn at a time,
turn.end closes a turn). Word offsets restart near 0.1 s per turn, so they need no rebasing.

Public API (thread safe, call from any thread):
    stream(text, voice, rate, pitch, words) -> Iterator[bytes]   MP3 chunks, audio-24khz-48kbitrate-mono-mp3
    warm()                                                       start the loop and open the warm sockets
`stream` raises PoolError BEFORE yielding anything when the pool cannot serve (the caller falls back to plain
edge-tts); a failure after audio started drops that socket and raises PoolStreamError.

Env:
    HUMAN_BOT_EDGE_POOL_WARM      idle sockets kept open and ready (default 3)
    HUMAN_BOT_EDGE_POOL_MAX       hard cap on open sockets, overflow beyond warm closes after use (default 8)
    HUMAN_BOT_EDGE_POOL_IDLE_S    reopen a socket idle longer than this (default 25)
    HUMAN_BOT_EDGE_POOL_LINGER_S  stop keeping sockets warm after this long without requests (default 900)
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
import time
from typing import Iterator
from xml.sax.saxutils import escape, unescape

WARM = max(0, int(os.getenv("HUMAN_BOT_EDGE_POOL_WARM", "3")))
MAX_OPEN = max(1, int(os.getenv("HUMAN_BOT_EDGE_POOL_MAX", "8")))
IDLE_S = float(os.getenv("HUMAN_BOT_EDGE_POOL_IDLE_S", "25"))
LINGER_S = float(os.getenv("HUMAN_BOT_EDGE_POOL_LINGER_S", "900"))
CONNECT_TIMEOUT_S = 6.0
FIRST_AUDIO_TIMEOUT_S = 5.0    # per attempt; a healthy reused socket answers in ~0.2 s
PRE_AUDIO_BUDGET_S = 9.0       # give up (PoolError -> plain path) if no audio after this long overall
TOTAL_DEADLINE_S = 30.0        # same overall budget as the plain _edge_stream path
_TICKS = 10_000_000
_MP3_BPS = 48_000


class PoolError(RuntimeError):
    """The pool could not serve this request; nothing was yielded, fall back to plain edge-tts."""


class PoolStreamError(RuntimeError):
    """The socket failed after audio had started (that socket is dropped)."""


class _Conn:
    __slots__ = ("ws", "opened", "last_used", "turns")

    def __init__(self, ws):
        self.ws = ws
        self.opened = self.last_used = time.monotonic()
        self.turns = 0

    def usable(self) -> bool:
        return not self.ws.closed and time.monotonic() - self.last_used < IDLE_S


class _Pool:
    def __init__(self):
        import edge_tts  # noqa: F401  (fail fast with ImportError -> PoolError in stream())
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="edge-pool", daemon=True)
        self.idle: list[_Conn] = []
        self.n_open = 0            # open + opening sockets (idle and busy)
        self.n_opening = 0
        self.last_request = time.monotonic()
        self.session = None
        self.thread.start()

    # ------------------------------------------------------------------ loop plumbing
    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.create_task(self._maintain())
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def _session(self):
        import aiohttp
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                trust_env=True,
                timeout=aiohttp.ClientTimeout(total=None, connect=None, sock_connect=CONNECT_TIMEOUT_S, sock_read=60))
        return self.session

    # ------------------------------------------------------------------ sockets
    async def _open(self) -> _Conn:
        import aiohttp
        from edge_tts import communicate as C
        from edge_tts.constants import SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL
        from edge_tts.drm import DRM

        session = await self._session()
        for attempt in (0, 1):
            try:
                ws = await asyncio.wait_for(session.ws_connect(
                    f"{WSS_URL}&ConnectionId={C.connect_id()}"
                    f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
                    compress=15, headers=DRM.headers_with_muid(WSS_HEADERS), ssl=C._SSL_CTX), CONNECT_TIMEOUT_S)  # noqa: SLF001
                break
            except aiohttp.ClientResponseError as e:  # 403 = clock skew; edge-tts corrects it and retries once
                if e.status != 403 or attempt:
                    raise
                DRM.handle_client_response_error(e)
        await ws.send_str(
            f"X-Timestamp:{C.date_to_string()}\r\n"
            "Content-Type:application/json; charset=utf-8\r\n"
            "Path:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{'
            '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"true"},'
            '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')
        return _Conn(ws)

    async def _open_counted(self) -> _Conn | None:
        """Open one socket; the caller has already reserved the slot in n_open/n_opening."""
        try:
            return await self._open()
        except Exception:  # noqa: BLE001
            self.n_open -= 1
            return None
        finally:
            self.n_opening -= 1

    async def _drop(self, c: _Conn):
        self.n_open -= 1
        try:
            await asyncio.wait_for(c.ws.close(), 2)
        except Exception:  # noqa: BLE001
            pass

    async def _acquire(self, fresh_only: bool = False) -> _Conn | None:
        give_up = time.monotonic() + 3.0
        while True:
            while self.idle and not fresh_only:
                c = self.idle.pop()  # most recently used first
                if c.usable():
                    return c
                await self._drop(c)
            if self.n_open < MAX_OPEN:
                break
            if time.monotonic() > give_up:   # at the cap: wait briefly for a socket to come free, else PoolError
                return None
            await asyncio.sleep(0.03)
        self.n_open += 1
        self.n_opening += 1
        return await self._open_counted()

    async def _release(self, c: _Conn):
        c.last_used = time.monotonic()
        if c.ws.closed or len(self.idle) >= max(WARM, 1):
            await self._drop(c)
        else:
            self.idle.append(c)

    async def _maintain(self):
        """Every 2 s: close sockets idle > IDLE_S, top the warm set back up while requests are recent."""
        while True:
            try:
                stale = [c for c in self.idle if not c.usable()]
                self.idle = [c for c in self.idle if c not in stale]   # no await before this: list stays consistent
                for c in stale:
                    await self._drop(c)
                if time.monotonic() - self.last_request < LINGER_S:
                    need = WARM - len(self.idle) - self.n_opening
                    for _ in range(max(0, min(need, MAX_OPEN - self.n_open))):
                        self.n_open += 1
                        self.n_opening += 1
                        self.loop.create_task(self._open_into_idle())
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(2.0)

    async def _open_into_idle(self):
        c = await self._open_counted()
        if c is not None:
            self.idle.append(c)

    # ------------------------------------------------------------------ one request
    async def run(self, text: str, voice: str, rate: str, pitch: str, out: "queue.Queue", cancelled: threading.Event):
        """Pushes ("audio", bytes) / ("word", tuple) / ("end", None) / ("error", exc, started) into `out`."""
        from edge_tts import communicate as C
        from edge_tts.data_classes import TTSConfig

        self.last_request = time.monotonic()
        try:
            cfg = TTSConfig(voice, rate, "+0%", pitch, "WordBoundary")
            parts = list(C.split_text_by_byte_length(escape(C.remove_incompatible_characters(text)), 4096))
        except Exception as e:  # noqa: BLE001
            out.put(("error", e, False))
            return
        started = False                 # audio already handed to the consumer -> no silent retry
        cum_bytes = 0
        t_start = time.monotonic()
        for part in parts:
            attempt = 0
            while True:
                c = await self._acquire(fresh_only=attempt > 0)
                if c is None:
                    out.put(("error", PoolError("no socket available"), started))
                    return
                try:
                    part_bytes, got_audio = await self._turn(c, cfg, part, cum_bytes, out, cancelled, [], started, t_start)
                except Exception as e:  # noqa: BLE001
                    await self._drop(c)
                    part_started = getattr(e, "_pool_started", False)
                    if not (started or part_started) and attempt == 0 and time.monotonic() - t_start < PRE_AUDIO_BUDGET_S / 2:
                        attempt += 1      # stale socket before any audio: retry once on a brand new one
                        continue
                    out.put(("error", e, started or part_started))
                    return
                await self._release(c)
                started = started or got_audio
                cum_bytes += part_bytes
                break
        out.put(("end", None))

    async def _turn(self, c: _Conn, cfg, part: str, cum_bytes: int, out, cancelled, pending_words, started, t_start):
        import aiohttp
        from edge_tts import communicate as C

        c.turns += 1
        comp = cum_bytes * 8 * _TICKS // _MP3_BPS   # edge-tts offset compensation across 4096-byte text parts
        await c.ws.send_str(C.ssml_headers_plus_data(C.connect_id(), C.date_to_string(), C.mkssml(cfg, part)))
        part_bytes = 0
        got_audio = False
        deadline = t_start + TOTAL_DEADLINE_S
        while True:
            budget = deadline - time.monotonic()
            if not (started or got_audio):
                budget = min(budget, FIRST_AUDIO_TIMEOUT_S, t_start + PRE_AUDIO_BUDGET_S - time.monotonic())
            try:
                msg = await c.ws.receive(timeout=max(0.05, budget))
            except Exception as e:  # noqa: BLE001  (asyncio.TimeoutError included)
                e._pool_started = got_audio  # type: ignore[attr-defined]
                raise
            if msg.type == aiohttp.WSMsgType.TEXT:
                raw = msg.data.encode("utf-8")
                hdr_end = raw.find(b"\r\n\r\n")
                headers, data = C.get_headers_and_data(raw, hdr_end)
                path = headers.get(b"Path")
                if path == b"audio.metadata":
                    for meta in json.loads(data)["Metadata"]:
                        if meta["Type"] in ("WordBoundary", "SentenceBoundary"):
                            w = ((meta["Data"]["Offset"] + comp) / 1e7, meta["Data"]["Duration"] / 1e7,
                                 unescape(meta["Data"]["text"]["Text"]))
                            if started or got_audio:
                                if not cancelled.is_set():
                                    out.put(("word", w))
                            else:
                                pending_words.append(w)
                            break   # edge-tts takes the first boundary of each metadata message
                elif path == b"turn.end":
                    for w in pending_words:   # turn with no audio at all: still report its words
                        out.put(("word", w))
                    pending_words.clear()
                    return part_bytes, got_audio
            elif msg.type == aiohttp.WSMsgType.BINARY:
                d = msg.data
                if len(d) < 2:
                    continue
                hl = int.from_bytes(d[:2], "big")
                if hl > len(d):
                    continue
                headers, data = C.get_headers_and_data(d, hl)
                if headers.get(b"Path") != b"audio" or headers.get(b"Content-Type") != b"audio/mpeg" or not data:
                    continue
                if not (started or got_audio):
                    for w in pending_words:
                        out.put(("word", w))
                    pending_words.clear()
                got_audio = True
                part_bytes += len(data)
                if not cancelled.is_set():
                    out.put(("audio", data))
            else:  # CLOSE / CLOSING / CLOSED / ERROR
                e = ConnectionError(f"edge socket {msg.type.name}")
                e._pool_started = got_audio  # type: ignore[attr-defined]
                raise e


_POOL: _Pool | None = None
_POOL_LOCK = threading.Lock()


def _pool() -> _Pool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = _Pool()
        return _POOL


def warm() -> None:
    """Start the loop thread; the maintainer opens WARM sockets within ~0.5 s."""
    _pool()


def stream(text: str, voice: str, rate: str, pitch: str, words: list | None = None) -> Iterator[bytes]:
    """MP3 chunks for `text`. Raises PoolError before the first chunk if the pool can't serve."""
    try:
        p = _pool()
    except Exception as e:  # noqa: BLE001
        raise PoolError(f"pool start: {type(e).__name__}: {e}") from e
    out: queue.Queue = queue.Queue()
    cancelled = threading.Event()
    p.submit(p.run(text, voice, rate, pitch, out, cancelled))
    return _consume(out, cancelled, words)


def _consume(out: "queue.Queue", cancelled: threading.Event, words: list | None) -> Iterator[bytes]:
    t0 = time.monotonic()
    started = False
    try:
        while True:
            limit = (PRE_AUDIO_BUDGET_S + 1.0) if not started else TOTAL_DEADLINE_S + 1.0
            try:
                item = out.get(timeout=max(0.05, t0 + limit - time.monotonic()))
            except queue.Empty:
                if not started:
                    raise PoolError("no audio from pool in time") from None
                raise PoolStreamError("edge pool: stream stalled") from None
            kind = item[0]
            if kind == "audio":
                started = True
                yield item[1]
            elif kind == "word":
                if words is not None:
                    words.append(item[1])
            elif kind == "end":
                return
            else:  # error
                exc, was_started = item[1], item[2]
                if not (started or was_started):
                    raise PoolError(f"{type(exc).__name__}: {exc}") from exc
                raise PoolStreamError(f"edge pool {type(exc).__name__}: {exc}") from exc
    finally:
        cancelled.set()   # consumer gone: the turn still drains to turn.end so the socket can be reused
