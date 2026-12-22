/** Admin navigation (spec §13.4). Lives in the admin chunk: other roles never download it. */
import {
  BadgeCheck,
  ChartPie,
  ClipboardCheck,
  CreditCard,
  FileClock,
  Flag,
  FolderKanban,
  Gavel,
  House,
  Library,
  Medal,
  MessageSquareWarning,
  ScrollText,
  Settings,
  Siren,
  Users,
  Workflow,
} from "lucide-react";
import type { NavItem } from "@/app/navigation";
import type { ShellNav } from "@/components/shell/AppShell";

const sidebar: NavItem[] = [
  { label: "Dashboard", to: "/admin", icon: House },
  { label: "Users", to: "/admin/users", icon: Users },
  { label: "Projects", to: "/admin/projects", icon: FolderKanban },
  { label: "Team formation runs", to: "/admin/formation-runs", icon: Workflow },
  { label: "Assessments", to: "/admin/assessments", icon: ClipboardCheck },
  { label: "Integrity flags", to: "/admin/flags", icon: Flag },
  { label: "Reports", to: "/admin/reports", icon: MessageSquareWarning },
  { label: "Platform alerts", to: "/admin/alerts", icon: Siren },
  { label: "Disputes", to: "/admin/disputes", icon: Gavel },
  // Recalculation moves to the Phase 12 admin console with the jobs API (DECISIONS D92).
  { label: "Reputation", to: "/admin/reputation", icon: Medal },
  // The admin Payments page is Phase 12's (D180); until then `make ledger-report` traces money.
  { label: "Payments", to: "/admin/payments", icon: CreditCard },
  { label: "Fairness analytics", to: "/admin/fairness", icon: ChartPie },
  { label: "Content", to: "/admin/content", icon: Library },
  { label: "Policies", to: "/admin/policies", icon: ScrollText },
  { label: "Platform settings", to: "/admin/settings", icon: Settings },
  { label: "Audit log", to: "/admin/audit", icon: FileClock },
  { label: "My account", to: "/settings", icon: BadgeCheck },
];

function find(path: string, label?: string): NavItem {
  const item = sidebar.find((i) => i.to === path);
  if (!item) throw new Error(`admin navigation: unknown path ${path}`);
  return label ? { ...item, label } : item;
}

export const ADMIN_NAV: ShellNav = {
  home: "/admin",
  sidebar,
  tabs: [find("/admin", "Dashboard"), find("/admin/disputes"), find("/admin/flags", "Flags")],
  profilePath: "/settings",
};
