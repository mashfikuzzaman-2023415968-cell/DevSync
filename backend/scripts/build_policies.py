"""Build the three version 1 policy documents (spec §25.4.1, §25.12, D368).

The rights policy comes from Taeen's draft with the edits of §25.12 and nothing else: each edit
below must match the draft exactly once, so the published text can't drift from it unnoticed. The
terms and the privacy notice are the texts of the Phase 2 pages; the privacy notice gains how
evidence is used, retention and lawful requests.

  python3 backend/scripts/build_policies.py           # write docs/policy and alembic/seed/policies
  python3 backend/scripts/build_policies.py --check   # fail if either copy differs

Standard library only. Version 1 never changes after migration 0021 has run anywhere: a later
change is a new version made on the Policies screen.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DRAFT = ROOT / "docs/policy/briefs/rights-policy-draft.md"
DOCS = ROOT / "docs/policy"
SEED = Path(__file__).resolve().parents[1] / "alembic/seed/policies"

Block = dict[str, Any]
Section = dict[str, Any]

# The same words as app/core/legal_text.py (a unit test compares them).
LEGAL_BOUNDARY = (
    "DevSync's administrators make platform decisions under these rules. They are not courts and "
    "their decisions are not legal judgments. Nothing in this policy waives a right you have "
    "under the law of Bangladesh or stops you from seeking a remedy from a court or a competent "
    "authority."
)
HEADER = (
    "Proposed policy, pending review by a qualified lawyer in Bangladesh. Payments on DevSync are "
    "simulated for this course project."
)
WORKING_DAYS = "Working days are Sunday to Thursday, without public holidays."

# (what the draft says, what version 1 says). §25.12's number is in the comment.
EDITS: tuple[tuple[str, str], ...] = (
    # 2 and 10
    (
        "DevSync's internal dispute-resolution process does not prevent either party from "
        "pursuing remedies available under applicable law.\n",
        "DevSync's internal dispute-resolution process does not prevent either party from "
        f"pursuing remedies available under applicable law.\n\n{LEGAL_BOUNDARY}\n\n"
        "This policy does not decide anyone's employment status.\n",
    ),
    (
        "DevSync may provide relevant transaction records and platform evidence through lawful "
        "procedures.\n",
        "DevSync may provide relevant transaction records and platform evidence through lawful "
        f"procedures.\n\n{LEGAL_BOUNDARY}\n",
    ),
    # 3
    (
        "Suggested period: 3 working days.",
        f"Service target: 3 working days. {WORKING_DAYS} Either party may move the case to the "
        "formal stage sooner.",
    ),
    (
        "Suggested response period: 3 working days.",
        "Service target for the response: 3 working days.",
    ),
    (
        "Either party may appeal a decision within 7 calendar days of receiving it.",
        "Either party may appeal a decision within 7 calendar days of receiving it (a service "
        "target). The outcome of the decision waits until this period has passed, both parties "
        "have accepted the decision, or the appeal is decided.",
    ),
    (
        "These proposed timelines are internal service targets, not statutory deadlines",
        "These timelines are internal service targets, not statutory deadlines",
    ),
    (
        "Clients should not reject deliverables solely because they have changed their "
        "preferences after approving the original requirements.\n",
        "Clients should not reject deliverables solely because they have changed their "
        "preferences after approving the original requirements.\n\nThe project agreement sets the "
        "review period, from 2 to 7 days. It is a service target.\n",
    ),
    (
        "5. Avoid requesting unpaid additional work.\n",
        "5. Avoid requesting unpaid additional work.\n\nThe project agreement sets the funding "
        "period, from 1 to 7 days after a milestone can start. It is a service target.\n",
    ),
    # 4
    (
        "The platform must not automatically freeze unrelated funds or make unsupported "
        "assumptions about wrongdoing.",
        "DevSync holds only the disputed milestone's money; it never freezes unrelated funds. It "
        "makes no unsupported assumptions about wrongdoing.",
    ),
    # 5
    (
        "The applicable ownership arrangement must be clearly agreed upon and reviewed for legal "
        "compliance.\n",
        "The applicable ownership arrangement must be clearly agreed upon and reviewed for legal "
        "compliance.\n\nThe project agreement offers these choices:\n\n"
        "- Ownership: the client owns each milestone's deliverables once that milestone is paid, "
        "or the developer keeps ownership and the client gets an exclusive licence on payment.\n"
        "- Source code: included or not included.\n"
        "- Portfolio: the developer may show the work, may show it after the public launch, or "
        "may not show it.\n\n"
        "Tools and components a developer had before the project stay the developer's property.\n",
    ),
    # 6
    (
        "| Account-related dispute | Suspension or restriction of an account |",
        "| Account-related dispute | Suspension or restriction of an account; handled as an "
        "appeal of the sanction (see 10.4) |",
    ),
    # 7
    (
        "Serious threats, fraud, unauthorized access, or major confidentiality violations may "
        "justify stronger immediate protective measures.\n",
        "Serious threats, fraud, unauthorized access, or major confidentiality violations may "
        "justify stronger immediate protective measures.\n\nOn DevSync these are:\n\n"
        "- Informal warning: recorded and explained to the user, and shown to no other user.\n"
        "- Formal warning: recorded and explained to the user.\n"
        "- Restriction: one or more of bidding, publishing projects, messages, reviews and "
        "opening disputes, for at most 90 days.\n"
        "- Suspension: at most 90 days.\n"
        "- Ban: decided by a senior administrator, and final only after its appeal period or its "
        "appeal.\n\n"
        "Every sanction names its reason, the policy sections, its dates and how to appeal. A "
        "formal warning, a restriction, a suspension or a ban can be appealed within 7 calendar "
        "days. A suspended user can still read these policies, export their data, delete their "
        "account, appeal, and take part in a case that is already open about them. A restriction "
        "never stops a report of harassment or threats.\n",
    ),
    # 8
    (
        "Users should be informed about how their information may be used in dispute "
        "investigations.\n",
        "Users should be informed about how their information may be used in dispute "
        "investigations.\n\nOn DevSync:\n\n"
        "- The parties to a case and DevSync's administrators can open its evidence. Each "
        "administrator's access to it is logged.\n"
        "- Statements, notes, evidence copies and files are removed 5 years after a case is "
        "closed. The decision record, the integrity hashes and the audit log stay.\n"
        "- For a lawful request, a senior administrator can export one case. The export needs a "
        "written reason, is logged, and its link works for 1 hour.\n",
    ),
    # 9
    (
        "Previous acceptance records must be preserved.\n",
        "Previous acceptance records must be preserved.\n\nOn DevSync each version has a number, a "
        "publication date and an effective date, and older versions stay readable. A substantial "
        "change is announced to every active user at least 14 days before its effective date. "
        "From that date, users accept the new version before they use the features it affects.\n",
    ),
)

SPLIT_HEADING = re.compile(r"^(#{1,3}) (.+)$")
PART = re.compile(r"^PART (\d+): (.+)$")
NUMBERED = re.compile(r"^(\d+\.\d+) (.+)$")
KEEP_UPPER = {"DEVSYNC": "DevSync"}


def _plain(text: str) -> str:
    return text.replace("**", "").strip()


def _title_case(text: str) -> str:
    """'PURPOSE AND SCOPE' → 'Purpose and scope' (the pages use sentence case)."""
    words = [KEEP_UPPER.get(w, w.lower()) for w in text.split()]
    out = " ".join(words)
    return out[0].upper() + out[1:]


def _cells(line: str) -> list[str]:
    return [_plain(c) for c in line.strip().strip("|").split("|")]


def _blocks(lines: list[str]) -> list[Block]:
    blocks: list[Block] = []
    previous = ""
    for raw in lines:
        line = raw.strip()
        last = blocks[-1] if blocks else None
        if not line or line == "---":
            previous = ""
            continue
        bullet, numbered = re.match(r"^- (.+)$", line), re.match(r"^\d+\. (.+)$", line)
        if bullet or numbered:
            kind = "ul" if bullet else "ol"
            item = _plain((bullet or numbered).group(1))  # type: ignore[union-attr]
            if last and last["type"] == kind and previous == kind:
                last["items"].append(item)
            else:
                blocks.append({"type": kind, "items": [item]})
            previous = kind
        elif line.startswith("|"):
            if set(line) <= set("|-: "):
                continue
            if last and last["type"] == "table" and previous == "table":
                last["rows"].append(_cells(line))
            else:
                blocks.append({"type": "table", "head": _cells(line), "rows": []})
            previous = "table"
        else:
            whole = line.startswith("**") and line.endswith("**")
            blocks.append({"type": "note" if whole else "p", "text": _plain(line)})
            previous = "p"
    return blocks


def rights_policy() -> dict[str, Any]:
    text = DRAFT.read_text(encoding="utf-8")
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(
                f"build-policies: an edit matches {text.count(old)} times: {old[:70]!r}"
            )
        text = text.replace(old, new)
    start = text.index("# PART 1:")
    end = text.index("\n---\n\nTaeen's note with the brief")
    internal = text.index("# PART 15:")
    final = text.index("# FINAL PRINCIPLE")
    body = text[start:internal] + text[final:end]

    sections: list[Section] = [
        {"id": "0", "heading": "About this policy", "blocks": [{"type": "note", "text": HEADER}]}
    ]
    lines: list[str] = []

    def close() -> None:
        if lines:
            sections[-1]["blocks"] += _blocks(lines)
            lines.clear()

    for line in body.splitlines():
        match = SPLIT_HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        close()
        title = match.group(2).strip()
        if part := PART.match(title):
            section_id, heading = part.group(1), _title_case(part.group(2))
        elif numbered := NUMBERED.match(title):
            section_id, heading = numbered.group(1), numbered.group(2)
        else:
            section_id, heading = "final", _title_case(title)
        sections.append({"id": section_id, "heading": heading, "blocks": []})
    close()
    return {
        "kind": "RIGHTS_POLICY",
        "version": 1,
        "title": "Worker & Client Rights, Responsibilities and Dispute Resolution Policy",
        "sections": sections,
    }


def _simple(kind: str, title: str, parts: list[tuple[str, list[str]]]) -> dict[str, Any]:
    return {
        "kind": kind,
        "version": 1,
        "title": title,
        "sections": [
            {"id": str(n), "heading": heading, "blocks": [{"type": "p", "text": t} for t in texts]}
            for n, (heading, texts) in enumerate(parts, start=1)
        ],
    }


def terms() -> dict[str, Any]:
    return _simple(
        "TERMS_OF_USE",
        "Terms of use",
        [
            (
                "Payments are simulated",
                [
                    "DevSync is a university course project. Wallets, escrow and payouts use "
                    "simulated money; no real payment is ever taken or sent."
                ],
            ),
            (
                "One person, one account",
                [
                    "Each account belongs to one real person with a verified phone number. "
                    "Don\u2019t share accounts, create fake ones or post reviews about your own "
                    "work."
                ],
            ),
            (
                "Fair play",
                [
                    "Bids are sealed until teams are formed. Collusion, shill bidding and review "
                    "manipulation are checked automatically and reviewed by an administrator."
                ],
            ),
        ],
    )


def privacy() -> dict[str, Any]:
    return _simple(
        "PRIVACY_NOTICE",
        "Privacy notice",
        [
            (
                "What we collect",
                [
                    "Your name, email, mobile number and the work you do on DevSync: projects, "
                    "bids, tasks, reviews and payment records. We store a hashed version of your "
                    "password, never the password itself."
                ],
            ),
            (
                "Why",
                [
                    "To run the service: verify accounts, form teams, show progress to the people "
                    "on your project, calculate reputation from real work and keep the platform "
                    "safe from fraud."
                ],
            ),
            (
                "Monitoring, not surveillance",
                [
                    "DevSync looks at work evidence such as tasks, check-ins and deliverables. It "
                    "never records your screen, keystrokes or location."
                ],
            ),
            (
                "Your choices",
                [
                    "You can see and sign out of every device in Settings and change your name or "
                    "password at any time. This is a university course project (CSE 3102, "
                    "University of Dhaka); data is used only to run and evaluate it."
                ],
            ),
            (
                "Your information in a dispute",
                [
                    "When a dispute opens, DevSync keeps a copy of the records about it: the "
                    "agreement, submissions, approvals, tasks, check-ins, project messages, "
                    "payments and files. It is used only to decide the case and any appeal.",
                    "The parties to the case and DevSync's administrators can see it. Each "
                    "administrator's access is logged. If you report someone, DevSync doesn't "
                    "tell them who reported them.",
                ],
            ),
            (
                "How long we keep case records",
                [
                    "Statements, notes, evidence copies and files are removed 5 years after a "
                    "case is closed. The decision record, the integrity hashes and the audit log "
                    "stay. If you delete your account, case records stay with your name removed.",
                    "If an account is banned, a one-way code made from its email address and "
                    "phone number is kept so that the ban can't be avoided with a new account.",
                ],
            ),
            (
                "Lawful requests",
                [
                    "If an authority makes a lawful request for a case, a senior administrator "
                    "can export that case. The export needs a written reason and is logged."
                ],
            ),
        ],
    )


FILES = {
    "rights-policy-v1.json": rights_policy,
    "terms-of-use-v1.json": terms,
    "privacy-notice-v1.json": privacy,
}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    for name, build in FILES.items():
        text = json.dumps(build(), ensure_ascii=False, indent=2) + "\n"
        for folder in (DOCS, SEED):
            path = folder / name
            if not check:
                folder.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            elif not path.is_file() or path.read_text(encoding="utf-8") != text:
                print(f"build-policies: {path} differs; run it without --check", file=sys.stderr)
                return 1
    print("build-policies: the policy texts match their sources")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
