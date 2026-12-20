"""The admin dashboard (§13.5 screen 43; D280): counts, the worker distribution and a fairness
snapshot from real teams, and the newest open alerts. Aggregates only."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class DashboardCounts(BaseModel):
    clients: int = Field(ge=0)
    developers: int = Field(ge=0)
    admins: int = Field(ge=0)
    suspended: int = Field(ge=0)
    projects_open_for_bids: int = Field(ge=0, description="BIDDING, FORMING, TEAM_PENDING")
    projects_active: int = Field(ge=0, description="IN_PROGRESS, ON_HOLD, REVIEW_WINDOW")
    projects_completed: int = Field(ge=0)
    open_disputes: int = Field(ge=0)
    open_flags: int = Field(ge=0)
    open_alerts: int = Field(ge=0)


class WorkerDistribution(BaseModel):
    """Active developers by the newcomer rule (`newcomer.threshold` completed projects)."""

    newcomers: int = Field(ge=0)
    experienced: int = Field(ge=0)
    threshold: int = Field(ge=1)


class FairnessSnapshot(BaseModel):
    """Teams formed in the last `days` days: who got the places (spec §19 E3's measures)."""

    days: int = Field(ge=1)
    teams: int = Field(ge=0)
    places: int = Field(ge=0)
    newcomer_places: int = Field(ge=0)
    newcomer_share: float | None = Field(None, ge=0, le=1, description="None without places")
    candidates: int = Field(ge=0)
    gini: float | None = Field(
        None, ge=0, le=1, description="Of selection counts over every candidate; None without"
    )


class DashboardAlert(BaseModel):
    id: uuid.UUID
    type: str
    severity: str
    message: str
    created_at: datetime


class Dashboard(BaseModel):
    counts: DashboardCounts
    workers: WorkerDistribution
    fairness: FairnessSnapshot
    alerts: list[DashboardAlert]
    as_of: datetime
