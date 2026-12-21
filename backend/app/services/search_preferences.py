"""A developer's saved client filters (§25.3.7, D378), kept on their profile row. They only fill
the filter form: a search uses the parameters it is sent, so a shared link shows the same list."""

from __future__ import annotations

from app.core.authz import authorize
from app.repositories import profiles as repo
from app.schemas.client_trust import SearchPreferences
from app.services.context import Ctx


async def read(ctx: Ctx) -> SearchPreferences:
    authorize(ctx.principal, "search_preferences")
    row = await repo.get_developer_profile(ctx.db, ctx.uid)
    if row is None or row.search_preferences is None:
        return SearchPreferences()
    return SearchPreferences.model_validate(row.search_preferences)


async def save(ctx: Ctx, body: SearchPreferences) -> SearchPreferences:
    """Replaces the saved set. The profile's `version` stays: this isn't a profile edit, and an
    open profile form must still save."""
    authorize(ctx.principal, "search_preferences")
    row, _created = await repo.get_or_create_developer_profile(ctx.db, ctx.uid)
    row.search_preferences = body.model_dump(mode="json")
    await ctx.db.commit()
    return body
