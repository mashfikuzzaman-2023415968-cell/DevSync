/**
 * The words people see for money states (D199). The server sends enums; every screen maps them
 * through these functions, which repeat `backend/app/core/money_labels.py` word for word. Each
 * `switch` is exhaustive: a new enum value fails to compile until it has a label.
 */

export type MilestoneStatus =
  | "PLANNED"
  | "FUNDED"
  | "ACTIVE"
  | "SUBMITTED"
  | "CHANGES_REQUESTED"
  | "APPROVED"
  | "AUTO_APPROVED"
  | "PAID"
  | "DISPUTED"
  | "REFUNDED";
export type EscrowStatus =
  "UNFUNDED" | "FUNDED" | "FROZEN" | "RELEASED" | "PARTIALLY_RELEASED" | "REFUNDED";
export type SubmissionDecision = "PENDING" | "APPROVED" | "CHANGES" | "AUTO_APPROVED" | "DISPUTED";
export type SplitStatus =
  "PROPOSED" | "AGREED" | "DISPUTED" | "DEFAULT_APPLIED" | "WITHDRAWN" | "OVERRIDDEN";
export type PayoutCase = "REWARD" | "BASE" | "PENALTY";
/** An Earnings line: a payout's case, or a member's share of a dispute decision (D268). */
export type EarningCase = PayoutCase | "DISPUTE";
export type PaymentStage = "NOT_FUNDED" | "FUNDED" | "IN_REVIEW" | "PAID" | "FROZEN" | "REFUNDED";
export type LedgerKind =
  | "DEPOSIT"
  | "ESCROW_FUND"
  | "FEE"
  | "RELEASE"
  | "REWARD"
  | "PENALTY_REFUND"
  | "REFUND"
  | "DISPUTE_PARTIAL"
  | "BONUS_FUND"
  | "BONUS_RETURN";

function unreachable(value: never): never {
  throw new Error(`No label for ${String(value)}`);
}

/** A PLANNED milestone whose predecessors are done but which isn't funded yet (D184). */
export const WAITING_FOR_FUNDING = "Waiting for funding";

export function milestoneLabel(status: MilestoneStatus, waitingForFunding = false): string {
  switch (status) {
    case "PLANNED":
      return waitingForFunding ? WAITING_FOR_FUNDING : "Not started";
    case "FUNDED":
      return "Funded";
    case "ACTIVE":
      return "In progress";
    case "SUBMITTED":
      return "In review";
    case "CHANGES_REQUESTED":
      return "Changes requested";
    case "APPROVED":
      return "Approved";
    case "AUTO_APPROVED":
      return "Approved automatically";
    case "PAID":
      return "Paid";
    case "DISPUTED":
      return "In dispute";
    case "REFUNDED":
      return "Refunded";
    default:
      return unreachable(status);
  }
}

export function escrowLabel(status: EscrowStatus): string {
  switch (status) {
    case "UNFUNDED":
      return "Not funded";
    case "FUNDED":
      return "Funded";
    case "FROZEN":
      return "Frozen";
    case "RELEASED":
      return "Paid out";
    case "PARTIALLY_RELEASED":
      return "Paid out, part refunded";
    case "REFUNDED":
      return "Refunded";
    default:
      return unreachable(status);
  }
}

export function submissionLabel(decision: SubmissionDecision): string {
  switch (decision) {
    case "PENDING":
      return "Waiting for review";
    case "APPROVED":
      return "Approved";
    case "CHANGES":
      return "Changes requested";
    case "AUTO_APPROVED":
      return "Approved automatically";
    case "DISPUTED":
      return "In dispute";
    default:
      return unreachable(decision);
  }
}

export function splitLabel(status: SplitStatus): string {
  switch (status) {
    case "PROPOSED":
      return "Waiting for agreement";
    case "AGREED":
      return "Agreed";
    case "DISPUTED":
      return "Objected";
    case "DEFAULT_APPLIED":
      return "Suggested split used";
    case "WITHDRAWN":
      return "Withdrawn";
    case "OVERRIDDEN":
      return "Decided by an admin";
    default:
      return unreachable(status);
  }
}

export function payoutCaseLabel(value: PayoutCase): string {
  switch (value) {
    case "REWARD":
      return "Paid with a reward";
    case "BASE":
      return "Paid in full";
    case "PENALTY":
      return "Paid less (quality)";
    default:
      return unreachable(value);
  }
}

/** An Earnings line's label; a dispute share reads exactly as in the wallet ("Dispute decision"). */
export function earningCaseLabel(value: EarningCase): string {
  return value === "DISPUTE" ? walletLineLabel("DISPUTE_PARTIAL") : payoutCaseLabel(value);
}

export function paymentStageLabel(stage: PaymentStage): string {
  switch (stage) {
    case "NOT_FUNDED":
      return "Not funded";
    case "FUNDED":
      return "Funded";
    case "IN_REVIEW":
      return "In review";
    case "PAID":
      return "Paid";
    case "FROZEN":
      return "Frozen";
    case "REFUNDED":
      return "Refunded";
    default:
      return unreachable(stage);
  }
}

/** One of the user's own wallet entries; a RELEASE is a refund when it reaches the client. */
export function walletLineLabel(
  kind: LedgerKind,
  options: { milestone?: string | null; toClient?: boolean } = {},
): string {
  const name = options.milestone ? `“${options.milestone}”` : "a milestone";
  switch (kind) {
    case "DEPOSIT":
      return "Money added";
    case "ESCROW_FUND":
      return "Escrow funded";
    case "BONUS_FUND":
      return "Bonus pool reserved";
    case "RELEASE":
      return options.toClient ? "Refund after a reduced payment" : `Payment for ${name}`;
    case "REWARD":
      return `Reward for ${name}`;
    case "BONUS_RETURN":
      return "Bonus pool returned";
    case "REFUND":
      return "Refund";
    case "DISPUTE_PARTIAL":
      return "Dispute decision";
    case "FEE":
      return "Platform fee";
    case "PENALTY_REFUND":
      return "Refund after a reduced payment";
    default:
      return unreachable(kind);
  }
}
