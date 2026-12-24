"""The review vocabulary and the review rules at their boundaries (D224–D226, D229, D241).

- every enum value has a label (`app.core.review_labels`, `app.core.review_types`);
- each kind's categories are exactly the typed request's fields (`app.schemas.reviews`), so the
  screen, the API and the database agree;
- weight explanations are neutral about integrity flags: no participant text names a rule;
- the pure rules of `app.services.reviews`: the window is open from `opens_at` up to, not
  including, `closes_at` (a second late is refused); the contest deadline is
  `review.contest_days` after the reveal (± 1 minute); expected pairs never include oneself.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core import review_labels as labels
from app.core.review_types import (
    ContestStatus,
    FlagRule,
    FlagStatus,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.models.projects import Project, ProjectStatus
from app.models.reviews import Review
from app.schemas.reviews import (
    ClientToDevScores,
    DevToClientScores,
    DevToDevScores,
    ReviewIn,
)
from app.services import reviews as rules

pytestmark = pytest.mark.unit
OPEN = datetime(2026, 12, 1, 6, tzinfo=UTC)
CLOSE = OPEN + timedelta(days=7)


@pytest.mark.parametrize(
    ("table", "enum"),
    [
        (labels.KIND_LABELS, ReviewKind),
        (labels.VISIBILITY_LABELS, ReviewVisibility),
        (labels.STATUS_LABELS, ReviewStatus),
        (labels.CONTEST_LABELS, ContestStatus),
        (labels.FLAG_RULE_LABELS, FlagRule),
        (labels.FLAG_STATUS_LABELS, FlagStatus),
        (labels.CATEGORIES, ReviewKind),
    ],
)
def test_every_value_has_a_label(table: dict[object, object], enum: type) -> None:
    assert set(table) == set(enum)
    assert all(table.values())


def test_the_exact_labels_of_d241() -> None:
    assert labels.VISIBILITY_LABELS[ReviewVisibility.HIDDEN] == "Hidden until everyone has reviewed"
    assert labels.VISIBILITY_LABELS[ReviewVisibility.VISIBLE] == "Revealed"
    assert labels.STATUS_LABELS[ReviewStatus.ACTIVE] == "Counts"
    assert labels.STATUS_LABELS[ReviewStatus.CONTESTED] == "Contested: not counted until decided"
    assert labels.STATUS_LABELS[ReviewStatus.INVALIDATED] == "Removed"
    assert labels.VERBS == {"submit": "Submit review", "submitted": "Review submitted",
                            "contest": "Contest review", "contested": "Contest sent"}  # fmt: skip


def test_categories_match_the_typed_scores() -> None:
    models = {
        ReviewKind.CLIENT_TO_DEV: ClientToDevScores,
        ReviewKind.DEV_TO_DEV: DevToDevScores,
        ReviewKind.DEV_TO_CLIENT: DevToClientScores,
    }
    for kind, model in models.items():
        assert tuple(model.model_fields) == labels.CATEGORIES[kind]
    every = {c for cats in labels.CATEGORIES.values() for c in cats}
    assert every == set(labels.CATEGORY_LABELS)


def test_participant_reasons_never_name_an_integrity_rule() -> None:
    reasons = labels.participant_reasons(["FLAGGED", "INCONSISTENT"], ReviewStatus.ACTIVE)
    assert reasons == [labels.WEIGHT_REASONS["CHECKING"], labels.WEIGHT_REASONS["INCONSISTENT"]]
    text = " ".join(reasons + list(labels.WEIGHT_REASONS.values())).lower()
    for rule in FlagRule:
        assert rule.value.lower() not in text.split()
    for word in ("collusion", "colluder", "ring", "fraud", "self-dealing", "flag"):
        assert word not in text
    assert labels.participant_reasons([], ReviewStatus.ACTIVE) == []
    assert labels.participant_reasons(["OUTLIER"], ReviewStatus.CONTESTED) == [
        labels.WEIGHT_REASONS["CONTESTED"], labels.WEIGHT_REASONS["OUTLIER"],
    ]  # fmt: skip
    assert labels.participant_reasons(["FLAGGED"], ReviewStatus.INVALIDATED) == [
        labels.WEIGHT_REASONS["INVALIDATED"]
    ]


# --------------------------------------------------------------------------- the request schema

ADAPTER: TypeAdapter[object] = TypeAdapter(ReviewIn)
DEV = str(uuid.uuid4())
GOOD = {"payment_reliability": 5, "communication": 4, "requirement_clarity": 3, "fairness": 4}


def test_a_typed_review_parses_by_kind() -> None:
    body = ADAPTER.validate_python(
        {
            "kind": "DEV_TO_CLIENT",
            "reviewee_id": DEV,
            "overall": 5,
            "would_work_again": False,
            "scores": GOOD,
        }
    )
    assert isinstance(body.scores, DevToClientScores)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "scores",
    [
        {k: v for k, v in GOOD.items() if k != "communication"},
        {**GOOD, "fairness": 6},
        {**GOOD, "fairness": 3.0},
        {**GOOD, "fairness": "4"},
        {**GOOD, "fairness": True},
        {"clarity": 5, "fairness": 4, "timely_approvals": 3},  # the form before §25.3.1
        {"communication": 5, "quality": 4, "timeliness": 3},
    ],
)
def test_bad_scores_are_refused(scores: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ADAPTER.validate_python(
            {"kind": "DEV_TO_CLIENT", "reviewee_id": DEV, "overall": 5, "scores": scores,
             "would_work_again": True}
        )  # fmt: skip


@pytest.mark.parametrize("answer", [None, "yes", 1])
def test_would_work_again_is_a_required_yes_or_no(answer: object) -> None:
    body = {"kind": "DEV_TO_CLIENT", "reviewee_id": DEV, "overall": 5, "scores": GOOD}
    for sent in (body, {**body, "would_work_again": answer}):
        with pytest.raises(ValidationError):
            ADAPTER.validate_python(sent)


# --------------------------------------------------------------------------- the rules


def _project(status: ProjectStatus = ProjectStatus.REVIEW_WINDOW, **kw: object) -> Project:
    values: dict[str, object] = {"review_window_opens_at": OPEN, "review_window_closes_at": CLOSE}
    values.update(kw)
    return Project(id=uuid.uuid4(), client_id=uuid.uuid4(), status=status, **values)


@pytest.mark.parametrize(
    ("now", "open_"),
    [
        (OPEN - timedelta(seconds=1), False),
        (OPEN, True),
        (CLOSE - timedelta(seconds=1), True),
        (CLOSE, False),
        (CLOSE + timedelta(seconds=1), False),
    ],
)
def test_the_window_boundaries(now: datetime, open_: bool) -> None:
    assert rules.window_open(_project(), now) is open_
    assert rules.can_review(_project(), now, expected=True, submitted=False) is open_


def test_no_window_without_its_state_and_dates() -> None:
    assert not rules.window_open(_project(ProjectStatus.COMPLETED), OPEN)
    assert not rules.window_open(_project(review_window_opens_at=None), OPEN)
    assert not rules.can_review(_project(), OPEN, expected=False, submitted=False)
    assert not rules.can_review(_project(), OPEN, expected=True, submitted=True)


def _review(reviewee: uuid.UUID, **kw: object) -> Review:
    values: dict[str, object] = {"visibility": ReviewVisibility.VISIBLE,
                                 "status": ReviewStatus.ACTIVE}  # fmt: skip
    values.update(kw)
    return Review(id=uuid.uuid4(), reviewee_id=reviewee, reviewer_id=uuid.uuid4(), **values)


@pytest.mark.parametrize(
    ("delta", "allowed"),
    [(timedelta(days=14) - timedelta(minutes=1), True), (timedelta(days=14), False),
     (timedelta(days=14) + timedelta(minutes=1), False)],
)  # fmt: skip
def test_the_contest_deadline(delta: timedelta, allowed: bool) -> None:
    me = uuid.uuid4()
    project = _project(ProjectStatus.COMPLETED, reviews_revealed_at=CLOSE)
    assert rules.contest_deadline(project, 14) == CLOSE + timedelta(days=14)
    assert rules.can_contest(project, _review(me), viewer_id=me, now=CLOSE + delta,
                             contest_days=14, contested=False) is allowed  # fmt: skip


def test_only_the_reviewee_contests_a_revealed_counting_review_once() -> None:
    me, now = uuid.uuid4(), CLOSE + timedelta(days=1)
    project = _project(ProjectStatus.COMPLETED, reviews_revealed_at=CLOSE)

    def check(review: Review, *, viewer: uuid.UUID = me, contested: bool = False) -> bool:
        return rules.can_contest(project, review, viewer_id=viewer, now=now, contest_days=14,
                                 contested=contested)  # fmt: skip

    assert check(_review(me))
    assert not check(_review(me), viewer=uuid.uuid4())
    assert not check(_review(me), contested=True)
    assert not check(_review(me, visibility=ReviewVisibility.HIDDEN))
    assert not check(_review(me, status=ReviewStatus.CONTESTED))
    assert not check(_review(me, status=ReviewStatus.INVALIDATED))
    assert rules.contest_deadline(_project(), 14) is None
    assert not rules.can_contest(_project(), _review(me), viewer_id=me, now=now,
                                 contest_days=14, contested=False)  # fmt: skip


@pytest.mark.parametrize("members", [0, 1, 2, 3, 5])
def test_expected_pairs(members: int) -> None:
    client = uuid.uuid4()
    devs = [uuid.uuid4() for _ in range(members)]
    pairs = rules.expected_pairs(client, devs + devs[:1])  # a repeated id counts once
    assert len(pairs) == 2 * members + members * (members - 1)
    assert all(a != b for a, b, _k in pairs)
    assert len({(a, b) for a, b, _k in pairs}) == len(pairs)
    kinds = {k for _a, _b, k in pairs}
    assert kinds == (
        set(ReviewKind)
        if members >= 2
        else {ReviewKind.CLIENT_TO_DEV, ReviewKind.DEV_TO_CLIENT}
        if members
        else set()
    )
    assert pairs == sorted(pairs, key=lambda p: (str(p[0]), str(p[1])))


def test_completion_is_the_only_transition() -> None:
    assert set(rules.TRANSITIONS) == {(ProjectStatus.REVIEW_WINDOW, ProjectStatus.COMPLETED)}
