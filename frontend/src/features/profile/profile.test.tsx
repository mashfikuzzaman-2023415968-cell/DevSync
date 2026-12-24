/** Profile, portfolio, challenges, timed test and public profile screens (spec §17 Phase 3). */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import ChallengesPage from "@/features/challenges/ChallengesPage";
import TestPage from "@/features/challenges/TestPage";
import SettingsPage from "@/features/account/SettingsPage";
import { server } from "@/test/server";
import { Probe, renderRoutes } from "@/test/render";
import ProfilePage from "./ProfilePage";
import PublicProfilePage from "./PublicProfilePage";
import {
  aboutSchema,
  isGithubUsername,
  isHttpsUrl,
  itemSchema,
  reviewSchema,
  todayInDhaka,
} from "./schemas";
import { changedFields, sameValue } from "./useAutosave";

const ME = {
  id: "dev-1",
  email: "nadia@example.com",
  phone_e164: "+8801712345678",
  display_name: "Nadia Rahman",
  role: "DEVELOPER",
  status: "ACTIVE",
  email_verified: true,
  phone_verified: true,
  totp_enabled: false,
  totp_verified: false,
  policies_accepted: true,
  created_at: "2026-10-01T00:00:00Z",
};
const SKILLS = [
  { id: "s-react", name: "React", domain: "FRONTEND" },
  { id: "s-pg", name: "PostgreSQL", domain: "DATABASE" },
];
const PROFILE = {
  headline: "React developer",
  bio: "",
  hours_per_week: 20,
  github_username: null,
  timezone: "Asia/Dhaka",
  visibility: "PUBLIC",
  skills: [{ skill_id: "s-react", name: "React", domain: "FRONTEND", self_level: 4 }],
  updated_at: null,
  version: 3,
};
const item = (id: string, title: string, position: number) => ({
  id,
  title,
  description: "",
  url: null,
  skill_ids: [],
  position,
  images: [],
});
const TEST = {
  id: "t-react",
  skill_id: "s-react",
  skill_name: "React",
  title: "React fundamentals",
  question_count: 2,
  time_limit_seconds: 600,
  last_score: null,
  last_attempt_at: null,
  next_attempt_at: null,
  open_attempt_id: null,
};
const ATTEMPT = {
  id: "a-1",
  test_id: "t-react",
  title: "React fundamentals",
  started_at: new Date().toISOString(),
  deadline_at: new Date(Date.now() + 600_000).toISOString(),
  server_now: new Date().toISOString(),
  submitted_at: null,
  score: null,
  questions: [
    {
      id: "q1",
      ordinal: 0,
      text: "Which hook runs effects?",
      options: ["useMemo", "useEffect", "useRef", "useId"],
    },
    {
      id: "q2",
      ordinal: 1,
      text: "What does JSX compile to?",
      options: ["HTML", "Function calls", "CSS", "JSON"],
    },
  ],
  answers: {},
};

const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const base = (over: { portfolio?: unknown[]; me?: object | null } = {}) => [
  csrf(),
  http.get("*/api/v1/me", () =>
    over.me === null
      ? HttpResponse.json({ error: { code: "UNAUTHENTICATED" } }, { status: 401 })
      : HttpResponse.json({ ...ME, ...over.me }),
  ),
  http.get("*/api/v1/skills", () => HttpResponse.json(SKILLS)),
  http.get("*/api/v1/me/developer-profile", () => HttpResponse.json(PROFILE)),
  http.get("*/api/v1/me/portfolio", () => HttpResponse.json(over.portfolio ?? [])),
  http.get("*/api/v1/me/certificates", () => HttpResponse.json([])),
  http.get("*/api/v1/me/external-reviews", () => HttpResponse.json([])),
  http.get("*/api/v1/skill-tests", () => HttpResponse.json([TEST])),
];

describe("profile schemas", () => {
  it("accepts https only and GitHub username rules", () => {
    expect(isHttpsUrl("")).toBe(true);
    expect(isHttpsUrl("https://example.com/a?b=1")).toBe(true);
    expect(isHttpsUrl("https://shop.example.com:8443/work/it")).toBe(true);
    // Same rule as the server: these used to pass the form and fail on save.
    for (const bad of [
      "http://example.com",
      "javascript:alert(1)",
      "https://",
      "https://a b.com",
      "https://example.com?ref=x",
      "https://example.com#work",
      "https://my_site.example.com",
      "https://example.com/it's",
    ])
      expect(isHttpsUrl(bad)).toBe(false);
    expect(isGithubUsername("nadia-dev")).toBe(true);
    expect(isGithubUsername("a--b")).toBe(true); // GitHub and the server allow it
    for (const bad of ["-x", "x-", "a_b", "a".repeat(40)])
      expect(isGithubUsername(bad)).toBe(false);
  });

  it("counts text and ratings the way the server does", () => {
    // 2,000 precomposed "য়" are 4,000 characters for the server (NFC splits each in two).
    const bangla = aboutSchema.safeParse({
      headline: "",
      bio: "য়".repeat(1001),
      hours_per_week: 20,
      github_username: "",
      timezone: "Asia/Dhaka",
      visibility: "PUBLIC",
    });
    expect(bangla.success).toBe(false);
    // 41 emoji are 41 characters (the browser's own count says 82).
    expect(
      itemSchema.safeParse({ title: "🙂".repeat(41), description: "", url: "", skill_ids: [] })
        .success,
    ).toBe(true);
    const review = { source: "Upwork", scale: 5, project_date: "2026-01-01" };
    expect(reviewSchema.safeParse({ ...review, rating: 4.88 }).success).toBe(true);
    expect(reviewSchema.safeParse({ ...review, rating: 4.875 }).success).toBe(false);
  });

  it("bounds hours, headline length and review dates", () => {
    const ok = {
      headline: "",
      bio: "",
      hours_per_week: 1,
      github_username: "",
      timezone: "Asia/Dhaka",
      visibility: "PUBLIC",
    };
    expect(aboutSchema.safeParse(ok).success).toBe(true);
    expect(aboutSchema.safeParse({ ...ok, hours_per_week: 0 }).success).toBe(false);
    expect(aboutSchema.safeParse({ ...ok, hours_per_week: 81 }).success).toBe(false);
    expect(aboutSchema.safeParse({ ...ok, headline: "x".repeat(121) }).success).toBe(false);
    expect(
      itemSchema.safeParse({ title: "  ", description: "", url: "", skill_ids: [] }).success,
    ).toBe(false);
    const review = { source: "Upwork", rating: "4.8", scale: "5", project_date: "2026-01-01" };
    expect(reviewSchema.safeParse(review).success).toBe(true);
    expect(reviewSchema.safeParse({ ...review, rating: "6" }).success).toBe(false);
    expect(reviewSchema.safeParse({ ...review, project_date: "2999-01-01" }).success).toBe(false);
  });

  it("autosave sends only changed fields", () => {
    expect(changedFields({ a: 1, b: "x" }, { a: 1, b: "y" })).toEqual({ b: "x" });
    expect(changedFields({ a: 1 }, { a: 1 })).toEqual({});
  });

  it("uses the Dhaka calendar date for 'today' (02:00 Dhaka is still yesterday in UTC)", () => {
    expect(todayInDhaka(new Date("2026-10-23T20:00:00Z"))).toBe("2026-10-24");
    expect(todayInDhaka(new Date("2026-10-23T17:59:00Z"))).toBe("2026-10-23");
  });

  it("compares values the way the server stores them", () => {
    expect(sameValue("30", 30)).toBe(true);
    expect(sameValue(30, 30)).toBe(true);
    expect(sameValue("31", 30)).toBe(false);
    expect(sameValue("", 0)).toBe(false);
    expect(sameValue("Hello ", "Hello")).toBe(true);
    expect(sameValue(" a b ", "a b")).toBe(true);
    expect(sameValue("a  b", "a b")).toBe(false);
    expect(sameValue(null, "")).toBe(false);
    expect(changedFields({ h: "30", t: "x " }, { h: 30, t: "x" })).toEqual({});
  });
});

describe("ProfilePage", () => {
  it("autosaves the headline with only that field and says Saved", async () => {
    const bodies: unknown[] = [];
    server.use(
      ...base(),
      http.patch("*/api/v1/me/developer-profile", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        bodies.push(body);
        return HttpResponse.json({ ...PROFILE, ...body, updated_at: "2026-10-18T05:00:00Z" });
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const headline = await screen.findByLabelText("Headline");
    await userEvent.clear(headline);
    await userEvent.type(headline, "Accessible React forms");
    await waitFor(
      () => {
        expect(screen.getByText("Saved")).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
    expect(bodies.at(-1)).toEqual({ headline: "Accessible React forms" });
    expect(screen.getByRole("link", { name: /View public profile/ })).toHaveAttribute(
      "href",
      "/d/dev-1",
    );
  });

  it("saves hours and a headline with a trailing space once, not over and over", async () => {
    const bodies: Record<string, unknown>[] = [];
    let profile: Record<string, unknown> = { ...PROFILE };
    server.use(
      ...base(),
      http.get("*/api/v1/me/developer-profile", () => HttpResponse.json(profile)),
      http.patch("*/api/v1/me/developer-profile", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        bodies.push(body);
        // The server trims text, like StrictRequest's str_strip_whitespace.
        const stored = Object.fromEntries(
          Object.entries(body).map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]),
        );
        profile = { ...profile, ...stored, updated_at: "2026-10-18T05:00:00Z" };
        return HttpResponse.json(profile);
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const user = userEvent.setup();
    const hours = await screen.findByLabelText("Hours per week");
    await user.clear(hours);
    await user.type(hours, "30");
    await user.type(screen.getByLabelText("Headline"), " ok ");
    await waitFor(
      () => {
        expect(screen.getByText("Saved")).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
    // Wait well past a few autosave delays: nothing more is sent.
    await new Promise((r) => setTimeout(r, 2500));
    expect(bodies).toEqual([{ hours_per_week: 30, headline: "React developer ok " }]);
  }, 10_000);

  it("saves an edit still waiting when the page is left", async () => {
    const bodies: unknown[] = [];
    server.use(
      ...base(),
      http.patch("*/api/v1/me/developer-profile", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ ...PROFILE, bio: "Hi", updated_at: "2026-10-18T05:00:00Z" });
      }),
    );
    const { router } = renderRoutes(
      [
        { path: "/dev/profile", element: <ProfilePage /> },
        { path: "/dev", element: <Probe label="dashboard" /> },
      ],
      "/dev/profile",
    );
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("About"), "Hi");
    await router.navigate("/dev"); // well within the autosave delay
    expect(await screen.findByText("dashboard")).toBeInTheDocument();
    await waitFor(() => {
      expect(bodies).toEqual([{ bio: "Hi" }]);
    });
  });

  it("sends the saved version as If-Match, the next save the returned one", async () => {
    const seen: (string | null)[] = [];
    let version = 3;
    server.use(
      ...base(),
      http.patch("*/api/v1/me/developer-profile", async ({ request }) => {
        seen.push(request.headers.get("If-Match"));
        const body = (await request.json()) as Record<string, unknown>;
        version += 1;
        return HttpResponse.json({ ...PROFILE, ...body, version });
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Headline"), " one");
    await screen.findByText("Saved", {}, { timeout: 3000 });
    await user.type(screen.getByLabelText("About"), "two");
    await waitFor(
      () => {
        expect(seen).toEqual(["3", "4"]);
      },
      { timeout: 3000 },
    );
  });

  it("says the profile changed elsewhere on a 409 and reloads the saved values", async () => {
    let current: Record<string, unknown> = { ...PROFILE };
    server.use(
      http.get("*/api/v1/me/developer-profile", () => HttpResponse.json(current)),
      ...base(),
      http.patch("*/api/v1/me/developer-profile", () => {
        // Another tab saved first: the server now holds version 4 and another headline.
        current = { ...PROFILE, headline: "Saved in another tab", version: 4 };
        return HttpResponse.json(
          {
            error: {
              code: "VERSION_CONFLICT",
              message: "Your profile was changed elsewhere (another tab or device).",
            },
          },
          { status: 409 },
        );
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Headline"), " edited here");
    expect(
      await screen.findByText(/this profile changed elsewhere/i, {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Headline")).toHaveValue("Saved in another tab");
    });
    expect(screen.queryByText(/changed elsewhere/i)).not.toBeInTheDocument();
  });

  it("shows the server's field error and Not saved", async () => {
    server.use(
      ...base(),
      http.patch("*/api/v1/me/developer-profile", () =>
        HttpResponse.json(
          {
            error: {
              code: "VALIDATION_ERROR",
              message: "Some fields need attention.",
              fields: { github_username: "Use a GitHub username." },
            },
          },
          { status: 422 },
        ),
      ),
    );
    renderRoutes([{ path: "/", element: <ProfilePage /> }], "/");
    await userEvent.type(await screen.findByLabelText("GitHub username"), "nadia");
    expect(
      await screen.findByText("Use a GitHub username.", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Not saved.")).toBeInTheDocument();
  });

  it("shows the empty portfolio with a call to add the first item", async () => {
    server.use(...base());
    renderRoutes([{ path: "/", element: <ProfilePage /> }], "/");
    expect(await screen.findByText("Show your first piece of work")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a portfolio item" }));
    expect(await screen.findByRole("dialog", { name: "Add a portfolio item" })).toBeInTheDocument();
  });

  it("moves an item down from its menu (keyboard-friendly reorder)", async () => {
    let order: unknown;
    server.use(
      ...base({ portfolio: [item("p1", "First", 0), item("p2", "Second", 1)] }),
      http.put("*/api/v1/me/portfolio-order", async ({ request }) => {
        order = await request.json();
        return HttpResponse.json([item("p2", "Second", 0), item("p1", "First", 1)]);
      }),
    );
    renderRoutes([{ path: "/", element: <ProfilePage /> }], "/");
    await userEvent.click(await screen.findByRole("button", { name: "Actions for First" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Move down" }));
    await waitFor(() => {
      expect(order).toEqual({ ids: ["p2", "p1"] });
    });
  });

  it("shows an error state with Try again when the profile fails to load", async () => {
    server.use(...base());
    server.use(
      http.get("*/api/v1/me/developer-profile", () =>
        HttpResponse.json(
          { error: { code: "INTERNAL_ERROR", request_id: "req_9" } },
          { status: 500 },
        ),
      ),
    );
    renderRoutes([{ path: "/", element: <ProfilePage /> }], "/");
    expect(await screen.findByText("This didn’t load")).toBeInTheDocument();
    expect(screen.getByText("req_9")).toBeInTheDocument();
  });
});

describe("Challenges and the timed test", () => {
  it("starts a test after confirming and opens the attempt", async () => {
    server.use(
      ...base(),
      http.post("*/api/v1/skill-tests/t-react/attempts", () =>
        HttpResponse.json(ATTEMPT, { status: 201 }),
      ),
    );
    renderRoutes(
      [
        { path: "/dev/challenges", element: <ChallengesPage /> },
        { path: "/dev/challenges/test/:attemptId", element: <Probe label="test page" /> },
      ],
      "/dev/challenges",
    );
    await userEvent.click(await screen.findByRole("button", { name: "Start test" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/keeps running if you leave/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the timer" }));
    expect(await screen.findByText("test page")).toBeInTheDocument();
  });

  it("shows when a locked test is available again", async () => {
    server.use(...base());
    server.use(
      http.get("*/api/v1/skill-tests", () =>
        HttpResponse.json([
          {
            ...TEST,
            last_score: "0.800",
            last_attempt_at: "2026-10-10T05:00:00Z",
            next_attempt_at: "2026-11-09T05:00:00Z",
          },
        ]),
      ),
    );
    renderRoutes([{ path: "/", element: <ChallengesPage /> }], "/");
    expect(await screen.findByText(/Available again 9 Nov 2026/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Your last React score" })).toHaveAttribute(
      "aria-valuenow",
      "80",
    );
    expect(screen.queryByRole("button", { name: "Start test" })).toBeNull();
  });

  it("shows the real time left when a cached test is reopened later", async () => {
    // The browser's clock runs 2 minutes behind the server's; the test started just now.
    const serverNow = Date.parse("2026-10-18T05:00:00Z");
    let clientNow = serverNow - 120_000;
    vi.spyOn(Date, "now").mockImplementation(() => clientNow);
    const attempt = {
      ...ATTEMPT,
      started_at: new Date(serverNow).toISOString(),
      server_now: new Date(serverNow).toISOString(),
      deadline_at: new Date(serverNow + 600_000).toISOString(),
    };
    let fetches = 0;
    server.use(
      csrf(),
      http.get("*/api/v1/attempts/a-1", () => {
        fetches += 1;
        // The server's clock moves with the browser's (still 2 minutes ahead of it).
        const now = new Date(clientNow + 120_000).toISOString();
        return HttpResponse.json({ ...attempt, server_now: now });
      }),
    );
    const { router } = renderRoutes(
      [
        { path: "/t/:attemptId", element: <TestPage /> },
        { path: "/challenges", element: <Probe label="challenges" /> },
      ],
      "/t/a-1",
    );
    expect(await screen.findByRole("timer")).toHaveAccessibleName("Time left 10:00");
    // Leave for 4 minutes, then reopen it from the cache.
    await router.navigate("/challenges");
    expect(await screen.findByText("challenges")).toBeInTheDocument();
    clientNow += 240_000;
    await router.navigate("/t/a-1");
    expect(await screen.findByRole("timer")).toHaveAccessibleName("Time left 6:00");
    expect(fetches).toBe(1); // shown from the cache, not fetched again
    vi.restoreAllMocks();
  });

  it("saves each answer, then submits and shows the score without the answers", async () => {
    const answers: unknown[] = [];
    server.use(
      csrf(),
      http.get("*/api/v1/attempts/a-1", () => HttpResponse.json(ATTEMPT)),
      http.post("*/api/v1/attempts/a-1/answer", async ({ request }) => {
        answers.push(await request.json());
        return HttpResponse.json({ question_id: "q1", choice: 1, answered: 1 });
      }),
      http.post("*/api/v1/attempts/a-1/submit", () =>
        HttpResponse.json({
          id: "a-1",
          score: "0.500",
          correct: 1,
          total: 2,
          submitted_at: "2026-10-18T05:05:00Z",
          added_to_profile: true,
        }),
      ),
    );
    renderRoutes([{ path: "/t/:attemptId", element: <TestPage /> }], "/t/a-1");
    expect(await screen.findByText("Question 1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("timer")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "useEffect" }));
    await waitFor(() => {
      expect(answers).toEqual([{ question_id: "q1", choice: 1 }]);
    });
    await userEvent.click(screen.getByRole("button", { name: "Next question" }));
    expect(screen.getByText("What does JSX compile to?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Submit test" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/You answered 1 of 2 questions/)).toBeInTheDocument();
    server.use(
      http.get("*/api/v1/attempts/a-1", () =>
        HttpResponse.json({ ...ATTEMPT, submitted_at: "2026-10-18T05:05:00Z", score: "0.500" }),
      ),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Submit test" }));
    expect(await screen.findByText("1 of 2 correct")).toBeInTheDocument();
    expect(screen.getByText(/Added to your profile/)).toBeInTheDocument();
    expect(screen.queryByText(/correct answer/i)).toBeNull();
  });

  it("says when an attempt isn't found", async () => {
    server.use(
      http.get("*/api/v1/attempts/a-x", () =>
        HttpResponse.json({ error: { code: "NOT_FOUND" } }, { status: 404 }),
      ),
    );
    renderRoutes([{ path: "/t/:attemptId", element: <TestPage /> }], "/t/a-x");
    expect(await screen.findByText("We couldn’t find this test")).toBeInTheDocument();
  });
});

const REVIEW = {
  id: "r1",
  source: "Upwork",
  rating_norm: "0.960",
  project_date: "2026-03-01",
  file: { id: "f1", name: "review.txt", mime_type: "text/plain", size_bytes: 20 },
  status: "PENDING",
  reason: null,
  created_at: "2026-10-18T05:00:00Z",
};

describe("Editing an external review (spec §10.2)", () => {
  function withReviews(rows: Record<string, unknown>[]) {
    server.use(
      http.get("*/api/v1/me/external-reviews", () => HttpResponse.json(rows)),
      ...base(),
      http.get("*/api/v1/me/external-reviews", () => HttpResponse.json(rows)),
    );
  }

  it("prefills the review, saves the correction and shows it", async () => {
    let body: Record<string, unknown> | null = null;
    let rows = [REVIEW];
    server.use(
      http.get("*/api/v1/me/external-reviews", () => HttpResponse.json(rows)),
      ...base(),
      http.patch("*/api/v1/me/external-reviews/r1", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        rows = [{ ...REVIEW, source: "Fiverr", rating_norm: "0.900" }];
        return HttpResponse.json(rows[0]);
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit Upwork" }));
    const dialog = await screen.findByRole("dialog");
    const form = within(dialog);
    const platform = form.getByLabelText(/Platform/);
    expect(platform).toHaveValue("Upwork");
    // Only the normalised score is stored, so the form shows it out of 100.
    expect(form.getByLabelText(/Rating/)).toHaveValue(96);
    expect(form.getByLabelText(/Project ended/)).toHaveValue("2026-03-01");
    await user.clear(platform);
    await user.type(platform, "Fiverr");
    await user.clear(form.getByLabelText(/Rating/));
    await user.type(form.getByLabelText(/Rating/), "90");
    await user.click(form.getByRole("button", { name: "Save review" }));
    await waitFor(() => {
      expect(body).toEqual({
        source: "Fiverr",
        rating: "90",
        scale: 100,
        project_date: "2026-03-01",
      });
    });
    expect(await screen.findByText("Fiverr")).toBeInTheDocument();
  });

  it("checks the fields before sending and shows the server's refusal", async () => {
    let calls = 0;
    server.use(
      http.get("*/api/v1/me/external-reviews", () => HttpResponse.json([REVIEW])),
      ...base(),
      http.patch("*/api/v1/me/external-reviews/r1", () => {
        calls += 1;
        return HttpResponse.json(
          {
            error: {
              code: "VALIDATION_ERROR",
              message: "Some fields need attention.",
              fields: { source: "Name the platform." },
            },
          },
          { status: 422 },
        );
      }),
    );
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit Upwork" }));
    const form = within(await screen.findByRole("dialog"));
    const date = form.getByLabelText(/Project ended/);
    await user.clear(date);
    await user.type(date, "2999-01-01");
    await user.click(form.getByRole("button", { name: "Save review" }));
    expect(await form.findByText("Use a date in the past.")).toBeInTheDocument();
    expect(calls).toBe(0); // refused before it was sent
    await user.clear(date);
    await user.type(date, "2026-03-01");
    await user.click(form.getByRole("button", { name: "Save review" }));
    // The server's own field error lands on the field.
    expect(await form.findByText("Name the platform.")).toBeInTheDocument();
    expect(calls).toBe(1);
  });

  it("offers no edit once an admin has checked the review", async () => {
    withReviews([{ ...REVIEW, status: "VERIFIED" }]);
    renderRoutes([{ path: "/dev/profile", element: <ProfilePage /> }], "/dev/profile");
    expect(await screen.findByText("Verified")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit Upwork" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete Upwork" })).toBeInTheDocument();
  });
});

describe("PublicProfilePage", () => {
  const PUBLIC = {
    id: "dev-1",
    display_name: "Nadia Rahman",
    member_since: "2026-10-01T00:00:00Z",
    headline: "React developer",
    bio: "<script>alert(1)</script>",
    hours_per_week: 20,
    github_username: "nadia-dev",
    visibility: "PUBLIC",
    skills: [{ skill_id: "s-react", name: "React", domain: "FRONTEND", self_level: 4 }],
    verified_scores: [
      { skill_id: "s-react", name: "React", score: "0.800", at: "2026-10-10T00:00:00Z" },
    ],
    portfolio: [
      {
        id: "p1",
        title: "Clinic app",
        description: "",
        url: null,
        skill_ids: ["s-react"],
        image_ids: ["f1"],
      },
    ],
    certificates: [],
  };

  it("renders the profile for anonymous visitors, user text as text", async () => {
    server.use(
      ...base({ me: null }),
      http.get("*/api/v1/public/developers/dev-1", () => HttpResponse.json(PUBLIC)),
    );
    renderRoutes([{ path: "/d/:id", element: <PublicProfilePage /> }], "/d/dev-1");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Nadia Rahman" }),
    ).toBeInTheDocument();
    expect(screen.getByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Clinic app, screenshot" })).toHaveAttribute(
      "src",
      "/api/v1/files/f1/download",
    );
    expect(screen.getByRole("link", { name: "nadia-dev" })).toHaveAttribute(
      "href",
      "https://github.com/nadia-dev",
    );
    expect(screen.getByText("Strong (4 of 5)")).toBeInTheDocument();
  });

  it("explains a hidden profile and offers client sign-in", async () => {
    server.use(
      ...base({ me: null }),
      http.get("*/api/v1/public/developers/dev-2", () =>
        HttpResponse.json({ error: { code: "NOT_FOUND" } }, { status: 404 }),
      ),
    );
    renderRoutes([{ path: "/d/:id", element: <PublicProfilePage /> }], "/d/dev-2");
    expect(await screen.findByText("This profile isn’t available")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in as a client" })).toHaveAttribute(
      "href",
      "/login?return_to=%2Fd%2Fdev-2",
    );
  });
});

describe("Client profile in Settings", () => {
  it("saves the organisation for clients and rejects an http website", async () => {
    let body: unknown;
    let ifMatch: string | null = null;
    server.use(
      ...base({ me: { role: "CLIENT", id: "c-1" } }),
      http.get("*/api/v1/auth/sessions", () => HttpResponse.json({ items: [] })),
      http.get("*/api/v1/me/client-profile", () =>
        HttpResponse.json({
          organization: "",
          description: "",
          website: null,
          updated_at: null,
          version: 0,
        }),
      ),
      http.patch("*/api/v1/me/client-profile", async ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        body = await request.json();
        return HttpResponse.json({
          organization: "Rahim Traders",
          description: "",
          website: null,
          updated_at: null,
        });
      }),
    );
    renderRoutes([{ path: "/", element: <SettingsPage /> }], "/");
    const org = await screen.findByLabelText("Organisation");
    await userEvent.type(org, "Rahim Traders");
    await userEvent.type(screen.getByLabelText("Website"), "http://example.com");
    await userEvent.click(screen.getByRole("button", { name: "Save organisation" }));
    expect(await screen.findByText("Use a full https:// address.")).toBeInTheDocument();
    expect(body).toBeUndefined();
    await userEvent.clear(screen.getByLabelText("Website"));
    await userEvent.click(screen.getByRole("button", { name: "Save organisation" }));
    await waitFor(() => {
      expect(body).toEqual({ organization: "Rahim Traders", description: "", website: "" });
    });
    expect(ifMatch).toBe("0"); // a never-saved profile is version 0 (spec §10.1)
  });
});
