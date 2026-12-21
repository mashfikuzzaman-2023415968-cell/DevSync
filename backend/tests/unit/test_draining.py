"""The per-process draining flag that ends event streams when a worker shuts down."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.core import draining

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    draining.reset()
    yield
    draining.reset()


def test_a_fresh_process_is_not_draining() -> None:
    assert draining.is_draining() is False


def test_begin_marks_the_process_and_is_idempotent() -> None:
    draining.begin()
    draining.begin()
    assert draining.is_draining() is True


def test_reset_forgets_a_begin() -> None:
    draining.begin()
    draining.reset()
    assert draining.is_draining() is False
