"""Reviews in the database (spec §7.7, §8 Review, §14.11, §14.15; migration 0018; D224–D227,
D230, D250–D254). Everything runs against the real roles:

- blind reviews: a HIDDEN review is read by its reviewer, admins and SYSTEM only; once VISIBLE by
  the project's participants; never by outsiders (FR-REV-2);
- immutability: a review's content can't change for any role, the migrator included; DELETE and
  TRUNCATE are refused; only SYSTEM changes its state, and a revealed review stays revealed;
- a new review is HIDDEN and ACTIVE, names an expected pair, and has that pair's kind;
- the app and worker roles write only as SYSTEM; contests, milestone ratings, trust, flags and
  client reputation are read only by whom §14.15 allows;
- the backfill opens the window of a REVIEW_WINDOW project and lists its expected pairs.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.core.config import Environment
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.projects import Project, ProjectStatus
from app.models.reputation import ReputationHistory, ReputationSource
from app.models.reviews import (
    ClientReputation,
    FlagRule,
    IntegrityFlag,
    Review,
    ReviewContest,
    ReviewerTrust,
    ReviewExpectation,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from tests.helpers import stack_available
from tests.integration.test_rls_bids import as_user
from tests.integration.test_rls_formation import _world

pytestmark = pytest.mark.integration
DbErrors = (ProgrammingError, DBAPIError, IntegrityError)
NOW = datetime(2026, 12, 1, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def review_world() -> dict[str, Any]:
    """A REVIEW_WINDOW project: client, two ACTIVE members, every expected pair, and one hidden
    CLIENT_TO_DEV review of dev_a."""
    w = await _world()
    async with system() as db:
        await db.execute(
            update(Project)
            .where(Project.id == w["pid"])
            .values(status=ProjectStatus.REVIEW_WINDOW, review_window_opens_at=NOW)
        )
        await db.execute(
            update(TeamMember)
            .where(TeamMember.team_id == w["team"])
            .values(status=MemberStatus.ACTIVE, joined_at=NOW)
        )
        pairs = [
            (w["client"], w["dev_a"], ReviewKind.CLIENT_TO_DEV),
            (w["client"], w["dev_b"], ReviewKind.CLIENT_TO_DEV),
            (w["dev_a"], w["dev_b"], ReviewKind.DEV_TO_DEV),
            (w["dev_b"], w["dev_a"], ReviewKind.DEV_TO_DEV),
            (w["dev_a"], w["client"], ReviewKind.DEV_TO_CLIENT),
            (w["dev_b"], w["client"], ReviewKind.DEV_TO_CLIENT),
        ]
        for reviewer, reviewee, kind in pairs:
            db.add(ReviewExpectation(project_id=w["pid"], reviewer_id=reviewer,
                                     reviewee_id=reviewee, kind=kind))  # fmt: skip
        await db.flush()
        review = Review(
            project_id=w["pid"], reviewer_id=w["client"], reviewee_id=w["dev_a"],
            kind=ReviewKind.CLIENT_TO_DEV, overall=4, comment="Clear and on time.",
            scores={"communication": 4, "quality": 4, "timeliness": 5},
        )  # fmt: skip
        db.add(review)
        await db.flush()
        w["review"] = review.id
        await db.commit()
    return w


async def _sees(uid: uuid.UUID, role: str, model: Any, row_id: uuid.UUID) -> bool:
    async with as_user(uid, role) as db:
        return await db.scalar(select(model.id).where(model.id == row_id)) is not None


async def _reveal(review_id: uuid.UUID) -> None:
    async with system() as db:
        await db.execute(
            update(Review).where(Review.id == review_id).values(visibility=ReviewVisibility.VISIBLE)
        )
        await db.commit()


# --------------------------------------------------------------------------- blind reviews


async def test_fr_rev_2_a_hidden_review_is_read_by_its_reviewer_and_admins_only() -> None:
    w = await review_world()
    for uid, role, visible in (
        (w["client"], "CLIENT", True),
        (w["admin"], "ADMIN", True),
        (w["dev_a"], "DEVELOPER", False),  # the reviewee
        (w["dev_b"], "DEVELOPER", False),  # a teammate
        (w["outsider"], "DEVELOPER", False),
        (w["other_client"], "CLIENT", False),
    ):
        assert await _sees(uid, role, Review, w["review"]) is visible, (role, visible)


async def test_fr_rev_2_a_visible_review_is_read_by_participants_not_outsiders() -> None:
    w = await review_world()
    await _reveal(w["review"])
    for uid, role, visible in (
        (w["dev_a"], "DEVELOPER", True),
        (w["dev_b"], "DEVELOPER", True),
        (w["client"], "CLIENT", True),
        (w["admin"], "ADMIN", True),
        (w["outsider"], "DEVELOPER", False),
        (w["other_client"], "CLIENT", False),
    ):
        assert await _sees(uid, role, Review, w["review"]) is visible, (role, visible)


async def test_a_member_who_left_no_longer_reads_revealed_reviews() -> None:
    w = await review_world()
    await _reveal(w["review"])
    async with system() as db:
        await db.execute(
            update(TeamMember)
            .where(TeamMember.team_id == w["team"], TeamMember.developer_id == w["dev_b"])
            .values(status=MemberStatus.LEFT)
        )
        await db.commit()
    assert not await _sees(w["dev_b"], "DEVELOPER", Review, w["review"])


# --------------------------------------------------------------------------- immutability


@pytest.mark.parametrize(
    "stmt",
    [
        "UPDATE reviews SET scores = '{\"communication\": 1}' WHERE id = :r",
        "UPDATE reviews SET overall = 1 WHERE id = :r",
        "UPDATE reviews SET comment = 'changed' WHERE id = :r",
        "UPDATE reviews SET reviewee_id = reviewer_id WHERE id = :r",
        "UPDATE reviews SET kind = 'DEV_TO_DEV' WHERE id = :r",
    ],
)
async def test_review_content_is_immutable_even_for_the_migrator(migrated: str, stmt: str) -> None:
    w = await review_world()
    engine = create_engine(migrated)
    with engine.connect() as conn, pytest.raises(DBAPIError, match=r"immutable|foreign key"):
        conn.execute(text(stmt), {"r": w["review"]})
    engine.dispose()


async def test_review_content_is_immutable_for_system() -> None:
    w = await review_world()
    async with system() as db:
        with pytest.raises(DbErrors, match="immutable"):
            await db.execute(update(Review).where(Review.id == w["review"]).values(overall=1))


async def test_reviews_cannot_be_deleted_or_truncated(migrated: str) -> None:
    w = await review_world()
    engine = create_engine(migrated)
    for stmt in ("DELETE FROM reviews WHERE id = :r", "TRUNCATE reviews CASCADE"):
        with engine.connect() as conn, pytest.raises(DBAPIError, match="append-only"):
            conn.execute(text(stmt), {"r": w["review"]})
    engine.dispose()
    async with system() as db:
        with pytest.raises(DbErrors):
            await db.execute(text("DELETE FROM reviews WHERE id = :r"), {"r": w["review"]})


async def test_only_system_changes_a_reviews_state(migrated: str) -> None:
    w = await review_world()
    engine = create_engine(migrated)
    with engine.connect() as conn, pytest.raises(DBAPIError, match="only the system"):
        conn.execute(text("UPDATE reviews SET status = 'INVALIDATED' WHERE id = :r"),
                     {"r": w["review"]})  # fmt: skip
    engine.dispose()
    # The web role (not SYSTEM) is refused by RLS: nothing is updated.
    async with as_user(w["admin"], "ADMIN") as db:
        result = await db.execute(update(Review).where(Review.id == w["review"]).values(weight=0))
        assert result.rowcount == 0
    async with system() as db:
        await db.execute(
            update(Review)
            .where(Review.id == w["review"])
            .values(weight=0.5, flags=["INCONSISTENT"], status=ReviewStatus.CONTESTED)
        )
        await db.commit()


async def test_a_revealed_review_stays_revealed() -> None:
    w = await review_world()
    await _reveal(w["review"])
    async with system() as db:
        with pytest.raises(DbErrors, match="stays revealed"):
            await db.execute(
                update(Review)
                .where(Review.id == w["review"])
                .values(visibility=ReviewVisibility.HIDDEN)
            )


# --------------------------------------------------------------------------- inserts


async def test_a_second_review_of_the_same_pair_is_refused() -> None:
    w = await review_world()
    async with system() as db:
        db.add(Review(project_id=w["pid"], reviewer_id=w["client"], reviewee_id=w["dev_a"],
                      kind=ReviewKind.CLIENT_TO_DEV, overall=5,
                      scores={"communication": 5, "quality": 5, "timeliness": 5}))  # fmt: skip
        with pytest.raises(IntegrityError, match="uq_reviews_pair"):
            await db.flush()


async def test_a_review_outside_the_expected_pairs_is_refused() -> None:
    w = await review_world()
    async with system() as db:
        db.add(Review(project_id=w["pid"], reviewer_id=w["outsider"], reviewee_id=w["dev_a"],
                      kind=ReviewKind.DEV_TO_DEV, overall=1,
                      scores={"collaboration": 1, "reliability": 1, "help": 1}))  # fmt: skip
        with pytest.raises(DbErrors):
            await db.flush()


async def test_a_review_must_have_its_pairs_kind() -> None:
    w = await review_world()
    async with system() as db:
        db.add(Review(project_id=w["pid"], reviewer_id=w["dev_a"], reviewee_id=w["dev_b"],
                      kind=ReviewKind.CLIENT_TO_DEV, overall=3,
                      scores={"communication": 3, "quality": 3, "timeliness": 3}))  # fmt: skip
        with pytest.raises(DbErrors, match="kind does not match"):
            await db.flush()


async def test_a_new_review_is_hidden_and_active() -> None:
    w = await review_world()
    async with system() as db:
        db.add(Review(project_id=w["pid"], reviewer_id=w["dev_a"], reviewee_id=w["dev_b"],
                      kind=ReviewKind.DEV_TO_DEV, overall=3, visibility=ReviewVisibility.VISIBLE,
                      scores={"collaboration": 3, "reliability": 3, "help": 3}))  # fmt: skip
        with pytest.raises(DbErrors, match="hidden and active"):
            await db.flush()


async def test_users_cannot_write_reviews_directly() -> None:
    """Writes are SYSTEM's after the service's checks (D254); RLS refuses a user's insert."""
    w = await review_world()
    async with as_user(w["dev_a"], "DEVELOPER") as db:
        db.add(Review(project_id=w["pid"], reviewer_id=w["dev_a"], reviewee_id=w["dev_b"],
                      kind=ReviewKind.DEV_TO_DEV, overall=5,
                      scores={"collaboration": 5, "reliability": 5, "help": 5}))  # fmt: skip
        with pytest.raises(DbErrors, match="row-level security"):
            await db.flush()


@pytest.mark.parametrize(("column", "value"), [("overall", 0), ("overall", 6), ("weight", 2)])
async def test_review_ranges_are_checked(column: str, value: int) -> None:
    w = await review_world()
    async with system() as db:
        fields: dict[str, Any] = {"overall": 3, column: value}
        db.add(Review(project_id=w["pid"], reviewer_id=w["dev_b"], reviewee_id=w["dev_a"],
                      kind=ReviewKind.DEV_TO_DEV,
                      scores={"collaboration": 3, "reliability": 3, "help": 3},
                      **fields))  # fmt: skip
        with pytest.raises(IntegrityError):
            await db.flush()


# --------------------------------------------------------------------------- contests


async def _contest(w: dict[str, Any]) -> uuid.UUID:
    async with system() as db:
        contest = ReviewContest(
            review_id=w["review"],
            project_id=w["pid"],
            opened_by=w["dev_a"],
            reason="The milestone was late because of the client's changes.",
        )
        db.add(contest)
        await db.flush()
        cid = contest.id
        await db.commit()
    return cid


async def test_contests_are_read_by_the_reviewee_the_reviewer_and_admins() -> None:
    w = await review_world()
    await _reveal(w["review"])
    cid = await _contest(w)
    for uid, role, visible in (
        (w["dev_a"], "DEVELOPER", True),
        (w["client"], "CLIENT", True),
        (w["admin"], "ADMIN", True),
        (w["dev_b"], "DEVELOPER", False),
        (w["outsider"], "DEVELOPER", False),
    ):
        assert await _sees(uid, role, ReviewContest, cid) is visible, (role, visible)


async def test_a_contests_claim_is_fixed_and_its_decision_final(migrated: str) -> None:
    w = await review_world()
    cid = await _contest(w)
    async with system() as db:
        with pytest.raises(DbErrors, match="immutable"):
            await db.execute(
                update(ReviewContest).where(ReviewContest.id == cid).values(reason="x" * 30)
            )
    engine = create_engine(migrated)
    with engine.connect() as conn, pytest.raises(DBAPIError, match="append-only"):
        conn.execute(text("DELETE FROM review_contests WHERE id = :c"), {"c": cid})
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE review_contests SET status = 'REJECTED', decided_at = now(), "
                 "decision_reason = 'The review matches the measured evidence.' WHERE id = :c"),
            {"c": cid},
        )  # fmt: skip
    with engine.connect() as conn, pytest.raises(DBAPIError, match="final"):
        conn.execute(text("UPDATE review_contests SET status = 'UPHELD' WHERE id = :c"),
                     {"c": cid})  # fmt: skip
    engine.dispose()


# --------------------------------------------------------------------------- other tables


async def test_milestone_ratings_are_append_only(migrated: str) -> None:
    engine = create_engine(migrated)
    for stmt in (
        "UPDATE milestone_ratings SET rating = rating",
        "DELETE FROM milestone_ratings",
        "TRUNCATE milestone_ratings",
    ):
        with engine.connect() as conn:
            tx = conn.begin()
            # A row so the row-level triggers fire (inside a rolled-back transaction, D222).
            sub = conn.execute(
                text("SELECT id, project_id, milestone_id FROM milestone_submissions LIMIT 1")
            ).first()
            if sub is None and not stmt.startswith("TRUNCATE"):
                tx.rollback()
                continue
            if sub is not None:
                client = conn.execute(text("SELECT client_id FROM projects WHERE id = :p"),
                                      {"p": sub.project_id}).scalar_one()  # fmt: skip
                conn.execute(
                    text("INSERT INTO milestone_ratings (submission_id, project_id, milestone_id, "
                         "client_id, developer_ids, rating, at) VALUES (:s, :p, :m, :c, "
                         "ARRAY[:c]::uuid[], 4, now()) ON CONFLICT DO NOTHING"),
                    {"s": sub.id, "p": sub.project_id, "m": sub.milestone_id, "c": client},
                )  # fmt: skip
            with pytest.raises(DBAPIError, match="append-only"):
                conn.execute(text(stmt))
            tx.rollback()
    engine.dispose()


async def test_trust_and_flags_are_admin_only() -> None:
    w = await review_world()
    async with system() as db:
        trust = ReviewerTrust(user_id=w["client"], value=0.8, components={"age": 1},
                              computed_at=NOW)  # fmt: skip
        flag = IntegrityFlag(rule=FlagRule.R1, subject_type="USER",
                             subject_ids=[w["client"], w["dev_a"]],
                             subject_key=f"{w['client']}|{w['dev_a']}", details={"projects": 3},
                             last_seen_at=NOW)  # fmt: skip
        db.add_all([trust, flag])
        await db.flush()
        ids = (trust.id, flag.id)
        await db.commit()
    for model, row in zip((ReviewerTrust, IntegrityFlag), ids, strict=True):
        assert await _sees(w["admin"], "ADMIN", model, row)
        assert not await _sees(w["client"], "CLIENT", model, row)
        assert not await _sees(w["dev_a"], "DEVELOPER", model, row)


async def test_an_open_flag_for_the_same_rule_and_subjects_is_unique() -> None:
    w = await review_world()
    key = f"{w['dev_a']}|{w['dev_b']}"
    async with system() as db:
        for _ in range(2):
            db.add(IntegrityFlag(rule=FlagRule.R2, subject_type="USER",
                                 subject_ids=[w["dev_a"], w["dev_b"]], subject_key=key,
                                 details={}, last_seen_at=NOW))  # fmt: skip
        with pytest.raises(IntegrityError, match="uq_integrity_flags_open"):
            await db.flush()


async def test_client_reputation_is_read_by_signed_in_users_only() -> None:
    w = await review_world()
    async with system() as db:
        row = ClientReputation(client_id=w["client"], completed_projects=1)
        db.add(row)
        await db.flush()
        rid = row.id
        await db.commit()
    assert await _sees(w["outsider"], "DEVELOPER", ClientReputation, rid)
    async with open_session(DbContext.guest()) as db:
        row = await db.scalar(select(ClientReputation.id).where(ClientReputation.id == rid))
        assert row is None


async def test_a_platform_history_row_names_its_project() -> None:
    w = await review_world()
    async with system() as db:
        db.add(ReputationHistory(
            developer_id=w["dev_a"], source=ReputationSource.PLATFORM, project_id=None,
            project_label="No project", client_key=str(w["client"]), domain="FRONTEND",
            t_days=5, deadline_days=10, gamma_comm=0.5, gamma_team=0.5, completed_at=NOW,
        ))  # fmt: skip
        with pytest.raises(IntegrityError, match="platform_has_project"):
            await db.flush()


async def test_one_platform_history_row_per_developer_and_project() -> None:
    w = await review_world()
    async with system() as db:
        for label in ("First", "Second"):
            db.add(ReputationHistory(
                developer_id=w["dev_a"], source=ReputationSource.PLATFORM, project_id=w["pid"],
                project_label=label, client_key=str(w["client"]), domain="FRONTEND",
                t_days=5, deadline_days=10, gamma_comm=0.5, gamma_team=0.5, completed_at=NOW,
            ))  # fmt: skip
        with pytest.raises(IntegrityError, match="uq_reputation_history_platform_project"):
            await db.flush()


# --------------------------------------------------------------------------- backfill


def _migration() -> Any:
    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0018_reviews.py"
    spec = importlib.util.spec_from_file_location("m0018", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_backfill_opens_review_windows_with_their_pairs(migrated: str) -> None:
    """Runs the migration's backfill inside a rolled-back transaction (D222)."""
    w = await _world()
    async with system() as db:
        await db.execute(
            update(Project).where(Project.id == w["pid"]).values(status=ProjectStatus.REVIEW_WINDOW)
        )
        await db.execute(
            update(TeamMember).where(TeamMember.team_id == w["team"])
            .values(status=MemberStatus.ACTIVE, joined_at=NOW)
        )  # fmt: skip
        await db.commit()
    backfill = _migration().BACKFILL
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        conn.execute(text("DELETE FROM review_expectations WHERE project_id = :p"),
                     {"p": w["pid"]})  # fmt: skip
        conn.execute(text(backfill))
        opens, closes = conn.execute(
            text("SELECT review_window_opens_at, review_window_closes_at FROM projects "
                 "WHERE id = :p"), {"p": w["pid"]}
        ).one()  # fmt: skip
        assert opens is not None
        assert (closes - opens).days == 7
        kinds = sorted(
            r.kind for r in conn.execute(
                text("SELECT kind FROM review_expectations WHERE project_id = :p"), {"p": w["pid"]}
            )
        )  # fmt: skip
        # client → 2 developers, 2 developers → client, and the two teammates both ways.
        assert kinds == ["CLIENT_TO_DEV"] * 2 + ["DEV_TO_CLIENT"] * 2 + ["DEV_TO_DEV"] * 2
        tx.rollback()
    engine.dispose()
