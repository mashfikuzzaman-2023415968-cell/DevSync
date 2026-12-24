/**
 * Admin-only words (D284). Integrity rule names live in the admin chunk so participants never
 * download them (D229). These repeat `backend/app/core/review_labels.py`'s FLAG_RULE_LABELS
 * and FLAG_STATUS_LABELS word for word; the contest words come from the reviews vocabulary.
 */
import type {
  AdminUserRole,
  AlertSeverity,
  AdminUserStatus,
  ContestStatus,
  FlagRule,
  FlagStatus,
  VerificationItem,
} from "@/api/types";
import { CONTEST_LABELS } from "@/features/reviews/labels";

export const FLAG_RULE_LABELS: Record<FlagRule, string> = {
  R1: "The same client and developer keep working together with top ratings",
  R2: "A team rated each other perfectly although the work was late or reduced",
  R3: "A circle of accounts rating each other highly",
  R4: "A new account giving or receiving many reviews",
  CONSISTENCY: "A rating far from the measured evidence",
  OUTLIER: "A teammate's rating far from the rest of the team's",
  B1: "Several accounts from one device or network bidding together",
  B2: "Bids withdrawn and placed again many times",
  B3: "Accounts that bid only on one client's projects",
  SELF_DEALING: "The client and a developer may be the same person",
  CODE_SIMILARITY: "Two developers' scored coding solutions are nearly the same",
};

export const FLAG_STATUS_LABELS: Record<FlagStatus, string> = {
  OPEN: "Open",
  CONFIRMED: "Confirmed",
  DISMISSED: "Dismissed",
};

export const FLAG_STATUS_TONE: Record<FlagStatus, "warning" | "danger" | "neutral"> = {
  OPEN: "warning",
  CONFIRMED: "danger",
  DISMISSED: "neutral",
};

export const CONTEST_STATUS_LABELS: Record<ContestStatus, string> = CONTEST_LABELS;

export const CONTEST_STATUS_TONE: Record<ContestStatus, "warning" | "success" | "neutral"> = {
  OPEN: "warning",
  UPHELD: "success",
  REJECTED: "neutral",
};

/** What each detail a rule records means, in words (the admin reads them, D272). */
export const FLAG_DETAIL_LABELS: Record<string, string> = {
  challenge: "Task",
  similarity: "Similarity",
  projects: "Projects",
  window_days: "Looked back (days)",
  lowest_rating: "Lowest rating between them",
  other_clients: "Other clients the developer worked for",
  project_id: "Project",
  peer_reviews: "Peer reviews",
  pi_hat: "Measured performance",
  late_milestones: "Late milestones",
  size: "Accounts in the circle",
  mean_rating: "Average rating inside the circle",
  lowest_inside_share: "Smallest share of ratings given inside",
  age_days: "Account age (days)",
  reviews: "Reviews",
  shared: "Shared",
  window_minutes: "Within (minutes)",
  bids: "Bids",
  withdrawn: "Withdrawn and placed again",
  client: "Client",
  shared_device: "Same device",
  phone_pattern: "Similar phone numbers",
  payment_method: "Payment method",
};

export const USER_ROLE_LABELS: Record<AdminUserRole, string> = {
  CLIENT: "Client",
  DEVELOPER: "Developer",
  ADMIN: "Admin",
};

export const USER_STATUS_LABELS: Record<AdminUserStatus, string> = {
  PENDING: "Not verified yet",
  ACTIVE: "Active",
  SUSPENDED: "Suspended",
  DELETED: "Deleted",
};

export const USER_STATUS_TONE: Record<
  AdminUserStatus,
  "neutral" | "success" | "danger" | "warning"
> = {
  PENDING: "warning",
  ACTIVE: "success",
  SUSPENDED: "danger",
  DELETED: "neutral",
};

export const VERIFICATION_STATUS_LABELS: Record<VerificationItem["status"], string> = {
  PENDING: "Waiting",
  VERIFIED: "Verified",
  REJECTED: "Not accepted",
};

/** Platform alert types in words (D274); an unknown type shows as it is. */
export const ALERT_TYPE_LABELS: Record<string, string> = {
  "ledger.unbalanced": "A ledger entry doesn’t balance",
  "ledger.balance": "An account balance differs from its entries",
  "ledger.escrow": "An escrow differs from the ledger",
  "ledger.bonus_pool": "A bonus pool differs from the ledger",
  "ledger.platform_sum": "Platform totals don’t add up",
  "ledger.negative": "A balance went below zero",
  "dispute.unresolved": "A dispute has been open more than 7 days",
  "dispute.serious": "A dispute reports threats, fraud or a security risk",
  "dispute.no_reviewer": "No admin can review a dispute or an appeal",
  "sanction.no_reviewer": "No senior admin can review an appeal of a sanction",
  "dispute.outcome_not_executed": "A dispute decision couldn’t be carried out",
  "approvals.spike": "Many automatic approvals in 24 hours",
  "auth.failed_logins": "An account was locked after failed sign-ins",
  "job.failed": "A background job failed",
};

export function alertTypeLabel(type: string): string {
  return ALERT_TYPE_LABELS[type] ?? type;
}

export const ALERT_SEVERITY_LABELS: Record<AlertSeverity, string> = {
  CRITICAL: "Critical",
  HIGH: "High",
  MEDIUM: "Medium",
  LOW: "Low",
};

export const ALERT_SEVERITY_TONE: Record<AlertSeverity, "danger" | "warning" | "info"> = {
  CRITICAL: "danger",
  HIGH: "danger",
  MEDIUM: "warning",
  LOW: "info",
};

/** Ledger transaction kinds as the admin's Payments page names them (D199's words). */
export const LEDGER_KIND_LABELS: Record<string, string> = {
  DEPOSIT: "Money added",
  ESCROW_FUND: "Escrow funded",
  RELEASE: "Milestone payment",
  REWARD: "Reward",
  REFUND: "Refund",
  DISPUTE_PARTIAL: "Dispute decision",
  BONUS_FUND: "Bonus pool reserved",
  BONUS_RETURN: "Bonus pool returned",
};

export const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  USER: "Wallets",
  ESCROW: "In escrow",
  BONUS: "Bonus pools",
  PLATFORM: "Platform fees",
  EXTERNAL: "Money in from outside",
};
