"""Transactional email: templates, outbox enqueue, SMTP delivery (spec §12, §14.7, §15.6).

Emails are written to `email_outbox` (by `app.services.outbox`) in the same
transaction as the business change and delivered by the `email.send` job.
Templates are plain Python strings: every value is HTML-escaped for the HTML
part and stripped of control characters for both parts; headers are validated
so user input can never inject extra headers.
"""

from __future__ import annotations

import html
import re
import smtplib
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from string import Template
from typing import Any

from app.core.config import Settings

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Everything some mail or text library treats as a line break (D323), written or percent-encoded.
_LINE_BREAK = re.compile(r"[\r\n\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
_ADDRESS_UNSAFE = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u2028\u2029]|%0[ad]", re.IGNORECASE)
SMTP_TIMEOUT_SECONDS = 10
PERMANENT_FROM = 500  # an SMTP 5xx reply
MAX_ADDRESS_LENGTH = 254
MAX_SUBJECT_LENGTH = 200  # one `$project` name may be long; the body still has all of it


@dataclass(frozen=True)
class EmailTemplate:
    """Subject and bodies with `$placeholders`."""

    subject: str
    text: str
    html: str


TEMPLATES: dict[str, EmailTemplate] = {
    "verify_email": EmailTemplate(
        subject="Verify your DevSync email",
        text="Hi $name,\n\nConfirm your email address: $link\n\nThe link expires in 24 hours.",
        html='<p>Hi $name,</p><p><a href="$link">Confirm your email address</a></p>'
        "<p>The link expires in 24 hours.</p>",
    ),
    "reset_password": EmailTemplate(
        subject="Reset your DevSync password",
        text="Hi $name,\n\nChoose a new password: $link\n\nThe link expires in 30 minutes. "
        "If you didn't ask for this, you can ignore this email.",
        html='<p>Hi $name,</p><p><a href="$link">Choose a new password</a></p>'
        "<p>The link expires in 30 minutes. If you didn't ask for this, ignore this email.</p>",
    ),
    "account_exists": EmailTemplate(
        subject="Someone tried to register with your email",
        text="Hi $name,\n\nSomeone tried to create a DevSync account with this email. "
        "If it was you, sign in instead: $link",
        html="<p>Hi $name,</p><p>Someone tried to create a DevSync account with this email. "
        'If it was you, <a href="$link">sign in instead</a>.</p>',
    ),
    "account_locked": EmailTemplate(
        subject="Your DevSync account is temporarily locked",
        text="Hi $name,\n\nAfter several failed sign-in attempts your account is locked for "
        "$minutes minutes. If this wasn't you, reset your password: $link",
        html="<p>Hi $name,</p><p>After several failed sign-in attempts your account is locked "
        'for $minutes minutes. If this wasn\'t you, <a href="$link">reset your password</a>.</p>',
    ),
    # Phase 12 (D275): account emails, always sent; a suspended person can't sign in to read
    # a notification.
    "account_suspended": EmailTemplate(
        subject="Your DevSync account is suspended",
        text="Hi $name,\n\nAn administrator suspended your DevSync account, so you can't sign "
        "in for now. The reason given: $reason",
        html="<p>Hi $name,</p><p>An administrator suspended your DevSync account, so you can't "
        "sign in for now.</p><p>The reason given: $reason</p>",
    ),
    "account_restored": EmailTemplate(
        subject="Your DevSync account is active again",
        text="Hi $name,\n\nAn administrator restored your DevSync account. You can sign in again.",
        html="<p>Hi $name,</p><p>An administrator restored your DevSync account. You can sign in "
        "again.</p>",
    ),
    "admin_invite": EmailTemplate(
        subject="You're invited to administer DevSync",
        text="Hi $name,\n\nAn administrator added you as a DevSync admin. Set your password "
        "within 24 hours, then set up your authenticator app when you first sign in: $link",
        html="<p>Hi $name,</p><p>An administrator added you as a DevSync admin. Set your "
        "password within 24 hours, then set up your authenticator app when you first sign "
        'in.</p><p><a href="$link">Set your password</a></p>',
    ),
    "new_device": EmailTemplate(
        subject="New sign-in to your DevSync account",
        text="Hi $name,\n\nYour account was signed in to from a new device ($device). "
        "If this wasn't you, sign out all devices and change your password: $link",
        html="<p>Hi $name,</p><p>Your account was signed in to from a new device ($device). "
        'If this wasn\'t you, <a href="$link">secure your account</a>.</p>',
    ),
    "password_changed": EmailTemplate(
        subject="Your DevSync password was changed",
        text="Hi $name,\n\nYour password was changed and other devices were signed out. "
        "If this wasn't you, reset it now: $link",
        html="<p>Hi $name,</p><p>Your password was changed and other devices were signed out. "
        'If this wasn\'t you, <a href="$link">reset it now</a>.</p>',
    ),
    # Bidding (spec §12: "Bidding deadline reached / too few bids" and the daily new-bid digest).
    "bidding_closed": EmailTemplate(
        subject="Bidding closed: ready to form your team",
        text="Hi $name,\n\nBidding for “$project” has closed and you have enough eligible bids. "
        "Start team formation: $link",
        html="<p>Hi $name,</p><p>Bidding for “$project” has closed and you have enough eligible "
        'bids.</p><p><a href="$link">Start team formation</a></p>',
    ),
    "too_few_bids": EmailTemplate(
        subject="Not enough eligible bids yet",
        text="Hi $name,\n\nBidding for “$project” closed without enough eligible bids "
        "($shortfall). You can extend bidding, lower the minimum standards, raise the budget, "
        "reduce the team or cancel for free: $link",
        html="<p>Hi $name,</p><p>Bidding for “$project” closed without enough eligible bids "
        "($shortfall).</p><p>You can extend bidding, lower the minimum standards, raise the "
        'budget, reduce the team or cancel for free.</p><p><a href="$link">See your options</a>'
        "</p>",
    ),
    "new_bids_digest": EmailTemplate(
        subject="New bids on your projects",
        text="Hi $name,\n\nNew sealed bids on $date: $summary.\n\nReview them: $link",
        html="<p>Hi $name,</p><p>New sealed bids on $date: $summary.</p>"
        '<p><a href="$link">Review them</a></p>',
    ),
    # Phase 8 (§12): the invitee, the team. Only the recipient's own project facts; never other
    # members' prices or anyone's private data.
    "invitation_selected": EmailTemplate(
        subject="You were selected for “$project”",
        text="Hi $name,\n\nThe client chose you for the $role role on “$project”. Accept or "
        "decline by $expires (Asia/Dhaka); after that the invitation expires.\n\n$link",
        html="<p>Hi $name,</p><p>The client chose you for the $role role on “$project”.</p>"
        "<p>Accept or decline by $expires (Asia/Dhaka); after that the invitation expires.</p>"
        '<p><a href="$link">Answer the invitation</a></p>',
    ),
    "invitation_replacement": EmailTemplate(
        subject="You were selected as a replacement for “$project”",
        text="Hi $name,\n\nA place opened in the team for “$project” and the client chose you "
        "for the $role role. Accept or decline by $expires (Asia/Dhaka).\n\n$link",
        html="<p>Hi $name,</p><p>A place opened in the team for “$project” and the client chose "
        "you for the $role role.</p><p>Accept or decline by $expires (Asia/Dhaka).</p>"
        '<p><a href="$link">Answer the invitation</a></p>',
    ),
    "project_started": EmailTemplate(
        subject="“$project” has started",
        text="Hi $name,\n\n“$project” has started. The team workspace is open: $link",
        html="<p>Hi $name,</p><p>“$project” has started. The team workspace is open.</p>"
        '<p><a href="$link">Open the workspace</a></p>',
    ),
    "team_lead": EmailTemplate(
        subject="You are the team lead for “$project”",
        text="Hi $name,\n\nThe client chose you as the team lead for “$project”. You can "
        "decline the lead role (not the team) from the project: $link",
        html="<p>Hi $name,</p><p>The client chose you as the team lead for “$project”. You can "
        'decline the lead role (not the team) from the project.</p><p><a href="$link">Open '
        "the project</a></p>",
    ),
    "lead_changed": EmailTemplate(
        subject="New team lead for “$project”",
        text="Hi $name,\n\n$lead is now the team lead for “$project”.\n\n$link",
        html="<p>Hi $name,</p><p>$lead is now the team lead for “$project”.</p>"
        '<p><a href="$link">Open the project</a></p>',
    ),
    # Phase 9 (§12): mentions (opt-in, D153), the weekly check-in reminder and CRITICAL risks.
    # No message text is quoted: the email only says where to look.
    "mentioned": EmailTemplate(
        subject="$who mentioned you in “$project”",
        text="Hi $name,\n\n$who mentioned you in “$project”. Open the conversation to reply: $link",
        html="<p>Hi $name,</p><p>$who mentioned you in “$project”.</p>"
        '<p><a href="$link">Open the conversation</a></p>',
    ),
    "checkin_reminder": EmailTemplate(
        subject="Your weekly check-in for “$project”",
        text="Hi $name,\n\nPost this week's check-in for “$project” by Tuesday night "
        "(Asia/Dhaka): what you finished, what's next and anything in your way.\n\n$link",
        html="<p>Hi $name,</p><p>Post this week's check-in for “$project” by Tuesday night "
        "(Asia/Dhaka): what you finished, what's next and anything in your way.</p>"
        '<p><a href="$link">Check in</a></p>',
    ),
    "risk_critical": EmailTemplate(
        subject="A critical risk opened on “$project”",
        text="Hi $name,\n\nA critical risk opened on “$project”: $risk\n\nSee what to do: $link",
        html="<p>Hi $name,</p><p>A critical risk opened on “$project”: $risk</p>"
        '<p><a href="$link">See what to do</a></p>',
    ),
    "milestone_submitted": EmailTemplate(
        subject="“$milestone” is ready for your review",
        text="Hi $name,\n\nThe team submitted “$milestone” on “$project”. Review it before "
        "$deadline, or it is approved automatically: $link",
        html="<p>Hi $name,</p><p>The team submitted “$milestone” on “$project”. Review it before "
        "$deadline, or it is approved automatically.</p>"
        '<p><a href="$link">Review the milestone</a></p>',
    ),
    "auto_approval_soon": EmailTemplate(
        subject="“$milestone” approves itself on $deadline",
        text="Hi $name,\n\n“$milestone” on “$project” is approved automatically on $deadline "
        "unless you review it first: $link",
        html="<p>Hi $name,</p><p>“$milestone” on “$project” is approved automatically on "
        '$deadline unless you review it first.</p><p><a href="$link">Review the milestone</a></p>',
    ),
    "milestone_decision": EmailTemplate(
        subject="$headline: “$milestone”",
        text="Hi $name,\n\n$headline on “$milestone” of “$project”. $detail\n\nOpen it: $link",
        html="<p>Hi $name,</p><p>$headline on “$milestone” of “$project”. $detail</p>"
        '<p><a href="$link">Open the milestone</a></p>',
    ),
    "payment_member": EmailTemplate(
        subject="You were paid $amount for “$milestone”",
        text="Hi $name,\n\nYou were paid $amount for “$milestone” on “$project”. $detail\n\n"
        "See your earnings: $link",
        html="<p>Hi $name,</p><p>You were paid $amount for “$milestone” on “$project”. "
        '$detail</p><p><a href="$link">See your earnings</a></p>',
    ),
    "payments_client": EmailTemplate(
        subject="Payment released for “$milestone”",
        text="Hi $name,\n\nThe team was paid $paid for “$milestone” on “$project”. $detail\n\n"
        "See the payments: $link",
        html="<p>Hi $name,</p><p>The team was paid $paid for “$milestone” on “$project”. "
        '$detail</p><p><a href="$link">See the payments</a></p>',
    ),
    "dispute_statement": EmailTemplate(
        subject="A new statement in the dispute on “$project”",
        text="Hi $name,\n\nThe other side added a statement to the dispute on “$project”. "
        "Read it and answer before the evidence window closes: $link",
        html="<p>Hi $name,</p><p>The other side added a statement to the dispute on “$project”. "
        "Read it and answer before the evidence window closes.</p>"
        '<p><a href="$link">Open the dispute</a></p>',
    ),
    "dispute_resolved": EmailTemplate(
        subject="The dispute on “$project” was decided",
        text="Hi $name,\n\nAn admin decided the dispute on “$project”. The decision and its "
        "reason: $link",
        html="<p>Hi $name,</p><p>An admin decided the dispute on “$project”.</p>"
        '<p><a href="$link">Read the decision and its reason</a></p>',
    ),
    "policy_updated": EmailTemplate(
        subject="Updated policy: review and accept by $date",
        text="Hi $name,\n\n$policy has a new version. What changed: $summary\n\n"
        "Read it and accept it by $date: $link",
        html="<p>Hi $name,</p><p>$policy has a new version.</p><p>What changed: $summary</p>"
        '<p><a href="$link">Read it and accept it</a> by $date.</p>',
    ),
    "agreement_changed": EmailTemplate(
        subject="The agreement for “$project” changed",
        text="Hi $name,\n\nThe agreement for “$project” changed. Read version $version: $link",
        html="<p>Hi $name,</p><p>The agreement for “$project” changed.</p>"
        '<p><a href="$link">Read version $version</a></p>',
    ),
    "plan_change": EmailTemplate(
        subject="A plan change for “$project”",
        text="Hi $name,\n\n$detail\n\nOpen the plan changes: $link",
        html='<p>Hi $name,</p><p>$detail</p><p><a href="$link">Open the plan changes</a></p>',
    ),
    "question_asked": EmailTemplate(
        subject="A question for you in “$project”",
        text="Hi $name,\n\nThere is a question for you in “$project”. Please answer by $due: $link",
        html="<p>Hi $name,</p><p>There is a question for you in “$project”. Please answer by "
        '$due.</p><p><a href="$link">Read and answer it</a></p>',
    ),
    "dispute_update": EmailTemplate(
        subject="$title",
        text="Hi $name,\n\n$detail\n\nOpen the dispute: $link",
        html='<p>Hi $name,</p><p>$detail</p><p><a href="$link">Open the dispute</a></p>',
    ),
    "dispute_opened": EmailTemplate(
        subject="A dispute was opened on “$project”",
        text="Hi $name,\n\nA dispute was opened about “$milestone” on “$project”. The money "
        "for it is on hold until an admin decides: $link",
        html="<p>Hi $name,</p><p>A dispute was opened about “$milestone” on “$project”. The money "
        'for it is on hold until an admin decides.</p><p><a href="$link">Open the project</a></p>',
    ),
}


def _clean(value: Any) -> str:
    return _CONTROL.sub("", str(value))[:500]


def render(template: str, payload: dict[str, Any]) -> tuple[str, str, str]:
    """Return (subject, text, html). Unknown templates raise KeyError."""
    t = TEMPLATES[template]
    clean = {k: _clean(v) for k, v in payload.items()}
    escaped = {k: html.escape(v, quote=True) for k, v in clean.items()}
    return (
        Template(t.subject).safe_substitute(clean),
        Template(t.text).safe_substitute(clean),
        Template(t.html).safe_substitute(escaped),
    )


def validate_address(address: str) -> str:
    """Reject header-injection attempts and malformed addresses."""
    local, _, domain = address.partition("@")
    if (
        not local
        or not domain
        or "@" in domain
        or len(address) > MAX_ADDRESS_LENGTH
        or _ADDRESS_UNSAFE.search(address)
    ):
        raise ValueError("invalid email address")
    return address


def safe_subject(subject: str) -> str:
    """A subject with a line break is refused, never repaired: no DevSync text has one, so it is
    an attempt to add headers. A long one is cut."""
    if _LINE_BREAK.search(subject):
        raise ValueError("invalid email subject")
    if len(subject) > MAX_SUBJECT_LENGTH:
        return subject[: MAX_SUBJECT_LENGTH - 1].rstrip() + "…"
    return subject


def build_message(
    settings: Settings, to: str, template: str, payload: dict[str, Any]
) -> EmailMessage:
    """MIME message with plain-text and HTML parts."""
    subject, text, html_body = render(template, payload)
    msg = EmailMessage()
    msg["From"] = settings.EMAIL_FROM
    local, _, domain = validate_address(to).partition("@")
    msg["To"] = Address(addr_spec=f"{local}@{domain}")
    msg["Subject"] = safe_subject(subject)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    return msg


def is_permanent(error: Exception) -> bool:
    """Whether sending the same email again can't help (D323): the message itself is invalid, or
    the server refused it for good (5xx). A refusal of the connection or of our sign-in is about
    the server's settings, not about this email, so it is retried like a timeout."""
    if isinstance(error, (smtplib.SMTPConnectError, smtplib.SMTPHeloError,
                          smtplib.SMTPAuthenticationError)):  # fmt: skip
        return False
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        codes = [code for code, _message in error.recipients.values()]
        return bool(codes) and all(code >= PERMANENT_FROM for code in codes)
    if isinstance(error, smtplib.SMTPResponseException):
        return error.smtp_code >= PERMANENT_FROM
    return isinstance(error, ValueError)


def send_via_smtp(settings: Settings, message: EmailMessage) -> None:
    """Blocking SMTP send with a timeout (runs inside the RQ worker)."""
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS) as smtp:
        if settings.SMTP_STARTTLS:
            smtp.starttls()
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(message)
