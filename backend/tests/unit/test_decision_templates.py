"""`core/decision_templates.py` (policy 10.2, 14.4; D383): one template per row of the decision
matrix, the two worked examples word for word, and nothing that decides a case by itself."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest

from app.core.decision_templates import BY_KEY, TEMPLATES, DecisionTemplate

pytestmark = pytest.mark.unit
POLICY = Path(__file__).resolve().parents[2] / "alembic/seed/policies/rights-policy-v1.json"
SECTIONS: dict[str, Any] = {
    s["id"]: s for s in json.loads(POLICY.read_text(encoding="utf-8"))["sections"]
}


def test_every_row_of_the_decision_matrix_has_exactly_one_template() -> None:
    table = next(b for b in SECTIONS["10.2"]["blocks"] if b["type"] == "table")
    situations = [t.situation for t in TEMPLATES]
    assert [row[0] for row in table["rows"]] == situations[2:]
    assert len(BY_KEY) == len(TEMPLATES) == len(set(situations))


@pytest.mark.parametrize("key", ["payment_client_responsible", "scope_additional_work"])
def test_the_policys_examples_are_word_for_word(key: str) -> None:
    items = [i for b in SECTIONS["14.4"]["blocks"] for i in b.get("items", [])]
    t = BY_KEY[key]
    assert f"Finding: {t.finding}" in items
    assert f"Decision: {t.decision}" in items
    assert f"Reason: {t.reason}" in items


def test_a_template_holds_text_only() -> None:
    assert [f.name for f in fields(DecisionTemplate)] == [
        "key", "situation", "finding", "decision", "reason",
    ]  # fmt: skip


def test_the_texts_fit_a_decision_record() -> None:
    for t in TEMPLATES:
        for text in (t.finding, t.decision, t.reason):
            assert text.endswith(".")
            assert len(text) <= 2000
