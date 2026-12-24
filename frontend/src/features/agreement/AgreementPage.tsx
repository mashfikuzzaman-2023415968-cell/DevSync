/** `/projects/:projectId/agreement`: the agreement for someone who isn't in the workspace yet (a
 * bidder, an invited developer, the client while bidding is open). */
import { useParams } from "react-router";
import { PageHeader } from "@/components/ui/Feedback";
import { useAgreement } from "./api";
import { AgreementView } from "./AgreementView";

export default function AgreementPage() {
  const { projectId = "" } = useParams();
  const q = useAgreement(projectId);
  return (
    <>
      <PageHeader
        title="Project agreement"
        description={q.data ? `“${q.data.terms.title}”` : "What the client and the team agree to."}
      />
      <AgreementView projectId={projectId} />
    </>
  );
}
