/**
 * The simulated wallet (spec §13.5 screen 26; D183): the balance and, for clients, "Add money".
 * The deposit dialog takes taka as typed ("1,500.50"), sends integer paisa with one
 * Idempotency-Key per intent, shows the server's limits as field errors, and refetches the
 * wallet, never adding locally. `prefill` lets the start and fund dialogs open it at the shortfall.
 */
import { WalletMinimal } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, Skeleton } from "@/components/ui/Display";
import { ErrorState } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { Dialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { formatMoney } from "@/lib/format";
import { useDeposit, useIntentKey, useWallet } from "./api";
import { parseTaka } from "./parse";

export const DEPOSIT_MIN = 10_000; // ৳100 (D183)
export const DEPOSIT_MAX = 100_000_000; // ৳10,00,000 per deposit

export function depositError(paisa: number | null): string | undefined {
  if (paisa === null) return "Enter an amount in taka, like 1,500 or 1,500.50.";
  if (paisa < DEPOSIT_MIN) return `Add at least ${formatMoney(DEPOSIT_MIN)}.`;
  if (paisa > DEPOSIT_MAX) return `Add at most ${formatMoney(DEPOSIT_MAX)} at a time.`;
  return undefined;
}

export function DepositDialog({
  open,
  onOpenChange,
  prefill,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  prefill?: number | undefined;
}) {
  const deposit = useDeposit();
  const intent = useIntentKey();
  const [text, setText] = useState(prefill ? String(prefill / 100) : "");
  const [touched, setTouched] = useState(false);
  // A shortfall known only after this dialog was mounted (the fund or start dialog's 409) fills
  // the field each time the dialog opens.
  useEffect(() => {
    if (open && prefill) setText(String(prefill / 100));
  }, [open, prefill]);
  const paisa = parseTaka(text);
  const fieldError = touched ? depositError(paisa) : undefined;
  const serverError =
    deposit.error instanceof ApiError
      ? (deposit.error.fields.amount_paisa ?? deposit.error.message)
      : undefined;

  const close = (o: boolean) => {
    onOpenChange(o);
    if (!o) {
      intent.reset();
      deposit.reset();
      setTouched(false);
      setText(prefill ? String(prefill / 100) : "");
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={close}
      title="Add money"
      description="This is a simulated wallet: no real money moves. ৳100 to ৳10,00,000 at a time."
      footer={
        <>
          <Button
            variant="outline"
            onClick={() => {
              close(false);
            }}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            form="deposit-form"
            loading={deposit.isPending}
            disabled={touched && Boolean(depositError(paisa))}
          >
            Add money
          </Button>
        </>
      }
    >
      <form
        id="deposit-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (paisa === null || depositError(paisa)) return;
          deposit.mutate(
            { amount: paisa, key: intent.key() },
            {
              onSuccess: () => {
                toast({ tone: "success", title: "Money added" });
                close(false);
              },
            },
          );
        }}
      >
        <Field
          label="Amount (৳)"
          inputMode="decimal"
          autoComplete="off"
          enterKeyHint="done"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          onBlur={() => {
            setTouched(true);
          }}
          error={fieldError ?? serverError}
          hint={
            paisa !== null && !depositError(paisa)
              ? `${formatMoney(paisa)} will be added.`
              : undefined
          }
        />
      </form>
    </Dialog>
  );
}

export function WalletCard() {
  const wallet = useWallet();
  const [open, setOpen] = useState(false);
  if (wallet.isPending) return <Skeleton className="h-36 w-full rounded-lg" aria-busy="true" />;
  if (wallet.isError) {
    return (
      <Card>
        <ErrorState
          title="Your wallet didn’t load"
          requestId={wallet.error instanceof ApiError ? wallet.error.requestId : null}
          onRetry={() => void wallet.refetch()}
        />
      </Card>
    );
  }
  return (
    <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-3">
        <span className="flex size-11 items-center justify-center rounded-full bg-primary-soft text-primary">
          <WalletMinimal className="size-5" aria-hidden="true" />
        </span>
        <div>
          <p className="text-body-sm text-text-muted">Wallet balance</p>
          <p className="text-h3 font-semibold tabular text-text">
            {formatMoney(wallet.data.balance_paisa)}
          </p>
        </div>
      </div>
      {wallet.data.can_deposit ? (
        <>
          <Button
            onClick={() => {
              setOpen(true);
            }}
          >
            Add money
          </Button>
          <DepositDialog open={open} onOpenChange={setOpen} />
        </>
      ) : null}
    </Card>
  );
}
