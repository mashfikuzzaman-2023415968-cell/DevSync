"""The reputation consistency check (spec §17 Phase 11 gate check "reputation consistency
script"; D237).

For every developer with a PLATFORM history row:

1. the §9.1.1 record is rebuilt from the database with the same builders the job uses
   (`reputation_update.project_record`, over the reviews' stored weights) and must equal the
   stored row to 4 places;
2. the snapshot is recomputed by the pure engine from the stored history and must equal the
   stored snapshot at its stored precision (3 places).

Read-only: it writes nothing. `scripts/reputation_check.py` prints its result; the gate runs it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.reputation import ReputationParams, compute_snapshot
from app.models.formation import TeamMember
from app.models.projects import Project
from app.models.reputation import ReputationHistory, ReputationSnapshot, ReputationSource
from app.models.reviews import Review, ReviewVisibility
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import (
    integrity,
    platform_settings,
    reputation_engine,
    reputation_inputs,
    reputation_update,
)
from app.services.workspace import team_of

Q3 = Decimal("0.001")
SNAPSHOT_FIELDS = ("omega", "x", "xm", "beta", "mu", "t", "c", "p")


@dataclass
class CheckResult:
    rows: int = 0
    developers: int = 0
    mismatches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rows > 0 and not self.mismatches


async def _record_matches(db: AsyncSession, row: ReputationHistory, state: integrity.FlagState
                          ) -> list[str]:  # fmt: skip
    project = await db.get(Project, row.project_id)
    team = await team_of(db, row.project_id) if row.project_id else None
    member = None
    if team is not None:
        member = await db.scalar(
            select(TeamMember).where(TeamMember.team_id == team.id,
                                     TeamMember.developer_id == row.developer_id)
        )  # fmt: skip
    if project is None or member is None:
        return [f"{row.id}: its project or membership is gone"]
    reviews = list(
        await db.scalars(
            select(Review).where(Review.project_id == project.id,
                                 Review.visibility == ReviewVisibility.VISIBLE)
            .order_by(Review.id)
        )
    )  # fmt: skip
    t_days, first_start = await reputation_update.member_timing(
        db, project, row.developer_id, member.joined_at
    )
    record = await reputation_update.project_record(
        db, project, member, reviews=reviews, trust={}, state=state, t_days=t_days,
        first_start=first_start,
    )  # fmt: skip
    q = reputation_update.q4
    stored = (row.domain.value, row.client_key, row.t_days, row.deadline_days, q(row.gamma_comm),
              q(row.gamma_team), tuple(q(v) for v in row.internal_slots),
              tuple(q(v) for v in row.external_slots))  # fmt: skip
    built = (
        record.domain,
        record.client_key,
        record.t_days,
        record.deadline_days,
        record.gamma_comm,
        record.gamma_team,
        record.internal_slots,
        record.external_slots,
    )
    if stored != built:  # fmt: skip
        return [f"{row.id}: stored record {stored} != rebuilt {built}"]
    return []


async def check(db: AsyncSession, project_id: uuid.UUID | None = None) -> CheckResult:
    """Every PLATFORM row (or one project's) and its developers' snapshots (D237). A stored row
    reflects the evidence of its last update: run the updates first (`--rerun`) when flags,
    contests or trust may have changed since."""
    result = CheckResult()
    _version, settings = await platform_settings.get_active(db)
    state = await integrity.flag_state(db)
    rows = list(
        await db.scalars(
            select(ReputationHistory)
            .where(
                ReputationHistory.source == ReputationSource.PLATFORM,
                *([ReputationHistory.project_id == project_id] if project_id else []),
            )
            .order_by(ReputationHistory.completed_at, ReputationHistory.id)
        )
    )
    result.rows = len(rows)
    for row in rows:
        result.mismatches += await _record_matches(db, row, state)
    developers = sorted({r.developer_id for r in rows}, key=str)
    result.developers = len(developers)
    # The same β for newcomers the updates use: resolved from every history (D98).
    everyone = await reputation_engine.developers_with_history(db)
    beta0 = await reputation_engine.resolve_newcomer_review(db, everyone, settings)
    params = reputation_inputs.params_from_settings(settings, beta0)
    for dev in developers:
        await _snapshot_matches(db, dev, params, settings, result)
    return result


async def _snapshot_matches(
    db: AsyncSession,
    developer_id: uuid.UUID,
    params: ReputationParams,
    settings: PlatformSettingsValues,
    result: CheckResult,
) -> None:
    history = await reputation_inputs.load_history(db, developer_id)
    ev = await reputation_inputs.evidence(db, developer_id, settings)
    records = [reputation_inputs.to_record(h) for h in history]
    snap = compute_snapshot(records, params, ev).snapshot
    stored = await db.scalar(
        select(ReputationSnapshot).where(ReputationSnapshot.developer_id == developer_id)
    )
    if stored is None:
        result.mismatches.append(f"{developer_id}: no stored snapshot")
        return
    for name in SNAPSHOT_FIELDS:
        want = getattr(snap, name).quantize(Q3)
        have = Decimal(getattr(stored, name)).quantize(Q3)
        if want != have:
            result.mismatches.append(f"{developer_id}: {name} stored {have} != computed {want}")
    if stored.completed_projects != snap.completed_projects:
        result.mismatches.append(f"{developer_id}: completed projects differ")


def line(result: CheckResult) -> str:
    """The script's one line (D237)."""
    state = "PASS" if result.ok else "FAIL"
    return (f"reputation-check: {state} rows={result.rows} developers={result.developers} "
            f"mismatches={len(result.mismatches)}")  # fmt: skip
