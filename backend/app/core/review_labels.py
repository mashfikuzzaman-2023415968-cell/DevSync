"""One vocabulary for reviews, from the database to the screen (spec §13.10; the D199 rule,
D241). `frontend/src/features/reviews/labels.ts` mirrors these tables; both are tested against
every enum value.

Also the categories each review kind scores (D224), so the schemas, the service and the labels
read one list, and the plain-words explanations of a review's weight (D229): a reduction for an
open integrity flag is described neutrally to participants ("while it is being checked") and never
names a rule.
"""

from __future__ import annotations

from app.core.review_types import (
    CLIENT_CATEGORIES,
    ContestStatus,
    FlagRule,
    FlagStatus,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.models.projects import ProjectStatus

# The categories of each kind, in the order screen 40 shows them (D224).
CATEGORIES: dict[ReviewKind, tuple[str, ...]] = {
    ReviewKind.CLIENT_TO_DEV: ("communication", "quality", "timeliness"),
    ReviewKind.DEV_TO_DEV: ("collaboration", "reliability", "help"),
    ReviewKind.DEV_TO_CLIENT: CLIENT_CATEGORIES,
}

CATEGORY_LABELS: dict[str, str] = {
    "communication": "Communication",
    "quality": "Quality of work",
    "timeliness": "Timeliness",
    "collaboration": "Collaboration",
    "reliability": "Reliability",
    "help": "Helping teammates",
    "payment_reliability": "Payment reliability",
    "requirement_clarity": "Clear requirements",
    "fairness": "Fairness",
}

KIND_LABELS: dict[ReviewKind, str] = {
    ReviewKind.CLIENT_TO_DEV: "Client about a developer",
    ReviewKind.DEV_TO_DEV: "Teammate about a teammate",
    ReviewKind.DEV_TO_CLIENT: "Developer about the client",
}

VISIBILITY_LABELS: dict[ReviewVisibility, str] = {
    ReviewVisibility.HIDDEN: "Hidden until everyone has reviewed",
    ReviewVisibility.VISIBLE: "Revealed",
}

STATUS_LABELS: dict[ReviewStatus, str] = {
    ReviewStatus.ACTIVE: "Counts",
    ReviewStatus.CONTESTED: "Contested: not counted until decided",
    ReviewStatus.INVALIDATED: "Removed",
}

CONTEST_LABELS: dict[ContestStatus, str] = {
    ContestStatus.OPEN: "Waiting for an admin",
    ContestStatus.UPHELD: "Upheld: the review was removed",
    ContestStatus.REJECTED: "Not upheld: the review counts",
}

# Admin-facing (Phase 12's queue); never shown to participants (D229).
FLAG_RULE_LABELS: dict[FlagRule, str] = {
    FlagRule.R1: "The same client and developer keep working together with top ratings",
    FlagRule.R2: "A team rated each other perfectly although the work was late or reduced",
    FlagRule.R3: "A circle of accounts rating each other highly",
    FlagRule.R4: "A new account giving or receiving many reviews",
    FlagRule.CONSISTENCY: "A rating far from the measured evidence",
    FlagRule.OUTLIER: "A teammate's rating far from the rest of the team's",
    FlagRule.B1: "Several accounts from one device or network bidding together",
    FlagRule.B2: "Bids withdrawn and placed again many times",
    FlagRule.B3: "Accounts that bid only on one client's projects",
    FlagRule.SELF_DEALING: "The client and a developer may be the same person",
    FlagRule.CODE_SIMILARITY: "Two developers' scored coding solutions are nearly the same",
}

FLAG_STATUS_LABELS: dict[FlagStatus, str] = {
    FlagStatus.OPEN: "Open",
    FlagStatus.CONFIRMED: "Confirmed",
    FlagStatus.DISMISSED: "Dismissed",
}

# The project's review stages as the Reviews tab names them.
COMPLETION_LABELS: dict[ProjectStatus, str] = {
    ProjectStatus.REVIEW_WINDOW: "Reviews open",
    ProjectStatus.COMPLETED: "Completed",
}

# Why a review counts as it does (D229). Keys are the `flags` a review stores.
WEIGHT_REASONS: dict[str, str] = {
    "INCONSISTENT": "Counted at half weight: it didn't match the measured timeliness and quality.",
    "OUTLIER": "Counted at half weight: it was far from the rest of the team's ratings "
    "and had no comment.",
    "CHECKING": "Counted at reduced weight while it is being checked.",
    "CONTESTED": "Not counted while the contest is decided.",
    "INVALIDATED": "Removed: it doesn't count.",
}

# Flags that must never reach a participant by name (D229): they become "CHECKING".
INTEGRITY_FLAGS = frozenset({"FLAGGED", "COLLUDER"})

VERBS = {
    "submit": "Submit review",
    "submitted": "Review submitted",
    "contest": "Contest review",
    "contested": "Contest sent",
}


def participant_reasons(flags: list[str], status: ReviewStatus) -> list[str]:
    """The weight explanations a participant may read, in a fixed order, neutral about
    integrity flags (D229)."""
    out: list[str] = []
    if status is ReviewStatus.INVALIDATED:
        return [WEIGHT_REASONS["INVALIDATED"]]
    if status is ReviewStatus.CONTESTED:
        out.append(WEIGHT_REASONS["CONTESTED"])
    if any(f in INTEGRITY_FLAGS for f in flags):
        out.append(WEIGHT_REASONS["CHECKING"])
    for key in ("INCONSISTENT", "OUTLIER"):
        if key in flags:
            out.append(WEIGHT_REASONS[key])
    return out


# What confirming a CODE_SIMILARITY flag does, in place of the before/after table (D331).
CODING_FLAG_EFFECT = "No effect on reputation. Confirming voids the coding session."
