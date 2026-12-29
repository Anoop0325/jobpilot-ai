"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { ErrorNote } from "@/components/ui";
import { errorText, type CandidateInput } from "@/lib/api";

function Label({ text, hint, children }: { text: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5 text-sm">
      <span className="font-medium">
        {text} {hint && <span className="font-normal text-muted">({hint})</span>}
      </span>
      {children}
    </label>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card p-5">
      <h2 className="mb-4 font-semibold">{title}</h2>
      <div className="grid gap-4 sm:grid-cols-2">{children}</div>
    </section>
  );
}

type OwnProps = { name: string; label: string; value?: string | number | null; hint?: string };
type InputProps = OwnProps & Omit<React.ComponentProps<"input">, keyof OwnProps>;

function Input({ name, label, value, hint, ...rest }: InputProps) {
  return (
    <Label text={label} hint={hint}>
      <input className="field" name={name} defaultValue={value ?? ""} {...rest} />
    </Label>
  );
}

const Num = (props: InputProps) => <Input type="number" min={0} {...props} />;

function List({ name, label, value }: { name: string; label: string; value?: string[] }) {
  return (
    <Label text={label} hint="one per line">
      <textarea className="field" name={name} rows={4} defaultValue={value?.join("\n")} />
    </Label>
  );
}

export const CANDIDATE_FORM_ID = "candidate-form";

export function readForm(form: HTMLFormElement): CandidateInput {
  const data = new FormData(form);
  const text = (k: string) => String(data.get(k) ?? "").trim();
  const opt = (k: string) => text(k) || null;
  const num = (k: string) => (text(k) === "" ? null : Number(text(k)));
  const list = (k: string) => text(k).split("\n").map((s) => s.trim()).filter(Boolean);
  return {
    full_name: text("full_name"),
    email: text("email"),
    phone: opt("phone"),
    current_designation: opt("current_designation"),
    current_company: opt("current_company"),
    total_experience: num("total_experience"),
    previous_companies: list("previous_companies"),
    technical_skills: list("technical_skills"),
    education: list("education"),
    certifications: list("certifications"),
    salary_currency: text("salary_currency").toUpperCase(),
    current_salary: num("current_salary"),
    expected_salary: num("expected_salary"),
    notice_period_days: num("notice_period_days"),
    portfolio_url: opt("portfolio_url"),
    linkedin_url: opt("linkedin_url"),
    github_url: opt("github_url"),
    excluded_companies: list("excluded_companies"),
    preferences: {
      preferred_titles: list("preferred_titles"),
      preferred_locations: list("preferred_locations"),
      remote_preference: text("remote_preference") as CandidateInput["preferences"]["remote_preference"],
      min_experience: num("min_experience"),
      max_experience: num("max_experience"),
      min_salary: num("min_salary"),
      min_match_score: Number(text("min_match_score")),
      daily_application_limit: Number(text("daily_application_limit")),
    },
  };
}

export function CandidateForm({ candidate: c, readOnly, submitLabel, onSave }: {
  candidate?: CandidateInput;
  readOnly?: boolean;
  submitLabel: string;
  onSave: (input: CandidateInput) => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
  const p = c?.preferences;

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    setStatus("saving");
    try {
      await onSave(readForm(e.currentTarget));
      setStatus("saved");
    } catch (err) {
      setError(errorText(err));
      setStatus("idle");
    }
  }

  return (
    <form id={CANDIDATE_FORM_ID} onSubmit={submit} onChange={() => status === "saved" && setStatus("idle")}>
      <fieldset disabled={readOnly || status === "saving"} className="flex min-w-0 flex-col gap-5">
        <Section title="Contact">
          <Input name="full_name" label="Full name" value={c?.full_name} required maxLength={200} />
          <Input name="email" label="Email" type="email" value={c?.email} required />
          <Input name="phone" label="Phone" type="tel" value={c?.phone} maxLength={40} />
          <Input name="linkedin_url" label="LinkedIn URL" type="url" value={c?.linkedin_url} />
          <Input name="github_url" label="GitHub URL" type="url" value={c?.github_url} />
          <Input name="portfolio_url" label="Portfolio URL" type="url" value={c?.portfolio_url} />
        </Section>
        <Section title="Experience and skills">
          <Input name="current_designation" label="Current designation" value={c?.current_designation} />
          <Input name="current_company" label="Current company" value={c?.current_company} />
          <Num name="total_experience" label="Total experience" hint="years" step="0.1" max={70} value={c?.total_experience} />
          <Num name="notice_period_days" label="Notice period" hint="days" max={365} value={c?.notice_period_days} />
          <List name="technical_skills" label="Technical skills" value={c?.technical_skills} />
          <List name="previous_companies" label="Previous companies" value={c?.previous_companies} />
          <List name="education" label="Education" value={c?.education} />
          <List name="certifications" label="Certifications" value={c?.certifications} />
        </Section>
        <Section title="Salary">
          <Input name="salary_currency" label="Currency" hint="3-letter code" value={c?.salary_currency ?? "INR"} required pattern="[A-Za-z]{3}" maxLength={3} />
          <Num name="current_salary" label="Current salary" hint="per year" value={c?.current_salary} />
          <Num name="expected_salary" label="Expected salary" hint="per year" value={c?.expected_salary} />
          <Num name="min_salary" label="Minimum acceptable salary" hint="per year" value={p?.min_salary} />
        </Section>
        <Section title="Job preferences">
          <List name="preferred_titles" label="Preferred job titles" value={p?.preferred_titles} />
          <List name="preferred_locations" label="Preferred locations" value={p?.preferred_locations} />
          <Label text="Work arrangement">
            <select className="field" name="remote_preference" defaultValue={p?.remote_preference ?? "ANY"}>
              <option value="ANY">Any</option>
              <option value="REMOTE">Remote only</option>
              <option value="HYBRID">Hybrid</option>
              <option value="ONSITE">On-site</option>
            </select>
          </Label>
          <div className="grid grid-cols-2 gap-4">
            <Num name="min_experience" label="Min. experience" step="0.1" max={70} value={p?.min_experience} />
            <Num name="max_experience" label="Max. experience" step="0.1" max={70} value={p?.max_experience} />
          </div>
          <Num name="min_match_score" label="Minimum match score" hint="0–100" max={100} required value={p?.min_match_score ?? 70} />
          <Num name="daily_application_limit" label="Daily application limit" max={200} required value={p?.daily_application_limit ?? 10} />
          <List name="excluded_companies" label="Excluded companies" value={c?.excluded_companies} />
        </Section>
        <ErrorNote>{error}</ErrorNote>
        {!readOnly && (
          <div className="flex items-center gap-3">
            <button className="btn btn-primary">{status === "saving" ? "Saving…" : submitLabel}</button>
            <span role="status" className="text-sm text-good">{status === "saved" && "Saved"}</span>
          </div>
        )}
      </fieldset>
    </form>
  );
}
