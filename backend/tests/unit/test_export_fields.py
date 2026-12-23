"""The data export's column lists (D325): every column of every exported table is decided, and no
secret or integrity signal is allowed."""

from __future__ import annotations

import importlib
import pkgutil
import re

import pytest

import app.models
from app.db.base import Base
from app.services.data_export import SECTIONS
from app.services.export_fields import EXPORTED

for _module in pkgutil.iter_modules(app.models.__path__):
    importlib.import_module(f"app.models.{_module.name}")

PRIVATE = re.compile(
    r"password|hash|secret|token|totp|recovery|otp|storage_key|sha256|signature|step_up|"
    r"focus|heartbeat|gaps|paste|insert|flag|terminated|hidden|seed|answers|question|weight|"
    r"reviewed_by|void_reason|locked"
)


@pytest.mark.parametrize("name", sorted(EXPORTED))
def test_every_column_is_allowed_or_left_out_with_a_reason(name: str) -> None:
    fields = EXPORTED[name]
    columns = {c.name for c in Base.metadata.tables[name].c}
    allowed, left_out = set(fields.allowed), set(fields.left_out)
    assert allowed & left_out == set()
    assert len(allowed) == len(fields.allowed)
    new = columns - allowed - left_out
    assert new == set(), f"{name}: decide whether a person's export may contain {sorted(new)}"
    assert (allowed | left_out) - columns == set(), f"{name}: no longer a column"


def test_the_exported_tables_are_the_ones_with_a_list() -> None:
    assert {table for _section, table, _column in SECTIONS} | {"coding_attempt_snapshots"} == set(
        EXPORTED
    )
    assert len({section for section, _table, _column in SECTIONS}) == len(SECTIONS)


def test_nothing_private_is_allowed() -> None:
    found = {f"{t}.{c}" for t, f in EXPORTED.items() for c in f.allowed if PRIVATE.search(c)}
    assert found == set()
