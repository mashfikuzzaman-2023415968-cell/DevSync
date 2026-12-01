"""Client analytics (spec §10.2 `GET /me/client-analytics`, §13.5 screen 28; D231): a client's
own projects only. Amounts are integer paisa; rates are 0–1."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from app.schemas.reviews import ClientRatingSummary

Paisa = Annotated[int, Field(json_schema_extra={"format": "int64"})]


class ProjectAnalytics(BaseModel):
    project_id: uuid.UUID
    title: str
    status: str
    budget_paisa: Paisa
    spent_paisa: Paisa  # what the client funded into escrow (fees included)
    milestones: int
    milestones_finished: int
    milestones_on_time: int
    revisions: int
    average_rating: Decimal | None  # the client's milestone ratings, 1–5
    completed_at: datetime | None


class ClientAnalytics(BaseModel):
    projects: list[ProjectAnalytics]
    started_projects: int
    completed_projects: int
    on_time_rate: Decimal | None
    spent_paisa: Paisa
    budget_paisa: Paisa
    revisions_per_milestone: Decimal | None
    my_rating: ClientRatingSummary


EX_CLIENT_ANALYTICS = {
    "projects": [
        {"project_id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a", "title": "Inventory dashboard",
         "status": "COMPLETED", "budget_paisa": 12000000, "spent_paisa": 12600000,
         "milestones": 6, "milestones_finished": 6, "milestones_on_time": 5, "revisions": 1,
         "average_rating": "4.50", "completed_at": "2026-12-01T06:00:00Z"},
    ],
    "started_projects": 1, "completed_projects": 1, "on_time_rate": "0.8333",
    "spent_paisa": 12600000, "budget_paisa": 12000000, "revisions_per_milestone": "0.1667",
    "my_rating": {"new_client": False, "rating_display": "4.30", "completed_projects": 1},
}  # fmt: skip
