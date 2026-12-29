"use client";

import { useRouter } from "next/navigation";
import { CandidateForm } from "@/components/candidate-form";
import { useIsAdmin } from "@/components/user";
import { api, type Candidate } from "@/lib/api";

export default function NewCandidatePage() {
  const router = useRouter();
  if (!useIsAdmin()) return <p className="text-sm text-muted">Only administrators can add candidates.</p>;
  return (
    <div className="flex flex-col gap-5">
      <h1 className="text-2xl font-semibold">Add candidate</h1>
      <CandidateForm submitLabel="Create candidate" onSave={async (input) => {
        const created = await api<Candidate>("/candidates", "POST", input);
        router.push(`/candidates/${created.id}`);
      }} />
    </div>
  );
}
