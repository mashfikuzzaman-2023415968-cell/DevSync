"""Coding challenges and GitHub data in the database (migration 0020; spec §14.15; D312–D314, D318,
D331). Everything runs against the real roles:

- hidden tests and reference solutions are unreadable and unwritable by every participant, and an
  assessment problem is readable only through `coding_session_content`, by its owner, while open;
- one open session of any kind, one run going, per developer;
- the 30-day slot: voided sessions and the first two ERRORs free it, a third ERROR doesn't;
- voiding a session voids its evidence, for admins and SYSTEM only;
- GitHub rows are read by the project's participants and admins, and written by SYSTEM;
- the downgrade works with rows present, and the upgrade restores the schema.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Text, cast, create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.core.coding_types import (
    ChallengePurpose,
    CodingStatus,
    GithubEventKind,
    GithubSyncStatus,
)
from app.core.config import Environment
from app.db.context import DbContext
from app.db.session import open_session
from app.models import (
    ChallengeSolution,
    ChallengeTest,
    CodingAttempt,
    CodingAttemptSnapshot,
    CodingChallenge,
)
from app.models.github import GithubEvent, GithubStats, GithubSync
from app.models.profiles import EvidenceSource, Skill, SkillEvidence, TestAttempt
from app.models.reviews import FlagRule, IntegrityFlag
from tests.helpers import empty_for_downgrade, stack_available
from tests.integration.test_rls_bids import as_user, make_user
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
DbErrors = (ProgrammingError, DBAPIError, IntegrityError)
NOW = datetime(2026, 12, 20, 6, tzinfo=UTC)
DAYS, FREE_ERRORS, POOL_MIN = 30, 2, 2


@pytest.fixture(scope="module", autouse=True)
def _leave_no_skills(migrated: str, migration_url: str) -> Iterator[None]:
    """Skills are content other tests count: this file's go again, with what hangs on them."""
    yield
    mine = "(SELECT id FROM skills WHERE name LIKE 'Coding %')"
    engine = create_engine(migration_url)
    with engine.begin() as conn:
        for table in ("skill_evidence", "coding_attempts", "coding_challenges"):
            conn.execute(text(f"DELETE FROM {table} WHERE skill_id IN {mine}"))  # noqa: S608
        conn.execute(text("DELETE FROM skills WHERE name LIKE 'Coding %'"))
    engine.dispose()


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _skill() -> uuid.UUID:
    """A skill of its own, so counts don't depend on other tests."""
    async with as_user(await make_user("ADMIN"), "ADMIN") as db:
        skill = await db.scalar(
            select(
                func.admin_skill_create(
                    cast(f"Coding {uuid.uuid4().hex[:8]}", Text),
                    cast("BACKEND", Skill.__table__.c.domain.type),
                )
            )
        )
        await db.commit()
    assert skill is not None
    return uuid.UUID(str(skill))


async def _challenge(
    skill: uuid.UUID, purpose: ChallengePurpose, *, active: bool = True
) -> uuid.UUID:
    async with system() as db:
        c = CodingChallenge(
            skill_id=skill, title=f"Secret title {uuid.uuid4().hex[:8]}",
            statement_md="Print the sum of the numbers.", language_id=71, purpose=purpose,
            active=active,
        )  # fmt: skip
        db.add(c)
        await db.flush()
        for i in range(1, 6):
            db.add(ChallengeTest(challenge_id=c.id, position=i, stdin=f"in {i}",
                                 expected_stdout=f"out {i}", hidden=i > 2))  # fmt: skip
        db.add(ChallengeSolution(challenge_id=c.id, source="print(1)"))
        await db.commit()
        return c.id


async def _session(
    user: uuid.UUID, skill: uuid.UUID, challenge: uuid.UUID, *,
    status: CodingStatus = CodingStatus.IN_PROGRESS, started: datetime = NOW,
    evidence: bool = False,
) -> uuid.UUID:  # fmt: skip
    final = status in {CodingStatus.PASSED, CodingStatus.FAILED, CodingStatus.ERROR}
    async with system() as db:
        a = CodingAttempt(
            challenge_id=challenge, skill_id=skill, user_id=user, scored=True, status=status,
            source="print('mine')", started_at=started, deadline_at=started + timedelta(minutes=45),
            submitted_at=None if status is CodingStatus.IN_PROGRESS else started,
            judged_at=started if final else None, consent_at=started, rules_version=1,
            attempt_token_hash=b"x" * 32,
            score=Decimal("1.000") if final and status is not CodingStatus.ERROR else None,
        )  # fmt: skip
        db.add(a)
        await db.flush()
        if evidence:
            db.add(
                SkillEvidence(
                    user_id=user,
                    skill_id=skill,
                    source=EvidenceSource.CODING,
                    score=Decimal("1.000"),
                    coding_attempt_id=a.id,
                    at=started,
                )
            )
        await db.commit()
        return a.id


# --------------------------------------------------------------------------- D313: leakage


async def test_fr_skill_hidden_tests_and_solutions_are_unreadable_by_participants() -> None:
    skill = await _skill()
    for purpose in ChallengePurpose:
        cid = await _challenge(skill, purpose)
        dev, client, admin = [await make_user(r) for r in ("DEVELOPER", "CLIENT", "ADMIN")]
        for uid, role in ((dev, "DEVELOPER"), (client, "CLIENT")):
            async with as_user(uid, role) as db:
                for model in (ChallengeTest, ChallengeSolution):
                    rows = await db.scalar(
                        select(func.count()).select_from(model).where(model.challenge_id == cid)
                    )
                    assert rows == 0, (role, model.__tablename__)
        async with open_session(DbContext.guest()) as db:
            assert await db.scalar(select(func.count()).select_from(ChallengeTest)) == 0
        async with as_user(admin, "ADMIN") as db:
            assert await db.scalar(select(func.count()).select_from(ChallengeTest)
                                   .where(ChallengeTest.challenge_id == cid)) == 5  # fmt: skip


async def test_participants_cannot_write_tests_solutions_or_attempts() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.PRACTICE)
    dev = await make_user("DEVELOPER")
    rows: list[Any] = [
        ChallengeTest(challenge_id=cid, position=9, expected_stdout="x"),
        ChallengeSolution(challenge_id=cid, source="x"),
        CodingAttempt(challenge_id=cid, skill_id=skill, user_id=dev, started_at=NOW,
                      submitted_at=NOW, status=CodingStatus.QUEUED),
    ]  # fmt: skip
    for row in rows:
        async with as_user(dev, "DEVELOPER") as db:
            db.add(row)
            with pytest.raises(DbErrors):
                await db.flush()


async def test_developers_list_active_practice_challenges_only() -> None:
    skill = await _skill()
    practice = await _challenge(skill, ChallengePurpose.PRACTICE)
    await _challenge(skill, ChallengePurpose.PRACTICE, active=False)
    await _challenge(skill, ChallengePurpose.ASSESSMENT)
    stmt = select(CodingChallenge.id).where(CodingChallenge.skill_id == skill)
    async with as_user(await make_user("DEVELOPER"), "DEVELOPER") as db:
        assert (await db.scalars(stmt)).all() == [practice]
    async with as_user(await make_user("CLIENT"), "CLIENT") as db:
        assert (await db.scalars(stmt)).all() == []
    async with as_user(await make_user("ADMIN"), "ADMIN") as db:
        assert len((await db.scalars(stmt)).all()) == 3


async def test_practice_samples_never_include_a_hidden_test() -> None:
    skill = await _skill()
    practice = await _challenge(skill, ChallengePurpose.PRACTICE)
    others = [
        await _challenge(skill, ChallengePurpose.PRACTICE, active=False),
        await _challenge(skill, ChallengePurpose.ASSESSMENT),
    ]

    async def samples(uid: uuid.UUID, role: str, cid: uuid.UUID) -> list[str]:
        async with as_user(uid, role) as db:
            fn = func.coding_practice_samples(cid).table_valued("ordinal", "stdin")
            return list((await db.scalars(select(fn.c.stdin))).all())

    dev = await make_user("DEVELOPER")
    assert await samples(dev, "DEVELOPER", practice) == ["in 1", "in 2"]
    for cid in others:
        assert await samples(dev, "DEVELOPER", cid) == []
    assert await samples(await make_user("CLIENT"), "CLIENT", practice) == []


async def test_session_content_is_for_the_owner_while_the_session_is_open() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev, other, admin = [await make_user(r) for r in ("DEVELOPER", "DEVELOPER", "ADMIN")]
    aid = await _session(dev, skill, cid)

    async def content(uid: uuid.UUID, role: str) -> Any:
        async with as_user(uid, role) as db:
            fn = func.coding_session_content(aid).table_valued("source", "samples", "tests_total")
            return (await db.execute(select(fn.c.source, fn.c.samples, fn.c.tests_total))).first()

    row = await content(dev, "DEVELOPER")
    assert row.source == "print('mine')"
    assert [s["stdin"] for s in row.samples] == ["in 1", "in 2"]
    assert row.tests_total == 5
    assert await content(other, "DEVELOPER") is None
    assert await content(admin, "ADMIN") is None
    async with system() as db:
        await db.execute(update(CodingAttempt).where(CodingAttempt.id == aid)
                         .values(status=CodingStatus.QUEUED, submitted_at=NOW))  # fmt: skip
        await db.commit()
    assert await content(dev, "DEVELOPER") is None


async def test_attempts_are_the_owners_and_snapshots_the_admins() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev = await make_user("DEVELOPER")
    aid = await _session(dev, skill, cid)
    async with system() as db:
        db.add(CodingAttemptSnapshot(attempt_id=aid, seq=1, at=NOW, source="a"))
        await db.commit()
    expected = {"DEVELOPER": (0, 0), "CLIENT": (0, 0), "ADMIN": (1, 1)}
    for role, want in expected.items():
        async with as_user(await make_user(role), role) as db:
            got = (
                await db.scalar(select(func.count()).select_from(CodingAttempt)
                                .where(CodingAttempt.id == aid)),
                await db.scalar(select(func.count()).select_from(CodingAttemptSnapshot)
                                .where(CodingAttemptSnapshot.attempt_id == aid)),
            )  # fmt: skip
            assert got == want, role
    async with as_user(dev, "DEVELOPER") as db:
        assert await db.scalar(select(CodingAttempt.id).where(CodingAttempt.id == aid)) == aid
        snapshots = select(CodingAttemptSnapshot.id).where(CodingAttemptSnapshot.attempt_id == aid)
        assert (await db.scalars(snapshots)).all() == []
        changed = await db.execute(update(CodingAttempt).where(CodingAttempt.id == aid)
                                   .values(focus_leaves=0, flagged=False))  # fmt: skip
        assert changed.rowcount == 0


# --------------------------------------------------------------------------- D312: one at a time


async def test_one_open_session_and_one_run_per_developer() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev = await make_user("DEVELOPER")
    await _session(dev, skill, cid)
    with pytest.raises(IntegrityError, match="uq_coding_attempts_open_session"):
        await _session(dev, skill, cid)

    async def run() -> None:
        async with system() as db:
            db.add(CodingAttempt(challenge_id=cid, skill_id=skill, user_id=dev, started_at=NOW,
                                 submitted_at=NOW, status=CodingStatus.QUEUED))  # fmt: skip
            await db.commit()

    await run()
    with pytest.raises(IntegrityError, match="uq_coding_attempts_one_run"):
        await run()


@pytest.mark.parametrize(("after", "refused"), [(0, True), (2704, True), (2705, False)])
async def test_no_other_assessment_starts_while_a_coding_session_is_open(
    after: int, refused: bool
) -> None:
    """The trigger both start functions reach; the session is open until its deadline + 5 s."""
    skill = await _skill()
    dev = await make_user("DEVELOPER")
    aid = await _session(dev, skill, await _challenge(skill, ChallengePurpose.ASSESSMENT))
    started = NOW + timedelta(seconds=after)
    async with system() as db:
        test = await db.scalar(text("SELECT id FROM skill_tests LIMIT 1"))
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    with engine.connect() as conn:
        tx = conn.begin()
        insert = text(
            "INSERT INTO test_attempts (test_id, user_id, question_ids, seed, started_at, "
            "deadline_at) VALUES (:t, :u, '{}', 1, :s, :s + interval '10 minutes')"
        )
        if refused:
            with pytest.raises(DBAPIError, match="ATTEMPT_OPEN") as err:
                conn.execute(insert, {"t": test, "u": dev, "s": started})
            assert str(aid) in str(err.value)
        else:
            conn.execute(insert, {"t": test, "u": dev, "s": started})
        tx.rollback()
    engine.dispose()


# --------------------------------------------------------------------------- D314: the 30-day slot


async def _next_allowed(user: uuid.UUID, skill: uuid.UUID, now: datetime) -> datetime | None:
    async with system() as db:
        found: datetime | None = await db.scalar(
            select(func.coding_next_allowed(user, skill, now, DAYS, FREE_ERRORS))
        )
        return found


async def test_a_session_uses_its_skill_for_30_days_from_its_start() -> None:
    skill, other = await _skill(), await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev = await make_user("DEVELOPER")
    await _session(dev, skill, cid, status=CodingStatus.FAILED)
    assert await _next_allowed(dev, skill, NOW) == NOW + timedelta(days=30)
    just_before = NOW + timedelta(days=30) - timedelta(seconds=1)
    assert await _next_allowed(dev, skill, just_before) == NOW + timedelta(days=30)
    assert await _next_allowed(dev, skill, NOW + timedelta(days=30)) is None
    assert await _next_allowed(dev, other, NOW) is None


async def test_two_errors_free_the_slot_and_a_third_uses_it() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev = await make_user("DEVELOPER")
    for day in (0, 1):
        at = NOW + timedelta(days=day)
        await _session(dev, skill, cid, status=CodingStatus.ERROR, started=at)
        assert await _next_allowed(dev, skill, at) is None
    third = NOW + timedelta(days=2)
    await _session(dev, skill, cid, status=CodingStatus.ERROR, started=third)
    assert await _next_allowed(dev, skill, third) == third + timedelta(days=30)
    # The first two leaving the window don't turn the third into a free one.
    later = NOW + timedelta(days=31, hours=1)
    assert await _next_allowed(dev, skill, later) == third + timedelta(days=30)


async def test_assessment_skills_needs_a_pool_and_names_no_challenge() -> None:
    small, ready = await _skill(), await _skill()
    await _challenge(small, ChallengePurpose.ASSESSMENT)
    await _challenge(small, ChallengePurpose.ASSESSMENT, active=False)
    await _challenge(small, ChallengePurpose.PRACTICE)
    cid = await _challenge(ready, ChallengePurpose.ASSESSMENT)
    await _challenge(ready, ChallengePurpose.ASSESSMENT)
    dev = await make_user("DEVELOPER")
    await _session(dev, ready, cid, status=CodingStatus.PASSED)
    fn = func.coding_assessment_skills(NOW, DAYS, FREE_ERRORS, POOL_MIN).table_valued(
        "skill_id", "available", "next_allowed_at"
    )
    async with as_user(dev, "DEVELOPER") as db:
        rows = {r.skill_id: r for r in (await db.execute(select(fn))).all()}
        assert set(rows) >= {small, ready}
        assert (rows[small].available, rows[small].next_allowed_at) == (False, None)
        assert (rows[ready].available, rows[ready].next_allowed_at) == (
            True, NOW + timedelta(days=30),
        )  # fmt: skip
    async with as_user(await make_user("CLIENT"), "CLIENT") as db:
        assert (await db.execute(select(fn))).all() == []


async def test_the_web_role_cannot_ask_about_another_developers_slot() -> None:
    async with as_user(await make_user("DEVELOPER"), "DEVELOPER") as db:
        with pytest.raises(DbErrors, match="permission denied"):
            await db.scalar(
                select(func.coding_next_allowed(uuid.uuid4(), uuid.uuid4(), NOW, DAYS, 2))
            )


# --------------------------------------------------------------------------- D331: void


async def test_voiding_stops_the_evidence_and_frees_the_slot() -> None:
    skill = await _skill()
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    dev, admin = await make_user("DEVELOPER"), await make_user("ADMIN")
    aid = await _session(dev, skill, cid, status=CodingStatus.PASSED, evidence=True)
    call = select(func.void_coding_attempt(aid, "The solution was copied from another one.", NOW))
    async with as_user(dev, "DEVELOPER") as db:
        with pytest.raises(DbErrors, match="admins only"):
            await db.execute(call)
    async with as_user(admin, "ADMIN") as db:
        await db.execute(call)
        await db.commit()
    async with system() as db:
        row = await db.scalar(select(SkillEvidence).where(SkillEvidence.coding_attempt_id == aid))
        assert row is not None
        assert row.voided_at == NOW
    assert await _next_allowed(dev, skill, NOW) is None
    async with as_user(admin, "ADMIN") as db:
        with pytest.raises(DbErrors, match="INVALID_STATE"):
            await db.execute(call)


async def test_an_open_session_cannot_be_voided() -> None:
    skill = await _skill()
    dev, admin = await make_user("DEVELOPER"), await make_user("ADMIN")
    aid = await _session(dev, skill, await _challenge(skill, ChallengePurpose.ASSESSMENT))
    async with as_user(admin, "ADMIN") as db:
        with pytest.raises(DbErrors, match="INVALID_STATE"):
            await db.execute(select(func.void_coding_attempt(aid, "x" * 20, NOW)))


async def test_one_evidence_row_per_session() -> None:
    skill = await _skill()
    dev = await make_user("DEVELOPER")
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    aid = await _session(dev, skill, cid, status=CodingStatus.PASSED, evidence=True)
    async with system() as db:
        db.add(SkillEvidence(user_id=dev, skill_id=skill, source=EvidenceSource.CODING,
                             score=Decimal("1"), coding_attempt_id=aid, at=NOW))  # fmt: skip
        with pytest.raises(IntegrityError):
            await db.flush()


# --------------------------------------------------------------------------- D318: GitHub


async def _github(w: dict[str, Any]) -> None:
    async with system() as db:
        db.add(GithubStats(project_id=w["pid"], developer_id=w["dev_a"], synced_at=NOW))
        db.add(GithubEvent(project_id=w["pid"], kind=GithubEventKind.COMMIT, external_id="a" * 40,
                           developer_id=w["dev_a"], occurred_at=NOW))  # fmt: skip
        db.add(GithubSync(project_id=w["pid"], status=GithubSyncStatus.OK))
        await db.commit()


async def test_fr_mon_github_rows_are_for_participants_and_admins() -> None:
    w = await _workspace()
    await _github(w)
    readers = {"client": "CLIENT", "dev_a": "DEVELOPER", "admin": "ADMIN"}
    strangers = {"other_client": "CLIENT", "outsider": "DEVELOPER"}
    for names, want in ((readers, 1), (strangers, 0)):
        for who, role in names.items():
            async with as_user(w[who], role) as db:
                for model in (GithubStats, GithubEvent, GithubSync):
                    n = await db.scalar(select(func.count()).select_from(model)
                                        .where(model.project_id == w["pid"]))  # fmt: skip
                    assert n == want, (who, model.__tablename__)
    async with as_user(w["client"], "CLIENT") as db:
        gone = await db.execute(delete(GithubEvent).where(GithubEvent.project_id == w["pid"]))
        assert gone.rowcount == 0
        db.add(GithubStats(project_id=w["pid"], developer_id=w["dev_b"], synced_at=NOW))
        with pytest.raises(DbErrors):
            await db.flush()


async def test_github_tables_have_no_column_for_text_or_code() -> None:
    """D318: adding a title, message, body, file or diff column must fail a test."""
    columns = {c.name for m in (GithubStats, GithubEvent) for c in m.__table__.columns}
    assert columns == {
        "id", "project_id", "developer_id", "merged_prs", "opened_prs", "reviews_given",
        "active_days", "commits", "synced_at", "kind", "external_id", "author_login",
        "occurred_at", "merged_at", "state", "pr_author_login", "pr_author_id",
    }  # fmt: skip


# --------------------------------------------------------------------------- downgrade


async def test_the_downgrade_and_the_upgrade_work_with_rows_present(migrated: str) -> None:
    from alembic import command  # noqa: PLC0415
    from alembic.config import Config  # noqa: PLC0415

    empty_for_downgrade(migrated)
    skill = await _skill()
    dev = await make_user("DEVELOPER")
    cid = await _challenge(skill, ChallengePurpose.ASSESSMENT)
    await _session(dev, skill, cid, status=CodingStatus.PASSED, evidence=True)
    await _github(await _workspace())
    async with system() as db:
        keys = {r: uuid.uuid4().hex for r in (FlagRule.CODE_SIMILARITY, FlagRule.R4)}
        for rule, key in keys.items():
            db.add(IntegrityFlag(rule=rule, subject_type="USER", subject_ids=[dev],
                                 subject_key=key, details={}, last_seen_at=NOW))  # fmt: skip
        await db.commit()
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "0019_disputes_admin")
    engine = create_engine(migrated)
    try:
        with engine.connect() as conn:
            rules: Any = conn.execute(
                text("SELECT rule::text FROM integrity_flags WHERE subject_key = ANY(:k)"),
                {"k": list(keys.values())},
            ).scalars().all()  # fmt: skip
            labels: Any = conn.execute(
                text("SELECT unnest(enum_range(NULL::flag_rule))::text")
            ).scalars().all()  # fmt: skip
            index: str = conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_integrity_flags_open'")
            ).scalar_one()
            coding: int = conn.execute(
                text("SELECT count(*) FROM skill_evidence WHERE source = 'CODING'")
            ).scalar_one()
            active: bool = conn.execute(
                text("SELECT active FROM coding_challenges WHERE id = :c"), {"c": cid}
            ).scalar_one()
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()
    assert rules == ["R4"]
    assert "CODE_SIMILARITY" not in labels
    assert "UNIQUE" in index
    assert "WHERE (status = 'OPEN'" in index
    assert (coding, active) == (0, False)
    async with system() as db:
        assert await db.scalar(select(func.count()).select_from(CodingAttempt)) == 0
        assert await db.scalar(select(func.count()).select_from(TestAttempt)) is not None
        assert await db.scalar(select(Skill.id).where(Skill.id == skill)) == skill
