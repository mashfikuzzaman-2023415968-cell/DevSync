"""Platform settings for admins (spec §6.2, §13.5 screen 54; D277).

Read the active version (its number is the ETag); save a new version with a step-up, the version
the admin edited (If-Match: 428 without it, 409 when another admin saved first, checked under the
settings lock) and a reason of 20–2000; per-field 422s come from `validate_settings`. The single
audit entry is `create_version`'s own. History lists versions newest first; the diff compares two
stored versions key by key (from `platform_settings`, never the redacted audit). Changes apply
within a minute (the 60 s settings cache).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.core.authz import authorize
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import PlatformSettings
from app.models.identity import User
from app.schemas.admin_settings import (
    SettingsChange,
    SettingsDiff,
    SettingsHistory,
    SettingsOut,
    SettingsVersion,
)
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import platform_settings
from app.services.context import Ctx, require_step_up

PAGE = 25
MAX_VERSION_DIGITS = 9


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def parse_if_match(raw: str | None) -> int:
    """`If-Match: "7"` (or W/"7", or 7) → 7; 428 without it, 422 when it isn't a version."""
    if raw is None or not raw.strip():
        raise DomainError(code=ErrorCode.PRECONDITION_REQUIRED, fields={"If-Match": "Required"})
    text = raw.strip().removeprefix("W/").strip('"')
    if not text.isdigit() or len(text) > MAX_VERSION_DIGITS:
        raise DomainError("If-Match must be a settings version.", code=ErrorCode.VALIDATION_ERROR,
                          fields={"If-Match": "Invalid"})  # fmt: skip
    return int(text)


async def _names(db: Any, ids: list[Any]) -> dict[Any, str]:
    ids = [i for i in ids if i is not None]
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return dict(rows.tuples().all())


async def current(ctx: Ctx) -> SettingsOut:
    """`GET /admin/settings`."""
    authorize(ctx.principal, "admin.settings.read")
    async with _system() as db:
        row = await db.scalar(select(PlatformSettings).order_by(PlatformSettings.version.desc())
                              .limit(1))  # fmt: skip
        if row is None:
            raise NotFoundError
        names = await _names(db, [row.changed_by])
        return SettingsOut(version=row.version, values=dict(row.values), changed_at=row.created_at,
                           changed_by=names.get(row.changed_by), reason=row.reason,
                           fields_schema=PlatformSettingsValues.model_json_schema())  # fmt: skip


async def save(ctx: Ctx, values: dict[str, Any], reason: str, if_match: str | None) -> SettingsOut:
    """`PUT /admin/settings` (step-up, If-Match, D277)."""
    authorize(ctx.principal, "admin.settings.update")
    require_step_up(ctx)
    expected = parse_if_match(if_match)
    async with _system() as db:
        await platform_settings.create_version(
            db, values, reason=reason, changed_by=ctx.uid, actor_role="ADMIN",
            expected_version=expected,
        )  # fmt: skip
        await db.commit()
    return await current(ctx)


async def history(ctx: Ctx, before: int | None = None) -> SettingsHistory:
    """`GET /admin/settings/history`: newest first, 25 a page."""
    authorize(ctx.principal, "admin.settings.read")
    async with _system() as db:
        q = select(PlatformSettings.version, PlatformSettings.created_at,
                   PlatformSettings.changed_by, PlatformSettings.reason)  # fmt: skip
        if before is not None:
            q = q.where(PlatformSettings.version < before)
        rows = (await db.execute(q.order_by(PlatformSettings.version.desc()).limit(PAGE + 1))).all()
        more = len(rows) > PAGE
        rows = rows[:PAGE]
        names = await _names(db, [r[2] for r in rows])
        return SettingsHistory(
            items=[SettingsVersion(version=v, changed_at=at, changed_by=names.get(by), reason=why)
                   for v, at, by, why in rows],
            next_before=rows[-1][0] if more and rows else None,
        )  # fmt: skip


def _flatten(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in doc.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = v
    return out


async def diff(ctx: Ctx, a: int, b: int) -> SettingsDiff:
    """`GET /admin/settings/diff?a&b`: every key whose value differs between two versions."""
    authorize(ctx.principal, "admin.settings.read")
    async with _system() as db:
        rows = dict((await db.execute(
            select(PlatformSettings.version, PlatformSettings.values)
            .where(PlatformSettings.version.in_([a, b])))).tuples().all())  # fmt: skip
    if a not in rows or b not in rows:
        raise NotFoundError
    left, right = _flatten(dict(rows[a])), _flatten(dict(rows[b]))
    keys = sorted(set(left) | set(right))
    return SettingsDiff(a=a, b=b, changes=[
        SettingsChange(key=k, before=left.get(k), after=right.get(k))
        for k in keys if left.get(k) != right.get(k)
    ])  # fmt: skip
