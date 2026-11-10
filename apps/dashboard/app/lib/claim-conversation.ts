// Staff orchestration only. Media and provider admission belong to VoiceSession.
export type StaffRuntime = { id: string; created_by: string | null; identity_authority: string; status: string; channel: string; agent_id: string; agent_version_id: string; subject_id?: string | null };
export type ClaimAttempt = { claim_session_id: string; claim_id: string; runtime_session_id: string | null; status: string; revision: number; attempt_number: number };
export type ClaimBinding = { runtime: StaffRuntime; attempt: ClaimAttempt };
export type ClaimVersion = { id: string; status: string; version_n: number; tools?: { tool_name: string; enabled?: boolean }[] };
export type ConversationMessage = { id: string; role: string; status: string; parts: { type: string; payload: { text?: string } }[] };
type Storage = { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void };
type Request = <T>(url: string, init?: RequestInit) => Promise<T>;
type Mutation = { key: string; body: string; path: string };
type Journal = { createBody?: string; runtimeId?: string; mutation?: Mutation; ending?: boolean };
type Receipt = { claim_session: ClaimAttempt | null };

export const activeAttempt = (attempt: ClaimAttempt) => ["pending", "in_progress"].includes(attempt.status);
export const terminalRuntime = (runtime: StaffRuntime) => ["completed", "failed", "terminated"].includes(runtime.status);
export const claimCapable = (version: ClaimVersion) => version.status === "published" && version.tools?.some((tool) => tool.tool_name === "propose_claim_fields" && tool.enabled !== false) === true;
// Dashboard callers also have a server-created CallerSubject; it is not a customer grant.
export const staffOwned = (runtime: StaffRuntime, userId: string) => !!userId && runtime.created_by === userId && runtime.identity_authority === "authenticated_dashboard" && runtime.channel === "playground";
const statusOf = (error: unknown) => typeof error === "object" && error !== null && "status" in error ? Number(error.status) : 0;

/** Authenticated pagination for the actual project list contracts. */
export async function conversationItems<T>(request: Request, path: string): Promise<T[]> {
  const items: T[] = [];
  let offset = 0;
  let cursor: string | null = null;
  const cursors = new Set<string>();
  for (let page = 0; page < 100; page++) {
    const result: { items: T[]; next_offset?: number | null; next_cursor?: string | null } = await request(`${path}?limit=100&offset=${offset}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
    items.push(...result.items);
    if (result.next_cursor != null) {
      if (cursors.has(result.next_cursor)) throw new Error("Invalid conversation pagination.");
      cursor = result.next_cursor; cursors.add(result.next_cursor); continue;
    }
    if (result.next_offset == null) return items;
    if (result.next_offset <= offset) throw new Error("Invalid conversation pagination.");
    offset = result.next_offset;
  }
  throw new Error("Conversation list is too large to load safely.");
}

/** Persist only identifiers/operation receipts, never transcripts or claim fields. */
export function createClaimConversation({ request, projectBase, claimBase, claimId, userId, storage, storageKey }: {
  request: Request; projectBase: string; claimBase: string; claimId: string; userId: string; storage: Storage; storageKey: string;
}) {
  let journal: Journal = JSON.parse(storage.getItem(storageKey) ?? "{}");
  let running = false;
  const save = () => storage.setItem(storageKey, JSON.stringify(journal));
  const runtimePath = (id: string) => `${projectBase}/sessions/${id}`;
  const runtime = (id: string) => request<StaffRuntime>(runtimePath(id));
  const assertOwner = (value: StaffRuntime) => { if (!staffOwned(value, userId)) throw new Error("This conversation is not owned by the signed-in staff user."); };
  const canResume = async (value: StaffRuntime) => {
    const version = await request<ClaimVersion>(`${projectBase}/agents/${value.agent_id}/versions/${value.agent_version_id}`);
    if (!claimCapable(version)) throw new Error("This conversation's version is no longer a published claims agent. End it before starting another.");
  };
  async function createRuntime() {
    try { return await request<StaffRuntime>(`${projectBase}/sessions`, { method: "POST", body: journal.createBody }); }
    catch (error) {
      if (statusOf(error) >= 400 && statusOf(error) < 500) { delete journal.createBody; save(); }
      throw error;
    }
  }
  async function exclusive<T>(action: () => Promise<T>): Promise<T> {
    if (running) throw new Error("A conversation operation is already pending.");
    running = true;
    try { return await action(); } finally { running = false; }
  }
  async function attempts() {
    const all: ClaimAttempt[] = [];
    for (let offset = 0; offset < 10000; offset += 100) {
      const page = await request<ClaimAttempt[]>(`${claimBase}/sessions?limit=100&offset=${offset}`);
      if (page.some((item) => item.claim_id !== claimId)) throw new Error("Unexpected claim binding.");
      all.push(...page);
      if (page.length < 100) return all;
    }
    throw new Error("Too many claim attempts to restore safely.");
  }
  async function restore(): Promise<ClaimBinding | null> {
    const all = await attempts();
    // Prefer an active own attempt, then own history for the durable transcript.
    const ordered = [...all.filter(activeAttempt).reverse(), ...all.filter((item) => !activeAttempt(item)).reverse()];
    for (const attempt of ordered) {
      if (!attempt.runtime_session_id) continue;
      const value = await runtime(attempt.runtime_session_id);
      if (staffOwned(value, userId)) {
        // A clean journal may reference older history after another tab settled it.
        // Follow the restored active binding; never override an uncertain operation.
        if (activeAttempt(attempt) && !journal.createBody && !journal.mutation && !journal.ending) {
          journal.runtimeId = value.id; save();
        }
        return { runtime: value, attempt };
      }
    }
    return null;
  }
  async function mutate(path: string, body: object): Promise<Receipt> {
    if (journal.mutation && journal.mutation.path !== path) throw new Error("Retry the pending conversation operation first.");
    if (!journal.mutation) { journal.mutation = { path, body: JSON.stringify(body), key: crypto.randomUUID() }; save(); }
    const operation = journal.mutation;
    try {
      const result = await request<Receipt>(operation.path, { method: "POST", headers: { "Idempotency-Key": operation.key }, body: operation.body });
      delete journal.mutation; save();
      return result;
    } catch (error) {
      // Only a definite rejection releases the exact key/body. Network/5xx retain it.
      if (statusOf(error) >= 400 && statusOf(error) < 500) { delete journal.mutation; save(); }
      throw error;
    }
  }
  async function transition(binding: ClaimBinding, target: string) {
    const path = `${claimBase}/sessions/${binding.attempt.claim_session_id}/transitions`;
    for (let retry = 0; retry < 3; retry++) {
      const [snapshot, attempt] = await Promise.all([
        request<{ claim: { revision: number } }>(`${claimBase}/live-snapshot`),
        request<ClaimAttempt>(`${claimBase}/sessions/${binding.attempt.claim_session_id}`),
      ]);
      // Replay a potentially committed transition before inspecting terminal state.
      if (!journal.mutation && (!activeAttempt(attempt) || attempt.status === target)) return attempt;
      try {
        const result = await mutate(path, { expected_claim_revision: snapshot.claim.revision, expected_attempt_revision: attempt.revision, target });
        if (!result.claim_session) throw new Error("Missing claim attempt receipt.");
        return result.claim_session;
      } catch (error) { if (statusOf(error) !== 409 || retry === 2) throw error; }
    }
    throw new Error("Claim changed while settling the conversation. Retry End.");
  }
  return {
    restore,
    canResume,
    hasPending: () => !!(journal.createBody || journal.mutation || journal.ending),
    isEnding: () => !!journal.ending,
    prepare: (agentId: string, version: ClaimVersion) => exclusive(async (): Promise<ClaimBinding> => {
      if (journal.ending) throw new Error("Finish ending the previous conversation first.");
      const all = await attempts();
      if (journal.runtimeId && !journal.mutation && all.some((item) => item.runtime_session_id === journal.runtimeId && !activeAttempt(item))) {
        journal = {}; save();
      }
      const ownedActive: ClaimBinding[] = [];
      for (const attempt of all.filter(activeAttempt)) {
        if (!attempt.runtime_session_id) throw new Error("An unlinked claim attempt is still active. Resolve it before starting a conversation.");
        const value = await runtime(attempt.runtime_session_id);
        if (!staffOwned(value, userId)) throw new Error("Another staff or customer conversation is still active for this claim.");
        ownedActive.push({ runtime: value, attempt });
      }
      if (ownedActive.length > 1) throw new Error("Multiple staff attempts are active. End the restored conversation and resolve remaining attempts before starting voice.");
      if (ownedActive.length) {
        const { runtime: value, attempt } = ownedActive[0];
        if (journal.runtimeId && journal.runtimeId !== value.id) throw new Error("End the pending preparation before resuming another staff conversation.");
        if (terminalRuntime(value)) throw new Error("End the previous claim attempt before starting another conversation.");
        await canResume(value);
        // A lost bind receipt must be replayed with its original key/body.
        if (journal.mutation) await mutate(journal.mutation.path, {});
        journal = { runtimeId: value.id }; save();
        return { runtime: value, attempt };
      }
      if (!journal.createBody && !journal.runtimeId) {
        if (!claimCapable(version)) throw new Error("Choose a published version with propose_claim_fields enabled.");
        journal.createBody = JSON.stringify({ agent_id: agentId, agent_version_id: version.id, client_request_id: crypto.randomUUID() }); save();
      }
      if (!journal.runtimeId) {
        const value = await createRuntime();
        assertOwner(value); journal.runtimeId = value.id; save();
      }
      const value = await runtime(journal.runtimeId);
      assertOwner(value);
      if (terminalRuntime(value)) throw new Error("The prepared runtime has ended. Finish End before preparing another.");
      await canResume(value);
      const snapshot = await request<{ claim: { revision: number } }>(`${claimBase}/live-snapshot`);
      const result = await mutate(`${claimBase}/sessions`, { expected_claim_revision: snapshot.claim.revision, runtime_session_id: value.id });
      if (!result.claim_session || result.claim_session.runtime_session_id !== value.id || result.claim_session.claim_id !== claimId || !activeAttempt(result.claim_session)) throw new Error("The runtime was not bound to the selected claim.");
      journal = { runtimeId: value.id }; save();
      return { runtime: value, attempt: result.claim_session };
    }),
    markActive: (binding: ClaimBinding) => exclusive(async () => {
      if (journal.ending) return binding;
      const path = `${claimBase}/transitions`;
      // Reconcile a lost business-transition receipt before starting the attempt.
      if (journal.mutation?.path === path) await mutate(path, {});
      const saved = await request<{ claim: { revision: number; status: string } }>(`${claimBase}/live-snapshot`);
      if (["registered", "scheduled"].includes(saved.claim.status)) {
        await mutate(path, { expected_claim_revision: saved.claim.revision, target: "in_progress" });
      }
      return { ...binding, attempt: await transition(binding, "in_progress") };
    }),
    pause: (binding: ClaimBinding) => exclusive(async () => {
      const value = await runtime(binding.runtime.id); assertOwner(value);
      if (!terminalRuntime(value)) await request<StaffRuntime>(`${runtimePath(value.id)}/stop`, { method: "POST" });
    }),
    end: (binding: ClaimBinding | null) => exclusive(async () => {
      journal.ending = true; save();
      // Resolve an uncertain create/bind before closing, even after a refresh.
      if (!journal.runtimeId && journal.createBody) {
        const value = await createRuntime();
        assertOwner(value); journal.runtimeId = value.id; save();
      }
      if (journal.mutation) await mutate(journal.mutation.path, {});
      const id = journal.runtimeId ?? binding?.runtime.id;
      if (!id) { journal = {}; save(); return; }
      let value = await runtime(id); assertOwner(value);
      if (!terminalRuntime(value)) value = await request<StaffRuntime>(`${runtimePath(id)}/complete`, { method: "POST" });
      const linked = (await attempts()).find((item) => item.runtime_session_id === id);
      if (linked && activeAttempt(linked)) {
        const target = linked.status === "pending" ? "cancelled" : value.status === "failed" ? "failed" : value.status === "terminated" ? "disconnected" : "completed";
        await transition({ runtime: value, attempt: linked }, target);
      }
      journal = {}; save();
    }),
    messages: (id: string) => conversationItems<ConversationMessage>(request, `${runtimePath(id)}/messages`),
  };
}
