"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import DashboardShell from "../components/dashboard-shell";
import { projectRequest } from "../lib/api";
import { useProjectWriteAccess } from "../lib/m3";

type Agent = { id: string; name: string };
type Version = { id: string; version_n: number; status: string };
type Deployment = {
  id: string; agent_id: string; agent_version_id: string; environment: string;
  status: string; revision: number;
};
type Revision = { revision: number; action: string; status: string; agent_version_id: string; created_at: string };
type Worker = {
  id: string; identity: string; status: string; heartbeat_at: string;
  lease_expires_at: string; stale: boolean; capacity: number; assigned_session_ids: string[];
};
type DeploymentStatus = { pinned_sessions: number; active_sessions: number };

export default function DeploymentsPage() {
  const router = useRouter();
  const { canWrite, roleLoading, roleError } = useProjectWriteAccess();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [workers, setWorkers] = useState<Worker[]>([]);
  const [history, setHistory] = useState<Revision[]>([]);
  const [status, setStatus] = useState<DeploymentStatus | null>(null);
  const [agentId, setAgentId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [environment, setEnvironment] = useState("development");
  const [selectedId, setSelectedId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selected = deployments.find((item) => item.id === selectedId);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [agentData, deploymentData, workerData] = await Promise.all([
        projectRequest<{ items: Agent[] }>("/agents"),
        projectRequest<{ items: Deployment[] }>("/deployments"),
        projectRequest<{ items: Worker[] }>("/workers"),
      ]);
      setAgents(agentData.items);
      setDeployments(deploymentData.items);
      setWorkers(workerData.items);
      setAgentId((current) => current || agentData.items[0]?.id || "");
      setSelectedId((current) => current || deploymentData.items[0]?.id || "");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load deployments");
    } finally { setLoading(false); }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load server state on navigation.
  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!agentId) return;
    let active = true;
    projectRequest<{ items: Version[] }>(`/agents/${agentId}/versions`)
      .then((data) => {
        if (!active) return;
        const published = data.items.filter((item) => item.status === "published");
        setVersions(published);
        setVersionId(published[0]?.id ?? "");
      })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Unable to load versions"); });
    return () => { active = false; };
  }, [agentId]);

  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    Promise.all([
      projectRequest<{ items: Revision[] }>(`/deployments/${selectedId}/history`),
      projectRequest<DeploymentStatus>(`/deployments/${selectedId}/status`),
    ]).then(([revisions, details]) => {
      if (active) { setHistory(revisions.items); setStatus(details); }
    }).catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Unable to load deployment status"); });
    return () => { active = false; };
  }, [selectedId, deployments]);

  async function createDeployment(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canWrite || !agentId || !versionId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await projectRequest<Deployment>("/deployments", {
        method: "POST", body: JSON.stringify({ agent_id: agentId, agent_version_id: versionId, environment }),
      });
      await refresh();
      setSelectedId(created.id);
      setNotice("Deployment created. Activate it to accept new sessions.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create deployment"); }
    finally { setBusy(false); }
  }

  async function change(action: "activate" | "pause" | "promote" | "rollback") {
    if (!selected || !canWrite) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await projectRequest<Deployment>(`/deployments/${selected.id}/${action}`, {
        method: "POST",
        ...(action === "promote" ? { body: JSON.stringify({ agent_version_id: versionId }) } : {}),
      });
      await refresh();
      setNotice(`Deployment ${action} completed.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : `Unable to ${action} deployment`); }
    finally { setBusy(false); }
  }

  async function startSession() {
    if (!selected || selected.status !== "active") return;
    setBusy(true); setError("");
    try {
      const session = await projectRequest<{ id: string }>("/sessions", {
        method: "POST", body: JSON.stringify({ deployment_id: selected.id }),
      });
      router.push(`/agents/${selected.agent_id}/playground?session=${session.id}`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to start session"); }
    finally { setBusy(false); }
  }

  return <DashboardShell breadcrumb="Deployments" showCreateAgent={false}>
    <div className="mx-auto max-w-[1160px] space-y-7 px-8 py-10">
      <div><h1 className="text-[26px] font-semibold tracking-tight">Deployments</h1>
        <p className="mt-1 text-sm text-neutral-500">Pin a published version to an environment and inspect active workers.</p></div>
      {(error || roleError) && <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error || roleError}</p>}
      {notice && <p role="status" className="rounded-md border border-green-200 bg-green-50 p-3 text-sm text-green-800">{notice}</p>}
      {!roleLoading && !canWrite && <p className="rounded-md border p-3 text-sm text-neutral-600">Read-only access. A developer, admin, or owner role is required to change deployments.</p>}
      {canWrite && <form onSubmit={(event) => void createDeployment(event)} className="grid gap-3 rounded-lg border border-neutral-200 p-5 md:grid-cols-4">
        <label className="text-xs font-medium">Agent<select aria-label="Agent" value={agentId} onChange={(event) => setAgentId(event.target.value)} className="mt-1 block h-9 w-full rounded border px-2 text-sm">{agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
        <label className="text-xs font-medium">Published version<select aria-label="Published version" value={versionId} onChange={(event) => setVersionId(event.target.value)} className="mt-1 block h-9 w-full rounded border px-2 text-sm">{versions.map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}</select></label>
        <label className="text-xs font-medium">Environment<input value={environment} onChange={(event) => setEnvironment(event.target.value)} maxLength={64} required className="mt-1 block h-9 w-full rounded border px-2 text-sm" /></label>
        <button type="submit" disabled={busy || !versionId} className="self-end rounded bg-neutral-950 px-3 py-2 text-xs font-medium text-white disabled:opacity-50">Create deployment</button>
      </form>}
      <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
        <section className="rounded-lg border border-neutral-200 p-4"><h2 className="mb-3 text-sm font-semibold">Environments</h2>
          {loading ? <p className="text-sm text-neutral-500">Loading deployments…</p> : deployments.length === 0 ? <p className="text-sm text-neutral-500">No deployments yet.</p> :
            <div className="space-y-2">{deployments.map((deployment) => <button type="button" key={deployment.id} onClick={() => setSelectedId(deployment.id)} className={`w-full rounded-md border px-3 py-2 text-left text-xs ${selectedId === deployment.id ? "border-neutral-950" : "border-neutral-200 hover:bg-neutral-50"}`}>
              <span className="font-medium">{agents.find((agent) => agent.id === deployment.agent_id)?.name ?? deployment.agent_id}</span><span className="ml-2 text-neutral-500">{deployment.environment}</span><span className="mt-1 block capitalize text-neutral-500">{deployment.status} · revision {deployment.revision}</span>
            </button>)}</div>}
        </section>
        <section className="rounded-lg border border-neutral-200 p-5"><h2 className="text-sm font-semibold">Deployment status</h2>
          {!selected ? <p className="mt-3 text-sm text-neutral-500">Choose a deployment.</p> : <div className="mt-4 space-y-4 text-sm">
            <div className="grid gap-3 sm:grid-cols-3"><p>Environment: <strong>{selected.environment}</strong></p><p>Status: <strong className="capitalize">{selected.status}</strong></p><p>Revision: <strong>{selected.revision}</strong></p></div>
            <p>Deployed version: <code className="break-all text-xs">{selected.agent_version_id}</code></p>
            <p className="text-neutral-600">Pinned sessions: {status?.pinned_sessions ?? "—"} · Active sessions: {status?.active_sessions ?? "—"}</p>
            <div className="flex flex-wrap gap-2">
              {canWrite && <><button type="button" disabled={busy || selected.status === "active"} onClick={() => void change("activate")} className="rounded border px-3 py-1.5 text-xs disabled:opacity-40">Activate</button><button type="button" disabled={busy || selected.status === "paused"} onClick={() => void change("pause")} className="rounded border px-3 py-1.5 text-xs disabled:opacity-40">Pause</button><button type="button" disabled={busy || !versionId || versionId === selected.agent_version_id || agentId !== selected.agent_id} onClick={() => void change("promote")} className="rounded border px-3 py-1.5 text-xs disabled:opacity-40">Promote selected version</button><button type="button" disabled={busy || history.every((item) => item.agent_version_id === selected.agent_version_id)} onClick={() => void change("rollback")} className="rounded border px-3 py-1.5 text-xs disabled:opacity-40">Rollback</button></>}
              <button type="button" disabled={busy || selected.status !== "active"} onClick={() => void startSession()} className="rounded bg-neutral-950 px-3 py-1.5 text-xs text-white disabled:opacity-40">Start session</button>
              <Link href={`/agents/${selected.agent_id}/versions`} className="rounded border px-3 py-1.5 text-xs">Agent versions</Link>
            </div>
            <div><h3 className="mb-2 text-xs font-semibold uppercase text-neutral-500">History</h3>{history.length === 0 ? <p className="text-xs text-neutral-500">No history yet.</p> : <ul className="space-y-1 text-xs">{history.map((item) => <li key={item.revision} className="rounded border px-3 py-2">Revision {item.revision}: {item.action} → {item.status} · {item.agent_version_id.slice(0, 8)}</li>)}</ul>}</div>
          </div>}
        </section>
      </div>
      <section className="rounded-lg border border-neutral-200 p-5"><div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-semibold">Worker health</h2><button type="button" onClick={() => void refresh()} className="rounded border px-3 py-1.5 text-xs">Refresh</button></div>
        {workers.length === 0 ? <p className="text-sm text-neutral-500">No workers registered for this project.</p> : <div className="space-y-2">{workers.map((worker) => <div key={worker.id} className="rounded border px-3 py-2 text-xs"><strong>{worker.identity}</strong><span className="ml-3 capitalize">{worker.stale ? "stale" : worker.status}</span><p className="mt-1 text-neutral-500">Heartbeat {new Date(worker.heartbeat_at).toLocaleString()} · Lease until {new Date(worker.lease_expires_at).toLocaleString()} · Capacity {worker.capacity} · Assigned {worker.assigned_session_ids.length}</p></div>)}</div>}
      </section>
    </div>
  </DashboardShell>;
}
