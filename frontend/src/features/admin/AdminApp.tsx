/** Admin area (separate chunk, spec §14.17): shell with admin navigation and its pages.
 * Loaded only after the server confirms an admin session with TOTP. */
import { Route, Routes } from "react-router";
import { ComingSoonPage } from "@/app/ErrorPages";
import { NotFoundPage } from "@/app/ErrorPages";
import { AppShell } from "@/components/shell/AppShell";
import AdminHome from "./AdminHome";
import { AlertPage, AlertQueue } from "./alerts/AdminAlerts";
import AdminAudit from "./audit/AdminAudit";
import AdminContent from "./content/AdminContent";
import AdminFairness from "./fairness/AdminFairness";
import { AssessmentDetailPage, AssessmentQueue } from "./assessments/AssessmentsAdmin";
import { CodingSessionPage } from "./assessments/CodingSessionPage";
import { DisputeCasePage, DisputeQueue } from "./disputes/AdminDisputes";
import { ContestPage, ContestQueue, FlagPage, FlagQueue } from "./flags/AdminFlags";
import { RunList, RunPage } from "./formation/AdminRuns";
import { PolicyList, PolicyVersionPage } from "./policies/AdminPolicies";
import { PaymentsPage, TransactionPage, WalletPage } from "./payments/AdminPayments";
import { ProjectList, ProjectPage } from "./projects/AdminProjects";
import { ReputationPage, ReputationSearch } from "./reputation/AdminReputation";
import { ReportPage, ReportQueue } from "./reports/AdminReports";
import AdminSettings from "./settings/AdminSettings";
import { SanctionAppeals, UserList, UserPage, Verifications } from "./users/AdminUsers";
import { ADMIN_NAV } from "./nav";

export default function AdminApp() {
  return (
    <AppShell nav={ADMIN_NAV}>
      <Routes>
        <Route index element={<AdminHome />} />
        <Route path="assessments" element={<AssessmentQueue />} />
        <Route path="assessments/coding/:attemptId" element={<CodingSessionPage />} />
        <Route path="assessments/:attemptId" element={<AssessmentDetailPage />} />
        <Route path="disputes" element={<DisputeQueue />} />
        <Route path="disputes/:disputeId" element={<DisputeCasePage />} />
        <Route path="users" element={<UserList />} />
        <Route path="users/verifications" element={<Verifications />} />
        <Route path="users/appeals" element={<SanctionAppeals />} />
        <Route path="users/:userId" element={<UserPage />} />
        <Route path="settings" element={<AdminSettings />} />
        <Route path="policies" element={<PolicyList />} />
        <Route path="policies/:documentId" element={<PolicyVersionPage />} />
        <Route path="reputation" element={<ReputationSearch />} />
        <Route path="reputation/:userId" element={<ReputationPage />} />
        <Route path="payments" element={<PaymentsPage />} />
        <Route path="payments/:transactionId" element={<TransactionPage />} />
        <Route path="users/:userId/wallet" element={<WalletPage />} />
        <Route path="formation-runs" element={<RunList />} />
        <Route path="formation-runs/:runId" element={<RunPage />} />
        <Route path="audit" element={<AdminAudit />} />
        <Route path="fairness" element={<AdminFairness />} />
        <Route path="content" element={<AdminContent />} />
        <Route path="alerts" element={<AlertQueue />} />
        <Route path="alerts/:alertId" element={<AlertPage />} />
        <Route path="projects" element={<ProjectList />} />
        <Route path="projects/:projectId" element={<ProjectPage />} />
        <Route path="reports" element={<ReportQueue />} />
        <Route path="reports/:reportId" element={<ReportPage />} />
        <Route path="flags" element={<FlagQueue />} />
        <Route path="flags/:flagId" element={<FlagPage />} />
        <Route path="contests" element={<ContestQueue />} />
        <Route path="contests/:contestId" element={<ContestPage />} />
        {ADMIN_NAV.sidebar
          .filter((item) => item.phase !== undefined && item.to.startsWith("/admin/"))
          .map((item) => (
            <Route
              key={item.to}
              path={item.to.slice("/admin/".length)}
              element={<ComingSoonPage title={item.label} phase={item.phase ?? 0} />}
            />
          ))}
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </AppShell>
  );
}
