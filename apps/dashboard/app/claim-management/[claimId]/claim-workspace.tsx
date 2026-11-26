"use client";

import { useEffect, useState } from "react";
import ClaimForm from "../../claims/components/claim-form";
import { claimRequest, type Snapshot } from "../../lib/claims";
import { API_BASE_URL, projectApiPath } from "../../lib/api";
import { canIssueLocalCustomerLink } from "../../lib/claim-links";
import LinkManagement from "./link-management";
import CallHistoryPanel from "./call-history";
import CallRequests from "./call-requests";
import ClaimConversation from "./claim-conversation";
import type { ClaimSection } from "../../lib/claim-workflow";

export default function ClaimWorkspace({ claimId, initialSection }: { claimId: string; initialSection?: ClaimSection }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [canManageLinks, setCanManageLinks] = useState(false);
  const [canIssueLocalLink, setCanIssueLocalLink] = useState(false);
  const [roleError, setRoleError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void Promise.resolve().then(() => claimRequest<Array<{ user_id: string; role: string }>>(`${API_BASE_URL}${projectApiPath("/memberships")}`, { signal: abort.signal }))
      .then((members) => { if (!abort.signal.aborted) {
        const role = members.find((member) => member.user_id === localStorage.getItem("xymphony_user_id"))?.role;
        setCanManageLinks(!!role && ["owner", "admin", "developer"].includes(role));
        setCanIssueLocalLink(canIssueLocalCustomerLink(role));
      } })
      .catch((caught: Error) => { if (!abort.signal.aborted) setRoleError(caught.message); });
    return () => abort.abort();
  }, []);
  return <>
    <div className="mx-auto grid w-full max-w-[100rem] min-w-0 gap-4 p-4 sm:p-6 xl:grid-cols-[minmax(0,1.35fr)_minmax(22rem,1fr)]">
      <ClaimForm claimId={claimId} onSnapshot={setSnapshot} initialSection={initialSection} />
      <ClaimConversation key={claimId} claimId={claimId} snapshot={snapshot} />
    </div>
    <CallRequests claimId={claimId} snapshot={snapshot} />
    {roleError && <p role="alert" className="mx-auto max-w-4xl px-4 text-sm text-red-700">Link-management permissions could not be loaded: {roleError}. Reload to retry.</p>}
    <LinkManagement key={`${claimId}:${canIssueLocalLink}`} claimId={claimId} canManage={!!snapshot && canManageLinks} canIssueLocalLink={!!snapshot && canIssueLocalLink} recipient={snapshot?.claim.contact_phone} />
    <CallHistoryPanel claimId={claimId} />
  </>;
}
