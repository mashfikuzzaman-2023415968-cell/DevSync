"""Fairness analytics for admins (§13.5 screen 52, §19 E3; D280). Aggregates only."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.admin_dashboard import FairnessSnapshot
from app.schemas.common import StrictRequest


class Bucket(BaseModel):
    label: str
    count: int = Field(ge=0)


class FairnessAnalytics(BaseModel):
    date_from: date
    date_to: date
    snapshot: FairnessSnapshot
    baseline_newcomer_share: float | None = Field(
        None, description="Newcomers' share of the candidates: what picking at random gives"
    )
    selections: list[Bucket] = Field(description="Developers by places won: 0, 1, 2, 3 or more")
    cost_of_fairness: list[Bucket] = Field(description="Runs by cost of fairness (§9.5)")


class SimulateIn(StrictRequest):
    jobs: int = Field(300, ge=50, le=500)
    seed: int = Field(2026, ge=0, le=2_147_483_647)


class SimulationOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID | None
    params: dict[str, Any]
    result: dict[str, Any] | None
    created_at: datetime


class SimulationList(BaseModel):
    items: list[SimulationOut]
