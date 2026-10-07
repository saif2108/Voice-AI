"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import DashboardShell from "./components/dashboard-shell";
import { projectRequest } from "./lib/api";

type Overview = {
  total_agents: number;
  total_sessions: number;
  active_sessions: number;
  message_count: number;
  recent_agents: { id: string; name: string; description: string; status: string }[];
};

export default function Home() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    projectRequest<Overview>("/overview").then((result) => {
      if (!cancelled) setData(result);
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : "Could not load overview.");
    });
    return () => { cancelled = true; };
  }, [attempt]);

  return <DashboardShell breadcrumb="Overview">
    <div className="mx-auto max-w-[1080px] px-8 py-12">
      <div className="border-b border-neutral-200 pb-8">
        <h1 className="text-[28px] font-semibold tracking-[-0.035em]">Overview</h1>
        <p className="mt-2 text-[13px] text-neutral-500">Build, test, and operate your realtime AI agents.</p>
      </div>
      {error ? <div role="alert" className="mt-8 text-sm text-red-700">
        <p>{error}</p>
        <button type="button" className="mt-3 rounded-md border px-3 py-2" onClick={() => {
          setError(""); setData(null); setAttempt((value) => value + 1);
        }}>Retry</button>
      </div> : !data ? <p role="status" className="mt-8 text-sm text-neutral-500">Loading project overview…</p> : <>
        <section aria-label="Project statistics" className="mt-8 grid grid-cols-2 gap-6 border-y border-neutral-200 py-5 sm:grid-cols-4">
          {[["Agents", data.total_agents], ["Sessions", data.total_sessions],
            ["Active sessions", data.active_sessions], ["Messages", data.message_count]].map(([label, value]) =>
            <div key={label}><p className="text-[11px] text-neutral-500">{label}</p>
              <p className="mt-2 text-[20px] font-medium">{value.toLocaleString()}</p></div>)}
        </section>
        <p className="mt-2 text-[11px] text-neutral-500">Usage shows persisted conversation messages; billing estimates are not available.</p>
        <section className="mt-10">
          <h2 className="text-sm font-medium">Recent agents</h2>
          {data.total_agents === 0 ? <div className="mt-4 rounded-md border border-neutral-200 p-6">
            <p className="text-sm">Create your first agent</p>
            <Link href="/agents/new" className="mt-3 inline-block text-sm underline">Create agent</Link>
          </div> : <ul className="mt-4 divide-y divide-neutral-200 rounded-md border border-neutral-200">
            {data.recent_agents.map((agent) => <li key={agent.id}>
              <Link href={`/agents/${agent.id}/overview`} className="block p-4 hover:bg-neutral-50">
                <p className="text-sm font-medium">{agent.name}</p>
                <p className="mt-1 text-xs text-neutral-500">{agent.description || agent.status}</p>
              </Link>
            </li>)}
          </ul>}
        </section>
      </>}
    </div>
  </DashboardShell>;
}
