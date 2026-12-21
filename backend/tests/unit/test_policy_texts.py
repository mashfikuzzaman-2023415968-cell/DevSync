"""The three version 1 policy texts (§25.12, D368): built from the draft with only the listed
edits, the same in docs and in the migration's seed, and never claiming to be law."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.core.legal_text import LEGAL_BOUNDARY
from scripts import build_policies

pytestmark = pytest.mark.unit
SEED = Path(__file__).resolve().parents[2] / "alembic/seed/policies"
NAMES = ("rights-policy-v1.json", "terms-of-use-v1.json", "privacy-notice-v1.json")
DOCS = {name: json.loads((SEED / name).read_text(encoding="utf-8")) for name in NAMES}


def words(doc: dict[str, Any]) -> list[str]:
    out = [doc["title"]]
    for section in doc["sections"]:
        out.append(section["heading"])
        for block in section["blocks"]:
            out += [block["text"]] if "text" in block else block.get("items", [])
            if block["type"] == "table":
                out += [*block["head"], *(cell for row in block["rows"] for cell in row)]
    return out


@pytest.mark.parametrize("name", NAMES)
def test_every_section_has_the_schema(name: str) -> None:
    doc = DOCS[name]
    assert set(doc) == {"kind", "version", "title", "sections"}
    assert doc["version"] == 1
    ids = [s["id"] for s in doc["sections"]]
    assert len(ids) == len(set(ids)) <= 200
    kinds = {"p", "note", "ul", "ol", "table"}
    assert {b["type"] for s in doc["sections"] for b in s["blocks"]} <= kinds
    for text in words(doc):
        assert 1 <= len(text) <= 4000
        assert not re.search(r"\*\*|^#|<[a-z]+>", text), text  # no Markdown or HTML left


def test_the_policy_says_what_it_is_and_what_it_is_not() -> None:
    text = "\n".join(words(DOCS["rights-policy-v1.json"]))
    assert "pending review by a qualified lawyer in Bangladesh" in text
    assert text.count(LEGAL_BOUNDARY) == 2  # 1.3 and 9.7
    assert "does not decide anyone's employment status" in text
    assert build_policies.LEGAL_BOUNDARY == LEGAL_BOUNDARY


@pytest.mark.parametrize("name", NAMES)
def test_no_text_claims_compliance_or_a_legal_review(name: str) -> None:
    claims = re.compile(
        r"compl(?:y|ies|iant|iance) with (?:the )?(?:law|labou?r|Bangladesh)|legally reviewed|"
        r"approved by (?:a|our) lawyer|legally binding|court[- ]approved",
        re.IGNORECASE,
    )
    assert [t for t in words(DOCS[name]) if claims.search(t)] == []


def test_the_files_match_their_sources() -> None:
    assert build_policies.main(["--check"]) == 0
