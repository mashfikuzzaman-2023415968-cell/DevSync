/** Connects the API client to the acceptance sheet (§25.4.5): when the server refuses an action
 * with POLICY_ACCEPTANCE_REQUIRED, the sheet opens and the action is retried once if the person
 * accepts. Several refused actions at once share one sheet. */
export const POLICY_REQUIRED = "POLICY_ACCEPTANCE_REQUIRED";

type Ask = () => Promise<boolean>;
let ask: Ask | null = null;
let asking: Promise<boolean> | null = null;

export function onPolicyRequired(handler: Ask): () => void {
  ask = handler;
  return () => {
    if (ask === handler) ask = null;
  };
}

/** True once the person accepted; false when they closed the sheet or none is mounted. */
export function askForAcceptance(): Promise<boolean> {
  if (!ask) return Promise.resolve(false);
  asking ??= ask().finally(() => {
    asking = null;
  });
  return asking;
}
