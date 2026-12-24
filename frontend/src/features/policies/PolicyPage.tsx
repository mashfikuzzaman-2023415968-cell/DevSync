/** The public page of a policy (§25.4.1): current version, older ones by `?version=N`, a list of
 * its parts and a plain-text download. */
import { Download } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { Wordmark } from "@/components/brand/Logo";
import { Button } from "@/components/ui/Button";
import { Badge, Skeleton } from "@/components/ui/Display";
import { Alert, EmptyState, ErrorState } from "@/components/ui/Feedback";
import { Select } from "@/components/ui/Select";
import { formatDate } from "@/lib/format";
import { downloadUrl, POLICIES, POLICY_KINDS, usePolicy, type PolicyKind } from "./api";
import { isPart, PendingReview, PolicyDocument, sectionTitle } from "./PolicyDocument";

/** `?version=2`; anything else means the current version. */
export function versionParam(value: string | null): number | null {
  return value && /^[1-9]\d{0,5}$/.test(value) ? Number(value) : null;
}

function Parts({ kind, version }: { kind: PolicyKind; version: number | null }) {
  const q = usePolicy(kind, version);
  const [, setParams] = useSearchParams();
  if (q.isPending) {
    return (
      <div role="status" aria-label="Loading the policy" className="space-y-4">
        <Skeleton className="h-9 w-3/4" />
        <Skeleton className="h-5 w-1/2" />
        <Skeleton className="h-64" />
      </div>
    );
  }
  if (q.isError) {
    if (q.error instanceof ApiError && q.error.status === 404) {
      return (
        <EmptyState
          title="This version doesn’t exist"
          description="Open the current version instead."
          action={
            <Button asChild>
              <Link to={POLICIES[kind].page}>Open the current version</Link>
            </Button>
          }
        />
      );
    }
    return (
      <ErrorState
        requestId={q.error instanceof ApiError ? q.error.requestId : null}
        onRetry={() => void q.refetch()}
      />
    );
  }
  const doc = q.data;
  const parts = doc.sections.filter((s) => isPart(s.id));
  const upcoming = !doc.current && new Date(doc.effective_at) > new Date();
  return (
    <>
      <h1 className="text-h2 font-semibold tracking-tight text-text">{doc.title}</h1>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-body-sm text-text-muted">
        <Badge tone={doc.current ? "success" : upcoming ? "info" : "neutral"}>
          {doc.current ? "Current version" : upcoming ? "Not in effect yet" : "Older version"}
        </Badge>
        <span>
          Version {doc.version},{" "}
          <span data-volatile="">in effect from {formatDate(doc.effective_at)}</span>
        </span>
        <a
          href={downloadUrl(kind, doc.version)}
          download
          className="inline-flex min-h-11 items-center gap-1.5 font-medium text-primary"
        >
          <Download className="size-4" aria-hidden="true" />
          Download as text
        </a>
        {doc.versions.length > 1 ? (
          <div className="w-44">
            <Select
              aria-label="Version"
              value={String(doc.version)}
              onChange={(v) => {
                setParams({ version: v });
              }}
              options={doc.versions.map((v) => ({
                value: String(v),
                label: `Version ${String(v)}`,
              }))}
            />
          </div>
        ) : null}
      </div>
      <div className="mt-6 space-y-3">
        <PendingReview reviewed={doc.legal_review === "REVIEWED"} />
        {!doc.current ? (
          <Alert tone="info">
            {upcoming
              ? `This version takes effect on ${formatDate(doc.effective_at)}. Until then the current version applies. `
              : "A newer version has replaced this one. "}
            <Link to={POLICIES[kind].page} className="font-medium text-primary underline">
              Read the current version
            </Link>
          </Alert>
        ) : null}
        {doc.summary_of_changes ? (
          <p className="text-body text-text">What changed: {doc.summary_of_changes}</p>
        ) : null}
      </div>
      <div className="mt-10 lg:grid lg:grid-cols-[14rem_minmax(0,1fr)] lg:gap-12">
        {parts.length > 5 ? (
          <nav aria-label="Contents" className="mb-10 lg:mb-0">
            <details className="rounded-md border border-border bg-surface lg:hidden">
              <summary className="flex min-h-11 cursor-pointer items-center px-4 text-body-sm font-medium text-text">
                Contents
              </summary>
              <Contents parts={parts} className="px-4 pb-3" />
            </details>
            <div className="sticky top-6 hidden max-h-[calc(100dvh-3rem)] overflow-y-auto lg:block">
              <p className="text-body-sm font-semibold text-text">Contents</p>
              <Contents parts={parts} className="mt-2" />
            </div>
          </nav>
        ) : (
          <div className="hidden lg:block" />
        )}
        <PolicyDocument sections={doc.sections} />
      </div>
    </>
  );
}

function Contents({
  parts,
  className,
}: {
  parts: { id: string; heading: string }[];
  className: string;
}) {
  return (
    <ul className={className}>
      {parts.map((s) => (
        <li key={s.id}>
          <a
            href={`#section-${s.id}`}
            className="flex min-h-11 items-center text-body-sm text-text-muted hover:text-text lg:min-h-9"
          >
            {sectionTitle(s)}
          </a>
        </li>
      ))}
    </ul>
  );
}

function PolicyPage({ kind }: { kind: PolicyKind }) {
  const [params] = useSearchParams();
  const version = versionParam(params.get("version"));
  return (
    <div className="min-h-dvh bg-bg">
      <header className="mx-auto flex max-w-content items-center justify-between px-4 py-5 sm:px-6">
        <Link
          to="/"
          className="inline-flex min-h-11 items-center rounded-md"
          aria-label="DevSync home"
        >
          <Wordmark />
        </Link>
        <Link
          to="/"
          className="min-h-11 rounded-md px-3 py-2.5 text-body-sm text-text-muted hover:text-text"
        >
          Back to home
        </Link>
      </header>
      <main id="main" className="mx-auto max-w-5xl px-4 pb-24 pt-8 sm:px-6">
        <Parts key={`${kind}-${String(version)}`} kind={kind} version={version} />
        <nav aria-label="Other policies" className="mt-16 border-t border-border pt-6">
          <ul className="flex flex-wrap gap-x-6">
            {POLICY_KINDS.filter((k) => k !== kind).map((k) => (
              <li key={k}>
                <Link
                  to={POLICIES[k].page}
                  className="inline-flex min-h-11 items-center text-body-sm font-medium text-primary"
                >
                  {POLICIES[k].name}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </main>
    </div>
  );
}

export const RightsPolicyPage = () => <PolicyPage kind="RIGHTS_POLICY" />;
export const TermsPage = () => <PolicyPage kind="TERMS_OF_USE" />;
export const PrivacyPage = () => <PolicyPage kind="PRIVACY_NOTICE" />;
