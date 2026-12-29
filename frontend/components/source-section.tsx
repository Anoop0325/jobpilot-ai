"use client";

import { useState, type FormEvent } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { api, errorText, type JobSource } from "@/lib/api";

const KIND = { GREENHOUSE: "Greenhouse", LEVER: "Lever", CAREER_PAGE: "Careers page", SEARCH: "Search", API: "API" };

function status(s: JobSource) {
  if (s.syncing_since) return "Refreshing…";
  if (s.last_synced_at) return `Updated ${new Date(s.last_synced_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`;
  return "Not loaded yet";
}

export function SourceSection({ sources, isAdmin, onChange }: {
  sources: JobSource[];
  isAdmin: boolean;
  onChange: () => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<number | null>(null);

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await work();
      await onChange();
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
      setRemoving(null);
    }
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    if (await run(() => api("/sources", "POST", { url: new FormData(form).get("url") }))) form.reset();
  }

  return (
    <section className="card flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Job sources</h2>
        {isAdmin && sources.some((s) => s.enabled) && (
          <button className="btn" disabled={busy} onClick={() => run(() => api("/sources/sync", "POST"))}>Refresh all</button>
        )}
      </div>
      {isAdmin && (
        <form onSubmit={add} className="flex flex-col gap-2 text-sm">
          <label htmlFor="source-url">Add a company’s Greenhouse board, Lever board or careers page</label>
          <div className="flex flex-wrap gap-2">
            <input id="source-url" name="url" className="field sm:max-w-md" required maxLength={500} placeholder="https://jobs.lever.co/company" />
            <button className="btn" disabled={busy}>Add source</button>
          </div>
        </form>
      )}
      <ErrorNote>{error}</ErrorNote>
      {sources.length > 0 && (
        <ul className="divide-y divide-line text-sm">
          {sources.map((s) => (
            <li key={s.id} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <span className="font-medium break-all">{s.name}</span>
                <span className="text-muted">{KIND[s.kind]}</span>
                <span className="tabular-nums">{s.open_jobs} {s.open_jobs === 1 ? "job" : "jobs"}</span>
                <Badge tone={s.enabled ? "good" : "muted"}>{s.enabled ? status(s) : "Off"}</Badge>
                {isAdmin && (
                  <div className="flex flex-wrap gap-2 sm:ml-auto">
                    {removing === s.id ? (
                      <>
                        <button className="btn" onClick={() => setRemoving(null)}>Cancel</button>
                        <button className="btn btn-danger" disabled={busy} onClick={() => run(() => api(`/sources/${s.id}`, "DELETE"))}>Remove source and its jobs</button>
                      </>
                    ) : (
                      <>
                        <button className="btn" disabled={busy} onClick={() => run(() => api(`/sources/${s.id}`, "PATCH", { enabled: !s.enabled }))}>{s.enabled ? "Turn off" : "Turn on"}</button>
                        <button className="btn btn-danger" disabled={busy || !!s.syncing_since} onClick={() => setRemoving(s.id)}>Remove</button>
                      </>
                    )}
                  </div>
                )}
              </div>
              {s.last_error && !s.syncing_since && <p className="text-bad">{s.last_error}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
