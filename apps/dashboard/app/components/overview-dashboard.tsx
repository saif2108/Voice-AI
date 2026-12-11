import Link from "next/link";
import { ArrowRight, ClipboardCheck, MessageSquare, Plus, Sparkles } from "lucide-react";
import DashboardShell from "./dashboard-shell";

const summaryCards = [
  { label: "Agents", description: "Workspace agent total", icon: Sparkles },
  { label: "Active sessions", description: "Currently running sessions", icon: MessageSquare },
  { label: "Usage", description: "Workspace usage summary", icon: ClipboardCheck },
];

export default function OverviewDashboard() {
  return (
    <DashboardShell breadcrumb="Overview">
      <div className="mx-auto w-full max-w-[1080px] px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
        <div className="flex flex-col gap-4 border-b border-neutral-200 pb-7 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-neutral-500">Workspace</p>
            <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-[28px]">Overview</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-neutral-600">
              Build, test, and operate your realtime AI agents from one place.
            </p>
          </div>
          <Link href="/agents/new" className="inline-flex min-h-10 items-center justify-center gap-2 rounded-md bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
            <Plus aria-hidden="true" className="h-4 w-4" /> Create agent
          </Link>
        </div>

        <section aria-label="Workspace summary" className="mt-7 grid gap-3 sm:grid-cols-3">
          {summaryCards.map(({ label, description, icon: Icon }) => (
            <div key={label} className="min-w-0 rounded-xl border border-neutral-200 bg-white p-4 sm:p-5">
              <div className="flex items-center gap-2 text-sm font-medium text-neutral-700">
                <Icon aria-hidden="true" className="h-4 w-4 text-neutral-500" /> {label}
              </div>
              <p className="mt-4 text-2xl font-semibold tabular-nums text-neutral-500" aria-label={`${label} data unavailable`}>—</p>
              <p className="mt-1 text-xs leading-5 text-neutral-500">{description} is not available in this overview yet.</p>
            </div>
          ))}
        </section>

        <section aria-labelledby="overview-actions" className="mt-9">
          <div className="border-b border-neutral-200 pb-3">
            <h2 id="overview-actions" className="text-base font-semibold">Get started</h2>
            <p className="mt-1 text-sm text-neutral-500">Choose a workspace task to continue.</p>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <Link href="/agents/new" className="group flex min-h-24 items-center justify-between gap-4 rounded-xl border border-neutral-200 p-4 hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              <span className="flex min-w-0 items-center gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-neutral-200 bg-white"><Sparkles aria-hidden="true" className="h-5 w-5" /></span>
                <span className="min-w-0"><span className="block text-sm font-medium">Create an agent</span><span className="mt-1 block text-xs leading-5 text-neutral-500">Configure behavior, voice, and AI providers.</span></span>
              </span>
              <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0 text-neutral-400 group-hover:text-neutral-900" />
            </Link>
            <Link href="/insurance-claims" className="group flex min-h-24 items-center justify-between gap-4 rounded-xl border border-neutral-200 p-4 hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              <span className="flex min-w-0 items-center gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-neutral-200 bg-white"><ClipboardCheck aria-hidden="true" className="h-5 w-5" /></span>
                <span className="min-w-0"><span className="block text-sm font-medium">Explore Insurance Claims</span><span className="mt-1 block text-xs leading-5 text-neutral-500">Open the separate guided claims demo.</span></span>
              </span>
              <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0 text-neutral-400 group-hover:text-neutral-900" />
            </Link>
          </div>
        </section>
      </div>
    </DashboardShell>
  );
}
