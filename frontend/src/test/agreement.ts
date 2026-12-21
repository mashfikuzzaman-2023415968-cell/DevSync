/** Agreement fixtures for component tests (the shapes of the generated API types, §25.5). */
import type {
  Agreement,
  AgreementMilestone,
  AgreementTerms,
  PaymentEvent,
  PlanChange,
} from "@/api/types";
import { DEFAULT_TERMS } from "@/features/agreement/terms";

export function agreedMilestone(over: Partial<AgreementMilestone> = {}): AgreementMilestone {
  return {
    id: "a", name: "Inventory API", description: "", duration_days: 5, finish_day: 5,
    share_bp: 10_000, gross_paisa: 2_400_000, change_order: false, revisions_included: 2,
    deliverables: [{ id: "d1", text: "Stock endpoints" }],
    acceptance_criteria: [
      { id: "c1", text: "Stock totals update after a sale" },
      { id: "c2", text: "The low stock alert is sent once" },
    ],
    ...over,
  }; // prettier-ignore
}

export function terms(over: Partial<AgreementTerms> = {}): AgreementTerms {
  return {
    ...DEFAULT_TERMS,
    title: "Inventory dashboard",
    scope: "Stock screens, an API and low stock alerts for one warehouse.",
    budget_paisa: 12_000_000, platform_fee_bp: 500, start_date: "2026-11-02", deadline_days: 30,
    auto_approve_days: 7, policy_version: 1,
    standard_terms: 1, milestones: [agreedMilestone()],
    ...over,
  } as AgreementTerms; // prettier-ignore
}

export function agreement(over: Partial<Agreement> = {}): Agreement {
  return {
    project_id: "p", version: 1, status: "PROPOSED", current: true, legacy: false, reason: null,
    changed: [], terms: terms(), sha256: "a".repeat(64), accepted_at: null, you_accepted: false,
    standard_terms: [{ key: "good_faith", heading: "Good faith", text: "Both sides act fairly." }],
    accepted_by: [
      { user_id: "u1", name: "Rahim Uddin", role: "CLIENT", accepted_at: "2026-12-01T06:00:00Z" },
    ],
    waiting_for: [], can_accept: false, can_edit: false, created_at: "2026-12-01T06:00:00Z",
    ...over,
  }; // prettier-ignore
}

export function planChange(over: Partial<PlanChange> = {}): PlanChange {
  return {
    id: "pc1", kind: "EXTEND_MILESTONE", status: "PENDING", milestone_id: "a",
    milestone_name: "Inventory API", description: "The supplier feed changed its format.",
    added_deliverables: [], added_criteria: [], extra_days: 4, extra_paisa: 0, name: null,
    duration_days: null, revisions_included: null, proposed_by: "Nusrat Jahan", by_client: false,
    created_at: "2026-12-14T05:00:00Z", respond_by: "2026-12-17T05:00:00Z", responded_by: null,
    responded_at: null, response_note: null, agreement_version: null, can_answer: false,
    can_withdraw: false,
    ...over,
  }; // prettier-ignore
}

export function paymentEvent(over: Partial<PaymentEvent> = {}): PaymentEvent {
  return {
    at: "2026-12-01T06:00:00Z", kind: "FUNDED", milestone_id: "a", milestone_name: "Inventory API",
    amount_paisa: 2_400_000, round: null, agreement_version: null, transaction_ref: "0d9c8b7a-1111-4222-8333-444455556666",
    ...over,
  }; // prettier-ignore
}
