import { describe, expect, it } from "vitest";

import type { DisputeCategory, DisputeOutcomeKind, DisputeStatus, EvidenceKind } from "@/api/types";

import {
  appealPartLabel,
  appealResultLabel,
  disputeCategoryLabel,
  disputeStatusLabel,
  disputeStatusTone,
  evidenceLabel,
  findingLabel,
  offerLabel,
  outcomeLabel,
  resultLabel,
  sideLabel,
  statementLabel,
  termLabel,
  wishLabel,
  type Side,
} from "./labels";

// The words repeat backend/app/core/dispute_labels.py (D284).
describe("dispute labels", () => {
  it("names every status with its tone", () => {
    const statuses: [DisputeStatus, string, string][] = [
      ["OPEN", "Opening", "warning"],
      ["EVIDENCE", "Formal case", "warning"],
      ["UNDER_REVIEW", "Under investigation", "info"],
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
      ["MILESTONE_QUALITY", "Deliverable"],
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
      ["UPHOLD_CHANGES", "Uphold the change request"],
      ["EXTENSION", "More time"],
      ["REVISED_SCOPE", "Agree the new scope first"],
      ["FUND_BY", "Pay by a set date"],
      ["HANDOVER", "Arrange a handover"],
      ["TERMINATION", "End the project"],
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

  it("names what people ask for, results, statements, offers, findings and appeals", () => {
    expect(wishLabel("MEASURE")).toBe("A warning or another measure");
    expect(wishLabel("EXTENSION")).toBe("More time");
    expect(wishLabel("Please pay us")).toBe("Please pay us"); // asked before Phase 14, in words
    expect(wishLabel("toString")).toBe("toString");
    expect(resultLabel("RETURNED")).toBe("Sent back for a new investigation");
    expect(resultLabel("REFUND")).toBe("Refund the client");
    expect((["NEGOTIATION", "STATEMENT", "INFO_ANSWER"] as const).map(statementLabel)).toEqual([
      "Direct resolution",
      "Statement",
      "Answer to a question",
    ]);
    expect(
      (["OPEN", "ACCEPTED", "DECLINED", "WITHDRAWN", "LAPSED"] as const).map(offerLabel),
    ).toEqual([
      "Waiting for an answer",
      "Accepted",
      "Declined",
      "Withdrawn",
      "Ended with the stage",
    ]);
    expect((["CLIENT", "DEVELOPER", "BOTH", "NONE"] as const).map(findingLabel)).toEqual([
      "The client",
      "The developer",
      "Both sides",
      "Nobody",
    ]);
    expect(
      (["FINDINGS", "OUTCOME", "SANCTION", "PROCEDURE"] as const).map(appealPartLabel),
    ).toEqual(["The findings", "The outcome", "The sanction", "The procedure"]);
    expect(
      (["CONFIRMED", "MODIFIED", "REVERSED", "RETURNED"] as const).map(appealResultLabel),
    ).toEqual(["Confirmed", "Changed", "Reversed", "Sent back for a new investigation"]);
  });

  it("words a cited term", () => {
    expect(termLabel("m2.c1")).toBe("Milestone 2, criterion 1");
    expect(termLabel("m1.d3")).toBe("Milestone 1, deliverable 3");
    expect(termLabel("budget_paisa")).toBe("Budget paisa");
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
      statementLabel,
      offerLabel,
      findingLabel,
      appealPartLabel,
      appealResultLabel,
    ]) {
      expect(() => (fn as (v: never) => string)(unknown)).toThrow("No label for SOMETHING_NEW");
    }
  });
});
