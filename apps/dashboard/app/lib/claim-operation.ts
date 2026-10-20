export type PendingClaimOperation = { body: string; key: string };

export interface OperationStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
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
