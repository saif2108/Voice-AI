"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, CalendarClock, PhoneCall } from "lucide-react";
import DashboardShell from "../../components/dashboard-shell";
import ClaimSession from "../[sessionId]/claim-session";
import { demoClaims, type DemoClaim } from "../demo-data";

const claimTypes = ["Vehicle collision", "Vehicle theft", "Weather damage"] as const;

function localDateValue(date: Date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function localTimeValue(date: Date) {
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function createDemoClaim(claimType: string, description: string): DemoClaim {
  const sample = demoClaims[0];
  return {
    ...sample,
    id: "demo-claim-intake",
    reference: "DEMO-INTAKE",
    claimant: "Demo customer",
    category: claimType,
    updated: "Just now",
    status: "in-progress",
    fields: sample.fields.map((field) => field.id === "incidentType"
      ? { ...field, value: claimType, status: "awaiting_confirmation" }
      : field.id === "incidentDescription"
        ? { ...field, value: description, status: "awaiting_confirmation" }
        : field),
  };
}

export default function NewClaimPage() {
  const intakeForm = useRef<HTMLFormElement>(null);
  const [claimType, setClaimType] = useState<(typeof claimTypes)[number]>(claimTypes[0]);
  const [description, setDescription] = useState("");
  const [scheduleOpen, setScheduleOpen] = useState(false);
  const [date, setDate] = useState(() => localDateValue(new Date()));
  const [time, setTime] = useState("");
  const [scheduleError, setScheduleError] = useState("");
  const [scheduleNotice, setScheduleNotice] = useState("");
  const [startedClaim, setStartedClaim] = useState<DemoClaim | null>(null);

  const today = localDateValue(new Date());
  const minTime = date === today ? localTimeValue(new Date()) : undefined;

  function startNow(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStartedClaim(createDemoClaim(claimType, description.trim()));
  }

  function showScheduler() {
    if (!intakeForm.current?.reportValidity()) return;
    setScheduleError("");
    setScheduleNotice("");
    setScheduleOpen(true);
  }

  function confirmDemoSchedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setScheduleError("");
    setScheduleNotice("");
    const selected = new Date(`${date}T${time}`);
    if (!date || !time || Number.isNaN(selected.getTime()) || selected.getTime() <= Date.now()) {
      setScheduleError("Choose a future date and time to preview the scheduling flow.");
      return;
    }
    setScheduleNotice(`Demo only: ${selected.toLocaleString()} was selected. No call has been scheduled.`);
  }

  if (startedClaim) return <ClaimSession key={startedClaim.id} claim={startedClaim} isDemo />;

  return (
    <DashboardShell breadcrumb="My Claims" showCreateAgent={false}>
      <div className="mx-auto w-full max-w-[760px] px-4 py-6 sm:px-6 sm:py-9 lg:px-8">
        <Link href="/insurance-claims" className="inline-flex items-center gap-2 text-sm text-neutral-600 hover:text-neutral-950 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
          <ArrowLeft aria-hidden="true" className="h-4 w-4" /> My Claims
        </Link>

        <header className="mt-5 border-b border-neutral-200 pb-6">
          <p className="text-xs font-medium uppercase tracking-wide text-neutral-500">Demo intake</p>
          <h1 className="mt-2 text-[26px] font-semibold tracking-[-0.04em] sm:text-[28px]">Start a claim</h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-neutral-600">Share just the basics. In a real flow, the assistant would collect more details during your call.</p>
        </header>

        <div className="mt-5 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-950" role="note">
          <span className="font-semibold">Demo only:</span> this sample does not register a real claim, contact an insurer, or save your information.
        </div>

        <form ref={intakeForm} onSubmit={startNow} className="mt-7 space-y-5 rounded-xl border border-neutral-200 bg-white p-4 sm:p-6">
          <div>
            <label htmlFor="claim-type" className="block text-sm font-medium text-neutral-900">What type of claim do you need help with?</label>
            <select id="claim-type" required value={claimType} onChange={(event) => setClaimType(event.target.value as (typeof claimTypes)[number])}
              className="mt-2 min-h-11 w-full rounded-md border border-neutral-300 bg-white px-3 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              {claimTypes.map((type) => <option key={type} value={type}>{type}</option>)}
            </select>
          </div>

          <div>
            <label htmlFor="incident-summary" className="block text-sm font-medium text-neutral-900">Briefly, what happened?</label>
            <textarea id="incident-summary" required minLength={5} maxLength={500} rows={4} value={description}
              onChange={(event) => { setDescription(event.target.value); setScheduleNotice(""); }}
              placeholder="A short summary is enough to get started."
              className="mt-2 w-full resize-y rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm leading-6 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950" />
            <p className="mt-1 text-xs text-neutral-500">Keep it brief. You can provide more details during the call.</p>
          </div>

          <div className="grid gap-3 border-t border-neutral-100 pt-5 sm:grid-cols-2">
            <button type="submit" className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              <PhoneCall aria-hidden="true" className="h-4 w-4" /> Start Now <ArrowRight aria-hidden="true" className="h-4 w-4" />
            </button>
            <button type="button" onClick={showScheduler} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-neutral-300 bg-white px-4 text-sm font-medium text-neutral-900 hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
              <CalendarClock aria-hidden="true" className="h-4 w-4" /> Schedule a Call
            </button>
          </div>
        </form>

        {scheduleOpen && (
          <form onSubmit={confirmDemoSchedule} className="mt-5 rounded-xl border border-neutral-200 bg-neutral-50 p-4 sm:p-6">
            <h2 className="text-base font-semibold">Choose a demo time</h2>
            <p className="mt-1 text-sm leading-6 text-neutral-600">Select a future date and time to preview. This will not schedule or place a real call.</p>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="call-date" className="block text-sm font-medium">Date</label>
                <input id="call-date" type="date" required min={today} value={date} onChange={(event) => { setDate(event.target.value); setScheduleNotice(""); setScheduleError(""); }}
                  className="mt-2 min-h-11 w-full rounded-md border border-neutral-300 bg-white px-3 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950" />
              </div>
              <div>
                <label htmlFor="call-time" className="block text-sm font-medium">Time</label>
                <input id="call-time" type="time" required min={minTime} value={time} onChange={(event) => { setTime(event.target.value); setScheduleNotice(""); setScheduleError(""); }}
                  className="mt-2 min-h-11 w-full rounded-md border border-neutral-300 bg-white px-3 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950" />
              </div>
            </div>
            {scheduleError && <p className="mt-3 text-sm text-red-700" role="alert">{scheduleError}</p>}
            {scheduleNotice && <p className="mt-3 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-sm leading-6 text-blue-950" role="status">{scheduleNotice}</p>}
            <button type="submit" className="mt-4 inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-md border border-neutral-300 bg-white px-4 text-sm font-medium hover:bg-neutral-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:w-auto">
              Preview demo schedule <ArrowRight aria-hidden="true" className="h-4 w-4" />
            </button>
          </form>
        )}
      </div>
    </DashboardShell>
  );
}
