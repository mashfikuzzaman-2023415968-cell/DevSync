"""Layer checker, RLS coverage logic and OpenAPI linter (spec §5.2, §14.15, §10.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scripts.check_layers import check_file
from scripts.check_openapi import lint
from scripts.check_rls import find_unprotected, load_exempt
from scripts.phase_gate import audit_exceptions

pytestmark = pytest.mark.unit


def write(root: Path, rel: str, source: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return path


@pytest.mark.parametrize(
    ("rel", "source", "fragment"),
    [
        ("app/api/v1/x.py", "from app.repositories import users", "must not import"),
        ("app/api/v1/x.py", "import app.models", "must not import"),
        ("app/repositories/x.py", "from app.services import y", "must not import"),
        ("app/algorithms/x.py", "from app.db import session", "must not import"),
        ("app/algorithms/x.py", "import sqlalchemy", "pure algorithms must not import"),
        ("app/algorithms/x.py", "import datetime\nx = datetime.datetime.now()", "clock"),
    ],
)
def test_layer_violations_are_reported(
    tmp_path: Path, rel: str, source: str, fragment: str
) -> None:
    errors = check_file(write(tmp_path, rel, source), tmp_path)
    assert any(fragment in e for e in errors), errors


def test_allowed_imports_pass(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "app/services/x.py",
        "from app.repositories import a\nfrom app.algorithms import b",
    )
    assert check_file(path, tmp_path) == []


def test_rls_unprotected_tables_are_found() -> None:
    rows = [
        ("users", True, True),
        ("skills", False, False),
        ("bids", True, False),
        ("alembic_version", False, False),
    ]
    assert find_unprotected(rows, {"skills": "public taxonomy"}) == ["bids"]


def test_rls_exempt_requires_reason(tmp_path: Path) -> None:
    f = tmp_path / "e.yml"
    f.write_text("tables:\n  skills: ''\n")
    with pytest.raises(ValueError, match="reason"):
        load_exempt(f)
    f.write_text("tables:\n  skills: public taxonomy\n")
    assert load_exempt(f) == {"skills": "public taxonomy"}
    assert load_exempt(tmp_path / "missing.yml") == {}


def op(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "summary": "Do it",
        "responses": {
            "200": {"content": {"application/json": {"example": {"ok": True}}}},
            "401": {},
            "403": {},
            "404": {},
        },
    }
    base.update(overrides)
    return base


def test_openapi_lint_accepts_complete_operation() -> None:
    assert lint({"paths": {"/api/v1/x": {"get": op()}}}) == []


def test_openapi_lint_reports_gaps() -> None:
    bad = op(summary="", responses={"200": {"content": {"application/json": {}}}})
    bad["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
    problems = lint({"paths": {"/api/v1/x": {"post": bad}}})
    text = "\n".join(problems)
    assert "missing summary" in text
    assert "no example" not in text  # empty content has nothing to exemplify
    assert "missing declared responses" in text
    assert "untyped object schema" in text


def test_openapi_lint_public_operations_need_no_auth_errors() -> None:
    public = {
        "summary": "Live",
        "responses": {"200": {"content": {"application/json": {"example": {}}}}},
    }
    assert lint({"paths": {"/api/v1/health": {"get": public}}}) == []


# --------------------------------------------------------------- gate: failed command output


def test_a_failed_gate_command_keeps_its_whole_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    monkeypatch.setattr(phase_gate, "RUNS", tmp_path / "gates")
    monkeypatch.setattr(phase_gate, "ROOT", tmp_path)
    # The cause is printed first, then more than 25 lines of summary: the report's tail alone
    # would lose it.
    script = (
        "print('ROOT CAUSE: undocumented 400'); [print(f'line {i}') for i in range(40)]; exit(3)"
    )
    with pytest.raises(phase_gate.StepFailed) as failed:
        phase_gate.run(["python3", "-c", script])
    message = str(failed.value)
    assert "exited 3" in message
    shown_tail = message.split("\n", 1)[1]  # the first line repeats the command itself
    assert "ROOT CAUSE" not in shown_tail  # printed before the 25-line tail
    assert shown_tail.splitlines()[-1] == "line 39"
    saved = sorted((tmp_path / "gates").glob("failed-*.log"))
    assert len(saved) == 1
    assert str(saved[0].relative_to(tmp_path)) in message
    text = saved[0].read_text(encoding="utf-8")
    assert "ROOT CAUSE: undocumented 400" in text
    assert "line 39" in text


def test_a_passing_gate_command_saves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    monkeypatch.setattr(phase_gate, "RUNS", tmp_path / "gates")
    phase_gate.run(["python3", "-c", "print('ok')"])
    assert not (tmp_path / "gates").exists()


@pytest.mark.parametrize(
    ("lock", "skipped"),
    [
        ("pillow==13.0.0 \\\n    --hash=sha256:aa\n", ["CVE-2026-137940"]),
        ("pillow==13.0.0\n", ["CVE-2026-137940"]),
        ("pillow==13.1.0 \\\n", []),  # an upgrade ends the exception
        ("pillow==13.0.0.1 \\\n", []),
        ("# pillow==13.0.0\n", []),
        ("", []),
    ],
)
def test_audit_exception_only_for_the_approved_version(lock: str, skipped: list[str]) -> None:
    assert audit_exceptions(lock) == skipped


def _report(root: Path, kind: str, stamp: str, mtime: float) -> Path:
    import os  # noqa: PLC0415

    path = root / "runs" / kind / stamp / "report.md"
    path.parent.mkdir(parents=True)
    path.write_text("# run\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def test_phase15_reads_only_a_report_its_own_run_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    monkeypatch.setattr(phase_gate, "ROOT", tmp_path)
    _report(tmp_path, "chaos", "old", 1_000.0)
    with pytest.raises(phase_gate.StepFailed, match="written by this gate run"):
        phase_gate._newest_report("chaos", since=2_000.0)  # an earlier run's report never counts
    new = _report(tmp_path, "chaos", "new", 3_000.0)
    _report(tmp_path, "chaos", "newer-but-old", 1_500.0)
    assert phase_gate._newest_report("chaos", since=2_000.0) == new


def _phase15_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: str = "") -> list[str]:
    """phase15_checks with every command recorded instead of run; `fail` makes one command fail."""
    from scripts import phase_gate  # noqa: PLC0415

    calls: list[str] = []
    monkeypatch.setattr(phase_gate, "ROOT", tmp_path)
    monkeypatch.setattr(phase_gate, "phase14_checks", lambda g: calls.append("phase14") or "p14")

    def fake_run(cmd: list[str], **kw: Any) -> None:
        text = " ".join(cmd)
        calls.append(text)
        if fail and fail in text:
            raise phase_gate.StepFailed(f"{fail} failed")
        for kind in ("load", "chaos"):
            if f"{kind}_run.py" in text or (kind == "chaos" and "chaos.py" in text):
                _report(tmp_path, kind, f"{kind}-1", 9e9)

    monkeypatch.setattr(phase_gate, "run", fake_run)
    for doc in phase_gate.PHASE15_DOCS:
        write(tmp_path, doc, "# doc\n\n## OWASP Top 10 checklist\n")
    return calls


def test_phase15_runs_in_d464s_order_and_removes_the_load_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    calls = _phase15_world(tmp_path, monkeypatch)
    out = phase_gate.phase15_checks(None)  # type: ignore[arg-type]
    assert calls[0] == "phase14"  # before the test stack goes
    assert "down" in calls[1]  # the test stack stops ...
    assert "sandbox" in calls[1]  # ... Judge0 included
    assert "load_run.py --profile full" in calls[2]
    assert "chaos.py --profile full --scenario all" in calls[3]
    assert calls[-1] == "make load-stack-down"
    assert "load (full) PASS" in out
    assert "chaos (full) PASS" in out


def test_phase15_removes_the_load_stack_when_a_run_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    calls = _phase15_world(tmp_path, monkeypatch, fail="load_run.py")
    with pytest.raises(phase_gate.StepFailed, match=r"load_run\.py failed"):
        phase_gate.phase15_checks(None)  # type: ignore[arg-type]
    assert not any("chaos.py" in c for c in calls)  # no chaos on a failed load run
    assert calls[-1] == "make load-stack-down"


def test_phase15_needs_the_owasp_checklist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import phase_gate  # noqa: PLC0415

    _phase15_world(tmp_path, monkeypatch)
    write(tmp_path, "docs/SECURITY.md", "# Security\n\nOWASP Top 10 mentioned in passing.\n")
    with pytest.raises(phase_gate.StepFailed, match="OWASP Top 10 checklist"):
        phase_gate.phase15_checks(None)  # type: ignore[arg-type]
