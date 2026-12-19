"""A project's GitHub repository (spec §10.2, §13.5 #38; D316, D319)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import acting
from app.schemas.common import error_responses
from app.schemas.github import GithubOut, RepoIn, SyncQueued
from app.services import github_sync as svc
from app.services.context import Ctx

router = APIRouter(tags=["github"])
Reader = Annotated[Ctx, Depends(acting("workspace.read"))]
Writer = Annotated[Ctx, Depends(acting("workspace.write"))]
Syncer = Annotated[Ctx, Depends(acting("github.sync"))]

EX_GITHUB = {
    "repo_url": "https://github.com/devsync-demo/inventory-dashboard",
    "can_link": True,
    "can_sync": True,
    "sync": {"status": "OK", "last_synced_at": "2026-12-20T06:00:00Z", "next_try_at": None,
             "manual_allowed_at": "2026-12-20T06:10:00Z"},
    "members": [{
        "member": {"id": "5c1d7e2f-3a4b-4c5d-8e6f-7a8b9c0d1e2f", "name": "Nadia Rahman"},
        "github_username": "nadia-dev", "username_shared": False,
        "stats": {"merged_prs": 4, "opened_prs": 5, "reviews_given": 3, "active_days": 9,
                  "commits": 31},
    }],
    "unlinked": [{"login": "dependabot[bot]", "commits": 2, "pull_requests": 2, "reviews": 0}],
}  # fmt: skip
EX_QUEUED = {"job_id": "0b7c1a52-8d1e-4f55-9a3e-2f1c6f2d9b10"}


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(401, 403, 404, 422, *errors),
    }


@router.get("/projects/{project_id:uuid}/github", summary="The project's GitHub repository",
            response_model=GithubOut, responses=_ok(EX_GITHUB, 429))  # fmt: skip
async def read_github(project_id: uuid.UUID, ctx: Reader) -> GithubOut:
    """The linked repository, how the last sync went, and what each member did there since the
    project started. Work counts for a member only through the GitHub username in their profile."""
    return await svc.view(ctx, project_id)


@router.put("/projects/{project_id:uuid}/github", summary="Link or unlink a repository",
            response_model=GithubOut, responses=_ok(EX_GITHUB, 409, 429))  # fmt: skip
async def link_github(project_id: uuid.UUID, body: RepoIn, ctx: Writer) -> GithubOut:
    """The client and the team lead, while the project is in progress. Changing or removing the
    repository deletes what was synced from the old one."""
    return await svc.link(ctx, project_id, body)


@router.post("/projects/{project_id:uuid}/github/sync", summary="Sync now", status_code=202,
             response_model=SyncQueued, responses=_ok(EX_QUEUED, 409, 429, code=202))  # fmt: skip
async def sync_github(project_id: uuid.UUID, ctx: Syncer) -> SyncQueued:
    """Once every 10 minutes per project, for participants and admins. It also runs by itself
    every 6 hours."""
    return await svc.request_sync(ctx, project_id)
