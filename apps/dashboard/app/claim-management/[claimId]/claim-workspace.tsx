"use client";

import { useEffect, useState } from "react";
import ClaimForm from "../../claims/components/claim-form";
import { claimRequest, type Snapshot } from "../../lib/claims";
import { API_BASE_URL, projectApiPath } from "../../lib/api";
import LinkManagement from "./link-management";
import CallHistoryPanel from "./call-history";
import CallRequests from "./call-requests";
import type { ClaimSection } from "../../lib/claim-workflow";

export default function ClaimWorkspace({ claimId, initialSection }: { claimId: string; initialSection?: ClaimSection }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [canManageLinks, setCanManageLinks] = useState(false);
  const [roleError, setRoleError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void Promise.resolve().then(() => claimRequest<Array<{ user_id: string; role: string }>>(`${API_BASE_URL}${projectApiPath("/memberships")}`, { signal: abort.signal }))
      .then((members) => { if (!abort.signal.aborted) setCanManageLinks(members.some((member) => member.user_id === localStorage.getItem("xymphony_user_id") && ["owner", "admin", "developer"].includes(member.role))); })
      .catch((caught: Error) => { if (!abort.signal.aborted) setRoleError(caught.message); });
    return () => abort.abort();
  }, []);
  return <>
    <ClaimForm claimId={claimId} onSnapshot={setSnapshot} initialSection={initialSection} />
    <CallRequests claimId={claimId} snapshot={snapshot} />
    {roleError && <p role="alert" className="mx-auto max-w-4xl px-4 text-sm text-red-700">Link-management permissions could not be loaded: {roleError}. Reload to retry.</p>}
    <LinkManagement claimId={claimId} canManage={!!snapshot && canManageLinks} recipient={snapshot?.claim.contact_phone} />
    <CallHistoryPanel claimId={claimId} />
  </>;
}
