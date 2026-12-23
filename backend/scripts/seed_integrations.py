"""The Phase 13 part of the stage-2 demo seed (D327, D342, D362): six coding challenges, and the
Inventory dashboard's recorded GitHub activity.

The challenges are content, like the skills: `make demo-reset` keeps them, so they are matched by
skill, purpose and title and written again, never added twice. Each is stored as verified, because
`tests/sandbox/` runs every reference solution on the real Judge0.

The GitHub data is recorded, so the demo needs no network. The repository doesn't exist: pressing
Sync with a connection ends as "wasn't found" and keeps the recorded data.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update

from app.algorithms.weeks import DHAKA
from app.core.coding_rules import hash_of_tests
from app.core.coding_types import ChallengePurpose, GithubEventKind, GithubSyncStatus
from app.core.github_rules import stats_by_member
from app.db.context import DbContext
from app.db.session import open_session
from app.models.coding import ChallengeSolution, ChallengeTest
from app.models.content import CodingChallenge
from app.models.github import GithubEvent, GithubStats, GithubSync
from app.models.profiles import DeveloperProfile
from app.models.projects import Project
from app.services.github_sync import as_events

CHALLENGES_FILE = Path(__file__).parent / "seed_data" / "coding_challenges.json"
INVENTORY_REPO = "https://github.com/devsync-demo/inventory-dashboard"
OUTSIDER = "dependabot[bot]"  # shown under "Not linked to a team member"


def login(slug: str) -> str:
    """Nobody's real account."""
    return f"devsync-demo-{slug}"


def load_challenges() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(CHALLENGES_FILE.read_text(encoding="utf-8"))
    return found


async def seed_challenges(skills: dict[str, uuid.UUID]) -> int:
    """Write each challenge with its tests and solution, then switch it on."""
    now = datetime.now(UTC)
    challenges = load_challenges()
    async with open_session(DbContext.system(), job=True) as db:
        for c in challenges:
            purpose = ChallengePurpose(c["purpose"])
            row = await db.scalar(select(CodingChallenge).where(
                CodingChallenge.skill_id == skills[c["skill"]], CodingChallenge.purpose == purpose,
                CodingChallenge.title == c["title"],
            ))  # fmt: skip
            if row is None:
                row = CodingChallenge(skill_id=skills[c["skill"]], purpose=purpose,
                                      title=c["title"])  # fmt: skip
                db.add(row)
            row.statement_md, row.starter_code = c["statement_md"], c["starter_code"]
            row.language_id, row.duration_minutes = c["language_id"], c["duration_minutes"]
            row.active = True
            await db.flush()
            await db.execute(delete(ChallengeTest).where(ChallengeTest.challenge_id == row.id))
            await db.execute(
                delete(ChallengeSolution).where(ChallengeSolution.challenge_id == row.id)
            )
            db.add_all(
                ChallengeTest(challenge_id=row.id, position=n, **t)
                for n, t in enumerate(c["tests"], 1)
            )
            proven = hash_of_tests([(t["stdin"], t["expected_stdout"], t["hidden"])
                                    for t in c["tests"]])  # fmt: skip
            db.add(ChallengeSolution(challenge_id=row.id, source=c["solution"],
                                     verified_tests_hash=proven, verified_at=now))  # fmt: skip
        await db.commit()
    return len(challenges)


@dataclass(frozen=True)
class Pull:
    """A pull request on the Inventory project's days: one commit a day while it was open, then
    the reviews, then the merge."""

    number: int
    author: str | None  # a member's slug; None: the outsider
    opened: int
    merged: int | None
    reviewers: tuple[str, ...] = ()
    commits: int = 2


# The team's twelve days as the tasks tell them: Nusrat stops after day 3 (her INACTIVE_MEMBER
# risk), Farhan writes the API, Arif the screens and Imran the API's part 7 and the test plan.
PULLS = (
    Pull(1, "arif", 1, 2, ("farhan",)),
    Pull(2, "nusrat", 2, 3, ("arif",), commits=1),
    Pull(3, "farhan", 4, 5, ("arif", "imran"), commits=3),
    Pull(4, "arif", 5, 7, ("farhan",)),
    Pull(5, "farhan", 6, 8, ("imran",), commits=4),
    Pull(6, None, 7, 7, ("farhan",), commits=1),
    Pull(7, "farhan", 8, 9, ("arif",)),
    Pull(8, "arif", 8, 10, ("farhan", "imran"), commits=4),
    Pull(9, "imran", 9, 10, ("farhan",), commits=1),
    Pull(10, "arif", 11, None, (), commits=2),
)


def recorded_events(
    project_id: uuid.UUID, ids: dict[str, uuid.UUID], start: datetime, until: datetime
) -> list[GithubEvent]:
    """The stored rows of `PULLS`, nothing later than `until` (a demo on an earlier day)."""
    rows: list[GithubEvent] = []

    def at(day: int, hour: int, minute: int) -> datetime:
        return start + timedelta(days=day, hours=hour, minutes=minute)

    for p in PULLS:
        name = login(p.author) if p.author else OUTSIDER
        author = ids[p.author] if p.author else None
        opened = at(p.opened, 10, 3 * p.number)
        if opened > until:
            continue
        for n in range(p.commits):
            # The first commits are on the opening day; a sha looks like one and is unique.
            when = opened - timedelta(minutes=50) + timedelta(hours=3 * n)
            sha = uuid.uuid5(project_id, f"{p.number}/{n}").hex + f"{p.number:04x}{n:04x}"
            rows.append(GithubEvent(project_id=project_id, kind=GithubEventKind.COMMIT,
                                    external_id=sha, author_login=name, developer_id=author,
                                    occurred_at=when))  # fmt: skip
        merged = at(p.merged, 18, 5 * p.number % 60) if p.merged is not None else None
        if merged is not None and merged > until:
            merged = None
        rows.append(GithubEvent(project_id=project_id, kind=GithubEventKind.PULL_REQUEST,
                                external_id=str(p.number), author_login=name, developer_id=author,
                                occurred_at=opened, merged_at=merged,
                                state="MERGED" if merged else "OPEN"))  # fmt: skip
        for n, slug in enumerate(p.reviewers):
            when = at(p.merged or p.opened, 15 + n, 4 * p.number)
            rows.append(GithubEvent(project_id=project_id, kind=GithubEventKind.REVIEW,
                                    external_id=f"{p.number}#{100 * p.number + n}",
                                    author_login=login(slug), developer_id=ids[slug],
                                    occurred_at=when, pr_author_login=name,
                                    pr_author_id=author))  # fmt: skip
    return [r for r in rows if r.occurred_at <= until]


async def seed_github(
    project_id: uuid.UUID, ids: dict[str, uuid.UUID], synced_at: datetime, last_day: int
) -> dict[str, int]:
    """Link the repository and store its activity up to the end of project day `last_day`, as one
    successful sync would have (the same counting)."""
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(Project, project_id)
        if project is None or project.start_date is None:
            raise SystemExit("seed assertion failed: the Inventory project hasn't started")
        start = datetime.combine(project.start_date, time.min, tzinfo=DHAKA)
        until = min(synced_at, start + timedelta(days=last_day + 1))
        project.repo_url = INVENTORY_REPO
        for slug in ("arif", "farhan", "nusrat", "imran"):
            await db.execute(update(DeveloperProfile).where(
                DeveloperProfile.user_id == ids[slug]).values(github_username=login(slug))
            )  # fmt: skip
        rows = recorded_events(project_id, ids, start, until)
        db.add_all(rows)
        stats = stats_by_member(as_events(rows), start)
        for uid, s in stats.items():
            db.add(GithubStats(
                project_id=project_id, developer_id=uid, merged_prs=s.merged_prs,
                opened_prs=s.opened_prs, reviews_given=s.reviews_given,
                active_days=s.active_days, commits=s.commits, synced_at=synced_at,
            ))  # fmt: skip
        db.add(GithubSync(project_id=project_id, status=GithubSyncStatus.OK,
                          last_synced_at=synced_at))  # fmt: skip
        await db.commit()
    return {slug: stats[uid].merged_prs for slug, uid in ids.items() if uid in stats}
