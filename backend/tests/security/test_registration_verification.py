"""Registration, phone OTP and email verification (spec §14.4, §16.4 Auth)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from app.core import clock
from tests.helpers import POLICY_VERSIONS, STRONG_PASSWORD, Api, unique_email, unique_phone

pytestmark = [pytest.mark.security, pytest.mark.api]

BOT_OK = {"captcha": "test-bypass"}


def register(api: Api, email_value: str, phone_value: str, **overrides: object) -> object:
    body: dict[str, object] = {
        "display_name": "Nadia Rahman",
        "email": email_value,
        "phone": phone_value,
        "password": STRONG_PASSWORD,
        "role": "DEVELOPER",
        "accept_policy": True,
        "accept_role": True,
        "policy_versions": POLICY_VERSIONS,
        "captcha": "test-bypass",
    }
    body.update(overrides)
    return api.post("/api/v1/auth/register", json=body)


def otp_for(api: Api, phone: str) -> str:
    message = api.get("/api/v1/__test__/sms", params={"phone": phone}).json()["message"]
    assert message, "no SMS recorded"
    return str(message).rsplit(" ", 1)[-1]


def email_token(api: Api, email: str, template: str = "verify_email") -> str:
    link = api.get(
        "/api/v1/__test__/email-link", params={"to": email, "template": template}
    ).json()["link"]
    assert link
    return parse_qs(urlparse(link).query)["token"][0]


def test_full_registration_and_verification(api: Api) -> None:
    email, phone = unique_email(), unique_phone()
    r = register(api, email, phone)
    assert r.status_code == 202
    assert r.json() == {"message": "Check your email and phone to verify your account."}

    login = api.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD})
    assert login.status_code == 200
    assert login.json()["redirect_to"] == "/verify"  # PENDING users go to verification
    me = api.get("/api/v1/me").json()
    assert me["status"] == "PENDING"
    assert (me["email_verified"], me["phone_verified"]) == (False, False)

    # PENDING users can't use the rest of the account yet.
    assert api.patch("/api/v1/me", json={"display_name": "N"}).status_code == 403

    assert (
        api.post("/api/v1/auth/otp/verify", json={"code": otp_for(api, phone)}).status_code == 204
    )
    assert (
        api.post("/api/v1/auth/email/verify", json={"token": email_token(api, email)}).status_code
        == 204
    )
    me = api.get("/api/v1/me").json()
    assert me["status"] == "ACTIVE"
    # The same session can now use active-only actions without signing in again.
    assert api.patch("/api/v1/me", json={"display_name": "Nadia R."}).status_code == 200
    assert me["email_verified"]
    assert me["phone_verified"]
    assert "password_hash" not in me


def test_duplicate_registration_is_uniform_and_notifies_owner(api: Api) -> None:
    email, phone = unique_email(), unique_phone()
    first = register(api, email, phone)
    second = register(api, email, unique_phone())
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    link = api.get(
        "/api/v1/__test__/email-link", params={"to": email, "template": "account_exists"}
    ).json()["link"]
    assert link
    assert link.endswith("/login")


def test_duplicate_phone_is_uniform(api: Api) -> None:
    phone = unique_phone()
    assert register(api, unique_email(), phone).status_code == 202
    assert register(api, unique_email(), phone).status_code == 202


@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"password": "short"}, "password"),
        ({"password": "password1234"}, "password"),
        ({"phone": "+88012345"}, "phone"),  # too short for a Bangladeshi mobile
        ({"phone": "+8802123456789"}, "phone"),  # a Dhaka landline: no SMS
        ({"phone": "12345"}, "phone"),
        ({"email": "not-an-email"}, "email"),
        ({"role": "ADMIN"}, "role"),
        ({"accept_policy": False}, "accept_policy"),
        ({"accept_role": False}, "accept_role"),
        ({"accept_terms": True}, "accept_terms"),  # the old field is gone (§25.4.2)
        ({"policy_versions": {"RIGHTS_POLICY": 1}}, "policy_versions.TERMS_OF_USE"),
        ({"display_name": ""}, "display_name"),
    ],
)
def test_registration_validation(api: Api, override: dict[str, object], field: str) -> None:
    r = register(api, unique_email(), unique_phone(), **override)
    assert r.status_code == 422
    assert field in r.json()["error"]["fields"]


def test_validation_messages_read_without_the_library_prefix(api: Api) -> None:
    r = register(api, unique_email(), "12345")
    message = r.json()["error"]["fields"]["phone"]
    assert not message.startswith("Value error")
    assert message.startswith("Use international format")


@pytest.mark.parametrize(
    "written",
    [
        lambda local: "+880" + local,  # the form's "+880" prefill, then the usual local number
        lambda local: local,  # just the local number
        lambda local: "+88 " + local[:5] + "-" + local[5:],
    ],
)
def test_the_usual_ways_of_writing_a_bangladeshi_mobile_reach_it(
    api: Api, written: Callable[[str], str]
) -> None:
    phone = unique_phone()  # +8801XXXXXXXXX
    local = "0" + phone[4:]  # 01XXXXXXXXX
    r = register(api, unique_email(), written(local))
    assert r.status_code == 202, r.text
    assert otp_for(api, phone)  # the code went to the real number


@pytest.mark.parametrize("field", ["status", "email_verified_at", "role_admin", "id"])
def test_mass_assignment_is_rejected(api: Api, field: str) -> None:
    r = register(api, unique_email(), unique_phone(), **{field: "ACTIVE"})
    assert r.status_code == 422


@pytest.mark.parametrize(
    "bot",
    [{"captcha": None}, {"captcha": "forged"}, {"website": "http://spam"}, {"captcha": ""}],
)
def test_registration_requires_captcha_and_empty_honeypot(api: Api, bot: dict[str, object]) -> None:
    r = register(api, unique_email(), unique_phone(), **bot)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CAPTCHA_FAILED"


def _pending_user(api: Api) -> tuple[str, str]:
    email, phone = unique_email(), unique_phone()
    assert register(api, email, phone).status_code == 202
    assert (
        api.post(
            "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
        ).status_code
        == 200
    )
    return email, phone


def test_otp_attempt_limit(api: Api) -> None:
    _email, phone = _pending_user(api)
    code = otp_for(api, phone)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert api.post("/api/v1/auth/otp/verify", json={"code": wrong}).status_code == 400
    # After 5 wrong attempts even the right code is refused.
    assert api.post("/api/v1/auth/otp/verify", json={"code": code}).status_code in {400, 429}


def test_otp_expiry(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    _email, phone = _pending_user(api)
    code = otp_for(api, phone)
    later = clock.FrozenClock(clock.get_clock().now() + timedelta(minutes=6))
    monkeypatch.setattr(clock, "_clock", later)
    r = api.post("/api/v1/auth/otp/verify", json={"code": code})
    assert r.status_code in {400, 401}  # expired code (or idle session) is refused


def test_otp_resend_cooldown(api: Api) -> None:
    _pending_user(api)
    # A code was just sent at registration.
    assert api.post("/api/v1/auth/otp/send", json=BOT_OK).status_code == 429
    r = api.post("/api/v1/auth/otp/send", json=BOT_OK)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1


def test_already_verified_is_409(api: Api) -> None:
    user = api.sign_in_as("DEVELOPER")
    assert user.user_id
    assert api.post("/api/v1/auth/otp/verify", json={"code": "123456"}).status_code == 409
    assert api.post("/api/v1/auth/email/resend", json=BOT_OK).status_code == 409


def test_email_token_single_use_and_invalid(api: Api) -> None:
    email, _phone = _pending_user(api)
    token = email_token(api, email)
    assert api.post("/api/v1/auth/email/verify", json={"token": token}).status_code == 204
    assert api.post("/api/v1/auth/email/verify", json={"token": token}).status_code == 400
    assert api.post("/api/v1/auth/email/verify", json={"token": "x" * 43}).status_code == 400


def test_resend_invalidates_previous_link(api: Api) -> None:
    email, _phone = _pending_user(api)
    old = email_token(api, email)
    assert api.post("/api/v1/auth/email/resend", json=BOT_OK).status_code == 204
    new = email_token(api, email)
    assert old != new
    assert api.post("/api/v1/auth/email/verify", json={"token": old}).status_code == 400
    assert api.post("/api/v1/auth/email/verify", json={"token": new}).status_code == 204


def test_registration_rate_limit(api: Api) -> None:
    statuses = [register(api, unique_email(), unique_phone()).status_code for _ in range(6)]
    assert statuses[:5] == [202] * 5
    assert statuses[5] == 429


@pytest.mark.parametrize("path", ["/api/v1/auth/otp/send", "/api/v1/auth/email/resend"])
def test_resends_require_the_bot_check(
    api: Api, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OTP resend and email-verification resend are CAPTCHA-protected (spec §14.16)."""
    email, phone = _pending_user(api)
    # Past the 60 s OTP cooldown, so only the bot check can refuse.
    later = clock.FrozenClock(clock.get_clock().now() + timedelta(minutes=2))
    monkeypatch.setattr(clock, "_clock", later)
    before_sms = api.get("/api/v1/__test__/sms", params={"phone": phone}).json()["message"]
    before_link = email_token(api, email)

    def send(**kw: Any) -> Any:
        api.get("/api/v1/__test__/ratelimits/reset")  # 1 send a minute: isolate each case
        return api.post(path, **kw)

    refused = [
        send(),  # no body at all
        send(json={}),  # no solution
        send(json={"captcha": "not-a-solution"}),  # wrong or tampered
        send(json={"captcha": "x" * 4097}),  # over the bound
        send(json={"captcha": "test-bypass", "website": "https://spam.example"}),  # honeypot
        send(json={"captcha": "test-bypass", "started_at_ms": int(time.time() * 1000)}),  # fast
        send(json={"captcha": "test-bypass", "role": "ADMIN"}),  # unknown field
    ]
    assert [r.status_code for r in refused] == [422, 403, 403, 422, 403, 403, 422]
    for r in (refused[1], refused[2], refused[4], refused[5]):
        assert r.json()["error"]["code"] == "CAPTCHA_FAILED"
    # The refused requests sent nothing.
    assert api.get("/api/v1/__test__/sms", params={"phone": phone}).json()["message"] == (
        before_sms
    )
    assert email_token(api, email) == before_link
    assert send(json=BOT_OK).status_code == 204


def test_resends_need_a_session(api: Api) -> None:
    for path in ("/api/v1/auth/otp/send", "/api/v1/auth/email/resend"):
        assert api.post(path, json=BOT_OK).status_code == 401
