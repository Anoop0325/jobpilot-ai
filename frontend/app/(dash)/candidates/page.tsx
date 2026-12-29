"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { useIsAdmin } from "@/components/user";
import { api, errorText, type BulkAction, type BulkResult, type CandidateSummary } from "@/lib/api";

const ACTIONS: { action: BulkAction; label: string }[] = [
  { action: "ACTIVATE", label: "Activate" },
  { action: "DEACTIVATE", label: "Deactivate" },
  { action: "ENABLE_AUTOMATION", label: "Enable automation" },
  { action: "DISABLE_AUTOMATION", label: "Disable automation" },
];

export default function CandidatesPage() {
  const isAdmin = useIsAdmin();
  const [rows, setRows] = useState<CandidateSummary[] | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState<string[]>([]);

  useEffect(() => {
    api<CandidateSummary[]>("/candidates").then(setRows, (e) => setError(errorText(e)));
  }, []);

  // Filtering happens here so names never appear in URLs or access logs.
  const q = query.trim().toLowerCase();
  const visible = (rows ?? []).filter((r) =>
    [r.full_name, r.email, r.current_designation ?? ""].some((v) => v.toLowerCase().includes(q)));
  // Only rows the user can see are ever acted on.
  const chosen = visible.filter((r) => selected.has(r.id));
  const allChosen = visible.length > 0 && chosen.length === visible.length;

  function toggle(ids: number[], on: boolean) {
    const next = new Set(selected);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    setSelected(next);
  }

  async function run(action: BulkAction) {
    setBusy(true);
    setError("");
    setNotice([]);
    try {
      const result = await api<BulkResult>("/candidates/bulk", "POST", { candidate_ids: chosen.map((r) => r.id), action });
      const names = new Map(rows?.map((r) => [r.id, r.full_name]));
      setNotice([
        `${result.updated.length} updated`,
        ...result.skipped.map((s) => `${names.get(s.candidate_id) ?? s.candidate_id} skipped: ${s.reason}`),
      ]);
      setRows(await api<CandidateSummary[]>("/candidates"));
      setSelected(new Set(result.skipped.map((s) => s.candidate_id)));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <header className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Candidates</h1>
        {isAdmin && <Link href="/candidates/new" className="btn btn-primary">Add candidate</Link>}
      </header>
      <ErrorNote>{error}</ErrorNote>
      <div role="status">
        {notice.length > 0 && (
          <ul className="card px-3 py-2 text-sm">{notice.map((n) => <li key={n}>{n}</li>)}</ul>
        )}
      </div>

      {rows === null ? (
        !error && <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="card p-8 text-center text-sm text-muted">
          No candidates yet.{isAdmin && " Add one to set up their profile and job preferences."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <input className="field sm:max-w-xs" type="search" aria-label="Search candidates" placeholder="Search name, email or designation"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            {isAdmin && ACTIONS.map(({ action, label }) => (
              <button key={action} className="btn" disabled={busy || chosen.length === 0} onClick={() => run(action)}>{label}</button>
            ))}
            {chosen.length > 0 && <span className="text-sm text-muted">{chosen.length} selected</span>}
          </div>
          <div className="card overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line text-muted">
                <tr>
                  {isAdmin && (
                    <th className="w-10 px-4 py-3">
                      <input type="checkbox" aria-label="Select all" checked={allChosen}
                        onChange={(e) => toggle(visible.map((r) => r.id), e.target.checked)} />
                    </th>
                  )}
                  {["Name", "Designation", "Experience", "Status", "Automation"].map((h) => (
                    <th key={h} className="px-4 py-3 font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {visible.map((r) => (
                  <tr key={r.id}>
                    {isAdmin && (
                      <td className="px-4 py-3">
                        <input type="checkbox" aria-label={`Select ${r.full_name}`} checked={selected.has(r.id)}
                          onChange={(e) => toggle([r.id], e.target.checked)} />
                      </td>
                    )}
                    <td className="px-4 py-3">
                      <Link href={`/candidates/${r.id}`} className="font-medium hover:text-accent hover:underline">{r.full_name}</Link>
                      <div className="text-muted">{r.email}</div>
                    </td>
                    <td className="px-4 py-3">{r.current_designation ?? "–"}</td>
                    <td className="px-4 py-3 whitespace-nowrap tabular-nums">{r.total_experience === null ? "–" : `${r.total_experience} yrs`}</td>
                    <td className="px-4 py-3"><Badge tone={r.is_active ? "good" : "muted"}>{r.is_active ? "Active" : "Inactive"}</Badge></td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <Badge tone={r.automation_enabled ? "good" : "muted"}>
                        {r.automation_enabled ? "Enabled" : r.consent_at ? "Off" : "Needs consent"}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {visible.length === 0 && <p className="p-6 text-center text-sm text-muted">No candidates match your search.</p>}
          </div>
        </>
      )}
    </div>
  );
}
