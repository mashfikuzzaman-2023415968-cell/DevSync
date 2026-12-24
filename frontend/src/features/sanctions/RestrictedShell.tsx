/** The frame of restricted mode (§25.7.4): no project navigation, only the pages a suspended
 * person can open and the way out. */
import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { Wordmark } from "@/components/brand/Logo";
import { Button } from "@/components/ui/Button";
import { useLogout } from "@/features/auth/api";
import { cn } from "@/lib/cn";
import { useMySanctions } from "./api";

export function RestrictedShell({ children }: { children: ReactNode }) {
  const logout = useLogout();
  const final = useMySanctions().data?.final ?? true; // no link that could refuse them
  const link = ({ isActive }: { isActive: boolean }) =>
    cn(
      "inline-flex min-h-11 items-center border-b-2 px-3 text-body-sm",
      isActive
        ? "border-primary font-medium text-text"
        : "border-transparent text-text-muted hover:text-text",
    );
  return (
    <div className="min-h-dvh bg-bg">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-4 focus:py-2 focus:shadow-md"
      >
        Skip to content
      </a>
      <header className="border-b border-border bg-surface pt-[env(safe-area-inset-top)]">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-2 sm:px-6">
          <Wordmark />
          <Button
            variant="outline"
            loading={logout.isPending}
            onClick={() => {
              logout.mutate();
            }}
          >
            Sign out
          </Button>
        </div>
        <nav aria-label="Your account" className="mx-auto max-w-3xl px-1 sm:px-3">
          <ul className="flex gap-1">
            <li>
              <NavLink to="/sanctions" className={link}>
                Your sanctions
              </NavLink>
            </li>
            {final ? null : (
              <li>
                <NavLink to="/notifications" className={link}>
                  Notifications
                </NavLink>
              </li>
            )}
          </ul>
        </nav>
      </header>
      <main
        id="main"
        className="mx-auto max-w-3xl px-4 pb-[max(env(safe-area-inset-bottom),48px)] pt-6 sm:px-6"
      >
        {children}
      </main>
    </div>
  );
}
