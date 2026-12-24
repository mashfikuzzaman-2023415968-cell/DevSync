"""`make load`'s orchestration: the pure parts (D460, D484, D489). Docker itself is exercised by
`make load` and the Phase 15 gate."""

from __future__ import annotations

import ipaddress
import time
from typing import Any

import pytest

from scripts import load_run

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("all", ["mixed", "spike", "soak", "limits"]),
        ("soak,mixed", ["mixed", "soak"]),
        (" limits ", ["limits"]),
        ("spike,spike", ["spike"]),
    ],
)
def test_scenarios_run_in_a_fixed_order(spec: str, expected: list[str]) -> None:
    assert load_run.scenario_list(spec) == expected


@pytest.mark.parametrize("spec", ["", ",", "chaos", "mixed,drop", "ALL"])
def test_unknown_scenarios_are_refused(spec: str) -> None:
    with pytest.raises(ValueError, match="unknown scenario"):
        load_run.scenario_list(spec)


@pytest.mark.parametrize(
    ("text", "mib"),
    [("374.2MiB", 374.2), ("1.5GiB", 1536.0), ("512KiB", 0.5), (" 10MB ", 10.0), ("0B", 0.0)],
)
def test_docker_memory_sizes(text: str, mib: float) -> None:
    assert load_run.mebibytes(text) == pytest.approx(mib)


@pytest.mark.parametrize("text", ["", "MiB", "12 parsecs", "1.2.3MiB x", "-5MiB"])
def test_unreadable_memory_sizes_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match="not a memory size"):
        load_run.mebibytes(text)


def test_memory_growth_skips_the_warm_up() -> None:
    samples = [
        {"t": 0, "name": "api-1", "mem_mib": 100.0},  # warm-up, ignored
        {"t": 60, "name": "api-1", "mem_mib": 300.0},
        {"t": 1800, "name": "api-1", "mem_mib": 350.5},
        {"t": 0, "name": "api-2", "mem_mib": 200.0},  # only warm-up samples: all are used
        {"t": 30, "name": "api-2", "mem_mib": 190.0},
    ]
    assert load_run.memory_growth(samples) == {"api-1": 50.5, "api-2": -10.0}
    assert load_run.memory_growth([]) == {}


def _summary(**metrics: Any) -> dict[str, Any]:
    return {
        "metrics": metrics,
        "root_group": {
            "checks": {"a": {"name": "bid placed", "passes": 3, "fails": 1}},
            "groups": {"g": {"checks": [{"name": "bid placed", "passes": 2}], "groups": []}},
        },
    }


def test_check_passes_are_summed_over_groups() -> None:
    assert load_run.check_passes(_summary()) == {"bid placed": 5}
    assert load_run.check_passes({}) == {}


def test_only_crossed_thresholds_are_reported() -> None:
    summary = _summary(
        latency={"thresholds": {"p(95)<400": False, "p(99)<1000": True}},
        errors={"thresholds": {"count==0": True}},
        plain={"count": 3},
    )
    assert load_run.crossed_thresholds(summary) == ["errors: count==0", "latency: p(99)<1000"]


def test_database_rows_must_equal_k6_successes() -> None:
    passes = {"bid placed": 5, "comment saved": 2, "task moved to the asked column": 4,
              "formation run accepted": 1}  # fmt: skip
    equal = {"bids": 5, "comments": 2, "task_moves": 4, "formation_runs": 1}
    assert load_run.count_mismatches(equal, passes) == []
    more = {**equal, "bids": 6}  # a write the client never saw succeed: a duplicate
    assert load_run.count_mismatches(more, passes) == ["bids: database 6 ≠ k6 5"]
    assert len(load_run.count_mismatches({}, passes)) == 4


def test_distinct_client_addresses() -> None:
    log = "172.28.1.5 - GET\n172.28.1.5 - GET\n172.28.2.146 x\n172.28.0.2 nginx\n172.28.4.3 api"
    assert load_run.distinct_clients(log) == 2


def test_addresses_stay_inside_the_load_edge_network() -> None:
    edge = ipaddress.ip_network("172.28.0.0/22")
    used = {ipaddress.ip_address(a) for a in load_run.ADDRESSES}
    assert len(used) == 400
    assert all(a in edge for a in used)
    assert ipaddress.ip_address("172.28.0.2") not in used  # Nginx
    assert ipaddress.ip_address(load_run.K6_ADDRESS) not in used
    first, last = load_run.SSE_IPS.split("-")
    assert first == load_run.ADDRESSES[300]
    assert last == load_run.ADDRESSES[-1]


def test_result_passes_only_when_everything_passed() -> None:
    good = load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": True}, sse={"ok": True})
    assert good.ok
    broken = [
        load_run.ScenarioResult("mixed", k6_rc=99, check={"ok": True}),
        load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": True}, crossed=["x"]),
        load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": True}, count_problems=["y"]),
        load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": True}, sse={"ok": False}),
        load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": False}),
        load_run.ScenarioResult("mixed", k6_rc=0, check={"ok": True}, extra=["restarted"]),
        load_run.ScenarioResult("mixed", k6_rc=0),  # the post-run check never ran
    ]
    for result in broken:
        assert not result.ok, result


def test_report_labels_a_smoke_run() -> None:
    info = {"label": "laptop", "cpus": 8, "memory_gib": 7.6, "kernel": "6", "docker": "29",
            "commit": "abc", "dirty": True, "profile": "smoke"}  # fmt: skip
    r = load_run.ScenarioResult("limits", k6_rc=0, check={"ok": True})
    text = load_run.report(load_run.ROOT, info, [r], growth={"api-1": 3.0}, metrics={},
                           clients=20)  # fmt: skip
    assert "a smoke run: not the result" in text
    assert "with uncommitted changes" in text
    assert "| limits | PASS | 0 s |" in text


def test_pending_jobs_ignore_the_failed_registry() -> None:
    metrics = {"series": {
        'devsync_queue_depth{queue="high"}': 2.0,
        'devsync_queue_depth{queue="default"}': 1.0,
        'devsync_queue_depth{queue="failed"}': 40.0,
        'devsync_cache_requests_total{cache="x",result="hit"}': 9.0,
    }}  # fmt: skip
    assert load_run.pending_jobs(metrics) == 3.0
    assert load_run.pending_jobs({}) == 0.0
    assert load_run.pending_jobs({"error": "no target"}) == 0.0


@pytest.mark.parametrize(("text", "value"), [("12.5%", 12.5), ("0.00%", 0.0), ("--", 0.0),
                                             ("", 0.0), ("216.50%", 216.5)])  # fmt: skip
def test_docker_cpu_shares(text: str, value: float) -> None:
    assert load_run.cpu_percent(text) == value


def test_quiet_needs_two_calm_checks_in_a_row(monkeypatch: pytest.MonkeyPatch) -> None:
    states = iter([(0, 90.0), (0, 10.0), (3, 5.0), (0, 10.0), (0, 12.0)])
    current: dict[str, float] = {}

    def _metrics(_run_dir: object, _label: str) -> dict[str, Any]:
        jobs, cpu = next(states)
        current["cpu"] = cpu
        return {"series": {'devsync_queue_depth{queue="default"}': float(jobs)}}

    monkeypatch.setattr(load_run, "metrics_snapshot", _metrics)
    monkeypatch.setattr(load_run, "worker_cpu", lambda: {"devsync-load-worker-1": current["cpu"]})
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    assert load_run.wait_until_quiet(load_run.ROOT) >= 0
    with pytest.raises(StopIteration):  # all five states were needed
        next(states)


def test_quiet_times_out_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(load_run, "QUIET_TIMEOUT", 0.0)
    assert load_run.wait_until_quiet(load_run.ROOT) == -1.0


def test_no_worker_seen_is_never_quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def _metrics(_run_dir: object, _label: str) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] > 3:
            monkeypatch.setattr(load_run, "QUIET_TIMEOUT", 0.0)
        return {"series": {}}

    monkeypatch.setattr(load_run, "metrics_snapshot", _metrics)
    monkeypatch.setattr(load_run, "worker_cpu", dict)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    assert load_run.wait_until_quiet(load_run.ROOT) == -1.0


def test_raw_output_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOAD_RAW", raising=False)
    assert load_run.raw_output("mixed") == []
    monkeypatch.setenv("LOAD_RAW", "yes")
    assert load_run.raw_output("mixed") == []
    monkeypatch.setenv("LOAD_RAW", "1")
    assert load_run.raw_output("soak") == ["--out", "json=/out/raw-soak.json.gz"]
