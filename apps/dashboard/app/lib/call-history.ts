export type Media = { revision: number; consent: string; recording_state: string; transcript_state: string; transcript_source: string; transcript_revision?: number; audio_revision?: number; audio_state?: string; audio_provider?: string; provider?: string; error_code?: string; expires_at?: string };
export type CallLeg = { attempt_id: string; request_id: string; claim_id: string; claim_session_id: string; runtime_session_id: string; number: number; state: string; outcome: string; connected_at: string | null; ended_at: string | null; duration_seconds: number | null; media: Media; claim_reference?: string };
export type History = { can_supervise: boolean; items: { request_id: string; state: string; created_at: string; scheduled_at: string; timezone: string; attempts: CallLeg[] }[] };
export type Transcript = { source: string; status: string; revision: number; provider?: string; segments: { id: string; speaker: string; text: string; start_ms: number | null; end_ms: number | null; confidence: number | null; language: string | null }[] };
export type Analysis = { id: string; stale: boolean; method: string; source_revision: number; created_at: string; result: { status: string; limitations: string; coverage: { user_segments: number; user_words: number; transcript_state: string }; indicators: { kind: string; evidence_segment_ids: string[] }[] }; reviews: { action: string; reason: string; created_at: string }[] };
/** Remount private content when its scope, authorization or source revision changes. */
export function callContentKey(leg: CallLeg, canSupervise: boolean): string {
  return `${leg.claim_id}:${leg.attempt_id}:${leg.media.revision}:${leg.media.transcript_revision ?? 0}:${leg.media.audio_revision ?? 0}:${leg.media.consent}:${leg.media.recording_state}:${leg.media.transcript_state}:${canSupervise}`;
}
export function formatDuration(seconds: number | null): string { return seconds === null ? "Unavailable — connection/end evidence missing" : `${seconds.toFixed(1)} seconds`; }
export function recordingPlayable(media: Media): boolean { return media.recording_state === "available" && media.consent === "granted" && (!media.expires_at || Date.parse(media.expires_at) > Date.now()); }
export function mediaActionReason(action: string): string {
  return ({ requested: "recording_notice_v1", granted: "recording_notice_v1", denied: "customer_request", withdrawn: "customer_request", delete: "customer_request", retry: "retry_processing", analyze: "supervisor_review", acknowledge: "supervisor_review", dismiss: "false_positive" } as Record<string, string>)[action];
}
export function mediaOperationStorageKey(attemptId: string, action: string, analysisId?: string): string {
  return `call-media:${attemptId}:${action}:${analysisId ?? ""}`;
}
