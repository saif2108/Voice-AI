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
