/** Money fixtures for component tests (the shapes of the generated API types, D217). */
import type {
  MilestoneMoney,
  PaymentsForClient,
  PaymentsForMember,
  PayoutForClient,
  PayoutForMember,
  PolicyDetails,
  SplitView,
} from "@/api/types";

export const SERVER_TIME = "2026-11-29T06:00:00Z";

export function milestoneMoney(over: Partial<MilestoneMoney> = {}): MilestoneMoney {
  return {
    milestone_id: "a", name: "Inventory API", position: 1, share_bp: 2000, status: "ACTIVE",
    escrow_status: "FUNDED", payment_stage: "FUNDED", waiting_for_funding: false,
    gross_paisa: 2_400_000, fee_paisa: 120_000, amount_paisa: 2_280_000, is_quote: false,
    funded_at: "2026-11-20T06:00:00Z", released_at: null, frozen_reason: null, revision_count: 0,
    revisions_included: 2, change_order: false, can_request_changes: false, submission: null, can_fund: false, can_submit: false, can_review: false,
    can_open_dispute: false, ...over,
  }; // prettier-ignore
}

export const POLICY: PolicyDetails = {
  q: "0", branch: 1, case: "REWARD", reason: "REWARD", u: "75854.46", epsilon: null,
  v_paisa: 840_000, c_reward_paisa: 720_000, on_time: true, rating: 5, revisions: 0,
  scaled: false,
}; // prettier-ignore

export function clientPayout(over: Partial<PayoutForClient> = {}): PayoutForClient {
  return {
    milestone_id: "a", member_id: "m1", developer_id: "d1", name: "Arif Hossain", share_bp: 6000,
    base_paisa: 1_368_000, paid_paisa: 1_368_000, reward_paisa: 75_854, adjustment_paisa: 75_854,
    case: "REWARD", policy: POLICY, ...over,
  }; // prettier-ignore
}

export function memberPayout(over: Partial<PayoutForMember> = {}): PayoutForMember {
  return {
    milestone_id: "a", member_id: "m2", name: "Nusrat Jahan", is_you: false, share_bp: 4000,
    base_paisa: 912_000, case: "BASE", paid_paisa: null, reward_paisa: null,
    adjustment_paisa: null, policy: null, ...over,
  }; // prettier-ignore
}

const BONUS = {
  funded_paisa: 1_200_000,
  rewards_paisa: 0,
  returned_paisa: 0,
  remaining_paisa: 1_200_000,
};

export function clientPayments(
  milestones: MilestoneMoney[],
  over: Partial<PaymentsForClient> = {},
): PaymentsForClient {
  return {
    project_id: "p", project_status: "IN_PROGRESS", budget_paisa: 12_000_000, fee_bp: 500,
    milestones, bonus_pool: BONUS, payouts: [], server_time: SERVER_TIME,
    wallet_paisa: 5_000_000, start_quote: null, ...over,
  }; // prettier-ignore
}

export function memberPayments(
  milestones: MilestoneMoney[],
  over: Partial<PaymentsForMember> = {},
): PaymentsForMember {
  return {
    project_id: "p", project_status: "IN_PROGRESS", budget_paisa: 12_000_000, fee_bp: 500,
    milestones, bonus_pool: MEMBER_BONUS, payouts: [], server_time: SERVER_TIME, ...over,
  }; // prettier-ignore
}

/** What a member is told about the pool (D220): the funded amount only. */
const MEMBER_BONUS = {
  funded_paisa: 1_200_000,
  rewards_paisa: null,
  returned_paisa: null,
  remaining_paisa: null,
};

export function splitView(over: Partial<SplitView> = {}): SplitView {
  return {
    milestone_id: "a", split_id: null, status: null, version: null, deadline_at: null,
    proposals: 0, proposals_left: 5, can_propose: false, can_agree: false, can_object: false,
    suggestion_uses_prs: false, server_time: SERVER_TIME,
    members: [
      { member_id: "m1", name: "Arif Hossain", is_lead: true, is_you: false, share_bp: null,
        suggested_bp: 5000, agreed: false },
      { member_id: "m2", name: "Nusrat Jahan", is_lead: false, is_you: true, share_bp: null,
        suggested_bp: 5000, agreed: false },
    ],
    ...over,
  }; // prettier-ignore
}
