"""The stage-3 seed's fixed data (§18.4; D445, D446): its plan can hold a case on six milestones at
once, every seeded project describes enough work for its agreement, and the command line refuses
what it can't do."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from app.services.agreements import MIN_SCOPE
from scripts import seed_demo

pytestmark = pytest.mark.unit
SOURCE = Path(seed_demo.__file__).read_text(encoding="utf-8")


def test_the_fair_plan_shares_the_whole_budget_and_frees_six_milestones() -> None:
    assert sum(share for _n, _d, share, _p, _k in seed_demo.FAIR_PLAN) == 10_000
    names = [n for n, *_rest in seed_demo.FAIR_PLAN]
    assert len(names) == len(set(names)) == 7
    waiting = {n: p for n, _d, _s, p, _k in seed_demo.FAIR_PLAN if p}
    # Only "Staff accounts" waits (for "Project setup"), so its funding can be late (§25.3).
    assert waiting == {"Staff accounts": [0]}
    assert names[0] == "Project setup"


def test_every_fair_milestone_needs_a_skill_of_the_team() -> None:
    team = {"React", "FastAPI"}
    for name, _d, _s, _p, skills in seed_demo.FAIR_PLAN:
        assert skills, name
        assert set(skills) <= team, name


def _requirements() -> list[tuple[str, str]]:
    """Every requirements text the seed writes: keyword arguments and the market tuples."""
    found: list[tuple[str, str]] = []
    for node in ast.walk(ast.parse(SOURCE)):
        if (
            isinstance(node, ast.keyword) and node.arg == "requirements"
            and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        ):  # fmt: skip
            found.append(("keyword", node.value.value))
    for owner, title, _summary, requirements, *_rest in seed_demo.MARKET_PROJECTS:
        found.append((f"{owner}: {title}", requirements))
    return found


def test_every_seeded_project_describes_enough_work_for_its_agreement() -> None:
    texts = _requirements()
    assert len(texts) >= 10  # the keyword ones and the five market projects
    short = [(where, len(text)) for where, text in texts if len(text.strip()) < MIN_SCOPE]
    assert short == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--stage", "4"], "stage 4 is not available yet"),
        (["--stage", "1", "--write-golden"], "--write-golden applies to stages 2 and 3"),
        (["--stage", "1", "--day", "12"], "DAY needs stage 2"),
        (["--stage", "3", "--day", "2"], "DAY must be 3–20"),
    ],
)
def test_the_command_line_refuses_what_it_cannot_do(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], message: str
) -> None:
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", *argv])
    with pytest.raises(SystemExit, match=message):
        seed_demo.main()


def test_stage_three_prints_both_new_clients_and_the_second_admin(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import uuid  # noqa: PLC0415

    slugs = [*seed_demo.PROFILES, "rahim", seed_demo.FARZANA, "admin",
             seed_demo.P11_CLIENT[0], *seed_demo.P11_DEVELOPERS,
             seed_demo.FAIR_CLIENT[0], seed_demo.NEW_CLIENT[0], seed_demo.SECOND_ADMIN]  # fmt: skip
    pw = dict.fromkeys(slugs, "x" * 16)
    admin = {"totp_secret": "FIRST", "admin2_totp_secret": "SECOND"}
    seed_demo._print_accounts(admin, pw, "https://localhost", uuid.uuid4(), 3)
    out = capsys.readouterr().out
    for expected in ("sabbir@devsync.local", "nabila@devsync.local", "admin2@devsync.local",
                     "TOTP secret: SECOND", "senior admin"):  # fmt: skip
        assert expected in out
