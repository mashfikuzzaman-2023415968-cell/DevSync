"""`app/core/idempotency.py` against the database (spec §10.1; D182): a key is a UUID, required on
money endpoints; the first use reserves it; a repeat with the same request gets the stored
response; another request with the same key is a conflict; a repeat while the first is still
running is a conflict too (never a second payment); keys are per user."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.core import idempotency
from app.core.config import Environment
from app.core.errors import ErrorCode
from tests.helpers import stack_available
from tests.integration.test_ledger_db import system
from tests.integration.test_rls_bids import make_user

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 29, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


@pytest.mark.parametrize("raw", [None, "", "abc", "1234", "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz"])
def test_a_key_is_a_uuid(raw: str | None) -> None:
    with pytest.raises(idempotency.InvalidIdempotencyKey) as exc:
        idempotency.parse_key(raw)
    assert exc.value.code is ErrorCode.BAD_REQUEST


def test_keys_are_normalised() -> None:
    key = uuid.uuid4()
    assert idempotency.parse_key(str(key).upper()) == str(key)


async def test_first_use_repeat_conflict_and_in_flight() -> None:
    uid = await make_user("CLIENT")
    key = str(uuid.uuid4())
    fp = idempotency.request_fingerprint("POST", "/x", {"a": 1})
    async with system() as db:
        assert await idempotency.begin(db, user_id=uid, key=key, fingerprint=fp, now=NOW) is None
        # The same request while the first hasn't finished: refused, never run twice.
        with pytest.raises(idempotency.IdempotencyConflict, match="still being processed"):
            await idempotency.begin(db, user_id=uid, key=key, fingerprint=fp, now=NOW)
        await idempotency.complete(db, user_id=uid, key=key, status_code=201, body={"ok": True})
        stored = await idempotency.begin(db, user_id=uid, key=key, fingerprint=fp, now=NOW)
        assert stored == idempotency.StoredResponse(status_code=201, body={"ok": True})
        other = idempotency.request_fingerprint("POST", "/x", {"a": 2})
        with pytest.raises(idempotency.IdempotencyConflict, match="another request"):
            await idempotency.begin(db, user_id=uid, key=key, fingerprint=other, now=NOW)
        # Keys are per user: someone else may use the same one.
        someone = await make_user("CLIENT")
        assert (
            await idempotency.begin(db, user_id=someone, key=key, fingerprint=fp, now=NOW) is None
        )
        await db.rollback()
