export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export function getProjectId(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem("xymphony_project_id") ?? "";
}

export function projectApiPath(path: string): string {
  const projectId = getProjectId();
  if (!projectId) throw new Error("No project is selected. Sign in again to continue.");
  return `/v1/projects/${projectId}${path}`;
}

export async function responseError(response: Response): Promise<Error> {
  const body: unknown = await response.json().catch(() => null);
  if (typeof body === "object" && body !== null && "message" in body) {
    const message = body.message;
    if (typeof message === "string") return new Error(message);
  }
  return new Error(`Request failed (${response.status}).`);
}

export async function projectRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const signal = init?.signal
    ? AbortSignal.any([init.signal, AbortSignal.timeout(15_000)]) : AbortSignal.timeout(15_000);
  const response = await fetch(`${API_BASE_URL}${projectApiPath(path)}`, { ...init, headers, signal });
  if (!response.ok) throw await responseError(response);
  return await response.json() as T;
}


/** Read successive bounded API pages for configuration selectors. */
export async function pagedItems<T>(url: string, signal?: AbortSignal): Promise<T[]> {
  const items: T[] = [];
  let offset: number | null = 0;
  let cursor: string | null = null;
  for (let page = 0; page < 100 && offset !== null; page += 1) {
    const endpoint = new URL(url);
    endpoint.searchParams.set("limit", "100");
    endpoint.searchParams.set("offset", String(offset));
    if (cursor !== null) endpoint.searchParams.set("cursor", cursor);
    const response = await fetch(endpoint.toString(), { signal: signal
      ? AbortSignal.any([signal, AbortSignal.timeout(10_000)]) : AbortSignal.timeout(10_000) });
    if (!response.ok) throw await responseError(response);
    const data = await response.json() as { items: T[]; next_offset?: number | null; next_cursor?: string | null };
    if (!Array.isArray(data.items)) throw new Error("Invalid list response.");
    items.push(...data.items);
    const next = data.next_offset ?? null;
    const nextCursor = data.next_cursor ?? null;
    if (nextCursor !== null && nextCursor === cursor) throw new Error("Invalid pagination response.");
    if (next !== null && next <= offset) throw new Error("Invalid pagination response.");
    offset = nextCursor !== null ? offset : next;
    cursor = nextCursor;
  }
  if (offset !== null) throw new Error("This list exceeds the selector limit. Narrow your selection.");
  return items;
}

export async function projectPagedRequest<T>(path: string): Promise<{ items: T[] }> {
  return { items: await pagedItems<T>(`${API_BASE_URL}${projectApiPath(path)}`) };
}
