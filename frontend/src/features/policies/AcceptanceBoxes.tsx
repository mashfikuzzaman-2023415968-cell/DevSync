/** The two boxes of §25.4.2. The words come from the server, which stores a hash of them with the
 * acceptance. The first box opens up once the policy was opened; nobody is made to scroll. */
import { Checkbox } from "@/components/ui/Choice";
import type { PolicyKind, PolicyList } from "./api";
import { PolicyLinks } from "./PolicyLinks";

export interface Boxes {
  opened: boolean;
  policy: boolean;
  role: boolean;
}
export const NO_BOXES: Boxes = { opened: false, policy: false, role: false };
export const allTicked = (b: Boxes) => b.opened && b.policy && b.role;

export function versionsOf(list: PolicyList): Record<PolicyKind, number> {
  return Object.fromEntries(list.items.map((i) => [i.kind, i.version])) as Record<
    PolicyKind,
    number
  >;
}

export function AcceptanceBoxes({
  list,
  role,
  boxes,
  onChange,
  error,
  versions = versionsOf(list),
}: {
  list: PolicyList;
  role: "CLIENT" | "DEVELOPER" | "ADMIN";
  boxes: Boxes;
  onChange: (boxes: Boxes) => void;
  error?: string | undefined;
  versions?: Record<PolicyKind, number>;
}) {
  const words = list.acceptance.find((a) => a.role === role);
  if (!words) return null;
  return (
    <fieldset className="space-y-4" aria-describedby={error ? "acceptance-error" : undefined}>
      <legend className="mb-2 text-body-sm font-medium text-text">Policies</legend>
      <PolicyLinks
        versions={versions}
        onOpened={(kind) => {
          if (kind === "RIGHTS_POLICY") onChange({ ...boxes, opened: true });
        }}
      />
      <Checkbox
        label={words.policy}
        description={boxes.opened ? undefined : "Open the rights and dispute policy to continue."}
        disabled={!boxes.opened}
        checked={boxes.policy}
        onCheckedChange={(c) => {
          onChange({ ...boxes, policy: c === true });
        }}
      />
      <Checkbox
        label={
          <>
            {words.acknowledgement}
            <span className="mt-1 block">
              {words.items.map((i) => (
                <span key={i.key} className="block">
                  – {i.text}
                </span>
              ))}
            </span>
          </>
        }
        checked={boxes.role}
        onCheckedChange={(c) => {
          onChange({ ...boxes, role: c === true });
        }}
      />
      {error ? (
        <p id="acceptance-error" className="text-caption text-danger" role="alert">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
