"""Review, contest and integrity-flag states (spec §7.7, §8; D223–D253). In `core` so the
schemas, the labels and the models share one definition (like `money_types`)."""

from __future__ import annotations

import enum


class ReviewKind(enum.StrEnum):
    CLIENT_TO_DEV = "CLIENT_TO_DEV"
    DEV_TO_DEV = "DEV_TO_DEV"
    DEV_TO_CLIENT = "DEV_TO_CLIENT"


class ReviewVisibility(enum.StrEnum):
    HIDDEN = "HIDDEN"
    VISIBLE = "VISIBLE"


class ReviewStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    CONTESTED = "CONTESTED"
    INVALIDATED = "INVALIDATED"


class ContestStatus(enum.StrEnum):
    OPEN = "OPEN"
    UPHELD = "UPHELD"  # the review is removed (INVALIDATED)
    REJECTED = "REJECTED"  # the review counts again (ACTIVE)


class FlagRule(enum.StrEnum):
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"
    CONSISTENCY = "CONSISTENCY"
    OUTLIER = "OUTLIER"
    B1 = "B1"
    B2 = "B2"
    B3 = "B3"
    SELF_DEALING = "SELF_DEALING"
    # Two developers' scored coding sessions match (D331). Never affects reputation.
    CODE_SIMILARITY = "CODE_SIMILARITY"


class FlagStatus(enum.StrEnum):
    OPEN = "OPEN"
    CONFIRMED = "CONFIRMED"
    DISMISSED = "DISMISSED"


# DEV_TO_CLIENT categories: version 1 (Phase 11) and version 2 (§25.3.1, D374).
CLIENT_CATEGORIES = ("payment_reliability", "communication", "requirement_clarity", "fairness")
_FROM_V1 = {
    "clarity": "requirement_clarity",
    "fairness": "fairness",
    "timely_approvals": "payment_reliability",
}


def client_scores(scores_version: int, scores: dict[str, int]) -> dict[str, int]:
    """A client review's scores in the version 2 categories. Version 1 rows never change; they
    have no `communication`, and none is invented."""
    if scores_version == 1:
        return {_FROM_V1[key]: value for key, value in scores.items()}
    if scores_version == 2:  # noqa: PLR2004 - the two versions that exist
        return {key: scores[key] for key in CLIENT_CATEGORIES}
    raise ValueError(f"unknown scores version {scores_version}")
