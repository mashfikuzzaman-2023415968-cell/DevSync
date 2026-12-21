"""The words a person accepts (policy 13.1 and 13.2; §25.4.2, D369).

The API sends these to the page and hashes them into the acceptance, so the stored hash is of the
text that was on the screen.
"""

from __future__ import annotations

from app.core.canonical import sha256_hex
from app.core.fair_work_types import PolicyKind

ACCEPT_POLICY = (
    "I have read and understood the DevSync Worker & Client Rights, Responsibilities and Dispute "
    "Resolution Policy. I agree to follow the applicable platform rules and understand that "
    "violations may result in warnings, restrictions, suspension, or other appropriate action, "
    "subject to the policy and applicable law. I also accept the Terms of use and have read the "
    "Privacy notice."
)
ACCEPT_ROLE: dict[str, str] = {
    "DEVELOPER": "As a developer, I acknowledge:",
    "CLIENT": "As a client, I acknowledge:",
    "ADMIN": "As an administrator, I acknowledge:",
}
# role -> (key stored with the acceptance, the item shown)
ROLE_ITEMS: dict[str, tuple[tuple[str, str], ...]] = {
    "DEVELOPER": (
        ("delivery", "My delivery responsibilities."),
        ("confidentiality", "My confidentiality obligations."),
        ("payment_rights", "My payment rights and conditions."),
        ("intellectual_property", "My intellectual property obligations."),
    ),
    "CLIENT": (
        ("payment", "My payment responsibilities."),
        ("clear_requirements", "My obligation to provide clear requirements."),
        ("reviewing", "My deliverable review responsibilities."),
        ("revisions_scope", "My revision and scope-change obligations."),
    ),
    "ADMIN": (
        ("evidence_based", "I decide cases on the evidence and the policy."),
        ("conflict_of_interest", "I don't handle a case I have an interest in."),
        ("case_confidentiality", "I keep case data confidential."),
    ),
}

TITLES: dict[PolicyKind, str] = {
    PolicyKind.RIGHTS_POLICY: "Rights and dispute policy",
    PolicyKind.TERMS_OF_USE: "Terms of use",
    PolicyKind.PRIVACY_NOTICE: "Privacy notice",
}
# The page of each document (§25.4.1); `?version=N` shows an older one.
PAGES: dict[PolicyKind, str] = {
    PolicyKind.RIGHTS_POLICY: "/policies/rights",
    PolicyKind.TERMS_OF_USE: "/terms",
    PolicyKind.PRIVACY_NOTICE: "/privacy",
}


def role_keys(role: str) -> list[str]:
    return [key for key, _ in ROLE_ITEMS[role]]


def checkbox_sha256(role: str) -> str:
    """The hash of both boxes as this role sees them."""
    return sha256_hex(
        {
            "policy": ACCEPT_POLICY,
            "role": ACCEPT_ROLE[role],
            "items": [text for _, text in ROLE_ITEMS[role]],
        }
    )
