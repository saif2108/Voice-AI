import Link from "next/link";
import DashboardShell from "../../components/dashboard-shell";
import ClaimWorkspace from "./claim-workspace";
import { claimSection } from "../../lib/claim-workflow";

export default async function ClaimManagement({ params, searchParams }: { params: Promise<{ claimId: string }>; searchParams: Promise<{ view?: string | string[] }> }) {
  const { claimId } = await params;
  const { view } = await searchParams;
  return <DashboardShell breadcrumb="Claim details" showCreateAgent={false}><Link className="m-4 inline-flex min-h-10 items-center text-sm underline sm:mx-6" href="/claim-management">Back to project claims</Link><ClaimWorkspace key={claimId} claimId={claimId} initialSection={claimSection(view)} /></DashboardShell>;
}
