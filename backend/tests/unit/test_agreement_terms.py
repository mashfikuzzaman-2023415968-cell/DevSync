"""The agreement's fixed texts and shapes (§25.5.1, D423).

Covered: every version of the standard terms is pinned by its hash, so a text people accepted never
changes in place; the current version exists and has each topic once; no text claims compliance with
a law; migration 0021's generated agreements have the shape the API reads; what changed between two
versions in words; a kept deliverable keeps its id and a new one never reuses an old id.

Modules driven: `app/core/agreement_text.py`, `app/schemas/agreements.py`,
`app/services/agreements.py` (`changes`, `next_items`), `alembic/versions/0021_fair_work.py`.
"""

from __future__ import annotations

import copy
import importlib.util
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.core.agreement_text import CURRENT, STANDARD_TERMS
from app.core.canonical import sha256_hex
from app.schemas.agreements import EX_AGREEMENT, AgreementOut, AgreementTerms
from app.services.agreements import changes, next_items

pytestmark = pytest.mark.unit

# Changing a text is a new version with its own line here; an existing line never changes.
PINNED = {1: "e9e2aa18e3e1db9f437b2959305ef00e720e1fec4bbb0a113d9273b58a8a35b5"}


def test_the_standard_terms_are_pinned_per_version() -> None:
    assert {v: sha256_hex([list(t) for t in terms]) for v, terms in STANDARD_TERMS.items()} == (
        PINNED
    )
    assert max(STANDARD_TERMS) == CURRENT
    keys = [t.key for t in STANDARD_TERMS[CURRENT]]
    assert len(set(keys)) == len(keys)


def test_no_standard_term_claims_compliance_with_a_law() -> None:
    text = " ".join(t.text for terms in STANDARD_TERMS.values() for t in terms)
    assert not re.search(r"compl(y|ies|iant|iance) with|legally binding|under the .* Act", text)


def _migration() -> Any:
    path = Path(__file__).resolve().parents[2] / "alembic/versions/0021_fair_work.py"
    spec = importlib.util.spec_from_file_location("m0021", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migrations_agreements_have_the_shape_the_api_reads() -> None:
    mid = uuid.uuid4()
    project = {
        "title": "Ordering", "description": "", "requirements": "Short", "client_provides": "",
        "budget_paisa": 12_000_000, "platform_fee_bp": 500, "start_date": date(2026, 12, 1),
        "deadline_days": 30, "review_days": 5, "funding_days": 3, "response_hours": 48,
        "notice_days": 2, "ip_ownership": "CLIENT_ON_FULL_PAYMENT", "source_code_included": True,
        "portfolio_use": "ALLOWED", "confidentiality": "STANDARD", "return_or_delete_on_end": True,
        "confidentiality_notes": "", "extra_terms": "", "cpm": {"nodes": {str(mid): {"ef": 7}}},
    }  # fmt: skip
    milestone = {
        "id": mid, "name": "Checkout", "description": "", "share_bp": 2500, "duration_days": 7,
        "deliverables": [], "acceptance_criteria": [{"id": "c1", "text": "It works."}],
        "revisions_included": 2,
    }  # fmt: skip
    terms = AgreementTerms.model_validate(_migration()._terms(project, [milestone], 7))
    assert terms.milestones[0].gross_paisa == 3_000_000
    assert terms.milestones[0].finish_day == 7
    assert terms.standard_terms == 1
    # Without a plan (a draft that never had one) the finish day is simply unknown.
    project["cpm"] = None
    assert _migration()._terms(project, [milestone], 7)["milestones"][0]["finish_day"] is None


def test_what_changed_is_said_in_words() -> None:
    old = AgreementOut.model_validate(EX_AGREEMENT).terms.model_dump(mode="json")
    new = copy.deepcopy(old)
    assert changes(old, new) == []
    new["review_days"] = 7
    new["milestones"][0]["revisions_included"] = 3
    words = changes(old, new)
    assert len(words) == 2
    assert any("Checkout" in w for w in words)
    # A version from the migration doesn't name its standard terms: that alone is no change.
    del old["standard_terms"]
    assert changes(old, {**old, "standard_terms": 1}) == []


def test_ids_are_never_reused() -> None:
    old = [{"id": "c1", "text": "Fast"}, {"id": "c2", "text": "Tested"}]
    kept = next_items("c", old, [("c2", "Tested"), (None, "Accessible")], {"c1", "c2", "c3"})
    assert kept == [{"id": "c2", "text": "Tested"}, {"id": "c4", "text": "Accessible"}]
    for wrong in (
        [("c9", "Unknown")],
        [("c1", "A"), ("c1", "B")],
        [("c1", "Same"), (None, "same")],
    ):
        with pytest.raises(ValueError, match="once"):
            next_items("c", old, wrong, set())
