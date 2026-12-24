"""The evidence snapshot of a dispute (spec §7.8, §13.5 screen 49; D267, D296, D297).

Written once, by SYSTEM, in the opening transaction: one `dispute_evidence` row per kind, each
`{"as_of", "source", "total", "items": [...]}` (plus `note` where a tab has none). Later edits or
deletions in the workspace never change it (the table is append-only).

What a snapshot never holds: phone numbers, emails, session data, another member's reward, `V` or
`c` (D181, D220; splits hold basis points only). Admins see everything that was captured,
including deleted and edited discussion with its history (D146); parties see a reduced view
(`for_party`): no deleted or past versions of a message, no review weight or flags (D229), and in
an UNFAIR_REVIEW case the reviewer doesn't see which files the reviewee chose (D226).

Each snapshot is at most 256 KB (§14.7): longer lists are cut from the end, with `total` the full
count and `truncated` set, which the screen shows.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money_types import EVIDENCE_SNAPSHOT_MAX_BYTES, DisputeCategory, EvidenceKind
from app.models.agreements import AgreementAcceptance, ProjectAgreement
from app.models.formation import Team, TeamMember
from app.models.money import (
    ContributionSplit,
    Dispute,
    DisputeEvidence,
    MilestoneSubmission,
    SubmissionDecision,
)
from app.models.profiles import StoredFile
from app.models.projects import Milestone, Project
from app.models.reviews import Review, ReviewVisibility
from app.models.workspace import (
    Checkin,
    Comment,
    CommentRevision,
    CommentTarget,
    DiscussionPost,
    DiscussionPostRevision,
    DiscussionThread,
    Task,
    TaskEvidence,
)
from app.services import case_records, github_evidence
from app.services.people import display_names
from app.services.workspace import WorkspaceRole

SOURCE = "OPENING"
NOT_CAPTURED = "Not captured for this dispute."
NO_MILESTONE_DAYS = github_evidence.NO_MILESTONE.days
MAX_ITEMS = 500  # a first bound before the byte bound


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _s(value: uuid.UUID | None) -> str | None:
    return str(value) if value is not None else None


def kinds_for(category: DisputeCategory, *, has_milestone: bool, has_split: bool) -> list[str]:
    """The tabs a case shows (§13.5 screen 49), by category."""
    if category is DisputeCategory.UNFAIR_REVIEW:
        return [EvidenceKind.REQUIREMENTS, EvidenceKind.REVIEW, EvidenceKind.DISCUSSION,
                EvidenceKind.GITHUB, EvidenceKind.AGREEMENT]  # fmt: skip
    kinds = [EvidenceKind.REQUIREMENTS]
    if has_milestone:
        kinds += [EvidenceKind.SUBMISSIONS, EvidenceKind.REVISIONS, EvidenceKind.APPROVALS]
    kinds += [EvidenceKind.DISCUSSION, EvidenceKind.TASK_BOARD, EvidenceKind.CHECKINS]
    if has_split:
        kinds.append(EvidenceKind.SPLIT)
    kinds += [EvidenceKind.GITHUB, EvidenceKind.AGREEMENT, EvidenceKind.PAYMENTS]
    return [k.value for k in kinds]


def bounded(items: list[dict[str, Any]], **extra: Any) -> tuple[dict[str, Any], bool]:
    """`{"total", "items", ...}` within the snapshot size limit, cutting items from the end."""
    total = len(items)
    keep = items[:MAX_ITEMS]
    while True:
        doc = {**extra, "total": total, "items": keep}
        size = len(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode())
        if size <= EVIDENCE_SNAPSHOT_MAX_BYTES or not keep:
            return doc, len(keep) < total
        keep = keep[: max(0, len(keep) * 3 // 4)]


class _Builder:
    def __init__(self, db: AsyncSession, dispute: Dispute, now: datetime) -> None:
        self.db = db
        self.d = dispute
        self.now = now
        self.project: Project | None = None
        self.milestone: Milestone | None = None
        self.names: dict[uuid.UUID, str] = {}
        self.files: list[uuid.UUID] = []
        # What a kind's snapshot says besides its items (a note, the repository).
        self.about: dict[str, dict[str, Any]] = {}

    async def load(self) -> None:
        self.project = await self.db.get(Project, self.d.project_id)
        if self.d.milestone_id is not None:
            self.milestone = await self.db.get(Milestone, self.d.milestone_id)

    @property
    def since(self) -> datetime:
        """The period the case looks at: the milestone's start, else 30 days back."""
        if self.milestone is not None and self.milestone.actual_start is not None:
            return datetime.combine(self.milestone.actual_start, time.min, tzinfo=UTC)
        return self.now - timedelta(days=NO_MILESTONE_DAYS)

    async def name_all(self, ids: Iterable[uuid.UUID | None]) -> None:
        wanted = {i for i in ids if i is not None and i not in self.names}
        self.names.update(await display_names(self.db, wanted))

    def who(self, uid: uuid.UUID | None) -> str | None:
        return self.names.get(uid, "Deleted user") if uid is not None else None

    async def _files(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        wanted = list(set(ids))
        if not wanted:
            return {}
        rows = await self.db.execute(
            select(StoredFile.id, StoredFile.original_name).where(
                StoredFile.id.in_(wanted), StoredFile.project_id == self.d.project_id
            )
        )
        found = {r[0]: r[1] for r in rows.all()}
        self.files += [f for f in found if f not in self.files]
        return found

    # ------------------------------------------------------------------ kinds

    async def requirements(self) -> list[dict[str, Any]]:
        p, m = self.project, self.milestone
        if p is None:
            return []
        return [{
            "project_title": p.title, "project_summary": p.summary,
            "project_description": p.description,
            "milestone_id": _s(m.id) if m else None, "milestone_name": m.name if m else None,
            "milestone_description": m.description if m else None,
            "share_bp": m.share_bp if m else None, "duration_days": m.duration_days if m else None,
            "actual_start": _iso(m.actual_start) if m else None,
        }]  # fmt: skip

    async def _submissions(self) -> list[MilestoneSubmission]:
        if self.milestone is None:
            return []
        return list(
            await self.db.scalars(
                select(MilestoneSubmission)
                .where(MilestoneSubmission.milestone_id == self.milestone.id)
                .order_by(MilestoneSubmission.round)
            )
        )

    async def submissions(self) -> list[dict[str, Any]]:
        rows = await self._submissions()
        names = await self._files(e for s in rows for e in s.evidence_ids)
        await self.name_all([s.submitted_by for s in rows] + [s.decided_by for s in rows])
        return [{
            "id": str(s.id), "round": s.round, "description": s.description,
            "submitted_by": self.who(s.submitted_by), "submitted_at": _iso(s.submitted_at),
            "evidence_ids": [str(e) for e in s.evidence_ids],
            "files": [{"id": str(e), "name": names[e]} for e in s.evidence_ids if e in names],
            "decision": s.decision.value, "rating": s.rating,
            "reason": s.reason.value if s.reason else None, "comment": s.comment,
            "decided_at": _iso(s.decided_at),
        } for s in rows]  # fmt: skip

    async def revisions(self) -> list[dict[str, Any]]:
        rows = [s for s in await self._submissions() if s.decision is SubmissionDecision.CHANGES]
        return [{"round": s.round, "reason": s.reason.value if s.reason else None,
                 "comment": s.comment, "decided_at": _iso(s.decided_at)} for s in rows]  # fmt: skip

    async def approvals(self) -> list[dict[str, Any]]:
        rows = await self._submissions()
        m = self.milestone
        items = [{
            "round": s.round, "decision": s.decision.value, "auto": s.auto, "rating": s.rating,
            "submitted_at": _iso(s.submitted_at), "auto_approve_at": _iso(s.auto_approve_at),
            "decided_at": _iso(s.decided_at),
        } for s in rows]  # fmt: skip
        if m is not None:
            items.append({"milestone_status": m.status.value,
                          "milestone_auto_approve_at": _iso(m.auto_approve_at),
                          "revision_count": m.revision_count})  # fmt: skip
        return items

    async def discussion(self) -> list[dict[str, Any]]:
        """The milestone's comments (or the project's, without a milestone) and the discussion
        posts in the period, deleted and edited ones with their history (admin only, D146)."""
        q = select(Comment).where(Comment.project_id == self.d.project_id,
                                  Comment.created_at >= self.since)  # fmt: skip
        if self.milestone is not None:
            q = q.where(Comment.target_type == CommentTarget.MILESTONE,
                        Comment.target_id == self.milestone.id)  # fmt: skip
        comments = list(await self.db.scalars(q.order_by(Comment.created_at, Comment.id)))
        posts = list(await self.db.scalars(
            select(DiscussionPost).where(DiscussionPost.project_id == self.d.project_id,
                                         DiscussionPost.created_at >= self.since)
            .order_by(DiscussionPost.created_at, DiscussionPost.id)
        ))  # fmt: skip
        threads = {
            t.id: t.title
            for t in await self.db.scalars(
                select(DiscussionThread).where(DiscussionThread.project_id == self.d.project_id)
            )
        }
        c_hist = await self._history(CommentRevision, CommentRevision.comment_id,
                                     [c.id for c in comments])  # fmt: skip
        p_hist = await self._history(DiscussionPostRevision, DiscussionPostRevision.post_id,
                                     [p.id for p in posts])  # fmt: skip
        await self.name_all([c.author_id for c in comments] + [p.author_id for p in posts])
        items = [{
            "type": "COMMENT", "id": str(c.id), "author": self.who(c.author_id),
            "author_id": str(c.author_id), "body": c.body, "created_at": _iso(c.created_at),
            "edited_at": _iso(c.edited_at), "deleted_at": _iso(c.deleted_at),
            "history": c_hist.get(c.id, []),
        } for c in comments]  # fmt: skip
        items += [{
            "type": "POST", "id": str(p.id), "thread": threads.get(p.thread_id, ""),
            "author": self.who(p.author_id), "author_id": str(p.author_id), "body": p.body,
            "created_at": _iso(p.created_at), "edited_at": _iso(p.edited_at),
            "deleted_at": _iso(p.deleted_at), "history": p_hist.get(p.id, []),
        } for p in posts]  # fmt: skip
        return sorted(items, key=lambda i: (i["created_at"] or "", i["id"]))

    async def _history(self, model: Any, key: Any, ids: list[uuid.UUID]) -> dict[Any, list[Any]]:
        if not ids:
            return {}
        out: dict[Any, list[Any]] = {}
        rows: list[Any] = list(
            await self.db.scalars(select(model).where(key.in_(ids)).order_by(model.created_at))
        )
        for r in rows:
            parent = r.comment_id if hasattr(r, "comment_id") else r.post_id
            out.setdefault(parent, []).append({"body": r.body, "at": _iso(r.created_at)})
        return out

    async def task_board(self) -> list[dict[str, Any]]:
        q = select(Task).where(Task.project_id == self.d.project_id)
        if self.milestone is not None:
            q = q.where(Task.milestone_id == self.milestone.id)
        tasks = list(await self.db.scalars(q.order_by(Task.milestone_id, Task.position, Task.id)))
        evidence = list(await self.db.scalars(
            select(TaskEvidence).where(TaskEvidence.task_id.in_([t.id for t in tasks]))
        )) if tasks else []  # fmt: skip
        names = await self._files(e.file_id for e in evidence if e.file_id is not None)
        await self.name_all(t.assignee_id for t in tasks)
        by_task: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for e in evidence:
            by_task.setdefault(e.task_id, []).append({
                "kind": e.kind.value, "url": e.url, "note": e.note,
                "file": {"id": str(e.file_id), "name": names[e.file_id]}
                if e.file_id is not None and e.file_id in names else None,
            })  # fmt: skip
        return [{
            "id": str(t.id), "title": t.title, "status": t.status.value,
            "assignee": self.who(t.assignee_id), "estimate_hours": str(t.estimate_hours),
            "progress_pct": t.progress_pct, "deadline": _iso(t.deadline),
            "last_activity_at": _iso(t.last_activity_at), "evidence": by_task.get(t.id, []),
        } for t in tasks]  # fmt: skip

    async def checkins(self) -> list[dict[str, Any]]:
        rows = (await self.db.execute(
            select(Checkin, TeamMember.developer_id)
            .join(TeamMember, TeamMember.id == Checkin.team_member_id)
            .where(Checkin.project_id == self.d.project_id,
                   Checkin.week_start >= self.since.date())
            .order_by(Checkin.week_start, Checkin.id)
        )).all()  # fmt: skip
        await self.name_all(dev for _c, dev in rows)
        return [{
            "member": self.who(dev), "week_start": _iso(c.week_start), "done": c.done,
            "next": c.next, "blockers": c.blockers, "confidence": c.confidence,
            "on_time": c.on_time,
        } for c, dev in rows]  # fmt: skip

    async def split(self) -> list[dict[str, Any]]:
        if self.milestone is None:
            return []
        rows = list(await self.db.scalars(
            select(ContributionSplit).where(ContributionSplit.milestone_id == self.milestone.id)
        ))  # fmt: skip
        members = {m.id: m.developer_id for m in await self.db.scalars(
            select(TeamMember).join(Team, Team.id == TeamMember.team_id)
            .where(Team.project_id == self.d.project_id))}  # fmt: skip
        await self.name_all(members.values())
        return [{
            "id": str(r.id), "status": r.status.value, "deadline_at": _iso(r.deadline_at),
            "proposed_by": self.who(r.proposed_by),
            "shares": [{"member": self.who(members.get(uuid.UUID(k))), "member_id": k,
                        "share_bp": int(v)} for k, v in sorted(dict(r.shares).items())],
            "agreed": sorted(str(a) for a in dict(r.agreements or {})),
        } for r in rows]  # fmt: skip

    async def review(self) -> list[dict[str, Any]]:
        if self.d.review_id is None:
            return []
        r = await self.db.get(Review, self.d.review_id)
        if r is None or r.visibility is not ReviewVisibility.VISIBLE:  # D271: never a hidden one
            return []
        await self.name_all([r.reviewer_id, r.reviewee_id])
        return [{
            "id": str(r.id), "kind": r.kind.value, "reviewer": self.who(r.reviewer_id),
            "reviewee": self.who(r.reviewee_id), "scores": dict(r.scores), "overall": r.overall,
            "comment": r.comment, "status": r.status.value,
            # Admin only (D229): removed by `for_party`.
            "weight": str(r.weight), "flags": list(r.flags),
        }]  # fmt: skip

    async def github(self) -> list[dict[str, Any]]:
        """The period's commits and pull requests as they were last synced (D322). A later sync, or
        another repository, doesn't change this copy."""
        rows, self.about[EvidenceKind.GITHUB] = await github_evidence.activity(
            self.db, self.d.project_id, self.milestone, self.now
        )
        await self.name_all([e.developer_id for e in rows])
        return [{
            "kind": e.kind.value, "id": e.external_id, "author": e.author_login,
            "member": self.who(e.developer_id), "at": _iso(e.occurred_at), "state": e.state,
            "merged_at": _iso(e.merged_at),
        } for e in rows]  # fmt: skip

    async def agreement(self) -> list[dict[str, Any]]:
        """Every version of the project's agreement with its hash and who accepted it (§25.9)."""
        versions = list(await self.db.scalars(
            select(ProjectAgreement).where(ProjectAgreement.project_id == self.d.project_id)
            .order_by(ProjectAgreement.version)
        ))  # fmt: skip
        accepted = list(await self.db.scalars(
            select(AgreementAcceptance).where(
                AgreementAcceptance.agreement_id.in_([v.id for v in versions]))
            .order_by(AgreementAcceptance.accepted_at, AgreementAcceptance.id)
        )) if versions else []  # fmt: skip
        await self.name_all(a.user_id for a in accepted)
        return [{
            "version": v.version, "status": v.status, "legacy": v.legacy, "sha256": v.sha256,
            "terms": v.terms, "created_at": _iso(v.created_at),
            "accepted_by": [{"name": self.who(a.user_id), "role": a.role,
                             "accepted_at": _iso(a.accepted_at)}
                            for a in accepted if a.agreement_id == v.id],
        } for v in versions]  # fmt: skip

    async def payments(self) -> list[dict[str, Any]]:
        """The project's payment timeline as its client sees it: milestone amounts, never one
        member's own payout (D439)."""
        from app.services import payment_timeline  # noqa: PLC0415 - it imports the workspace

        if self.project is None:
            return []
        events = await payment_timeline.lines(self.db, self.project, role=WorkspaceRole.CLIENT,
                                              uid=self.project.client_id)  # fmt: skip
        return [e.model_dump(mode="json") for e in events]


async def build(db: AsyncSession, dispute: Dispute, now: datetime) -> list[DisputeEvidence]:
    """Write the snapshot, one row per kind, in the caller's SYSTEM transaction (D267)."""
    b = _Builder(db, dispute, now)
    await b.load()
    has_split = dispute.milestone_id is not None and await db.scalar(
        select(ContributionSplit.id).where(ContributionSplit.milestone_id == dispute.milestone_id)
    ) is not None  # fmt: skip
    rows: list[DisputeEvidence] = []
    for kind in kinds_for(dispute.category, has_milestone=dispute.milestone_id is not None,
                          has_split=has_split):  # fmt: skip
        before = len(b.files)
        extra: dict[str, Any] = {"as_of": _iso(now), "source": SOURCE}
        items = await getattr(b, kind.lower())()
        snapshot, truncated = bounded(items, **extra, **b.about.get(kind, {}))
        row = DisputeEvidence(dispute_id=dispute.id, kind=kind, snapshot=snapshot,
                              file_ids=b.files[before:], truncated=truncated)  # fmt: skip
        row.sha256 = case_records.seal(row)
        db.add(row)
        rows.append(row)
    await db.flush()
    return rows


# --------------------------------------------------------------------------- the party view


def for_party(kind: str, snapshot: dict[str, Any], *, hide_files: bool = False) -> dict[str, Any]:
    """The reduced view parties read (D267): no deleted or past versions of a message, no review
    weight or flags; `hide_files` drops file references (the reviewer of an UNFAIR_REVIEW case,
    D226)."""
    doc = dict(snapshot)
    items = [dict(i) for i in doc.get("items", [])]
    if kind == EvidenceKind.DISCUSSION:
        kept = [{k: v for k, v in i.items() if k != "history"} for i in items
                if i.get("deleted_at") is None]  # fmt: skip
        # The count of what was cut by the size limit stays; deleted messages aren't counted.
        doc["total"] = int(doc.get("total", len(items))) - (len(items) - len(kept))
        items = kept
    elif kind == EvidenceKind.REVIEW:
        items = [{k: v for k, v in i.items() if k not in ("weight", "flags")} for i in items]
    if hide_files:
        for i in items:
            i.pop("files", None)
            i.pop("evidence_ids", None)
            for e in i.get("evidence", []) or []:
                e.pop("file", None)
    doc["items"] = items
    return doc
