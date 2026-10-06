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
  const response = await fetch(`${API_BASE_URL}${projectApiPath(path)}`, { ...init, headers });
  if (!response.ok) throw await responseError(response);
  return await response.json() as T;
}
