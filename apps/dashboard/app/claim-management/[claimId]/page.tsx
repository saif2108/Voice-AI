import ClaimForm from "../../claims/components/claim-form";
import LinkManagement from "./link-management";
import Link from "next/link";
import CallHistoryPanel from "./call-history";

export default async function ClaimManagement({ params }: { params: Promise<{ claimId: string }> }) {
  const { claimId } = await params;
  return <><Link className="m-6 inline-block underline" href="/claim-management">Back to claims</Link><ClaimForm claimId={claimId} /><LinkManagement claimId={claimId} /><CallHistoryPanel claimId={claimId} /></>;
}
