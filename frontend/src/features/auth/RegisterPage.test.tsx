import { createHash } from "node:crypto";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { acceptBoxes, policyHandlers } from "@/test/policies";
import { server } from "@/test/server";
import { Probe, renderRoutes } from "@/test/render";
import RegisterPage from "./RegisterPage";

const routes = [
  { path: "/register", element: <RegisterPage /> },
  { path: "/verify", element: <Probe label="verify page" /> },
];

const fill = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.type(screen.getByLabelText("Full name"), "Nadia Rahman");
  await user.type(screen.getByLabelText("Email"), "nadia@example.com");
  await user.type(screen.getByLabelText("Mobile number"), "1712345678");
  await user.type(screen.getByLabelText("Password"), "a long passphrase 42");
};
const captcha = () =>
  http.get("*/api/v1/captcha/challenge", () =>
    HttpResponse.json({
      algorithm: "SHA-256",
      challenge: createHash("sha256").update("salt2").digest("hex"),
      max_number: 3,
      salt: "salt",
      signature: "g",
    }),
  );

describe("RegisterPage", () => {
  it("sends nothing until the policy was opened and both boxes are ticked", async () => {
    let calls = 0;
    server.use(
      ...policyHandlers(),
      captcha(),
      http.post("*/api/v1/auth/register", () => {
        calls += 1;
        return HttpResponse.json({ ok: true }, { status: 202 });
      }),
    );
    renderRoutes(routes, "/register?role=client");
    const user = userEvent.setup();
    await fill(user);
    expect(await screen.findByRole("checkbox", { name: /I have read/ })).toBeDisabled();
    expect(screen.getByText(/My client duties/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /I acknowledge/ }));
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Open the policy");
    expect(screen.getByLabelText("Full name")).toHaveValue("Nadia Rahman");
    expect(calls).toBe(0);
  });

  it("sends the versions shown and asks again when one is outdated", async () => {
    let body: Record<string, unknown> = {};
    server.use(
      ...policyHandlers(),
      captcha(),
      http.post("*/api/v1/auth/register", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { error: { code: "POLICY_VERSION_OUTDATED", message: "A policy changed." } },
          { status: 409 },
        );
      }),
    );
    renderRoutes(routes, "/register?role=client");
    const user = userEvent.setup();
    await fill(user);
    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("A policy changed.")).toBeInTheDocument();
    expect(body).toMatchObject({
      accept_policy: true,
      accept_role: true,
      policy_versions: { RIGHTS_POLICY: 1, TERMS_OF_USE: 1, PRIVACY_NOTICE: 1 },
    });
    expect(screen.getByRole("checkbox", { name: /I have read/ })).toBeDisabled();
  });

  it("starts on role choice and preselects from the URL", async () => {
    renderRoutes(routes, "/register");
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    await userEvent.setup().click(screen.getByLabelText(/I want to hire a team/));
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
  });

  it("skips to details for ?role=developer and shows server field errors", async () => {
    server.use(
      ...policyHandlers(),
      http.get("*/api/v1/captcha/challenge", () =>
        HttpResponse.json({
          algorithm: "SHA-256",
          challenge: createHash("sha256").update("salt2").digest("hex"),
          max_number: 3,
          salt: "salt",
          signature: "g",
        }),
      ),
      http.post("*/api/v1/auth/register", () =>
        HttpResponse.json(
          {
            error: {
              code: "PASSWORD_REJECTED",
              message: "Choose a stronger password.",
              fields: { password: "This password appears in lists of leaked passwords." },
            },
          },
          { status: 422 },
        ),
      ),
    );
    renderRoutes(routes, "/register?role=developer");
    expect(screen.getByRole("heading", { name: "Your details" })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Full name"), "Nadia Rahman");
    await user.type(screen.getByLabelText("Email"), "nadia@example.com");
    await user.type(screen.getByLabelText("Mobile number"), "1712345678");
    await user.type(screen.getByLabelText("Password"), "password1234");
    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This password appears in lists of leaked passwords.",
    );
  });

  it("solves the check again when the follow-up sign-in asks for it", async () => {
    const logins: (string | null)[] = [];
    server.use(
      ...policyHandlers(),
      http.get("*/api/v1/captcha/challenge", () =>
        HttpResponse.json({
          algorithm: "SHA-256",
          challenge: createHash("sha256").update("salt2").digest("hex"),
          max_number: 3,
          salt: "salt",
          signature: "g",
        }),
      ),
      http.post("*/api/v1/auth/register", () => HttpResponse.json({ ok: true }, { status: 202 })),
      http.post("*/api/v1/auth/login", async ({ request }) => {
        const body = (await request.json()) as { captcha: string | null };
        logins.push(body.captcha);
        if (!body.captcha) {
          return HttpResponse.json(
            {
              error: {
                code: "CAPTCHA_FAILED",
                message: "Please complete the verification check again.",
                captcha_required: true,
              },
            },
            { status: 403 },
          );
        }
        return HttpResponse.json({ status: "OK", redirect_to: "/verify" });
      }),
    );
    renderRoutes(routes, "/register?role=developer");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Full name"), "Nadia Rahman");
    await user.type(screen.getByLabelText("Email"), "nadia@example.com");
    await user.type(screen.getByLabelText("Mobile number"), "1712345678");
    await user.type(screen.getByLabelText("Password"), "a long passphrase 42");
    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("verify page")).toBeInTheDocument();
    expect(logins).toHaveLength(2);
    expect(logins[0]).toBeNull();
    expect(logins[1]).toBeTruthy();
  });

  it("does not retry the sign-in for other errors", async () => {
    let logins = 0;
    server.use(
      ...policyHandlers(),
      http.get("*/api/v1/captcha/challenge", () =>
        HttpResponse.json({
          algorithm: "SHA-256",
          challenge: createHash("sha256").update("salt2").digest("hex"),
          max_number: 3,
          salt: "salt",
          signature: "g",
        }),
      ),
      http.post("*/api/v1/auth/register", () => HttpResponse.json({ ok: true }, { status: 202 })),
      http.post("*/api/v1/auth/login", () => {
        logins += 1;
        return HttpResponse.json(
          { error: { code: "INVALID_CREDENTIALS", message: "Email or password is incorrect." } },
          { status: 401 },
        );
      }),
    );
    renderRoutes(routes, "/register?role=developer");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Full name"), "Nadia Rahman");
    await user.type(screen.getByLabelText("Email"), "nadia@example.com");
    await user.type(screen.getByLabelText("Mobile number"), "1712345678");
    await user.type(screen.getByLabelText("Password"), "a long passphrase 42");
    await acceptBoxes(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(logins).toBe(1);
  });
});
