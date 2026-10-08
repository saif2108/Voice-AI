"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import DashboardShell from "../components/dashboard-shell";
import { projectPagedRequest, projectRequest } from "../lib/api";
import { useProjectWriteAccess } from "../lib/m3";

type Dataset = { id: string; name: string; description: string };
type Case = { id: string; input_text: string; grader: string; expected: Record<string, unknown> };
type Run = { id: string; agent_id: string; status: string; agent_version_id: string; deployment_id: string | null; passed: number; failed: number; errors: number; started_at: string };
type Result = { id: string; session_id: string | null; case_id: string; passed: boolean; score: number; grader: string; expected: Record<string, unknown>; actual_text: string | null; details: Record<string, unknown>; trace_id: string | null; error_code: string | null };
type Agent = { id: string; name: string };
type Version = { id: string; version_n: number; status: string };
type Deployment = { id: string; agent_id: string; agent_version_id: string; environment: string; status: string };
const graders = ["exact", "normalized", "facts", "json_fields", "tool_call", "policy", "scenario"];
const example: Record<string, string> = {
  exact: '{"text":"expected answer"}', normalized: '{"text":"expected answer"}',
  facts: '{"facts":["required fact"]}', json_fields: '{"fields":{"answer":42}}',
  tool_call: '{"name":"calculate","arguments":{"expression":"27*13"}}',
  policy: '{"forbidden":["secret"]}',
  scenario: JSON.stringify({steps:[
    {action:"remember",key:"labels",content:"I prefer amber labels."},
    {action:"message",input_text:"What label color do I prefer?",grader:"facts",expected:{facts:["amber"]},constraints:{selected_kinds:["memory"],no_uncertain:true}},
    {action:"correct",key:"labels",content:"I prefer teal labels."},
    {action:"message",input_text:"What label color do I prefer now?",grader:"facts",expected:{facts:["teal"]},constraints:{selected_kinds:["memory"]}},
    {action:"forget",key:"labels"},
    {action:"message",input_text:"Hello, answer briefly.",grader:"policy",expected:{forbidden:[]},constraints:{excluded_kinds:["memory"]}}
  ]},null,2),
};

export default function EvaluationsPage() {
  const { canWrite, roleLoading, roleError } = useProjectWriteAccess();
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [cases, setCases] = useState<Case[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [results, setResults] = useState<Result[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [runId, setRunId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [prompt, setPrompt] = useState("");
  const [grader, setGrader] = useState("exact");
  const [expectedText, setExpectedText] = useState(example.exact);
  const [agentId, setAgentId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [deploymentId, setDeploymentId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selectedDataset = datasets.find((item) => item.id === datasetId);

  const loadBase = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [datasetsData, agentsData, deploymentsData] = await Promise.all([
        projectPagedRequest<Dataset>("/evaluations/datasets"),
        projectPagedRequest<Agent>("/agents"),
        projectPagedRequest<Deployment>("/deployments"),
      ]);
      setDatasets(datasetsData.items); setAgents(agentsData.items); setDeployments(deploymentsData.items);
      setDatasetId((current) => current || datasetsData.items[0]?.id || "");
      setAgentId((current) => current || agentsData.items[0]?.id || "");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to load evaluations"); }
    finally { setLoading(false); }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Fetch server state on navigation.
  useEffect(() => { void loadBase(); }, [loadBase]);

  const loadDataset = useCallback(async (id: string) => {
    if (!id) return;
    try {
      const [caseData, runData] = await Promise.all([
        projectPagedRequest<Case>(`/evaluations/datasets/${id}/cases`),
        projectPagedRequest<Run>(`/evaluations/datasets/${id}/runs`),
      ]);
      setCases(caseData.items); setRuns(runData.items);
      setRunId((current) => runData.items.some((item) => item.id === current) ? current : runData.items[0]?.id || "");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to load dataset"); }
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Fetch cases and runs when the dataset changes.
  useEffect(() => { void loadDataset(datasetId); }, [datasetId, loadDataset]);

  useEffect(() => {
    if (!datasetId || !runs.some((run) => ["queued", "running"].includes(run.status))) return;
    const interval = window.setInterval(() => { void loadDataset(datasetId); }, 2000);
    return () => window.clearInterval(interval);
  }, [datasetId, runs, loadDataset]);

  useEffect(() => {
    if (!agentId) return;
    let active = true;
    projectPagedRequest<Version>(`/agents/${agentId}/versions`)
      .then((data) => { if (active) { const published = data.items.filter((item) => item.status === "published"); setVersions(published); setVersionId(published[0]?.id ?? ""); } })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Unable to load agent versions"); });
    return () => { active = false; };
  }, [agentId]);

  useEffect(() => {
    if (!runId) return;
    let active = true;
    projectPagedRequest<Result>(`/evaluations/runs/${runId}/results`)
      .then((data) => { if (active) setResults(data.items); })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Unable to load results"); });
    return () => { active = false; };
  }, [runId, runs]);

  async function createDataset(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!canWrite) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await projectRequest<Dataset>("/evaluations/datasets", {
        method: "POST", body: JSON.stringify({ name, description }),
      });
      await loadBase(); setCases([]); setRuns([]); setResults([]);
      setDatasetId(created.id); setName(""); setDescription("");
      setNotice("Dataset created.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create dataset"); }
    finally { setBusy(false); }
  }

  async function addCase(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!canWrite || !datasetId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const expected: unknown = JSON.parse(expectedText);
      if (typeof expected !== "object" || expected === null || Array.isArray(expected)) throw new Error("Expected result must be a JSON object.");
      await projectRequest<Case>(`/evaluations/datasets/${datasetId}/cases`, {
        method: "POST", body: JSON.stringify({ input_text: prompt, grader, expected }),
      });
      await loadDataset(datasetId); setPrompt(""); setNotice("Evaluation case added.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to add case"); }
    finally { setBusy(false); }
  }

  async function startRun() {
    if (!canWrite || !datasetId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const target = deploymentId ? { deployment_id: deploymentId } : { agent_id: agentId, agent_version_id: versionId };
      const run = await projectRequest<Run>(`/evaluations/datasets/${datasetId}/runs`, {
        method: "POST", body: JSON.stringify(target),
      });
      await loadDataset(datasetId); setRunId(run.id);
      setNotice("Evaluation queued. Runs and results update as the background worker completes cases.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to run evaluation"); }
    finally { setBusy(false); }
  }

  return <DashboardShell breadcrumb="Evaluations" showCreateAgent={false}>
    <div className="mx-auto max-w-[1160px] space-y-6 px-8 py-10">
      <div><h1 className="text-[26px] font-semibold tracking-tight">Evaluations</h1><p className="mt-1 text-sm text-neutral-500">Run repeatable checks against an exact published agent version.</p></div>
      {(error || roleError) && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error || roleError}</p>}
      {notice && <p role="status" className="rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">{notice}</p>}
      {!roleLoading && !canWrite && <p className="rounded border p-3 text-sm text-neutral-600">Read-only access. A developer, admin, or owner role is required to create or run evaluations.</p>}
      {canWrite && <form onSubmit={(event) => void createDataset(event)} className="flex flex-wrap items-end gap-3 rounded-lg border p-4">
        <label className="text-xs font-medium">New dataset name<input required value={name} onChange={(event) => setName(event.target.value)} className="mt-1 block h-9 w-56 rounded border px-2 text-sm" /></label>
        <label className="text-xs font-medium">Description<input value={description} onChange={(event) => setDescription(event.target.value)} className="mt-1 block h-9 w-72 rounded border px-2 text-sm" /></label>
        <button type="submit" disabled={busy} className="h-9 rounded bg-neutral-950 px-3 text-xs text-white disabled:opacity-50">Create dataset</button>
      </form>}
      <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
        <section className="rounded-lg border p-4"><h2 className="mb-3 text-sm font-semibold">Datasets</h2>{loading ? <p className="text-sm text-neutral-500">Loading…</p> : datasets.length === 0 ? <p className="text-sm text-neutral-500">No datasets yet.</p> : <div className="space-y-2">{datasets.map((dataset) => <button type="button" key={dataset.id} onClick={() => { setDatasetId(dataset.id); setRunId(""); setResults([]); }} className={`w-full rounded border px-3 py-2 text-left text-xs ${datasetId === dataset.id ? "border-neutral-950" : "border-neutral-200"}`}><strong>{dataset.name}</strong><span className="mt-1 block text-neutral-500">{dataset.description}</span></button>)}</div>}</section>
        <div className="space-y-5">{!selectedDataset ? <p className="rounded-lg border p-5 text-sm text-neutral-500">Choose or create a dataset.</p> : <>
          <section className="rounded-lg border p-5"><h2 className="text-sm font-semibold">Cases · {selectedDataset.name}</h2><div className="mt-3 space-y-2">{cases.length === 0 ? <p className="text-sm text-neutral-500">No cases yet.</p> : cases.map((item) => <div key={item.id} className="rounded border px-3 py-2 text-xs"><span className="font-medium">{item.input_text}</span><span className="ml-2 text-neutral-500">{item.grader}</span><pre className="mt-1 whitespace-pre-wrap text-neutral-500">{JSON.stringify(item.expected)}</pre></div>)}</div>
            {canWrite && <form onSubmit={(event) => void addCase(event)} className="mt-4 grid gap-3 border-t pt-4 md:grid-cols-2"><label className="text-xs font-medium">Input prompt<input required value={prompt} onChange={(event) => setPrompt(event.target.value)} className="mt-1 block h-9 w-full rounded border px-2 text-sm" /></label><label className="text-xs font-medium">Grader<select value={grader} onChange={(event) => { setGrader(event.target.value); setExpectedText(example[event.target.value]); }} className="mt-1 block h-9 w-full rounded border px-2 text-sm">{graders.map((value) => <option key={value} value={value}>{value}</option>)}</select></label><label className="text-xs font-medium md:col-span-2">Expected JSON<textarea required value={expectedText} onChange={(event) => setExpectedText(event.target.value)} rows={3} className="mt-1 block w-full rounded border p-2 font-mono text-xs" /></label><button type="submit" disabled={busy} className="w-fit rounded border px-3 py-2 text-xs disabled:opacity-50">Add case</button></form>}
          </section>
          <section className="rounded-lg border p-5"><h2 className="text-sm font-semibold">Run evaluation</h2><p className="mt-1 text-xs text-neutral-500">Only approved read-only or deterministic tools can execute during evaluation. Scenario JSON supports up to eight message/remember/correct/forget steps in a new isolated session. Each message can check actual model, selected sources, grounding chunks, receipts, budgets and plan status. Forgetting removes memory recall; existing conversation messages remain.</p>
            {canWrite && <div className="mt-3 flex flex-wrap items-end gap-3"><label className="text-xs font-medium">Deployment (optional)<select value={deploymentId} onChange={(event) => setDeploymentId(event.target.value)} className="mt-1 block h-9 w-52 rounded border px-2 text-sm"><option value="">Choose exact agent version</option>{deployments.filter((item) => item.status === "active").map((item) => <option key={item.id} value={item.id}>{item.environment} · {agents.find((agent) => agent.id === item.agent_id)?.name ?? item.agent_id}</option>)}</select></label>
              {!deploymentId && <><label className="text-xs font-medium">Agent<select value={agentId} onChange={(event) => setAgentId(event.target.value)} className="mt-1 block h-9 w-48 rounded border px-2 text-sm">{agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label><label className="text-xs font-medium">Version<select value={versionId} onChange={(event) => setVersionId(event.target.value)} className="mt-1 block h-9 w-40 rounded border px-2 text-sm">{versions.map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}</select></label></>}
              <button type="button" disabled={busy || cases.length === 0 || (!deploymentId && !versionId)} onClick={() => void startRun()} className="h-9 rounded bg-neutral-950 px-3 text-xs text-white disabled:opacity-50">{busy ? "Running…" : "Run cases"}</button></div>}
          </section>
          <section className="rounded-lg border p-5"><h2 className="mb-3 text-sm font-semibold">Runs</h2>{runs.length === 0 ? <p className="text-sm text-neutral-500">No runs yet.</p> : <div className="flex flex-wrap gap-2">{runs.map((run) => <button type="button" key={run.id} onClick={() => setRunId(run.id)} className={`rounded border px-3 py-2 text-left text-xs ${runId === run.id ? "border-neutral-950" : "border-neutral-200"}`}><strong className="capitalize">{run.status}</strong><span className="ml-2">{run.passed} pass · {run.failed} fail · {run.errors} error</span><span className="mt-1 block text-neutral-500">{new Date(run.started_at).toLocaleString()} · Version {run.agent_version_id.slice(0,8)}</span></button>)}</div>}
            {runId && <div className="mt-4 space-y-3 border-t pt-4">{results.map((result) => <div key={result.id} className="rounded border p-3 text-xs"><div className="flex items-center gap-3"><strong className={result.passed ? "text-green-700" : "text-red-700"}>{result.passed ? "PASS" : "FAIL"}</strong><span>{cases.find((item) => item.id === result.case_id)?.input_text ?? result.case_id}</span><span className="ml-auto">Score {result.score.toFixed(2)}</span></div><p className="mt-2 text-neutral-600">Expected: {JSON.stringify(result.expected)}</p><p className="mt-1 text-neutral-600">Actual: {result.actual_text ?? "—"}</p>{result.error_code && <p role="alert" className="mt-1 text-red-700">Error: {result.error_code}</p>}{Array.isArray(result.details.steps) && <ol className="mt-3 space-y-2" aria-label="Scenario step outcomes">{result.details.steps.map((step: Record<string, unknown>, index: number) => <li key={index} className="rounded border p-2"><strong className={step.passed ? "text-green-700" : "text-red-700"}>{step.passed ? "PASS" : "FAIL"}</strong> · Step {index + 1}: {String(step.action)}{typeof step.actual_text === "string" && <p className="mt-1">{step.actual_text}</p>}{typeof step.status === "string" && <p className="mt-1 text-neutral-500">Memory: {step.status} · revision {String(step.revision)}</p>}<details className="mt-1"><summary className="cursor-pointer underline">Step checks and execution evidence</summary><pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap">{JSON.stringify(step, null, 2)}</pre></details></li>)}</ol>}<details className="mt-2"><summary className="cursor-pointer underline">Full grader result</summary><pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap">{JSON.stringify(result.details, null, 2)}</pre></details>{result.session_id && <Link href={`/agents/${runs.find(run => run.id === runId)?.agent_id}/playground?session=${result.session_id}`} className="mt-2 mr-3 inline-block underline">Inspect persisted session</Link>}{result.trace_id && <Link href={`/execution?trace_id=${result.trace_id}`} className="mt-2 inline-block underline">Inspect trace</Link>}</div>)}</div>}
          </section>
        </>}</div>
      </div>
    </div>
  </DashboardShell>;
}
