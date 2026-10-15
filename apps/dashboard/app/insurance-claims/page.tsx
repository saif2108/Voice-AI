import Link from "next/link";
import { ArrowRight, ClipboardCheck, FileText } from "lucide-react";
import DashboardShell from "../components/dashboard-shell";
import { claimStatusLabels, demoClaims, type ClaimStatus } from "./demo-data";

const statusStyles: Record<ClaimStatus, string> = {
  "in-progress": "border-blue-200 bg-blue-50 text-blue-800",
  "awaiting-review": "border-amber-200 bg-amber-50 text-amber-800",
  completed: "border-emerald-200 bg-emerald-50 text-emerald-800",
};

export default function InsuranceClaimsPage() {
  return (
    <DashboardShell breadcrumb="Insurance Claims" showCreateAgent={false}>
      <div className="mx-auto w-full max-w-[1080px] px-4 py-8 sm:px-6 sm:py-10 lg:px-8">
        <div className="border-b border-neutral-200 pb-7 sm:flex sm:items-end sm:justify-between sm:gap-6">
          <div className="min-w-0">
            <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-lg border border-neutral-200 bg-neutral-50">
              <ClipboardCheck aria-hidden="true" className="h-5 w-5" />
            </div>
            <h1 className="text-[26px] font-semibold tracking-[-0.04em] sm:text-[28px]">Insurance Claims</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-neutral-600">
              Preview a guided claim form and see which information still needs attention.
            </p>
          </div>
          <Link href={`/insurance-claims/${demoClaims[0].id}`}
            className="mt-5 inline-flex min-h-10 w-full shrink-0 items-center justify-center gap-2 rounded-lg bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:mt-0 sm:w-auto">
            Start Demo Claim <ArrowRight aria-hidden="true" className="h-4 w-4" />
          </Link>
        </div>

        <p className="mt-6 rounded-lg border border-neutral-200 bg-neutral-50 px-4 py-3 text-sm leading-6 text-neutral-700">
          Demo preview: these are sample claims. Opening one does not create, save, or schedule a real session.
        </p>

        <section aria-labelledby="recent-claims-heading" className="mt-9">
          <div className="mb-4">
            <h2 id="recent-claims-heading" className="text-base font-semibold">Recent claim sessions</h2>
            <p className="mt-1 text-sm text-neutral-500">Sample records for exploring the claim experience.</p>
          </div>
          <ul className="divide-y divide-neutral-200 rounded-xl border border-neutral-200 bg-white">
            {demoClaims.map((claim) => (
              <li key={claim.id}>
                <Link href={`/insurance-claims/${claim.id}`}
                  className="flex flex-col gap-3 p-4 transition-colors hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-neutral-950 sm:flex-row sm:items-center sm:justify-between sm:gap-5 sm:px-5">
                  <div className="flex min-w-0 items-start gap-3">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-neutral-200 bg-white">
                      <FileText aria-hidden="true" className="h-4 w-4 text-neutral-600" />
                    </span>
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-neutral-950">{claim.claimant} <span className="font-normal text-neutral-500">· {claim.reference}</span></p>
                      <p className="mt-1 text-xs text-neutral-500">{claim.category} · Updated {claim.updated} · Demo</p>
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-3 pl-12 sm:shrink-0 sm:pl-0">
                    <span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-medium ${statusStyles[claim.status]}`}>
                      {claimStatusLabels[claim.status]}
                    </span>
                    <ArrowRight aria-hidden="true" className="h-4 w-4 text-neutral-500" />
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </DashboardShell>
  );
}
