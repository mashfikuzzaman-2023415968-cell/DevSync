"""Integrity rules (spec §9.15; D230, D248, D252). PURE: plain inputs in, findings out.

- **R1 repeat pair:** ≥ 3 projects of one client and one developer completed in the 60 days up
  to `as_of`, every client rating of the developer in them ≥ 4.5/5, and the developer has ≤ 1
  other client.
- **R2 reciprocal inflation:** on one project every peer score is the maximum (≥ 2 of them)
  while Π̂ < 0.6 or ≥ 1 milestone finished late.
- **R3 rating ring:** a strongly connected component of 3–8 accounts in the graph u → v (u's
  ratings of v over 12 months average ≥ 4.5/5) where ≥ 80 % of each member's ratings stay
  inside and their mean is ≥ 4.5/5.
- **R4 new-account burst:** an account < 14 days old (at `as_of`) giving or receiving ≥ 3
  reviews.
- **B1 coordinated bids:** ≥ 3 accounts sharing a device fingerprint or a network hash bidding
  on one project within 10 minutes.
- **B2 bid churn:** > 3 withdrawn bids of one developer on one project.
- **B3 captive bidding:** an account with ≥ 5 bids, all on one client's projects.
- **SELF_DEALING:** a client and a developer of their project (or a bidder on it) share a
  device fingerprint, or have verified phones equal except the last two digits (D248).

A finding names its rule, its subjects and the evidence (counts, R3's edges): an explanation for
an admin, never a verdict (D230). Ratings are normalised 0–1 (§9.0); ids are strings, so the
functions don't depend on the database.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import networkx as nx

HIGH = Decimal("0.875")  # 4.5 of 5 stars, normalised (§9.0)
R1_DAYS, R1_PROJECTS, R1_OTHER_CLIENTS = 60, 3, 1
R2_PI_HAT = Decimal("0.6")
R3_DAYS, R3_MIN, R3_MAX, R3_INSIDE = 365, 3, 8, Decimal("0.8")
R4_DAYS, R4_REVIEWS = 14, 3
B1_ACCOUNTS, B1_MINUTES = 3, 10
B2_CYCLES = 3
B3_BIDS = 5


@dataclass(frozen=True)
class Finding:
    rule: str
    subject_type: str  # USER | PROJECT | REVIEW | BID
    subject_ids: tuple[str, ...]
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Rating:
    """One review's overall, normalised."""

    review_id: str
    reviewer: str
    reviewee: str
    value: Decimal
    at: datetime
    project_id: str


@dataclass(frozen=True)
class ClientProject:
    """A completed project as R1 sees it: its client, its developers and the client's ratings
    of each (normalised overalls; milestone ratings and the project-end review)."""

    project_id: str
    client: str
    completed_at: datetime
    ratings: dict[str, tuple[Decimal, ...]]  # developer → the client's ratings of them


@dataclass(frozen=True)
class TeamEvidence:
    """R2's view of one completed project."""

    project_id: str
    members: tuple[str, ...]
    peer_values: tuple[Decimal, ...]
    pi_hat: Decimal | None
    late_milestones: int


@dataclass(frozen=True)
class BidRecord:
    bid_id: str
    project_id: str
    client: str
    developer: str
    at: datetime
    withdrawn: bool
    network_hash: str | None = None


def _ids(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))


# --------------------------------------------------------------------------- R1


def r1_repeat_pairs(projects: Sequence[ClientProject], as_of: datetime) -> list[Finding]:
    since = as_of - timedelta(days=R1_DAYS)
    clients_of: dict[str, set[str]] = defaultdict(set)
    together: dict[tuple[str, str], list[ClientProject]] = defaultdict(list)
    for p in projects:
        for dev in p.ratings:
            clients_of[dev].add(p.client)
            if since <= p.completed_at <= as_of:
                together[(p.client, dev)].append(p)
    out = []
    for (client, dev), shared in sorted(together.items()):
        if len(shared) < R1_PROJECTS:
            continue
        values = [v for p in shared for v in p.ratings[dev]]
        others = len(clients_of[dev] - {client})
        if values and min(values) >= HIGH and others <= R1_OTHER_CLIENTS:
            out.append(Finding("R1", "USER", _ids([client, dev]), {
                "projects": sorted(p.project_id for p in shared), "window_days": R1_DAYS,
                "lowest_rating": str(min(values)), "other_clients": others,
            }))  # fmt: skip
    return out


# --------------------------------------------------------------------------- R2


def r2_reciprocal_inflation(teams: Sequence[TeamEvidence]) -> list[Finding]:
    out = []
    for t in sorted(teams, key=lambda t: t.project_id):
        if len(t.peer_values) < 2 or any(v < 1 for v in t.peer_values):  # noqa: PLR2004
            continue
        weak = (t.pi_hat is not None and t.pi_hat < R2_PI_HAT) or t.late_milestones >= 1
        if weak:
            out.append(Finding("R2", "USER", _ids(t.members), {
                "project_id": t.project_id, "peer_reviews": len(t.peer_values),
                "pi_hat": None if t.pi_hat is None else str(t.pi_hat),
                "late_milestones": t.late_milestones,
            }))  # fmt: skip
    return out


# --------------------------------------------------------------------------- R3


def high_rating_graph(ratings: Sequence[Rating], as_of: datetime) -> nx.DiGraph:
    """u → v when u's ratings of v over the last 12 months average ≥ 4.5/5."""
    since = as_of - timedelta(days=R3_DAYS)
    by_pair: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for r in ratings:
        if since <= r.at <= as_of and r.reviewer != r.reviewee:
            by_pair[(r.reviewer, r.reviewee)].append(r.value)
    graph = nx.DiGraph()
    for (u, v), values in sorted(by_pair.items()):
        if sum(values, Decimal(0)) / len(values) >= HIGH:
            graph.add_edge(u, v)
    return graph


def r3_rings(ratings: Sequence[Rating], as_of: datetime) -> list[Finding]:
    since = as_of - timedelta(days=R3_DAYS)
    recent = [r for r in ratings if since <= r.at <= as_of and r.reviewer != r.reviewee]
    graph = high_rating_graph(recent, as_of)
    given: dict[str, list[Rating]] = defaultdict(list)
    for r in recent:
        given[r.reviewer].append(r)
    out = []
    for component in nx.strongly_connected_components(graph):
        members = set(component)
        if not R3_MIN <= len(members) <= R3_MAX:
            continue
        inside_values: list[Decimal] = []
        shares = {}
        for m in members:
            mine = given[m]
            inside = [r for r in mine if r.reviewee in members]
            shares[m] = Decimal(len(inside)) / Decimal(len(mine)) if mine else Decimal(0)
            inside_values += [r.value for r in inside]
        mean = sum(inside_values, Decimal(0)) / len(inside_values) if inside_values else Decimal(0)
        if min(shares.values()) >= R3_INSIDE and mean >= HIGH:
            edges = sorted([u, v] for u, v in graph.subgraph(members).edges())
            out.append(Finding("R3", "USER", _ids(members), {
                "size": len(members), "edges": edges, "mean_rating": str(round(mean, 4)),
                "lowest_inside_share": str(round(min(shares.values()), 4)),
            }))  # fmt: skip
    return sorted(out, key=lambda f: f.subject_ids)


# --------------------------------------------------------------------------- R4


def r4_new_accounts(
    created: dict[str, datetime], ratings: Sequence[Rating], as_of: datetime
) -> list[Finding]:
    counts: Counter[str] = Counter()
    for r in ratings:
        counts[r.reviewer] += 1
        counts[r.reviewee] += 1
    out = []
    for user, n in sorted(counts.items()):
        born = created.get(user)
        if born is not None and as_of - born < timedelta(days=R4_DAYS) and n >= R4_REVIEWS:
            out.append(Finding("R4", "USER", (user,), {
                "age_days": (as_of - born).days, "reviews": n,
            }))  # fmt: skip
    return out


# --------------------------------------------------------------------------- B1–B3


def b1_coordinated_bids(
    bids: Sequence[BidRecord], fingerprints: dict[str, frozenset[str]]
) -> list[Finding]:
    """Per project and shared key (a device fingerprint or a network hash), ≥ 3 accounts whose
    bids fall within any 10-minute window."""
    window = timedelta(minutes=B1_MINUTES)
    groups: dict[tuple[str, str], list[BidRecord]] = defaultdict(list)
    for b in bids:
        keys = {f"device:{fp}" for fp in fingerprints.get(b.developer, frozenset())}
        if b.network_hash:
            keys.add(f"network:{b.network_hash}")
        for k in keys:
            groups[(b.project_id, k)].append(b)
    found: dict[tuple[str, tuple[str, ...]], Finding] = {}
    for (project, key), group in sorted(groups.items()):
        rows = sorted(group, key=lambda b: (b.at, b.bid_id))
        for i, first in enumerate(rows):
            inside = [b for b in rows[i:] if b.at - first.at <= window]
            devs = _ids(b.developer for b in inside)
            if len(devs) >= B1_ACCOUNTS and (project, devs) not in found:
                found[(project, devs)] = Finding("B1", "USER", devs, {
                    "project_id": project, "shared": key.split(":", 1)[0],
                    "window_minutes": B1_MINUTES, "bids": [b.bid_id for b in inside],
                })  # fmt: skip
    return [found[k] for k in sorted(found)]


def b2_bid_churn(bids: Sequence[BidRecord]) -> list[Finding]:
    withdrawn: Counter[tuple[str, str]] = Counter(
        (b.project_id, b.developer) for b in bids if b.withdrawn
    )
    return [
        Finding("B2", "USER", (dev,), {"project_id": project, "withdrawn": n})
        for (project, dev), n in sorted(withdrawn.items())
        if n > B2_CYCLES
    ]


def b3_captive_bidding(bids: Sequence[BidRecord]) -> list[Finding]:
    by_dev: dict[str, list[BidRecord]] = defaultdict(list)
    for b in bids:
        by_dev[b.developer].append(b)
    out = []
    for dev, rows in sorted(by_dev.items()):
        clients = {b.client for b in rows}
        if len(rows) >= B3_BIDS and len(clients) == 1:
            client = next(iter(clients))
            out.append(Finding("B3", "USER", _ids([dev, client]), {
                "bids": len(rows), "client": client,
                "projects": len({b.project_id for b in rows}),
            }))  # fmt: skip
    return out


# --------------------------------------------------------------------------- self-dealing


def phones_match(a: str | None, b: str | None) -> bool:
    """D248: two verified numbers equal except for the last two digits."""
    if not a or not b or len(a) != len(b) or len(a) < 8:  # noqa: PLR2004 - E.164 minimum
        return False
    return a[:-2] == b[:-2]


def self_dealing(
    pairs: Iterable[tuple[str, str]],
    fingerprints: dict[str, frozenset[str]],
    phones: dict[str, str],
) -> list[Finding]:
    """For each (client, developer) pair: a shared device fingerprint or matching phones.
    Payment methods are simulated and carry no fingerprint (D39), so they aren't compared."""
    out = []
    for client, dev in sorted(set(pairs)):
        if client == dev:
            continue
        shared = fingerprints.get(client, frozenset()) & fingerprints.get(dev, frozenset())
        phone = phones_match(phones.get(client), phones.get(dev))
        if shared or phone:
            out.append(Finding("SELF_DEALING", "USER", _ids([client, dev]), {
                "shared_device": bool(shared), "phone_pattern": phone,
                "payment_method": "not compared (simulated payment methods)",
            }))  # fmt: skip
    return out
