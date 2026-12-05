"""Content for admins (spec §7.2, §13.2, §13.5 screen 53; D281).

- Skills: create, rename, deactivate or reactivate through the admin-checked definers of 0019
  (the table has no app-role grants); a skill is never deleted (bids, profiles and questions
  point at it).
- Question bank CSV: a preview and an import with the same row checks (`question_rules`, plus
  the skill and competency must exist and the text must be new); all or nothing; imported
  questions are DRAFT and inactive until an admin approves them. The export is
  spreadsheet-safe.
- Coding challenges: metadata only, never active here ("Running challenges arrives in Phase 13");
  0019 grants no DELETE on the table, so a challenge is edited, never removed.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Iterator
from typing import Any

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.csv_safe import rows_to_csv
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.question_rules import content_errors, normalise
from app.models.assessment import Competency, QuestionSource, QuestionStatus, ReviewLevel
from app.models.content import CodingChallenge
from app.models.profiles import DeveloperSkill, Question, Skill
from app.schemas.admin_content import (
    AdminSkill,
    ChallengeIn,
    ChallengeOut,
    ChallengePatch,
    ImportReport,
    RowProblem,
)
from app.services.context import Ctx

MAX_CSV_BYTES = 1024 * 1024
MAX_ROWS = 500
COLUMNS = ("skill", "competency", "difficulty", "text", "option_a", "option_b", "option_c",
           "option_d", "correct", "explanation", "code_snippet")  # fmt: skip
REQUIRED = ("skill", "difficulty", "text", "option_a", "option_b", "option_c", "option_d",
            "correct")  # fmt: skip
DOMAIN = ENUM(name="skill_domain", create_type=False)


# --------------------------------------------------------------------------- skills


async def skills(ctx: Ctx) -> list[AdminSkill]:
    """`GET /admin/skills`: every skill, active or not, with how much points at it."""
    authorize(ctx.principal, "admin.content.read")
    q_count = select(func.count()).select_from(Question).where(
        Question.skill_id == Skill.id).scalar_subquery()  # fmt: skip
    d_count = select(func.count()).select_from(DeveloperSkill).where(
        DeveloperSkill.skill_id == Skill.id).scalar_subquery()  # fmt: skip
    rows = (await ctx.db.execute(select(Skill, q_count, d_count).order_by(Skill.name))).all()
    return [AdminSkill(id=s.id, name=s.name, domain=s.domain.value, active=s.active,
                       questions=int(q), developers=int(d)) for s, q, d in rows]  # fmt: skip


async def _definer(ctx: Ctx, call: Any) -> Any:
    try:
        value = await ctx.db.scalar(select(call))
    except IntegrityError as exc:
        await ctx.db.rollback()
        raise InvalidStateTransition("EXISTS", [], "A skill with that name already exists.") \
            from exc  # fmt: skip
    except DBAPIError as exc:
        await ctx.db.rollback()
        if "unique" in str(exc.orig).lower():
            raise InvalidStateTransition("EXISTS", [], "A skill with that name already exists.") \
                from exc  # fmt: skip
        raise
    return value


async def create_skill(ctx: Ctx, name: str, domain: str) -> AdminSkill:
    """`POST /admin/skills`."""
    authorize(ctx.principal, "admin.content.update")
    sid = await _definer(ctx, func.admin_skill_create(name.strip(), cast(domain, DOMAIN)))
    await write_audit(ctx.db, action="skill.create", entity_type="skill", entity_id=sid,
                      actor_id=ctx.uid, actor_role="ADMIN", after={"domain": domain})  # fmt: skip
    await ctx.db.commit()
    return await _skill(ctx, uuid.UUID(str(sid)))


async def update_skill(ctx: Ctx, skill_id: uuid.UUID, name: str | None,
                       active: bool | None) -> AdminSkill:  # fmt: skip
    """`PATCH /admin/skills/{id}`: rename and/or deactivate (never delete)."""
    authorize(ctx.principal, "admin.content.update")
    if await ctx.db.get(Skill, skill_id) is None:
        raise NotFoundError
    if name is not None:
        await _definer(ctx, func.admin_skill_rename(skill_id, name.strip()))
    if active is not None:
        await _definer(ctx, func.admin_skill_set_active(skill_id, active))
    await write_audit(ctx.db, action="skill.update", entity_type="skill", entity_id=skill_id,
                      actor_id=ctx.uid, actor_role="ADMIN",
                      after={"renamed": name is not None, "active": active})  # fmt: skip
    await ctx.db.commit()
    ctx.db.expire_all()
    return await _skill(ctx, skill_id)


async def _skill(ctx: Ctx, skill_id: uuid.UUID) -> AdminSkill:
    for s in await skills(ctx):
        if s.id == skill_id:
            return s
    raise NotFoundError


# --------------------------------------------------------------------------- question bank CSV


def _read(raw: bytes) -> list[dict[str, str]]:
    if len(raw) > MAX_CSV_BYTES:
        raise DomainError("The file is larger than 1 MB.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"file": "Too large"})  # fmt: skip
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DomainError("Save the file as UTF-8 CSV.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"file": "Encoding"}) from exc  # fmt: skip
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
    if missing:
        raise DomainError(f"Missing columns: {', '.join(missing)}.",
                          code=ErrorCode.VALIDATION_ERROR, fields={"file": "Columns"})  # fmt: skip
    rows = list(reader)
    if not rows or len(rows) > MAX_ROWS:
        raise DomainError(f"Between 1 and {MAX_ROWS} questions per file.",
                          code=ErrorCode.VALIDATION_ERROR, fields={"file": "Rows"})  # fmt: skip
    return rows


async def _check(ctx: Ctx, rows: list[dict[str, str]]) -> tuple[list[RowProblem], list[Question]]:
    active = select(func.lower(Skill.name), Skill.id).where(Skill.active)
    names: dict[str, uuid.UUID] = dict((await ctx.db.execute(active)).tuples().all())
    comps = {(s, c): i for i, s, c in (await ctx.db.execute(
        select(Competency.id, Competency.skill_id, Competency.code))).tuples().all()}  # fmt: skip
    existing = {normalise(t) for t in await ctx.db.scalars(select(Question.text))}
    problems: list[RowProblem] = []
    made: list[Question] = []
    seen: set[str] = set()
    for n, row in enumerate(rows, start=2):
        errs: list[str] = []
        skill_id = names.get((row.get("skill") or "").strip().lower())
        if skill_id is None:
            errs.append("unknown or inactive skill")
        code = (row.get("competency") or "").strip()
        comp = comps.get((skill_id, code)) if code and skill_id else None
        if code and comp is None:
            errs.append(f"unknown competency {code!r} for this skill")
        letter = (row.get("correct") or "").strip().upper()
        difficulty = (row.get("difficulty") or "").strip()
        q = {
            "text": (row.get("text") or "").strip(),
            "options": [(row.get(f"option_{x}") or "").strip() for x in "abcd"],
            "correct_index": "ABCD".index(letter)
            if len(letter) == 1 and letter in "ABCD"
            else None,
            "difficulty": int(difficulty) if difficulty.isdigit() else None,
            "explanation": (row.get("explanation") or "").strip() or None,
            "code_snippet": (row.get("code_snippet") or "") or None,
        }
        errs += content_errors(q)
        key = normalise(q["text"]) if isinstance(q["text"], str) else ""
        if key in existing:
            errs.append("the bank already has this question")
        elif key in seen:
            errs.append("repeats an earlier row")
        seen.add(key)
        if errs:
            problems.append(RowProblem(row=n, errors=errs))
            continue
        made.append(Question(
            skill_id=skill_id, competency_id=comp, text=q["text"], options=q["options"],
            correct_index=q["correct_index"], difficulty=q["difficulty"], active=False,
            status=QuestionStatus.DRAFT, source=QuestionSource.HUMAN,
            review_level=ReviewLevel.NONE, explanation=q["explanation"],
            code_snippet=q["code_snippet"],
        ))  # fmt: skip
    return problems, made


async def preview(ctx: Ctx, raw: bytes) -> ImportReport:
    """`POST /admin/question-bank/import/preview`: every row checked, nothing written."""
    authorize(ctx.principal, "admin.content.update")
    rows = _read(raw)
    problems, _made = await _check(ctx, rows)
    return ImportReport(rows=len(rows), ok=not problems, problems=problems)


async def import_csv(ctx: Ctx, raw: bytes) -> ImportReport:
    """`POST /admin/question-bank/import`: all rows or none (422 with every problem)."""
    authorize(ctx.principal, "admin.content.update")
    rows = _read(raw)
    problems, made = await _check(ctx, rows)
    if problems:
        report = ImportReport(rows=len(rows), ok=False, problems=problems)
        raise DomainError("Some rows need fixing; nothing was imported.",
                          code=ErrorCode.VALIDATION_ERROR, fields={"file": "Rows"},
                          extra={"report": report.model_dump(mode="json")})  # fmt: skip
    ctx.db.add_all(made)
    await write_audit(ctx.db, action="question_bank.import", entity_type="question_bank",
                      entity_id=None, actor_id=ctx.uid, actor_role="ADMIN",
                      after={"questions": len(made)})  # fmt: skip
    await ctx.db.commit()
    return ImportReport(rows=len(rows), ok=True, problems=[], imported=len(made))


async def export_csv(ctx: Ctx) -> Iterator[str]:
    """`GET /admin/question-bank.csv`: every question, the import's columns plus status."""
    authorize(ctx.principal, "admin.content.read")
    rows = (await ctx.db.execute(
        select(Question, Skill.name, Competency.code)
        .join(Skill, Skill.id == Question.skill_id)
        .outerjoin(Competency, Competency.id == Question.competency_id)
        .order_by(Skill.name, Question.created_at))).all()  # fmt: skip
    body = [
        (name, code or "", str(q.difficulty), q.text, *(list(q.options) + [""] * 4)[:4],
         "ABCD"[q.correct_index], q.explanation or "", q.code_snippet or "", q.status.value,
         "yes" if q.active else "no")
        for q, name, code in rows
    ]  # fmt: skip
    return rows_to_csv((*COLUMNS, "status", "active"), body)


# --------------------------------------------------------------------------- coding challenges


async def challenges(ctx: Ctx) -> list[ChallengeOut]:
    """`GET /admin/coding-challenges`."""
    authorize(ctx.principal, "admin.content.read")
    rows = (await ctx.db.execute(select(CodingChallenge, Skill.name)
                                 .join(Skill, Skill.id == CodingChallenge.skill_id)
                                 .order_by(Skill.name, CodingChallenge.title))).all()  # fmt: skip
    return [_challenge(c, n) for c, n in rows]


def _challenge(c: CodingChallenge, skill: str) -> ChallengeOut:
    return ChallengeOut(id=c.id, skill_id=c.skill_id, skill=skill, title=c.title,
                        statement_md=c.statement_md, language_id=c.language_id,
                        starter_code=c.starter_code, time_limit_ms=c.time_limit_ms,
                        memory_limit_kb=c.memory_limit_kb, active=c.active,
                        updated_at=c.updated_at)  # fmt: skip


async def create_challenge(ctx: Ctx, body: ChallengeIn) -> ChallengeOut:
    """`POST /admin/coding-challenges`: metadata only, inactive."""
    authorize(ctx.principal, "admin.content.update")
    skill = await ctx.db.get(Skill, body.skill_id)
    if skill is None:
        raise DomainError("Unknown skill.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"skill_id": "Unknown"})  # fmt: skip
    c = CodingChallenge(**body.model_dump(), active=False)
    ctx.db.add(c)
    await ctx.db.flush()
    await write_audit(ctx.db, action="challenge.create", entity_type="coding_challenge",
                      entity_id=c.id, actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip
    await ctx.db.commit()
    await ctx.db.refresh(c)
    return _challenge(c, skill.name)


async def update_challenge(ctx: Ctx, cid: uuid.UUID, body: ChallengePatch) -> ChallengeOut:
    """`PATCH /admin/coding-challenges/{id}`."""
    authorize(ctx.principal, "admin.content.update")
    c = await ctx.db.get(CodingChallenge, cid)
    if c is None:
        raise NotFoundError
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v)
    await write_audit(ctx.db, action="challenge.update", entity_type="coding_challenge",
                      entity_id=c.id, actor_id=ctx.uid, actor_role="ADMIN")  # fmt: skip
    await ctx.db.commit()
    await ctx.db.refresh(c)
    skill = await ctx.db.get(Skill, c.skill_id)
    return _challenge(c, skill.name if skill else "")
