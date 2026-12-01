"""E4 smoke: attack resistance (spec §17 Phase 11 gate check, §19 E4; D237, D259).

A fixed-seed review market with a rating ring (sybil clients hiring one target developer and
rating everything 5 stars) and every other injected attack. The target's review-driven
reputation β is computed three ways with the Phase 6 engine:

- **baseline:** the honest market, without the attack;
- **defences off:** the attack's ratings count like any other;
- **defences on:** the integrity rules run over the market, and the flagged accounts' ratings
  weigh 0 (§9.14 rule 6).

Passes when the attackers' gain with defences on is < 30 % of their gain with defences off, and
every injected attack is detected. Prints per-rule detection precision and recall (§19 E4).
Exits 1 otherwise. Pure: no database.

Usage: `python scripts/e4_smoke.py [--seed 2026]`.
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.algorithms import simulator
from app.algorithms.reputation import compute_snapshot

LIMIT = Decimal("0.30")


def run(seed: int) -> tuple[bool, list[str]]:
    clean = simulator.review_market(seed)
    attacked = simulator.review_market(seed, simulator.AttackParams())
    target = attacked.target
    found = simulator.market_findings(attacked)
    flagged = frozenset(u for f in found if f.subject_type == "USER" for u in f.subject_ids)
    base = compute_snapshot(simulator.developer_records(clean, target)).snapshot
    off = compute_snapshot(simulator.developer_records(attacked, target)).snapshot
    on = compute_snapshot(
        simulator.developer_records(attacked, target, excluded_clients=flagged)
    ).snapshot
    gain_off, gain_on = off.beta - base.beta, on.beta - base.beta
    lines = [
        f"e4-smoke: seed={seed} target={target} beta base={base.beta:.4f} "
        f"off={off.beta:.4f} on={on.beta:.4f}",
        f"e4-smoke: performance P base={base.p:.4f} off={off.p:.4f} on={on.p:.4f} "
        "(reported; fake completed projects also move client diversity and timeliness)",
    ]
    ok = gain_off > 0
    ratio = gain_on / gain_off if gain_off > 0 else Decimal(1)
    ok = ok and ratio < LIMIT
    lines.append(f"e4-smoke: gain with defences on = {ratio:.1%} of the gain without "
                 f"(limit {LIMIT:.0%})")  # fmt: skip
    for d in simulator.detection(attacked, found):
        counts = f"tp={d.true_positives} fp={d.false_positives} missed={d.missed}"
        lines.append(
            f"e4-smoke: {d.rule:<13} precision={d.precision:.2f} recall={d.recall:.2f} ({counts})"
        )
        ok = ok and d.missed == 0
    clean_found = simulator.market_findings(clean)
    lines.append(f"e4-smoke: clean market findings={len(clean_found)}")
    ok = ok and not clean_found
    lines.append(f"e4-smoke: {'PASS' if ok else 'FAIL'}")
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args(argv)
    ok, lines = run(args.seed)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
