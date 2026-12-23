"""`make demo-reset` survives a scheduled job that reads while it empties the tables (D365)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from psycopg.errors import DeadlockDetected, LockNotAvailable
from sqlalchemy.exc import OperationalError

from scripts import demo_reset

pytestmark = pytest.mark.unit


class FakeEngine:
    @contextmanager
    def begin(self) -> Iterator[None]:
        yield None


def _failing(monkeypatch: pytest.MonkeyPatch, errors: list[Exception]) -> list[int]:
    calls: list[int] = []

    def reset(_conn: object) -> None:
        calls.append(1)
        if errors:
            raise OperationalError("TRUNCATE", {}, errors.pop(0))

    monkeypatch.setattr(demo_reset, "reset", reset)
    return calls


def test_a_deadlock_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _failing(monkeypatch, [DeadlockDetected(), DeadlockDetected()])
    demo_reset.reset_with_retries(FakeEngine(), pause=0)  # type: ignore[arg-type]
    assert len(calls) == 3


@pytest.mark.parametrize(
    ("errors", "tries"), [([LockNotAvailable()], 1), ([DeadlockDetected() for _ in range(9)], 5)]
)
def test_other_errors_and_the_last_deadlock_go_up(
    monkeypatch: pytest.MonkeyPatch, errors: list[Exception], tries: int
) -> None:
    calls = _failing(monkeypatch, errors)
    with pytest.raises(OperationalError):
        demo_reset.reset_with_retries(FakeEngine(), pause=0)  # type: ignore[arg-type]
    assert len(calls) == tries
