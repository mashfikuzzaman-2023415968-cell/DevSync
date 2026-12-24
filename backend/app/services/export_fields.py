"""Which columns your data export contains (D282, D325).

Every column of an exported table is either **allowed** or **left out with a reason**; the export
reads the allowed ones only, and a test fails when a migration adds a column that is in neither
list. So a new private field can't reach anybody's ZIP by being forgotten.

Left out everywhere: secrets, how integrity rules watched you (a person being reviewed must not
learn the signals), who on the admin team decided, and what another screen already hides from you.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

CREDENTIAL = "a secret"
SIGN_IN = "sign-in protection"
WATCH = "an integrity signal or its review"
ADMIN = "which admin decided, or the admin's own note"
BANK = "test content, or what would reveal it"
INTERNAL = "bookkeeping with no meaning outside DevSync"
COUNTED = "shown only as a percentage over several answers, never per review"
STAMPS = "id created_at updated_at"


@dataclass(frozen=True)
class Fields:
    allowed: tuple[str, ...]
    left_out: Mapping[str, str] = field(default_factory=dict)  # column → reason


def _fields(allowed: str, **left_out: str) -> Fields:
    """`reason="column column"` pairs, with the reasons above as constants' names in lower case."""
    reasons = {"credential": CREDENTIAL, "sign_in": SIGN_IN, "watch": WATCH, "admin": ADMIN,
               "bank": BANK, "internal": INTERNAL, "counted": COUNTED}  # fmt: skip
    return Fields(
        tuple(allowed.split()),
        {column: reasons[r] for r, columns in left_out.items() for column in columns.split()},
    )


EXPORTED: dict[str, Fields] = {
    "users": _fields(
        f"email phone_e164 role status display_name email_verified_at phone_verified_at "
        f"payment_verified_at last_login_at deleted_at admin_senior {STAMPS}",
        credential="password_hash",
        sign_in="failed_login_count first_failed_login_at locked_until",
    ),
    "developer_profiles": _fields(
        f"user_id headline bio hours_per_week github_username timezone visibility "
        f"search_preferences version {STAMPS}"
    ),
    "client_profiles": _fields(f"user_id organization description website version {STAMPS}"),
    "developer_skills": _fields(f"user_id skill_id self_level {STAMPS}"),
    "portfolio_items": _fields(f"user_id title description url skill_ids position {STAMPS}"),
    "certificates": _fields(
        f"user_id title issuer file_id status reviewed_at reason {STAMPS}", admin="reviewed_by"
    ),
    "external_reviews": _fields(
        f"developer_id source rating_norm project_date evidence_file_id status reviewed_at reason "
        f"{STAMPS}",
        admin="reviewed_by",
    ),
    "skill_evidence": _fields(
        f"user_id skill_id source score attempt_id coding_attempt_id at blueprint_id passed "
        f"valid_until voided_at {STAMPS}",
        admin="void_reason",
    ),
    "test_attempts": _fields(
        f"kind test_id blueprint_id user_id started_at deadline_at submitted_at score scored "
        f"context_project_id context_slot_id consent_at rules_version leave_limit validity_days "
        f"breakdown overall_bp passed extra_time_seconds {STAMPS}",
        credential="attempt_token_hash retired_token_hashes",
        bank="question_ids answers seed current_index answers_locked reused_seen",
        watch="focus_leaves focus_events last_focus_seq last_heartbeat_at connection_gaps "
        "terminated_reason flagged admin_reviewed_at",
        admin="admin_reviewed_by",
    ),
    "coding_attempts": _fields(
        f"challenge_id skill_id user_id session_id scored status source stdin sample_results "
        f"compile_output passed total score started_at submitted_at judged_at voided_at "
        f"deadline_at extra_time_seconds consent_at rules_version {STAMPS}",
        credential="attempt_token_hash retired_token_hashes",
        bank="hidden_results",
        watch="focus_leaves focus_events last_focus_seq last_heartbeat_at connection_gaps "
        "offline_seconds paste_blocked large_inserts terminated_reason flagged admin_reviewed_at",
        admin="admin_reviewed_by void_reason",
        internal="error_code claimed_at",
    ),
    "coding_attempt_snapshots": _fields("id attempt_id seq at source"),
    "github_stats": _fields(
        "id project_id developer_id merged_prs opened_prs reviews_given active_days commits "
        "synced_at"
    ),
    "bids": _fields(
        f"project_id developer_id slot_id price_paisa days_needed proposal expected_contribution "
        f"portfolio_item_ids hours_per_week_committed status evaluated_at version "
        f"assessment_evidence_id agreement_version {STAMPS}",
        # The bid's page gives the reasons a developer may know; the raw list has the others too.
        watch="network_hash ineligible_reasons",
    ),
    "projects": _fields(
        f"client_id title summary description requirements budget_paisa bonus_pool_paisa "
        f"deadline_days start_date bidding_deadline team_size status cancel_reason cancelled_at "
        f"on_hold_since completed_at review_window_opens_at review_window_closes_at "
        f"reviews_revealed_at repo_url bidding_extensions version min_performance min_competency "
        f"client_provides ip_ownership source_code_included portfolio_use confidentiality "
        f"confidentiality_notes return_or_delete_on_end extra_terms review_days funding_days "
        f"response_hours notice_days platform_fee_bp {STAMPS}",
        internal="settings_version current_baseline_id search_vector",
    ),
    "team_members": _fields(
        f"team_id developer_id bid_id slot_id price_paisa days_needed is_lead status joined_at "
        f"left_at left_reason lead_declined_at {STAMPS}"
    ),
    "availability_reservations": _fields(
        f"developer_id project_id hours_per_week from_date to_date status {STAMPS}"
    ),
    "tasks": _fields(
        f"project_id milestone_id title description assignee_id status deadline estimate_hours "
        f"difficulty position progress_pct last_activity_at created_by version {STAMPS}"
    ),
    "comments": _fields(
        f"project_id target_type target_id author_id body mentions reply_to_id edited_at "
        f"deleted_at version {STAMPS}"
    ),
    "discussion_posts": _fields(
        f"project_id thread_id author_id body mentions reply_to_id edited_at deleted_at version "
        f"{STAMPS}"
    ),
    "milestone_submissions": _fields(
        f"project_id milestone_id round submitted_by description evidence_ids decision rating "
        f"reason comment submitted_at auto_approve_at decided_at decided_by auto unmet_criteria "
        f"third_party_components {STAMPS}",
        internal="warned_at",
    ),
    "reviews": _fields(
        f"project_id reviewer_id reviewee_id kind scores scores_version overall comment visibility "
        f"status {STAMPS}",
        watch="weight flags",
        admin="comment_hidden comment_hidden_reason comment_hidden_at comment_hidden_by",
        counted="would_work_again",
    ),
    "disputes": _fields(
        f"project_id milestone_id review_id contest_id opened_by respondent_id subject_user_id "
        f"category origin blocking contest_filed claim requested_outcome status evidence_deadline "
        f"outcome decision_reason resolved_at withdrawn_at events file_ids requested_text task_id "
        f"linked_dispute_id stage_deadline held_until closed_at {STAMPS}",
        # What a held decision will do is on the case's page, in the decision itself.
        admin="decided_by assigned_to assigned_at senior_review closed_by closing_note",
        internal="process_version held_outcome sha256",
    ),
    "dispute_statements": _fields(
        "id dispute_id author_id kind body refs file_ids created_at purged_at", internal="sha256"
    ),
    # Phase 14 (§25.9, D439): what you accepted, proposed, offered, appealed and reported, and
    # the sanctions given to you. A report's target is yours to know; the admin's note is not.
    "policy_acceptances": _fields(
        "id user_id document_id kind version role accepted_at role_ack_keys",
        internal="checkbox_text_sha256",
    ),
    "agreement_acceptances": _fields("id agreement_id user_id role accepted_at"),
    "decision_acceptances": _fields("id decision_id user_id accepted_at"),
    "plan_change_requests": _fields(
        f"project_id proposed_by changes status kind milestone_id description added_deliverables "
        f"added_criteria extra_days extra_paisa respond_by responded_by responded_at "
        f"response_note agreement_version {STAMPS}"
    ),
    "settlement_offers": _fields(
        "id dispute_id offered_by outcome message status responded_at created_at",
        internal="preview_hash sha256",
    ),
    "appeals": _fields(
        "id subject dispute_id decision_id sanction_id appellant_id parts grounds "
        "overlooked_evidence procedural_issue file_ids status result result_reason decided_at "
        "created_at",
        admin="reviewer_id",
        internal="decision_id_out sha256",
    ),
    "user_sanctions": _fields(
        "id user_id kind scopes starts_at ends_at reason policy_sections factors source "
        "protective status final_at lifted_reason created_at",
        admin="decided_by",
        internal="source_id",
    ),
    "review_responses": _fields(
        "id review_id author_id body status created_at", admin="hidden_by hidden_reason hidden_at"
    ),
    "reports": _fields(
        "id reporter_id target_type target_id target_user_id category description file_ids "
        "status action created_at handled_at",
        admin="handled_by outcome_note",
        internal="action_ref",
    ),
    "notifications": _fields(f"user_id type title body link_path read_at {STAMPS}"),
    "notification_preferences": _fields(f"user_id type in_app email {STAMPS}"),
    "reputation_snapshots": _fields(
        f"developer_id omega x xm beta mu t c p completed_projects distinct_clients "
        f"settings_version simulated {STAMPS}"
    ),
    "reputation_history": _fields(
        f"developer_id source project_id project_label client_key domain t_days deadline_days "
        f"gamma_comm gamma_team internal_slots external_slots completed_at {STAMPS}",
        internal="sim_version inputs_revision",
    ),
    "sessions": _fields(
        "id user_id ip user_agent created_at last_seen_at rotated_at expires_at revoked_at",
        credential="token_hash csrf_secret",
        sign_in="totp_verified step_up_until",
    ),
    "files": _fields(
        f"owner_id kind original_name mime_type size_bytes width height scan_status attached_at "
        f"deleted_at project_id {STAMPS}",
        credential="storage_key",
        internal="sha256",
    ),
}
