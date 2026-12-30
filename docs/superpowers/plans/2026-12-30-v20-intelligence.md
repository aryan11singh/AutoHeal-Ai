# v20 Intelligence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give workspace members a read-only, evidence-backed investigation experience that works on free hosting.

**Architecture:** Pure, bounded analysis functions consume only rows returned by tenant-scoped SQL. A private workspace API returns structured, cited findings to the existing dashboard. Optional local LLM narration cannot authorize actions.

**Tech Stack:** Python, FastAPI, existing scikit-learn model, SQLite/PostgreSQL, vanilla workspace JavaScript, unittest.

**Spec:** `docs/superpowers/specs/2026-12-30-v20-intelligence-design.md`

## Global Constraints
- Preserve tenant isolation and existing owner/MFA recovery requirements.
- Keep Render + Neon free deployment unchanged until CI passes.
- Bound inputs and output, no external requests by default, explicit unavailable states.
- No resume/interview preparation docs or private data in the public repository.

## Review Focus
- Cross-tenant incident ID: return 404, never another tenant's evidence.
- No incident or telemetry: explicit empty-state, never invented evidence.
- Repeated alerts on same server: bounded correlation, no grouping unrelated servers/simulations.
- Untrusted log content: no raw messages, instructions or executable actions in results.
- Missing model or invalid evidence: safe, readable unavailable state.

### Task 1 — Pure intelligence functions
**Files:** Create `workspace_intelligence.py`, `tests/test_workspace_intelligence.py`.

**Interfaces:** `correlate(incidents: list[dict]) -> list[dict]`; `investigate(incident: dict, samples: list[dict], logs: list[dict], model) -> dict`; `postmortem(incident: dict, findings: dict) -> dict`. Return JSON-compatible values; cap correlation to 200 incident rows, evidence to 50 samples and 30 log summaries. Sensitivity compares observed model score with one feature reset to an explicit reference, not SHAP.

- [ ] Write tests asserting same-source/same-title recent incidents correlate; different sources and simulation/live records do not; empty input gives empty groups; missing telemetry yields explicit unavailable; open incidents never report successful recovery; raw log messages are not emitted.
- [ ] Run `.venv-asgi\Scripts\python.exe -m unittest discover -s tests -p test_workspace_intelligence.py -v`, expect missing module failure.
- [ ] Implement bounded deterministic correlation and investigation with source references, model sensitivity, and factual postmortem.
- [ ] Rerun the unit tests; expect all pass.
- [ ] Include changes in staged release commit only after validation.

### Task 2 — Private API and workspace console
**Files:** Modify `workspace.py`, `static/workspace.html`, `static/workspace.js`, `tests/test_workspaces.py`, `workspace_acceptance.py`.

**Interfaces:** `GET /api/workspace/intelligence` returns correlated incidents; `GET /api/workspace/incidents/<ident>/investigation` returns findings and postmortem. Read-only endpoints available to authenticated workspace owners/operators/viewers. All records selected with the authenticated workspace ID; per-incident sample evidence matches its source and predates the incident where feasible. Aggregate log evidence is explicitly workspace-level, not server attribution. UI renders text with `textContent`.

- [ ] Extend two-workspace tests: unauthenticated 401, other workspace investigation 404, empty correlation empty, owner same-tenant response includes evidence and does not change incident status. Add acceptance assertion for new panel and investigation button/result.
- [ ] Run `.venv-asgi\Scripts\python.exe -m unittest discover -s tests -p test_workspaces.py -v`; expect missing endpoints fail.
- [ ] Register scoped GET handlers, wire correlation refresh and per-incident investigation to existing dashboard, preserve existing rights.
- [ ] Run both targeted tests and existing browser acceptance using disposable local accounts; verify cross-tenant and UI behavior.
- [ ] Include source and tests in release commit.

### Task 3 — Optional local narration and delivery
**Files:** Modify `workspace_intelligence.py`, `workspace.py`, `README.md`, targeted tests as required.

- [ ] Test disabled provider returns explicit deterministic result; provider timeout/unavailable falls back without secrets or commands; retrieval evidence is restricted to the selected workspace. Optional model output cannot change any recovery state.
- [ ] Connect existing bounded local `advisor.py` to selected sanitized evidence if configured, with no external endpoint. Keep deterministic default on Render. If implementation cannot safely bound inference, leave optional narration unavailable and document it rather than simulate it.
- [ ] Run full `.venv-asgi\Scripts\python.exe -m unittest discover -s tests -v`, JavaScript syntax check, browser acceptance; verify no regressions. Update README release and limitations.
- [ ] Push validated code to `release/v20-intelligence`; check CI and disposable PostgreSQL/staging results. Switch Render only after successful checks and verify login and workspace behavior. Preserve v19 as rollback target.

## Later milestones
Separate implementation plans for v21 infrastructure, v22 security, and v23 automation follow v20; no paid hosting or third-party subscriptions without explicit approval.
