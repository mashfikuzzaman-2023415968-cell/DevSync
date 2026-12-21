"""Disputes in the database (migration 0019; spec §7.8, §8 Dispute, §14.15; D266, D267, D281,
D282). Everything runs against the real roles:

- statements and evidence are append-only for every role, the migrator included, and are read
  only by admins and SYSTEM (parties read the role-shaped view through the services);
- one open dispute per milestone and per review;
- `submission_guard`: a DISPUTED submission goes back to PENDING (clock moved later only) or
  becomes CHANGES, and nothing else changes a decided submission;
- `file_access`: an admin opens a file a dispute references, even deleted, and no other project
  file; a party of the dispute (computed from the row, so a member who left too) opens a live
  referenced file; a data export is its owner's only;
- `slot_is_reopened` admits ON_HOLD (team repair continues);
- only an admin's session manages skills through the definers;
- the backfill moves an open Phase 10 dispute to EVIDENCE with its snapshot "as of the migration";
- the downgrade maps disputes in every state back to 0018's states, and the upgrade restores them.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.core.config import Environment
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.money import (
    Dispute,
    DisputeCategory,
    DisputeEvidence,
    DisputeStatement,
    DisputeStatus,
    MilestoneSubmission,
    SubmissionDecision,
)
from app.models.profiles import FileKind, StoredFile
from app.models.projects import Project, ProjectSlot, ProjectStatus
from tests.helpers import empty_for_downgrade, stack_available
from tests.integration.test_rls_bids import as_user
from tests.integration.test_rls_workspace import FILE_ACCESS, _workspace

pytestmark = pytest.mark.integration
DbErrors = (ProgrammingError, DBAPIError, IntegrityError)
NOW = datetime(2026, 12, 4, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def _dispute(
    w: dict[str, Any],
    *,
    status: DisputeStatus = DisputeStatus.EVIDENCE,
    milestone: str | None = "m1",
    category: DisputeCategory = DisputeCategory.MILESTONE_QUALITY,
    subject: uuid.UUID | None = None,
) -> uuid.UUID:
    extra: dict[str, Any] = {}
    if status is DisputeStatus.RESOLVED:
        extra = {"decided_by": w["admin"], "decision_reason": "Decided after the evidence.",
                 "outcome": {"kind": "NO_ACTION"}, "resolved_at": NOW}  # fmt: skip
    if status is DisputeStatus.WITHDRAWN:
        extra = {"withdrawn_at": NOW}
    async with system() as db:
        d = Dispute(
            project_id=w["pid"], milestone_id=w[milestone] if milestone else None,
            opened_by=w["client"], respondent_id=w["dev_a"], subject_user_id=subject,
            category=category, claim="The work is not what was agreed.",
            requested_outcome="A refund", status=status, process_version=1,
            evidence_deadline=None if status is DisputeStatus.OPEN else NOW + timedelta(hours=72),
            **extra,
        )  # fmt: skip
        db.add(d)
        await db.commit()
        return d.id


async def _statement(dispute_id: uuid.UUID, author: uuid.UUID, files: list[uuid.UUID]) -> uuid.UUID:
    async with system() as db:
        s = DisputeStatement(dispute_id=dispute_id, author_id=author, body="My side of it.",
                             file_ids=files)  # fmt: skip
        db.add(s)
        await db.commit()
        return s.id


async def _evidence(dispute_id: uuid.UUID, files: list[uuid.UUID]) -> uuid.UUID:
    async with system() as db:
        e = DisputeEvidence(dispute_id=dispute_id, kind="SUBMISSIONS",
                            snapshot={"items": [], "total": 0}, file_ids=files)  # fmt: skip
        db.add(e)
        await db.commit()
        return e.id


# --------------------------------------------------------------------------- append-only


@pytest.mark.parametrize(
    "stmt",
    [
        "UPDATE dispute_statements SET body = 'rewritten' WHERE id = :s",
        "DELETE FROM dispute_statements WHERE id = :s",
        "TRUNCATE dispute_statements CASCADE",
        "UPDATE dispute_evidence SET snapshot = '{}' WHERE id = :e",
        "DELETE FROM dispute_evidence WHERE id = :e",
        "TRUNCATE dispute_evidence CASCADE",
    ],
)
async def test_fr_dis_2_statements_and_evidence_are_append_only_even_for_the_migrator(
    migrated: str, stmt: str
) -> None:
    w = await _workspace()
    did = await _dispute(w)
    sid = await _statement(did, w["client"], [])
    eid = await _evidence(did, [])
    engine = create_engine(migrated)
    with engine.connect() as conn, pytest.raises(DBAPIError, match="append-only"):
        conn.execute(text(stmt), {"s": sid, "e": eid})
    engine.dispose()


async def test_fr_dis_2_parties_cannot_write_or_read_statements_directly() -> None:
    """Parties read and write through SYSTEM services only (the role-shaped view, D267)."""
    w = await _workspace()
    did = await _dispute(w)
    await _statement(did, w["client"], [])
    await _evidence(did, [])
    for uid, role in ((w["client"], "CLIENT"), (w["dev_a"], "DEVELOPER")):
        async with as_user(uid, role) as db:
            assert (await db.scalars(select(DisputeStatement.id).where(
                DisputeStatement.dispute_id == did))).all() == []  # fmt: skip
            assert (await db.scalars(select(DisputeEvidence.id).where(
                DisputeEvidence.dispute_id == did))).all() == []  # fmt: skip
            db.add(DisputeStatement(dispute_id=did, author_id=uid, body="Direct write."))
            with pytest.raises(DbErrors):
                await db.flush()
    async with as_user(w["admin"], "ADMIN") as db:
        rows = (await db.scalars(select(DisputeStatement.id).where(
            DisputeStatement.dispute_id == did))).all()  # fmt: skip
        assert len(rows) == 1


# --------------------------------------------------------------------------- one open case


async def test_fr_dis_1_one_open_dispute_per_milestone() -> None:
    w = await _workspace()
    first = await _dispute(w)
    with pytest.raises(DbErrors):
        await _dispute(w, category=DisputeCategory.OTHER)
    async with system() as db:
        await db.execute(
            update(Dispute).where(Dispute.id == first)
            .values(status=DisputeStatus.WITHDRAWN, withdrawn_at=NOW)
        )  # fmt: skip
        await db.commit()
    assert await _dispute(w, category=DisputeCategory.OTHER)  # a closed case doesn't block


async def test_a_member_left_dispute_names_its_subject() -> None:
    w = await _workspace()
    with pytest.raises(DbErrors):
        await _dispute(w, milestone=None, category=DisputeCategory.MEMBER_LEFT)
    assert await _dispute(w, milestone=None, category=DisputeCategory.MEMBER_LEFT,
                          subject=w["dev_b"])  # fmt: skip


@pytest.mark.parametrize("reason", ["x" * 19, "x" * 2001])
async def test_fr_dis_3_a_decision_reason_is_20_to_2000(reason: str) -> None:
    w = await _workspace()
    did = await _dispute(w, status=DisputeStatus.UNDER_REVIEW)
    async with system() as db:
        with pytest.raises(DbErrors):
            await db.execute(
                update(Dispute).where(Dispute.id == did).values(
                    status=DisputeStatus.RESOLVED, decided_by=w["admin"], resolved_at=NOW,
                    decision_reason=reason, outcome={"kind": "NO_ACTION"},
                )
            )  # fmt: skip


async def test_a_resolved_dispute_has_its_decision() -> None:
    w = await _workspace()
    did = await _dispute(w, status=DisputeStatus.UNDER_REVIEW)
    async with system() as db:
        with pytest.raises(DbErrors):  # RESOLVED without who, when and why
            await db.execute(
                update(Dispute).where(Dispute.id == did).values(status=DisputeStatus.RESOLVED)
            )


# --------------------------------------------------------------------------- submission_guard


async def _disputed_submission(w: dict[str, Any]) -> uuid.UUID:
    async with system() as db:
        sub = MilestoneSubmission(
            project_id=w["pid"], milestone_id=w["m1"], round=1, submitted_by=w["dev_a"],
            description="Round one.", decision=SubmissionDecision.DISPUTED,
            submitted_at=NOW - timedelta(days=2), auto_approve_at=NOW + timedelta(days=5),
            decided_at=NOW - timedelta(days=1), decided_by=w["client"],
        )  # fmt: skip
        db.add(sub)
        await db.commit()
        return sub.id


GOOD_MOVES = [
    {"decision": SubmissionDecision.PENDING, "decided_at": None, "decided_by": None,
     "auto_approve_at": NOW + timedelta(days=6)},
    {"decision": SubmissionDecision.CHANGES, "reason": "OTHER",
     "comment": "Revision requested by an admin.", "decided_at": NOW},
]  # fmt: skip
BAD_MOVES = [
    {"decision": SubmissionDecision.APPROVED, "rating": 5, "decided_at": NOW},
    {"decision": SubmissionDecision.PENDING, "decided_at": None, "decided_by": None,
     "auto_approve_at": NOW + timedelta(days=1)},  # the clock may only move later
    {"decision": SubmissionDecision.PENDING, "decided_at": None},  # decided_by kept
    {"description": "Rewritten after the fact."},
]  # fmt: skip


@pytest.mark.parametrize("values", GOOD_MOVES)
async def test_fr_dis_4_a_disputed_submission_reopens_or_gets_a_revision(
    values: dict[str, Any],
) -> None:
    w = await _workspace()
    sid = await _disputed_submission(w)
    async with system() as db:
        await db.execute(
            update(MilestoneSubmission).where(MilestoneSubmission.id == sid).values(**values)
        )
        await db.commit()


@pytest.mark.parametrize("values", BAD_MOVES)
async def test_fr_dis_4_nothing_else_changes_a_disputed_submission(values: dict[str, Any]) -> None:
    w = await _workspace()
    sid = await _disputed_submission(w)
    async with system() as db:
        with pytest.raises(DbErrors):
            await db.execute(
                update(MilestoneSubmission).where(MilestoneSubmission.id == sid).values(**values)
            )


async def test_a_submission_back_in_changes_is_final(migrated: str) -> None:
    w = await _workspace()
    sid = await _disputed_submission(w)
    async with system() as db:
        await db.execute(update(MilestoneSubmission).where(MilestoneSubmission.id == sid).values(
            **GOOD_MOVES[1]))  # fmt: skip
        await db.commit()
    engine = create_engine(migrated)
    with engine.connect() as conn, pytest.raises(DBAPIError, match="never changes"):
        conn.execute(
            text("UPDATE milestone_submissions SET decision = 'PENDING', decided_at = NULL, "
                 "decided_by = NULL, reason = NULL, comment = NULL WHERE id = :s"), {"s": sid}
        )  # fmt: skip
    engine.dispose()


# --------------------------------------------------------------------------- file_access


async def _file(w: dict[str, Any], *, kind: FileKind = FileKind.PROJECT_FILE,
                owner: uuid.UUID | None = None, deleted: bool = False) -> uuid.UUID:  # fmt: skip
    async with system() as db:
        f = StoredFile(
            owner_id=owner or w["dev_a"], kind=kind,
            project_id=w["pid"] if kind is FileKind.PROJECT_FILE else None,
            storage_key=uuid.uuid4(), original_name="evidence.pdf",
            mime_type="application/zip" if kind is FileKind.DATA_EXPORT else "application/pdf",
            size_bytes=10, sha256="1" * 64, attached_at=NOW,
            deleted_at=NOW if deleted else None,
        )  # fmt: skip
        db.add(f)
        await db.commit()
        return f.id


async def _opens(uid: uuid.UUID, role: str, file_id: uuid.UUID) -> bool:
    async with as_user(uid, role) as db:
        return bool(await db.scalar(FILE_ACCESS, {"f": file_id}))


async def test_fr_dis_2_an_admin_opens_files_a_dispute_references_even_deleted() -> None:
    w = await _workspace()
    in_snapshot = await _file(w, deleted=True)
    in_statement = await _file(w)
    unrelated = await _file(w)
    did = await _dispute(w)
    await _evidence(did, [in_snapshot])
    await _statement(did, w["client"], [in_statement])
    assert await _opens(w["admin"], "ADMIN", in_snapshot)  # D147: kept for dispute evidence
    assert await _opens(w["admin"], "ADMIN", in_statement)
    assert not await _opens(w["admin"], "ADMIN", unrelated)  # nothing else (D142)
    assert not await _opens(w["client"], "CLIENT", in_snapshot)  # parties: live files only


async def test_fr_dis_2_a_member_who_left_opens_only_their_cases_files() -> None:
    w = await _workspace()
    referenced = await _file(w)
    other = await _file(w)
    did = await _dispute(w, milestone=None, category=DisputeCategory.MEMBER_LEFT,
                         subject=w["dev_b"])  # fmt: skip
    await _statement(did, w["client"], [referenced])
    async with system() as db:
        await db.execute(update(TeamMember).where(TeamMember.team_id == w["team"],
                                                  TeamMember.developer_id == w["dev_b"])
                         .values(status=MemberStatus.LEFT, is_lead=False))  # fmt: skip
        await db.commit()
    assert await _opens(w["dev_b"], "DEVELOPER", referenced)
    assert not await _opens(w["dev_b"], "DEVELOPER", other)  # IDOR: no other project file
    assert not await _opens(w["outsider"], "DEVELOPER", referenced)


async def test_fr_adm_export_a_data_export_is_its_owners_only() -> None:
    w = await _workspace()
    export = await _file(w, kind=FileKind.DATA_EXPORT, owner=w["dev_a"])
    assert await _opens(w["dev_a"], "DEVELOPER", export)
    assert not await _opens(w["admin"], "ADMIN", export)
    assert not await _opens(w["client"], "CLIENT", export)


# --------------------------------------------------------------------------- repair, skills


async def test_a_reopened_slot_of_a_paused_project_takes_bids() -> None:
    """D266: team repair continues while ON_HOLD, and the bids insert policy asks this."""
    w = await _workspace()
    async with system() as db:
        slot = await db.scalar(select(ProjectSlot.id).where(ProjectSlot.project_id == w["pid"]))
        await db.execute(
            update(ProjectSlot)
            .where(ProjectSlot.id == slot)
            .values(reopened_until=datetime.now(UTC) + timedelta(days=3))
        )
        await db.execute(update(Project).where(Project.id == w["pid"])
                         .values(status=ProjectStatus.ON_HOLD))  # fmt: skip
        await db.commit()
        assert await db.scalar(text("SELECT slot_is_reopened(:s)"), {"s": slot}) is True
        await db.execute(update(Project).where(Project.id == w["pid"])
                         .values(status=ProjectStatus.COMPLETED))  # fmt: skip
        assert await db.scalar(text("SELECT slot_is_reopened(:s)"), {"s": slot}) is False
        await db.rollback()


async def test_fr_adm_only_an_admin_manages_skills() -> None:
    w = await _workspace()
    name = f"Skill {uuid.uuid4().hex[:8]}"
    for uid, role in ((w["client"], "CLIENT"), (w["dev_a"], "DEVELOPER")):
        async with as_user(uid, role) as db:
            with pytest.raises(DbErrors, match="only an admin"):
                await db.execute(text("SELECT admin_skill_create(:n, 'BACKEND')"), {"n": name})
    async with as_user(w["admin"], "ADMIN") as db:
        sid = await db.scalar(text("SELECT admin_skill_create(:n, 'BACKEND')"), {"n": name})
        assert await db.scalar(text("SELECT admin_skill_rename(:i, :n)"),
                               {"i": sid, "n": name + " 2"}) is True  # fmt: skip
        assert await db.scalar(text("SELECT admin_skill_set_active(:i, false)"), {"i": sid})
        await db.commit()
    async with as_user(w["admin"], "ADMIN") as db:
        with pytest.raises(DbErrors):  # no grant: the table stays read-only for the app role
            await db.execute(text("DELETE FROM skills WHERE id = :i"), {"i": sid})


# --------------------------------------------------------------------------- backfill, downgrade


def _migration() -> Any:
    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0019_disputes_admin.py"
    spec = importlib.util.spec_from_file_location("m0019", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_fr_dis_2_the_backfill_opens_the_evidence_window(migrated: str) -> None:
    """An OPEN Phase 10 dispute: EVIDENCE, a deadline 72 h on, a snapshot "as of the migration"
    (D266). Runs inside a rolled-back transaction (D222)."""
    w = await _workspace()
    did = await _dispute(w, status=DisputeStatus.OPEN)
    m = _migration()
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        conn.execute(text("UPDATE disputes SET status = 'EVIDENCE', "
                          "evidence_deadline = now() WHERE status = 'OPEN' AND id <> :d"),
                     {"d": did})  # fmt: skip
        conn.execute(text(m.BACKFILL_EVIDENCE))
        status, hours = conn.execute(
            text("SELECT status, extract(epoch FROM evidence_deadline - now()) / 3600 "
                 "FROM disputes WHERE id = :d"), {"d": did}
        ).one()  # fmt: skip
        kinds = sorted(
            r.kind
            for r in conn.execute(
                text("SELECT kind FROM dispute_evidence WHERE dispute_id = :d"), {"d": did}
            )
        )
        sources = {r.s for r in conn.execute(
            text("SELECT snapshot->>'source' AS s FROM dispute_evidence WHERE dispute_id = :d"),
            {"d": did})}  # fmt: skip
        tx.rollback()
    engine.dispose()
    assert status == "EVIDENCE"
    assert 71.9 < float(hours) <= 72
    assert kinds == ["GITHUB", "REQUIREMENTS", "SPLIT", "SUBMISSIONS"]
    assert sources == {"MIGRATION"}


async def test_the_backfilled_split_has_the_live_snapshot_shape(migrated: str) -> None:
    """The backfill's SPLIT items match `dispute_evidence._Builder.split`: names, not ids, and
    shares as a list (the evidence tab renders both alike)."""
    w = await _workspace()
    did = await _dispute(w, status=DisputeStatus.OPEN, category=DisputeCategory.PAYMENT_SPLIT)
    m = _migration()
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        conn.execute(text("UPDATE disputes SET status = 'EVIDENCE', "
                          "evidence_deadline = now() WHERE status = 'OPEN' AND id <> :d"),
                     {"d": did})  # fmt: skip
        member = conn.execute(text(
            "SELECT tm.id, u.display_name FROM team_members tm JOIN teams t ON t.id = tm.team_id "
            "JOIN users u ON u.id = tm.developer_id WHERE t.project_id = :p "
            "AND tm.developer_id = :a"), {"p": w["pid"], "a": w["dev_a"]}).one()  # fmt: skip
        conn.execute(text(
            "INSERT INTO contribution_splits (project_id, milestone_id, proposed_by, members, "
            "shares, agreements, status) VALUES (:p, :m, :a, ARRAY[CAST(:tm AS uuid)], "
            "jsonb_build_object(CAST(:tm AS text), 10000), "
            "jsonb_build_object(CAST(:tm AS text), 'AGREED'), 'DISPUTED')"),
            {"p": w["pid"], "m": w["m1"], "a": w["dev_a"], "tm": member.id})  # fmt: skip
        conn.execute(text(m.BACKFILL_EVIDENCE))
        snap = conn.execute(text(
            "SELECT snapshot FROM dispute_evidence WHERE dispute_id = :d AND kind = 'SPLIT'"),
            {"d": did}).scalar_one()  # fmt: skip
        tx.rollback()
    engine.dispose()
    (item,) = snap["items"]
    assert set(item) == {"id", "status", "deadline_at", "proposed_by", "shares", "agreed"}
    assert item["proposed_by"] == member.display_name
    assert item["shares"] == [
        {"member": member.display_name, "member_id": str(member.id), "share_bp": 10000}
    ]
    assert item["agreed"] == [str(member.id)]


async def test_the_downgrade_maps_every_state_back_and_the_upgrade_restores(
    migrated: str,
) -> None:
    """0019 → 0018 → 0019 with disputes in every state (D266): EVIDENCE/UNDER_REVIEW become OPEN,
    RESOLVED becomes DECIDED, WITHDRAWN stays; the upgrade's backfill reopens the open ones."""
    from alembic import command  # noqa: PLC0415
    from alembic.config import Config  # noqa: PLC0415

    empty_for_downgrade(migrated)
    ids: dict[DisputeStatus, uuid.UUID] = {}
    for status in (DisputeStatus.EVIDENCE, DisputeStatus.UNDER_REVIEW, DisputeStatus.RESOLVED,
                   DisputeStatus.WITHDRAWN):  # fmt: skip
        w = await _workspace()
        ids[status] = await _dispute(w, status=status)
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "0018_reviews")
    engine = create_engine(migrated)
    try:
        with engine.connect() as conn:
            back = dict(conn.execute(
                text("SELECT id, status::text FROM disputes WHERE id = ANY(:i)"),
                {"i": list(ids.values())}).tuples().all())  # fmt: skip
    finally:
        command.upgrade(cfg, "head")
    with engine.connect() as conn:
        again = dict(conn.execute(
            text("SELECT id, status::text FROM disputes WHERE id = ANY(:i)"),
            {"i": list(ids.values())}).tuples().all())  # fmt: skip
    engine.dispose()
    assert back == {
        ids[DisputeStatus.EVIDENCE]: "OPEN",
        ids[DisputeStatus.UNDER_REVIEW]: "OPEN",
        ids[DisputeStatus.RESOLVED]: "DECIDED",
        ids[DisputeStatus.WITHDRAWN]: "WITHDRAWN",
    }
    assert again == {
        ids[DisputeStatus.EVIDENCE]: "EVIDENCE",
        ids[DisputeStatus.UNDER_REVIEW]: "EVIDENCE",  # reopened: the window is the parties' right
        ids[DisputeStatus.RESOLVED]: "RESOLVED",
        ids[DisputeStatus.WITHDRAWN]: "WITHDRAWN",
    }
