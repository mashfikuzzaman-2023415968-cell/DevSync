/**
 * Your data (§13.5 screen 19, danger zone; D282). "Export my data" queues a ZIP of your records
 * and files (two a day); its status shows here, with a download link once it is ready (the
 * link is fresh each time; the export itself is deleted after 24 hours). "Delete account" asks
 * for your password and DELETE typed; when your wallet holds money you type the amount to give it
 * up; admins also confirm with an authenticator code. A refusal (work in progress, money in
 * escrow, an open dispute) stays in the dialog with what to do first.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";
import { StepUpField, useStepUp } from "@/components/StepUp";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Display";
import { Alert } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { useMe } from "@/features/auth/api";
import { formatDateTime, formatMoney } from "@/lib/format";

type ExportStatus = components["schemas"]["ExportStatus"];
const exportKey = ["me", "export"] as const;

export function ExportCard() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: exportKey,
    queryFn: () => api<ExportStatus>("/me/export"),
    refetchInterval: (query) =>
      query.state.data?.status === "QUEUED" || query.state.data?.status === "RUNNING"
        ? 5_000
        : false,
  });
  const start = useMutation({
    mutationFn: () => api<ExportStatus>("/me/export", { method: "POST" }),
    meta: { inlineErrors: true },
    onSuccess: (s) => {
      qc.setQueryData(exportKey, s);
    },
  });
  const s = q.data;
  const working = s?.status === "QUEUED" || s?.status === "RUNNING";
  return (
    <Card>
      <CardHeader
        title="Your data"
        description="A ZIP of your records and the files you uploaded. Two exports a day; each is deleted after 24 hours."
      />
      <div className="flex flex-col gap-3 px-5 pb-5">
        {s && s.status === "SUCCEEDED" && s.url ? (
          <Alert tone="success" title="Your export is ready">
            <span className="flex flex-wrap items-center gap-3">
              <a href={s.url} className="font-medium text-primary underline" download>
                Download the ZIP
              </a>
              {s.expires_at ? (
                <span className="text-text-muted" data-volatile>
                  Deleted {formatDateTime(s.expires_at)}.
                </span>
              ) : null}
            </span>
          </Alert>
        ) : working ? (
          <Alert tone="info" title="Preparing your export">
            This takes a minute or two. You can leave this page.
          </Alert>
        ) : s?.status === "FAILED" ? (
          <Alert tone="danger" title="The export didn’t finish">
            Try again; if it fails twice, contact support.
          </Alert>
        ) : null}
        {start.isError ? (
          <Alert tone="danger" title="Not started">
            {start.error instanceof ApiError && start.error.status === 429
              ? "You’ve made two exports today. Try again tomorrow."
              : start.error instanceof ApiError
                ? start.error.message
                : "Try again."}
          </Alert>
        ) : null}
        <div>
          <Button
            variant="outline"
            loading={start.isPending}
            disabled={working}
            onClick={() => {
              start.mutate();
            }}
          >
            Export my data
          </Button>
        </div>
      </div>
    </Card>
  );
}

function toPaisa(taka: string): number | null {
  const [whole = "", part = "", ...rest] = taka.trim().split(".");
  const digits = (t: string) => t.length > 0 && t.length <= 12 && /^\d+$/.test(t);
  if (rest.length || !digits(whole) || (part !== "" && (!digits(part) || part.length > 2))) {
    return null;
  }
  return Number(whole) * 100 + Number(part.padEnd(2, "0") || "0");
}

export function DeleteAccountCard() {
  const me = useMe();
  const isAdmin = me.data?.role === "ADMIN";
  const wallet = useQuery({
    queryKey: ["wallet"],
    enabled: me.data?.role === "CLIENT" || me.data?.role === "DEVELOPER",
    queryFn: () => api<{ balance_paisa: number }>("/wallet"),
  });
  const held = wallet.data?.balance_paisa ?? 0;
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [typed, setTyped] = useState("");
  const [forfeit, setForfeit] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const step = useStepUp();
  const forfeitPaisa = held > 0 ? toPaisa(forfeit) : 0;
  const ok =
    password.length > 0 &&
    typed.trim() === "DELETE" &&
    (held <= 0 || forfeitPaisa === held) &&
    (!step.needed || /^\d{6}$/.test(step.code));
  const send = () =>
    api<null>("/me/delete", {
      method: "POST",
      body: { password, confirm: typed.trim(), forfeit_paisa: forfeitPaisa ?? 0 },
    });
  const submit = () => {
    setBusy(true);
    setError(null);
    (step.needed ? step.confirm() : isAdmin ? step.run(send) : send().then(() => true))
      .then((went) => {
        if (went) window.location.assign("/");
      })
      .catch((e: unknown) => {
        if (step.needed && e instanceof ApiError && e.status === 401) return;
        setError(e instanceof ApiError ? e.message : "That didn’t work. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <Card className="border-danger">
      <CardHeader
        title="Delete account"
        description="Your account is anonymised and you are signed out everywhere. Payments, reviews and the audit trail stay, under “Deleted user”. This can’t be undone."
      />
      <div className="px-5 pb-5">
        <Dialog
          open={open}
          onOpenChange={(o) => {
            setOpen(o);
            if (!o) {
              setPassword("");
              setTyped("");
              setForfeit("");
              setError(null);
              step.reset();
            }
          }}
          trigger={<Button variant="destructive">Delete account</Button>}
          title="Delete your account"
          description="Your name, email, phone, profile, portfolio and uploads are removed. Work you did on projects stays, under “Deleted user”."
          footer={
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button
                variant="outline"
                onClick={() => {
                  setOpen(false);
                }}
              >
                Keep my account
              </Button>
              <Button variant="destructive" disabled={!ok} loading={busy} onClick={submit}>
                {step.needed ? "Confirm and delete" : "Delete account"}
              </Button>
            </div>
          }
        >
          <div className="flex flex-col gap-4">
            {error ? (
              <Alert tone="danger" title="Not deleted">
                {error}
              </Alert>
            ) : null}
            <Field
              label="Password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
              }}
            />
            {held > 0 ? (
              <Field
                label={`Your wallet holds ${formatMoney(held)}. Type ${String(held / 100)} to give it up`}
                hint="Withdraw it first if you want to keep it."
                inputMode="decimal"
                autoComplete="off"
                value={forfeit}
                onChange={(e) => {
                  setForfeit(e.target.value);
                }}
              />
            ) : null}
            <Field
              label="Type DELETE to confirm"
              autoComplete="off"
              value={typed}
              onChange={(e) => {
                setTyped(e.target.value);
              }}
            />
            <StepUpField stepUp={step} />
          </div>
        </Dialog>
      </div>
    </Card>
  );
}
