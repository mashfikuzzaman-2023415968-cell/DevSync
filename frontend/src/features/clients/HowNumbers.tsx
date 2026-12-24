/** "How these numbers are made" (§25.3.2–25.3.4 in plain words). */
import { Button } from "@/components/ui/Button";
import { Sheet } from "@/components/ui/Overlay";

const PARTS: { title: string; text: string[] }[] = [
  {
    title: "Rating",
    text: [
      "Developers rate a client after a project is completed: payment reliability, communication, clear requirements, fairness and an overall rating.",
      "The rating shown leans towards the platform’s average while there are few reviews, so one review can’t decide it. A review that is being checked doesn’t count until it’s decided.",
    ],
  },
  {
    title: "Payment records",
    text: [
      "They come from the platform’s own records, not from opinions. A milestone has two: whether it was funded within the agreed days once it could start, and whether submitted work was approved, or changes were asked for with reasons, within the agreed review days.",
      "A payment the platform released because the client didn’t answer in time counts as late.",
      "While a dispute about a milestone is open, its payment isn’t counted either way. Afterwards it counts as late only if the decision went against the client and released the money.",
      "Payment reliability is the on-time share of the counted records. It appears from three counted records.",
    ],
  },
  {
    title: "Would work with them again",
    text: [
      "Each developer answers yes or no. Only the percentage is shown, from three answers, so nobody can tell who said what.",
    ],
  },
  {
    title: "What isn’t shown",
    text: [
      "Amounts are never shown. An unresolved dispute is counted as a fact and is not a finding against the client. None of this changes how developers are scored or matched.",
    ],
  },
];

export function HowNumbers() {
  return (
    <Sheet
      title="How these numbers are made"
      trigger={<Button variant="outline">How these numbers are made</Button>}
    >
      <div className="space-y-6">
        {PARTS.map((p) => (
          <section key={p.title}>
            <h3 className="font-medium text-text">{p.title}</h3>
            {p.text.map((t) => (
              <p key={t} className="mt-2 text-body-sm text-text-muted">
                {t}
              </p>
            ))}
          </section>
        ))}
      </div>
    </Sheet>
  );
}
