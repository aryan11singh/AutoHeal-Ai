# Production readiness and operational runbook

## Scope

AutoHeal is an industry-oriented AIOps staging candidate, not an audited enterprise service. Local tests prove a bounded sandbox and owned-child recovery loop. They do not authorize automated changes to third-party processes, customer workloads or production infrastructure.

## Threat boundaries and controls

| Boundary | Risk | Current control | Outstanding gate |
|---|---|---|---|
| Dashboard/API to server | Spoofing, unauthorized writes | Scoped operator/viewer/collector roles, input cap, origin check | Enterprise identity/SSO, TLS, per-user audit, rate limiting |
| JSON log ingestion | Injection, excessive input, disclosure | Structured validation, aggregate storage, idempotency | Durable collector offsets, retention, sanitization policy |
| Database | Tampering, data loss, outage | Bound SQL values, transactions, readiness check, verified SQLite snapshot | PostgreSQL restore drill, encrypted off-host backup, access review |
| Model inference | False alarms, data drift | Distinct synthetic and measured lab evaluation, approval required | Real authorized telemetry, calibration and monitored service-specific outcomes |
| Repair boundary | Unexpected system changes | Owned-process scope, allowlisted actions, human approval, health verification | Authorized staging integrations and change-control approval |
| Optional LLM | Prompt injection and output confusion | Local informational advice only; no command authority | Independent adversarial evaluation |
| Software supply chain | Vulnerable dependencies | Install constraints, CI tests | Reproducible locked dependencies, vulnerability and container scans |

## Staging deployment acceptance

1. Use a PostgreSQL instance and a Docker-enabled non-production host. Configure separate private credentials as described in README. Never commit passwords, private logs or runtime databases.
2. Start the Compose monitoring stack. Check readiness at /healthz?ready=1 and liveness at /healthz; a 503 readiness response means do not route traffic to the app. Configure the orchestrator probe timeouts and alert on repeated failures.
3. Run python deployment_check.py --database PostgreSQL --monitoring from the authorized loopback host. It checks permissions, readiness, controlled process crash/restart, idempotency, scrape and dashboard. It refuses to disturb an already-active lab.
4. Review the GitHub Actions results. The deployment job creates a disposable PostgreSQL backup and restores it into a separate test database, comparing key row counts. This is not a production schedule.
5. For production, place the service behind an authorized TLS/identity gateway, configure role mapping, rate limits, logging retention, secret rotation, least-privilege access and alerts. Do not expose the lab port directly. The owned process lab requires a single worker because ownership is in memory.
6. Establish measurable SLOs with the operations team, including detection precision and recall, latency and error budgets, recovery time and data freshness. Validate with approved production-like workloads. A single local smoke test is not a capacity test.

## SQLite disaster recovery practice

Use an access-controlled directory, not a public source tree. On Windows the directory must permit atomic rename; on POSIX the filesystem must support hard links.

    python backup_database.py /path/to/autoheal.db /private/backup.db
    python backup_database.py /private/backup.db /private/restored.db

The backup utility uses the SQLite backup API, verifies integrity and required tables, and publishes only to a new path. The tests verify incident and audit preservation. Never overwrite or replace a live database with this utility. If restoration is needed, stop the service, retain the original database, point a staging app at restored.db and verify history and health. Promote only after operator approval. Process ownership is in memory and not restored from historical events.

For PostgreSQL, use the team's approved pg_dump/pg_restore procedure to restore into an isolated database; test business invariants and integrity before opening traffic. Define backup retention, encryption, off-host copies, recovery-point and recovery-time objectives, and repeat drills. No recovery-time objective is claimed from this local test.

## Release gates

| Gate | Evidence before production |
|---|---|
| Real telemetry and labels | Authorized data access, anonymization, time/service split, calibrated metrics |
| Infrastructure | Green PostgreSQL, Docker, monitoring and backup acceptance on target |
| Security | Independent review, dependency/container vulnerability scan, identity and TLS verification |
| Reliability | Load and soak testing under representative workloads, backup/restore objectives |
| Operational ownership | Approved service owner, on-call, incident response and rollback procedures |
| Public repository | User authentication, review of files and green CI; publishing source does not deploy it |

Stop promotion if any mandatory gate is missing. Document exception ownership, remediation and review deadline; a portfolio demonstration may remain local.

## Local validation

Run the complete unittest suite and JavaScript syntax check. The SQLite backup/restore and readiness failure tests use disposable databases. The optional PostgreSQL test skips when a test server is unavailable. The HTTP benchmark uses a temporary local Flask server, mixed read-only requests and a controlled child-process recovery; recorded latency is specific to this host and run, not enterprise throughput.

See datasets/http_load_report.json for the additional bounded local benchmark and docs/DEPLOYMENT_ACCEPTANCE.md for existing acceptance behavior.

## First remote deployment result

The deployment-acceptance job in https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/51638415426 passed. It exercised the actual Docker Compose installation with PostgreSQL, authenticated health/recovery/ingestion checks, Prometheus and Grafana, then restored a database dump into a disposable database and matched row counts. The unit job initially failed due to the PostgreSQL test DSN escaping; the fix is tracked separately. Target-specific staging/production acceptance, real telemetry, identity, TLS and independent security review remain mandatory.

## Browser and dependency assurance

The follow-up remote run (51638827658) confirmed 32/32 tests and both deployment jobs. v11 adds automated Chromium dashboard acceptance and a Python deployment dependency vulnerability gate. These are separate evidence from independent security review, browser accessibility testing, container OS scans, SSO and real production acceptance.

## v15 local validation boundary

The native FastAPI application and React build have been verified locally, including role-restricted signed-session tests, browser recovery workflow, and the temporal HDFS checkpoint. The local Windows runtime uses CPU-only PyTorch and an isolated Ollama model. Native container/Keycloak/PostgreSQL staging must still pass on the authorized disposable environment; a local SQLite test cannot substitute for those checks. A signed-session unit test is not an actual IdP exchange. Independent security review, a production target, authorized telemetry and organizational change control remain required.

## Additional native API security hardening

- Native FastAPI rejects duplicate JSON keys, nonfinite numbers, malformed or non-object JSON, invalid Unicode and nesting beyond 32 levels. Nonempty API request bodies must be uncompressed JSON; invalid or ambiguous Content-Length is refused. Existing 64 KiB limit is retained.
- Failed Basic authentication: ten attempts per direct peer within fifteen minutes, then temporarily reject credential attempts with 429/Retry-After. OIDC login/callback: twenty requests per minute per direct peer. Expensive inference/advice/LLM repair/forecast POSTs: thirty requests per minute per direct peer. Other authenticated reads and health checks remain available.
- Fixed windows and bounded in-memory tables are intentionally scoped to the single native worker. Behind the isolated reverse proxy, the peer is shared: this is an aggregate safety cap, not individual-account throttling. Deploy an authorized gateway/shared rate limiter and Keycloak brute-force policies for multi-user/multi-instance production. Never trust client-supplied forwarded identity headers.
- HTTPS responses have HSTS, explicit Permissions-Policy and cross-domain policy denial; authentication and API responses are non-cacheable. The TLS edge emits the authoritative HSTS header.
- The classic Flask deployment remains a compatibility fallback; these additional middleware protections apply to native ASGI. The rate-limit counters reset on process restart. No real infrastructure or customer data is accessed.

## Disposable staging reliability gate

The deployment acceptance workflow additionally runs `staging_reliability.py` on a uniquely named GitHub-hosted Compose project. It verifies the full row-content fingerprints of all seven application tables after restoring a PostgreSQL dump into a separate database, checks that database unavailability returns readiness HTTP 503 while liveness remains HTTP 200, restarts the database and application, compares persisted table contents, and issues 600 authenticated read requests with four concurrent clients. The script refuses local, self-hosted or mismatched project execution; it stops only the disposable CI database and app, with no active repair lab. The JSON artifact contains timings and booleans, not raw data or credentials. Results are measured per run; neither the drill nor the earlier local benchmark establishes a production SLA.

### High availability and disaster recovery boundary

Do not scale the stateful repair worker horizontally: process ownership, approvals in flight and local rate-limit counters are not durable distributed coordination. A production HA architecture needs a single fenced recovery executor, durable job/lease store, idempotency, shared rate limiting, redundant stateless API instances, managed PostgreSQL replication, independent backup copies with access-controlled encryption, and verified failover. Define organization-approved RPO/RTO, exercise restoration on an isolated target and measure end-to-end service recovery including DNS and TLS. The disposable single-node drill is recovery validation, not failover or zero-downtime evidence. Independent security review and authorized representative telemetry remain external release gates.
