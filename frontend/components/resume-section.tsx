"use client";

import { useEffect, useRef, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { api, errorText, type ExtractedProfile, type Resume } from "@/lib/api";

export function ResumeSection({ path, candidateEmail, isAdmin, onFill }: {
  path: string;
  candidateEmail: string;
  isAdmin: boolean;
  onFill: (found: ExtractedProfile) => string[];
}) {
  const url = `${path}/resumes`;
  const input = useRef<HTMLInputElement>(null);
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<number | null>(null);

  useEffect(() => {
    api<Resume[]>(url).then(setResumes, (e) => setError(errorText(e)));
  }, [url]);

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
      setResumes(await api<Resume[]>(url));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  async function upload(file: File | undefined) {
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    await run(() => api(url, "POST", body));
    if (input.current) input.current.value = ""; // allow choosing the same file again
  }

  function fill(profile: ExtractedProfile) {
    const filled = onFill(profile);
    setNotice(filled.length
      ? `Filled from resume: ${filled.join(", ")}. Review the form below, then save.`
      : "The profile already includes everything found in this resume.");
  }

  return (
    <section className="card flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Resumes</h2>
        {isAdmin && (
          <>
            <input ref={input} type="file" hidden aria-label="Resume file" accept=".pdf,.docx" onChange={(e) => upload(e.target.files?.[0])} />
            <button className="btn" disabled={busy} onClick={() => input.current?.click()}>{busy ? "Working…" : "Upload resume"}</button>
          </>
        )}
      </div>
      <ErrorNote>{error}</ErrorNote>
      <p role="status" className="text-sm text-good empty:hidden">{notice}</p>
      {resumes?.length === 0 && <p className="text-sm text-muted">No resumes yet.{isAdmin && " Upload a PDF or Word file, up to 5 MB."}</p>}
      <ul className="divide-y divide-line">
        {resumes?.map((r) => {
          const p = r.structured_profile;
          return (
            <li key={r.id} className="flex flex-col gap-2 py-3 text-sm first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <a className="min-w-0 font-medium break-all hover:text-accent hover:underline" href={`/api${url}/${r.id}/file`}>{r.original_filename}</a>
                <span className="text-muted">{new Date(r.created_at).toLocaleDateString()}</span>
                {r.is_default && <Badge tone="good">Default</Badge>}
                {isAdmin && (
                  <div className="flex flex-wrap gap-2 sm:ml-auto">
                    {deleting === r.id ? (
                      <>
                        <button className="btn" onClick={() => setDeleting(null)}>Cancel</button>
                        <button className="btn btn-danger" disabled={busy} onClick={() => run(() => api(`${url}/${r.id}`, "DELETE"))}>Delete permanently</button>
                      </>
                    ) : (
                      <>
                        {p && <button className="btn" disabled={busy} onClick={() => fill(p)}>Fill profile</button>}
                        {!r.is_default && <button className="btn" disabled={busy} onClick={() => run(() => api(`${url}/${r.id}/default`, "PUT"))}>Make default</button>}
                        <button className="btn btn-danger" disabled={busy} onClick={() => setDeleting(r.id)}>Delete</button>
                      </>
                    )}
                  </div>
                )}
              </div>
              {!p && <p className="text-muted">No readable text found. This may be a scanned document; upload a text version to fill the profile from it.</p>}
              {p?.email && p.email !== candidateEmail && (
                <p className="text-bad">This resume lists {p.email}, not this candidate’s email. Check that it belongs to them.</p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
