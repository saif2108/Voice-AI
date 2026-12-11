
"use client";

import Link from "next/link";
import {
  Activity,
  Code2,
  LayoutDashboard,
  MessageSquare,
  GitBranch,
  Plus,
  Settings,
  Sparkles,
  Users,
  LogOut,
  Server,
  FlaskConical,
  ClipboardCheck,
  Menu as MenuIcon,
} from "lucide-react";
import { usePathname, useRouter } from "next/navigation";

const navigation = [
  { label: "Overview", href: "/overview", icon: LayoutDashboard },
  { label: "Agents", href: "/agents", icon: Sparkles },
  { label: "Sessions", href: "/sessions", icon: MessageSquare },
  { label: "Insurance Claims", href: "/insurance-claims", icon: ClipboardCheck },
  { label: "Workflows", href: "/workflows", icon: GitBranch },
  { label: "Deployments", href: "/deployments", icon: Server },
  { label: "Execution", href: "/execution", icon: Activity },
  { label: "Evaluations", href: "/evaluations", icon: FlaskConical },
];

type DashboardShellProps = {
  children: React.ReactNode;
  breadcrumb?: string;
  showCreateAgent?: boolean;
};

export default function DashboardShell({
  children,
  breadcrumb,
  showCreateAgent = true,
}: DashboardShellProps) {
  const pathname = usePathname();
  const router = useRouter();

  function signOut() {
    localStorage.removeItem("xymphony_access_token");
    localStorage.removeItem("xymphony_project_id");
    localStorage.removeItem("xymphony_user_id");
    router.replace("/login");
  }

  const currentPage =
    breadcrumb ??
    navigation.find((item) => item.href === pathname)?.label ??
    "Overview";

  return (
    <div className="min-h-screen bg-white text-neutral-950">
      <div className="flex min-h-screen flex-col md:flex-row">
        <div className="flex h-14 items-center justify-between border-b border-neutral-200 px-4 md:hidden">
          <Link href="/" className="text-[15px] font-semibold tracking-[-0.02em] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
            Voice AI
          </Link>
          <details className="relative">
            <summary className="flex cursor-pointer list-none items-center gap-2 rounded-md border border-neutral-200 px-3 py-2 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              <MenuIcon className="h-4 w-4" /> Menu
            </summary>
            <nav aria-label="Mobile navigation" className="absolute right-0 top-full z-20 mt-2 w-56 rounded-lg border border-neutral-200 bg-white p-2 shadow-lg">
              {navigation.map((item) => {
                const Icon = item.icon;
                const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                return <Link key={item.href} href={item.href} aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-2 rounded-md px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-neutral-950 ${active ? "bg-neutral-100 font-medium" : "hover:bg-neutral-50"}`}>
                  <Icon className="h-4 w-4" />{item.label}
                </Link>;
              })}
              <Link href="/members" className="flex items-center gap-2 rounded-md px-3 py-2 text-sm hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-neutral-950">
                <Users className="h-4 w-4" />Members
              </Link>
              <button type="button" onClick={signOut} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-neutral-950">
                <LogOut className="h-4 w-4" />Sign out
              </button>
            </nav>
          </details>
        </div>
        <aside className="hidden w-[224px] shrink-0 flex-col border-r border-neutral-200 bg-white md:flex">
          <div className="flex h-14 items-center border-b border-neutral-200 px-5">
            <Link
              href="/"
              className="text-[15px] font-semibold tracking-[-0.02em]"
            >
              Voice AI
            </Link>
          </div>

          <div className="px-3 py-4">
            <div className="flex w-full items-center gap-3 rounded-md px-2.5 py-2 text-left" title="Workspace switching is not available yet">
              <div className="flex h-7 w-7 items-center justify-center rounded-md border border-neutral-200 text-[11px] font-semibold">
                V
              </div>

              <div className="min-w-0">
                <p className="truncate text-[12px] font-medium">
                  My Workspace
                </p>
                <p className="mt-0.5 text-[11px] text-neutral-500">
                  Development
                </p>
              </div>
            </div>
          </div>

          <div className="px-3 pb-3">
            <button
              type="button"
              onClick={signOut}
              className="flex h-8 w-full items-center gap-2 rounded px-2.5 text-left text-xs text-neutral-600 hover:bg-neutral-100"
            >
              <LogOut className="h-3.5 w-3.5" /> Sign out
            </button>
          </div>

          <nav className="px-3">
            <p className="px-2.5 pb-2 text-[10px] font-medium uppercase tracking-[0.12em] text-neutral-400">
              Workspace
            </p>

            <div className="space-y-0.5">
              {navigation.map((item) => {
                const Icon = item.icon;

                const active =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[12px] transition-colors ${
                      active
                        ? "bg-neutral-100 font-medium text-neutral-950"
                        : "text-neutral-500 hover:bg-neutral-50 hover:text-neutral-900"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" strokeWidth={1.8} />
                    {item.label}
                  </Link>
                );
              })}
              <span title="Analytics is not available yet" className="flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[12px] text-neutral-400" aria-disabled="true">
                <Activity className="h-3.5 w-3.5" strokeWidth={1.8} /> Analytics (coming soon)
              </span>
            </div>

            <p className="px-2.5 pb-2 pt-8 text-[10px] font-medium uppercase tracking-[0.12em] text-neutral-400">
              Developer
            </p>

            <div className="space-y-0.5">
              <a
                href={`${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000"}/docs`}
                className="flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[12px] text-neutral-500 transition-colors hover:bg-neutral-50 hover:text-neutral-900"
              >
                <Code2 className="h-3.5 w-3.5" strokeWidth={1.8} />
                API
              </a>

              <Link
                href="/members"
                className="flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[12px] text-neutral-500 transition-colors hover:bg-neutral-50 hover:text-neutral-900"
              >
                <Users className="h-3.5 w-3.5" strokeWidth={1.8} />
                Members
              </Link>
            </div>
          </nav>

          <div className="mt-auto border-t border-neutral-200 p-3">
            <span title="Settings is not available yet" aria-disabled="true" className="flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[12px] text-neutral-400">
              <Settings className="h-3.5 w-3.5" strokeWidth={1.8} />
              Settings (coming soon)
            </span>

            <div className="mt-2 flex items-center gap-2.5 border-t border-neutral-100 px-2.5 pt-3">
              <div className="flex h-7 w-7 items-center justify-center rounded-full border border-neutral-200 text-[10px] font-medium">
                R
              </div>

              <div>
                <p className="text-[11px] font-medium">Developer</p>
                <p className="mt-0.5 text-[10px] text-neutral-400">
                  Local account
                </p>
              </div>
            </div>
          </div>
        </aside>

        <main className="min-w-0 flex-1">
          <header className="flex h-14 items-center justify-between gap-3 border-b border-neutral-200 px-4 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-2 text-[12px]">
              <span className="text-neutral-400">My Workspace</span>
              <span className="text-neutral-300">/</span>
              <span className="truncate text-neutral-700">{currentPage}</span>
            </div>

            {showCreateAgent && (
              <Link
                href="/agents/new"
                className="flex h-8 items-center gap-1.5 rounded-md bg-neutral-950 px-3 text-[11px] font-medium text-white transition-colors hover:bg-neutral-800"
              >
                <Plus className="h-3.5 w-3.5" />
                Create agent
              </Link>
            )}
          </header>

          <div className="min-w-0">{children}</div>
        </main>
      </div>
    </div>
  );
}
