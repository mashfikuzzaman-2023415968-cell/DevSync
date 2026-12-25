/**
 * Lighthouse check (spec §13.11 performance targets, §17 Phase 2 gate; D462, D481).
 *
 * Homepage: desktop Performance ≥ 90, mobile ≥ 80; Accessibility ≥ 95, Best practices ≥ 95,
 * SEO ≥ 90 on both; desktop LCP < 2.0 s; CLS < 0.05 on both.
 *
 * With LH_SIGNED_IN=1 (Phase 15 on): the developer dashboard `/dev` and the client dashboard
 * `/client`, each as a freshly seeded, signed-in user (the test-only router, so only on the test
 * stack): desktop Performance ≥ 90, mobile ≥ 85 (§13.14), Accessibility and Best practices ≥ 95.
 * SEO isn't scored there (signed-in pages are `noindex` on purpose). The page must really be the
 * dashboard: a redirect (to sign-in, onboarding or a policy page) fails the check. The session
 * cookie lives in this process only and is never printed or written.
 *
 * Runs in the pinned Playwright image with its Chromium against the HTTPS stack (LH_URL). Writes
 * a summary to LH_OUT.
 */
import { randomBytes, randomUUID } from "node:crypto";
import { writeFileSync } from "node:fs";
import { chromium, request } from "@playwright/test";
import * as chromeLauncher from "chrome-launcher";
import lighthouse from "lighthouse";
import desktopConfig from "lighthouse/core/config/desktop-config.js";

const url = process.env.LH_URL ?? "https://localhost:8443/";
const out = process.env.LH_OUT ?? "lighthouse-summary.json";
const signedIn = process.env.LH_SIGNED_IN === "1";
// LH_FULL=1 also writes each full report next to LH_OUT (for diagnosis; never the cookie).
const full = process.env.LH_FULL === "1";
const origin = new URL(url).origin;

const HOME_TARGETS = {
  desktop: {
    performance: 90,
    accessibility: 95,
    "best-practices": 95,
    seo: 90,
    lcpMs: 2000,
    cls: 0.05,
  },
  mobile: {
    performance: 80,
    accessibility: 95,
    "best-practices": 95,
    seo: 90,
    lcpMs: null,
    cls: 0.05,
  },
};
const DASHBOARD_TARGETS = {
  desktop: {
    performance: 90,
    accessibility: 95,
    "best-practices": 95,
    seo: null,
    lcpMs: null,
    cls: null,
  },
  mobile: {
    performance: 85,
    accessibility: 95,
    "best-practices": 95,
    seo: null,
    lcpMs: null,
    cls: null,
  },
};
const CATEGORIES = ["performance", "accessibility", "best-practices", "seo"];

/** A fresh verified user of `role`, signed in through Nginx as a browser would; returns the
 * `Cookie` header value for the DevSync cookies only. */
async function signIn(role) {
  const api = await request.newContext({
    baseURL: origin,
    ignoreHTTPSErrors: true, // the test stack's self-signed certificate, this target only
    extraHTTPHeaders: { Origin: origin },
  });
  try {
    const csrf = async () => {
      const r = await api.get("/api/v1/auth/csrf");
      if (!r.ok()) throw new Error(`csrf ${String(r.status())}`);
      return r.headers()["x-csrf-token"];
    };
    const email = `lh-${randomUUID().slice(0, 10)}@example.com`;
    const phone = `+88017${String(Math.floor(10_000_000 + Math.random() * 89_999_999))}`;
    const password = `lighthouse ${randomBytes(18).toString("base64url")} 9!`;
    const seeded = await api.post("/api/v1/__test__/seed/user", {
      data: { role, email, phone, password, verified: true, with_totp: false },
      headers: { "X-CSRF-Token": await csrf() },
    });
    if (!seeded.ok()) throw new Error(`seeding a ${role} failed (${String(seeded.status())})`);
    const login = await api.post("/api/v1/auth/login", {
      data: { email, password, captcha: "test-bypass" },
      headers: { "X-CSRF-Token": await csrf() },
    });
    if (!login.ok()) throw new Error(`signing in a ${role} failed (${String(login.status())})`);
    const cookies = (await api.storageState()).cookies.filter((c) =>
      c.name.startsWith("__Host-ds_"),
    );
    if (!cookies.some((c) => c.name === "__Host-ds_session")) throw new Error("no session cookie");
    return cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  } finally {
    await api.dispose();
  }
}

async function audit(page, profile) {
  const chrome = await chromeLauncher.launch({
    chromePath: chromium.executablePath(),
    chromeFlags: [
      "--headless=new",
      "--no-sandbox",
      "--ignore-certificate-errors",
      "--disable-dev-shm-usage",
    ],
  });
  try {
    const flags = { port: chrome.port, output: "json", logLevel: "error" };
    if (page.cookie) flags.extraHeaders = { Cookie: page.cookie };
    const target = new URL(page.path, url).href;
    const result = await lighthouse(
      target,
      flags,
      profile === "desktop" ? desktopConfig : undefined,
    );
    const lhr = result.lhr;
    if (full) {
      const name = `${page.name.replace(/\W+/g, "-")}-${profile}`;
      writeFileSync(out.replace(/\.json$/, `.${name}.lhr.json`), JSON.stringify(lhr));
    }
    const scores = Object.fromEntries(
      CATEGORIES.map((c) => [c, Math.round((lhr.categories[c]?.score ?? 0) * 100)]),
    );
    const lcp = lhr.audits["largest-contentful-paint"].numericValue;
    const cls = lhr.audits["cumulative-layout-shift"].numericValue;
    const failing = Object.values(lhr.audits)
      .filter((a) => a.score !== null && a.score < 0.9 && a.scoreDisplayMode === "binary")
      .map((a) => a.id);
    // The biggest opportunities, so a low score says where the time goes.
    const opportunities = Object.values(lhr.audits)
      .filter((a) => a.details?.type === "opportunity" && (a.numericValue ?? 0) > 100)
      .sort((a, b) => (b.numericValue ?? 0) - (a.numericValue ?? 0))
      .slice(0, 5)
      .map((a) => `${a.id} ${String(Math.round(a.numericValue))}ms`);
    const finalPath = new URL(lhr.finalDisplayedUrl).pathname;
    return {
      page: page.name,
      profile,
      finalPath,
      scores,
      lcpMs: Math.round(lcp),
      tbtMs: Math.round(lhr.audits["total-blocking-time"].numericValue),
      cls: Number(cls.toFixed(3)),
      failing,
      opportunities,
    };
  } finally {
    await chrome.kill();
  }
}

const pages = [{ name: "home", path: "/", targets: HOME_TARGETS }];
if (signedIn) {
  pages.push({
    name: "developer dashboard",
    path: "/dev",
    targets: DASHBOARD_TARGETS,
    role: "DEVELOPER",
  });
  pages.push({
    name: "client dashboard",
    path: "/client",
    targets: DASHBOARD_TARGETS,
    role: "CLIENT",
  });
}

const results = [];
const problems = [];
for (const page of pages) {
  if (page.role) page.cookie = await signIn(page.role);
  for (const profile of ["desktop", "mobile"]) {
    const r = await audit(page, profile);
    results.push(r);
    const t = page.targets[profile];
    for (const c of CATEGORIES) {
      if (t[c] !== null && r.scores[c] < t[c])
        problems.push(`${page.name} ${profile} ${c} ${String(r.scores[c])} < ${String(t[c])}`);
    }
    if (t.lcpMs !== null && r.lcpMs >= t.lcpMs)
      problems.push(`${page.name} ${profile} LCP ${String(r.lcpMs)} ms ≥ ${String(t.lcpMs)} ms`);
    if (t.cls !== null && r.cls >= t.cls)
      problems.push(`${page.name} ${profile} CLS ${String(r.cls)} ≥ ${String(t.cls)}`);
    if (r.finalPath.replace(/\/$/, "") !== page.path.replace(/\/$/, ""))
      problems.push(`${page.name} ${profile} ended on ${r.finalPath}, not ${page.path}`);
  }
}
writeFileSync(out, `${JSON.stringify({ url, results, problems }, null, 2)}\n`);
for (const r of results) {
  const seo = r.page === "home" ? ` seo ${String(r.scores.seo)}` : "";
  console.log(
    `${r.page} ${r.profile}: perf ${String(r.scores.performance)} a11y ${String(r.scores.accessibility)} bp ${String(r.scores["best-practices"])}${seo} LCP ${String(r.lcpMs)}ms TBT ${String(r.tbtMs)}ms CLS ${String(r.cls)}${r.failing.length ? ` failing: ${r.failing.join(",")}` : ""}${r.opportunities.length ? ` opportunities: ${r.opportunities.join(",")}` : ""}`,
  );
}
if (problems.length) {
  console.log(`LIGHTHOUSE FAIL: ${problems.join("; ")}`);
  process.exit(1);
}
console.log("LIGHTHOUSE PASS");
