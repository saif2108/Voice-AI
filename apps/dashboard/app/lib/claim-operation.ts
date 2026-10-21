export type PendingClaimOperation = { body: string; key: string };

export interface OperationStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface ClaimOperationGate {
  tryAcquire(allowed?: boolean): boolean;
  isPending(): boolean;
  release(): void;
}

/** Synchronous per-workspace exclusion shared by claim and review panels. */
export function createClaimOperationGate(): ClaimOperationGate {
  let pending = false;
  return {
    tryAcquire(allowed = true) { if (!allowed || pending) return false; pending = true; return true; },
    isPending() { return pending; },
    release() { pending = false; },
  };
}

/** Component-lifetime receipts keep customer input out of browser storage. */
export function memoryOperationStorage(): OperationStorage {
  const values = new Map<string, string>();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); } };
}

/** Reuse the exact operation after an ambiguous failure; never refresh its body. */
export function resolvePendingOperation(
  storage: OperationStorage,
  storageKey: string,
  newBody: string,
): PendingClaimOperation | null {
  const saved = storage.getItem(storageKey);
  if (saved !== null) {
    try {
      const parsed: unknown = JSON.parse(saved);
      if (
        typeof parsed === "object" && parsed !== null &&
        "body" in parsed && typeof parsed.body === "string" &&
        "key" in parsed && typeof parsed.key === "string" &&
        parsed.key.length > 0
      ) return { body: parsed.body, key: parsed.key };
    } catch {
      // A malformed local receipt is safe to discard; no request can be replayed.
    }
    storage.removeItem(storageKey);
  }
  if (!newBody) return null;
  const operation = { body: newBody, key: crypto.randomUUID() };
  storage.setItem(storageKey, JSON.stringify(operation));
  return operation;
}

export function clearPendingOperation(storage: OperationStorage, storageKey: string): void {
  storage.removeItem(storageKey);
}
