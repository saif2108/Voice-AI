import Link from "next/link";

export default function NewClaimAccess() {
  return <main className="mx-auto max-w-lg space-y-5 px-4 py-10 sm:px-6"><h1 className="text-2xl font-semibold">Start your claim intake</h1><p className="text-sm leading-6 text-neutral-600">Your claims operator registers your intake and sends a secure link. That link opens only the claim you are authorized to access.</p><Link href="/claims/access" className="inline-flex min-h-11 items-center rounded-md bg-neutral-950 px-4 text-sm font-medium text-white">Open secure claim access</Link><Link href="/insurance-claims" className="block text-sm underline">Resume my linked claim</Link></main>;
}
