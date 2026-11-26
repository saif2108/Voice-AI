import { claimBase, claimRequest, ClaimError, type Snapshot } from "./claims";
import type { OperationStorage } from "./claim-operation";

export type LinkChannel = "sms" | "whatsapp";
export type AccessGrant = { grant_id: string; generation: number; expires_at: string; revoked: boolean; exchanged: boolean };
export type LinkNotification = { notification_id: string; grant_id: string; channel: string; state: string; error_code: string | null; created_at: string };
type LinkResult = AccessGrant & { notification?: LinkNotification | null };
type LinkCommand = { kind: "create" | "resend" | "revoke"; grantId?: string; channel: LinkChannel | ""; reason: string; consent: string };
export type PendingCustomerLink = { kind: LinkCommand["kind"]; grantId?: string; channel: LinkChannel | ""; revision: number | null; key: string; fingerprint: string };

function linkScope(claimId: string): { base: string; key: string } {
  const actor = localStorage.getItem("xymphony_user_id");
  if (!actor) throw new Error("Sign in again before requesting customer access.");
  const base = claimBase(claimId);
  return { base, key: `xymphony-claim-link:v1:${encodeURIComponent(actor)}:${base}` };
}

/** Tab-scoped recovery contains no token, URL credential, reason or consent text. */
export function customerLinkStorage(): OperationStorage {
  try { const storage = window.sessionStorage; if (!storage) throw new Error("Unavailable"); return storage; }
  catch { throw new Error("Tab recovery storage is unavailable. Enable it before requesting customer access."); }
}

export function pendingCustomerLink(claimId: string, storage: OperationStorage): PendingCustomerLink | null {
  const saved = storage.getItem(linkScope(claimId).key);
  if (saved === null) return null;
  try {
    const value = JSON.parse(saved) as Partial<PendingCustomerLink> | null;
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    if (value && ["create", "resend", "revoke"].includes(value.kind ?? "") && (["sms", "whatsapp"].includes(value.channel ?? "") || value.kind === "revoke" && value.channel === "") &&
        typeof value.key === "string" && uuid.test(value.key) &&
        typeof value.fingerprint === "string" && /^[a-f0-9]{64}$/.test(value.fingerprint) &&
        (value.kind === "create" ? value.grantId === undefined : typeof value.grantId === "string" && uuid.test(value.grantId)) &&
        (value.kind === "revoke" ? value.revision === null : Number.isSafeInteger(value.revision) && Number(value.revision) >= 1)) return value as PendingCustomerLink;
  } catch { /* Never discard an unreadable receipt and silently generate a new key. */ }
  throw new Error("The pending access request cannot be recovered. Ask your operator to check its outcome before requesting another link.");
}

/** Existing outbox command: the API intentionally never returns the secret URL. */
export async function requestCustomerLink(claimId: string, command: LinkCommand, receipts: OperationStorage, signal?: AbortSignal): Promise<LinkResult> {
  signal?.throwIfAborted();
  if (command.kind !== "revoke" && !["sms", "whatsapp"].includes(command.channel)) throw new Error("Choose a delivery channel authorized for this recipient. The service does not select a channel automatically.");
  if (command.kind !== "create" && !command.grantId) throw new Error("Select an access grant first.");
  const scope = linkScope(claimId);
  const base = scope.base;
  const suffix = command.kind === "create" ? "/access-links" : `/access-links/${command.grantId}/${command.kind}`;
  const previous = pendingCustomerLink(claimId, receipts);
  if (previous && (previous.kind !== command.kind || previous.grantId !== command.grantId || previous.channel !== command.channel)) throw new Error("Resolve the original pending access request before starting another operation.");
  if (!command.reason.trim() || command.reason.length > 200) throw new Error("Enter a reason of 1 to 200 characters for the access request.");
  if (command.kind !== "revoke" && !/^[A-Za-z0-9_.:-]{1,128}$/.test(command.consent)) throw new Error("Enter a valid consent reference.");
  const revision = previous?.revision ?? (command.kind === "revoke" ? null : (await claimRequest<Snapshot>(base + "/live-snapshot", { signal })).claim.revision);
  const body = JSON.stringify(command.kind === "revoke" ? { reason: command.reason } : { channel: command.channel, expected_claim_revision: revision, reason: command.reason, consent_reference: command.consent });
  const fingerprint = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body)))).map((n) => n.toString(16).padStart(2, "0")).join("");
  signal?.throwIfAborted();
  if (linkScope(claimId).key !== scope.key) throw new Error("Your workspace or account changed. Reload before requesting access.");
  // Recheck after asynchronous work so another mounted control cannot replace a receipt.
  const saved = pendingCustomerLink(claimId, receipts);
  if (saved && (saved.kind !== command.kind || saved.grantId !== command.grantId || saved.channel !== command.channel || saved.fingerprint !== fingerprint)) throw new Error("A previous access request has an uncertain result. Re-enter its original reason and consent reference to retry it safely; otherwise ask your operator to investigate.");
  const pending: PendingCustomerLink = saved ?? { kind: command.kind, ...(command.kind === "create" ? {} : { grantId: command.grantId }), channel: command.channel, revision, key: crypto.randomUUID(), fingerprint };
  // Persist before dispatch. Storage failure must never fall back to a new memory-only request.
  try { receipts.setItem(scope.key, JSON.stringify(pending)); }
  catch { throw new Error("Tab recovery could not be saved. No access request was sent. Enable tab storage before retrying."); }
  try {
    const result = await claimRequest<LinkResult>(base + suffix, { method: "POST", headers: { "Idempotency-Key": pending.key }, body, signal });
    receipts.removeItem(scope.key);
    return result;
  } catch (caught) {
    // These checks occur after replay lookup in NotificationService.create.
    // Authentication/validation/idempotency errors cannot establish an earlier outcome.
    if (caught instanceof ClaimError && ["claim_revision_conflict", "claim_grant_superseded", "messaging_cooldown", "messaging_budget_exceeded"].includes(caught.code)) receipts.removeItem(scope.key);
    throw caught;
  }
}

export function notificationPresentation(state: string): { label: string; detail: string } {
  switch (state) {
    case "queued": return { label: "Queued", detail: "Waiting for the background sender; no delivery has been confirmed." };
    case "accepted": return { label: "Accepted by provider", detail: "The provider accepted the message. Customer delivery is not yet confirmed." };
    case "sent": return { label: "Sent", detail: "The provider reports it was sent. Delivery is not yet confirmed." };
    case "delivered": return { label: "Delivered", detail: "The provider reports delivery. This does not mean the claim was opened or submitted." };
    case "read": return { label: "Read", detail: "The provider reports the message was read. This does not mean the claim was submitted." };
    case "failed": return { label: "Failed", detail: "Delivery failed. Review the error before requesting a replacement link." };
    case "cancelled": return { label: "Cancelled", detail: "This delivery request was cancelled. Previously sent messages cannot be recalled." };
    case "uncertain": return { label: "Delivery uncertain", detail: "The message may have been sent. Check provider evidence before rotating and resending." };
    default: return { label: "Status unavailable", detail: "Refresh history to retrieve the recorded delivery state." };
  }
}

/** Token stays in memory; the caller immediately removes the fragment from history. */
export function customerLinkToken(fragment: string): string | null {
  const tokens = new URLSearchParams(fragment.replace(/^#/, "")).getAll("token");
  return tokens.length === 1 && /^[A-Za-z0-9_-]{40,128}$/.test(tokens[0]) ? tokens[0] : null;
}

/** Local-only link operations never persist their idempotency key or URL. */
export function canIssueLocalCustomerLink(role: string | undefined): boolean {
  return role === "owner" || role === "admin";
}

export async function localCustomerLinkCapability(claimId: string, signal?: AbortSignal): Promise<boolean> {
  const result = await claimRequest<{ enabled: boolean }>(`${claimBase(claimId)}/local-access-link-capability`, { signal });
  return result.enabled === true;
}

export async function requestLocalCustomerLink(claimId: string, signal?: AbortSignal): Promise<string> {
  const key = crypto.randomUUID();
  const result = await claimRequest<{ url: string }>(`${claimBase(claimId)}/local-access-link`, {
    method: "POST", headers: { "Idempotency-Key": key }, signal,
  });
  if (typeof result.url !== "string") throw new Error("The local test link could not be verified.");
  let parsed: URL;
  try { parsed = new URL(result.url); } catch { throw new Error("The local test link could not be verified."); }
  if (!(["localhost", "127.0.0.1"].includes(parsed.hostname) && parsed.pathname === "/claims/access" && !parsed.search && !parsed.username && !parsed.password && !!customerLinkToken(parsed.hash))) {
    throw new Error("The local test link could not be verified.");
  }
  return result.url;
}

export async function copyLocalCustomerLink(url: string, clipboard: Pick<Clipboard, "writeText">): Promise<void> {
  if (!url) throw new Error("There is no local test link to copy.");
  await clipboard.writeText(url);
}

export function localCustomerLinkFailure(caught: unknown): string {
  if (caught instanceof ClaimError && caught.code === "local_customer_active_grant_exists") return "Revoke the existing customer access grant before creating a local test link.";
  if (caught instanceof ClaimError && caught.code === "local_customer_issuance_uncertain") return "This request may already have created a grant. Refresh access history and revoke it before requesting another link.";
  if (caught instanceof ClaimError && caught.status === 403) return "Local link issuance is limited to authorized project owners and admins using the approved local browser origin.";
  if (caught instanceof ClaimError && caught.code === "local_customer_access_unavailable") return "Local customer link issuance is disabled on this server.";
  return "The local test link could not be created. Refresh access history and inspect existing grants before trying again.";
}

export async function exchangeCustomerLink(token: string, signal?: AbortSignal): Promise<void> {
  if (!/^[A-Za-z0-9_-]{40,128}$/.test(token)) throw new ClaimError(422, "customer_link_invalid", "This access link is invalid.");
  const result = await claimRequest<{ authenticated: boolean }>("/v1/customer/access/exchange", { method: "POST", body: JSON.stringify({ token }), signal }, true);
  if (result.authenticated !== true) throw new ClaimError(502, "customer_exchange_unverified", "Access could not be verified. Try again or request a new link.");
}

export function customerLinkFailure(caught: unknown): { retryable: boolean; message: string } {
  if (caught instanceof ClaimError) {
    if ([401, 404, 422].includes(caught.status)) return { retryable: false, message: "This link is invalid, expired, revoked or already used. If you opened it here before, resume your saved claim. Otherwise ask your claims operator for a new link." };
    if (caught.status === 429) return { retryable: true, message: "Too many access attempts. Wait before trying again." };
    if (caught.status === 403) return { retryable: true, message: "Access from this address was denied. Ask your operator to check the customer site address, then try again." };
  }
  return { retryable: true, message: "Secure access is temporarily unavailable. You can try this link again. If an interrupted attempt already used it, resume your saved claim or request a new link." };
}
