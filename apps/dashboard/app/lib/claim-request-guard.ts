/** Per-component request identity. Invalidate on scope changes and unmount. */
export function createClaimRequestGuard() {
  let generation = 0;
  return {
    invalidate() { generation += 1; },
    start() { const request = ++generation; return () => request === generation; },
  };
}
