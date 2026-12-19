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
