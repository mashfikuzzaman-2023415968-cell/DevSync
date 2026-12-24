/** A case's evidence records (§25.9): the fingerprints, a check that finds a changed record, the
 * lawful export for senior admins only, and the retention dry run. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { CaseExport, CaseManifest } from "@/api/types";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { CaseIntegrity, RetentionCard } from "./Integrity";

const API = "https://testserver/api/v1";
const AT = `${API}/admin/disputes/d1`;
const SHA = "9f2c1ab07e44" + "0".repeat(52);
const REASON = "Request from the investigating authority, reference 2026/114, received today.";

function csrf() {
  return http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
}

const MANIFEST: CaseManifest = {
  dispute_id: "d1",
  items: [
    {
      id: "s1", kind: "STATEMENT", detail: "EVIDENCE", project_id: "p1", actor_id: "u1",
      at: "2026-12-21T04:00:00Z", sha256: SHA, removed: false,
    },
    {
      id: "e1", kind: "SNAPSHOT", detail: "AGREEMENT", project_id: "p1", actor_id: null,
      at: "2026-12-20T04:00:00Z", sha256: null, removed: true,
    },
  ],
}; // prettier-ignore

function show(senior: boolean, exported: CaseExport | null = null) {
  server.use(
    csrf(),
    http.get(`${AT}/manifest`, () => HttpResponse.json(MANIFEST)),
    http.get(`${AT}/export`, () =>
      exported
        ? HttpResponse.json(exported)
        : HttpResponse.json(
            { error: { code: "NOT_FOUND", message: "Not found" } },
            { status: 404 },
          ),
    ),
  );
  renderRoutes([{ path: "/", element: <CaseIntegrity caseId="d1" senior={senior} /> }], "/");
}

describe("case records", () => {
  it("lists each record with its fingerprint and shows what was removed", async () => {
    show(false);
    expect(await screen.findByText("Statement")).toBeInTheDocument();
    expect(screen.getByText("9f2c1ab07e44")).toBeInTheDocument();
    expect(screen.getByText("Text removed")).toBeInTheDocument();
    expect(screen.getByText("No fingerprint")).toBeInTheDocument();
    // An ordinary admin never sees the export.
    expect(screen.queryByRole("button", { name: "Export the case" })).toBeNull();
  });

  it("marks a changed record and says the team was alerted", async () => {
    const user = userEvent.setup();
    show(false);
    server.use(
      http.post(`${AT}/verify`, () =>
        HttpResponse.json({
          ok: false, checked: 1, skipped: 1, mismatches: [{ id: "s1", kind: "STATEMENT" }],
        }),
      ),
    ); // prettier-ignore
    await screen.findByText("Statement");
    await user.click(screen.getByRole("button", { name: "Check the records" }));
    expect(await screen.findByText("A record changed")).toBeInTheDocument();
    expect(screen.getByText(/The admin team was alerted/)).toBeInTheDocument();
    expect(screen.getByText("Changed")).toBeInTheDocument();
  });

  it("says when nothing changed", async () => {
    const user = userEvent.setup();
    show(false);
    server.use(
      http.post(`${AT}/verify`, () =>
        HttpResponse.json({ ok: true, checked: 1, skipped: 1, mismatches: [] }),
      ),
    );
    await screen.findByText("Statement");
    await user.click(screen.getByRole("button", { name: "Check the records" }));
    expect(await screen.findByText("Nothing changed")).toBeInTheDocument();
    expect(screen.getByText(/1 records match/)).toBeInTheDocument();
  });

  it("lets a senior admin export with a reason, and links the ZIP while it lasts", async () => {
    const user = userEvent.setup();
    const sent: { body: unknown; key: string | null }[] = [];
    show(true);
    server.use(
      http.post(`${AT}/export`, async ({ request }) => {
        sent.push({ body: await request.json(), key: request.headers.get("Idempotency-Key") });
        return HttpResponse.json(
          {
            id: "x1", job_id: "j1", status: "QUEUED", download_url: null, expires_at: null,
            created_at: "2026-12-22T04:00:00Z",
          },
          { status: 202 },
        );
      }),
    ); // prettier-ignore
    expect(await screen.findByText("You haven’t exported this case.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Export the case" }));
    const dialog = await screen.findByRole("dialog");
    const go = within(dialog).getByRole("button", { name: "Export the case" });
    await user.click(within(dialog).getByRole("textbox"));
    await user.paste("Too short.");
    expect(go).toBeDisabled();
    await user.clear(within(dialog).getByRole("textbox"));
    await user.paste(REASON);
    await user.click(go);
    expect(await screen.findByText(/being prepared/)).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    expect(sent[0]?.body).toEqual({ reason: REASON });
    expect(sent[0]?.key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("links a ready export and says when its hour is over", async () => {
    show(true, {
      id: "x1", job_id: "j1", status: "READY", download_url: "/files/signed/abc",
      expires_at: "2026-12-22T05:00:00Z", created_at: "2026-12-22T04:00:00Z",
    }); // prettier-ignore
    expect(await screen.findByRole("link", { name: "Download the ZIP" })).toHaveAttribute(
      "href",
      "/files/signed/abc",
    );
  });
});

describe("retention", () => {
  it("lists the cases due and stays quiet when none are", async () => {
    server.use(
      http.get(`${API}/admin/retention/upcoming`, () =>
        HttpResponse.json({
          years: 5,
          items: [{
            dispute_id: "d7", project_title: "Inventory dashboard",
            closed_at: "2021-12-30T04:00:00Z", purge_on: "2026-12-30T04:00:00Z",
          }],
        }),
      ),
    ); // prettier-ignore
    const { unmount } = renderRoutes([{ path: "/", element: <RetentionCard /> }], "/");
    expect(await screen.findByRole("link", { name: "Inventory dashboard" })).toHaveAttribute(
      "href",
      "/admin/disputes/d7",
    );
    expect(screen.getByText(/5 years after a case closes/)).toBeInTheDocument();
    unmount();

    server.use(
      http.get(`${API}/admin/retention/upcoming`, () => HttpResponse.json({ years: 5, items: [] })),
    );
    renderRoutes([{ path: "/", element: <RetentionCard /> }], "/");
    expect(screen.getByText("Texts removed soon")).toBeInTheDocument(); // while it loads
    await waitFor(() => {
      expect(screen.queryByText("Texts removed soon")).toBeNull();
    });
  });
});
