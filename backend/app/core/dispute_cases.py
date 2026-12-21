"""The rules of a dispute opened from Phase 14 (§25.2, §25.6.1, §25.6.3, D379, D380, D384): who
opens which category against whom, which stages it has, what may be decided, and what waits for the
appeal. Pure tables and functions; the services lock rows and call these. Cases opened before
Phase 14 (`process_version = 1`) keep the tables in `services/disputes.py`."""

from __future__ import annotations

import enum
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.core.money_types import HOLDING_DISPUTES
from app.core.money_types import DisputeCategory as C
from app.core.money_types import DisputeOutcome as O
from app.core.money_types import DisputeStatus as S
from app.core.workdays import add_working_days


class Role(enum.StrEnum):
    """A person's place in the project when the case opens."""

    CLIENT = "CLIENT"
    LEAD = "LEAD"
    MEMBER = "MEMBER"
    PAST_MEMBER = "PAST_MEMBER"


R = Role
TEAM = frozenset({R.LEAD, R.MEMBER})
ANYONE = frozenset({R.CLIENT, R.LEAD, R.MEMBER})
RUNNING = frozenset({"IN_PROGRESS", "ON_HOLD"})
CAN_HOLD = HOLDING_DISPUTES
ENDED = frozenset({"REVIEW_WINDOW", "COMPLETED", "CANCELLED"})


@dataclass(frozen=True)
class CategoryRule:
    """`respondents`: opener's role → whom they may open it against. `after_end`: also open until
    `dispute.ip_window_days` after the project ended."""

    respondents: dict[Role, frozenset[Role]]
    direct_stage: bool
    projects: frozenset[str] = frozenset({"IN_PROGRESS"})
    after_end: bool = False
    needs_milestone: bool = False


_ANY_TO_ANY = dict.fromkeys(ANYONE, ANYONE)

RULES: dict[C, CategoryRule] = {
    C.MILESTONE_QUALITY: CategoryRule(
        {R.CLIENT: frozenset({R.LEAD})}, direct_stage=True, needs_milestone=True
    ),
    C.PAYMENT: CategoryRule(
        {R.LEAD: frozenset({R.CLIENT})}, direct_stage=True, needs_milestone=True
    ),
    C.PAYMENT_SPLIT: CategoryRule(
        {R.MEMBER: frozenset({R.LEAD})}, direct_stage=True, needs_milestone=True
    ),
    # The reviewee opens it against the reviewer, whatever their roles, after the reviews appear.
    C.UNFAIR_REVIEW: CategoryRule(_ANY_TO_ANY, direct_stage=False, projects=ENDED),
    C.MEMBER_LEFT: CategoryRule(
        {role: frozenset({R.PAST_MEMBER}) for role in (R.CLIENT, R.LEAD)}, direct_stage=False
    ),
    C.SCOPE: CategoryRule(
        {R.LEAD: frozenset({R.CLIENT}), R.CLIENT: frozenset({R.LEAD})},
        direct_stage=True,
        projects=RUNNING,
    ),
    C.DEADLINE: CategoryRule({R.CLIENT: frozenset({R.LEAD})}, direct_stage=True),
    C.COMMUNICATION: CategoryRule(_ANY_TO_ANY, direct_stage=True, projects=RUNNING),
    C.ABANDONMENT: CategoryRule(
        {R.LEAD: frozenset({R.CLIENT, R.MEMBER}), R.CLIENT: TEAM},
        direct_stage=False,
        projects=RUNNING,
    ),
    C.INTELLECTUAL_PROPERTY: CategoryRule(
        _ANY_TO_ANY, direct_stage=False, projects=RUNNING, after_end=True
    ),
    C.CONFIDENTIALITY: CategoryRule(
        _ANY_TO_ANY, direct_stage=False, projects=RUNNING, after_end=True
    ),
    C.MISCONDUCT: CategoryRule(_ANY_TO_ANY, direct_stage=False, projects=RUNNING, after_end=True),
    C.OTHER: CategoryRule(
        {R.CLIENT: frozenset({R.LEAD}), **{role: frozenset({R.CLIENT}) for role in TEAM}},
        direct_stage=True,
    ),
}


def may_open(category: C, opener: Role, respondent: Role) -> bool:
    return respondent in RULES[category].respondents.get(opener, frozenset())


def project_allows(
    category: C, project_status: str, ended_at: datetime | None, now: datetime, window_days: int
) -> bool:
    """Whether the project's state still takes this category."""
    rule = RULES[category]
    if project_status in rule.projects:
        return True
    if not rule.after_end or project_status not in ENDED:
        return False
    return ended_at is None or now <= ended_at + timedelta(days=window_days)


# ------------------------------------------------------------------------------------- stages

MOVES: dict[S, frozenset[S]] = {
    S.OPEN: frozenset({S.NEGOTIATION, S.EVIDENCE}),
    S.NEGOTIATION: frozenset({S.SETTLED, S.EVIDENCE, S.WITHDRAWN}),
    S.EVIDENCE: frozenset({S.UNDER_REVIEW, S.WITHDRAWN}),
    S.UNDER_REVIEW: frozenset({S.APPEAL_WINDOW, S.RESOLVED}),
    S.APPEAL_WINDOW: frozenset({S.RESOLVED, S.APPEALED}),
    S.APPEALED: frozenset({S.RESOLVED, S.UNDER_REVIEW, S.APPEAL_WINDOW}),
    S.SETTLED: frozenset({S.CLOSED}),
    S.RESOLVED: frozenset({S.CLOSED}),
    S.WITHDRAWN: frozenset({S.CLOSED}),
    S.CLOSED: frozenset(),
}

ACTIONS: dict[S, list[str]] = {
    S.OPEN: [],
    S.NEGOTIATION: ["add_statement", "offer", "escalate", "withdraw"],
    S.EVIDENCE: ["add_statement", "withdraw"],
    S.UNDER_REVIEW: ["answer_question", "decide"],
    S.APPEAL_WINDOW: ["accept_decision", "appeal"],
    S.APPEALED: ["decide_appeal"],
    S.SETTLED: ["close"],
    S.RESOLVED: ["close"],
    S.WITHDRAWN: ["close"],
    S.CLOSED: [],
}


def first_stage(category: C, *, serious: bool) -> S:
    """Direct resolution unless the category skips it or the opener reports threats, harassment,
    fraud or a security risk: nobody is asked to negotiate with someone who threatens them."""
    return S.NEGOTIATION if RULES[category].direct_stage and not serious else S.EVIDENCE


def stage_deadline(
    stage: S,
    now: datetime,
    *,
    negotiation_days: int,
    evidence_days: int,
    appeal_days: int,
    holidays: AbstractSet[date] = frozenset(),
) -> datetime | None:
    """When a stage that starts now ends; None for one that ends with a person's action."""
    if stage is S.NEGOTIATION:
        return add_working_days(now, negotiation_days, holidays)
    if stage is S.EVIDENCE:
        return add_working_days(now, evidence_days, holidays)
    if stage is S.APPEAL_WINDOW:
        return now + timedelta(days=appeal_days)
    return None


def after_decision(*, returned: bool) -> S:
    """A first decision can be appealed; the one made after an appeal sent the case back is
    final."""
    return S.RESOLVED if returned else S.APPEAL_WINDOW


def overdue(
    status: S, deadline: datetime | None, in_review_since: datetime | None, now: datetime,
    review_days: int,
) -> bool:  # fmt: skip
    """D411."""
    if status in (S.NEGOTIATION, S.EVIDENCE, S.APPEAL_WINDOW):
        return deadline is not None and deadline < now
    if status is S.UNDER_REVIEW:
        return in_review_since is not None and now - in_review_since > timedelta(days=review_days)
    return False


# ------------------------------------------------------------------------------------- wishes


class Wish(enum.StrEnum):
    """What an opener can ask for besides an outcome: what an admin can do that isn't one of the
    case's own outcomes, or anything else in words. A person asks for "a measure", never for a named
    sanction: which one fits is the admin's finding (D426)."""

    DIRECTIONS = "DIRECTIONS"
    MEASURE = "MEASURE"
    OTHER = "OTHER"


_CONDUCT = (Wish.DIRECTIONS.value, Wish.MEASURE.value)
_WISHES: dict[C, tuple[str, ...]] = {
    C.MILESTONE_QUALITY: (O.REQUEST_REVISION, O.PARTIAL, O.REFUND, O.TERMINATION),
    C.PAYMENT: (O.RELEASE_FULL, O.PARTIAL, O.FUND_BY, O.TERMINATION),
    C.PAYMENT_SPLIT: (O.NEW_SPLIT,),
    C.UNFAIR_REVIEW: (O.REMOVE_REVIEW,),
    C.MEMBER_LEFT: (O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.NEW_SPLIT),
    C.SCOPE: (O.REVISED_SCOPE, O.EXTENSION),
    C.DEADLINE: (O.EXTENSION, O.HANDOVER, O.TERMINATION),
    C.COMMUNICATION: _CONDUCT,
    C.ABANDONMENT: (O.HANDOVER, O.TERMINATION),
    C.INTELLECTUAL_PROPERTY: _CONDUCT,
    C.CONFIDENTIALITY: _CONDUCT,
    C.MISCONDUCT: _CONDUCT,
    C.OTHER: (O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.REQUEST_REVISION),
}


def wishes(category: C) -> tuple[str, ...]:
    """What the opening form offers. It binds nobody: the decision follows the findings."""
    return (*(str(w) for w in _WISHES[category]), Wish.OTHER.value)


# ----------------------------------------------------------------------------------- outcomes

MONEY = frozenset({O.RELEASE_FULL, O.PARTIAL, O.REFUND, O.TERMINATION})
# These wait for the appeal (D384): the money outcomes and the review removal the spec names, and
# those after which an appeal could no longer change anything: a paid split, a rejected claim
# (it restarts the automatic approval) and a kept review (its contest is decided once).
HELD = MONEY | {O.NEW_SPLIT, O.REMOVE_REVIEW, O.KEEP_REVIEW, O.CLAIM_REJECTED}


@dataclass(frozen=True)
class CaseState:
    """What the outcomes depend on, read under the decision's locks."""

    category: C
    cancellation: bool = False  # opened by cancelling the project: only the money is left to decide
    frozen: bool = False  # the milestone's escrow is held by this case
    milestone_disputed: bool = False
    submission_disputed: bool = False
    changes_requested: bool = False  # the case is about a change request (D419)
    milestone_open: bool = False  # planned, funded or active: its dates can still move
    awaiting_funding: bool = False
    split_open: bool = False
    project_running: bool = False
    against_member: bool = False  # the respondent is a team member who isn't the client


def outcomes(state: CaseState) -> list[O]:
    """Every outcome that fits the case as it stands; "No action" and "Claim rejected" mean the
    same to the people, so a case that holds money offers the second (it lets the money go on)."""
    category = state.category
    if category is C.UNFAIR_REVIEW:
        return [O.REMOVE_REVIEW, O.KEEP_REVIEW]
    if category is C.PAYMENT_SPLIT:
        return [O.NEW_SPLIT]
    if state.cancellation:
        return [O.RELEASE_FULL, O.PARTIAL, O.REFUND]
    found: list[O] = []
    if state.frozen and state.milestone_disputed:
        found += [O.RELEASE_FULL, O.PARTIAL]
        if category is not C.PAYMENT:
            found.append(O.REFUND)
        if state.changes_requested:
            found.append(O.UPHOLD_CHANGES)
        elif state.submission_disputed:
            found.append(O.REQUEST_REVISION)
    if category is C.MEMBER_LEFT and not state.frozen and state.split_open:
        found.append(O.NEW_SPLIT)
    if category is C.PAYMENT and state.awaiting_funding:
        found.append(O.FUND_BY)
    if state.project_running:
        found += _project_outcomes(state)
    if not (state.frozen and state.milestone_disputed):
        found.append(O.NO_ACTION)
    elif not state.changes_requested:
        found.append(O.CLAIM_REJECTED)
    return found


def _project_outcomes(state: CaseState) -> list[O]:
    by_category: dict[C, list[O]] = {
        C.MILESTONE_QUALITY: [O.TERMINATION],
        C.PAYMENT: [O.TERMINATION] if state.awaiting_funding else [],
        C.SCOPE: [O.REVISED_SCOPE, O.EXTENSION],
        C.DEADLINE: [O.EXTENSION, O.TERMINATION, *([O.HANDOVER] if state.against_member else [])],
        C.ABANDONMENT: [O.TERMINATION, *([O.HANDOVER] if state.against_member else [])],
    }
    found = by_category.get(state.category, [])
    return [o for o in found if o is not O.EXTENSION or state.milestone_open]


def is_held(outcome: O) -> bool:
    return outcome in HELD
