"""Email hardening (D323; spec §14.12, §17): no text can add a header, and a send error is either
worth repeating or not."""

from __future__ import annotations

import smtplib
from email import message_from_bytes, policy
from typing import Any

import pytest

from app.core.config import get_settings
from app.integrations.email import MAX_SUBJECT_LENGTH, build_message, is_permanent, validate_address

BREAKS = ["\r\n", "\r", "\n", "\x0b", "\x0c", "\x85", "\u2028", "\u2029"]
LINK = "https://localhost/x"


def message(to: str = "nadia@example.com", who: str = "Tanvir", project: str = "Shop") -> Any:
    payload = {"name": "Nadia", "who": who, "project": project, "link": LINK}
    return build_message(get_settings(), to, "mentioned", payload)


@pytest.mark.parametrize("brk", BREAKS)
@pytest.mark.parametrize("field", ["who", "project"])
def test_a_line_break_in_the_subject_never_sends(field: str, brk: str) -> None:
    """The name of a person (`who`) and of a project are in this subject. A break that the control
    character filter removes is harmless; every other one is refused."""
    try:
        msg = message(**{field: f"Tanvir{brk}Bcc: victim@example.com"})
    except ValueError:
        return
    assert brk in ("\x0b", "\x0c")
    assert "Bcc" not in msg
    assert brk not in msg["Subject"]


@pytest.mark.parametrize("brk", [*BREAKS, "%0d%0a", "%0D%0A", "%0a", "\t", " ", "\x00"])
def test_a_line_break_in_an_address_is_refused(brk: str) -> None:
    for address in (f"a@example.com{brk}Bcc:victim@example.com", f"a{brk}b@example.com",
                    f"a@example.com{brk}", f"{brk}a@example.com"):  # fmt: skip
        with pytest.raises(ValueError, match="invalid email address"):
            validate_address(address)


@pytest.mark.parametrize("address", ["a@b@example.com", "a@@example.com", "@example.com", "a@", ""])
def test_one_at_sign_with_something_on_both_sides(address: str) -> None:
    with pytest.raises(ValueError, match="invalid email address"):
        validate_address(address)


def test_percent_encoded_breaks_stay_text_in_a_subject() -> None:
    msg = message(project="Shop%0d%0aBcc: victim@example.com")
    sent = message_from_bytes(bytes(msg), policy=policy.default)
    assert sent["Bcc"] is None
    assert "%0d%0a" in sent["Subject"]


def test_an_over_long_subject_is_cut_and_still_one_header() -> None:
    msg = message(project="নতুন দোকান " * 60)
    assert len(msg["Subject"]) == MAX_SUBJECT_LENGTH
    assert msg["Subject"].endswith("…")
    sent = message_from_bytes(bytes(msg), policy=policy.default)
    assert sorted(sent.keys()) == ["Content-Type", "From", "MIME-Version", "Subject", "To"]
    assert all(len(line) <= 998 for line in bytes(msg).splitlines())


@pytest.mark.parametrize(
    ("error", "permanent"),
    [
        (ValueError("invalid email address"), True),
        (smtplib.SMTPDataError(554, b"rejected"), True),
        (smtplib.SMTPDataError(451, b"later"), False),
        (smtplib.SMTPSenderRefused(550, b"no", "a@example.com"), True),
        (smtplib.SMTPRecipientsRefused({"a@example.com": (550, b"no such user")}), True),
        (smtplib.SMTPRecipientsRefused({"a@example.com": (450, b"greylisted")}), False),
        (smtplib.SMTPRecipientsRefused({}), False),
        (smtplib.SMTPServerDisconnected("gone"), False),
        # The server's settings, not this email: a wrong password must not throw away the queue.
        (smtplib.SMTPAuthenticationError(535, b"bad password"), False),
        (smtplib.SMTPConnectError(554, b"no service"), False),
        (smtplib.SMTPHeloError(550, b"who?"), False),
        (TimeoutError(), False),
        (ConnectionRefusedError(), False),
    ],
)
def test_which_errors_are_permanent(error: Exception, permanent: bool) -> None:
    assert is_permanent(error) is permanent
