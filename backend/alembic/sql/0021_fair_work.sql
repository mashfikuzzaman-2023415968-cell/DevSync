-- Tables, columns, constraints and indexes of migration 0021 (spec §25.1). Generated once from
-- the models and frozen; `alembic check` compares them.

CREATE TABLE client_reputation_history (
  client_id UUID NOT NULL,
  at TIMESTAMP WITH TIME ZONE NOT NULL,
  display_stars NUMERIC(3, 2),
  completed_projects INTEGER NOT NULL,
  pay_on_time INTEGER NOT NULL,
  pay_late INTEGER NOT NULL,
  open_payment_disputes INTEGER NOT NULL,
  wwa_percent SMALLINT,
  reason_code TEXT NOT NULL,
  reason_text TEXT NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_client_reputation_history_counts_nonneg CHECK (completed_projects >= 0 AND pay_on_time >= 0 AND pay_late >= 0 AND open_payment_disputes >= 0),
  CONSTRAINT ck_client_reputation_history_reason_code_format CHECK (reason_code ~ '^[A-Z_]{3,40}$'),
  CONSTRAINT ck_client_reputation_history_reason_text_len CHECK (char_length(reason_text) BETWEEN 1 AND 200),
  CONSTRAINT ck_client_reputation_history_stars_range CHECK (display_stars BETWEEN 0 AND 5),
  CONSTRAINT ck_client_reputation_history_wwa_range CHECK (wwa_percent BETWEEN 0 AND 100),
  CONSTRAINT pk_client_reputation_history PRIMARY KEY (id)
);

CREATE TABLE policy_documents (
  kind policy_kind NOT NULL,
  version INTEGER NOT NULL,
  title TEXT NOT NULL,
  sections JSONB NOT NULL,
  sha256 TEXT NOT NULL,
  summary_of_changes TEXT DEFAULT '' NOT NULL,
  material BOOLEAN DEFAULT 'true' NOT NULL,
  status TEXT DEFAULT 'DRAFT' NOT NULL,
  published_at TIMESTAMP WITH TIME ZONE,
  effective_at TIMESTAMP WITH TIME ZONE,
  legal_review TEXT DEFAULT 'PENDING' NOT NULL,
  legal_review_note TEXT,
  legal_reviewed_at TIMESTAMP WITH TIME ZONE,
  created_by UUID,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  CONSTRAINT ck_policy_documents_effective_after_publish CHECK (effective_at >= published_at),
  CONSTRAINT ck_policy_documents_legal_review_iff CHECK ((legal_review = 'REVIEWED') = (legal_reviewed_at IS NOT NULL AND legal_review_note IS NOT NULL)),
  CONSTRAINT ck_policy_documents_legal_review_known CHECK (legal_review IN ('PENDING', 'REVIEWED')),
  CONSTRAINT ck_policy_documents_legal_review_note_len CHECK (char_length(legal_review_note) <= 1000),
  CONSTRAINT ck_policy_documents_published_iff CHECK ((status = 'PUBLISHED') = (published_at IS NOT NULL AND effective_at IS NOT NULL)),
  CONSTRAINT ck_policy_documents_sections_array CHECK (jsonb_typeof(sections) = 'array'),
  CONSTRAINT ck_policy_documents_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_policy_documents_status_known CHECK (status IN ('DRAFT', 'PUBLISHED')),
  CONSTRAINT ck_policy_documents_summary_len CHECK (char_length(summary_of_changes) <= 1000),
  CONSTRAINT ck_policy_documents_title_len CHECK (char_length(title) BETWEEN 3 AND 200),
  CONSTRAINT ck_policy_documents_version_positive CHECK (version >= 1),
  CONSTRAINT pk_policy_documents PRIMARY KEY (id),
  CONSTRAINT uq_policy_documents_kind_version UNIQUE (kind, version)
);

CREATE TABLE reports (
  reporter_id UUID NOT NULL,
  target_type TEXT NOT NULL,
  target_id UUID NOT NULL,
  target_user_id UUID NOT NULL,
  category TEXT NOT NULL,
  description TEXT NOT NULL,
  file_ids UUID[] DEFAULT '{}' NOT NULL,
  status report_status DEFAULT 'RECEIVED' NOT NULL,
  handled_by UUID,
  outcome_note TEXT,
  action TEXT,
  action_ref UUID,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  handled_at TIMESTAMP WITH TIME ZONE,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_reports_action_known CHECK (action IN ('HIDE_CONTENT', 'SANCTION', 'MISCONDUCT_CASE', 'NONE')),
  CONSTRAINT ck_reports_category_known CHECK (category IN ('HARASSMENT_OR_THREAT', 'DISCRIMINATION', 'FAKE_PROFILE_OR_HISTORY', 'PAYMENT_MANIPULATION', 'PLAGIARISM', 'UNAUTHORIZED_ACCESS', 'CREDENTIAL_OR_CONFIDENTIAL_SHARING', 'RETALIATORY_REVIEW_OR_FALSE_COMPLAINT', 'RATING_MANIPULATION', 'PAYMENT_CIRCUMVENTION', 'MALICIOUS_CODE', 'IMPERSONATION', 'INVESTIGATION_INTERFERENCE', 'REVIEW_CONTENT', 'OTHER')),
  CONSTRAINT ck_reports_description_len CHECK (char_length(description) BETWEEN 20 AND 2000),
  CONSTRAINT ck_reports_file_ids_max CHECK (cardinality(file_ids) <= 5),
  CONSTRAINT ck_reports_handled_iff CHECK ((status IN ('ACTIONED', 'NO_ACTION')) = (handled_at IS NOT NULL AND handled_by IS NOT NULL AND action IS NOT NULL AND outcome_note IS NOT NULL)),
  CONSTRAINT ck_reports_not_self CHECK (reporter_id <> target_user_id),
  CONSTRAINT ck_reports_outcome_note_len CHECK (char_length(outcome_note) BETWEEN 20 AND 1000),
  CONSTRAINT ck_reports_target_type_known CHECK (target_type IN ('USER', 'REVIEW', 'REVIEW_RESPONSE', 'TASK_COMMENT', 'DISCUSSION_POST', 'DISPUTE_STATEMENT')),
  CONSTRAINT pk_reports PRIMARY KEY (id)
);

CREATE TABLE user_sanctions (
  user_id UUID NOT NULL,
  kind sanction_kind NOT NULL,
  scopes TEXT[] DEFAULT '{}' NOT NULL,
  starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
  ends_at TIMESTAMP WITH TIME ZONE,
  reason TEXT NOT NULL,
  policy_sections TEXT[] NOT NULL,
  factors JSONB NOT NULL,
  source TEXT NOT NULL,
  source_id UUID,
  protective BOOLEAN DEFAULT 'false' NOT NULL,
  decided_by UUID NOT NULL,
  status sanction_status DEFAULT 'ACTIVE' NOT NULL,
  final_at TIMESTAMP WITH TIME ZONE,
  lifted_reason TEXT,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_user_sanctions_ends_iff CHECK ((kind IN ('RESTRICTION', 'SUSPENSION')) = (ends_at IS NOT NULL)),
  CONSTRAINT ck_user_sanctions_ends_range CHECK (ends_at > starts_at AND ends_at <= starts_at + interval '90 days'),
  CONSTRAINT ck_user_sanctions_factors_object CHECK (jsonb_typeof(factors) = 'object'),
  CONSTRAINT ck_user_sanctions_final_iff CHECK ((status = 'FINAL') = (final_at IS NOT NULL)),
  CONSTRAINT ck_user_sanctions_has_policy CHECK (cardinality(policy_sections) BETWEEN 1 AND 50),
  CONSTRAINT ck_user_sanctions_lifted_iff CHECK ((status = 'LIFTED') = (lifted_reason IS NOT NULL)),
  CONSTRAINT ck_user_sanctions_lifted_reason_len CHECK (char_length(lifted_reason) BETWEEN 20 AND 2000),
  CONSTRAINT ck_user_sanctions_only_bans_final CHECK (status <> 'FINAL' OR kind = 'BAN'),
  CONSTRAINT ck_user_sanctions_reason_len CHECK (char_length(reason) BETWEEN 50 AND 2000),
  CONSTRAINT ck_user_sanctions_scopes_iff CHECK ((kind = 'RESTRICTION') = (cardinality(scopes) > 0)),
  CONSTRAINT ck_user_sanctions_scopes_known CHECK (scopes <@ ARRAY['BIDDING', 'PUBLISHING', 'MESSAGING', 'REVIEWING', 'OPENING_CASES']::text[]),
  CONSTRAINT ck_user_sanctions_source_id_iff CHECK ((source = 'DIRECT') = (source_id IS NULL)),
  CONSTRAINT ck_user_sanctions_source_known CHECK (source IN ('DISPUTE', 'REPORT', 'FLAG', 'DIRECT')),
  CONSTRAINT pk_user_sanctions PRIMARY KEY (id)
);

CREATE TABLE banned_identities (
  kind TEXT NOT NULL,
  digest BYTEA NOT NULL,
  sanction_id UUID,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_banned_identities_digest_len CHECK (octet_length(digest) = 32),
  CONSTRAINT ck_banned_identities_kind_known CHECK (kind IN ('EMAIL', 'PHONE')),
  CONSTRAINT pk_banned_identities PRIMARY KEY (id),
  CONSTRAINT uq_banned_identities_digest UNIQUE (kind, digest)
);

CREATE TABLE policy_acceptances (
  user_id UUID NOT NULL,
  document_id UUID NOT NULL,
  kind policy_kind NOT NULL,
  version INTEGER NOT NULL,
  role user_role NOT NULL,
  accepted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  checkbox_text_sha256 TEXT NOT NULL,
  role_ack_keys TEXT[] NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_policy_acceptances_checkbox_sha256_format CHECK (checkbox_text_sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_policy_acceptances_role_ack_count CHECK (cardinality(role_ack_keys) BETWEEN 1 AND 10),
  CONSTRAINT pk_policy_acceptances PRIMARY KEY (id),
  CONSTRAINT uq_policy_acceptances_user_document UNIQUE (user_id, document_id)
);

CREATE TABLE project_agreements (
  project_id UUID NOT NULL,
  version INTEGER NOT NULL,
  terms JSONB NOT NULL,
  sha256 TEXT NOT NULL,
  status TEXT DEFAULT 'PROPOSED' NOT NULL,
  legacy BOOLEAN DEFAULT 'false' NOT NULL,
  reason TEXT,
  policy_document_id UUID NOT NULL,
  created_by UUID,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  accepted_at TIMESTAMP WITH TIME ZONE,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_project_agreements_accepted_has_time CHECK (status <> 'ACCEPTED' OR accepted_at IS NOT NULL),
  CONSTRAINT ck_project_agreements_change_has_reason CHECK (version = 1 OR reason IS NOT NULL),
  CONSTRAINT ck_project_agreements_reason_len CHECK (char_length(reason) BETWEEN 1 AND 500),
  CONSTRAINT ck_project_agreements_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_project_agreements_status_known CHECK (status IN ('PROPOSED', 'ACCEPTED', 'SUPERSEDED')),
  CONSTRAINT ck_project_agreements_terms_object CHECK (jsonb_typeof(terms) = 'object'),
  CONSTRAINT ck_project_agreements_version_positive CHECK (version >= 1),
  CONSTRAINT pk_project_agreements PRIMARY KEY (id),
  CONSTRAINT uq_project_agreements_version UNIQUE (project_id, version)
);

CREATE TABLE agreement_acceptances (
  agreement_id UUID NOT NULL,
  user_id UUID NOT NULL,
  role TEXT NOT NULL,
  accepted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_agreement_acceptances_role_known CHECK (role IN ('CLIENT', 'MEMBER')),
  CONSTRAINT pk_agreement_acceptances PRIMARY KEY (id),
  CONSTRAINT uq_agreement_acceptances_user UNIQUE (agreement_id, user_id)
);

CREATE TABLE review_responses (
  review_id UUID NOT NULL,
  author_id UUID NOT NULL,
  body TEXT NOT NULL,
  status TEXT DEFAULT 'VISIBLE' NOT NULL,
  hidden_reason TEXT,
  hidden_by UUID,
  hidden_at TIMESTAMP WITH TIME ZONE,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_review_responses_body_len CHECK (char_length(body) BETWEEN 20 AND 1000),
  CONSTRAINT ck_review_responses_hidden_iff CHECK ((status = 'HIDDEN_BY_ADMIN') = (hidden_reason IS NOT NULL AND hidden_by IS NOT NULL AND hidden_at IS NOT NULL)),
  CONSTRAINT ck_review_responses_hidden_reason_len CHECK (char_length(hidden_reason) BETWEEN 20 AND 1000),
  CONSTRAINT ck_review_responses_status_known CHECK (status IN ('VISIBLE', 'HIDDEN_BY_ADMIN')),
  CONSTRAINT pk_review_responses PRIMARY KEY (id),
  CONSTRAINT uq_review_responses_review UNIQUE (review_id)
);

CREATE TABLE case_exports (
  dispute_id UUID NOT NULL,
  requested_by UUID NOT NULL,
  reason TEXT NOT NULL,
  job_id UUID,
  file_id UUID,
  expires_at TIMESTAMP WITH TIME ZONE,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_case_exports_reason_len CHECK (char_length(reason) BETWEEN 50 AND 1000),
  CONSTRAINT pk_case_exports PRIMARY KEY (id)
);

CREATE TABLE dispute_assignments (
  dispute_id UUID NOT NULL,
  admin_id UUID NOT NULL,
  action TEXT NOT NULL,
  no_conflict_declared BOOLEAN DEFAULT 'false' NOT NULL,
  reason TEXT,
  at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_dispute_assignments_action_known CHECK (action IN ('CLAIMED', 'ASSIGNED', 'RECUSED', 'RELEASED')),
  CONSTRAINT ck_dispute_assignments_claim_declares CHECK (action <> 'CLAIMED' OR no_conflict_declared),
  CONSTRAINT ck_dispute_assignments_reason_len CHECK (char_length(reason) BETWEEN 1 AND 500),
  CONSTRAINT pk_dispute_assignments PRIMARY KEY (id)
);

CREATE TABLE dispute_decisions (
  dispute_id UUID NOT NULL,
  kind TEXT NOT NULL,
  decided_by UUID NOT NULL,
  template_key TEXT,
  summary TEXT NOT NULL,
  terms_cited TEXT[] DEFAULT '{}' NOT NULL,
  evidence_considered JSONB NOT NULL,
  policy_sections TEXT[] NOT NULL,
  checklist JSONB NOT NULL,
  findings TEXT NOT NULL,
  finding_against TEXT NOT NULL,
  finding_subjects UUID[] DEFAULT '{}' NOT NULL,
  outcome JSONB NOT NULL,
  preview_hash TEXT NOT NULL,
  explanation TEXT NOT NULL,
  appeal_result TEXT,
  sha256 TEXT NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_dispute_decisions_appeal_result_iff CHECK ((kind = 'APPEAL') = (appeal_result IS NOT NULL)),
  CONSTRAINT ck_dispute_decisions_appeal_result_known CHECK (appeal_result IN ('CONFIRMED', 'MODIFIED', 'REVERSED', 'RETURNED')),
  CONSTRAINT ck_dispute_decisions_checklist_object CHECK (jsonb_typeof(checklist) = 'object'),
  CONSTRAINT ck_dispute_decisions_explanation_len CHECK (char_length(explanation) BETWEEN 50 AND 4000),
  CONSTRAINT ck_dispute_decisions_finding_known CHECK (finding_against IN ('CLIENT', 'DEVELOPER', 'BOTH', 'NONE')),
  CONSTRAINT ck_dispute_decisions_findings_len CHECK (char_length(findings) BETWEEN 20 AND 4000),
  CONSTRAINT ck_dispute_decisions_has_evidence CHECK (jsonb_typeof(evidence_considered) = 'array' AND jsonb_array_length(evidence_considered) >= 1),
  CONSTRAINT ck_dispute_decisions_has_policy CHECK (cardinality(policy_sections) BETWEEN 1 AND 50),
  CONSTRAINT ck_dispute_decisions_kind_known CHECK (kind IN ('DECISION', 'APPEAL')),
  CONSTRAINT ck_dispute_decisions_outcome_object CHECK (jsonb_typeof(outcome) = 'object'),
  CONSTRAINT ck_dispute_decisions_preview_hash_len CHECK (char_length(preview_hash) BETWEEN 1 AND 128),
  CONSTRAINT ck_dispute_decisions_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_dispute_decisions_subjects_max CHECK (cardinality(finding_subjects) <= 10),
  CONSTRAINT ck_dispute_decisions_summary_len CHECK (char_length(summary) BETWEEN 20 AND 2000),
  CONSTRAINT ck_dispute_decisions_template_key_format CHECK (template_key ~ '^[a-z0-9_]{1,60}$'),
  CONSTRAINT ck_dispute_decisions_terms_cited_max CHECK (cardinality(terms_cited) <= 50),
  CONSTRAINT pk_dispute_decisions PRIMARY KEY (id)
);

CREATE TABLE dispute_notes (
  dispute_id UUID NOT NULL,
  author_id UUID NOT NULL,
  body TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  purged_at TIMESTAMP WITH TIME ZONE,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_dispute_notes_body_len CHECK (char_length(body) BETWEEN 1 AND 4000),
  CONSTRAINT ck_dispute_notes_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT pk_dispute_notes PRIMARY KEY (id)
);

CREATE TABLE settlement_offers (
  dispute_id UUID NOT NULL,
  offered_by UUID NOT NULL,
  outcome JSONB NOT NULL,
  preview_hash TEXT NOT NULL,
  message TEXT DEFAULT '' NOT NULL,
  status TEXT DEFAULT 'OPEN' NOT NULL,
  responded_at TIMESTAMP WITH TIME ZONE,
  sha256 TEXT NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_settlement_offers_message_len CHECK (char_length(message) <= 1000),
  CONSTRAINT ck_settlement_offers_outcome_object CHECK (jsonb_typeof(outcome) = 'object'),
  CONSTRAINT ck_settlement_offers_preview_hash_len CHECK (char_length(preview_hash) BETWEEN 1 AND 128),
  CONSTRAINT ck_settlement_offers_responded_iff CHECK ((status = 'OPEN') = (responded_at IS NULL)),
  CONSTRAINT ck_settlement_offers_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_settlement_offers_status_known CHECK (status IN ('OPEN', 'ACCEPTED', 'DECLINED', 'WITHDRAWN', 'LAPSED')),
  CONSTRAINT pk_settlement_offers PRIMARY KEY (id)
);

CREATE TABLE appeals (
  subject TEXT NOT NULL,
  dispute_id UUID,
  decision_id UUID,
  sanction_id UUID,
  appellant_id UUID NOT NULL,
  parts TEXT[] NOT NULL,
  grounds TEXT NOT NULL,
  overlooked_evidence TEXT,
  procedural_issue TEXT,
  file_ids UUID[] DEFAULT '{}' NOT NULL,
  status TEXT DEFAULT 'FILED' NOT NULL,
  reviewer_id UUID,
  decision_id_out UUID,
  result TEXT,
  result_reason TEXT,
  decided_at TIMESTAMP WITH TIME ZONE,
  sha256 TEXT NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_appeals_decided_iff CHECK ((status = 'DECIDED') = (result IS NOT NULL AND decided_at IS NOT NULL)),
  CONSTRAINT ck_appeals_file_ids_max CHECK (cardinality(file_ids) <= 10),
  CONSTRAINT ck_appeals_grounds_len CHECK (char_length(grounds) BETWEEN 50 AND 4000),
  CONSTRAINT ck_appeals_has_reviewer CHECK (status NOT IN ('UNDER_REVIEW', 'DECIDED') OR reviewer_id IS NOT NULL),
  CONSTRAINT ck_appeals_overlooked_len CHECK (char_length(overlooked_evidence) <= 2000),
  CONSTRAINT ck_appeals_parts_known CHECK (cardinality(parts) >= 1 AND parts <@ ARRAY['FINDINGS', 'OUTCOME', 'SANCTION', 'PROCEDURE']::text[]),
  CONSTRAINT ck_appeals_procedural_len CHECK (char_length(procedural_issue) <= 2000),
  CONSTRAINT ck_appeals_result_known CHECK (result IN ('CONFIRMED', 'MODIFIED', 'REVERSED', 'RETURNED')),
  CONSTRAINT ck_appeals_result_reason_len CHECK (char_length(result_reason) BETWEEN 50 AND 4000),
  CONSTRAINT ck_appeals_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_appeals_status_known CHECK (status IN ('FILED', 'UNDER_REVIEW', 'DECIDED', 'WITHDRAWN')),
  CONSTRAINT ck_appeals_subject_known CHECK (subject IN ('DECISION', 'SANCTION')),
  CONSTRAINT ck_appeals_subject_target CHECK ((subject = 'DECISION' AND dispute_id IS NOT NULL AND decision_id IS NOT NULL AND sanction_id IS NULL) OR (subject = 'SANCTION' AND sanction_id IS NOT NULL AND dispute_id IS NULL AND decision_id IS NULL)),
  CONSTRAINT pk_appeals PRIMARY KEY (id),
  CONSTRAINT uq_appeals_decision UNIQUE (appellant_id, decision_id),
  CONSTRAINT uq_appeals_sanction UNIQUE (appellant_id, sanction_id)
);

CREATE TABLE decision_acceptances (
  decision_id UUID NOT NULL,
  user_id UUID NOT NULL,
  accepted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT pk_decision_acceptances PRIMARY KEY (id),
  CONSTRAINT uq_decision_acceptances_user UNIQUE (decision_id, user_id)
);

CREATE TABLE dispute_info_requests (
  dispute_id UUID NOT NULL,
  asked_by UUID NOT NULL,
  addressed_to UUID NOT NULL,
  question TEXT NOT NULL,
  due_at TIMESTAMP WITH TIME ZONE NOT NULL,
  answered_statement_id UUID,
  status TEXT DEFAULT 'OPEN' NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  id UUID DEFAULT gen_random_uuid() NOT NULL,
  CONSTRAINT ck_dispute_info_requests_answered_iff CHECK ((status = 'ANSWERED') = (answered_statement_id IS NOT NULL)),
  CONSTRAINT ck_dispute_info_requests_question_len CHECK (char_length(question) BETWEEN 20 AND 1000),
  CONSTRAINT ck_dispute_info_requests_status_known CHECK (status IN ('OPEN', 'ANSWERED', 'LAPSED')),
  CONSTRAINT pk_dispute_info_requests PRIMARY KEY (id)
);

ALTER TABLE client_reputation_history
  ADD CONSTRAINT fk_client_reputation_history_client_id_users FOREIGN KEY(client_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE policy_documents
  ADD CONSTRAINT fk_policy_documents_created_by_users FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE reports
  ADD CONSTRAINT fk_reports_handled_by_users FOREIGN KEY(handled_by) REFERENCES users (id),
  ADD CONSTRAINT fk_reports_reporter_id_users FOREIGN KEY(reporter_id) REFERENCES users (id),
  ADD CONSTRAINT fk_reports_target_user_id_users FOREIGN KEY(target_user_id) REFERENCES users (id);

ALTER TABLE user_sanctions
  ADD CONSTRAINT fk_user_sanctions_decided_by_users FOREIGN KEY(decided_by) REFERENCES users (id),
  ADD CONSTRAINT fk_user_sanctions_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE banned_identities
  ADD CONSTRAINT fk_banned_identities_sanction_id_user_sanctions FOREIGN KEY(sanction_id) REFERENCES user_sanctions (id) ON DELETE SET NULL;

ALTER TABLE policy_acceptances
  ADD CONSTRAINT fk_policy_acceptances_document_id_policy_documents FOREIGN KEY(document_id) REFERENCES policy_documents (id),
  ADD CONSTRAINT fk_policy_acceptances_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE project_agreements
  ADD CONSTRAINT fk_project_agreements_created_by_users FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_project_agreements_policy_document_id_policy_documents FOREIGN KEY(policy_document_id) REFERENCES policy_documents (id),
  ADD CONSTRAINT fk_project_agreements_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE;

ALTER TABLE agreement_acceptances
  ADD CONSTRAINT fk_agreement_acceptances_agreement_id_project_agreements FOREIGN KEY(agreement_id) REFERENCES project_agreements (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_agreement_acceptances_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE review_responses
  ADD CONSTRAINT fk_review_responses_author_id_users FOREIGN KEY(author_id) REFERENCES users (id),
  ADD CONSTRAINT fk_review_responses_hidden_by_users FOREIGN KEY(hidden_by) REFERENCES users (id),
  ADD CONSTRAINT fk_review_responses_review_id_reviews FOREIGN KEY(review_id) REFERENCES reviews (id) ON DELETE CASCADE;

ALTER TABLE case_exports
  ADD CONSTRAINT fk_case_exports_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_case_exports_file_id_files FOREIGN KEY(file_id) REFERENCES files (id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_case_exports_job_id_jobs FOREIGN KEY(job_id) REFERENCES jobs (id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_case_exports_requested_by_users FOREIGN KEY(requested_by) REFERENCES users (id);

ALTER TABLE dispute_assignments
  ADD CONSTRAINT fk_dispute_assignments_admin_id_users FOREIGN KEY(admin_id) REFERENCES users (id),
  ADD CONSTRAINT fk_dispute_assignments_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE;

ALTER TABLE dispute_decisions
  ADD CONSTRAINT fk_dispute_decisions_decided_by_users FOREIGN KEY(decided_by) REFERENCES users (id),
  ADD CONSTRAINT fk_dispute_decisions_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE;

ALTER TABLE dispute_notes
  ADD CONSTRAINT fk_dispute_notes_author_id_users FOREIGN KEY(author_id) REFERENCES users (id),
  ADD CONSTRAINT fk_dispute_notes_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE;

ALTER TABLE settlement_offers
  ADD CONSTRAINT fk_settlement_offers_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_settlement_offers_offered_by_users FOREIGN KEY(offered_by) REFERENCES users (id);

ALTER TABLE appeals
  ADD CONSTRAINT fk_appeals_appellant_id_users FOREIGN KEY(appellant_id) REFERENCES users (id),
  ADD CONSTRAINT fk_appeals_decision_id_dispute_decisions FOREIGN KEY(decision_id) REFERENCES dispute_decisions (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_appeals_decision_id_out_dispute_decisions FOREIGN KEY(decision_id_out) REFERENCES dispute_decisions (id),
  ADD CONSTRAINT fk_appeals_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_appeals_reviewer_id_users FOREIGN KEY(reviewer_id) REFERENCES users (id),
  ADD CONSTRAINT fk_appeals_sanction_id_user_sanctions FOREIGN KEY(sanction_id) REFERENCES user_sanctions (id) ON DELETE CASCADE;

ALTER TABLE decision_acceptances
  ADD CONSTRAINT fk_decision_acceptances_decision_id_dispute_decisions FOREIGN KEY(decision_id) REFERENCES dispute_decisions (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_decision_acceptances_user_id_users FOREIGN KEY(user_id) REFERENCES users (id);

ALTER TABLE dispute_info_requests
  ADD CONSTRAINT fk_dispute_info_requests_addressed_to_users FOREIGN KEY(addressed_to) REFERENCES users (id),
  ADD CONSTRAINT fk_dispute_info_requests_answered_statement_id_dispute__bb19 FOREIGN KEY(answered_statement_id) REFERENCES dispute_statements (id),
  ADD CONSTRAINT fk_dispute_info_requests_asked_by_users FOREIGN KEY(asked_by) REFERENCES users (id),
  ADD CONSTRAINT fk_dispute_info_requests_dispute_id_disputes FOREIGN KEY(dispute_id) REFERENCES disputes (id) ON DELETE CASCADE;

ALTER TABLE users
  ADD COLUMN admin_senior BOOLEAN DEFAULT 'false' NOT NULL,
  ADD CONSTRAINT ck_users_senior_is_admin CHECK (NOT admin_senior OR role = 'ADMIN');

ALTER TABLE client_reputation
  ADD COLUMN category_avgs JSONB DEFAULT '{}' NOT NULL,
  ADD COLUMN wwa_yes INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN wwa_answers INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN pay_on_time INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN pay_late INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN pay_pending INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN pay_disputed INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN pay_resolved INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN open_payment_disputes INTEGER DEFAULT '0' NOT NULL,
  ADD COLUMN display_stars NUMERIC(3, 2),
  ADD COLUMN last_computed_at TIMESTAMP WITH TIME ZONE,
  ADD CONSTRAINT ck_client_reputation_category_avgs_object CHECK (jsonb_typeof(category_avgs) = 'object'),
  ADD CONSTRAINT ck_client_reputation_display_stars_range CHECK (display_stars BETWEEN 0 AND 5),
  ADD CONSTRAINT ck_client_reputation_payment_counts_nonneg CHECK (pay_on_time >= 0 AND pay_late >= 0 AND pay_pending >= 0 AND pay_disputed >= 0 AND pay_resolved >= 0 AND open_payment_disputes >= 0),
  ADD CONSTRAINT ck_client_reputation_wwa_range CHECK (wwa_yes BETWEEN 0 AND wwa_answers);

ALTER TABLE developer_profiles
  ADD COLUMN search_preferences JSONB,
  ADD CONSTRAINT ck_developer_profiles_search_preferences_object CHECK (search_preferences IS NULL OR jsonb_typeof(search_preferences) = 'object');

ALTER TABLE projects
  ADD COLUMN client_provides TEXT DEFAULT '' NOT NULL,
  ADD COLUMN response_hours SMALLINT DEFAULT '48' NOT NULL,
  ADD COLUMN review_days SMALLINT DEFAULT '5' NOT NULL,
  ADD COLUMN funding_days SMALLINT DEFAULT '3' NOT NULL,
  ADD COLUMN notice_days SMALLINT DEFAULT '2' NOT NULL,
  ADD COLUMN ip_ownership TEXT DEFAULT 'CLIENT_ON_FULL_PAYMENT' NOT NULL,
  ADD COLUMN source_code_included BOOLEAN DEFAULT 'true' NOT NULL,
  ADD COLUMN portfolio_use TEXT DEFAULT 'ALLOWED' NOT NULL,
  ADD COLUMN confidentiality TEXT DEFAULT 'STANDARD' NOT NULL,
  ADD COLUMN return_or_delete_on_end BOOLEAN DEFAULT 'true' NOT NULL,
  ADD COLUMN confidentiality_notes TEXT DEFAULT '' NOT NULL,
  ADD COLUMN extra_terms TEXT DEFAULT '' NOT NULL,
  ADD COLUMN platform_fee_bp INTEGER,
  ADD CONSTRAINT ck_projects_client_provides_len CHECK (char_length(client_provides) <= 1000),
  ADD CONSTRAINT ck_projects_confidentiality_known CHECK (confidentiality IN ('STANDARD', 'STRICT')),
  ADD CONSTRAINT ck_projects_confidentiality_notes_len CHECK (char_length(confidentiality_notes) <= 1000),
  ADD CONSTRAINT ck_projects_extra_terms_len CHECK (char_length(extra_terms) <= 2000),
  ADD CONSTRAINT ck_projects_funding_days_range CHECK (funding_days BETWEEN 1 AND 7),
  ADD CONSTRAINT ck_projects_ip_ownership_known CHECK (ip_ownership IN ('CLIENT_ON_FULL_PAYMENT', 'CLIENT_LICENCE_DEVELOPER_OWNS')),
  ADD CONSTRAINT ck_projects_notice_days_range CHECK (notice_days BETWEEN 0 AND 7),
  ADD CONSTRAINT ck_projects_platform_fee_range CHECK (platform_fee_bp BETWEEN 0 AND 10000),
  ADD CONSTRAINT ck_projects_portfolio_use_known CHECK (portfolio_use IN ('ALLOWED', 'ALLOWED_AFTER_PUBLIC_LAUNCH', 'NOT_ALLOWED')),
  ADD CONSTRAINT ck_projects_response_hours_known CHECK (response_hours IN (24, 48, 72)),
  ADD CONSTRAINT ck_projects_review_days_range CHECK (review_days BETWEEN 2 AND 7);

ALTER TABLE discussion_threads
  ADD COLUMN kind TEXT DEFAULT 'GENERAL' NOT NULL,
  ADD COLUMN due_at TIMESTAMP WITH TIME ZONE,
  ADD COLUMN answered_at TIMESTAMP WITH TIME ZONE,
  ADD CONSTRAINT ck_discussion_threads_answer_to_question CHECK (answered_at IS NULL OR kind = 'QUESTION'),
  ADD CONSTRAINT ck_discussion_threads_kind_known CHECK (kind IN ('GENERAL', 'QUESTION')),
  ADD CONSTRAINT ck_discussion_threads_question_has_due CHECK ((kind = 'QUESTION') = (due_at IS NOT NULL));

ALTER TABLE milestones
  ADD COLUMN deliverables JSONB DEFAULT '[]' NOT NULL,
  ADD COLUMN acceptance_criteria JSONB DEFAULT '[]' NOT NULL,
  ADD COLUMN revisions_included SMALLINT DEFAULT '2' NOT NULL,
  ADD COLUMN ready_at TIMESTAMP WITH TIME ZONE,
  ADD COLUMN change_order BOOLEAN DEFAULT 'false' NOT NULL,
  ADD COLUMN fixed_gross_paisa BIGINT,
  ADD CONSTRAINT ck_milestones_change_order_iff CHECK (change_order = (fixed_gross_paisa IS NOT NULL)),
  ADD CONSTRAINT ck_milestones_change_order_share CHECK (NOT change_order OR share_bp = 0),
  ADD CONSTRAINT ck_milestones_criteria_array CHECK (jsonb_typeof(acceptance_criteria) = 'array'),
  ADD CONSTRAINT ck_milestones_deliverables_array CHECK (jsonb_typeof(deliverables) = 'array'),
  ADD CONSTRAINT ck_milestones_fixed_gross_positive CHECK (fixed_gross_paisa > 0),
  ADD CONSTRAINT ck_milestones_revisions_range CHECK (revisions_included BETWEEN 0 AND 5);

ALTER TABLE milestone_submissions
  ADD COLUMN third_party_components TEXT,
  ADD COLUMN unmet_criteria JSONB,
  ADD CONSTRAINT ck_milestone_submissions_components_len CHECK (char_length(third_party_components) BETWEEN 1 AND 2000),
  ADD CONSTRAINT ck_milestone_submissions_unmet_criteria_list CHECK (unmet_criteria IS NULL OR (jsonb_typeof(unmet_criteria) = 'array' AND jsonb_array_length(unmet_criteria) BETWEEN 1 AND 10)),
  ADD CONSTRAINT ck_milestone_submissions_unmet_only_with_changes CHECK (unmet_criteria IS NULL OR decision = 'CHANGES');

ALTER TABLE plan_change_requests
  ADD COLUMN kind TEXT,
  ADD COLUMN milestone_id UUID,
  ADD COLUMN description TEXT,
  ADD COLUMN added_deliverables JSONB DEFAULT '[]' NOT NULL,
  ADD COLUMN added_criteria JSONB DEFAULT '[]' NOT NULL,
  ADD COLUMN extra_days SMALLINT DEFAULT '0' NOT NULL,
  ADD COLUMN extra_paisa BIGINT DEFAULT '0' NOT NULL,
  ADD COLUMN respond_by TIMESTAMP WITH TIME ZONE,
  ADD COLUMN responded_by UUID,
  ADD COLUMN responded_at TIMESTAMP WITH TIME ZONE,
  ADD COLUMN response_note TEXT,
  ADD COLUMN agreement_version INTEGER,
  ADD CONSTRAINT ck_plan_change_requests_approved_has_version CHECK (kind IS NULL OR status <> 'APPROVED' OR agreement_version IS NOT NULL),
  ADD CONSTRAINT ck_plan_change_requests_description_len CHECK (char_length(description) BETWEEN 20 AND 2000),
  ADD CONSTRAINT ck_plan_change_requests_extension_is_free CHECK (kind <> 'EXTEND_MILESTONE' OR extra_paisa = 0),
  ADD CONSTRAINT ck_plan_change_requests_extra_days_range CHECK (extra_days BETWEEN 0 AND 60),
  ADD CONSTRAINT ck_plan_change_requests_extra_paisa_nonneg CHECK (extra_paisa >= 0),
  ADD CONSTRAINT ck_plan_change_requests_kind_known CHECK (kind IN ('EXTEND_MILESTONE', 'CHANGE_ORDER')),
  ADD CONSTRAINT ck_plan_change_requests_order_has_price CHECK (kind <> 'CHANGE_ORDER' OR extra_paisa > 0),
  ADD CONSTRAINT ck_plan_change_requests_request_complete CHECK (kind IS NULL OR (milestone_id IS NOT NULL AND description IS NOT NULL AND respond_by IS NOT NULL)),
  ADD CONSTRAINT ck_plan_change_requests_response_note_len CHECK (char_length(response_note) <= 500),
  ADD CONSTRAINT fk_plan_change_requests_milestone_id_milestones FOREIGN KEY(milestone_id) REFERENCES milestones (id) ON DELETE CASCADE,
  ADD CONSTRAINT fk_plan_change_requests_responded_by_users FOREIGN KEY(responded_by) REFERENCES users (id);

ALTER TABLE reviews
  ADD COLUMN scores_version SMALLINT DEFAULT '1' NOT NULL,
  ADD COLUMN would_work_again BOOLEAN,
  ADD COLUMN comment_hidden BOOLEAN DEFAULT 'false' NOT NULL,
  ADD COLUMN comment_hidden_reason TEXT,
  ADD COLUMN comment_hidden_by UUID,
  ADD COLUMN comment_hidden_at TIMESTAMP WITH TIME ZONE,
  ADD CONSTRAINT ck_reviews_comment_hidden_iff CHECK (comment_hidden = (comment_hidden_reason IS NOT NULL AND comment_hidden_by IS NOT NULL AND comment_hidden_at IS NOT NULL)),
  ADD CONSTRAINT ck_reviews_comment_hidden_reason_len CHECK (char_length(comment_hidden_reason) BETWEEN 20 AND 1000),
  ADD CONSTRAINT ck_reviews_scores_version_known CHECK (scores_version IN (1, 2)),
  ADD CONSTRAINT ck_reviews_v2_is_for_clients CHECK (scores_version = 1 OR kind = 'DEV_TO_CLIENT'),
  ADD CONSTRAINT ck_reviews_would_work_again_iff CHECK ((scores_version = 2) = (would_work_again IS NOT NULL)),
  ADD CONSTRAINT fk_reviews_comment_hidden_by_users FOREIGN KEY(comment_hidden_by) REFERENCES users (id);

ALTER TABLE bids
  ADD COLUMN agreement_version INTEGER;

ALTER TABLE disputes
  ADD COLUMN process_version SMALLINT DEFAULT '1' NOT NULL,
  ADD COLUMN stage_deadline TIMESTAMP WITH TIME ZONE,
  ADD COLUMN assigned_to UUID,
  ADD COLUMN assigned_at TIMESTAMP WITH TIME ZONE,
  ADD COLUMN senior_review BOOLEAN DEFAULT 'false' NOT NULL,
  ADD COLUMN events JSONB DEFAULT '[]' NOT NULL,
  ADD COLUMN requested_text TEXT,
  ADD COLUMN file_ids UUID[] DEFAULT '{}' NOT NULL,
  ADD COLUMN task_id UUID,
  ADD COLUMN linked_dispute_id UUID,
  ADD COLUMN held_outcome JSONB,
  ADD COLUMN held_until TIMESTAMP WITH TIME ZONE,
  ADD COLUMN closed_at TIMESTAMP WITH TIME ZONE,
  ADD COLUMN closed_by UUID,
  ADD COLUMN closing_note TEXT,
  ADD COLUMN sha256 TEXT,
  DROP CONSTRAINT ck_disputes_has_deadline,
  DROP CONSTRAINT ck_disputes_origin_known,
  DROP CONSTRAINT ck_disputes_resolved_iff,
  DROP CONSTRAINT ck_disputes_withdrawn_iff,
  ADD CONSTRAINT ck_disputes_assigned_iff CHECK ((assigned_to IS NULL) = (assigned_at IS NULL)),
  ADD CONSTRAINT ck_disputes_closed_iff CHECK ((status = 'CLOSED') = (closed_at IS NOT NULL AND closed_by IS NOT NULL)),
  ADD CONSTRAINT ck_disputes_closing_note_len CHECK (char_length(closing_note) <= 200),
  ADD CONSTRAINT ck_disputes_events_list CHECK (jsonb_typeof(events) = 'array' AND jsonb_array_length(events) <= 20),
  ADD CONSTRAINT ck_disputes_file_ids_max CHECK (cardinality(file_ids) <= 10),
  ADD CONSTRAINT ck_disputes_has_deadline CHECK (CASE WHEN process_version = 1 THEN status = 'OPEN' OR evidence_deadline IS NOT NULL ELSE status NOT IN ('NEGOTIATION', 'EVIDENCE', 'APPEAL_WINDOW') OR stage_deadline IS NOT NULL END),
  ADD CONSTRAINT ck_disputes_held_state CHECK (held_outcome IS NULL OR status IN ('APPEAL_WINDOW', 'APPEALED')),
  ADD CONSTRAINT ck_disputes_held_until_has_outcome CHECK (held_until IS NULL OR held_outcome IS NOT NULL),
  ADD CONSTRAINT ck_disputes_not_linked_to_itself CHECK (linked_dispute_id <> id),
  ADD CONSTRAINT ck_disputes_origin_known CHECK (origin IN ('PARTY', 'CANCELLATION', 'ADMIN')),
  ADD CONSTRAINT ck_disputes_process_version_known CHECK (process_version IN (1, 2)),
  ADD CONSTRAINT ck_disputes_requested_text_len CHECK (char_length(requested_text) <= 500),
  ADD CONSTRAINT ck_disputes_resolved_iff CHECK ((status <> 'RESOLVED' OR (resolved_at IS NOT NULL AND decided_by IS NOT NULL AND decision_reason IS NOT NULL AND outcome IS NOT NULL)) AND (status <> 'SETTLED' OR (resolved_at IS NOT NULL AND outcome IS NOT NULL)) AND (resolved_at IS NULL OR status IN ('RESOLVED', 'SETTLED', 'CLOSED'))),
  ADD CONSTRAINT ck_disputes_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  ADD CONSTRAINT ck_disputes_withdrawn_iff CHECK ((status <> 'WITHDRAWN' OR withdrawn_at IS NOT NULL) AND (withdrawn_at IS NULL OR status IN ('WITHDRAWN', 'CLOSED'))),
  ADD CONSTRAINT fk_disputes_assigned_to_users FOREIGN KEY(assigned_to) REFERENCES users (id),
  ADD CONSTRAINT fk_disputes_closed_by_users FOREIGN KEY(closed_by) REFERENCES users (id),
  ADD CONSTRAINT fk_disputes_linked_dispute_id_disputes FOREIGN KEY(linked_dispute_id) REFERENCES disputes (id),
  ADD CONSTRAINT fk_disputes_task_id_tasks FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE dispute_evidence
  ADD COLUMN sha256 TEXT,
  ADD COLUMN purged_at TIMESTAMP WITH TIME ZONE,
  DROP CONSTRAINT ck_dispute_evidence_kind_known,
  ADD CONSTRAINT ck_dispute_evidence_kind_known CHECK (kind IN ('REQUIREMENTS', 'SUBMISSIONS', 'REVISIONS', 'DISCUSSION', 'APPROVALS', 'TASK_BOARD', 'CHECKINS', 'SPLIT', 'REVIEW', 'GITHUB', 'AGREEMENT', 'PAYMENTS')),
  ADD CONSTRAINT ck_dispute_evidence_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$');

ALTER TABLE dispute_statements
  ADD COLUMN kind TEXT DEFAULT 'STATEMENT' NOT NULL,
  ADD COLUMN refs JSONB DEFAULT '{}' NOT NULL,
  ADD COLUMN sha256 TEXT,
  ADD COLUMN purged_at TIMESTAMP WITH TIME ZONE,
  ADD CONSTRAINT ck_dispute_statements_kind_known CHECK (kind IN ('STATEMENT', 'NEGOTIATION', 'INFO_ANSWER')),
  ADD CONSTRAINT ck_dispute_statements_refs_object CHECK (jsonb_typeof(refs) = 'object'),
  ADD CONSTRAINT ck_dispute_statements_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$');

CREATE INDEX ix_client_reputation_history_client_at ON client_reputation_history (client_id, at);
CREATE INDEX ix_policy_documents_current ON policy_documents (kind, status, effective_at);
CREATE INDEX ix_reports_queue ON reports (status, category, created_at);
CREATE INDEX ix_reports_reporter ON reports (reporter_id, created_at);
CREATE INDEX ix_reports_target_user ON reports (target_user_id);
CREATE INDEX ix_user_sanctions_decided_by ON user_sanctions (decided_by);
CREATE INDEX ix_user_sanctions_due ON user_sanctions (status, ends_at);
CREATE INDEX ix_user_sanctions_source ON user_sanctions (source, source_id);
CREATE INDEX ix_user_sanctions_user_status ON user_sanctions (user_id, status);
CREATE INDEX ix_banned_identities_sanction ON banned_identities (sanction_id);
CREATE INDEX ix_policy_acceptances_document ON policy_acceptances (document_id);
CREATE INDEX ix_policy_acceptances_user_kind ON policy_acceptances (user_id, kind, version);
CREATE INDEX ix_project_agreements_policy ON project_agreements (policy_document_id);
CREATE UNIQUE INDEX uq_project_agreements_current ON project_agreements (project_id) WHERE status <> 'SUPERSEDED';
CREATE INDEX ix_agreement_acceptances_user ON agreement_acceptances (user_id);
CREATE INDEX ix_review_responses_author ON review_responses (author_id, created_at);
CREATE INDEX ix_case_exports_dispute ON case_exports (dispute_id, created_at);
CREATE INDEX ix_case_exports_expires ON case_exports (expires_at);
CREATE INDEX ix_case_exports_requested_by ON case_exports (requested_by);
CREATE INDEX ix_dispute_assignments_admin ON dispute_assignments (admin_id);
CREATE INDEX ix_dispute_assignments_dispute ON dispute_assignments (dispute_id, at);
CREATE INDEX ix_dispute_decisions_decided_by ON dispute_decisions (decided_by);
CREATE INDEX ix_dispute_decisions_dispute ON dispute_decisions (dispute_id, created_at);
CREATE INDEX ix_dispute_notes_dispute ON dispute_notes (dispute_id, created_at);
CREATE INDEX ix_settlement_offers_dispute ON settlement_offers (dispute_id, created_at);
CREATE INDEX ix_settlement_offers_offered_by ON settlement_offers (offered_by);
CREATE UNIQUE INDEX uq_settlement_offers_open ON settlement_offers (dispute_id) WHERE status = 'OPEN';
CREATE INDEX ix_appeals_dispute ON appeals (dispute_id);
CREATE INDEX ix_appeals_file_ids ON appeals USING gin (file_ids);
CREATE INDEX ix_appeals_status_created ON appeals (status, created_at);
CREATE INDEX ix_decision_acceptances_user ON decision_acceptances (user_id);
CREATE INDEX ix_dispute_info_requests_addressed ON dispute_info_requests (addressed_to, status);
CREATE INDEX ix_dispute_info_requests_dispute ON dispute_info_requests (dispute_id, created_at);
CREATE INDEX ix_dispute_info_requests_due ON dispute_info_requests (status, due_at);
CREATE INDEX ix_client_reputation_filter ON client_reputation (display_stars, completed_projects);
CREATE INDEX ix_plan_change_requests_due ON plan_change_requests (status, respond_by);
CREATE INDEX ix_plan_change_requests_milestone ON plan_change_requests (milestone_id);
CREATE UNIQUE INDEX uq_plan_change_requests_pending ON plan_change_requests (project_id) WHERE status = 'PENDING';
CREATE INDEX ix_disputes_assigned_to ON disputes (assigned_to);
CREATE INDEX ix_disputes_file_ids ON disputes USING gin (file_ids);
CREATE INDEX ix_disputes_linked ON disputes (linked_dispute_id);
CREATE INDEX ix_disputes_status_held_until ON disputes (status, held_until);
CREATE INDEX ix_disputes_status_stage_deadline ON disputes (status, stage_deadline);
DROP INDEX uq_disputes_open_milestone;
CREATE UNIQUE INDEX uq_disputes_open_milestone ON disputes (milestone_id) WHERE milestone_id IS NOT NULL AND category IN ('MILESTONE_QUALITY', 'PAYMENT_SPLIT', 'MEMBER_LEFT', 'OTHER', 'PAYMENT') AND status IN ('OPEN', 'EVIDENCE', 'UNDER_REVIEW', 'NEGOTIATION', 'APPEAL_WINDOW', 'APPEALED');
DROP INDEX uq_disputes_open_review;
CREATE UNIQUE INDEX uq_disputes_open_review ON disputes (review_id) WHERE review_id IS NOT NULL AND status IN ('OPEN', 'EVIDENCE', 'UNDER_REVIEW', 'NEGOTIATION', 'APPEAL_WINDOW', 'APPEALED');
