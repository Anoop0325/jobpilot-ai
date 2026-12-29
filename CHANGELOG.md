# Changelog

## Phase 1: Foundation (2026-12-29)
- FastAPI backend, Next.js frontend. The frontend proxies `/api`, so the session cookie is first-party and httpOnly.
- The full schema is in migration `0001`: the 12 specified tables plus `users` and `user_sessions`.
- Candidate isolation is enforced by the database: composite foreign keys on `(id, candidate_id)` reject references to another candidate's resume, letter or task.
- Sessions are opaque tokens stored hashed, so they can be revoked. Passwords use Argon2id. Roles: ADMIN (full), VIEWER (read-only).
- Users are created with `python -m app.cli create-user`; there are no default credentials.
- Automation requires an active candidate with recorded consent, enforced in the API and by a CHECK constraint.
- `profile_version` increases only when a field that affects matching changes; Phase 4 uses it as part of the match cache key.
- Candidate search runs in the browser so names stay out of URLs and access logs.
- Known limit: login throttling is per process. It needs a shared store before running multiple workers.

## Phase 2: Resumes (2026-12-29)
- Upload PDF or Word resumes (5 MB, 30 pages), several versions per candidate, one default. Originals are never modified.
- Files are stored privately under `backend/data/files/<candidate_id>/` with random names. File type is decided by content, not name.
- Extraction is rule-based and runs once per upload, so no AI model is needed. Results are suggestions: they fill blank fields in the form and are saved only after review.
- Candidate export is now a ZIP with all records and resume files; deleting a candidate also deletes their files.
- Known limits: scanned resumes have no readable text (no OCR), and unusual layouts may miss job titles or companies.
- PyMuPDF is AGPL-licensed: distributing or hosting this app for others requires open-sourcing it or buying a commercial licence.

## Phase 3: Job discovery (2026-12-29)
- Sources: Greenhouse and Lever public feeds, and careers pages that publish schema.org JobPosting data. Pasting an address detects the type.
- Google is used through search links opened by hand; results are not collected. LinkedIn, Indeed, Naukri and similar sites are refused.
- Careers pages follow robots.txt, one request per second, at most 30 job pages. Private network addresses are blocked.
- Enabled sources refresh every 6 hours (`JOBPILOT_SYNC_HOURS`) while the backend runs. A failed refresh keeps the existing jobs and does not affect other sources.
- Filtering by title, location, experience, salary and excluded companies is rule-based. Missing details are shown as "not stated" and never rule a job out.
- Duplicates: across sources, same company, title and place; within a source, only if the text is also identical. The oldest open listing is kept.
- Migrations now run with SQLite foreign keys off and verify references afterwards, because table rebuilds would otherwise delete linked rows.
- Phase 6 must check a job's whole duplicate group before applying, since another listing takes over when the original closes.
