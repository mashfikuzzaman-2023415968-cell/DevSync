"""Phase 14's vocabulary: every value has its words, and no text claims more than it may."""

from __future__ import annotations

import enum
from collections.abc import Mapping

import pytest

from app.core import fair_work_labels as labels
from app.core.dispute_labels import CATEGORY_LABELS
from app.core.fair_work_types import CHECKLIST_KEYS, SANCTION_FACTORS, sql_in
from app.core.money_types import OPEN_DISPUTES, DisputeCategory, DisputeStatus
from app.models.money import OPEN_DISPUTES_SQL

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("kind", "table"), labels.ALL, ids=lambda v: getattr(v, "__name__", ""))
def test_every_value_has_its_own_words(
    kind: type[enum.StrEnum], table: Mapping[enum.StrEnum, str]
) -> None:
    assert set(table) == set(kind)
    assert len(set(table.values())) == len(kind)
    for words in table.values():
        assert words == words.strip()
        assert "_" not in words
        assert words[0].isupper()


def test_the_categories_of_the_policy_have_words() -> None:
    assert len(DisputeCategory) == 13
    assert CATEGORY_LABELS[DisputeCategory.ABANDONMENT] == "Abandoned project"


def test_nine_checks_and_six_factors() -> None:
    assert (len(set(CHECKLIST_KEYS)), len(set(SANCTION_FACTORS))) == (9, 6)


def test_the_unique_indexes_use_the_same_open_states_as_the_code() -> None:
    listed = {s for s in DisputeStatus if f"'{s.value}'" in OPEN_DISPUTES_SQL}
    assert listed == set(OPEN_DISPUTES)
    closed = {"RESOLVED", "WITHDRAWN", "SETTLED", "CLOSED"}
    assert {s.value for s in set(DisputeStatus) - OPEN_DISPUTES} == closed


def test_sql_in_lists_the_values() -> None:
    assert sql_in(DisputeStatus.OPEN, DisputeStatus.CLOSED) == "'OPEN', 'CLOSED'"
