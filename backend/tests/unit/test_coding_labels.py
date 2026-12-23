"""One vocabulary (D328): every status and verdict has a label. `features/challenges/labels.test.ts`
compares the words with the frontend's, where both files are at hand.

Modules driven: `app/core/coding_labels.py`.
"""

from __future__ import annotations

import pytest

from app.core.coding_labels import STATUS_LABELS, VERDICT_LABELS
from app.core.coding_types import CodingStatus, Verdict

pytestmark = pytest.mark.unit


def test_every_status_and_verdict_has_a_label() -> None:
    assert set(STATUS_LABELS) == set(CodingStatus)
    assert set(VERDICT_LABELS) == set(Verdict)
    assert STATUS_LABELS[CodingStatus.FAILED].format(n=2, m=3) == "2 of 3 tests passed"
