"""What a project's agreement needs (§25.5): the texts a client writes before publishing, and
accepting an invitation together with the agreement version on the screen."""

from __future__ import annotations

from typing import Any

from tests.helpers import Api

BASE = "/api/v1"
SCOPE = "A web app where customers order food and pay, and restaurant staff follow every order."
# Added to a milestone's body: one deliverable (d1) and one acceptance criterion (c1).
AGREED: dict[str, Any] = {
    "deliverables": ["The finished screens, deployed for review"],
    "acceptance_criteria": ["Every screen named in the scope works in the review environment."],
}
UNMET = [{"criterion_id": "c1", "explanation": "The totals on the order screen are wrong."}]
NO_COMPONENTS = "No third-party components."


def accept_invitation(api: Api, invitation: dict[str, Any], **headers: str) -> Any:
    """Join as the UI does: with the version the invitation shows."""
    return api.post(
        f"{BASE}/invitations/{invitation['id']}/accept",
        json={"agreement_version": invitation["agreement_version"]},
        headers=headers or None,
    )
