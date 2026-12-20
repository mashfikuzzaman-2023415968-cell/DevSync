import { describe, expect, it } from "vitest";

import {
  earningCaseLabel,
  escrowLabel,
  milestoneLabel,
  paymentStageLabel,
  payoutCaseLabel,
  splitLabel,
  submissionLabel,
  WAITING_FOR_FUNDING,
  walletLineLabel,
  type EscrowStatus,
  type LedgerKind,
  type MilestoneStatus,
  type PaymentStage,
  type PayoutCase,
  type SplitStatus,
  type SubmissionDecision,
} from "./labels";

// D199: the same words as backend/app/core/money_labels.py, value by value.
const MILESTONES: Record<MilestoneStatus, string> = {
  PLANNED: "Not started",
  FUNDED: "Funded",
  ACTIVE: "In progress",
  SUBMITTED: "In review",
  CHANGES_REQUESTED: "Changes requested",
  APPROVED: "Approved",
  AUTO_APPROVED: "Approved automatically",
  PAID: "Paid",
  DISPUTED: "In dispute",
  REFUNDED: "Refunded",
};
const ESCROWS: Record<EscrowStatus, string> = {
  UNFUNDED: "Not funded",
  FUNDED: "Funded",
  FROZEN: "Frozen",
  RELEASED: "Paid out",
  PARTIALLY_RELEASED: "Paid out, part refunded",
  REFUNDED: "Refunded",
};
const SUBMISSIONS: Record<SubmissionDecision, string> = {
  PENDING: "Waiting for review",
  APPROVED: "Approved",
  CHANGES: "Changes requested",
  AUTO_APPROVED: "Approved automatically",
  DISPUTED: "In dispute",
};
const SPLITS: Record<SplitStatus, string> = {
  PROPOSED: "Waiting for agreement",
  AGREED: "Agreed",
  DISPUTED: "Objected",
  DEFAULT_APPLIED: "Suggested split used",
  WITHDRAWN: "Withdrawn",
  OVERRIDDEN: "Decided by an admin",
};
const CASES: Record<PayoutCase, string> = {
  REWARD: "Paid with a reward",
  BASE: "Paid in full",
  PENALTY: "Paid less (quality)",
};
const STAGES: Record<PaymentStage, string> = {
  NOT_FUNDED: "Not funded",
  FUNDED: "Funded",
  IN_REVIEW: "In review",
  PAID: "Paid",
  FROZEN: "Frozen",
  REFUNDED: "Refunded",
};

function entries<K extends string>(table: Record<K, string>): [K, string][] {
  return Object.entries(table) as [K, string][];
}

describe("money labels (D199)", () => {
  it("labels every milestone state, with “Waiting for funding” for a ready unfunded one", () => {
    for (const [value, text] of entries(MILESTONES)) expect(milestoneLabel(value)).toBe(text);
    expect(milestoneLabel("PLANNED", true)).toBe(WAITING_FOR_FUNDING);
    expect(milestoneLabel("ACTIVE", true)).toBe("In progress");
  });

  it("labels every escrow, submission, split, payout case and payment stage", () => {
    for (const [value, text] of entries(ESCROWS)) expect(escrowLabel(value)).toBe(text);
    for (const [value, text] of entries(SUBMISSIONS)) expect(submissionLabel(value)).toBe(text);
    for (const [value, text] of entries(SPLITS)) expect(splitLabel(value)).toBe(text);
    for (const [value, text] of entries(CASES)) expect(payoutCaseLabel(value)).toBe(text);
    for (const [value, text] of entries(STAGES)) expect(paymentStageLabel(value)).toBe(text);
  });

  it("labels an Earnings line, a dispute share exactly as the wallet does (D268)", () => {
    for (const [value, text] of entries(CASES)) expect(earningCaseLabel(value)).toBe(text);
    expect(earningCaseLabel("DISPUTE")).toBe("Dispute decision");
    expect(earningCaseLabel("DISPUTE")).toBe(walletLineLabel("DISPUTE_PARTIAL"));
  });

  it("reads wallet lines by kind and side", () => {
    const lines: [LedgerKind, boolean, string][] = [
      ["DEPOSIT", false, "Money added"],
      ["ESCROW_FUND", true, "Escrow funded"],
      ["BONUS_FUND", true, "Bonus pool reserved"],
      ["RELEASE", false, "Payment for “UI design”"],
      ["RELEASE", true, "Refund after a reduced payment"],
      ["REWARD", false, "Reward for “UI design”"],
      ["BONUS_RETURN", true, "Bonus pool returned"],
      ["REFUND", true, "Refund"],
      ["DISPUTE_PARTIAL", false, "Dispute decision"],
      ["FEE", true, "Platform fee"],
      ["PENALTY_REFUND", true, "Refund after a reduced payment"],
    ];
    for (const [kind, toClient, text] of lines) {
      expect(walletLineLabel(kind, { milestone: "UI design", toClient })).toBe(text);
    }
    expect(walletLineLabel("REWARD")).toBe("Reward for a milestone");
  });

  it("fails loudly on a value the server never sends", () => {
    expect(() => milestoneLabel("GONE" as MilestoneStatus)).toThrow("No label");
    expect(() => walletLineLabel("GIFT" as LedgerKind)).toThrow("No label");
  });
});
