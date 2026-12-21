/** Policy fixtures and handlers for component tests (§25.4). */
import type { UserEvent } from "@testing-library/user-event";
import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { Policy, PolicyKind, PolicyList, PolicyStatus } from "@/features/policies/api";

const AT = "2026-12-21T06:00:00Z";
export const KINDS: PolicyKind[] = ["RIGHTS_POLICY", "TERMS_OF_USE", "PRIVACY_NOTICE"];
const TITLES = {
  RIGHTS_POLICY: "Worker & Client Rights, Responsibilities and Dispute Resolution Policy",
  TERMS_OF_USE: "Terms of use",
  PRIVACY_NOTICE: "Privacy notice",
};

export function policy(kind: PolicyKind = "RIGHTS_POLICY", over: Partial<Policy> = {}): Policy {
  return {
    kind,
    version: 1,
    title: TITLES[kind],
    summary_of_changes: "",
    material: true,
    published_at: AT,
    effective_at: AT,
    current: true,
    legal_review: "PENDING",
    legal_reviewed_at: null,
    sha256: "0".repeat(64),
    versions: [1],
    sections: [
      { id: "0", heading: "About this policy", blocks: [{ type: "note", text: "Proposed." }] },
      { id: "1", heading: "Purpose", blocks: [{ type: "p", text: "Fair <b>rules</b>." }] },
      {
        id: "1.1",
        heading: "Definitions",
        blocks: [
          { type: "ul", items: ["Client", "Developer"] },
          { type: "ol", items: ["First", "Second"] },
          { type: "table", head: ["Issue", "Outcome"], rows: [["Late work", "More time"]] },
        ],
      },
    ],
    ...over,
  };
}

export const list: PolicyList = {
  items: KINDS.map((kind) => {
    const row = policy(kind);
    return {
      kind: row.kind,
      version: row.version,
      title: row.title,
      summary_of_changes: row.summary_of_changes,
      material: row.material,
      published_at: row.published_at,
      effective_at: row.effective_at,
      current: row.current,
      legal_review: row.legal_review,
    };
  }),
  acceptance: (["CLIENT", "DEVELOPER", "ADMIN"] as const).map((role) => ({
    role,
    policy: "I have read and understood the policy.",
    acknowledgement: `As a ${role.toLowerCase()}, I acknowledge:`,
    items: [{ key: "one", text: `My ${role.toLowerCase()} duties.` }],
  })),
};

export const accepted: PolicyStatus = {
  satisfied: true,
  required: [],
  upcoming: [],
  acceptances: KINDS.map((kind) => ({
    kind,
    version: 1,
    title: TITLES[kind],
    role: "CLIENT",
    accepted_at: AT,
  })),
};
export const nothingAccepted: PolicyStatus = {
  satisfied: false,
  required: KINDS.map((kind) => ({
    kind,
    version: 1,
    title: TITLES[kind],
    summary_of_changes: "",
    effective_at: AT,
  })),
  upcoming: [],
  acceptances: [],
};

/** Signing up or accepting needs the list, the documents and a CSRF cookie. */
export const policyHandlers = () => [
  http.get("*/api/v1/policies", () => HttpResponse.json(list)),
  http.get("*/api/v1/policies/:kind/versions/:version", ({ params }) =>
    HttpResponse.json(policy(params.kind as PolicyKind, { version: Number(params.version) })),
  ),
  http.get("*/api/v1/policies/:kind", ({ params }) =>
    HttpResponse.json(policy(params.kind as PolicyKind)),
  ),
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  }),
];

/** Open the policy, close it and tick both boxes, as a person does. */
export async function acceptBoxes(user: UserEvent) {
  await user.click(await screen.findByRole("button", { name: /Read the rights and dispute/ }));
  await user.click(await screen.findByRole("button", { name: "Close" }));
  await user.click(screen.getByRole("checkbox", { name: /I have read and understood/ }));
  await user.click(screen.getByRole("checkbox", { name: /I acknowledge/ }));
}
