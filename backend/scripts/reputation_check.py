"""The reputation consistency check (spec §17 Phase 11 gate check; D237).

For every PLATFORM history row: the record rebuilt from the database must equal the stored row,
and each developer's snapshot recomputed by the pure engine must equal the stored one. With
`--rerun`, `reputation.update_project` is run twice for every completed project first and the
second pass must add no log row (§17 "running twice doesn't double-count"). Prints one
`reputation-check:` line; exits 1 on any mismatch, or when there is no PLATFORM row at all
(nothing was checked).

Usage: `python scripts/reputation_check.py [--rerun]`.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.clock import get_clock
from app.db.context import DbContext
from app.db.session import open_session
from app.models.projects import Project, ProjectStatus
from app.services import reputation_check, reputation_update


async def _update_all(ids: list[uuid.UUID]) -> int:
    added = 0
    for pid in ids:
        result = await reputation_update.update_project(pid, get_clock().now())
        added += result.log_rows_added if result else 0
    return added


async def _rerun() -> int:
    """Run the update twice for every completed project; returns the log rows the second pass
    added. The first pass brings up to date any project completed without an update (tests set
    COMPLETED directly), so only a double count shows in the second (D264)."""
    async with open_session(DbContext.system(), job=True) as db:
        ids = list(
            await db.scalars(
                select(Project.id).where(Project.status == ProjectStatus.COMPLETED)
                .order_by(Project.id)
            )
        )  # fmt: skip
    await _update_all(ids)
    return await _update_all(ids)


async def run(rerun: bool) -> int:
    added = await _rerun() if rerun else 0
    async with open_session(DbContext.system(), job=True) as db:
        result = await reputation_check.check(db)
    if added:
        result.mismatches.append(f"a second update added {added} log rows")
    print(reputation_check.line(result) + (f" rerun_log_rows={added}" if rerun else ""))
    for line in result.mismatches[:20]:
        print(f"  {line}")
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true", help="re-run every update first")
    return asyncio.run(run(parser.parse_args(argv).rerun))


if __name__ == "__main__":
    raise SystemExit(main())
