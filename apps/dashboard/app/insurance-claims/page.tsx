import ClaimForm from "../claims/components/claim-form";

/** Customer access comes from the one-claim cookie, never the staff project list. */
export default function MyClaimPage() { return <ClaimForm />; }
