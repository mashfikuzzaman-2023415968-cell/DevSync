/** Policies on screen (§25.4): the public pages and their states, the acceptance screen, the
 * sheet that opens when an action needs an acceptance and retries it once, and Settings → Legal. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { api, upload } from "@/api/client";
import { askForAcceptance, onPolicyRequired } from "@/lib/policyGate";
import { acceptBoxes, accepted, nothingAccepted, policy, policyHandlers } from "@/test/policies";
import { Probe, renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import AcceptPage from "./AcceptPage";
import { LegalCard } from "./LegalCard";
import PolicyGate from "./PolicyGate";
import { RightsPolicyPage, versionParam } from "./PolicyPage";

const me = (policies_accepted: boolean) =>
  http.get("*/api/v1/me", () =>
    HttpResponse.json({ id: "u1", role: "CLIENT", status: "ACTIVE", policies_accepted }),
  );
const status = (body: unknown) =>
  http.get("*/api/v1/me/policy-status", () => HttpResponse.json(body as object));
const refused = () =>
  HttpResponse.json(
    { error: { code: "POLICY_ACCEPTANCE_REQUIRED", message: "Read and accept the policies." } },
    { status: 403 },
  );

describe("a policy page", () => {
  const show = (path = "/policies/rights") =>
    renderRoutes([{ path: "/policies/rights", element: <RightsPolicyPage /> }], path);

  it("shows the current version as text, its status, the banner and a download", async () => {
    server.use(...policyHandlers());
    show();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Worker & Client");
    expect(screen.getByText("Current version")).toBeInTheDocument();
    expect(screen.getByText(/pending review by a qualified lawyer/)).toBeInTheDocument();
    expect(screen.getByText("Fair <b>rules</b>.")).toBeInTheDocument(); // never markup
    expect(screen.getByRole("heading", { level: 2, name: "About this policy" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 3, name: "1.1 Definitions" })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "Outcome" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download as text" })).toHaveAttribute(
      "href",
      "/api/v1/policies/RIGHTS_POLICY/versions/1/download",
    );
  });

  it("opens an older version from the URL and says it was replaced", async () => {
    server.use(
      http.get("*/api/v1/policies/RIGHTS_POLICY/versions/1", () =>
        HttpResponse.json(policy("RIGHTS_POLICY", { current: false, versions: [2, 1] })),
      ),
    );
    show("/policies/rights?version=1");
    expect(await screen.findByText("Older version")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read the current version" })).toHaveAttribute(
      "href",
      "/policies/rights",
    );
  });

  it("says when a version isn’t in effect yet and what changed", async () => {
    server.use(
      http.get("*/api/v1/policies/RIGHTS_POLICY/versions/2", () =>
        HttpResponse.json(
          policy("RIGHTS_POLICY", {
            version: 2,
            current: false,
            effective_at: "2090-01-01T00:00:00Z",
            summary_of_changes: "Longer appeals.",
          }),
        ),
      ),
    );
    show("/policies/rights?version=2");
    expect(await screen.findByText("Not in effect yet")).toBeInTheDocument();
    expect(screen.getByText("What changed: Longer appeals.")).toBeInTheDocument();
  });

  it("offers the current version for an unknown one, and a retry after an error", async () => {
    let up = false;
    server.use(
      http.get("*/api/v1/policies/RIGHTS_POLICY/versions/9", () =>
        HttpResponse.json({ error: { code: "NOT_FOUND" } }, { status: 404 }),
      ),
      http.get("*/api/v1/policies/RIGHTS_POLICY", () =>
        up
          ? HttpResponse.json(policy())
          : HttpResponse.json({ error: { code: "INTERNAL_ERROR" } }, { status: 500 }),
      ),
    );
    show("/policies/rights?version=9");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "Open the current version" }));
    const again = await screen.findByRole("button", { name: /Try again/ });
    up = true;
    await user.click(again);
    expect(await screen.findByText("Current version")).toBeInTheDocument();
  });

  it("reads only a plain number as a version", () => {
    expect(["2", "0", "-1", "1e3", "", null].map(versionParam)).toEqual([
      2,
      null,
      null,
      null,
      null,
      null,
    ]);
  });
});

describe("the acceptance screen", () => {
  const show = () =>
    renderRoutes(
      [
        { path: "/policies/accept", element: <AcceptPage /> },
        { path: "/client/projects", element: <Probe label="my projects" /> },
      ],
      "/policies/accept?return_to=%2Fclient%2Fprojects",
    );

  it("needs the policy opened and both boxes, then goes where the person was going", async () => {
    const sent: unknown[] = [];
    let done = false;
    server.use(
      ...policyHandlers(),
      status(nothingAccepted),
      http.get("*/api/v1/me", () =>
        HttpResponse.json({ id: "u1", role: "CLIENT", status: "ACTIVE", policies_accepted: done }),
      ),
      http.post("*/api/v1/me/policy-acceptances", async ({ request }) => {
        sent.push(await request.json());
        done = true;
        return HttpResponse.json(accepted);
      }),
    );
    show();
    const user = userEvent.setup();
    const box = await screen.findByRole("checkbox", { name: /I have read and understood/ });
    expect(box).toBeDisabled();
    expect(screen.getByText("Open the rights and dispute policy to continue.")).toBeVisible();
    expect(screen.getByText(/My client duties/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept and continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("tick both boxes");
    expect(sent).toEqual([]);

    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Accept and continue" }));
    expect(await screen.findByText("my projects")).toBeInTheDocument();
    expect(sent).toEqual([
      {
        versions: { RIGHTS_POLICY: 1, TERMS_OF_USE: 1, PRIVACY_NOTICE: 1 },
        accept_policy: true,
        accept_role: true,
      },
    ]);
  });

  it("returns the focus to the link after reading", async () => {
    server.use(...policyHandlers(), status(nothingAccepted), me(false));
    show();
    const user = userEvent.setup();
    const link = await screen.findByRole("button", { name: /Read the terms of use/ });
    await user.click(link);
    const sheet = await screen.findByRole("dialog", { name: "Terms of use" });
    expect(await within(sheet).findByText(/pending review/)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(link).toHaveFocus();
    });
    // Another document doesn't open the rights policy's box.
    expect(screen.getByRole("checkbox", { name: /I have read/ })).toBeDisabled();
  });

  it("shows what changed in an update and starts over when a version is outdated", async () => {
    server.use(
      ...policyHandlers(),
      me(false),
      status({
        ...accepted,
        satisfied: false,
        required: [
          { ...nothingAccepted.required[0], version: 2, summary_of_changes: "Longer appeals." },
        ],
      }),
      http.post("*/api/v1/me/policy-acceptances", () =>
        HttpResponse.json(
          { error: { code: "POLICY_VERSION_OUTDATED", message: "A policy changed." } },
          { status: 409 },
        ),
      ),
    );
    show();
    expect(await screen.findByRole("heading", { name: "Our policies changed" })).toBeVisible();
    expect(screen.getByText("Longer appeals.")).toBeInTheDocument();
    const user = userEvent.setup();
    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Accept and continue" }));
    expect(await screen.findByText("A policy changed.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /I have read/ })).toBeDisabled();
  });
});

describe("the gate sheet", () => {
  it("opens on a refused action and sends it again once after accepting", async () => {
    let open = false;
    let calls = 0;
    server.use(
      ...policyHandlers(),
      me(false),
      status(nothingAccepted),
      http.post("*/api/v1/me/policy-acceptances", () => {
        open = true;
        return HttpResponse.json(accepted);
      }),
      http.post("*/api/v1/comments", () => {
        calls += 1;
        return open ? HttpResponse.json({ id: "c1" }, { status: 201 }) : refused();
      }),
    );
    renderRoutes([{ path: "/", element: <PolicyGate /> }], "/");
    const answer = api<{ id: string }>("/comments", { method: "POST", body: {} });
    expect(await screen.findByRole("dialog", { name: /Accept the policies/ })).toBeVisible();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Read the rights and dispute/ }));
    const close = await screen.findAllByRole("button", { name: "Close" });
    await user.click(close[close.length - 1] as HTMLElement);
    await user.click(await screen.findByRole("checkbox", { name: /I have read/ }));
    await user.click(screen.getByRole("checkbox", { name: /I acknowledge/ }));
    await user.click(screen.getByRole("button", { name: "Accept and continue" }));
    expect(await answer).toEqual({ id: "c1" });
    expect(calls).toBe(2);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("passes the refusal on when the sheet is closed", async () => {
    server.use(
      ...policyHandlers(),
      me(false),
      status(nothingAccepted),
      http.post("*/api/v1/comments", refused),
    );
    renderRoutes([{ path: "/", element: <PolicyGate /> }], "/");
    const answer = api("/comments", { method: "POST", body: {} }).catch((e: unknown) => e);
    await screen.findByRole("dialog");
    await userEvent.setup().click(screen.getByRole("button", { name: "Close" }));
    expect(await answer).toMatchObject({ code: "POLICY_ACCEPTANCE_REQUIRED" });
  });

  it("asks once for several refusals, retries once only, and does nothing unmounted", async () => {
    expect(await askForAcceptance()).toBe(false);
    const ask = vi.fn(() => Promise.resolve(true));
    const stop = onPolicyRequired(ask);
    expect(await Promise.all([askForAcceptance(), askForAcceptance()])).toEqual([true, true]);
    expect(ask).toHaveBeenCalledTimes(1);
    let calls = 0;
    server.use(
      ...policyHandlers(),
      http.post("*/api/v1/projects/p1/files", () => {
        calls += 1;
        return refused();
      }),
    );
    await expect(upload("/projects/p1/files", new FormData())).rejects.toMatchObject({
      code: "POLICY_ACCEPTANCE_REQUIRED",
    });
    expect(calls).toBe(2);
    stop();
    expect(await askForAcceptance()).toBe(false);
  });
});

describe("Settings → Legal", () => {
  const show = () => renderRoutes([{ path: "/", element: <LegalCard /> }], "/");

  it("lists the acceptances with their version, date and download", async () => {
    server.use(status(accepted));
    show();
    const link = await screen.findByRole("link", {
      name: "Rights and dispute policy, version 1",
    });
    expect(link).toHaveAttribute("href", "/policies/rights?version=1");
    expect(screen.getAllByText(/^Accepted 21 Dec 2026/)).toHaveLength(3);
    expect(
      screen.getByRole("link", { name: "Download the privacy notice, version 1" }),
    ).toHaveAttribute("href", "/api/v1/policies/PRIVACY_NOTICE/versions/1/download");
  });

  it("says what is missing and what is coming, and retries an error", async () => {
    let up = false;
    server.use(
      http.get("*/api/v1/me/policy-status", () =>
        up
          ? HttpResponse.json({
              ...nothingAccepted,
              upcoming: [{ ...nothingAccepted.required[0], version: 2 }],
            })
          : HttpResponse.json({ error: { code: "INTERNAL_ERROR" } }, { status: 500 }),
      ),
    );
    show();
    const again = await screen.findByRole("button", { name: /Try again/ });
    up = true;
    await userEvent.setup().click(again);
    expect(await screen.findByRole("link", { name: "Read and accept them" })).toBeVisible();
    expect(screen.getByText("Nothing accepted yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read it now" })).toHaveAttribute(
      "href",
      "/policies/rights?version=2",
    );
  });
});
