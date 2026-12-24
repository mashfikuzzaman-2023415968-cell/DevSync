"""Hold notification streams open during a load run (plan §9; D460, D489).

k6 can't keep a Server-Sent Events stream open and read it, so this small standard-library script
does: one stream per account (the app allows 3 per user), each from a source address of the load
network (Nginx allows 50 connections per address), through Nginx over HTTPS like a browser.
It counts the heartbeats each stream receives (every 20 s) and every error, reconnects after a
drop, and writes a JSON report. It never prints a session token.

Runs in the backend image inside k6's network namespace (load_run.py):

    python sse_holders.py --sessions /out/sessions-mixed.json --group mixed --count 100 \
        --seconds 600 --ips 172.28.2.47-172.28.2.146 --out /out/sse-mixed.json

Exit 0 when every stream opened, none failed, and (runs of 25 s or more) each got a heartbeat.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import socket
import ssl
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

NGINX = ("172.28.0.2", 8443)
HOST = "localhost:8443"
PATH = "/api/v1/notifications/stream"
HEARTBEAT = b": heartbeat"
HTTP_OK = 200
MIN_BEAT_SECONDS = 25  # shorter runs may end before the first heartbeat (every 20 s)


@dataclass
class Stream:
    index: int
    opened: int = 0  # successful connections (200 and a text/event-stream body)
    heartbeats: int = 0
    events: int = 0
    server_closed: int = 0  # the server ended the stream (SSE_MAX_SECONDS, a restart)
    errors: int = 0  # refused, reset, timed out or a status other than 200
    last_error: str = ""  # what, in which phase, and when (seconds after the holders started)


def address_range(spec: str) -> list[str]:
    """`a.b.c.d-w.x.y.z` → every address from the first to the last, inclusive."""
    first, _, last = spec.partition("-")
    lo, hi = ipaddress.IPv4Address(first), ipaddress.IPv4Address(last or first)
    if hi < lo:
        raise ValueError("the range ends before it starts")
    return [str(ipaddress.IPv4Address(n)) for n in range(int(lo), int(hi) + 1)]


def request_bytes(session: str) -> bytes:
    return (
        f"GET {PATH} HTTP/1.1\r\nHost: {HOST}\r\nAccept: text/event-stream\r\n"
        f"Cookie: __Host-ds_session={session}\r\nUser-Agent: devsync-sse-holder\r\n"
        "Cache-Control: no-cache\r\nConnection: keep-alive\r\n\r\n"
    ).encode()


def status_of(head: bytes) -> int:
    """The status code of an HTTP/1.1 response head, 0 if it isn't one."""
    try:
        return int(head.split(b"\r\n", 1)[0].split(b" ")[1])
    except (IndexError, ValueError):
        return 0


def count_lines(chunk: bytes, stream: Stream) -> None:
    for line in chunk.split(b"\n"):
        if line.startswith(HEARTBEAT):
            stream.heartbeats += 1
        elif line.startswith(b"data:"):
            stream.events += 1


def _tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    # The load stack's certificate is the local development one; this tool talks only to the
    # load network's Nginx (a fixed address), like k6's insecureSkipTLSVerify (D460).
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def hold(
    stream: Stream, session: str, source: str, ctx: ssl.SSLContext, *, began: float, deadline: float
) -> None:
    while time.monotonic() < deadline:
        phase = "connect"
        try:
            raw = socket.create_connection(NGINX, timeout=10, source_address=(source, 0))
            phase = "tls"
            with ctx.wrap_socket(raw, server_hostname="localhost") as sock:
                sock.settimeout(45)  # heartbeats every 20 s; Nginx's own limit is 60 s
                phase = "head"
                sock.sendall(request_bytes(session))
                head = b""
                while b"\r\n\r\n" not in head:
                    part = sock.recv(4096)
                    if not part:
                        break
                    head += part
                status = status_of(head)
                if status != HTTP_OK:
                    stream.errors += 1
                    stream.last_error = f"status {status}"
                    time.sleep(2)
                    continue
                stream.opened += 1
                phase = "body"
                count_lines(head.split(b"\r\n\r\n", 1)[-1], stream)
                while time.monotonic() < deadline:
                    chunk = sock.recv(4096)
                    if not chunk:
                        stream.server_closed += 1
                        break
                    count_lines(chunk, stream)
        except (OSError, ssl.SSLError) as exc:
            if time.monotonic() >= deadline:
                break
            stream.errors += 1
            at = time.monotonic() - began
            stream.last_error = f"{type(exc).__name__} in {phase} at {at:.0f} s"
            time.sleep(1)


def summary(streams: list[Stream], seconds: int) -> dict[str, Any]:
    opened = sum(1 for s in streams if s.opened)
    beating = sum(1 for s in streams if s.heartbeats)
    failed = sum(1 for s in streams if s.errors)
    beats_ok = seconds < MIN_BEAT_SECONDS or beating == len(streams)
    ok = opened == len(streams) and failed == 0 and beats_ok
    return {
        "streams": len(streams),
        "opened": opened,
        "with_heartbeat": beating,
        "with_errors": failed,
        "heartbeats": sum(s.heartbeats for s in streams),
        "server_closed": sum(s.server_closed for s in streams),
        "seconds": seconds,
        "ok": ok,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sessions", type=Path, required=True)
    p.add_argument("--group", required=True)
    p.add_argument("--count", type=int, default=100)
    p.add_argument("--seconds", type=int, required=True)
    p.add_argument("--ips", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    accounts = json.loads(a.sessions.read_text(encoding="utf-8"))[a.group][: a.count]
    sources = address_range(a.ips)
    streams = [Stream(i) for i in range(len(accounts))]
    began = time.monotonic()
    deadline = began + a.seconds
    ctx = _tls()
    threads = [
        threading.Thread(target=hold, daemon=True,
                         args=(s, acc["session"], sources[i % len(sources)], ctx),
                         kwargs={"began": began, "deadline": deadline})
        for i, (s, acc) in enumerate(zip(streams, accounts, strict=True))
    ]  # fmt: skip
    for t in threads:
        t.start()
        time.sleep(0.05)  # 20 new streams a second, under Nginx's per-address request rate
    for t in threads:
        t.join(a.seconds + 60)
    result = {"summary": summary(streams, a.seconds), "streams": [asdict(s) for s in streams]}
    a.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print("sse_holders:", json.dumps(result["summary"]))
    return 0 if result["summary"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
