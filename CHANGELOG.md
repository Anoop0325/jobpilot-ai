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
