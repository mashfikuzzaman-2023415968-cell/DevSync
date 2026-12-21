/** The compact client record on the project page and the bid form, and the one line on a search
 * card (§25.3.6). Both read the stored values the profile shows. */
import { ArrowRight, Star } from "lucide-react";
import { Link } from "react-router";
import type { CardClient, ClientTrust } from "@/api/types";
import { againWords, projectsWords, reliabilityWords, stars, starsSentence } from "./labels";

function Fact({ label, children }: { label: string; children: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-caption text-text-muted">{label}</dt>
      <dd className="text-body-sm font-medium text-text">{children}</dd>
    </div>
  );
}

export function TrustBlock({ name, trust }: { name: string; trust: ClientTrust }) {
  return (
    <section aria-label={`About the client, ${name}`} className="rounded-lg bg-surface-2 p-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4">
        <div className="min-w-0">
          <p className="text-caption text-text-muted">Client</p>
          <p className="font-medium text-text [overflow-wrap:anywhere]">{name}</p>
        </div>
        <Link
          to={`/clients/${trust.client_id}`}
          className="inline-flex min-h-11 items-center gap-1 text-body-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          See client profile
          <ArrowRight className="size-4" aria-hidden="true" />
        </Link>
      </div>
      <dl className="mt-1 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
        <Fact label="Reviews">{starsSentence(trust)}</Fact>
        <Fact label="Payments">{reliabilityWords(trust)}</Fact>
        <Fact label="Would work with them again">{againWords(trust)}</Fact>
        <Fact label="Experience">{projectsWords(trust.completed_projects)}</Fact>
      </dl>
      {trust.open_payment_disputes > 0 ? (
        <p className="mt-3 text-body-sm text-text-muted">
          {trust.open_payment_disputes === 1
            ? "1 payment dispute is unresolved."
            : `${String(trust.open_payment_disputes)} payment disputes are unresolved.`}{" "}
          An open dispute isn’t a finding against anyone.
        </p>
      ) : null}
    </section>
  );
}

export function CardTrust({ client }: { client: CardClient }) {
  return (
    <p className="mt-2 flex items-center gap-1.5 text-body-sm text-text-muted">
      {client.stars === null ? null : (
        <Star className="size-4 fill-warning text-warning" aria-hidden="true" />
      )}
      {client.new_client
        ? "New client"
        : client.stars === null
          ? "Client has no reviews yet"
          : `Client rated ${stars(client.stars)} out of 5`}
    </p>
  );
}
