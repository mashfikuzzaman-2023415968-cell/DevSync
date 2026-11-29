"""`ledger.verify` at scale (spec §15.1, §11 "ledger.verify 10 min"; D190): 200 wallets with 125
two-entry postings each (50,000 entries) are checked well inside the job's 10-minute limit
(asserted: under 2 minutes, on top of whatever the shared database already holds), and the
result is clean.

Modules driven: `app/services/ledger_verify.py`, `app/services/ledger.py`.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

import pytest

from app.core.config import get_settings
from app.core.money_types import LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.services import ledger, ledger_verify
from app.services.testing.seed import create_user
from tests.security.formation_world import _job

pytestmark = [pytest.mark.perf, pytest.mark.integration]

ACCOUNTS = 200
POSTINGS = 125  # two entries each: 200 × 125 × 2 = 50,000 entries
LIMIT_SECONDS = 120


async def _fill() -> None:
    for _ in range(ACCOUNTS):
        tag = uuid.uuid4().hex[:12]
        made = await create_user(
            get_settings(), role="CLIENT", email=f"perf-{tag}@example.test", phone=None,
            password="A long passphrase 42!", display_name=f"Perf {tag}", verified=True,
            with_totp=False,
        )  # fmt: skip
        user = uuid.UUID(str(made["user_id"]))
        async with open_session(DbContext.system(), job=True) as db:
            for i in range(POSTINGS):
                await ledger.post(
                    db, LedgerKind.DEPOSIT, reference_type="user", reference_id=user,
                    key=f"perf:{user}:{i}",
                    entries=[ledger.Entry(ledger.EXTERNAL, -10_000),
                             ledger.Entry(ledger.user(user), 10_000)],
                    at=datetime.now(UTC),
                )  # fmt: skip
            await db.commit()


async def _verify() -> tuple[bool, dict[str, int], float]:
    started = time.monotonic()
    async with open_session(DbContext.system(), job=True) as db:
        result = await ledger_verify.check(db)
    return result.ok, result.counts, time.monotonic() - started


def test_ledger_verify_on_fifty_thousand_entries(migrated: str) -> None:
    _job(_fill())
    ok, counts, seconds = _job(_verify())
    assert ok, counts
    assert counts["entries"] >= ACCOUNTS * POSTINGS * 2
    assert seconds < LIMIT_SECONDS, f"ledger.verify took {seconds:.1f} s"
