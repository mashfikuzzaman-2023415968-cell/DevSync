/** Helpers for Phase 1 E2E tests: talk to the test-only API routes (DEVSYNC_ENV=test). */
import { expect, type APIRequestContext, type APIResponse, type Page } from "@playwright/test";

export const PASSWORD = "correct horse battery staple 42!";

export function uniqueEmail(prefix: string): string {
  return `${prefix}-${String(Date.now())}-${String(Math.floor(Math.random() * 1e6))}@example.com`;
}

export function uniquePhone(): string {
  return `+88017${String(Math.floor(10_000_000 + Math.random() * 89_999_999))}`;
}

/**
 * Send a request under `/api/v1/auth/`, waiting out Nginx's `auth` zone (5 r/s, burst 10).
 * A test that seeds several users signs in faster than that on a quick machine, and the test
 * reset can't clear the edge's counter. Only the edge's refusal (an HTML 429, before the app)
 * is retried; the app's own JSON 429s (lockouts, per-user limits) are returned as they are,
 * so tests of those still see them. Rate limits are tested on their own (D117).
 */
export async function throughAuthZone(send: () => Promise<APIResponse>): Promise<APIResponse> {
  for (let attempt = 1; ; attempt += 1) {
    const r = await send();
    const edge = r.status() === 429 && !(r.headers()["content-type"] ?? "").includes("json");
    if (!edge || attempt === 10) return r;
    await new Promise((resolve) => setTimeout(resolve, 1000)); // the zone refills 5 a second
  }
}

export async function csrfHeaders(
  request: APIRequestContext,
  baseURL: string,
): Promise<Record<string, string>> {
  const r = await throughAuthZone(() => request.get("/api/v1/auth/csrf"));
  // Fail here, not later with a misleading "CSRF_FAILED" on the request that needed the token.
  if (!r.ok()) throw new Error(`csrf token failed: ${String(r.status())}`);
  const state = await request.storageState();
  const token = state.cookies.find((c) => c.name === "__Host-ds_csrf")?.value ?? "";
  return { "X-CSRF-Token": token, Origin: new URL(baseURL).origin };
}

export interface Seeded {
  userId: string;
  email: string;
  password: string;
  totpSecret: string | null;
}

/** How a seeded account differs from the usual one (verified, with a TOTP secret). */
export interface SeedOptions {
  verified?: boolean;
  withTotp?: boolean;
  /** Accepted the current policies (the default); `false` meets the acceptance screen. */
  acceptPolicies?: boolean;
  /** An admin who may decide appeals and referred cases (§25.7). */
  senior?: boolean;
}

export async function seedUser(
  request: APIRequestContext,
  baseURL: string,
  role: "CLIENT" | "DEVELOPER" | "ADMIN",
  displayName = "Test User",
  { verified = true, withTotp = true, acceptPolicies = true, senior = false }: SeedOptions = {},
): Promise<Seeded> {
  const email = uniqueEmail(role.toLowerCase());
  const response = await request.post("/api/v1/__test__/seed/user", {
    headers: await csrfHeaders(request, baseURL),
    data: {
      role,
      email,
      phone: role === "ADMIN" ? null : uniquePhone(),
      password: PASSWORD,
      verified,
      with_totp: withTotp,
      accept_policies: acceptPolicies,
      senior,
      display_name: displayName,
    },
  });
  if (!response.ok())
    throw new Error(`seed failed: ${String(response.status())} ${await response.text()}`);
  const body = (await response.json()) as { user_id: string; totp_secret: string | null };
  return { userId: body.user_id, email, password: PASSWORD, totpSecret: body.totp_secret };
}

export async function lastSms(request: APIRequestContext, phone: string): Promise<string> {
  const r = await request.get(`/api/v1/__test__/sms?phone=${encodeURIComponent(phone)}`);
  const body = (await r.json()) as { message: string | null };
  return body.message?.split(" ").pop() ?? "";
}

export async function lastLink(
  request: APIRequestContext,
  to: string,
  template: string,
): Promise<string> {
  const r = await request.get(
    `/api/v1/__test__/email-link?to=${encodeURIComponent(to)}&template=${template}`,
  );
  const body = (await r.json()) as { link: string | null };
  return body.link ?? "";
}

export async function totpNow(request: APIRequestContext, secret: string): Promise<string> {
  const r = await request.get(`/api/v1/__test__/totp?secret=${secret}`);
  return ((await r.json()) as { code: string }).code;
}

export async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: /Sign in|Checking/ }).click();
}

/** Seed a user and sign the page's browser context in through the API (no UI, no fill-time
 * wait); admins also pass TOTP. The context's cookie jar is shared with the page. */
export async function apiSignIn(
  page: Page,
  baseURL: string,
  role: "CLIENT" | "DEVELOPER" | "ADMIN",
  displayName = "Nadia Rahman",
  options: SeedOptions = {},
): Promise<Seeded> {
  const user = await seedUser(page.request, baseURL, role, displayName, options);
  const headers = await csrfHeaders(page.request, baseURL);
  let r = await throughAuthZone(() =>
    page.request.post("/api/v1/auth/login", {
      headers,
      data: { email: user.email, password: user.password, captcha: "test-bypass" },
    }),
  );
  if (!r.ok()) throw new Error(`login failed: ${String(r.status())} ${await r.text()}`);
  const body = (await r.json()) as { status: string; pre_auth?: string };
  if (body.status === "TOTP_REQUIRED") {
    const code = await totpNow(page.request, user.totpSecret ?? "");
    const totpHeaders = await csrfHeaders(page.request, baseURL);
    r = await throughAuthZone(() =>
      page.request.post("/api/v1/auth/login/totp", {
        headers: totpHeaders,
        data: { pre_auth: body.pre_auth, code },
      }),
    );
    if (!r.ok()) throw new Error(`totp failed: ${String(r.status())}`);
  }
  return user;
}

/** Listen for CSP violations and console errors from the first script on (spec §14.3). */
export async function watchPage(page: Page, origin: string) {
  const consoleErrors: string[] = [];
  const foreign: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    // Signed-out visitors get the expected 401 from the session check.
    if (msg.location().url.endsWith("/api/v1/me") && msg.text().includes("401")) return;
    consoleErrors.push(msg.text());
  });
  page.on("request", (req) => {
    const url = new URL(req.url());
    if (url.protocol.startsWith("http") && url.origin !== origin) foreign.push(req.url());
  });
  await page.addInitScript(() => {
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener("securitypolicyviolation", (e) => {
      (window as unknown as { __csp: string[] }).__csp.push(
        `${e.violatedDirective} ${e.blockedURI}`,
      );
    });
  });
  return {
    consoleErrors,
    foreign,
    violations: () => page.evaluate(() => (window as unknown as { __csp: string[] }).__csp),
  };
}

/** The §18.2 "Online ordering system" plan: name, days, share (basis points), predecessors. */
export const ORDERING_PLAN: [string, number, number, string[]][] = [
  ["Requirements & design", 4, 1000, []],
  ["Database", 5, 1500, ["Requirements & design"]],
  ["Backend API", 8, 2500, ["Database"]],
  ["Frontend", 9, 2000, ["Requirements & design"]],
  ["Integration", 3, 1000, ["Backend API", "Frontend"]],
  ["Testing & launch", 4, 2000, ["Integration"]],
];

/** The scope of work both sides agree to: at least 50 characters (§25.5.1). */
export const ORDERING_SCOPE = "Online ordering, simulated payments and order tracking for staff.";

/** What a milestone of the ordering project delivers and how it is checked (§25.5.1). */
export function agreedFor(name: string) {
  return {
    deliverables: [`${name}, handed over with notes`],
    acceptance_criteria: [`${name}: every agreed screen and rule works`],
    revisions_included: 2,
  };
}

/** The wizard's Agreement step on screen: one deliverable and one criterion per milestone. */
export async function fillAgreement(page: Page, names: string[]): Promise<void> {
  await expect(page.getByRole("heading", { name: "What each milestone delivers" })).toBeVisible();
  for (const name of names) {
    const agreed = agreedFor(name);
    const entry = page.getByRole("button", { name }).filter({ hasText: /Needs a|Complete/ });
    await entry.click();
    // The section that closes stays in the page until its animation ends: look in this one only.
    const section = page.getByRole("region", { name });
    await section.getByRole("button", { name: "Add deliverable" }).click();
    await section
      .getByRole("textbox", { name: "Deliverable 1", exact: true })
      .fill(agreed.deliverables[0] ?? "");
    await section.getByRole("button", { name: "Add criterion" }).click();
    await section
      .getByRole("textbox", { name: "Criterion 1", exact: true })
      .fill(agreed.acceptance_criteria[0] ?? "");
    await expect(entry).toContainText("Complete");
  }
}

/** Accept the signed-in developer's pending invitation, with the agreement version it shows. */
export async function acceptInvitation(
  page: Page,
  baseURL: string,
  projectId: string,
): Promise<void> {
  const mine = (await (await page.request.get("/api/v1/me/invitations")).json()) as {
    invitations: { id: string; project_id: string; state: string; agreement_version: number }[];
  };
  const inv = mine.invitations.find((i) => i.project_id === projectId && i.state === "PENDING");
  if (!inv) throw new Error("no pending invitation");
  const r = await page.request.post(`/api/v1/invitations/${inv.id}/accept`, {
    headers: await csrfHeaders(page.request, baseURL),
    data: { agreement_version: inv.agreement_version },
  });
  if (!r.ok()) throw new Error(`accept → ${String(r.status())} ${await r.text()}`);
}

/** One unmet criterion of a milestone, as a change request names it (§25.5.3). */
export async function unmetCriterion(page: Page, projectId: string, milestoneId: string) {
  const a = (await (await page.request.get(`/api/v1/projects/${projectId}/agreement`)).json()) as {
    terms: { milestones: { id: string; acceptance_criteria: { id: string }[] }[] };
  };
  const id = a.terms.milestones.find((m) => m.id === milestoneId)?.acceptance_criteria[0]?.id;
  if (!id) throw new Error("no agreed criterion");
  return [{ criterion_id: id, explanation: "The menu totals stay the same after a change." }];
}

/** Build the §18.2 project for the signed-in client through the API (a deterministic draft with
 * a fixed start date, optionally published). Returns the project id. */
export async function createOrderingProject(
  page: Page,
  baseURL: string,
  { publish = false, title = "Online ordering system" }: { publish?: boolean; title?: string } = {},
): Promise<string> {
  const req = page.request;
  const ok = async (r: Awaited<ReturnType<APIRequestContext["get"]>>) => {
    if (!r.ok()) throw new Error(`${r.url()} → ${String(r.status())} ${await r.text()}`);
    return (await r.json()) as Record<string, unknown>;
  };
  const skills = (await (await req.get("/api/v1/skills")).json()) as { id: string; name: string }[];
  const skill = (name: string) => skills.find((s) => s.name === name)?.id ?? "";
  const project = await ok(
    await req.post("/api/v1/projects", {
      headers: await csrfHeaders(req, baseURL),
      data: {
        title,
        summary: "Customers order online; staff track orders.",
        description: "",
        requirements: ORDERING_SCOPE,
        budget_paisa: 12_000_000,
        bonus_pool_paisa: 0,
        deadline_days: 30,
        team_size: 4,
        start_date: "2026-11-02",
      },
    }),
  );
  const id = String(project.id);
  await ok(
    await req.put(`/api/v1/projects/${id}/slots`, {
      headers: await csrfHeaders(req, baseURL),
      data: {
        slots: ["React", "FastAPI", "PostgreSQL", "Testing"].map((n) => ({
          skill_id: skill(n),
          count: 1,
        })),
      },
    }),
  );
  const saved = (await (
    await req.put(`/api/v1/projects/${id}/milestones`, {
      headers: await csrfHeaders(req, baseURL),
      data: {
        milestones: ORDERING_PLAN.map(([name, days, share]) => ({
          name,
          description: "",
          duration_days: days,
          share_bp: share,
          skill_ids: [],
          ...agreedFor(name),
        })),
      },
    })
  ).json()) as { id: string; name: string }[];
  const idOf = (name: string) => saved.find((m) => m.name === name)?.id ?? "";
  await ok(
    await req.put(`/api/v1/projects/${id}/dependencies`, {
      headers: await csrfHeaders(req, baseURL),
      data: {
        dependencies: ORDERING_PLAN.flatMap(([name, , , preds]) =>
          preds.map((p) => ({ predecessor_id: idOf(p), successor_id: idOf(name) })),
        ),
      },
    }),
  );
  if (publish) {
    const verified = await req.post("/api/v1/me/payment-method/verify", {
      headers: await csrfHeaders(req, baseURL),
    });
    if (verified.status() !== 204) throw new Error(`verify → ${String(verified.status())}`);
    await ok(
      await req.post(`/api/v1/projects/${id}/publish`, {
        headers: await csrfHeaders(req, baseURL),
        data: {},
      }),
    );
  }
  return id;
}

/** Phase 5 states a browser can't reach quickly, through the test-only router (D54). */
export async function closeBidding(
  request: APIRequestContext,
  baseURL: string,
  projectId: string,
): Promise<void> {
  const r = await request.post(`/api/v1/__test__/projects/${projectId}/close-bidding`, {
    headers: await csrfHeaders(request, baseURL),
  });
  if (r.status() !== 204) throw new Error(`close-bidding → ${String(r.status())}`);
}

/** List a skill for a developer with a TEST evidence score (0–1) — the newcomer rule's input. */
export async function addSkillEvidence(
  request: APIRequestContext,
  baseURL: string,
  userId: string,
  skill: string,
  score: number,
): Promise<void> {
  const r = await request.post(`/api/v1/__test__/developers/${userId}/skill-evidence`, {
    headers: await csrfHeaders(request, baseURL),
    data: { skill, score: score.toFixed(3) },
  });
  if (r.status() !== 204) throw new Error(`skill-evidence → ${String(r.status())}`);
}

/** Give a developer an experienced reputation snapshot (scores 0–1). */
export async function setReputation(
  request: APIRequestContext,
  baseURL: string,
  userId: string,
  p: number,
  c: number,
): Promise<void> {
  const r = await request.post(`/api/v1/__test__/developers/${userId}/reputation`, {
    headers: await csrfHeaders(request, baseURL),
    data: { p: p.toFixed(3), c: c.toFixed(3) },
  });
  if (r.status() !== 204) throw new Error(`reputation → ${String(r.status())}`);
}

/** The id of a published project's first slot for a skill (from the public project page). */
export async function slotFor(
  request: APIRequestContext,
  projectId: string,
  skill: string,
): Promise<string> {
  const r = await request.get(`/api/v1/public/projects/${projectId}`);
  if (!r.ok()) throw new Error(`public project → ${String(r.status())}`);
  const detail = (await r.json()) as { slots: { id: string; skill: string }[] };
  const slot = detail.slots.find((s) => s.skill === skill);
  if (!slot) throw new Error(`no ${skill} slot on ${projectId}`);
  return slot.id;
}

/** A real role assessment attempt for the developer on a slot (role assessment spec §14):
 * passed, failed, or ended by the two-leave rule. Test environment only. */
export async function addRoleResult(
  request: APIRequestContext,
  baseURL: string,
  userId: string,
  projectId: string,
  skill: string,
  outcome: "pass" | "fail" | "ended" = "pass",
): Promise<{ attempt_id: string; passed: boolean | null }> {
  const slotId = await slotFor(request, projectId, skill);
  const r = await request.post(`/api/v1/__test__/developers/${userId}/role-evidence`, {
    headers: await csrfHeaders(request, baseURL),
    data: { project_id: projectId, slot_id: slotId, outcome },
  });
  if (!r.ok()) throw new Error(`role-evidence → ${String(r.status())} ${await r.text()}`);
  return (await r.json()) as { attempt_id: string; passed: boolean | null };
}

/** A newcomer allowed to bid for a project's slot (role assessment spec §8.3): the skill listed
 * with a passing practice score, then a passed role assessment for that slot. */
export async function qualifyFor(
  request: APIRequestContext,
  baseURL: string,
  userId: string,
  projectId: string,
  skill: string,
): Promise<void> {
  await addSkillEvidence(request, baseURL, userId, skill, 0.9);
  await addRoleResult(request, baseURL, userId, projectId, skill, "pass");
}

/** The correct option of each question of a role attempt, in order (test-only route). */
export async function roleAnswerKey(
  request: APIRequestContext,
  attemptId: string,
): Promise<{ index: number; competency: string | null; answer: number }[]> {
  const r = await request.get(`/api/v1/__test__/assessment-attempts/${attemptId}/answer-key`);
  if (!r.ok()) throw new Error(`answer-key → ${String(r.status())}`);
  return (
    (await r.json()) as { answers: { index: number; competency: string | null; answer: number }[] }
  ).answers;
}

/** Take the role assessment shown on the bid sheet through the real UI (role assessment spec
 * §14.2): Start, accept the rules, answer every question with the test-only answer key (or as
 * `choose` decides), and wait for the result. Returns the attempt id. `shot` takes screenshots
 * at the consent screen, the first question and the result. */
export async function takeRoleAssessment(
  page: Page,
  options: {
    choose?: (index: number, correct: number) => number;
    shot?: (name: string, caption: string) => Promise<void>;
  } = {},
): Promise<string> {
  await page.getByRole("button", { name: "Start assessment" }).click();
  const consent = page.getByRole("dialog", { name: "Before you start" });
  await expect(consent).toBeVisible();
  await options.shot?.(
    "assessment-consent",
    "The rules, accepted before the role assessment starts",
  );
  await consent.getByRole("checkbox", { name: "I understand and agree" }).click();
  const started = page.waitForResponse(
    (r) => r.url().includes("/assessment/attempts") && r.request().method() === "POST",
  );
  await consent.getByRole("button", { name: "Start assessment" }).click();
  const attempt = (await (await started).json()) as { id: string; total: number };
  const key = await roleAnswerKey(page.request, attempt.id);
  const runner = page.getByTestId("assessment-runner");
  for (const { index, answer } of key) {
    await expect(
      runner.getByText(`Question ${String(index + 1)} of ${String(key.length)}`),
    ).toBeVisible();
    if (index === 0) {
      await options.shot?.(
        "assessment-question",
        "One question at a time, against the server's clock",
      );
    }
    const choice = options.choose ? options.choose(index, answer) : answer;
    await runner.getByRole("radio").nth(choice).click();
    await runner.getByRole("button", { name: "Confirm answer" }).click();
  }
  await expect(
    runner.getByRole("heading", { name: /Passed|Not passed|Ended early/ }),
  ).toBeVisible();
  await options.shot?.("assessment-result", "The result: score per competency, never the answers");
  return attempt.id;
}

/** Phase 6: give a developer simulated completed projects and compute their reputation
 * (test-only route; DEVSYNC_ENV=test). */
export async function addReputationHistory(
  request: APIRequestContext,
  baseURL: string,
  userId: string,
  projects: number,
): Promise<void> {
  const r = await request.post(`/api/v1/__test__/developers/${userId}/reputation-history`, {
    headers: await csrfHeaders(request, baseURL),
    data: { projects },
  });
  if (r.status() !== 204) throw new Error(`reputation-history → ${String(r.status())}`);
}

/** The two boxes of the sign-up form; the policy's box opens up once the policy was opened
 * (§25.4.2). */
export async function agreeAtSignUp(page: Page): Promise<void> {
  await page.getByRole("button", { name: /Read the rights and dispute policy/ }).click();
  await expect(page.getByRole("dialog").getByText("Purpose and scope")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("checkbox", { name: /I have read and understood/ }).check();
  await page.getByRole("checkbox", { name: /I acknowledge/ }).check();
}
