/** Policies for admins (screen 57): the versions of each document, drafting, editing a section,
 * another admin's save, publishing with a date, a code and the server's refusal, and the legal
 * review. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { Toaster } from "@/components/ui/Toaster";
import { policy, policyHandlers } from "@/test/policies";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { dhakaMidnight, PolicyList, PolicyVersionPage } from "./AdminPolicies";
import { fromDraft, sectionProblem, toDraft } from "./blocks";

const doc = (over: Record<string, unknown> = {}) => ({
  ...policy(),
  id: "d2",
  version: 2,
  status: "DRAFT",
  published_at: null,
  effective_at: null,
  current: false,
  legal_review_note: null,
  accepted_count: 0,
  updated_at: "2026-12-21T06:00:00Z",
  summary_of_changes: "Longer appeals.",
  ...over,
});
const first = doc({
  id: "d1",
  version: 1,
  status: "PUBLISHED",
  current: true,
  effective_at: "2026-12-21T06:00:00Z",
  accepted_count: 1234,
  summary_of_changes: "",
});
const listing = (items: unknown[]) =>
  http.get("*/api/v1/admin/policies", () => HttpResponse.json({ items, min_notice_days: 14 }));
const show = (path: string) =>
  renderRoutes(
    [
      { path: "/admin/policies", element: <PolicyList /> },
      {
        path: "/admin/policies/:documentId",
        element: (
          <>
            <PolicyVersionPage />
            <Toaster />
          </>
        ),
      },
    ],
    path,
  );

describe("blocks as text", () => {
  it("keeps every kind of block through the editor", () => {
    const { sections } = policy();
    expect(fromDraft(toDraft(sections))).toEqual(sections);
  });

  it("names what is wrong with a section", () => {
    const ok = { id: "1", heading: "One", blocks: [] };
    const table = (text: string) => ({ ...ok, blocks: [{ type: "table" as const, text }] });
    expect(sectionProblem(ok, [ok])).toBeNull();
    expect(sectionProblem({ ...ok, id: "final" }, [])).toBeNull();
    expect(sectionProblem({ ...ok, id: "1.a" }, [])).toMatch(/number/);
    expect(sectionProblem({ ...ok, id: "1.2.3.4" }, [])).toMatch(/number/);
    expect(sectionProblem(ok, [ok, ok])).toMatch(/Two sections/);
    expect(sectionProblem({ ...ok, heading: " " }, [])).toMatch(/heading/);
    expect(sectionProblem(table("A | B\n1"), [])).toMatch(/as many cells/);
    expect(sectionProblem(table("A | B"), [])).toMatch(/at least one row/);
    expect(sectionProblem(table("A | B\n1 | 2"), [])).toBeNull();
    const long = { ...ok, blocks: [{ type: "p" as const, text: "x".repeat(4001) }] };
    expect(sectionProblem(long, [])).toMatch(/4,000/);
  });

  it("starts a day at midnight in Dhaka", () => {
    expect(new Date(dhakaMidnight("2027-01-10")).toISOString()).toBe("2027-01-09T18:00:00.000Z");
  });
});

describe("Policies", () => {
  it("lists versions with their state and starts a draft", async () => {
    server.use(
      ...policyHandlers(),
      listing([first]),
      http.post("*/api/v1/admin/policies", () => HttpResponse.json(doc(), { status: 201 })),
    );
    show("/admin/policies");
    expect(await screen.findByText("Current")).toBeInTheDocument();
    expect(screen.getByText("Legal review pending")).toBeInTheDocument();
    expect(screen.getByText("Accepted by 1.2k")).toBeInTheDocument();
    const [start] = screen.getAllByRole("button", { name: "Start a draft" });
    await userEvent.setup().click(start as HTMLElement);
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Rights and dispute policy, version 2 (draft)",
      }),
    ).toBeInTheDocument();
  });

  it("saves an edited section and tells when another admin saved first", async () => {
    let conflict = false;
    const sent: { sections: { heading: string }[]; updated_at: string }[] = [];
    server.use(
      ...policyHandlers(),
      listing([first]),
      http.get("*/api/v1/admin/policies/d2", () => HttpResponse.json(doc())),
      http.patch("*/api/v1/admin/policies/d2", async ({ request }) => {
        const body = (await request.json()) as (typeof sent)[number];
        sent.push(body);
        return conflict
          ? HttpResponse.json({ error: { code: "VERSION_CONFLICT" } }, { status: 409 })
          : HttpResponse.json(doc({ sections: body.sections, updated_at: "2026-12-21T07:00:00Z" }));
      }),
    );
    show("/admin/policies/d2");
    const user = userEvent.setup();
    const heading = await screen.findByLabelText("Heading");
    await user.clear(heading);
    expect(screen.getByText("Give the section a heading.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(sent).toHaveLength(0); // nothing wrong is sent
    await user.type(screen.getByLabelText("Heading"), "About it");
    expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled(); // unsaved changes
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Draft saved")).toBeInTheDocument();
    expect(sent[0]?.sections[0]?.heading).toBe("About it");
    expect(sent[0]?.updated_at).toBe("2026-12-21T06:00:00Z");

    conflict = true;
    await user.type(await screen.findByLabelText("Heading"), "!");
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText("Another admin saved this draft first")).toBeInTheDocument();
    expect(sent[1]?.updated_at).toBe("2026-12-21T07:00:00Z");
  });

  it("adds and removes sections and blocks, and previews the result", async () => {
    server.use(
      ...policyHandlers(),
      listing([first]),
      http.get("*/api/v1/admin/policies/d2", () => HttpResponse.json(doc())),
    );
    show("/admin/policies/d2");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Add a section after this" }));
    await user.click(screen.getByRole("tab", { name: "Preview" }));
    expect(screen.getByText(/Fix the marked sections/)).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Edit" }));
    await user.type(screen.getByLabelText("Number"), "9");
    await user.type(screen.getByLabelText("Heading"), "New part");
    await user.type(screen.getByLabelText("Text"), "Some words.");
    await user.click(screen.getByRole("button", { name: "Add a block" }));
    await user.click(screen.getByRole("button", { name: "Remove block 2" }));
    await user.click(screen.getByRole("tab", { name: "Preview" }));
    expect(screen.getByRole("heading", { name: "9 New part" })).toBeInTheDocument();
    expect(screen.getByText("Some words.")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Remove this section" }));
    await user.click(screen.getByRole("tab", { name: "Preview" }));
    expect(screen.queryByText("Some words.")).not.toBeInTheDocument();
  });

  it("publishes with a date and a code, and shows the server’s refusal", async () => {
    let stage = 0;
    const sent: { material: boolean; effective_at: string }[] = [];
    server.use(
      ...policyHandlers(),
      listing([first]),
      http.get("*/api/v1/admin/policies/d2", () => HttpResponse.json(doc())),
      http.post("*/api/v1/auth/step-up", () => new HttpResponse(null, { status: 204 })),
      http.post("*/api/v1/admin/policies/d2/publish", async ({ request }) => {
        sent.push((await request.json()) as (typeof sent)[number]);
        stage += 1;
        if (stage === 1)
          return HttpResponse.json(
            { error: { code: "VALIDATION_ERROR", fields: { effective_at: "Too soon." } } },
            { status: 422 },
          );
        if (stage === 2)
          return HttpResponse.json({ error: { code: "STEP_UP_REQUIRED" } }, { status: 403 });
        return HttpResponse.json(
          doc({ status: "PUBLISHED", effective_at: "2090-01-01T00:00:00Z" }),
        );
      }),
    );
    show("/admin/policies/d2");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Publish" }));
    const publish = () => screen.getByRole("button", { name: "Publish" });
    await user.click(publish());
    expect(await screen.findByText("Too soon.")).toBeInTheDocument();
    await user.click(publish());
    await user.type(await screen.findByLabelText("Digit 1 of 6"), "123456");
    await user.click(screen.getByRole("button", { name: "Confirm and publish" }));
    expect(await screen.findByText("Scheduled")).toBeInTheDocument();
    expect(sent[2]?.material).toBe(true);
    const days = (Date.parse(sent[2]?.effective_at ?? "") - Date.now()) / 86_400_000;
    expect(days).toBeGreaterThanOrEqual(14);
    expect(days).toBeLessThan(16);
  });

  it("records the legal review of a published version", async () => {
    const note = "Reviewed by an advocate on 4 January 2027.";
    server.use(
      ...policyHandlers(),
      listing([first]),
      http.get("*/api/v1/admin/policies/d1", () => HttpResponse.json(first)),
      http.post("*/api/v1/admin/policies/d1/legal-review", async ({ request }) => {
        expect(await request.json()).toEqual({ note });
        return HttpResponse.json({ ...first, legal_review: "REVIEWED", legal_review_note: note });
      }),
    );
    show("/admin/policies/d1");
    const user = userEvent.setup();
    expect(await screen.findByText("Legal review pending")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save draft" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Record the legal review" }));
    await user.type(screen.getByLabelText(/Who reviewed it/), note);
    await user.click(screen.getByRole("button", { name: "Record the review" }));
    await waitFor(() => {
      expect(screen.getByText(note)).toBeInTheDocument();
    });
    expect(screen.getAllByText("Legal review recorded").length).toBeGreaterThan(0);
  });

  it("shows a version that doesn’t exist and a list that failed", async () => {
    server.use(
      http.get("*/api/v1/admin/policies/nope", () =>
        HttpResponse.json({ error: { code: "NOT_FOUND" } }, { status: 404 }),
      ),
      http.get("*/api/v1/admin/policies", () =>
        HttpResponse.json({ error: { code: "INTERNAL_ERROR" } }, { status: 500 }),
      ),
    );
    show("/admin/policies/nope");
    expect(await screen.findByText("This version doesn’t exist")).toBeInTheDocument();
    show("/admin/policies");
    expect(await screen.findByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });
});
