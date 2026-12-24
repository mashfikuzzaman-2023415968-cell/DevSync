"""Metrics over all replicas (D458, D480): parsing and summing; no ids in the output."""

from __future__ import annotations

import socket

import pytest

from scripts import metrics_report

pytestmark = pytest.mark.unit

API = """# HELP devsync_db_pool_timeouts_total Pool waits that timed out
# TYPE devsync_db_pool_timeouts_total counter
devsync_db_pool_timeouts_total{engine="web"} 0.0
devsync_db_pool_timeouts_total{engine="job"} 2.0
# HELP devsync_cache_requests_total Cache lookups
# TYPE devsync_cache_requests_total counter
devsync_cache_requests_total{cache="dashboard",result="hit"} 5.0
devsync_cache_requests_total{cache="dashboard",result="miss"} 1.0
# HELP unrelated_total Not selected
# TYPE unrelated_total counter
unrelated_total 9.0
"""


def test_only_selected_series_are_kept() -> None:
    got = metrics_report.series(API)
    assert got == {
        'devsync_db_pool_timeouts_total{engine="job"}': 2.0,
        'devsync_db_pool_timeouts_total{engine="web"}': 0.0,
        'devsync_cache_requests_total{cache="dashboard",result="hit"}': 5.0,
        'devsync_cache_requests_total{cache="dashboard",result="miss"}': 1.0,
    }


def test_replicas_are_summed_then_totalled_by_name() -> None:
    merged: dict[str, float] = {}
    for _replica in range(3):
        metrics_report.add(merged, metrics_report.series(API))
    assert merged['devsync_db_pool_timeouts_total{engine="job"}'] == 6.0
    assert metrics_report.totals_by_name(merged) == {
        "devsync_cache_requests_total": 18.0,
        "devsync_db_pool_timeouts_total": 6.0,
    }


def test_garbage_is_refused_not_guessed() -> None:
    with pytest.raises(ValueError, match="could not convert"):
        metrics_report.series("devsync_db_pool_timeouts_total{engine=web 1\n")


def test_unknown_service_has_no_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*_a: object, **_k: object) -> list[object]:
        raise socket.gaierror("no such host")

    monkeypatch.setattr(socket, "getaddrinfo", _fail)
    assert metrics_report.addresses("api", 8000) == []


def test_every_replica_address_once(monkeypatch: pytest.MonkeyPatch) -> None:
    infos = [(2, 1, 6, "", ("172.28.4.7", 8000)), (2, 1, 6, "", ("172.28.4.5", 8000)),
             (2, 1, 6, "", ("172.28.4.7", 8000))]  # fmt: skip
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: infos)
    assert metrics_report.addresses("api", 8000) == ["172.28.4.5", "172.28.4.7"]


def test_collect_counts_answers_and_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(metrics_report, "addresses",
                        lambda host, _p: ["a1", "a2"] if host == "api" else ["w1"])  # fmt: skip

    def _fetch(address: str, _port: int, _path: str, _host: str) -> str:
        if address == "a2":
            raise ConnectionRefusedError
        return API

    monkeypatch.setattr(metrics_report, "fetch", _fetch)
    data = metrics_report.collect()
    assert data["answered"] == {"api": 1, "worker": 1}
    assert data["failed"] == ["api a2: ConnectionRefusedError"]
    assert data["totals"]["devsync_db_pool_timeouts_total"] == 4.0
    text = metrics_report.markdown(data)
    assert "| `devsync_db_pool_timeouts_total` | 4 |" in text
    assert "a1" not in text
    assert "a2" not in text
