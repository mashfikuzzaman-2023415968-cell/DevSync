/** The acceptance sheet over any signed-in page (§25.4.5), opened by the API client. */
import { useEffect, useRef, useState } from "react";
import { Sheet } from "@/components/ui/Overlay";
import { useMediaQuery } from "@/design/preferences";
import { onPolicyRequired } from "@/lib/policyGate";
import { AcceptanceForm } from "./AcceptanceForm";

export default function PolicyGate() {
  const [open, setOpen] = useState(false);
  const answer = useRef<((accepted: boolean) => void) | null>(null);
  const phone = !useMediaQuery("(min-width: 768px)");
  useEffect(
    () =>
      onPolicyRequired(
        () =>
          new Promise<boolean>((resolve) => {
            answer.current = resolve;
            setOpen(true);
          }),
      ),
    [],
  );
  const finish = (accepted: boolean) => {
    setOpen(false);
    answer.current?.(accepted);
    answer.current = null;
  };
  return (
    <Sheet
      open={open}
      onOpenChange={(o) => {
        if (!o) finish(false);
      }}
      title="Accept the policies to continue"
      description="Your action goes ahead as soon as you accept."
      side={phone ? "bottom" : "right"}
    >
      {open ? (
        <AcceptanceForm
          onAccepted={() => {
            finish(true);
          }}
        />
      ) : null}
    </Sheet>
  );
}
