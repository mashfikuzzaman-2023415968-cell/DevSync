"""The fixed part of every project agreement (spec §25.5.1), in plain language.

The words are versioned like the policy: an agreement stores the number of the text it was made
with (`standard_terms`), so a later text never changes what people already accepted. To change a
word, add a new version; `tests/unit/test_agreement_terms.py` pins the hash of every version.
These are platform rules, not legal advice (D367).
"""

from __future__ import annotations

from typing import NamedTuple


class Term(NamedTuple):
    key: str
    heading: str
    text: str


CURRENT = 1

STANDARD_TERMS: dict[int, tuple[Term, ...]] = {
    1: (
        Term(
            "responsibilities",
            "Who does what",
            "The developers' duties are in section 3.2 of the rights and dispute policy and the "
            "client's duties in section 4.2, in the policy version named in this agreement.",
        ),
        Term(
            "release",
            "When money is paid",
            "Each milestone is funded before its work starts. Its money is released when the "
            "client approves the work, or automatically when the automatic approval time passes "
            "without an answer.",
        ),
        Term(
            "refunds",
            "Refunds",
            "Money for work that never started goes back to the client. Approved work stays paid. "
            "A disputed milestone is paid or refunded as the dispute decides.",
        ),
        Term(
            "communication",
            "Talking to each other",
            "The project's discussion on DevSync is the channel of record. The team checks in "
            "every week, and questions are answered within the response time above.",
        ),
        Term(
            "own_tools",
            "The developers' own tools",
            "Tools, libraries and code a developer made before this project stay theirs. The "
            "client may use them as part of the delivered work.",
        ),
        Term(
            "third_party",
            "Third-party components",
            "With the last milestone the team lists the third-party components it used and their "
            "licences.",
        ),
        Term(
            "confidentiality",
            "Confidentiality has a limit",
            "Confidentiality never stops anyone from giving evidence to DevSync or from using a "
            "right they have by law.",
        ),
        Term(
            "changes",
            "Changing the work",
            "New work, more time or a new price needs a plan change that the client and the team "
            "lead both approve. Nobody has to do work outside this agreement.",
        ),
        Term(
            "ending",
            "Leaving and ending",
            "The client can cancel under the cancellation rules. A member can leave at any time "
            "and is asked to give the notice above. Approved work is paid and unstarted work is "
            "refunded.",
        ),
        Term(
            "replacement",
            "Replacing a developer",
            "If a developer leaves or is removed after a request, DevSync looks for a "
            "replacement, who accepts this agreement before joining.",
        ),
        Term(
            "disputes",
            "Disagreements",
            "The two sides try to settle a disagreement directly first. After that a DevSync "
            "administrator can investigate and decide, and each side can appeal once. This is a "
            "platform decision, not a court judgment, and it takes away no right you have by law.",
        ),
    ),
}
