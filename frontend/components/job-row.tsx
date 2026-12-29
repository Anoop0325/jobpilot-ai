"use client";

import { useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api, errorText, type Job, type JobSummary } from "@/lib/api";

function facts(j: JobSummary): string[] {
  const { min_experience: low, max_experience: high, salary_min, salary_max, salary_currency } = j;
  const pay = [salary_min, salary_max].filter((n) => n !== null).map((n) => n.toLocaleString());
  return [
    j.location ?? "Location not listed",
    j.is_remote && !/remote/i.test(j.location ?? "") ? "Remote" : "",
    low !== null ? `${high !== null ? `${low}–${high}` : `${low}+`} yrs` : "",
    pay.length ? `${salary_currency} ${[...new Set(pay)].join("–")} per year` : "",
    j.posted_at ? `Posted ${new Date(j.posted_at).toLocaleDateString()}` : "",
  ].filter(Boolean);
}

export function JobRow({ job }: { job: JobSummary }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<Job | null>(null);
  const [error, setError] = useState("");

  function toggle() {
    setOpen(!open);
    if (!open && !detail) api<Job>(`/jobs/${job.id}`).then(setDetail, (e) => setError(errorText(e)));
  }

  return (
    <li className="flex flex-col gap-1.5 p-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <button className="cursor-pointer text-left text-base font-medium hover:text-accent" aria-expanded={open} onClick={toggle}>{job.title}</button>
        <a className="shrink-0 text-accent hover:underline" href={job.source_url} target="_blank" rel="noreferrer">View listing</a>
      </div>
      <p className="break-words"><span className="font-medium">{job.company}</span> <span className="text-muted">· {facts(job).join(" · ")}</span></p>
      {!!job.mismatches?.length && <p className="text-bad">Doesn’t fit: {job.mismatches.join(", ")}</p>}
      {!!job.unknown?.length && <p className="text-muted">Not stated: {job.unknown.join(", ")}</p>}
      {open && (
        <div className="mt-2 border-t border-line pt-3">
          <ErrorNote>{error}</ErrorNote>
          {!detail && !error && <p className="text-muted">Loading…</p>}
          {detail && (
            <>
              {detail.other_listings.length > 0 && (
                <p className="mb-3 text-muted">
                  Also listed at{" "}
                  {detail.other_listings.map((url, i) => (
                    <span key={url}>{i > 0 && ", "}<a className="text-accent hover:underline" href={url} target="_blank" rel="noreferrer">{new URL(url).hostname}</a></span>
                  ))}
                </p>
              )}
              <p className="max-w-prose leading-relaxed break-words whitespace-pre-line">{detail.description}</p>
            </>
          )}
        </div>
      )}
    </li>
  );
}
