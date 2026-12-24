/**
 * Routes (spec §13.4, §13.11, §15.5), code-split per page (§13.7). The root layout carries
 * the error boundary, titles, toasts and the offline banner. Signed-in areas share the
 * role shell; pages that later phases build open a placeholder instead of a 404.
 * Development-only tools (`/dev/ui-kit`, `/__stills`) are compiled out of production builds.
 */
import { lazy, Suspense } from "react";
import { createBrowserRouter, type RouteObject } from "react-router";
import { PageSkeleton } from "@/components/shell/PageSkeleton";
import {
  ComingSoonPage,
  ForbiddenPage,
  MaintenancePage,
  NotFoundPage,
  RouteError,
} from "./ErrorPages";
import { AdminArea, RequireAuth } from "./guards";
import { UPCOMING } from "./navigation";
import { Root } from "./Root";

// The signed-in shell (navigation, command palette, menus) loads only for signed-in routes.
const LazyRoleShell = lazy(async () => ({ default: (await import("./RoleShell")).RoleShell }));

function RoleShell() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <LazyRoleShell />
    </Suspense>
  );
}

const DEV_TOOLS = import.meta.env.DEV || import.meta.env.VITE_DEV_TOOLS === "1";

const auth: RouteObject[] = [
  {
    path: "login",
    handle: { title: "Sign in" },
    lazy: async () => ({ Component: (await import("@/features/auth/LoginPage")).default }),
  },
  {
    path: "login/totp",
    handle: { title: "Two-step sign-in" },
    lazy: async () => ({ Component: (await import("@/features/auth/TotpLoginPage")).default }),
  },
  {
    path: "register",
    handle: { title: "Create your account" },
    lazy: async () => ({ Component: (await import("@/features/auth/RegisterPage")).default }),
  },
  {
    path: "verify",
    handle: { title: "Verify your account" },
    lazy: async () => ({ Component: (await import("@/features/auth/VerifyPage")).default }),
  },
  {
    path: "verify-email",
    handle: { title: "Verify your email" },
    lazy: async () => ({ Component: (await import("@/features/auth/VerifyEmailPage")).default }),
  },
  {
    path: "forgot-password",
    handle: { title: "Reset your password" },
    lazy: async () => ({ Component: (await import("@/features/auth/ForgotPasswordPage")).default }),
  },
  {
    path: "reset-password",
    handle: { title: "Choose a new password" },
    lazy: async () => ({ Component: (await import("@/features/auth/ResetPasswordPage")).default }),
  },
];

const publicPages: RouteObject[] = [
  {
    index: true,
    lazy: async () => ({ Component: (await import("@/features/landing/LandingPage")).default }),
  },
  {
    path: "projects",
    handle: { title: "Browse projects" },
    lazy: async () => ({
      Component: (await import("@/features/public/PublicProjectsPage")).default,
    }),
  },
  {
    path: "p/:id",
    handle: { title: "Project" },
    lazy: async () => ({
      Component: (await import("@/features/public/PublicProjectPage")).default,
    }),
  },
  {
    path: "d/:id",
    handle: { title: "Developer profile" },
    lazy: async () => ({
      Component: (await import("@/features/profile/PublicProfilePage")).default,
    }),
  },
  {
    // The developer SMS inbox: the server only mounts its API in development, tests and the
    // offline demo stack, so elsewhere this page just says it is off.
    path: "sandbox/sms",
    handle: { title: "SMS inbox" },
    lazy: async () => ({ Component: (await import("@/features/sandbox/SmsSandboxPage")).default }),
  },
  {
    path: "policies/rights",
    handle: { title: "Rights and dispute policy" },
    lazy: async () => ({
      Component: (await import("@/features/policies/PolicyPage")).RightsPolicyPage,
    }),
  },
  {
    path: "privacy",
    handle: { title: "Privacy notice" },
    lazy: async () => ({ Component: (await import("@/features/policies/PolicyPage")).PrivacyPage }),
  },
  {
    path: "terms",
    handle: { title: "Terms of use" },
    lazy: async () => ({ Component: (await import("@/features/policies/PolicyPage")).TermsPage }),
  },
];

function upcoming(prefix: string): RouteObject[] {
  return UPCOMING.filter((item) => item.to.startsWith(prefix)).map((item) => ({
    path: item.to.slice(1),
    handle: { title: item.label },
    element: <ComingSoonPage title={item.label} phase={item.phase ?? 0} />,
  }));
}

const devTools: RouteObject[] = DEV_TOOLS
  ? [
      {
        path: "dev/ui-kit",
        handle: { title: "UI kit" },
        lazy: async () => ({ Component: (await import("@/features/devtools/UiKitPage")).default }),
      },
      {
        path: "__stills",
        handle: { title: "Stills" },
        lazy: async () => ({ Component: (await import("@/features/devtools/StillsPage")).default }),
      },
    ]
  : [];

export const routes: RouteObject[] = [
  {
    element: <Root />,
    errorElement: <RouteError />,
    children: [
      ...publicPages,
      ...auth,
      ...devTools,
      {
        path: "policies/accept",
        handle: { title: "Accept the policies" },
        element: <RequireAuth />,
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import("@/features/policies/AcceptPage")).default,
            }),
          },
        ],
      },
      {
        element: (
          <RequireAuth roles={["DEVELOPER"]}>
            <RoleShell />
          </RequireAuth>
        ),
        children: [
          {
            path: "dev",
            handle: { title: "Dashboard" },
            lazy: async () => ({
              Component: (await import("@/features/home/DeveloperHome")).default,
            }),
          },
          {
            path: "dev/profile",
            handle: { title: "Profile & portfolio" },
            lazy: async () => ({
              Component: (await import("@/features/profile/ProfilePage")).default,
            }),
          },
          {
            path: "dev/challenges",
            handle: { title: "Practice tests" },
            lazy: async () => ({
              Component: (await import("@/features/challenges/ChallengesPage")).default,
            }),
          },
          {
            path: "dev/challenges/test/:attemptId",
            handle: { title: "Practice test" },
            lazy: async () => ({
              Component: (await import("@/features/challenges/TestPage")).default,
            }),
          },
          {
            path: "dev/challenges/code/attempt/:attemptId",
            handle: { title: "Scored coding assessment" },
            lazy: async () => ({
              Component: (await import("@/features/challenges/SessionPage")).default,
            }),
          },
          {
            path: "dev/challenges/code/:challengeId",
            handle: { title: "Coding practice" },
            lazy: async () => ({
              Component: (await import("@/features/challenges/PracticePage")).default,
            }),
          },
          {
            path: "dev/assessments/:attemptId",
            handle: { title: "Role assessment" },
            lazy: async () => ({
              Component: (await import("@/features/assessment/AssessmentPage")).default,
            }),
          },
          {
            path: "dev/find",
            handle: { title: "Find work" },
            lazy: async () => ({
              Component: (await import("@/features/marketplace/FindProjectsPage")).default,
            }),
          },
          {
            path: "dev/projects",
            handle: { title: "My projects" },
            lazy: async () => ({
              Component: (await import("@/features/projects/DevProjectsPage")).default,
            }),
          },
          {
            path: "dev/projects/:id",
            handle: { title: "Project" },
            lazy: async () => ({
              Component: (await import("@/features/marketplace/ProjectBidPage")).default,
            }),
          },
          {
            path: "dev/bids",
            handle: { title: "My bids" },
            lazy: async () => ({
              Component: (await import("@/features/bids/MyBidsPage")).default,
            }),
          },
          {
            path: "dev/bids/:id",
            handle: { title: "Bid" },
            lazy: async () => ({
              Component: (await import("@/features/bids/BidDetailPage")).default,
            }),
          },
          {
            path: "dev/reputation",
            handle: { title: "Reputation" },
            lazy: async () => ({
              Component: (await import("@/features/reputation/ReputationPage")).default,
            }),
          },
          {
            path: "dev/earnings",
            handle: { title: "Earnings" },
            lazy: async () => ({
              Component: (await import("@/features/payments/EarningsPage")).default,
            }),
          },
          ...upcoming("/dev/"),
        ],
      },
      {
        element: (
          <RequireAuth roles={["CLIENT"]}>
            <RoleShell />
          </RequireAuth>
        ),
        children: [
          {
            path: "client",
            handle: { title: "Dashboard" },
            lazy: async () => ({ Component: (await import("@/features/home/ClientHome")).default }),
          },
          {
            path: "client/projects",
            handle: { title: "My projects" },
            lazy: async () => ({
              Component: (await import("@/features/projects/MyProjectsPage")).default,
            }),
          },
          {
            path: "client/projects/new",
            handle: { title: "Create project" },
            lazy: async () => ({
              Component: (await import("@/features/projects/CreateProjectPage")).default,
            }),
          },
          {
            path: "client/projects/:id/plan",
            handle: { title: "Project plan" },
            lazy: async () => ({
              Component: (await import("@/features/projects/PlanPage")).default,
            }),
          },
          {
            path: "client/projects/:id/bids",
            handle: { title: "Bids" },
            lazy: async () => ({
              Component: (await import("@/features/bids/ClientBidsPage")).default,
            }),
          },
          {
            path: "client/projects/:id/team",
            handle: { title: "Team" },
            lazy: async () => ({
              Component: (await import("@/features/team/ClientTeamPage")).default,
            }),
          },
          {
            path: "client/teams",
            handle: { title: "Teams" },
            lazy: async () => ({
              Component: (await import("@/features/team/TeamsPage")).default,
            }),
          },
          {
            path: "client/projects/:id/formation",
            handle: { title: "Team formation" },
            lazy: async () => ({
              Component: (await import("@/features/formation/FormationPage")).default,
            }),
          },
          {
            path: "client/analytics",
            handle: { title: "Analytics" },
            lazy: async () => ({
              Component: (await import("@/features/analytics/ClientAnalyticsPage")).default,
            }),
          },
          {
            path: "client/payments",
            handle: { title: "Payments" },
            lazy: async () => ({
              Component: (await import("@/features/payments/ClientPaymentsPage")).default,
            }),
          },
          {
            path: "client/disputes",
            handle: { title: "Disputes" },
            lazy: async () => ({
              Component: (await import("@/features/disputes/ClientDisputesPage")).default,
            }),
          },
          ...upcoming("/client/"),
        ],
      },
      {
        element: (
          <RequireAuth>
            <RoleShell />
          </RequireAuth>
        ),
        children: [
          {
            path: "settings",
            handle: { title: "Settings" },
            lazy: async () => ({
              Component: (await import("@/features/account/SettingsPage")).default,
            }),
          },
          {
            path: "notifications",
            handle: { title: "Notifications" },
            lazy: async () => ({
              Component: (await import("@/features/notifications/NotificationsPage")).default,
            }),
          },
          // Warnings and limits, and the home of restricted mode (screen 61, §25.7).
          {
            path: "sanctions",
            handle: { title: "Your sanctions" },
            lazy: async () => ({
              Component: (await import("@/features/sanctions/SanctionsPage")).default,
            }),
          },
          // What you reported and what happened, in general terms (§25.8).
          {
            path: "reports",
            handle: { title: "Your reports" },
            lazy: async () => ({
              Component: (await import("@/features/reports/ReportsPage")).default,
            }),
          },
          // A dispute for its parties, in every role's shell (D266): a member who left reads here.
          {
            path: "disputes/:disputeId",
            handle: { title: "Dispute" },
            lazy: async () => ({
              Component: (await import("@/features/disputes/DisputePage")).default,
            }),
          },
          // A client's public record for every signed-in user (screen 56, §25.3.6).
          {
            path: "clients/:clientId",
            handle: { title: "Client profile" },
            lazy: async () => ({
              Component: (await import("@/features/clients/ClientProfilePage")).default,
            }),
          },
          // The agreement for bidders, invited developers and the client (screen 58, §25.5.2).
          {
            path: "projects/:projectId/agreement",
            handle: { title: "Project agreement" },
            lazy: async () => ({
              Component: (await import("@/features/agreement/AgreementPage")).default,
            }),
          },
          // The project workspace (D120, D160): one layout, a lazy route per tab.
          {
            path: "w/:projectId",
            lazy: async () => ({
              Component: (await import("@/features/workspace/WorkspaceLayout")).default,
            }),
            children: [
              {
                index: true,
                lazy: async () => ({
                  Component: (await import("@/features/workspace/WorkspaceLayout")).WorkspaceIndex,
                }),
              },
              {
                path: "overview",
                handle: { title: "Overview" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/OverviewTab")).default,
                }),
              },
              {
                path: "timeline",
                handle: { title: "Timeline" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/TimelineTab")).default,
                }),
              },
              {
                path: "milestones",
                handle: { title: "Milestones" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/MilestonesTab")).default,
                }),
              },
              {
                path: "risks",
                handle: { title: "Risks" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/RisksTab")).default,
                }),
              },
              {
                path: "tasks",
                handle: { title: "Tasks" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/TasksTab")).default,
                }),
              },
              {
                path: "check-ins",
                handle: { title: "Check-ins" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/CheckinsTab")).default,
                }),
              },
              {
                path: "files",
                handle: { title: "Files" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/FilesTab")).default,
                }),
              },
              {
                path: "discussion",
                handle: { title: "Discussion" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/DiscussionTab")).default,
                }),
              },
              {
                path: "payments",
                handle: { title: "Payments" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/PaymentsTab")).default,
                }),
              },
              {
                path: "evidence",
                handle: { title: "Evidence" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/EvidenceTab")).default,
                }),
              },
              {
                path: "team",
                handle: { title: "Team" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/WorkspaceTeamPage")).default,
                }),
              },
              {
                path: "agreement",
                handle: { title: "Agreement" },
                lazy: async () => ({
                  Component: (await import("@/features/agreement/AgreementTab")).default,
                }),
              },
              {
                path: "plan-changes",
                handle: { title: "Plan changes" },
                lazy: async () => ({
                  Component: (await import("@/features/agreement/PlanChangesTab")).default,
                }),
              },
              {
                path: "reviews",
                handle: { title: "Reviews" },
                lazy: async () => ({
                  Component: (await import("@/features/reviews/ReviewsTab")).default,
                }),
              },
              {
                path: "disputes",
                handle: { title: "Disputes" },
                lazy: async () => ({
                  Component: (await import("@/features/workspace/DisputesTab")).default,
                }),
              },
              {
                path: "post-mortem",
                handle: { title: "Post-mortem" },
                lazy: async () => ({
                  Component: (await import("@/features/postmortem/PostMortemTab")).default,
                }),
              },
            ],
          },
        ],
      },
      {
        path: "admin/setup-2fa",
        handle: { title: "Set up two-step sign-in" },
        lazy: async () => {
          const { default: Page } = await import("@/features/admin/SetupTwoFactorPage");
          return {
            element: (
              <RequireAuth roles={["ADMIN"]}>
                <Page />
              </RequireAuth>
            ),
          };
        },
      },
      { path: "admin/*", handle: { title: "Administration" }, element: <AdminArea /> },
      { path: "403", handle: { title: "Not allowed" }, element: <ForbiddenPage /> },
      { path: "maintenance", handle: { title: "Updating" }, element: <MaintenancePage /> },
      { path: "*", handle: { title: "Page not found" }, element: <NotFoundPage /> },
    ],
  },
];

export const router = createBrowserRouter(routes);
