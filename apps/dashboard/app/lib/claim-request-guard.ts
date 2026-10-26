/** Per-component request identity. Invalidate on scope changes and unmount. */
export function createClaimRequestGuard() {
  let generation = 0;
  return {
    invalidate() { generation += 1; },
    start() { const request = ++generation; return () => request === generation; },
  };
}

/** Discard obsolete failures as well as values; current failures remain visible. */
export async function currentClaimRequest<T>(response: Promise<T>, isCurrent: () => boolean): Promise<T | undefined> {
  try { const value = await response; return isCurrent() ? value : undefined; }
  catch (caught) { if (isCurrent()) throw caught; return undefined; }
}
