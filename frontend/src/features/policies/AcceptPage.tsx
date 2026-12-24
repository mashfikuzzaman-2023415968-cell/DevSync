/** The acceptance screen (§25.4.3): shown before the workspace to anyone who hasn't accepted the
 * current policies. Settings (with export and deletion), notifications and an open dispute stay
 * reachable from here. */
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { AuthLayout } from "@/components/AuthLayout";
import { useLogout, useMe } from "@/features/auth/api";
import { safeRedirect } from "@/lib/redirects";
import { AcceptanceForm } from "./AcceptanceForm";
import { usePolicyStatus } from "./api";

export default function AcceptPage() {
  const me = useMe();
  const status = usePolicyStatus();
  const logout = useLogout();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeRedirect(params.get("return_to"), me.data?.role, me.data?.status);
  if (me.data?.policies_accepted) return <Navigate to={next} replace />;
  const update = (status.data?.acceptances.length ?? 0) > 0;
  return (
    <AuthLayout
      title={update ? "Our policies changed" : "Before you continue"}
      subtitle={
        update
          ? "Read the new version and accept it to keep working on DevSync."
          : "Read how work, payments and disputes are handled on DevSync, and accept the policies."
      }
    >
      <AcceptanceForm onAccepted={() => void navigate(next, { replace: true })} />
      <p className="mt-6 text-body-sm text-text-muted">
        You can still open your{" "}
        <Link to="/settings" className="font-medium text-primary">
          settings
        </Link>{" "}
        to export or delete your data, and answer in a dispute from your{" "}
        <Link to="/notifications" className="font-medium text-primary">
          notifications
        </Link>
        .
      </p>
      <button
        type="button"
        className="mt-2 min-h-11 text-body-sm font-medium text-primary"
        onClick={() => {
          logout.mutate();
        }}
      >
        Sign out
      </button>
    </AuthLayout>
  );
}
