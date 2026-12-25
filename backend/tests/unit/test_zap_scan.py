"""The DAST scan's own rules (D157, D177): the session never survives in ZAP's output or the
reports; High and Medium alerts fail, Low and Informational don't; an ignore entry needs a real
DECISIONS entry (a missing or made-up one stops the scan); the plan carries the session only in
the replacer, excludes the test router, sign-out and the streams, and checks it is signed in."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scripts import zap_scan

pytestmark = pytest.mark.unit
COOKIE = "__Host-ds_csrf=abc.def; __Host-ds_session=s3cr3t-value"


def _report(tmp_path: Path, *alerts: tuple[str, str]) -> Path:
    path = tmp_path / "report.json"
    data = {
        "site": [
            {
                "@name": "https://localhost:8443",
                "alerts": [
                    {
                        "pluginid": pid,
                        "riskcode": risk,
                        "name": f"alert {pid}",
                        "instances": [{"uri": "https://localhost:8443/x", "method": "GET"}],
                    }
                    for pid, risk in alerts
                ],
            }
        ]
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_session_is_redacted_wherever_it_appears() -> None:
    text = f"Job replacer set replacementString = {COOKIE}\nCookie: __Host-ds_session=other1"
    out = zap_scan.redact(text, COOKIE)
    assert "s3cr3t" not in out
    assert "other1" not in out
    assert "abc.def" not in out
    assert out.count("<redacted>") >= 2


def test_high_and_medium_fail_low_and_informational_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(zap_scan, "IGNORE_FILE", tmp_path / "none.json")
    ok, summary = zap_scan._verdict(_report(tmp_path, ("10015", "0"), ("10020", "1")))
    assert ok
    assert summary.startswith("High 0, Medium 0, Low 1, Informational 1")
    ok, summary = zap_scan._verdict(_report(tmp_path, ("10038", "2")))
    assert not ok
    assert "Medium 10038" in summary
    ok, _ = zap_scan._verdict(_report(tmp_path, ("40012", "3")))
    assert not ok


def test_an_ignore_entry_needs_a_real_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ignore = tmp_path / "ignore.json"
    decisions = tmp_path / "DECISIONS.md"
    decisions.write_text("**D177 · How the DAST step runs.** …\n", encoding="utf-8")
    monkeypatch.setattr(zap_scan, "IGNORE_FILE", ignore)
    monkeypatch.setattr(zap_scan, "DECISIONS", decisions)
    ignore.write_text(json.dumps([{"pluginid": "10038", "decision": "D177"}]), encoding="utf-8")
    ok, summary = zap_scan._verdict(_report(tmp_path, ("10038", "2")))
    assert ok
    assert "D177" in summary
    for bad in ("D999", "because", ""):
        ignore.write_text(json.dumps([{"pluginid": "10038", "decision": bad}]), encoding="utf-8")
        with pytest.raises(SystemExit):
            zap_scan._verdict(_report(tmp_path, ("10038", "2")))


def test_the_plan_is_signed_in_and_stays_off_dangerous_urls() -> None:
    plan = json.loads(zap_scan._plan(COOKIE, "11111111-2222-4333-8444-555555555555", "u-1"))
    assert json.dumps(plan).count("s3cr3t-value") == 1  # only in the replacer rule
    replacer = next(j for j in plan["jobs"] if j["type"] == "replacer")
    assert replacer["rules"][0]["replacementString"] == COOKIE
    excluded = plan["env"]["contexts"][0]["excludePaths"]
    for path in ("__test__", "logout", "notifications/stream", "events", "files/blob"):
        assert any(path in rule for rule in excluded), path
    requests = next(j for j in plan["jobs"] if j["type"] == "requestor")["requests"]
    assert requests[0] == {
        "url": "https://localhost:8443/api/v1/me",
        "method": "GET",
        "responseCode": 200,
    }
    assert {r["method"] for r in requests} == {"GET"}
    assert "https://localhost:8443/api/v1/developers/u-1/reputation" in {r["url"] for r in requests}
    assert {j["type"] for j in plan["jobs"]} >= {"spider", "spiderClient", "passiveScan-wait"}
    client = next(j for j in plan["jobs"] if j["type"] == "spiderClient")
    assert client["parameters"]["numberOfBrowsers"] == 2
    assert "activeScan" not in {j["type"] for j in plan["jobs"]}


# ------------------------------------------------------------------ three roles and the API part


SPEC = {
    "paths": {
        "/api/v1/projects/{project_id}": {
            "get": {"parameters": [{"name": "project_id", "in": "path", "required": True,
                                    "schema": {"type": "string", "format": "uuid"}}]},
            "delete": {},
        },
        "/api/v1/disputes/{dispute_id}": {
            "parameters": [{"name": "dispute_id", "in": "path", "required": True,
                            "schema": {"type": "string", "format": "uuid"}}],
            "get": {},
        },
        "/api/v1/comments": {"get": {"parameters": [
            {"name": "target_type", "in": "query", "required": True,
             "schema": {"enum": ["TASK", "MILESTONE"]}},
            {"name": "limit", "in": "query", "schema": {"type": "integer"}},
        ]}},
        "/api/v1/admin/analytics/fairness": {"get": {"parameters": [
            {"name": "from", "in": "query", "required": True,
             "schema": {"type": "string", "format": "date"}},
        ]}},
        "/api/v1/notifications/stream": {"get": {}},
        "/api/v1/files/blob/{storage_key}": {"get": {}},
        "/api/v1/projects/{project_id}/bids": {"post": {}},
        "/api/v1/odd/{thing}": {"get": {"parameters": [
            {"name": "thing", "in": "path", "required": True, "schema": {"type": "object"}},
        ]}},
    }
}  # fmt: skip


def test_the_api_part_requests_every_read_with_real_ids_where_it_has_them() -> None:
    urls = zap_scan.api_requests(SPEC, {"project_id": "p-real"})
    assert "/api/v1/projects/p-real" in urls  # the role's real id
    assert f"/api/v1/disputes/{zap_scan.NOBODYS_ID}" in urls  # path-level parameter, made-up id
    assert "/api/v1/comments?target_type=TASK" in urls  # required query only, first enum value
    assert "/api/v1/admin/analytics/fairness?from=2026-12-01" in urls
    joined = " ".join(urls)
    assert "stream" not in joined  # held open forever
    assert "files/blob" not in joined  # signed, short-lived
    assert "/bids" not in joined  # not a read
    assert "/odd/" not in joined  # a parameter it can't fill is left out, not guessed
    assert len(urls) == len(set(urls)) == 4


def test_the_real_openapi_document_gives_well_over_a_hundred_reads() -> None:
    spec = json.loads(zap_scan.OPENAPI.read_text(encoding="utf-8"))
    urls = zap_scan.api_requests(spec, {"user_id": "u-1", "project_id": "p-1"})
    assert len(urls) > 100
    assert all(u.startswith("/api/v1/") and "{" not in u for u in urls)
    assert not any("__test__" in u or u.endswith("/stream") for u in urls)


@pytest.mark.parametrize(
    ("role", "home", "page"),
    [("DEVELOPER", "/dev", "/dev/earnings"), ("CLIENT", "/client", "/client/payments"),
     ("ADMIN", "/admin", "/admin/disputes")],
)  # fmt: skip
def test_each_role_has_its_own_pages_and_stays_signed_in(role: str, home: str, page: str) -> None:
    plan = json.loads(zap_scan._plan(COOKIE, "w-1", "u-1", role=role, api_paths=["/api/v1/skills"]))
    assert json.dumps(plan).count("s3cr3t-value") == 1
    requests = next(j for j in plan["jobs"] if j["type"] == "requestor")["requests"]
    urls = [r["url"] for r in requests]
    assert requests[0]["responseCode"] == 200  # /me first: a scan that isn't signed in fails
    assert f"https://localhost:8443{page}" in urls
    assert "https://localhost:8443/api/v1/skills" in urls
    assert len(urls[1:]) == len(set(urls[1:]))  # no repeats after the sign-in check
    assert {r["method"] for r in requests} == {"GET"}
    client = next(j for j in plan["jobs"] if j["type"] == "spiderClient")
    assert client["parameters"]["url"] == f"https://localhost:8443{home}"
    assert ("https://localhost:8443/w/w-1/overview" in urls) is (role != "ADMIN")


@pytest.mark.parametrize(
    "url",
    ["/api/v1/me/delete", "/api/v1/me/policy-acceptances", "/api/v1/admin/users/u/suspend",
     "/api/v1/admin/disputes/d/decision", "/api/v1/admin/appeals/a/claim",
     "/api/v1/admin/sanctions/s/lift", "/api/v1/admin/reports/r/action",
     "/api/v1/projects/p/cancel", "/api/v1/projects/p/agreement/accept",
     "/api/v1/disputes/d/accept-decision", "/api/v1/offers/o/accept", "/api/v1/reports",
     "/api/v1/invitations/i/accept", "/api/v1/wallet/deposit"],
)  # fmt: skip
def test_irreversible_actions_are_never_requested(url: str) -> None:
    assert any(re.fullmatch(rule, f"https://localhost:8443{url}") for rule in zap_scan.EXCLUDE)


def test_reads_stay_in_scope() -> None:
    for url in ("/api/v1/me", "/api/v1/disputes/d", "/api/v1/admin/disputes", "/api/v1/reports/r"):
        assert not any(re.fullmatch(r, f"https://localhost:8443{url}") for r in zap_scan.EXCLUDE)
