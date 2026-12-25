"""`make chaos`: the pure parts (D461, D496) — reading k6's output and judging a window. Docker
itself is exercised by `make chaos` and the Phase 15 gate."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from scripts import chaos
from scripts.chaos import Req

pytestmark = pytest.mark.unit

T0 = 1_800_000_000.0


def _point(t: float, status: str, method: str = "GET", ms: float = 20.0) -> str:
    when = datetime.fromtimestamp(t, UTC).isoformat()
    return json.dumps({
        "type": "Point", "metric": "http_req_duration",
        "data": {"time": when, "value": ms, "tags": {"status": status, "method": method,
                                                     "name": "search"}},
    })  # fmt: skip


def _reqs(n: int, *, start: float, every: float = 1.0, status: int = 200, method: str = "GET",
          ms: float = 20.0) -> list[Req]:  # fmt: skip
    return [Req(start + i * every, status, method, "x", ms) for i in range(n)]


def test_parse_reads_only_request_durations_in_time_order() -> None:
    lines = [
        _point(T0 + 2, "200"),
        json.dumps({"type": "Metric", "metric": "http_req_duration", "data": {}}),
        json.dumps({"type": "Point", "metric": "http_reqs", "data": {"time": "x"}}),
        "not json at all, but mentions http_req_duration",
        _point(T0 + 1, "0", "POST", 5000.0),
        "",
    ]
    reqs = chaos.parse_requests(lines)
    assert [(r.status, r.method) for r in reqs] == [(0, "POST"), (200, "GET")]
    assert reqs[0].t == pytest.approx(T0 + 1)
    assert reqs[0].ms == 5000.0


def test_parse_of_nothing_is_empty() -> None:
    assert chaos.parse_requests([]) == []


@pytest.mark.parametrize(
    ("req", "default", "writes", "outage"),
    [
        (Req(0, 200, "GET", "x", 1), False, False, False),
        (Req(0, 0, "GET", "x", 1), True, True, True),  # a connection that never answered
        (Req(0, 502, "GET", "x", 1), True, True, True),
        (Req(0, 503, "GET", "x", 1), True, True, False),  # a read must work without Redis
        (Req(0, 503, "POST", "x", 1), True, False, False),  # a write fails closed
        (Req(0, 500, "POST", "x", 1), True, True, True),
        (Req(0, 409, "POST", "x", 1), False, False, False),
        (Req(0, 401, "GET", "x", 1), False, False, False),  # counted apart, always a problem
    ],
)
def test_what_counts_as_an_error(req: Req, default: bool, writes: bool, outage: bool) -> None:
    assert chaos.is_error_default(req) is default
    assert chaos.is_error_writes_may_503(req) is writes
    assert chaos.is_error_outage(req) is outage


def test_a_clean_window_passes_and_says_when_service_came_back() -> None:
    reqs = _reqs(200, start=T0)
    got = chaos.judge(reqs, T0 + 30, T0 + 75, chaos.is_error_default)
    assert got["problems"] == []
    assert got["requests"] == len([r for r in reqs if T0 + 30 <= r.t <= T0 + 105])
    assert got["errors"] == 0
    assert got["first_success_after_restore_s"] == 0.0


def test_errors_at_the_budget_fail_and_just_under_pass() -> None:
    # 200 requests in the window [T0, T0 + 30 + 30 s] (every 0.3 s): 1 error is 0.5 %, 2 are 1 %.
    reqs = _reqs(200, start=T0, every=0.3)
    one = [Req(r.t, 502 if i == 0 else 200, "GET", "x", 1) for i, r in enumerate(reqs)]
    two = [Req(r.t, 502 if i in (0, 1) else 200, "GET", "x", 1) for i, r in enumerate(reqs)]
    passed = chaos.judge(one, T0, T0 + 30, chaos.is_error_default)
    assert (passed["requests"], passed["errors"], passed["problems"]) == (200, 1, [])
    failed = chaos.judge(two, T0, T0 + 30, chaos.is_error_default)
    assert (failed["errors"], failed["first_error_s"]) == (2, 0.0)
    assert failed["last_error_s"] == 0.3
    assert any("budget" in p for p in failed["problems"])


def test_one_signed_out_answer_anywhere_fails() -> None:
    reqs = [*_reqs(100, start=T0), Req(T0 - 20, 401, "GET", "x", 1)]  # even before the window
    got = chaos.judge(reqs, T0, T0 + 60, chaos.is_error_default)
    assert got["signed_out"] == 1
    assert any("401" in p for p in got["problems"])


def test_an_empty_window_or_no_recovery_fails() -> None:
    assert chaos.judge([], T0, T0 + 10, chaos.is_error_default)["problems"]
    down = _reqs(50, start=T0, status=502)
    got = chaos.judge(down, T0, T0 + 10, chaos.is_error_default)
    assert "no successful request after the restore" in got["problems"]


def test_a_database_outage_must_answer_503_fast() -> None:
    fast = [*_reqs(40, start=T0, status=503, ms=40), *_reqs(60, start=T0 + 40)]
    assert chaos.judge(fast, T0, T0 + 40, chaos.is_error_outage, outage_503=True)["problems"] == []
    slow = [*_reqs(40, start=T0, status=503, ms=5000), *_reqs(60, start=T0 + 40)]
    got = chaos.judge(slow, T0, T0 + 40, chaos.is_error_outage, outage_503=True)
    assert got["outage_503"] == 40
    assert any("weren't fast" in p for p in got["problems"])
    hung = [*_reqs(40, start=T0, status=503, ms=40), Req(T0 + 5, 503, "GET", "x", 12000),
            *_reqs(60, start=T0 + 40)]  # fmt: skip
    assert any("route limit" in p for p in chaos.judge(
        hung, T0, T0 + 40, chaos.is_error_outage, outage_503=True)["problems"])  # fmt: skip


def test_percentile_edges() -> None:
    assert chaos.percentile([], 0.95) == 0.0
    assert chaos.percentile([5.0], 0.95) == 5.0
    assert chaos.percentile([float(i) for i in range(1, 101)], 0.95) == 95.0


@pytest.mark.parametrize(
    ("spec", "expected"),
    [("all", list(chaos.SCENARIOS)), ("api-kill", ["api-kill"]),
     (" mail-down , api-kill", ["mail-down", "api-kill"])],
)  # fmt: skip
def test_scenario_list(spec: str, expected: list[str]) -> None:
    assert chaos.scenario_list(spec) == expected


@pytest.mark.parametrize("spec", [",", "api-kil", "api-kill,drop-db", "ALL"])
def test_unknown_scenarios_are_refused(spec: str) -> None:
    with pytest.raises(ValueError, match="unknown"):
        chaos.scenario_list(spec)


def test_every_row_of_the_failure_table_has_a_scenario() -> None:
    """D457's rows that this stack can play (GitHub and Judge0 are proven by integration tests)."""
    assert set(chaos.SCENARIOS) == {
        "api-kill", "redis-restart", "redis-wipe", "redis-down", "cache-down",
        "worker-kill-formation", "worker-kill-money", "worker-kill-email", "mail-down",
        "postgres-restart", "pgbouncer-restart",
    }  # fmt: skip
