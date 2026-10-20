export type HandoffEvidence = { state: string; human_joined_at: string | null; ai_yielded_at: string | null };

export function handoffStageLabel(item: HandoffEvidence): string {
  if (item.state === "active" && item.human_joined_at && item.ai_yielded_at) return "Human control confirmed";
  if (item.state === "active") return "Connection evidence incomplete — refresh status";
  if (item.state === "pending") return "Waiting for a supervisor";
  if (item.state === "accepted") return "Supervisor accepted; join has not started";
  if (item.state === "waiting" || item.state === "inviting") return "Waiting for confirmed human connection";
  if (item.state === "uncertain") return "Outcome unknown — reconciliation required";
  if (item.state === "released") return "Operator released; AI remains stopped";
  return item.state;
}

export function handoffOperationKey(project: string, attempt: string, action: string): string {
  return `handoff:${project}:${attempt}:${action}`;
}
