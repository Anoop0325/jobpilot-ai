export type User = { id: number; email: string; role: "ADMIN" | "VIEWER" };

export type CandidateSummary = {
  id: number;
  full_name: string;
  email: string;
  current_designation: string | null;
  total_experience: number | null;
  is_active: boolean;
  automation_enabled: boolean;
  consent_at: string | null;
};

export type CandidateInput = {
  full_name: string;
  email: string;
  phone: string | null;
  current_designation: string | null;
  current_company: string | null;
  total_experience: number | null;
  previous_companies: string[];
  technical_skills: string[];
  education: string[];
  certifications: string[];
  salary_currency: string;
  current_salary: number | null;
  expected_salary: number | null;
  notice_period_days: number | null;
  portfolio_url: string | null;
  linkedin_url: string | null;
  github_url: string | null;
  excluded_companies: string[];
  preferences: {
    preferred_titles: string[];
    preferred_locations: string[];
    remote_preference: "ANY" | "REMOTE" | "HYBRID" | "ONSITE";
    min_experience: number | null;
    max_experience: number | null;
    min_salary: number | null;
    min_match_score: number;
    daily_application_limit: number;
  };
};

export type Candidate = CandidateInput & Omit<CandidateSummary, keyof CandidateInput> & { consent_note: string | null };

export type ExtractedProfile = Pick<CandidateInput,
  | "phone" | "linkedin_url" | "github_url" | "current_designation" | "current_company" | "total_experience"
  | "previous_companies" | "technical_skills" | "education" | "certifications"> & { email: string | null };

export type Resume = {
  id: number;
  original_filename: string;
  size_bytes: number;
  is_default: boolean;
  created_at: string;
  structured_profile: ExtractedProfile | null;
};

export type JobSource = {
  id: number;
  kind: "GREENHOUSE" | "LEVER" | "CAREER_PAGE" | "SEARCH" | "API";
  name: string;
  identifier: string;
  enabled: boolean;
  last_synced_at: string | null;
  syncing_since: string | null;
  last_error: string | null;
  open_jobs: number;
};

export type JobSummary = {
  id: number;
  company: string;
  title: string;
  location: string | null;
  is_remote: boolean | null;
  min_experience: number | null;
  max_experience: number | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  source_url: string;
  posted_at: string | null;
  mismatches: string[] | null;
  unknown: string[] | null;
};

export type JobPage = { total: number; items: JobSummary[] };
export type Job = JobSummary & { description: string; other_listings: string[] };

export type BulkAction = "ACTIVATE" | "DEACTIVATE" | "ENABLE_AUTOMATION" | "DISABLE_AUTOMATION";
export type BulkResult = { updated: number[]; skipped: { candidate_id: number; reason: string }[] };

type ValidationIssue = { loc: (string | number)[]; msg: string };

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationIssue[])
      .map(({ loc, msg }) => {
        const field = loc.filter((p) => p !== "body" && p !== "preferences").join(" ").replaceAll("_", " ");
        return field ? `${field}: ${msg}` : msg;
      })
      .join(". ");
  }
  return "Something went wrong. Try again.";
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const json = body !== undefined && !(body instanceof FormData);
  const response = await fetch(`/api${path}`, {
    method,
    headers: json ? { "Content-Type": "application/json" } : undefined,
    body: json ? JSON.stringify(body) : (body as FormData | undefined),
  });
  if (response.status === 401 && path !== "/auth/login") {
    // A full reload also drops candidate data held in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/login");
    return new Promise(() => {}); // the page is being replaced
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(describe(data?.detail));
  return data as T;
}

export const errorText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again.");
