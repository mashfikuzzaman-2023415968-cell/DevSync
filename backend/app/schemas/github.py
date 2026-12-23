"""GitHub evidence of a project (spec §10.2, §13.5 #38; D316, D318): the linked repository, how the
last sync went, and what each member did there. Counts and logins only."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequest
from app.schemas.tasks import PersonRef

SyncStatusName = Literal[
    "NEVER", "RUNNING", "OK", "PARTIAL", "RATE_LIMITED", "UNAVAILABLE", "NOT_FOUND", "FAILED"
]


class RepoIn(StrictRequest):
    """null removes the link."""

    repo_url: str | None = Field(
        max_length=300, examples=["https://github.com/devsync-demo/inventory-dashboard"]
    )


class SyncOut(BaseModel):
    status: SyncStatusName
    last_synced_at: datetime | None = Field(description="The last sync that brought data")
    next_try_at: datetime | None = Field(description="Nothing is asked of GitHub before this")
    manual_allowed_at: datetime | None = Field(description="When Sync can be pressed again")


class GithubStatsOut(BaseModel):
    """Since the project started."""

    merged_prs: int
    opened_prs: int
    reviews_given: int = Field(description="Other people's pull requests reviewed, each once")
    active_days: int
    commits: int


class GithubMember(BaseModel):
    member: PersonRef
    github_username: str | None
    username_shared: bool = Field(
        description="Two members gave the same username, so it counts for neither"
    )
    stats: GithubStatsOut | None = Field(description="Null until a sync finds this member's login")


class UnlinkedLogin(BaseModel):
    """Somebody who worked in the repository and isn't a team member's username."""

    login: str | None = Field(description="Null: commits by people without a GitHub account")
    commits: int
    pull_requests: int
    reviews: int


class GithubOut(BaseModel):
    repo_url: str | None
    can_link: bool
    can_sync: bool
    sync: SyncOut
    members: list[GithubMember]
    unlinked: list[UnlinkedLogin]


class SyncQueued(BaseModel):
    job_id: uuid.UUID
