/** Workspace tab "Agreement" (screen 58). */
import { useWorkspace } from "@/features/workspace/context";
import { AgreementView } from "./AgreementView";

export default function AgreementTab() {
  return <AgreementView projectId={useWorkspace().projectId} />;
}
