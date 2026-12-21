"""Platform settings validation (spec §6.2, §9.1.2 constraints) and the v1 seed snapshot."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from app.core.errors import SettingsValidationError
from app.schemas.platform_settings import PlatformSettingsValues, default_settings_document
from app.services.platform_settings import validate_settings

pytestmark = pytest.mark.unit

SEED_DIR = Path(__file__).resolve().parents[2] / "alembic" / "seed"
SEED_V1 = SEED_DIR / "platform_settings_v1.json"
SEED_V2 = SEED_DIR / "platform_settings_v2.json"
SEED_V3 = SEED_DIR / "platform_settings_v3.json"
SEED_V4 = SEED_DIR / "platform_settings_v4.json"
SEED_V5 = SEED_DIR / "platform_settings_v5.json"
SEED_V6 = SEED_DIR / "platform_settings_v6.json"
SEED_V7 = SEED_DIR / "platform_settings_v7.json"
SEED = SEED_DIR / "platform_settings_v8.json"


def doc_with(path: str, value: Any) -> dict[str, Any]:
    doc = copy.deepcopy(default_settings_document())
    group, key = path.split(".")
    doc[group][key] = value  # type: ignore[index]
    return doc


def test_defaults_match_spec_table() -> None:
    s = PlatformSettingsValues()
    assert str(s.rep.alpha_comm) == "0.7"
    assert (str(s.rep.kappa_ext), str(s.rep.kappa_int)) == ("0.7", "0.7")
    assert (str(s.rep.alpha_x), str(s.rep.alpha_e)) == ("0.3", "0.3")
    assert (str(s.rep.w_internal), str(s.rep.w_external)) == ("0.8", "0.2")
    assert [str(x) for x in s.rep.g] == ["0.5", "0.25", "0.25"]
    assert s.newcomer.threshold == 3
    assert (str(s.filter.P0), str(s.filter.C0)) == ("0.45", "0.40")
    assert (s.pso.particles, s.pso.max_iter, s.pso.early_stop_iters) == (30, 200, 40)
    assert s.exact.max_candidates == 18
    assert (s.pay.platform_fee_bp, s.pay.bonus_pool_bp, str(s.pay.q_max)) == (500, 1000, "0.25")
    assert s.pay.auto_approve_days == 7
    assert s.algorithm.mode == "devsync"


def test_v1_snapshot_still_validates_with_new_defaults_filled_in() -> None:
    v1 = json.loads(SEED_V1.read_text(encoding="utf-8"))
    assert "ratelimit" not in v1
    assert validate_settings(v1).ratelimit.login[0].limit == 5


def test_v2_snapshot_still_validates_with_new_scopes_filled_in() -> None:
    v2 = json.loads(SEED_V2.read_text(encoding="utf-8"))
    assert "public_stats" not in v2["ratelimit"]
    filled = validate_settings(v2).ratelimit
    assert filled.public_stats[0].limit == 60
    assert [r.limit for r in filled.client_errors] == [10, 50]


def test_seed_snapshot_equals_schema_defaults_and_validates() -> None:
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    assert seed == default_settings_document()
    validate_settings(seed)


def test_v6_snapshot_still_validates_with_the_spike_default_filled_in() -> None:
    """D274: v7 adds `alerts.auto_approval_spike` (default 10, 1–1000)."""
    v6 = json.loads(SEED_V6.read_text(encoding="utf-8"))
    assert "auto_approval_spike" not in v6["alerts"]
    assert validate_settings(v6).alerts.auto_approval_spike == 10


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        (0, False),
        (1, True),
        (1000, True),
        (1001, False),
        ("ten", False),
        (10.5, False),
        ([10], False),
        (None, False),
    ],
)
def test_auto_approval_spike_bounds(value: object, ok: bool) -> None:
    doc = doc_with("alerts.auto_approval_spike", value)
    if ok:
        assert validate_settings(doc).alerts.auto_approval_spike == value
    else:
        with pytest.raises(SettingsValidationError) as exc:
            validate_settings(doc)
        assert "alerts.auto_approval_spike" in exc.value.fields


NEW_IN_V8 = ("agreement", "client", "dispute", "sanction", "policy", "retention", "calendar")


def test_v7_snapshot_still_validates_with_the_phase_14_defaults_filled_in() -> None:
    """D400: v8 only adds groups and keys; nothing v7 set has moved."""
    v7 = json.loads(SEED_V7.read_text(encoding="utf-8"))
    assert not set(NEW_IN_V8) & set(v7)
    filled = validate_settings(v7)
    assert filled.model_dump(mode="json") == default_settings_document()
    assert (filled.dispute.negotiation_working_days, filled.dispute.appeal_days) == (3, 7)
    assert (filled.sanction.max_days, filled.policy.min_notice_days) == (90, 14)
    assert filled.review.response_days == 30


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("agreement.review_days_default", 1),
        ("agreement.review_days_default", 8),
        ("agreement.funding_days_default", 0),
        ("agreement.response_hours_default", 36),
        ("agreement.revisions_default", 6),
        ("agreement.notice_days_default", 8),
        ("client.min_records_for_rate", 0),
        ("client.min_answers_for_wwa", 2),  # fewer than three answers would name the person
        ("dispute.negotiation_working_days", 0),
        ("dispute.appeal_days", 0),
        ("dispute.abandonment_days", 2),
        ("sanction.max_days", 91),
        ("policy.min_notice_days", 13),
        ("retention.case_years", 0),
        ("calendar.holidays", ["2026-02-30"]),
        ("calendar.holidays", ["2026-12-16", "2026-12-16"]),
    ],
)
def test_phase_14_settings_refuse_values_out_of_range(path: str, value: object) -> None:
    with pytest.raises(SettingsValidationError):
        validate_settings(doc_with(path, value))


def test_v3_snapshot_still_validates_with_the_captcha_default_filled_in() -> None:
    v3 = json.loads(SEED_V3.read_text(encoding="utf-8"))
    assert "captcha" not in v3
    assert validate_settings(v3).captcha.max_number == 50_000


def test_v4_snapshot_still_validates_with_the_assessment_defaults_filled_in() -> None:
    v4 = json.loads(SEED_V4.read_text(encoding="utf-8"))
    assert "assessment" not in v4
    assert "assessment_start" not in v4["ratelimit"]
    filled = validate_settings(v4)
    assert filled.assessment.question_count == 12
    assert filled.assessment.difficulty_mix == (4, 5, 3)
    assert filled.ratelimit.assessment_start[0].limit == 10


def test_v5_snapshot_still_validates_with_the_upload_byte_budget_filled_in() -> None:
    v5 = json.loads(SEED_V5.read_text(encoding="utf-8"))
    assert "upload_bytes_per_day" not in v5["ratelimit"]
    assert validate_settings(v5).ratelimit.upload_bytes_per_day == 500 * 1024 * 1024


@pytest.mark.parametrize(
    ("inactive", "repair", "ok"), [(9, 10, True), (10, 10, False), (11, 10, False)]
)
def test_inactive_days_must_stay_below_repair_days(inactive: int, repair: int, ok: bool) -> None:
    doc = copy.deepcopy(default_settings_document())
    doc["alerts"] = {"inactive_days": inactive, "repair_days": repair, "stalled_days": 5}
    if ok:
        assert validate_settings(doc).alerts.inactive_days == inactive
    else:
        with pytest.raises(SettingsValidationError):
            validate_settings(doc)


@pytest.mark.parametrize("value", [1_048_575, 10_737_418_241, 0])
def test_upload_byte_budget_bounds(value: int) -> None:
    with pytest.raises(SettingsValidationError):
        validate_settings(doc_with("ratelimit.upload_bytes_per_day", value))


def test_defaults_serialize_decimals_as_strings() -> None:
    doc = default_settings_document()
    assert doc["pay"]["q_max"] == "0.25"  # type: ignore[index]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("rep.kappa_ext", "0.5"),  # κ must be > 0.5
        ("rep.kappa_int", "0.4"),
        ("rep.alpha_x", "0.5"),  # α_x must be < 0.5
        ("rep.alpha_e", "0.9"),
        ("rep.alpha_comm", "1.1"),
        ("rep.w_internal", "0.7"),  # w_y + w_x must equal 1
        ("rep.g", ["0.5", "0.3", "0.3"]),  # g sums to 1
        ("rep.g", ["1.2", "-0.1", "-0.1"]),
        ("rep.gamma0_base", "0.9"),  # above gamma0_max
        ("filter.P0", "1.5"),
        ("pso.particles", 51),  # bounded per §15.4
        ("pso.max_iter", 401),
        ("pso.bounds", ["1", "-1"]),
        ("exact.max_candidates", 25),
        ("pay.platform_fee_bp", 10_001),
        ("pay.q_max", "0"),
        ("trust.age_weight", "0.5"),  # trust weights sum to 1
        ("algorithm.mode", "matlab"),
        ("ratelimit.login", [{"limit": 0, "window_seconds": 60}]),
        ("ratelimit.sse_concurrent", 0),
        ("captcha.max_number", 999),  # too easy: a bot solves it at once
        ("captcha.max_number", 1_000_001),  # too slow for phones
        ("bidding.min_bids_factor", "-0.1"),
    ],
)
def test_invalid_settings_are_rejected(path: str, value: Any) -> None:
    with pytest.raises(SettingsValidationError) as exc:
        validate_settings(doc_with(path, value))
    assert exc.value.fields


def test_unknown_keys_are_rejected() -> None:
    doc = default_settings_document()
    doc["rep"]["surprise"] = 1  # type: ignore[index]
    with pytest.raises(SettingsValidationError):
        validate_settings(doc)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("rep.kappa_ext", "0.51"),
        ("rep.alpha_x", "0.49"),
        ("captcha.max_number", 1_000),
        ("captcha.max_number", 1_000_000),
    ],
)
def test_boundary_values_just_inside_are_accepted(path: str, value: str) -> None:
    validate_settings(doc_with(path, value))
