"""`core/cache_tracking.py` and `core/cache_scopes.py`: which writes bump which caches (D493)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import app.models  # noqa: F401 - registers every table
from app.core.cache_scopes import FUNCTION_WRITES, READ_LIVE, ROW_SCOPES, SCOPES, scopes_for
from app.core.cache_tracking import tables_written
from app.db.base import Base

pytestmark = pytest.mark.unit

MIGRATIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


@pytest.mark.parametrize(
    ("statement", "tables"),
    [
        ("INSERT INTO projects (id, title) VALUES ($1::UUID, $2::VARCHAR)", {"projects"}),
        ("UPDATE project_slots SET count=$1::INTEGER WHERE project_slots.id = $2::UUID",
         {"project_slots"}),
        ("DELETE FROM portfolio_items WHERE portfolio_items.id = $1::UUID", {"portfolio_items"}),
        ('UPDATE "skills" SET active=false WHERE id = $1', {"skills"}),
        ("WITH moved AS (UPDATE tasks SET status=$1 RETURNING id) SELECT count(*) FROM moved",
         {"tasks"}),
        ("SELECT projects.id FROM projects WHERE projects.id = $1 FOR UPDATE", set()),
        ("SELECT * FROM bids WHERE id = $1 FOR UPDATE SKIP LOCKED", set()),
        ("SELECT admin_skill_create($1, $2, $3)", {"skills"}),
        ("SELECT score_test_attempt($1::UUID)", {"skill_evidence", "test_attempts"}),
        ("SELECT public_developer_profile($1::UUID) AS public_developer_profile_1", set()),
    ],
)  # fmt: skip
def test_the_tables_a_statement_writes(statement: str, tables: set[str]) -> None:
    found = tables_written(statement) - {"set", "skip", "of", "nowait"}
    assert found == tables


def test_an_upsert_counts_its_table() -> None:
    stmt = "INSERT INTO reputation_snapshots (developer_id) VALUES ($1) ON CONFLICT (developer_id) DO UPDATE SET c = excluded.c"  # noqa: E501
    assert "reputation_snapshots" in tables_written(stmt)
    assert scopes_for(tables_written(stmt)) >= {"developer-public", "developer-reputation"}


def test_sign_in_bookkeeping_on_users_bumps_nothing() -> None:
    login = "UPDATE users SET last_login_at=$1::TIMESTAMP WITH TIME ZONE, failed_login_count=$2::INTEGER, updated_at=now() WHERE users.id = $3::UUID"  # noqa: E501
    assert tables_written(login) == set()
    assert tables_written("SELECT auth_record_login_failure($1)") == {"users"}  # can't tell


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE users SET display_name=$1::VARCHAR WHERE users.id = $2::UUID",
        "UPDATE users SET status=$1::user_status, last_login_at=$2 WHERE users.id = $3::UUID",
        "UPDATE users SET deleted_at=$1 WHERE users.id = $2",
        "UPDATE users SET display_name=$1, updated_at=now() WHERE users.id = $2",
        "UPDATE users SET last_login_at=now()",  # no WHERE: can't tell what else, count it
    ],
)
def test_any_other_change_to_users_counts(statement: str) -> None:
    assert "users" in tables_written(statement)
    assert {"developer-public", "client-public"} <= scopes_for(["users"])


def test_suspending_hiding_and_editing_reach_the_right_caches() -> None:
    assert scopes_for(["skills"]) >= {"skills", "public-projects", "public-project"}
    assert scopes_for(["projects"]) == {"public-projects", "public-project", "recommended"}
    assert scopes_for(["client_reputation"]) == {"client-public"}
    assert scopes_for(["bids", "ledger_entries", "notifications"]) == set()


def test_every_scope_names_real_tables() -> None:
    tables = set(Base.metadata.tables)
    for scope, deps in SCOPES.items():
        assert deps <= tables, (scope, deps - tables)
    for name, deps in FUNCTION_WRITES.items():
        assert deps <= tables, (name, deps - tables)


def _functions_in_migrations() -> dict[str, set[str]]:
    """The latest definition of every SQL function, and the tables its body writes."""
    src = "".join(p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS.glob("*.py")))
    defs: dict[str, str] = {}
    pattern = r"CREATE (?:OR REPLACE )?FUNCTION\s+([a-z_0-9.]+)\s*\((.*?)\$(\w*)\$(.*?)\$\3\$"
    for m in re.finditer(pattern, src, re.S | re.I):
        defs[m.group(1)] = m.group(4)
    write = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_]+)", re.I)
    out: dict[str, set[str]] = {}
    for name, body in defs.items():
        tables = {t.lower() for t in write.findall(body)} - {"set", "of", "skip", "nowait"}
        if tables:
            out[name] = tables
    return out


def test_function_writes_match_the_migrations() -> None:
    """A new SQL function that writes a table must be listed, or its writes bump no cache."""
    assert {k: set(v) for k, v in FUNCTION_WRITES.items()} == _functions_in_migrations()


def test_row_scoped_tables_are_written_only_through_the_orm() -> None:
    """A per-row scope is bumped from ORM flushes; SQL text writing such a table would bypass it."""
    app_dir = Path(__file__).resolve().parents[2] / "app"
    for table in ROW_SCOPES:
        pattern = re.compile(rf"(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{table}\b", re.I)
        hits = [
            str(p) for p in app_dir.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))
        ]
        assert not hits, (table, hits)
    for scope, tables in READ_LIVE.items():
        assert scope in SCOPES
        assert not tables & SCOPES[scope]


def test_a_bid_bumps_only_its_developers_recommendations() -> None:
    """`_flushed` turns a Bid row into `recommended:{developer}`, never the whole cache."""
    import uuid  # noqa: PLC0415

    from app.core import cache_tracking  # noqa: PLC0415
    from app.models.bidding import Bid  # noqa: PLC0415

    dev = uuid.uuid4()

    class FakeSession:
        info: dict[str, set[str]] = {}  # noqa: RUF012
        new = (Bid(developer_id=dev),)
        dirty = ()
        deleted = ()

    session = FakeSession()
    cache_tracking._flushed(session, None)  # type: ignore[arg-type]
    assert session.info[cache_tracking.ROWS_KEY] == {f"recommended:{dev}"}
    assert "bids" not in SCOPES["recommended"]
