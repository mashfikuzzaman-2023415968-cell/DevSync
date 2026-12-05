/**
 * Payments (§9.12.1, §13.5 screen 51; D190, D279). Totals by where the money sits (they add up
 * to zero: every entry has its opposite), the latest nightly ledger check with "Run now", totals
 * by kind, and the ledger search (kind and days in the URL, newest first). A transaction shows
 * its entries and whose account each is; a user's wallet is the support view of one balance.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CreditCard, ShieldCheck, ShieldX } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import type {
  AdminWallet,
  LedgerPage,
  LedgerTxn,
  LedgerTxnDetail,
  PaymentsSummary,
} from "@/api/types";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { Breadcrumbs, Card, CardHeader, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState, PageHeader } from "@/components/ui/Feedback";
import { FilterBar, filterQuery } from "@/components/ui/FilterBar";
import { Pagination, usePager } from "@/components/ui/Pagination";
import { toast } from "@/components/ui/toast-store";
import { formatDate, formatDateTime, formatMoney, formatRelative } from "@/lib/format";
import { ACCOUNT_TYPE_LABELS, LEDGER_KIND_LABELS } from "../labels";

const kindLabel = (k: string) => LEDGER_KIND_LABELS[k] ?? k;
const KIND_OPTIONS = Object.entries(LEDGER_KIND_LABELS).map(([value, label]) => ({ value, label }));
/** Signed paisa as money: a debit shows a minus sign. */
const signed = (p: number) => (p < 0 ? `−${formatMoney(-p)}` : formatMoney(p));

function Failed({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <ErrorState requestId={error instanceof ApiError ? error.requestId : null} onRetry={retry} />
  );
}

function Overview() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["admin-payments", "summary"],
    queryFn: () => api<PaymentsSummary>("/admin/payments/summary"),
  });
  const run = useMutation({
    mutationFn: () => api<{ queued: boolean }>("/admin/ledger/verify", { method: "POST" }),
    onSuccess: () => {
      toast({
        tone: "success",
        title: "Ledger check queued",
        description: "Its result appears here when it finishes.",
      });
      void qc.invalidateQueries({ queryKey: ["admin-payments", "summary"] });
    },
  });
  if (q.isPending) return <Skeleton className="h-48" />;
  if (q.isError)
    return (
      <Card>
        <Failed error={q.error} retry={() => void q.refetch()} />
      </Card>
    );
  const s = q.data;
  const v = s.latest_verify;
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
      <Card>
        <CardHeader
          title="Where the money is"
          description="Each balance is the sum of its entries; together they add up to zero."
        />
        <dl className="grid grid-cols-2 gap-4 px-5 pb-5 md:grid-cols-3">
          {Object.entries(s.balances).map(([k, p]) => (
            <div key={k}>
              <dt className="text-body-sm text-text-muted">{ACCOUNT_TYPE_LABELS[k] ?? k}</dt>
              <dd className="mt-1 text-h4 font-semibold tabular text-text">{signed(p)}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-h4 font-semibold text-text">Ledger check</h2>
        {v ? (
          v.ok ? (
            <Alert tone="success" title="All six invariants hold">
              <span className="inline-flex items-center gap-2">
                <ShieldCheck className="size-4" aria-hidden="true" />
                Checked <span data-volatile>{formatRelative(v.at)}</span>.
              </span>
            </Alert>
          ) : (
            <Alert
              tone="danger"
              title={`${String(v.mismatches)} problem${v.mismatches === 1 ? "" : "s"} found`}
            >
              <span className="inline-flex items-center gap-2">
                <ShieldX className="size-4" aria-hidden="true" />
                <Link to="/admin/alerts?type=ledger.balance" className="underline">
                  See the alerts
                </Link>
              </span>
            </Alert>
          )
        ) : (
          <p className="text-body-sm text-text-muted">Not run yet. It runs every night.</p>
        )}
        <Button
          variant="outline"
          loading={run.isPending}
          onClick={() => {
            run.mutate();
          }}
        >
          Run now
        </Button>
      </Card>
      <Card className="xl:col-span-2">
        <CardHeader title="By kind" />
        <div className="overflow-x-auto px-5 pb-5">
          <table className="w-full text-body-sm">
            <caption className="sr-only">Ledger transactions by kind</caption>
            <thead>
              <tr className="border-b border-border text-left text-text-muted">
                <th scope="col" className="py-1.5 font-medium">
                  Kind
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Transactions
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Volume
                </th>
              </tr>
            </thead>
            <tbody>
              {s.by_kind.map((k) => (
                <tr key={k.kind} className="border-b border-border last:border-0">
                  <td className="py-1.5 text-text">{kindLabel(k.kind)}</td>
                  <td className="py-1.5 text-right tabular text-text">
                    {k.transactions.toLocaleString("en-IN")}
                  </td>
                  <td className="py-1.5 text-right tabular text-text">
                    {formatMoney(k.volume_paisa)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function Search() {
  const [params] = useSearchParams();
  const query = filterQuery(params, ["kind", "user_id", "reference_id", "from", "to"]);
  const pager = usePager(query);
  const q = useQuery({
    queryKey: ["admin-payments", "ledger", query, pager.cursor],
    queryFn: () =>
      api<LedgerPage>(
        `/admin/ledger/transactions${query}${pager.cursor ? `${query ? "&" : "?"}cursor=${encodeURIComponent(pager.cursor)}` : ""}`,
      ),
  });
  return (
    <section aria-labelledby="ledger-search" className="mt-8">
      <h2 id="ledger-search" className="mb-3 text-h4 font-semibold text-text">
        Ledger
      </h2>
      <FilterBar filters={[{ param: "kind", label: "Kind", options: KIND_OPTIONS }]} dates />
      <Card>
        {q.isPending ? (
          <div className="flex flex-col gap-3 p-5">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : q.isError ? (
          <Failed error={q.error} retry={() => void q.refetch()} />
        ) : q.data.items.length === 0 ? (
          <EmptyState
            icon={<CreditCard className="size-6" aria-hidden="true" />}
            title="No transactions match"
            description="Choose another kind or other days."
          />
        ) : (
          <>
            <DataTable<LedgerTxn>
              caption="Ledger transactions, newest first"
              rows={q.data.items}
              rowKey={(t) => t.id}
              rowHref={(t) => `/admin/payments/${t.id}`}
              rowLabel={(t) =>
                `Open the ${kindLabel(t.kind).toLowerCase()} of ${formatDateTime(t.at)}`
              }
              columns={[
                {
                  key: "kind",
                  header: "Kind",
                  cell: (t) => <span className="font-medium text-text">{kindLabel(t.kind)}</span>,
                },
                {
                  key: "amount",
                  header: "Amount",
                  numeric: true,
                  cell: (t) => formatMoney(t.volume_paisa),
                },
                {
                  key: "at",
                  header: "When",
                  cell: (t) => (
                    <span data-volatile title={formatDateTime(t.at)}>
                      {formatRelative(t.at)}
                    </span>
                  ),
                },
              ]}
              card={(t) => ({
                title: kindLabel(t.kind),
                facts: [
                  formatMoney(t.volume_paisa),
                  <span key="at" data-volatile>
                    {formatDate(t.at)}
                  </span>,
                ],
              })}
            />
            <Pagination
              pager={pager}
              nextCursor={q.data.next_cursor}
              noun="transaction"
              backLabel="Newer"
              nextLabel="Older"
            />
          </>
        )}
      </Card>
    </section>
  );
}

export function PaymentsPage() {
  return (
    <>
      <PageHeader
        title="Payments"
        description="Every taka on DevSync is a ledger entry. Totals, the nightly check, and any transaction in full."
      />
      <Overview />
      <Search />
    </>
  );
}

export function TransactionPage() {
  const { transactionId = "" } = useParams();
  const q = useQuery({
    queryKey: ["admin-payments", "txn", transactionId],
    queryFn: () => api<LedgerTxnDetail>(`/admin/ledger/transactions/${transactionId}`),
  });
  if (q.isPending) return <Skeleton className="h-64" />;
  if (q.isError)
    return (
      <Card>
        <Failed error={q.error} retry={() => void q.refetch()} />
      </Card>
    );
  const d = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[{ label: "Payments", to: "/admin/payments" }, { label: "Transaction" }]}
          />
        }
        title={kindLabel(d.transaction.kind)}
        description={`${formatMoney(d.transaction.volume_paisa)} on ${formatDateTime(d.transaction.at)}${d.transaction.note ? `: ${d.transaction.note}` : ""}.`}
      />
      <Card>
        <CardHeader
          title="Entries"
          description={
            d.balanced
              ? "They add up to zero."
              : "They don’t add up to zero: the ledger check reports this."
          }
        />
        <ul className="flex flex-col divide-y divide-border px-5 pb-2">
          {d.entries.map((e, i) => (
            <li key={i} className="flex flex-wrap items-center justify-between gap-2 py-3">
              {e.user_id ? (
                <Link
                  to={`/admin/users/${e.user_id}/wallet`}
                  className="inline-flex min-h-11 min-w-11 items-center text-body-sm text-primary hover:underline lg:min-h-0 lg:min-w-0"
                >
                  {e.label}
                </Link>
              ) : e.project_id ? (
                <Link
                  to={`/admin/projects/${e.project_id}`}
                  className="inline-flex min-h-11 min-w-11 items-center text-body-sm text-primary hover:underline lg:min-h-0 lg:min-w-0"
                >
                  {e.label}
                </Link>
              ) : (
                <span className="text-body-sm text-text">{e.label}</span>
              )}
              <span className="tabular text-body-sm text-text">{signed(e.amount_paisa)}</span>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

export function WalletPage() {
  const { userId = "" } = useParams();
  const q = useQuery({
    queryKey: ["admin-payments", "wallet", userId],
    queryFn: () => api<AdminWallet>(`/admin/users/${userId}/wallet`),
  });
  if (q.isPending) return <Skeleton className="h-64" />;
  if (q.isError)
    return (
      <Card>
        <Failed error={q.error} retry={() => void q.refetch()} />
      </Card>
    );
  const w = q.data;
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Users", to: "/admin/users" },
              { label: w.name, to: `/admin/users/${w.user_id}` },
              { label: "Wallet" },
            ]}
          />
        }
        title={`${w.name}’s wallet`}
        description={`Balance ${formatMoney(w.balance_paisa)}. The latest 50 lines.`}
      />
      <Card>
        {w.lines.length === 0 ? (
          <p className="p-5 text-body-sm text-text-muted">
            No money has moved through this wallet.
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-border px-5">
            {w.lines.map((l) => (
              <li
                key={`${l.transaction_id}-${String(l.amount_paisa)}`}
                className="flex flex-wrap items-center justify-between gap-2 py-3"
              >
                <Link
                  to={`/admin/payments/${l.transaction_id}`}
                  className="inline-flex min-h-11 min-w-11 flex-col justify-center text-body-sm text-primary hover:underline lg:min-h-0 lg:min-w-0"
                >
                  {kindLabel(l.kind)}
                  <span className="text-caption text-text-muted" data-volatile>
                    {formatDateTime(l.at)}
                  </span>
                </Link>
                <span className="tabular text-body-sm text-text">{signed(l.amount_paisa)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
