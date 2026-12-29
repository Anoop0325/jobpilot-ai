"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { CANDIDATE_FORM_ID, CandidateForm, readForm } from "@/components/candidate-form";
import { ResumeSection } from "@/components/resume-section";
import { Badge, ErrorNote } from "@/components/ui";
import { useIsAdmin } from "@/components/user";
import { fillFromResume } from "@/lib/fill-from-resume";
import { api, errorText, type BulkAction, type BulkResult, type Candidate, type CandidateInput, type ExtractedProfile } from "@/lib/api";

export default function CandidatePage() {
  const { id } = useParams<{ id: string }>();
  const path = `/candidates/${id}`;
  const router = useRouter();
  const isAdmin = useIsAdmin();
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Suggestions from a resume, merged with what is in the form. Nothing is stored until it is saved.
  const [draft, setDraft] = useState<{ version: number; input: CandidateInput } | null>(null);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    api<Candidate>(path).then(setCandidate, (e) => setError(errorText(e)));
  }, [path]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const act = (action: BulkAction) => run(async () => {
    const result = await api<BulkResult>("/candidates/bulk", "POST", { candidate_ids: [Number(id)], action });
    if (result.skipped.length) throw new Error(result.skipped[0].reason);
    setCandidate(await api<Candidate>(path));
  });

  function fill(found: ExtractedProfile): string[] {
    const { input, filled } = fillFromResume(readForm(document.getElementById(CANDIDATE_FORM_ID) as HTMLFormElement), found);
    if (filled.length) setDraft((d) => ({ version: (d?.version ?? 0) + 1, input }));
    return filled;
  }

  function recordConsent(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const note = new FormData(e.currentTarget).get("note");
    run(async () => setCandidate(await api<Candidate>(`${path}/consent`, "PUT", { note })));
  }

  if (!candidate) return error ? <ErrorNote>{error}</ErrorNote> : <p className="text-sm text-muted">Loading…</p>;
  const c = candidate;

  return (
    <div className="flex flex-col gap-5">
      <header>
        <Link href="/candidates" className="text-sm text-muted hover:text-ink">← Candidates</Link>
        <h1 className="mt-1 text-2xl font-semibold break-words">{c.full_name}</h1>
      </header>
      <ErrorNote>{error}</ErrorNote>

      <section className="card flex flex-col gap-4 p-5">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <h2 className="font-semibold">Automation</h2>
          <Badge tone={c.is_active ? "good" : "muted"}>{c.is_active ? "Candidate active" : "Candidate inactive"}</Badge>
          <Badge tone={c.automation_enabled ? "good" : "muted"}>{c.automation_enabled ? "Automation enabled" : "Automation off"}</Badge>
          {isAdmin && (
            <div className="flex flex-wrap gap-2 sm:ml-auto">
              <button className="btn" disabled={busy} onClick={() => act(c.is_active ? "DEACTIVATE" : "ACTIVATE")}>
                {c.is_active ? "Deactivate" : "Activate"}
              </button>
              <button className="btn" disabled={busy || (!c.automation_enabled && !(c.is_active && c.consent_at))}
                onClick={() => act(c.automation_enabled ? "DISABLE_AUTOMATION" : "ENABLE_AUTOMATION")}>
                {c.automation_enabled ? "Disable automation" : "Enable automation"}
              </button>
            </div>
          )}
        </div>
        {c.consent_at ? (
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <p className="min-w-0 break-words">
              Consent recorded {new Date(c.consent_at).toLocaleDateString()}: <span className="text-muted">{c.consent_note}</span>
            </p>
            {isAdmin && (
              <button className="btn btn-danger" disabled={busy}
                onClick={() => run(async () => setCandidate(await api<Candidate>(`${path}/consent`, "DELETE")))}>
                Revoke consent
              </button>
            )}
          </div>
        ) : isAdmin ? (
          <form onSubmit={recordConsent} className="flex flex-col gap-2 text-sm">
            <label htmlFor="note">Automation needs the candidate’s consent. How did they give it?</label>
            <div className="flex flex-wrap gap-2">
              <input id="note" name="note" className="field sm:max-w-md" required maxLength={500} placeholder="e.g. Email reply on 12 March" />
              <button className="btn" disabled={busy}>Record consent</button>
            </div>
          </form>
        ) : (
          <p className="text-sm text-muted">Consent has not been recorded.</p>
        )}
      </section>

      <ResumeSection path={path} candidateEmail={c.email} isAdmin={isAdmin} onFill={fill} />

      <CandidateForm key={draft?.version} candidate={draft?.input ?? c} readOnly={!isAdmin} submitLabel="Save changes"
        onSave={async (input) => setCandidate(await api<Candidate>(path, "PUT", input))} />

      {isAdmin && (
        <section className="card flex flex-wrap items-center gap-3 p-5">
          <h2 className="mr-auto font-semibold">Candidate data</h2>
          <a className="btn" href={`/api${path}/export`} download={`candidate-${id}.zip`}>Export data</a>
          {confirming ? (
            <>
              <span className="text-sm">Delete this candidate and all their records and resumes? This cannot be undone.</span>
              <button className="btn" onClick={() => setConfirming(false)}>Cancel</button>
              <button className="btn btn-danger" disabled={busy}
                onClick={() => run(async () => { await api(path, "DELETE"); router.replace("/candidates"); })}>
                Delete permanently
              </button>
            </>
          ) : (
            <button className="btn btn-danger" onClick={() => setConfirming(true)}>Delete candidate</button>
          )}
        </section>
      )}
    </div>
  );
}
