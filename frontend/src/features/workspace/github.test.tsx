/** The Evidence tab's GitHub card (D316–D320, D328): every sync state in the backend's words, the
 * numbers kept after a failure, linking and refusing an address, who sees what, and when Sync
 * opens again. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { GithubEvidence, GithubMember } from "@/api/types";
import { Toaster } from "@/components/ui/Toaster";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { GithubCard } from "./GithubCard";
import { BAD_REPO_URL, EVIDENCE_NOTE, SYNC, syncText, type SyncStatus } from "./githubLabels";
import WorkspaceLayout from "./WorkspaceLayout";

const API = "https://testserver/api/v1";
const PID = "7a0f6b2c-1d3e-4f5a-8b6c-9d0e1f2a3b4c";
const REPO = "https://github.com/devsync-demo/inventory-dashboard";
const team = {
  project_id: PID, project_title: "Inventory dashboard", project_status: "IN_PROGRESS",
  project_version: 3, team_id: "t", team_status: "ACTIVE", lead_member_id: "m1", view: "member",
  members: [{ id: "m2", developer_id: "u2", display_name: "Imran Hossain", status: "ACTIVE", is_lead: false }],
  my_member_id: "m2", lead_change_requests: [],
}; // prettier-ignore
const stats = { merged_prs: 4, opened_prs: 5, reviews_given: 3, active_days: 9, commits: 31 };
const member = (id: string, name: string, over: Partial<GithubMember> = {}): GithubMember => ({
  member: { id, name },
  github_username: name.split(" ")[0]?.toLowerCase() ?? "",
  username_shared: false,
  stats,
  ...over,
});
const sync = (over: Partial<GithubEvidence["sync"]> = {}): GithubEvidence["sync"] => ({
  status: "OK",
  last_synced_at: "2026-12-10T05:00:00Z",
  next_try_at: null,
  manual_allowed_at: null,
  ...over,
});
const github = (over: Partial<GithubEvidence> = {}): GithubEvidence => ({
  repo_url: REPO,
  can_link: false,
  can_sync: true,
  sync: sync(),
  members: [member("u1", "Nadia Rahman"), member("u2", "Imran Hossain")],
  unlinked: [],
  ...over,
});

/** The card inside its workspace; `state.data` is what the server answers from then on. */
function show(data: GithubEvidence) {
  const state = { data };
  server.use(
    http.get("*/api/v1/auth/csrf", () => {
      document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
      return HttpResponse.json({ csrf_token: "t.s" });
    }),
    http.get(`${API}/projects/${PID}/disputes`, () =>
      HttpResponse.json({ items: [], next_cursor: null }),
    ),
    http.get(`${API}/projects/${PID}/team`, () => HttpResponse.json(team)),
    http.get(`${API}/projects/${PID}/github`, () => HttpResponse.json(state.data)),
  );
  renderRoutes(
    [
      {
        path: "/w/:projectId",
        element: (
          <>
            <WorkspaceLayout />
            <Toaster />
          </>
        ),
        children: [{ path: "evidence", element: <GithubCard projectId={PID} /> }],
      },
    ],
    `/w/${PID}/evidence`,
  );
  return state;
}

describe("the sync vocabulary", () => {
  const words = readFileSync("../backend/app/core/coding_labels.py", "utf-8");
  it.each(Object.entries(SYNC))("%s is the backend’s: %s", (status, text) => {
    expect(words).toContain(`GithubSyncStatus.${status}: "${text.replaceAll("’", "'")}"`);
  });
  it("is the address message too", () => {
    expect(readFileSync("../backend/app/core/github_rules.py", "utf-8")).toContain(BAD_REPO_URL);
  });
});

describe("GithubCard", () => {
  it.each<SyncStatus>([
    "NEVER", "RUNNING", "OK", "PARTIAL", "RATE_LIMITED", "UNAVAILABLE", "NOT_FOUND", "FAILED",
  ])("says how the sync went: %s", async (status) => {
    const s = sync({
      status,
      next_try_at: status === "RATE_LIMITED" ? "2099-01-04T06:00:00Z" : null,
      last_synced_at: status === "NEVER" ? null : "2026-12-10T05:00:00Z",
    });
    show(github({ sync: s }));
    expect(await screen.findByText(syncText(s))).toBeInTheDocument();
    expect(syncText(s)).not.toContain("{");
    // A failure keeps the numbers and says how old they are.
    expect(screen.getByRole("table")).toBeInTheDocument();
    const old = screen.queryByText(/The numbers are from 10 Dec 2026/);
    if (status === "NEVER" || status === "OK") expect(old).not.toBeInTheDocument();
    else expect(old).toBeInTheDocument();
  }); // prettier-ignore

  it("shows each member’s numbers, the note and who isn’t linked to anybody", async () => {
    show(
      github({
        members: [
          member("u1", "Nadia Rahman"),
          member("u3", "Farhana Islam", { github_username: null, stats: null }),
        ],
        unlinked: [
          { login: "dependabot[bot]", pull_requests: 2, reviews: 0, commits: 1 },
          { login: null, pull_requests: 0, reviews: 0, commits: 3 },
        ],
      }),
    );
    const nadia = await screen.findByRole("row", { name: /Nadia Rahman/ });
    expect(
      within(nadia)
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["4", "5", "3", "9", "31"]);
    expect(screen.getByRole("row", { name: /Farhana Islam/ })).toHaveTextContent(
      "No GitHub username",
    );
    expect(screen.getByText(EVIDENCE_NOTE)).toBeInTheDocument();
    expect(screen.getByText("Not linked to a team member")).toBeInTheDocument();
    expect(screen.getByText("@dependabot[bot]").closest("li")).toHaveTextContent(
      "2 pull requests, 1 commit",
    );
    expect(screen.getByText("People without a GitHub account")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /devsync-demo\/inventory-dashboard/ });
    expect(link).toHaveAttribute("href", REPO);
    expect(link).toHaveAttribute("rel", "noreferrer noopener");
  });

  it("offers a member neither the form nor a change", async () => {
    show(github());
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Change repository" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove repository" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sync now" })).toBeEnabled();
  });

  it("tells a member without a repository who can link one", async () => {
    show(github({ repo_url: null, can_sync: false, sync: sync({ status: "NEVER" }) }));
    expect(await screen.findByText("No repository linked")).toBeInTheDocument();
    expect(screen.queryByLabelText("GitHub repository")).not.toBeInTheDocument();
  });

  it("asks you for your GitHub username, or says that two members gave the same", async () => {
    const state = show(
      github({ members: [member("u2", "Imran Hossain", { github_username: null })] }),
    );
    expect(await screen.findByText(/Add your GitHub username in/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "your profile" })).toHaveAttribute(
      "href",
      "/dev/profile",
    );
    expect(state.data.members).toHaveLength(1);
  });

  it("says when a username is shared", async () => {
    show(github({ members: [member("u2", "Imran Hossain", { username_shared: true })] }));
    expect(await screen.findByText(/counts for neither of you/)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /given by two members/ })).toBeInTheDocument();
  });

  it("links a repository, showing the server’s refusal at the field", async () => {
    const user = userEvent.setup();
    const none = github({ repo_url: null, can_link: true, can_sync: false, members: [] });
    const state = show(none);
    const sent: unknown[] = [];
    server.use(
      http.put(`${API}/projects/${PID}/github`, async ({ request }) => {
        const body = (await request.json()) as { repo_url: string };
        sent.push(body);
        if (!body.repo_url.startsWith("https://github.com/"))
          return HttpResponse.json(
            { error: { code: "VALIDATION_ERROR", message: "x", fields: { repo_url: BAD_REPO_URL } } },
            { status: 422 },
          );
        state.data = github({ can_link: true, sync: sync({ status: "NEVER", last_synced_at: null }) });
        return HttpResponse.json(state.data);
      }),
    );
    const field = await screen.findByLabelText("GitHub repository");
    await user.type(field, "https://github.com@evil.com/a/b");
    await user.click(screen.getByRole("button", { name: "Link repository" }));
    expect(await screen.findByText(BAD_REPO_URL)).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    await user.clear(field);
    await user.type(field, ` ${REPO} `);
    await user.click(screen.getByRole("button", { name: "Link repository" }));
    expect(await screen.findByText("Not synced yet")).toBeInTheDocument();
    expect(sent.at(-1)).toEqual({ repo_url: REPO });
  }); // prettier-ignore

  it("changes or removes it, saying what is deleted", async () => {
    const user = userEvent.setup();
    const state = show(github({ can_link: true }));
    const sent: unknown[] = [];
    server.use(
      http.put(`${API}/projects/${PID}/github`, async ({ request }) => {
        sent.push(await request.json());
        state.data = github({ repo_url: null, can_link: true, can_sync: false, members: [] });
        return HttpResponse.json(state.data);
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Change repository" }));
    expect(screen.getByText(/removes what was synced from the old repository/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("GitHub repository")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove repository" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Everything synced from it is deleted");
    await user.click(within(dialog).getByRole("button", { name: "Remove repository" }));
    expect(await screen.findByLabelText("GitHub repository")).toBeInTheDocument();
    expect(sent).toEqual([{ repo_url: null }]);
  });

  it("syncs: follows the job, then shows the new numbers", async () => {
    const user = userEvent.setup();
    const state = show(github({ sync: sync({ status: "NEVER", last_synced_at: null }) }));
    server.use(
      http.post(`${API}/projects/${PID}/github/sync`, () =>
        HttpResponse.json({ job_id: "j1" }, { status: 202 }),
      ),
      http.get(`${API}/jobs/j1`, () => {
        state.data = github({ sync: sync({ status: "PARTIAL" }) });
        return HttpResponse.json({ id: "j1", status: "SUCCEEDED" });
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Sync now" }));
    expect(await screen.findByText(SYNC.PARTIAL)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Sync now" })).toBeEnabled();
    });
  });

  it("says when you can sync again, and what a refusal was", async () => {
    const user = userEvent.setup();
    const state = show(github());
    server.use(
      http.post(`${API}/projects/${PID}/github/sync`, () => {
        state.data = github({ sync: sync({ manual_allowed_at: "2099-01-04T06:00:00Z" }) });
        return HttpResponse.json(
          { error: { code: "RATE_LIMITED", message: "Too many attempts." } },
          { status: 429 },
        );
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Sync now" }));
    expect(await screen.findByText("Not synced")).toBeInTheDocument();
    expect(await screen.findByText(/You can sync again at 4 Jan 2099, 12:00/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sync now" })).toBeDisabled();
  });

  it("offers no sync once the work has ended", async () => {
    show(github({ can_sync: false }));
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Sync now" })).not.toBeInTheDocument();
  });

  it("explains a failed load", async () => {
    show(github());
    server.use(
      http.get(`${API}/projects/${PID}/github`, () =>
        HttpResponse.json({ error: { code: "INTERNAL_ERROR", message: "x" } }, { status: 500 }),
      ),
    );
    expect(await screen.findByText("The GitHub evidence didn’t load")).toBeInTheDocument();
  });
});
