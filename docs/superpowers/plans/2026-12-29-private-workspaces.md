# Private workspace implementation plan
> **For agentic workers:** Use native execution with tests; steps use checkbox syntax.
**Goal:** Register individual operators and manage their own servers independently.
**Architecture:** Separate workspace routes and SQL tables, authenticated workspace identity in signed-in session, dedicated React-independent console and outbound collector.
**Tech Stack:** FastAPI, HTML/CSS/JS, SQLite/PostgreSQL, Python psutil.
**Spec:** docs/superpowers/specs/2026-12-29-private-workspaces-design.md
## Global constraints
12+ character workspace passwords. No remote recovery execution. Preserve existing viewer and operator flows. HTTPS for cloud telemetry; no credentials or raw tokens in Git.
## Review focus
Cross-tenant ID guesses; legacy tenant escalation; invalid and revoked server keys; password limits; recovery before approval; malformed and non-finite metrics; database persistence and cold start.
## Tasks
- [ ] Write workspace HTTP integration tests, including two isolated accounts, protected legacy routes and simulation approval.
- [ ] Implement workspace schema, identity registration/login and secure scoped API; server registration/rotation, metrics ingestion and simulation.
- [ ] Implement private workspace console and outbound read-only monitoring script.
- [ ] Run regression tests, build and verify UI locally; PostgreSQL CI validation before live deployment.

