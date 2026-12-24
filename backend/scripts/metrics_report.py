"""Read every API replica's and worker's metrics on the load network (D458, D480; plan §8).

    python scripts/metrics_report.py --out /out/metrics-after.json [--markdown]

Runs in a container on the load stack's internal `app` network (load_run.py starts it): `api` and
`worker` resolve to every replica's address. API metrics come from `:8000/metrics` (sent with the
`Host: api` the API allows; Nginx never proxies `/metrics`), worker metrics from `:9100`. The
selected series are summed over all targets; labels carry no ids (D458), so the report doesn't
either. Exit 1 if no target answered.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from prometheus_client.parser import text_string_to_metric_families

TARGETS = (("api", 8000, "/metrics"), ("worker", 9100, "/"))
SELECTED = (
    "devsync_db_pool_timeouts_total",
    "devsync_db_pool_checked_out",
    "devsync_db_pool_overflow",
    "devsync_queue_depth",
    "devsync_cache_requests_total",
    "devsync_rate_limited_total",
    "devsync_dependency_unavailable_total",
    "devsync_job_failures_total",
    "devsync_job_duration_seconds_count",
    "devsync_http_errors_total",
    "devsync_http_request_duration_seconds_count",
)
TIMEOUT = 5.0


def addresses(host: str, port: int) -> list[str]:
    """Every address the internal DNS gives for a service (one per replica)."""
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    return sorted({str(info[4][0]) for info in infos})


def fetch(address: str, port: int, path: str, host: str) -> str:
    # Plain http to a replica's address on the internal network only (never through Nginx).
    req = urllib.request.Request(f"http://{address}:{port}{path}", headers={"Host": host})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
        body: bytes = resp.read()
    return body.decode("utf-8")


def series(text: str, wanted: Iterable[str] = SELECTED) -> dict[str, float]:
    """`name{label="v",…}` → value for the wanted samples, labels in a fixed order."""
    keep = set(wanted)
    out: dict[str, float] = {}
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            if sample.name not in keep:
                continue
            labels = ",".join(f'{k}="{v}"' for k, v in sorted(sample.labels.items()))
            key = f"{sample.name}{{{labels}}}" if labels else sample.name
            out[key] = out.get(key, 0.0) + float(sample.value)
    return out


def add(total: dict[str, float], part: dict[str, float]) -> None:
    for key, value in part.items():
        total[key] = total.get(key, 0.0) + value


def totals_by_name(merged: dict[str, float]) -> dict[str, float]:
    """Sum over labels too: one number per metric name."""
    out: dict[str, float] = {}
    for key, value in merged.items():
        name = key.split("{", 1)[0]
        out[name] = out.get(name, 0.0) + value
    return {k: round(v, 3) for k, v in sorted(out.items())}


def collect() -> dict[str, Any]:
    merged: dict[str, float] = {}
    answered: dict[str, int] = {}
    failed: list[str] = []
    for host, port, path in TARGETS:
        found = addresses(host, port)
        answered[host] = 0
        for address in found:
            try:
                add(merged, series(fetch(address, port, path, host)))
                answered[host] += 1
            except (OSError, ValueError) as exc:
                failed.append(f"{host} {address}: {type(exc).__name__}")
    return {
        "answered": answered,
        "failed": failed,
        "totals": totals_by_name(merged),
        "series": {k: round(v, 3) for k, v in sorted(merged.items())},
    }


def markdown(data: dict[str, Any]) -> str:
    rows = [f"| `{k}` | {v:g} |" for k, v in data["totals"].items()]
    head = ", ".join(f"{k} {v}" for k, v in data["answered"].items())
    return "\n".join([f"Targets answered: {head}", "", "| Metric | Total |", "|---|---|", *rows])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="DevSync metrics over all replicas (load stack)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--markdown", action="store_true")
    a = p.parse_args(argv)
    data = collect()
    a.out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    if a.markdown:
        a.out.with_suffix(".md").write_text(markdown(data) + "\n", encoding="utf-8")
    print("metrics_report:", json.dumps(data["answered"]), f"{len(data['failed'])} failed")
    return 0 if any(data["answered"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
