"""Keep-alive HTTPS connections for the cloud calls in the voice loop (Groq LLM + Whisper, Gemini, OpenAI-compatible),
and a DNS guard so an outage fails fast instead of stalling a turn.

LATENCY 2026-12-01: urllib opened a new TCP + TLS connection for every LLM and STT request (~150-400 ms from this box
before the first byte could even be asked for). A pooled socket that is still open skips both. The pool keeps a few
idle connections per host for up to POOL_IDLE_S (the providers close idle sockets after ~60 s); warm() opens them at
start-up and keep_warm() pings them so the first customer turn finds them open.

DNS: socket.getaddrinfo has no timeout. During the 2026-11 internet/DNS outage one turn waited ~70 s with no answer:
every new connection (STT, LLM, TTS) sat in the resolver. resolve_ok() runs the lookup on a helper thread with a short
deadline; when it does not answer in time the caller fails at once (fallback / graceful line) instead of hanging.
"""
from __future__ import annotations

import http.client
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
from typing import Iterator

POOL_IDLE_S = 50.0
POOL_MAX_PER_HOST = 4
DNS_TIMEOUT_S = 2.0
DNS_FRESH_S = 300.0          # a host resolved this recently is not looked up again by the guard (the OS caches it)

_POOL: dict[tuple[str, str], list[tuple[http.client.HTTPConnection, float]]] = {}
_LOCK = threading.Lock()
_DNS_OK: dict[str, float] = {}
STATS = {"reused": 0, "new": 0, "dns_fail": 0}


class NetUnavailable(OSError):
    pass


def resolve_ok(host: str, timeout: float = DNS_TIMEOUT_S) -> bool:
    """True when `host` resolves within `timeout` (or did so recently)."""
    if not host or host.replace(".", "").isdigit() or host in ("localhost",):
        return True
    if time.monotonic() - _DNS_OK.get(host, -1e9) < DNS_FRESH_S:
        return True
    out: dict = {}

    def run() -> None:
        try:
            out["ok"] = bool(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except OSError:
            out["ok"] = False

    t = threading.Thread(target=run, daemon=True, name="dns-guard")
    t.start()
    t.join(timeout)
    if out.get("ok"):
        _DNS_OK[host] = time.monotonic()
        return True
    STATS["dns_fail"] += 1
    return False


def _new(scheme: str, host: str, timeout: float):
    hostname = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if not resolve_ok(hostname):
        raise NetUnavailable(f"dns: {hostname} did not resolve within {DNS_TIMEOUT_S:g} s")
    STATS["new"] += 1
    cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    return cls(host, timeout=timeout)


def get(scheme: str, host: str, timeout: float):
    """(connection, reused)"""
    with _LOCK:
        idle = _POOL.get((scheme, host)) or []
        while idle:
            conn, ts = idle.pop()
            if time.monotonic() - ts < POOL_IDLE_S and conn.sock is not None:
                conn.timeout = timeout
                try:
                    conn.sock.settimeout(timeout)
                except OSError:
                    conn.close()
                    continue
                STATS["reused"] += 1
                return conn, True
            conn.close()
    return _new(scheme, host, timeout), False


def put(scheme: str, host: str, conn) -> None:
    with _LOCK:
        idle = _POOL.setdefault((scheme, host), [])
        if len(idle) < POOL_MAX_PER_HOST and conn.sock is not None:
            idle.append((conn, time.monotonic()))
            return
    conn.close()


def request(method: str, url: str, body: bytes | None, headers: dict, timeout: float):
    """(conn, response) with a pooled connection; a pooled socket the server already closed is retried once on a
    new one. Raises urllib.error.HTTPError for a non-2xx status (same text as urllib: "HTTP Error 429: ...", which
    the providers' circuit breaker reads), NetUnavailable / OSError for network failures."""
    u = urllib.parse.urlsplit(url)
    path = u.path + (("?" + u.query) if u.query else "")
    for attempt in (1, 2):
        conn, reused = get(u.scheme, u.netloc, timeout)
        try:
            conn.request(method, path, body, headers)
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as ex:
            conn.close()
            if reused and attempt == 1:
                continue
            if isinstance(ex, OSError):
                raise
            raise OSError(f"{type(ex).__name__}: {ex}") from None
        if 200 <= resp.status < 300:
            return conn, resp
        detail = resp.read()[:400]
        conn.close()
        raise urllib.error.HTTPError(url, resp.status, f"{resp.reason} {detail.decode('utf-8', 'ignore')}",
                                     resp.headers, None)
    raise OSError("unreachable")


def lines(method: str, url: str, body: bytes | None, headers: dict, timeout: float,
          on_headers=None) -> Iterator[bytes]:
    """Response lines as they arrive (SSE). The connection goes back to the pool only when the body was read to the
    end; a reader that stops early (barge-in, deadline) closes it. `on_headers(resp.headers)`: called once the
    status is 2xx (LATENCY 2026-12-02: Groq's x-ratelimit-* headers, client.py _groq_note_quota)."""
    u = urllib.parse.urlsplit(url)
    conn, resp = request(method, url, body, headers, timeout)
    if on_headers is not None:
        try:
            on_headers(resp.headers)
        except Exception:  # noqa: BLE001 - bookkeeping only
            pass
    done = False
    try:
        while True:
            line = resp.readline()
            if not line:
                break
            yield line
        done = True
    finally:
        if done and not resp.will_close:
            put(u.scheme, u.netloc, conn)
        else:
            conn.close()


def read_all(method: str, url: str, body: bytes | None, headers: dict, timeout: float) -> bytes:
    u = urllib.parse.urlsplit(url)
    conn, resp = request(method, url, body, headers, timeout)
    try:
        data = resp.read()
    except BaseException:
        conn.close()
        raise
    if resp.will_close:
        conn.close()
    else:
        put(u.scheme, u.netloc, conn)
    return data


def warm(urls: list[str], timeout: float = 5.0) -> None:
    """Open (TLS handshake included) one idle connection per host, so the first request reuses it."""
    for url in urls:
        u = urllib.parse.urlsplit(url)
        try:
            conn = _new(u.scheme, u.netloc, timeout)
            conn.connect()
            put(u.scheme, u.netloc, conn)
        except Exception as ex:  # noqa: BLE001 - only a warm-up
            print(f"[net] warm-up of {u.netloc} failed: {str(ex)[:100]}", file=sys.stderr, flush=True)


def has_idle(url: str, min_left_s: float = 15.0) -> bool:
    """An idle pooled connection to this host that stays usable for at least `min_left_s`."""
    u = urllib.parse.urlsplit(url)
    with _LOCK:
        return any(time.monotonic() - ts < POOL_IDLE_S - min_left_s for _c, ts in _POOL.get((u.scheme, u.netloc), []))
