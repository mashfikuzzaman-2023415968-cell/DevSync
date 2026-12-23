"""`coding.similarity` (D331): compare a judged session with the other developers' sessions on the
same problem and with the reference solution. A match only asks an admin to look: it raises a
CODE_SIMILARITY flag on the later developer's session and puts it in the review queue. It never
touches reputation, and nothing is voided without an admin.

The comparison runs between two transactions, so it never holds one open while it computes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select

from app.algorithms.code_similarity import Fingerprint, fingerprint, is_match, similarity
from app.core.coding_rules import (
    CODING_LANGUAGES,
    SIMILARITY_LOOKBACK,
    SIMILARITY_MAX_COMPARE,
    SIMILARITY_MIN_TOKENS,
    SIMILARITY_THRESHOLD,
    normalise_output,
)
from app.core.coding_types import CodingStatus
from app.core.logging import get_logger
from app.db.context import DbContext
from app.db.session import open_session
from app.models.coding import ChallengeSolution, CodingAttempt
from app.models.content import CodingChallenge
from app.models.reviews import FlagRule, IntegrityFlag
from app.services import integrity

log = get_logger(__name__)
REFERENCE = "reference"
Q4 = Decimal("0.0001")


@dataclass(frozen=True)
class _Session:
    id: uuid.UUID
    user_id: uuid.UUID
    submitted_at: datetime
    source: str


@dataclass(frozen=True)
class Match:
    """The later session (the flag's subject) and what it resembles."""

    later: _Session
    other: _Session | None  # None: the reference solution
    score: Decimal

    @property
    def key(self) -> str:
        other = REFERENCE if self.other is None else str(self.other.id)
        return "|".join(sorted((str(self.later.id), other)))


@dataclass(frozen=True)
class _Loaded:
    mine: _Session
    others: list[_Session]
    reference: str | None
    challenge_id: uuid.UUID
    challenge: str
    language: str


def _session(a: CodingAttempt) -> _Session:
    return _Session(a.id, a.user_id, a.submitted_at or a.started_at, a.source)


async def _load(attempt_id: uuid.UUID, now: datetime) -> _Loaded | None:
    async with open_session(DbContext.system(), job=True) as db:
        a = await db.get(CodingAttempt, attempt_id)
        if a is None or not a.scored or a.judged_at is None or a.status is CodingStatus.ERROR:
            return None
        c = await db.get_one(CodingChallenge, a.challenge_id)
        rows = await db.scalars(
            select(CodingAttempt)
            .where(CodingAttempt.challenge_id == a.challenge_id, CodingAttempt.scored.is_(True),
                   CodingAttempt.user_id != a.user_id, CodingAttempt.judged_at.is_not(None),
                   CodingAttempt.status != CodingStatus.ERROR,
                   CodingAttempt.submitted_at > now - SIMILARITY_LOOKBACK)
            .order_by(CodingAttempt.submitted_at.desc(), CodingAttempt.id)
            .limit(SIMILARITY_MAX_COMPARE)
        )  # fmt: skip
        starter = normalise_output(c.starter_code)
        solution = await db.get(ChallengeSolution, c.id)
        return _Loaded(
            mine=_session(a),
            # Two developers who both handed in the starter code copied nothing.
            others=[_session(o) for o in rows if normalise_output(o.source) != starter],
            reference=solution.source if solution is not None else None,
            challenge_id=c.id, challenge=c.title, language=CODING_LANGUAGES[c.language_id].key,
        )  # fmt: skip


def _alike(a: Fingerprint, b: Fingerprint) -> bool:
    return is_match(a, b, threshold=SIMILARITY_THRESHOLD, min_tokens=SIMILARITY_MIN_TOKENS)


def matches(data: _Loaded) -> list[Match]:
    """At most one flag for this session, for what it resembles most, and one for each later
    session that was judged first (its own check couldn't see this one yet). PURE."""
    mine = fingerprint(data.mine.source, data.language)
    if mine.tokens < SIMILARITY_MIN_TOKENS:
        return []
    best: Match | None = None
    later: list[Match] = []
    for o in data.others:
        theirs = fingerprint(o.source, data.language)
        if not _alike(mine, theirs):
            continue
        score = similarity(mine, theirs)
        if (o.submitted_at, o.id.int) > (data.mine.submitted_at, data.mine.id.int):
            later.append(Match(o, data.mine, score))
        elif best is None or score > best.score:
            best = Match(data.mine, o, score)
    if data.reference is not None:
        reference = fingerprint(data.reference, data.language)
        score = similarity(mine, reference)
        if _alike(mine, reference) and (best is None or score > best.score):
            best = Match(data.mine, None, score)
    return [*([best] if best else []), *later]


async def check(attempt_id: uuid.UUID, now: datetime) -> bool:
    """Idempotent by attempt id: a pair that has a flag, open or decided, gets no second one."""
    data = await _load(attempt_id, now)
    found = matches(data) if data is not None else []
    if data is None or not found:
        return False
    raised = 0
    async with open_session(DbContext.system(), job=True) as db:
        # Two sessions on one problem can be checked at the same time.
        await db.execute(select(func.pg_advisory_xact_lock(
            func.hashtextextended(f"similarity|{data.challenge_id}", 0))))  # fmt: skip
        for m in found:
            if await db.scalar(select(IntegrityFlag.id).where(
                IntegrityFlag.rule == FlagRule.CODE_SIMILARITY, IntegrityFlag.subject_key == m.key,
            ).limit(1)):  # fmt: skip
                continue
            a = await db.get(CodingAttempt, m.later.id, with_for_update=True)
            if a is None:  # its account was deleted meanwhile
                continue
            a.flagged = True
            await integrity.upsert_flag(
                db, FlagRule.CODE_SIMILARITY, "USER", [m.later.user_id],
                {"challenge": data.challenge, "challenge_id": str(data.challenge_id),
                 "attempt_id": str(m.later.id),
                 "other_attempt_id": str(m.other.id) if m.other else None,
                 "similarity": str(m.score.quantize(Q4, rounding=ROUND_HALF_UP))},
                now=now, key=m.key,
            )  # fmt: skip
            raised += 1
        await db.commit()
    log.info("coding_similarity_checked", attempt_id=str(attempt_id), flags=raised)
    return raised > 0
