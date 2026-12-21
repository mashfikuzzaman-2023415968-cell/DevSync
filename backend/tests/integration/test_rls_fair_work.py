"""Phase 14's tables in the database (migration 0021; spec §25.1, §25.11, §14.15; D418, D420).

Everything runs against the real roles:

- one row in each of the 17 new tables, read as every kind of person: a reporter's name, an
  investigator's note and a private question never reach the other side;
- only SYSTEM writes, except a person's own policy acceptance;
- records are append-only or change only the columns their life allows;
- evidence text is replaced once, by SYSTEM, in a closed case, and by the fixed sentence only;
- the downgrade refuses while these records exist, and the round trip works without them.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.core.config import Environment
from app.core.fair_work_types import PURGED_TEXT, PolicyKind, SanctionKind
from app.core.money_types import DisputeCategory, DisputeStatus, EvidenceKind
from app.db.context import DbContext
from app.db.session import open_session
from app.models import User
from app.models.agreements import AgreementAcceptance, ProjectAgreement
from app.models.fair_work import (
    Appeal,
    BannedIdentity,
    CaseExport,
    ClientReputationHistory,
    DecisionAcceptance,
    DisputeAssignment,
    DisputeDecision,
    DisputeInfoRequest,
    DisputeNote,
    Report,
    ReviewResponse,
    SettlementOffer,
    UserSanction,
)
from app.models.identity import UserRole
from app.models.money import Dispute, DisputeEvidence, DisputeStatement
from app.models.policies import PolicyAcceptance, PolicyDocument
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    PlanBaseline,
    Project,
    ProjectStatus,
)
from app.models.reviews import Review, ReviewExpectation, ReviewKind
from tests.helpers import empty_for_downgrade, stack_available
from tests.integration.test_rls_bids import as_user, make_bidding_project, make_user
from tests.integration.test_rls_workspace import _workspace

pytestmark = pytest.mark.integration
DbErrors = (ProgrammingError, DBAPIError, IntegrityError)
NOW = datetime(2026, 12, 21, 6, tzinfo=UTC)
SHA = "a" * 64
LONG = "The records of this project show it clearly, as the evidence listed here explains."


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def policy_id() -> uuid.UUID:
    async with system() as db:
        found: uuid.UUID = (await db.scalars(
            select(PolicyDocument.id).where(PolicyDocument.kind == PolicyKind.RIGHTS_POLICY,
                                            PolicyDocument.version == 1))).one()  # fmt: skip
        return found


def agreement(project: uuid.UUID, policy: uuid.UUID, version: int = 1, **kw: Any) -> Any:
    return ProjectAgreement(project_id=project, version=version, terms={"title": "T"}, sha256=SHA,
                            policy_document_id=policy, **kw)  # fmt: skip


async def case() -> dict[str, Any]:
    """The workspace world (client; dev_a a member; dev_b left; outsider; admin) with a running
    project, a version 2 dispute between the client and dev_a, and one row in every table."""
    w = await _workspace()
    policy = await policy_id()
    async with system() as db:
        await db.execute(update(Project).where(Project.id == w["pid"])
                         .values(status=ProjectStatus.IN_PROGRESS))  # fmt: skip
        db.add(ReviewExpectation(project_id=w["pid"], reviewer_id=w["dev_a"],
                                 reviewee_id=w["client"],
                                 kind=ReviewKind.DEV_TO_CLIENT))  # fmt: skip
        await db.flush()
        d = Dispute(project_id=w["pid"], milestone_id=w["m1"], opened_by=w["client"],
                    respondent_id=w["dev_a"], category=DisputeCategory.SCOPE, claim=LONG,
                    requested_outcome="NO_ACTION", status=DisputeStatus.NEGOTIATION,
                    process_version=2, stage_deadline=NOW + timedelta(days=3))  # fmt: skip
        review = Review(project_id=w["pid"], reviewer_id=w["dev_a"], reviewee_id=w["client"],
                        kind=ReviewKind.DEV_TO_CLIENT, scores={"clarity": 4},
                        overall=4)  # fmt: skip
        agreed = agreement(w["pid"], policy)
        ban = UserSanction(user_id=w["dev_a"], kind=SanctionKind.RESTRICTION, scopes=["BIDDING"],
                           starts_at=NOW, ends_at=NOW + timedelta(days=7), reason=LONG,
                           policy_sections=["10.4"], factors={}, source="DIRECT",
                           decided_by=w["admin"])  # fmt: skip
        db.add_all([d, review, agreed, ban])
        await db.flush()
        said = DisputeStatement(dispute_id=d.id, author_id=w["dev_a"], body="My side of it.")
        proof = DisputeEvidence(dispute_id=d.id, kind=EvidenceKind.REQUIREMENTS,
                                snapshot={"items": []})  # fmt: skip
        decision = DisputeDecision(dispute_id=d.id, kind="DECISION", decided_by=w["admin"],
                                   summary=LONG, evidence_considered=[{"id": "e1"}],
                                   policy_sections=["9.4"], checklist={}, findings=LONG,
                                   finding_against="NONE", outcome={"kind": "NO_ACTION"},
                                   preview_hash=SHA, explanation=LONG, sha256=SHA)  # fmt: skip
        db.add_all([said, proof, decision])
        await db.flush()
        rows: dict[str, Any] = {
            "acceptance": PolicyAcceptance(
                user_id=w["dev_a"], document_id=policy, kind=PolicyKind.RIGHTS_POLICY, version=1,
                role=UserRole.DEVELOPER, checkbox_text_sha256=SHA, role_ack_keys=["conduct"]),
            "agreed_by": AgreementAcceptance(
                agreement_id=agreed.id, user_id=w["dev_a"], role="MEMBER"),
            "history": ClientReputationHistory(
                client_id=w["client"], at=NOW, completed_projects=0, pay_on_time=0, pay_late=0,
                open_payment_disputes=0, reason_code="PROJECT_DONE", reason_text="Completed"),
            "response": ReviewResponse(
                review_id=review.id, author_id=w["client"], body="Thank you for the honest words."),
            "offer": SettlementOffer(dispute_id=d.id, offered_by=w["client"], sha256=SHA,
                                     outcome={"kind": "NO_ACTION"}, preview_hash=SHA),
            "assignment": DisputeAssignment(dispute_id=d.id, admin_id=w["admin"], action="CLAIMED",
                                            no_conflict_declared=True),
            "question": DisputeInfoRequest(
                dispute_id=d.id, asked_by=w["admin"], addressed_to=w["dev_a"], due_at=NOW,
                question="When did you send the last file?"),
            "note": DisputeNote(dispute_id=d.id, author_id=w["admin"], body="Private", sha256=SHA),
            "accepted": DecisionAcceptance(decision_id=decision.id, user_id=w["dev_a"]),
            "appeal": Appeal(subject="DECISION", dispute_id=d.id, decision_id=decision.id,
                             appellant_id=w["dev_a"], parts=["OUTCOME"], grounds=LONG, sha256=SHA),
            "sanction_appeal": Appeal(subject="SANCTION", sanction_id=ban.id, sha256=SHA,
                                      appellant_id=w["dev_a"], parts=["SANCTION"], grounds=LONG),
            "banned": BannedIdentity(kind="EMAIL", digest=uuid.uuid4().bytes * 2,
                                     sanction_id=ban.id),
            "report": Report(reporter_id=w["outsider"], target_type="USER", target_id=w["dev_a"],
                             target_user_id=w["dev_a"], category="OTHER", description=LONG),
            "export": CaseExport(dispute_id=d.id, requested_by=w["admin"], reason=LONG),
        }  # fmt: skip
        db.add_all(rows.values())
        await db.flush()
        rows |= {"case": d, "agreement": agreed, "decision": decision, "sanction": ban,
                 "statement": said, "evidence": proof, "review": review}  # fmt: skip
        w["rows"] = {k: (type(r), r.id) for k, r in rows.items()}
        await db.commit()
    return w


async def sees(uid: uuid.UUID, role: str, row: tuple[Any, uuid.UUID]) -> bool:
    async with as_user(uid, role) as db:
        return await db.scalar(select(row[0].id).where(row[0].id == row[1])) is not None


EVERYONE = {"client", "dev_a", "dev_b", "outsider", "admin", "other_client"}
TEAM = {"client", "dev_a", "admin"}
PARTIES = {"client", "dev_a", "admin"}
READERS: dict[str, set[str]] = {
    "acceptance": {"dev_a", "admin"},
    "agreement": TEAM,
    "agreed_by": TEAM,
    "history": EVERYONE,
    "offer": PARTIES,
    "assignment": {"admin"},
    "question": {"dev_a", "admin"},  # not the other party (D420)
    "note": {"admin"},
    "decision": PARTIES,
    "accepted": PARTIES,
    "appeal": PARTIES,
    "sanction_appeal": {"dev_a", "admin"},
    "sanction": {"dev_a", "admin"},
    "banned": {"admin"},
    "report": {"outsider", "admin"},  # never the person reported
    "export": {"admin"},
}


async def test_who_reads_what() -> None:
    w = await case()
    roles = {"client": "CLIENT", "other_client": "CLIENT", "admin": "ADMIN"}
    for name, readers in READERS.items():
        got = {who for who in EVERYONE
               if await sees(w[who], roles.get(who, "DEVELOPER"), w["rows"][name])}  # fmt: skip
        # A member who left stays a participant where the project's own rule says so.
        assert got - {"dev_b"} == readers - {"dev_b"}, name
        if name not in ("agreement", "agreed_by"):
            assert ("dev_b" in got) is ("dev_b" in readers), name


async def test_a_guest_reads_published_policies_and_nothing_else() -> None:
    w = await case()
    async with system() as db:
        draft = PolicyDocument(kind=PolicyKind.TERMS_OF_USE, version=900_001, title="Draft",
                               sections=[], sha256=SHA)  # fmt: skip
        db.add(draft)
        await db.commit()
        hidden = draft.id
    try:
        async with open_session(DbContext.guest()) as db:
            kinds = set(await db.scalars(select(PolicyDocument.kind)))
            assert kinds == set(PolicyKind)
            assert await db.scalar(
                select(PolicyDocument.id).where(PolicyDocument.id == hidden)
            ) is None  # fmt: skip
            for name in READERS:
                model, rid = w["rows"][name]
                assert await db.scalar(select(model.id).where(model.id == rid)) is None, name
        assert not await sees(w["client"], "CLIENT", (PolicyDocument, hidden))
        assert await sees(w["admin"], "ADMIN", (PolicyDocument, hidden))
    finally:
        async with system() as db:  # nothing may delete it, so it is published in the far future
            await db.execute(update(PolicyDocument).where(PolicyDocument.id == hidden).values(
                status="PUBLISHED", published_at=NOW,
                effective_at=NOW + timedelta(days=36500)))  # fmt: skip
            await db.commit()


async def test_a_developer_reads_the_current_agreement_of_an_open_project() -> None:
    client, dev, other = (await make_user("CLIENT"), await make_user("DEVELOPER"),
                          await make_user("CLIENT"))  # fmt: skip
    pid, _slot = await make_bidding_project(client)
    policy = await policy_id()
    async with system() as db:
        old = agreement(pid, policy, status="SUPERSEDED")
        now = agreement(pid, policy, 2, reason="The budget changed")
        db.add_all([old, now])
        await db.flush()
        rows = (ProjectAgreement, old.id), (ProjectAgreement, now.id)
        await db.commit()
    assert [await sees(dev, "DEVELOPER", r) for r in rows] == [False, True]
    assert [await sees(client, "CLIENT", r) for r in rows] == [True, True]
    assert [await sees(other, "CLIENT", r) for r in rows] == [False, False]


async def test_only_system_writes() -> None:
    w = await case()
    copies: dict[str, Callable[[], Any]] = {
        "report": lambda: Report(reporter_id=w["admin"], target_type="USER", target_id=w["dev_a"],
                                 target_user_id=w["dev_a"], category="OTHER", description=LONG),
        "note": lambda: DisputeNote(dispute_id=w["rows"]["case"][1], author_id=w["admin"],
                                    body="x", sha256=SHA),
        "history": lambda: ClientReputationHistory(
            client_id=w["admin"], at=NOW, completed_projects=9, pay_on_time=9, pay_late=0,
            open_payment_disputes=0, reason_code="FORGED", reason_text="Forged"),
    }  # fmt: skip
    for name, build in copies.items():
        async with as_user(w["admin"], "ADMIN") as db:
            db.add(build())
            with pytest.raises(DbErrors):
                await db.flush()
            assert name
    for name in ("sanction", "report", "agreement", "offer"):
        model, rid = w["rows"][name]
        async with as_user(w["admin"], "ADMIN") as db:
            done: Any = await db.execute(
                update(model).where(model.id == rid).values(status=model.status)
            )
            assert done.rowcount == 0, name


async def test_an_approved_plan_change_is_written_by_system_only() -> None:
    """The change-order milestone, its dependency and the baseline (D423): SYSTEM inserts them
    for both sides; a developer, or a client of another project, can't."""
    client, dev = await make_user("CLIENT"), await make_user("DEVELOPER")
    stranger = await make_user("CLIENT")
    pid, _slot = await make_bidding_project(client)

    def order() -> Milestone:
        return Milestone(project_id=pid, name="Extra", duration_days=2, share_bp=0, position=90)

    def baseline() -> PlanBaseline:
        return PlanBaseline(project_id=pid, version=90, cpm={}, reason="Plan change",
                            created_by=client, approved_by_client=True,
                            approved_by_lead=True)  # fmt: skip

    for uid, role in ((dev, "DEVELOPER"), (stranger, "CLIENT")):
        for build in (order, baseline):
            async with as_user(uid, role) as db:
                db.add(build())
                with pytest.raises(DbErrors):
                    await db.flush()
    async with system() as db:
        first, second = order(), order()
        db.add_all([first, second, baseline()])
        await db.flush()
        db.add(MilestoneDependency(project_id=pid, predecessor_id=first.id, successor_id=second.id))
        await db.commit()


async def test_a_person_accepts_for_themselves_only() -> None:
    dev, other = await make_user("DEVELOPER"), await make_user("DEVELOPER")
    policy = await policy_id()

    def row(user: uuid.UUID, **kw: Any) -> PolicyAcceptance:
        base: dict[str, Any] = {"document_id": policy, "kind": PolicyKind.RIGHTS_POLICY,
                                "version": 1, "role": UserRole.DEVELOPER,
                                "checkbox_text_sha256": SHA,
                                "role_ack_keys": ["conduct"]}  # fmt: skip
        return PolicyAcceptance(user_id=user, **{**base, **kw})

    for bad in (row(other), row(dev, role=UserRole.ADMIN), row(dev, version=2),
                row(dev, kind=PolicyKind.TERMS_OF_USE)):  # fmt: skip
        async with as_user(dev, "DEVELOPER") as db:
            db.add(bad)
            with pytest.raises(DbErrors):
                await db.flush()
    async with as_user(dev, "DEVELOPER") as db:
        db.add(row(dev))
        await db.commit()
    async with as_user(dev, "DEVELOPER") as db:
        db.add(row(dev))  # once per document
        with pytest.raises(IntegrityError):
            await db.flush()


async def refused(change: Callable[[Any], Awaitable[Any]]) -> None:
    async with system() as db:
        with pytest.raises(DbErrors):
            await change(db)


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("acceptance", {"version": 2}),
        ("agreed_by", {"role": "CLIENT"}),
        ("history", {"pay_late": 9}),
        ("assignment", {"reason": "Changed"}),
        ("decision", {"finding_against": "CLIENT"}),
        ("accepted", {"accepted_at": NOW}),
        ("agreement", {"terms": {"title": "Other"}}),
        ("response", {"body": "Another answer, written later."}),
        ("offer", {"message": "Changed"}),
        ("question", {"question": "Another question altogether?"}),
        ("appeal", {"grounds": LONG + LONG}),
        ("sanction", {"reason": LONG + LONG}),
        ("sanction", {"ends_at": NOW + timedelta(days=60)}),
        ("report", {"target_user_id": None}),
        ("banned", {"kind": "PHONE"}),
        ("note", {"body": "Rewritten"}),
        ("statement", {"body": "Rewritten"}),
        ("evidence", {"snapshot": {"items": ["other"]}}),
    ],
)
async def test_records_do_not_change_even_for_system(name: str, values: dict[str, Any]) -> None:
    w = await case()
    model, rid = w["rows"][name]
    await refused(lambda db: db.execute(update(model).where(model.id == rid).values(**values)))


async def test_nothing_is_deleted(migration_url: str) -> None:
    w = await case()
    engine = create_engine(migration_url)
    for name in (*READERS, "response", "statement", "evidence"):
        if name == "banned":  # the one record that goes: see the next test
            continue
        model, rid = w["rows"][name]
        with engine.connect() as conn, pytest.raises(DBAPIError):
            conn.execute(model.__table__.delete().where(model.id == rid))
    engine.dispose()


async def test_only_system_forgets_a_banned_identity() -> None:
    """The digest goes with its ban (D410); an admin's own session can't remove it."""
    w = await case()
    model, rid = w["rows"]["banned"]
    async with as_user(w["admin"], "ADMIN") as db:
        with pytest.raises(DbErrors):
            await db.execute(delete(model).where(model.id == rid))
    async with system() as db:
        await db.execute(delete(model).where(model.id == rid))
        assert await db.scalar(select(model.id).where(model.id == rid)) is None


async def test_an_agreement_only_moves_forward_and_a_policy_is_reviewed_once() -> None:
    w = await case()
    model, rid = w["rows"]["agreement"]

    async def move(status: str, **kw: Any) -> None:
        async with system() as db:
            await db.execute(update(model).where(model.id == rid).values(status=status, **kw))
            await db.commit()

    await move("ACCEPTED", accepted_at=NOW)
    with pytest.raises(DbErrors):
        await move("PROPOSED")
    await move("SUPERSEDED")
    with pytest.raises(DbErrors):
        await move("ACCEPTED")
    policy = await policy_id()
    for values in ({"title": "Changed"}, {"sections": []}, {"status": "DRAFT"},
                   {"effective_at": NOW}):  # fmt: skip
        await refused(lambda db, v=values: db.execute(  # type: ignore[misc]
            update(PolicyDocument).where(PolicyDocument.id == policy).values(**v)))  # fmt: skip


async def test_a_hidden_comment_stays_hidden_and_an_answer_is_not_rewritten() -> None:
    w = await case()
    _model, rid = w["rows"]["review"]
    hide = {"comment_hidden": True, "comment_hidden_reason": LONG,
            "comment_hidden_by": w["admin"], "comment_hidden_at": NOW}  # fmt: skip
    async with system() as db:
        await db.execute(update(Review).where(Review.id == rid).values(**hide))
        await db.commit()
    show = {"comment_hidden": False, "comment_hidden_reason": None, "comment_hidden_by": None,
            "comment_hidden_at": None}  # fmt: skip
    for values in (show, {"would_work_again": True}, {"scores_version": 2}):
        await refused(lambda db, v=values: db.execute(  # type: ignore[misc]
            update(Review).where(Review.id == rid).values(**v)))  # fmt: skip


async def test_old_evidence_is_removed_once_from_a_closed_case_only() -> None:
    w = await case()
    gone = {"body": PURGED_TEXT, "purged_at": NOW}
    targets = [("statement", gone), ("note", gone),
               ("evidence", {"snapshot": {"removed": PURGED_TEXT}, "purged_at": NOW})]  # fmt: skip

    def purge(name: str, values: dict[str, Any]) -> Any:
        model, rid = w["rows"][name]
        return update(model).where(model.id == rid).values(**values)

    for name, values in targets:  # the case is still open
        await refused(lambda db, n=name, v=values: db.execute(purge(n, v)))  # type: ignore[misc]
    async with system() as db:
        await db.execute(update(Dispute).where(Dispute.id == w["rows"]["case"][1]).values(
            status=DisputeStatus.CLOSED, closed_at=NOW, closed_by=w["admin"]))  # fmt: skip
        await db.commit()
    await refused(lambda db: db.execute(purge("statement", {"body": "Other", "purged_at": NOW})))
    for name, values in targets:
        async with system() as db:
            await db.execute(purge(name, values))
            await db.commit()
        await refused(lambda db, n=name, v=values: db.execute(purge(n, v)))  # type: ignore[misc]


async def test_only_system_makes_a_senior_admin() -> None:
    admin = await make_user("ADMIN")
    async with as_user(admin, "ADMIN") as db:
        with pytest.raises(DbErrors):
            await db.execute(update(User).where(User.id == admin).values(admin_senior=True))
    async with system() as db:
        await db.execute(update(User).where(User.id == admin).values(admin_senior=True))
        await db.commit()
        assert await db.scalar(select(User.admin_senior).where(User.id == admin))
    dev = await make_user("DEVELOPER")
    await refused(  # only an admin can be senior
        lambda db: db.execute(update(User).where(User.id == dev).values(admin_senior=True))
    )


async def test_one_open_case_offer_and_agreement_at_a_time() -> None:
    w = await case()
    did = w["rows"]["case"][1]
    policy = await policy_id()

    def dispute(category: DisputeCategory) -> Dispute:
        return Dispute(
            project_id=w["pid"], milestone_id=w["m1"], opened_by=w["client"],
            respondent_id=w["dev_a"], category=category, claim=LONG, requested_outcome="NO_ACTION",
            status=DisputeStatus.NEGOTIATION, process_version=2, stage_deadline=NOW,
        )  # fmt: skip

    # D426: the open case about the scope holds no money, so one that does can be opened beside it.
    async with system() as db:
        db.add(dispute(DisputeCategory.PAYMENT))
        await db.commit()
    second = (
        dispute(DisputeCategory.MILESTONE_QUALITY),
        SettlementOffer(dispute_id=did, offered_by=w["dev_a"], sha256=SHA, preview_hash=SHA,
                        outcome={"kind": "NO_ACTION"}),
        agreement(w["pid"], policy, 2, reason="A change"),
        Appeal(subject="DECISION", dispute_id=did, decision_id=w["rows"]["decision"][1],
               appellant_id=w["dev_a"], parts=["OUTCOME"], grounds=LONG, sha256=SHA),
    )  # fmt: skip
    for row in second:
        async with system() as db:
            db.add(row)
            with pytest.raises(IntegrityError):
                await db.flush()


# --------------------------------------------------------------------------- the migration


async def test_the_downgrade_refuses_with_records_and_works_without(migrated: str) -> None:
    from alembic import command  # noqa: PLC0415
    from alembic.config import Config  # noqa: PLC0415

    cfg = Config("alembic.ini")
    await case()
    with pytest.raises(RuntimeError, match=r"can't be undone while .*'user_sanctions'"):
        command.downgrade(cfg, "0020_integrations")
    async with system() as db:  # refused before anything changed
        assert (await db.scalar(select(func.count()).select_from(UserSanction)) or 0) >= 1

    empty_for_downgrade(migrated)
    # A project that already runs, and one still open for bids: 0021 writes their agreements.
    client, admin = await make_user("CLIENT"), await make_user("ADMIN")
    running, _ = await make_bidding_project(client)
    open_one, _ = await make_bidding_project(client)
    async with system() as db:
        await db.execute(update(Project).where(Project.id == running)
                         .values(status=ProjectStatus.IN_PROGRESS))  # fmt: skip
        await db.commit()
    engine = create_engine(migrated)
    try:
        command.downgrade(cfg, "0020_integrations")
        with engine.connect() as conn:
            left = conn.execute(text(
                "SELECT count(*) FROM pg_tables WHERE tablename IN ('appeals', 'reports', "
                "'policy_documents', 'user_sanctions')")).scalar_one()  # fmt: skip
            stages: Any = conn.execute(
                text("SELECT unnest(enum_range(NULL::dispute_status))::text")
            ).scalars().all()  # fmt: skip
    finally:
        command.upgrade(cfg, "head")
    assert left == 0
    assert "NEGOTIATION" not in stages
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT project_id, status, legacy, version, accepted_at IS NOT NULL AS at, "
            "(SELECT count(*) FROM agreement_acceptances x WHERE x.agreement_id = a.id) AS by "
            "FROM project_agreements a WHERE project_id IN (:r, :o)"),
            {"r": running, "o": open_one}).all()  # fmt: skip
        senior: Any = conn.execute(
            text("SELECT id FROM users WHERE admin_senior")).scalars().all()  # fmt: skip
        days = conn.execute(
            text("SELECT review_days, funding_days FROM projects WHERE id = :r"), {"r": running}
        ).one()
        policies = conn.execute(text(
            "SELECT count(*) FROM policy_documents WHERE status = 'PUBLISHED' "
            "AND legal_review = 'PENDING' AND effective_at <= now()")).scalar_one()  # fmt: skip
    engine.dispose()
    assert {r.project_id: (r.status, r.legacy, r.version, r.at, r.by) for r in rows} == {
        running: ("ACCEPTED", True, 1, True, 0),  # nobody is said to have accepted it
        open_one: ("PROPOSED", False, 1, False, 0),
    }
    assert senior == [admin]
    assert tuple(days) == (7, 3)
    assert policies == 3
