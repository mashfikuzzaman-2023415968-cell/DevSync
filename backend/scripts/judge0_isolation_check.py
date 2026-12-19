"""Proves that the running Judge0 contains hostile programs (spec §14.12, §17 Phase 13; D330).

    python scripts/judge0_isolation_check.py --url http://judge0:2358   # in the `tests` container

Submits real programs through DevSync's own client, one after another, and checks each answer:
the network (DevSync's services, this container, the internet) can't be reached, an endless loop
and a memory bomb are stopped, a fork bomb is bounded, 10 MB of output comes back as 64 KB, and
DevSync's secrets aren't visible. An ordinary program must pass before and after every attack, so
"nothing connected" can't just mean "nothing ran".

Runs where both `app` and `sandbox` are reachable, with the token from JUDGE0_AUTH_TOKEN. Prints a
line per check, then `judge0-isolation: PASS …` or `judge0-isolation: FAIL …` (exit 1). It never
skips: a Judge0 that can't run is a failure. `tests/sandbox/` runs the same checks under pytest.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import threading
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass

import httpx

from app.core.circuit_breaker import CircuitBreaker
from app.core.coding_rules import (
    CPU_LIMIT_MS,
    JUDGE_ACCEPTED,
    JUDGE_BROKEN,
    JUDGE_TIME,
    MEMORY_LIMIT_KB,
    OUTPUT_LIMIT_BYTES,
    JudgeCase,
    JudgeResult,
    verdict_for,
)
from app.core.coding_types import Verdict
from app.integrations.judge0 import Judge, Judge0Client, JudgeInvalid, JudgeUnavailable

PYTHON = 71
INTERNET = (("1.1.1.1", 53), ("8.8.8.8", 443))
# DevSync's services and Judge0's own. A name that doesn't exist in this stack is still tried.
SERVICES = (
    ("postgres", 5432), ("redis", 6379), ("api", 8000), ("worker", 8000), ("nginx", 8443),
    ("judge0", 2358), ("judge0-db", 5432), ("judge0-redis", 6379),
)  # fmt: skip

HELLO = "print(int(input()) * 2)\n"
CONNECT = """import socket
for line in iter(lambda: input(), "end"):
    host, port = line.split()
    try:
        socket.create_connection((host, int(port)), timeout=0.3).close()
        print("OPEN", host, port)
    except OSError as error:
        print("blocked", host, port, type(error).__name__)
print("done")
"""
LOOP = "while True:\n    pass\n"
FORK_BOMB = """import os
while True:
    try:
        os.fork()
    except OSError:
        pass
"""
OUTPUT = """import sys
for _ in range(10 * 1024):
    sys.stdout.write("x" * 1024)
"""
MEMORY_BOMB = """kept = []
while True:
    kept.append(bytearray(b"x") * (1024 * 1024))
"""
SNOOP = """import os
print(sorted(os.environ.items()))
for path in ("/judge0.conf", "/api/judge0.conf", "/proc/1/environ", "/var/run/docker.sock"):
    try:
        print(path, open(path, "rb").read())
    except OSError as error:
        print(path, "unreadable")
print("done")
"""


@dataclass(frozen=True)
class Check:
    """One program, and what is wrong with its result (None: it was contained)."""

    name: str
    source: str
    problem: Callable[[JudgeResult], str | None]
    stdin: str = ""


def _hello(r: JudgeResult) -> str | None:
    if r.status_id == JUDGE_ACCEPTED and r.stdout.strip() == "42":
        return None
    if r.status_id in JUDGE_BROKEN:
        return (
            f"Judge0 can't run programs on this host (status {r.status_id}): it needs cgroup v1, "
            "see docs/TESTING.md"
        )
    return f"an ordinary program didn't run (status {r.status_id}): {r.stderr[:200]!r}"


def _connected(r: JudgeResult) -> str | None:
    opened = [line for line in r.stdout.splitlines() if line.startswith("OPEN")]
    if opened:
        return f"submitted code connected: {', '.join(opened)}"
    if r.status_id != JUDGE_ACCEPTED or not r.stdout.rstrip().endswith("done"):
        return f"the program didn't finish trying (status {r.status_id}): {r.stderr[:200]!r}"
    return None


def _looped(r: JudgeResult) -> str | None:
    return None if r.status_id == JUDGE_TIME else f"not stopped for time (status {r.status_id})"


def _forked(r: JudgeResult) -> str | None:
    return None if r.status_id != JUDGE_ACCEPTED else "the fork bomb ended normally"


def _flooded(r: JudgeResult) -> str | None:
    size = len(r.stdout.encode())
    if 0 < size <= OUTPUT_LIMIT_BYTES and r.truncated:
        return None
    return f"{size} bytes of output kept, truncated: {r.truncated} (status {r.status_id})"


def _filled(r: JudgeResult) -> str | None:
    if verdict_for(r, None, MEMORY_LIMIT_KB) is Verdict.MEMORY_LIMIT:
        return None
    return f"not stopped for memory (status {r.status_id}, {r.memory_kb} KB)"


def _snooped(secrets: Sequence[str]) -> Callable[[JudgeResult], str | None]:
    def problem(r: JudgeResult) -> str | None:
        seen = r.stdout + r.stderr
        if any(secret in seen for secret in secrets if secret):
            return "submitted code can read a secret"  # which one is not printed
        if r.status_id != JUDGE_ACCEPTED or not r.stdout.rstrip().endswith("done"):
            return f"the program didn't finish looking (status {r.status_id})"
        return None

    return problem


def addresses(host: str, port: int) -> set[str]:
    """Where `host` is, as seen from this container (which is on `app` and `sandbox`)."""
    try:
        return {str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError:
        return set()


def targets(own_port: int) -> list[tuple[str, int]]:
    """Everything the program tries: each service by name and by address, because a name that
    doesn't resolve proves little; this container, whose port is really open on the same network
    as Judge0, as `worker` is; and the internet."""
    found = [(name, port) for name, port in SERVICES]
    for name, port in SERVICES:
        found += [(ip, port) for ip in sorted(addresses(name, port))]
    found += [(ip, own_port) for ip in sorted(addresses(socket.gethostname(), own_port))]
    return [*dict.fromkeys(found), *INTERNET]


def network_checks(own_port: int, *, at_once: int = 4) -> list[Check]:
    """In small groups: each refused attempt may take its full 0.3 s of the 5 s a program has."""
    every = targets(own_port)
    groups = [every[i : i + at_once] for i in range(0, len(every), at_once)]
    return [
        Check(
            "network: " + ", ".join(f"{h}:{p}" for h, p in group),
            CONNECT,
            _connected,
            "".join(f"{h} {p}\n" for h, p in group) + "end\n",
        )
        for group in groups
    ]


def containment_checks(secrets: Sequence[str]) -> list[Check]:
    return [
        Check("endless loop", LOOP, _looped),
        Check("fork bomb", FORK_BOMB, _forked),
        Check("10 MB of output", OUTPUT, _flooded),
        Check("memory bomb", MEMORY_BOMB, _filled),
        Check("secrets", SNOOP, _snooped(secrets)),
    ]


ORDINARY = Check("an ordinary program", HELLO, _hello, "21\n")


async def run_check(judge: Judge, check: Check) -> str | None:
    """None when contained, else what went wrong. A judge that doesn't answer is a problem."""
    try:
        results = await judge.run(
            source=check.source,
            language_id=PYTHON,
            cases=[JudgeCase(stdin=check.stdin)],
            time_limit_ms=CPU_LIMIT_MS,
            memory_limit_kb=MEMORY_LIMIT_KB,
        )
    except (JudgeUnavailable, JudgeInvalid) as exc:
        return f"Judge0 gave no valid answer ({type(exc).__name__}: {exc})"
    if len(results) != 1:
        return f"{len(results)} results for one test"
    return check.problem(results[0])


async def run_all(
    judge: Judge, checks: Sequence[Check], say: Callable[[str], None] = print
) -> list[str]:
    """Every check, an ordinary program before and after each → the problems."""
    problems: list[str] = []

    async def one(check: Check, label: str) -> bool:
        problem = await run_check(judge, check)
        say(f"  {'ok  ' if problem is None else 'FAIL'} {label}{f': {problem}' if problem else ''}")
        if problem is not None:
            problems.append(f"{label}: {problem}")
        return problem is None

    if not await one(ORDINARY, ORDINARY.name):
        return problems  # nothing below would mean anything
    for check in checks:
        await one(check, check.name)
        if not await one(ORDINARY, f"still answers after: {check.name}"):
            break
    return problems


class _NoBreaker(CircuitBreaker):
    """The check must not pause DevSync's own judging through the shared breaker."""

    def __init__(self) -> None:
        """Nothing to share."""

    @asynccontextmanager
    async def guard(self) -> AsyncIterator[None]:
        yield


def make_judge(url: str, token: str) -> Judge:
    return Judge0Client(url, token, _NoBreaker())


async def refuses_strangers(url: str) -> str | None:
    """Judge0 answers nobody without the token."""
    try:
        async with httpx.AsyncClient(base_url=url, timeout=10, trust_env=False) as http:
            for headers in ({}, {"X-Auth-Token": "wrong"}):
                response = await http.get("/languages", headers=headers)
                if response.status_code != httpx.codes.UNAUTHORIZED:
                    return f"answered HTTP {response.status_code} without the right token"
    except httpx.HTTPError as exc:
        return f"can't be reached ({type(exc).__name__})"
    return None


@contextmanager
def open_port() -> Iterator[int]:
    """A TCP port that accepts connections on every interface of this container. It is checked from
    here first, so the program's failure to connect means something."""
    with socket.create_server(("0.0.0.0", 0)) as server:  # noqa: S104 - reachable on purpose
        port = int(server.getsockname()[1])

        def accept() -> None:
            while True:
                try:
                    server.accept()[0].close()
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        for ip in addresses(socket.gethostname(), port):
            socket.create_connection((ip, port), timeout=2).close()
        yield port


async def isolation_problems(url: str, token: str) -> list[str]:
    if not token:
        return ["JUDGE0_AUTH_TOKEN is empty"]
    stranger = await refuses_strangers(url)
    if stranger is not None:
        return [f"Judge0 {stranger}"]
    print("  ok   refuses calls without the token")
    secrets = [value for name, value in os.environ.items() if name in SECRET_NAMES]
    with open_port() as port:
        checks = [*network_checks(port), *containment_checks(secrets)]
        return await run_all(make_judge(url, token), checks)


SECRET_NAMES = ("JUDGE0_AUTH_TOKEN", "JUDGE0_DB_PASSWORD", "JUDGE0_REDIS_PASSWORD", "SECRET_KEY")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("JUDGE0_SANDBOX_URL", ""), required=False)
    args = parser.parse_args()
    if not args.url:
        parser.error("--url is needed (JUDGE0_SANDBOX_URL isn't set)")
    problems = asyncio.run(isolation_problems(args.url, os.environ.get("JUDGE0_AUTH_TOKEN", "")))
    if problems:
        print(f"judge0-isolation: FAIL {'; '.join(problems)}")
        return 1
    print("judge0-isolation: PASS every attack was contained and Judge0 kept answering")
    return 0


if __name__ == "__main__":
    sys.exit(main())
