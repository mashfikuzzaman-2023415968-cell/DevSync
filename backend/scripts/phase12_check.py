"""`scripts/phase12_check.py`: the Phase 12 gate's database check (spec §17 Phase 12; D287).

    python scripts/phase12_check.py --tested   # after the tests and the E2E
    python scripts/phase12_check.py --seeded   # after the stage-2 seed is loaded

Both: the audit hash chain verifies from the first row (`audit_verify_chain()`). `--tested`:
at least one dispute was decided (a `dispute.resolve` audit entry), so the chain was checked
after real decisions. `--seeded`: the seed's split dispute is open, in direct resolution or
collecting evidence (D285, §25.6.3).
Read-only, as SYSTEM. Prints `phase12-check: PASS …` or `phase12-check: FAIL …` (exit 1).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import func, select

from app.core.audit import verify_chain
from app.core.money_types import DisputeCategory, DisputeStatus
from app.db.context import DbContext
from app.db.session import open_session
from app.models.foundation import AuditLog
from app.models.money import Dispute


async def check(*, seeded: bool) -> tuple[bool, str]:
    async with open_session(DbContext.system(), job=True) as db:
        broken = await verify_chain(db)
        rows = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)
        if broken is not None:
            return False, f"the audit chain breaks at entry {broken}"
        if seeded:
            waiting = int(await db.scalar(select(func.count()).select_from(Dispute).where(
                Dispute.category == DisputeCategory.PAYMENT_SPLIT,
                Dispute.status.in_((DisputeStatus.NEGOTIATION, DisputeStatus.EVIDENCE)),
                )) or 0)  # fmt: skip
            if not waiting:
                return False, "the stage-2 seed has no open split dispute"
            return True, f"audit chain intact ({rows} rows); seeded split dispute open"
        decided = int(await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action.in_(("dispute.resolve", "dispute.decision")))) or 0)  # fmt: skip
        if not decided:
            return False, "no dispute was decided: the chain was not checked after a decision"
        return True, f"audit chain intact ({rows} rows, {decided} dispute decisions)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tested", action="store_true")
    mode.add_argument("--seeded", action="store_true")
    args = parser.parse_args()
    ok, what = asyncio.run(check(seeded=args.seeded))
    print(f"phase12-check: {'PASS' if ok else 'FAIL'} {what}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
