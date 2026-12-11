import Link from "next/link";
import DashboardShell from "../../components/dashboard-shell";
import { demoClaims } from "../demo-data";
import ClaimSession from "./claim-session";

export default async function ClaimSessionPage({
  params,
  searchParams,
}: {
  params: Promise<{ sessionId: string }>;
  searchParams?: Promise<{ view?: string }>;
}) {
  const { sessionId } = await params;
  const { view } = await searchParams ?? {};
  const claim = demoClaims.find((item) => item.id === sessionId);

  if (!claim) {
    return (
      <DashboardShell breadcrumb="Insurance Claims" showCreateAgent={false}>
        <div className="mx-auto max-w-[900px] px-4 py-10 sm:px-6 lg:px-8">
          <h1 className="text-2xl font-semibold">Demo claim not found</h1>
          <p className="mt-2 text-sm text-neutral-600">This preview includes only the sample claims listed on the Insurance Claims page.</p>
          <Link href="/insurance-claims" className="mt-5 inline-flex rounded-md border border-neutral-300 px-4 py-2 text-sm font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
            Back to Insurance Claims
          </Link>
        </div>
      </DashboardShell>
    );
  }

  return <ClaimSession key={claim.id} claim={claim} isDemo initialTab={view === "review" ? "review" : "form"} />;
}
