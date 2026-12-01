"""A NUL character left in request text is refused before it can reach the database (spec §14.7)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

import pytest
from pydantic import AfterValidator, AwareDatetime, Field, StringConstraints, ValidationError

from app.schemas.common import StrictRequest, declared_max_length, has_nul, wrong_json_type

pytestmark = pytest.mark.unit


def _clean(value: str) -> str:
    return value.replace("\x00", "")


class _Inner(StrictRequest):
    note: str


class _Body(StrictRequest):
    name: str
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, str] = Field(default_factory=dict)
    inner: _Inner | None = None
    cleaned: Annotated[str, AfterValidator(_clean)] = ""
    count: int = 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("a\x00b", True),
        ("plain", False),
        (["x", "y\x00"], True),
        (("x\x00",), True),
        ({"k": "v\x00"}, True),
        ({"k\x00": "v"}, True),
        ({"a": [{"b": "\x00"}]}, True),  # found through lists and dicts, however deep
        (5, False),
        (None, False),
        ("", False),
    ],
)
def test_has_nul(value: object, expected: bool) -> None:
    assert has_nul(value) is expected


def _locations(exc: ValidationError) -> list[tuple[str | int, ...]]:
    return [tuple(e["loc"]) for e in exc.errors()]


@pytest.mark.parametrize(
    ("payload", "where"),
    [
        ({"name": "a\x00b"}, ("name",)),
        ({"name": "ok", "tags": ["fine", "x\x00"]}, ("tags",)),
        ({"name": "ok", "extra": {"k": "v\x00"}}, ("extra",)),
        ({"name": "ok", "inner": {"note": "\x00"}}, ("inner", "note")),
    ],
)
def test_a_nul_is_refused_at_the_field_that_holds_it(
    payload: dict[str, object], where: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError) as caught:
        _Body.model_validate(payload)
    assert where in _locations(caught.value)
    assert "NUL" in caught.value.errors()[0]["msg"]


def test_clean_text_is_accepted_unchanged() -> None:
    body = _Body.model_validate({"name": "Online ordering", "tags": ["a"], "count": 3})
    assert (body.name, body.tags, body.count) == ("Online ordering", ["a"], 3)


def test_a_field_that_cleans_its_own_text_keeps_doing_so() -> None:
    assert _Body.model_validate({"name": "x", "cleaned": "a\x00b"}).cleaned == "ab"


class _Typed(StrictRequest):
    amount: int = 0
    flag: bool = False
    maybe_flag: bool | None = None
    day: date | None = None
    when: AwareDatetime | None = None
    label: str = ""
    ratio: float = 0.0
    mode: str | int = 1


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"amount": False}, "amount"),
        ({"amount": True}, "amount"),
        ({"label": True}, "label"),
        ({"ratio": True}, "ratio"),
        ({"day": 0}, "day"),
        ({"day": 1700000000}, "day"),
        ({"day": 1.5}, "day"),
        ({"when": 0}, "when"),
        ({"day": True}, "day"),
        ({"flag": 0}, "flag"),
        ({"flag": 1}, "flag"),
        ({"flag": "false"}, "flag"),
        ({"flag": "yes"}, "flag"),
        ({"flag": 0.0}, "flag"),
        ({"maybe_flag": 0}, "maybe_flag"),
    ],
)
def test_the_wrong_json_type_is_refused_not_coerced(payload: dict[str, object], field: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _Typed.model_validate(payload)
    assert (field,) in _locations(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        {"amount": 5},
        {"flag": True},
        {"flag": False},
        {"maybe_flag": True},
        {"maybe_flag": None},
        {"day": "2026-11-20"},
        {"day": None},
        {"when": "2026-11-20T10:00:00+06:00"},
        {"ratio": 3},
        {"mode": 2},
        {"mode": "text"},
        {},
    ],
)
def test_right_values_still_pass(payload: dict[str, object]) -> None:
    _Typed.model_validate(payload)


@pytest.mark.parametrize(
    ("value", "annotation", "wrong"),
    [
        (True, int, True),
        (True, bool, False),
        (True, bool | None, False),
        (True, int | None, True),
        (True, object, False),
        (0, date, True),
        (0, datetime | None, True),
        (0, int | date, False),
        (None, int, False),
        ("x", int, False),
        (3, str, False),
        (0, bool, True),
        ("true", bool | None, True),
        (1, bool | int, False),
        ("on", bool | str, False),
    ],
)
def test_wrong_json_type(value: object, annotation: object, wrong: bool) -> None:
    assert wrong_json_type(value, annotation) is wrong


class _Limited(StrictRequest):
    name: str = Field(min_length=1, max_length=5)
    tags: list[str] = Field(default_factory=list, max_length=2)
    label: Annotated[str, StringConstraints(max_length=3)] = ""


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "\tabcde"},  # 6 as sent, 5 once stripped: still over the contract's maxLength
        {"name": "abcdef"},
        {"label": " abc"},
    ],
)
def test_text_longer_than_its_declared_max_is_refused_as_sent(payload: dict[str, object]) -> None:
    """D222: `maxLength` in the published contract applies to the value in the request, before
    surrounding whitespace is stripped (schemathesis sent "\\t" + 80 characters to an 80-character
    field, and stripping first let it through)."""
    with pytest.raises(ValidationError) as caught:
        _Limited.model_validate({"name": "a", **payload})
    assert any(e["type"] == "string_too_long" for e in caught.value.errors())


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "abcde"},
        {"name": " abc "},  # 5 as sent
        {"name": "a", "tags": ["x", "y"]},  # max_length on a list counts items, not characters
        {"name": "a", "label": "abc"},
    ],
)
def test_text_within_its_declared_max_passes(payload: dict[str, object]) -> None:
    _Limited.model_validate(payload)


def test_declared_max_length_reads_field_and_string_constraints() -> None:
    assert declared_max_length(_Limited.model_fields["name"].metadata) == 5
    assert declared_max_length(_Limited.model_fields["label"].metadata) == 3
    assert declared_max_length([]) is None
