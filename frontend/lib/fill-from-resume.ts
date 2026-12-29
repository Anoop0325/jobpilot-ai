import type { CandidateInput, ExtractedProfile } from "@/lib/api";

const SINGLE = ["phone", "linkedin_url", "github_url", "current_designation", "current_company", "total_experience"] as const;
const LISTS = ["technical_skills", "previous_companies", "education", "certifications"] as const;

/** Fills blank fields and adds missing list items. Never replaces anything already entered. */
export function fillFromResume(current: CandidateInput, found: ExtractedProfile) {
  const additions: Partial<CandidateInput> = {};
  for (const key of SINGLE) {
    if (current[key] === null && found[key] !== null) Object.assign(additions, { [key]: found[key] });
  }
  for (const key of LISTS) {
    const have = new Set(current[key].map((v) => v.toLowerCase()));
    const missing = found[key].filter((v) => !have.has(v.toLowerCase()));
    if (missing.length) additions[key] = [...current[key], ...missing];
  }
  return {
    input: { ...current, ...additions },
    filled: Object.keys(additions).map((k) => k.replace("_url", "").replaceAll("_", " ").replace("linkedin", "LinkedIn").replace("github", "GitHub")),
  };
}
