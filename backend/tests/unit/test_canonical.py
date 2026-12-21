"""One canonical JSON form and hash (D402), and the migration's own copy of it."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.canonical import canonical_json, sha256_hex

pytestmark = pytest.mark.unit
BACKEND = Path(__file__).resolve().parents[2]


def test_the_form_is_sorted_compact_utf8() -> None:
    assert (
        canonical_json({"b": "৳", "a": [1, None, True]}) == '{"a":[1,null,true],"b":"৳"}'.encode()
    )


def test_equal_records_hash_the_same_and_a_change_does_not() -> None:
    assert sha256_hex({"a": 1, "b": 2}) == sha256_hex({"b": 2, "a": 1})
    assert sha256_hex({"a": 1}) != sha256_hex({"a": 2})
    assert sha256_hex({"a": "1"}) != sha256_hex({"a": 1})
    assert len(sha256_hex([])) == 64


def test_an_instant_hashes_the_same_in_every_time_zone() -> None:
    at = datetime(2026, 12, 21, 4, tzinfo=UTC)
    assert canonical_json(at) == b'"2026-12-21T04:00:00.000000Z"'
    assert sha256_hex(at) == sha256_hex(at.astimezone(timezone(timedelta(hours=6))))


@pytest.mark.parametrize(
    "value",
    [1.5, {"a": [1.0]}, ("x", float("nan")), {1: "a"}, {"a": {2: 1}}, b"bytes", {"a": object()},
     datetime(2026, 12, 21)],
)  # fmt: skip
def test_what_has_no_single_form_is_refused(value: object) -> None:
    with pytest.raises(TypeError):
        sha256_hex(value)


def test_the_migration_hashes_like_the_app() -> None:
    path = BACKEND / "alembic/versions/0021_fair_work.py"
    spec = importlib.util.spec_from_file_location("m0021", path)
    assert spec is not None
    assert spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    doc = {"title": "“Agreement” ৳", "on": date(2026, 12, 21), "id": uuid.UUID(int=7),
           "at": datetime(2026, 12, 21, 4, 0, 0, 5, tzinfo=UTC), "n": [1, None]}  # fmt: skip
    assert m._sha256(doc) == sha256_hex(doc)
