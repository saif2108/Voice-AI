import Link from "next/link";
import { ArrowRight, ClipboardCheck, FileText } from "lucide-react";
import DashboardShell from "../components/dashboard-shell";
import { claimStatusLabels, demoClaims, type ClaimStatus, type DemoClaim } from "./demo-data";

const statusStyles: Record<ClaimStatus, string> = {
  "in-progress": "border-blue-200 bg-blue-50 text-blue-800",
  "awaiting-review": "border-amber-200 bg-amber-50 text-amber-800",
  completed: "border-emerald-200 bg-emerald-50 text-emerald-800",
};

function claimProgress(claim: DemoClaim) {
  const total = claim.fields.length + claim.documents.length;
  const complete = claim.fields.filter((field) => (field.status === "confirmed" && field.value.trim().length > 0) || field.status === "not_applicable").length
    + claim.documents.filter((document) => document.status === "confirmed").length;
  return total === 0 ? 0 : Math.round((complete / total) * 100);
}

export default function InsuranceClaimsPage() {
  return (
    <DashboardShell breadcrumb="My Claims" showCreateAgent={false}>
      <div className="mx-auto w-full max-w-[1080px] px-4 py-8 sm:px-6 sm:py-10 lg:px-8">
        <div className="border-b border-neutral-200 pb-7 sm:flex sm:items-end sm:justify-between sm:gap-6">
          <div className="min-w-0">
            <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-lg border border-neutral-200 bg-neutral-50">
              <ClipboardCheck aria-hidden="true" className="h-5 w-5" />
            </div>
            <h1 className="text-[26px] font-semibold tracking-[-0.04em] sm:text-[28px]">My Claims</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-neutral-600">
              Start a claim or return to a sample session to see how the guided process works.
            </p>
          </div>
          {demoClaims[0] ? (
            <Link href="/insurance-claims/new"
              className="mt-5 inline-flex min-h-10 w-full shrink-0 items-center justify-center gap-2 rounded-lg bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:mt-0 sm:w-auto">
              Start a New Claim <ArrowRight aria-hidden="true" className="h-4 w-4" />
            </Link>
          ) : (
            <button type="button" disabled title="Demo claim flow is unavailable without a sample record"
              className="mt-5 inline-flex min-h-10 w-full shrink-0 cursor-not-allowed items-center justify-center gap-2 rounded-lg bg-neutral-300 px-4 text-sm font-medium text-neutral-600 sm:mt-0 sm:w-auto">
              Start a New Claim <ArrowRight aria-hidden="true" className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="mt-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-950" role="note">
          <span className="font-semibold">Demo mode:</span> the claims below use fictional sample records and are not linked to your account. Starting or opening a demo does not create, save, schedule, or submit a real claim.
        </div>

        <section aria-labelledby="my-claims-heading" className="mt-9">
          <div className="mb-4">
            <h2 id="my-claims-heading" className="text-base font-semibold">Sample claim sessions</h2>
            <p className="mt-1 text-sm text-neutral-500">Explore an incomplete session or review a completed sample.</p>
          </div>

          {demoClaims.length === 0 ? (
            <div className="rounded-xl border border-dashed border-neutral-300 bg-neutral-50 px-5 py-10 text-center">
              <FileText aria-hidden="true" className="mx-auto h-6 w-6 text-neutral-500" />
              <h3 className="mt-3 text-sm font-semibold">No sample claims to show</h3>
              <p className="mx-auto mt-1 max-w-sm text-sm leading-6 text-neutral-600">The demo records are currently unavailable. You can still explore the sample claim flow.</p>
            </div>
          ) : (
            <ul className="grid gap-3 sm:grid-cols-2">
              {demoClaims.map((claim) => {
                const progress = claimProgress(claim);
                const completed = claim.status === "completed";
                return (
                  <li key={claim.id} className="min-w-0 rounded-xl border border-neutral-200 bg-white p-4 sm:p-5">
                    <div className="flex min-w-0 items-start gap-3">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-neutral-200 bg-neutral-50">
                        <FileText aria-hidden="true" className="h-4 w-4 text-neutral-600" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="break-words text-sm font-medium text-neutral-950">{claim.category}</p>
                        <p className="mt-1 break-words text-xs text-neutral-600">Reference {claim.reference} <span aria-hidden="true">·</span> Sample record <span aria-hidden="true">·</span> Updated {claim.updated}</p>
                      </div>
                      <span className={`inline-flex shrink-0 rounded-full border px-2.5 py-1 text-xs font-medium ${statusStyles[claim.status]}`}>
                        {claimStatusLabels[claim.status]}
                      </span>
                    </div>

                    {!completed && (
                      <div className="mt-5">
                        <div className="flex items-center justify-between gap-3 text-xs">
                          <span className="font-medium text-neutral-700">Sample information progress</span>
                          <span className="tabular-nums text-neutral-600">{progress}%</span>
                        </div>
                        <div className="mt-2 h-2 overflow-hidden rounded-full bg-neutral-100" role="progressbar" aria-label={`Sample claim ${claim.reference} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}>
                          <div className="h-full rounded-full bg-neutral-800 transition-[width]" style={{ width: `${progress}%` }} />
                        </div>
                      </div>
                    )}

                    <div className="mt-5 border-t border-neutral-100 pt-3">
                      <Link href={completed ? `/insurance-claims/${claim.id}?view=review` : `/insurance-claims/${claim.id}`} className="inline-flex min-h-10 w-full items-center justify-between gap-3 rounded-md px-1 text-sm font-medium text-neutral-900 hover:text-neutral-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                        {completed ? "Review completed demo claim" : "Resume demo session"}
                        <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0" />
                      </Link>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </DashboardShell>
  );
}
