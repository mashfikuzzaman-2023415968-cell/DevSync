import { describe, expect, it } from "vitest";

import type { DisputeCategory, DisputeOutcomeKind, DisputeStatus, EvidenceKind } from "@/api/types";

import {
  disputeCategoryLabel,
  disputeStatusLabel,
  disputeStatusTone,
  evidenceLabel,
  outcomeLabel,
  sideLabel,
  type Side,
} from "./labels";

// The words repeat backend/app/core/dispute_labels.py (D284).
describe("dispute labels", () => {
  it("names every status with its tone", () => {
    const statuses: [DisputeStatus, string, string][] = [
      ["OPEN", "Opening", "warning"],
      ["EVIDENCE", "Collecting evidence", "warning"],
      ["UNDER_REVIEW", "With an admin", "info"],
      ["RESOLVED", "Decided", "success"],
      ["WITHDRAWN", "Withdrawn", "neutral"],
      ["NEGOTIATION", "Direct resolution", "warning"],
      ["SETTLED", "Settled", "success"],
      ["APPEAL_WINDOW", "Decided, can be appealed", "info"],
      ["APPEALED", "Appeal in progress", "info"],
      ["CLOSED", "Closed", "neutral"],
    ];
    for (const [value, label, tone] of statuses) {
      expect(disputeStatusLabel(value)).toBe(label);
      expect(disputeStatusTone(value)).toBe(tone);
    }
  });

  it("names every category, outcome, evidence kind and side", () => {
    const categories: [DisputeCategory, string][] = [
      ["MILESTONE_QUALITY", "Quality of the work"],
      ["PAYMENT_SPLIT", "Payment split"],
      ["UNFAIR_REVIEW", "Unfair review"],
      ["MEMBER_LEFT", "A member left"],
      ["OTHER", "Something else"],
      ["PAYMENT", "Payment"],
      ["SCOPE", "Scope of work"],
      ["DEADLINE", "Deadline"],
      ["COMMUNICATION", "Communication"],
      ["ABANDONMENT", "Abandoned project"],
      ["INTELLECTUAL_PROPERTY", "Intellectual property"],
      ["CONFIDENTIALITY", "Confidentiality"],
      ["MISCONDUCT", "Misconduct"],
    ];
    for (const [value, label] of categories) expect(disputeCategoryLabel(value)).toBe(label);

    const outcomes: [DisputeOutcomeKind, string][] = [
      ["RELEASE_FULL", "Release the full payment"],
      ["PARTIAL", "Release part, refund the rest"],
      ["REFUND", "Refund the client"],
      ["REQUEST_REVISION", "Revision requested by an admin"],
      ["NEW_SPLIT", "Set a new split"],
      ["REMOVE_REVIEW", "Remove the review"],
      ["KEEP_REVIEW", "Keep the review"],
      ["CLAIM_REJECTED", "Claim rejected"],
      ["NO_ACTION", "No action"],
    ];
    for (const [value, label] of outcomes) expect(outcomeLabel(value)).toBe(label);

    const kinds: [EvidenceKind, string][] = [
      ["REQUIREMENTS", "Requirements"],
      ["SUBMISSIONS", "Submissions and files"],
      ["REVISIONS", "Revisions"],
      ["DISCUSSION", "Comments and discussion"],
      ["APPROVALS", "Approval history"],
      ["TASK_BOARD", "Task board"],
      ["CHECKINS", "Check-ins"],
      ["SPLIT", "Split"],
      ["REVIEW", "Review"],
      ["GITHUB", "GitHub"],
      ["AGREEMENT", "Agreement"],
      ["PAYMENTS", "Payments"],
    ];
    for (const [value, label] of kinds) expect(evidenceLabel(value)).toBe(label);

    const sides: [Side, string][] = [
      ["OPENER", "Opened the dispute"],
      ["RESPONDENT", "Other side"],
      ["SUBJECT", "The dispute is about them"],
    ];
    for (const [value, label] of sides) expect(sideLabel(value)).toBe(label);
  });

  it("fails loudly on a value it has no words for", () => {
    const unknown = "SOMETHING_NEW" as never;
    for (const fn of [
      disputeStatusLabel,
      disputeStatusTone,
      disputeCategoryLabel,
      outcomeLabel,
      evidenceLabel,
      sideLabel,
    ]) {
      expect(() => (fn as (v: never) => string)(unknown)).toThrow("No label for SOMETHING_NEW");
    }
  });
});
