export type Value = string | number | boolean | null;
export type Field = { value: Value; status: string; revision: number };
export type Draft = { draftValue: Value; editBaseFieldRevision: number; editBaseFormRevision: number; latestServerValue: Value; latestServerFieldRevision: number; latestServerFormRevision: number; dirty: boolean; conflict: boolean; requestKey: string };


export function newDraft(field: Field, formRevision: number): Draft {
  return { draftValue: field.value, editBaseFieldRevision: field.revision, editBaseFormRevision: formRevision, latestServerValue: field.value, latestServerFieldRevision: field.revision, latestServerFormRevision: formRevision, dirty: false, conflict: false, requestKey: crypto.randomUUID() };
}

export function reconcileDraft(draft: Draft, field: Field, formRevision: number): Draft {
  if (field.revision < draft.latestServerFieldRevision || formRevision < draft.latestServerFormRevision) return draft;
  if (!draft.dirty) return newDraft(field, formRevision);
  return { ...draft, latestServerValue: field.value, latestServerFieldRevision: field.revision, latestServerFormRevision: formRevision, conflict: draft.conflict || formRevision !== draft.editBaseFormRevision || field.revision !== draft.editBaseFieldRevision };
}

/** A domain-only 409 may update suggestions, never live metadata or edit bases. */
export function reconcileConflictDrafts(
  live: { claim: { claim_id: string; revision: number }; form: { form_revision: number } },
  conflict: { claim: { claim_id: string; revision: number }; form: { form_revision: number; fields: Record<string, Field> } },
  drafts: Record<string, Draft>,
): Record<string, Draft> {
  if (conflict.claim.claim_id !== live.claim.claim_id || conflict.claim.revision < live.claim.revision || conflict.form.form_revision < live.form.form_revision) return drafts;
  return Object.fromEntries(Object.entries(drafts).map(([id, draft]) => [id, draft.dirty && conflict.form.fields[id] ? reconcileDraft(draft, conflict.form.fields[id], conflict.form.form_revision) : draft]));
}

/** Restore only bounded, known draft fields; server revisions still govern saving. */
export function restoreDraft(value: unknown, field: Field, formRevision: number): Draft {
  if (!value || typeof value !== "object") return newDraft(field, formRevision);
  const d = value as Partial<Draft>;
  if (d.dirty !== true || typeof d.requestKey !== "string" || d.requestKey.length > 100 || !d.requestKey ||
      ![d.editBaseFieldRevision, d.editBaseFormRevision, d.latestServerFieldRevision, d.latestServerFormRevision].every((n) => Number.isSafeInteger(n) && Number(n) >= 1) ||
      !(d.draftValue === null || typeof d.draftValue === "boolean" || (typeof d.draftValue === "number" && Number.isSafeInteger(d.draftValue)) || (typeof d.draftValue === "string" && d.draftValue.length <= 4000))) return newDraft(field, formRevision);
  return reconcileDraft(d as Draft, field, formRevision);
}

/** A gap is repaired with a snapshot, never by guessing field state. */
export function eventDecision(cursor: number, next: number): "ignore" | "reload" | "gap" {
  if (!Number.isSafeInteger(next) || next <= cursor) return "ignore";
  return next === cursor + 1 ? "reload" : "gap";
}

/** Public SSE payload is invalidation metadata only; values come from a snapshot. */
export function claimEventSequence(value: unknown, expectedClaimId?: string): number | null {
  if (!value || typeof value !== "object") return null;
  const event = value as Record<string, unknown>;
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  if (event.type !== "ClaimChanged" || event.event_contract_version !== 1 || typeof event.claim_id !== "string" || !uuid.test(event.claim_id) || expectedClaimId && event.claim_id !== expectedClaimId) return null;
  if (![event.sequence, event.claim_revision, event.form_revision, event.schema_version].every((revision) => typeof revision === "number" && Number.isSafeInteger(revision) && revision >= 1)) return null;
  return event.sequence as number;
}
