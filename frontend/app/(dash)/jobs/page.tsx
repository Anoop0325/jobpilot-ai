"use client";

import { useCallback, useEffect, useState } from "react";
import { JobRow } from "@/components/job-row";
import { SourceSection } from "@/components/source-section";
import { ErrorNote } from "@/components/ui";
import { useIsAdmin } from "@/components/user";
import { api, errorText, type Candidate, type CandidateSummary, type JobPage, type JobSource } from "@/lib/api";

const PAGE = 50;

/** Google searches to open by hand; results are never collected automatically. */
function searchLinks({ preferences: p }: Candidate) {
  const sites = "(site:boards.greenhouse.io OR site:job-boards.greenhouse.io OR site:jobs.lever.co)";
  const places = p.preferred_locations.map((l) => `"${l.split(",")[0].trim()}"`).join(" OR ");
  return p.preferred_titles.slice(0, 6).map((title) => ({
    title,
    href: `https://www.google.com/search?q=${encodeURIComponent([`"${title}"`, places && `(${places})`, sites].filter(Boolean).join(" "))}`,
  }));
}

export default function JobsPage() {
  const isAdmin = useIsAdmin();
  const [candidates, setCandidates] = useState<CandidateSummary[]>([]);
  const [sources, setSources] = useState<JobSource[] | null>(null);
  const [candidateId, setCandidateId] = useState("");
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<JobPage | null>(null);
  const [error, setError] = useState("");

  const loadSources = useCallback(async () => setSources(await api<JobSource[]>("/sources")), []);
  const fail = (e: unknown) => setError(errorText(e));

  useEffect(() => {
    api<CandidateSummary[]>("/candidates").then(setCandidates, fail);
    api<JobSource[]>("/sources").then(setSources, fail);
  }, []);

  const syncing = !!sources?.some((s) => s.syncing_since);
  useEffect(() => {
    if (!syncing) return;
    const timer = setInterval(() => loadSources().catch(fail), 2000);
    return () => clearInterval(timer);
  }, [syncing, loadSources]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(text.trim());
      setOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  // Changes when a refresh finishes or a source is added or removed, so the list reloads.
  const version = sources?.map((s) => `${s.id}:${s.last_synced_at}`).join();
  useEffect(() => {
    if (version === undefined) return;
    let current = true;
    const params = new URLSearchParams({ offset: String(offset), limit: String(PAGE), q: query });
    if (candidateId) params.set("candidate_id", candidateId);
    if (candidateId && showAll) params.set("show_all", "true");
    api<JobPage>(`/jobs?${params}`).then((p) => { if (current) { setPage(p); setError(""); } }, (e) => current && fail(e));
    return () => { current = false; };
  }, [version, candidateId, showAll, query, offset]);

  function choose(id: string) {
    setCandidateId(id);
    setCandidate(null);
    setOffset(0);
    if (id) api<Candidate>(`/candidates/${id}`).then(setCandidate, fail);
  }

  const links = candidate && String(candidate.id) === candidateId ? searchLinks(candidate) : [];

  return (
    <div className="flex flex-col gap-5">
      <h1 className="text-2xl font-semibold">Job discovery</h1>
      <ErrorNote>{error}</ErrorNote>
      {sources && <SourceSection sources={sources} isAdmin={isAdmin} onChange={loadSources} />}

      <div className="flex flex-wrap items-center gap-3">
        <select className="field sm:w-64" aria-label="Show jobs for" value={candidateId} onChange={(e) => choose(e.target.value)}>
          <option value="">All jobs</option>
          {candidates.map((c) => <option key={c.id} value={c.id}>Jobs for {c.full_name}</option>)}
        </select>
        <input className="field sm:max-w-xs" type="search" aria-label="Search jobs" placeholder="Search title, company or location"
          maxLength={100} value={text} onChange={(e) => setText(e.target.value)} />
        {candidateId && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={showAll} onChange={(e) => { setShowAll(e.target.checked); setOffset(0); }} />
            Include jobs that don’t fit
          </label>
        )}
      </div>

      {links.length > 0 && (
        <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm">
          <span className="text-muted">Find more companies on Google:</span>
          {links.map((l) => <a key={l.title} className="text-accent hover:underline" href={l.href} target="_blank" rel="noreferrer">{l.title}</a>)}
        </p>
      )}
      {candidate && !candidate.preferences.preferred_titles.length && (
        <p className="text-sm text-muted">{candidate.full_name} has no preferred job titles, so jobs of every kind are shown.</p>
      )}

      {page && (
        <>
          <p role="status" className="text-sm text-muted">{page.total.toLocaleString()} {page.total === 1 ? "job" : "jobs"}</p>
          {page.items.length > 0 ? (
            <ul className="card divide-y divide-line">{page.items.map((j) => <JobRow key={j.id} job={j} />)}</ul>
          ) : (
            <p className="card p-8 text-center text-sm text-muted">
              {sources?.length ? (syncing ? "Loading jobs from your sources…" : "No jobs match. Try another search or add more sources.") : "No jobs yet. Add a job source to start."}
            </p>
          )}
          {page.total > PAGE && (
            <div className="flex items-center gap-3 text-sm">
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>Previous</button>
              <span className="tabular-nums">{offset + 1}–{offset + page.items.length} of {page.total.toLocaleString()}</span>
              <button className="btn" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
