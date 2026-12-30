# AutoHeal AI

**Intelligent AIOps platform for anomaly detection, incident investigation and controlled software recovery.**

[![CI and staging](https://github.com/aryan11singh/AutoHeal-Ai/actions/workflows/tests.yml/badge.svg?branch=release/v23-enterprise-platform)](https://github.com/aryan11singh/AutoHeal-Ai/actions/workflows/tests.yml) ![Release](https://img.shields.io/badge/release-v23-2563eb) ![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688) ![React](https://img.shields.io/badge/frontend-React-149eca) ![PyTorch](https://img.shields.io/badge/ML-PyTorch-ee4c2c)

AutoHeal AI combines application telemetry, machine learning, deep learning, incident investigation and human-approved recovery. It helps operators detect abnormal behavior, inspect evidence, estimate next-sample failure risk and validate an isolated repair. AI output has no authority to execute arbitrary code or approve recovery.

**Release status:** v23 combined infrastructure, account security and controlled intelligence release. See the branch CI workflow for actual test status. This is not independent production certification.


## v21–v23 enterprise additions

- **v21 — Infrastructure:** bounded authenticated trace ingestion (per server), observed cross-service dependencies, latency/error summaries and in-app alerts; disposable single-replica Kubernetes staging with non-root containers and health probes. The OTLP JSON file adapter `trace_export.py` forwards selected span metadata only (hex trace/span IDs). It is not a full OTLP collector or Kubernetes production deployment.
- **v22 — Account security:** workspace owner/member TOTP MFA, one-time recovery codes (stored as hashes), password reset and session invalidation, owner-only server API key rotation. Recovery codes are shown only at generation; reset revokes all prior codes and requires MFA re-enrollment. Keep `AUTOHEAL_MFA_KEY` private and backed up. No email delivery is needed or implemented.
- **v23 — Controlled intelligence:** per-server remote recovery enable/cooldown policies (owner MFA required), private investigation JSON export, offline chronological candidate evaluation (`train_candidate.py`), and review-only GitHub draft PR helper (`github_repair_draft.py`). Candidates are never promoted automatically; PR creation requires an authorized existing branch, authenticated GitHub CLI and explicit execution. No production deployment or arbitrary remote code execution is implied.

New endpoints: `POST /api/workspace/traces` (server key), `GET /api/workspace/operations` (workspace session), `POST /api/workspace/security/recovery-codes` (MFA session), `GET/POST /workspace/recover-account` and `GET/POST /api/workspace/recovery/policy`. Server credentials are rotated from the workspace dashboard. Tests cover separate workspaces, old keys, MFA recovery and policy restrictions. External notification delivery, shared sessions/HA, real customer validation, managed Kubernetes and independent security audits remain deployment-specific.

## Features

| Capability | Implementation |
|---|---|
| Monitoring | CPU, memory, latency and error metrics; structured, idempotent log ingestion |
| Anomaly detection | Isolation Forest, LSTM autoencoder and historical HDFS event classifiers |
| Predictive analysis | MLP and XGBoost next-sample threshold-risk forecasts |
| Root-cause investigation | Evidence-based incident rules and advisory GNN service localization |
| Local AI assistant | Private Ollama Qwen model explains incidents and proposes bounded repair intents |
| Self-healing | AutoHeal-owned child-process crash/restart, health verification and approval gates |
| Code repair and rollback | Allowlisted AST guard generation, regression tests, human approval and controlled rollback checks |
| Operations | React console, native FastAPI, audit trail, SQLite/PostgreSQL, Prometheus/Grafana, optional MLflow |
| Security | Scoped roles, TLS, Keycloak OIDC, strict JSON validation, bounded throttling and dependency scanning |

## Web authentication

The Windows launcher enables the native web login at `http://127.0.0.1:5050/login`. Sign in as
`operator` using the password entered at startup, or create a read-only viewer account
at `/signup`. New users cannot grant themselves repair approval or execution rights.
The Windows loopback-only launcher permits operator and new signup passwords with at least 6 characters; the standard web mode requires 12+ and rejects shorter registered credentials. Short-password mode is not for production. Registered passwords use salted PBKDF2-HMAC-SHA256 (600,000 iterations).
Sessions expire after 30 minutes, are revoked on logout and do not survive server restarts.
The database includes viewer accounts; protect database backups as sensitive data.
HTTP is accepted only on loopback; other web access requires HTTPS.
API Basic Auth remains supported. Web accounts are opt-in (`AUTOHEAL_WEB_AUTH=1`)
and mutually exclusive with Keycloak SSO. For enterprise deployment prefer managed SSO
and gateway/shared abuse controls; local login does not provide email verification, email-based password recovery or multi-worker session sharing. Workspace owner and member TOTP MFA is opt-in; MFA-verified accounts can generate single-use offline recovery codes.
For a public demo deployment behind an HTTPS-terminating proxy (such as Render), set AUTOHEAL_WEB_AUTH=1, AUTOHEAL_TRUST_TLS_PROXY=1, and keep AUTOHEAL_LOCAL_SHORT_PASSWORD unset. Use a private 12+ character operator password and PostgreSQL. The root and React dashboard redirect to the login form; account creation grants viewer access to shared demo telemetry only. Do not ingest private production data into a public self-registration demo. Internal health probes do not require login. For public synthetic-data demos only, set AUTOHEAL_DEMO_SHORT_VIEWER_PASSWORD=1 to permit 6+ character self-registered viewer passwords. Operator and configured service credentials still require 12+ characters; leave this option unset for non-demo deployments.

## Private operator workspaces (opt-in)
Enable AUTOHEAL_WORKSPACE_REGISTRATION=1 with native web authentication and a private 12+ character configured operator password. On the login screen use Create operator workspace, choose a unique username, private workspace name and 12+ character password, then sign in using the new account. The legacy Create Account remains viewer-only. New workspace accounts cannot access the shared operations console.

Register up to 10 server records per demo workspace; copy the one-time API key securely. Download workspace_agent.py from the authenticated workspace, install psutil on the owned server, set AUTOHEAL_SERVER_KEY privately (or enter it when prompted) and run:

    python workspace_agent.py --cloud https://YOUR-SERVICE --probe http://127.0.0.1:8080/health --interval 60

The default agent collects local CPU/memory, probe latency and a rolling probe failure percentage, sends numeric metrics using HTTPS and rejects redirects. Optional v19 recovery is separately opt-in. Set the correct loopback health endpoint for your application. Each workspace has a private server list, telemetry, incidents and audit. Key hashes are stored, and keys can be revoked. Live observations are investigation-only. Simulations support approval, rollback testing and isolated recovery. Rolling retention: 1,000 samples, 500 audit events, up to 200 incident records. Each workspace has one owner and optional invited members. Email verification, shared production throttling, independent security review and external production validation remain future work. Use only authorized servers and non-sensitive demo telemetry on free hosting.

## v20 workspace intelligence

In a private operator workspace, select **Investigate** on an incident. The read-only report includes:

- Recent same-server telemetry (within 30 minutes), workspace-level aggregate log patterns (within one hour), and retrieved built-in troubleshooting runbooks. Context is advisory, not proven root cause. Raw log messages are neither retrieved nor sent to the advisor.
- Isolation Forest one-feature reference sensitivity using synthetic training centers: a change in its decision score after substituting one feature. This is **not SHAP**, calibrated probability, or causal proof.
- Related unresolved real-server alerts with matching titles within a ten-minute window. Correlation does not merge or change incidents.
- An observe/diagnose/recommend/validate investigation workflow and a factual postmortem. Verified resolution is limited to recorded successful isolated simulation recovery; remote jobs retain their separate recovery history.
- Optional retrieval-grounded local Ollama narration: set `AUTOHEAL_WORKSPACE_LLM=1` alongside the existing `AUTOHEAL_OLLAMA_MODEL` and permitted local/Compose endpoint. Only bounded numeric telemetry, allowlisted patterns and curated runbook guidance are passed to the advisor. Model output is untrusted read-only text and cannot approve or execute recovery. If disabled, unavailable or rate-limited, deterministic investigation still works.

The default free-hosted configuration requires no LLM, vector database, additional cloud service or new credentials. The feature is a bounded evidence workflow, not an autonomous agent with arbitrary tools. User-uploaded knowledge documents, true SHAP, external production validation, and continuous retraining are separate future work.

## v19 workspace recovery and team access (staged)

Workspace owners can generate one-time invitations and revoke active members. Viewers have read-only access; invited operators can simulate faults and analyze logs. Only owners can register/revoke server keys and approve remote recovery. Invitations expire in 15 minutes.

Configure a private Fernet key in AUTOHEAL_MFA_KEY (never commit it). Owners can enroll TOTP using a compatible authenticator app; enrollment requires the current password and valid code, then sign in again. Store the encryption key securely; key loss or rotation without migration prevents login to enrolled accounts. No self-service MFA recovery is implemented yet.

Remote recovery is OFF by default. Set AUTOHEAL_REMOTE_RECOVERY=1 only after staging validation and MFA setup. The owner must use an MFA-verified session to propose and approve an expiring restart. An outbound opt-in Linux agent claims the job once using its registered server key. Local Docker container IDs are immutable, preselected by the server administrator; containers must have com.autoheal.recovery=enabled and not be privileged. The agent uses only a local Docker socket and fixed restart/stop/start operations. Configure a private persistent journal. Docker socket access is privileged; run only on explicitly authorized isolated hosts and protect the journal and key.

    python workspace_agent.py --cloud https://YOUR-SERVICE --probe http://127.0.0.1:8080/health --recovery-container FULL_LOCAL_CONTAINER_ID --recovery-journal /private/autoheal-journal.db

Optional --rollback-container FULL_LOCAL_STANDBY_ID enables health-verified standby fallback when the restart fails. The administrator must configure matching health endpoint/networking and state compatibility. A failed or unknown result requires manual investigation; a lost claim is never retried automatically. Unknown and rolled-back jobs block further jobs for that server record until the administrator verifies the local service and re-enrolls. Revocation or disabling remote recovery prevents future claims, not an already-claimed operation. Stop the local agent to prevent future local execution. Agent outcomes are agent-reported, not independent attestation. Do not use on real workloads without security review. GitHub Actions disposable Docker acceptance exercises both restart and rollback; actual customer infrastructure remains unverified.

## Architecture

```mermaid
flowchart LR
    T[Telemetry and logs] --> A[FastAPI ingestion]
    A --> D[(SQLite or PostgreSQL)]
    A --> M[ML and DL analysis]
    M --> I[Incident investigation]
    Q[Private Ollama advisor] -. Advisory only .-> I
    I --> R[Allowlisted repair plan]
    R --> S[Isolated testing]
    S --> H{Human approval}
    H -->|Approved| E[Owned process or fixture recovery]
    H -->|Rejected| D
    E --> V[Health verification and rollback checks]
    V --> D
    D --> U[React operations console]
    A --> P[Prometheus and Grafana]
```

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite 7, CSS |
| Backend | Python, native FastAPI, Uvicorn; Flask compatibility path |
| ML/DL | PyTorch, scikit-learn, XGBoost, safetensors, local BERT encoder |
| AI assistant | Ollama, Qwen2.5 0.5B Instruct |
| Storage | SQLite, PostgreSQL |
| Infrastructure | Docker Compose, NGINX TLS, Keycloak, Prometheus, Grafana, GitHub Actions |

## Quick start — Windows

Prerequisites: Python 3.12 or 3.13, Node.js 22 with npm, and Git. Docker and Ollama are optional for the basic dashboard.

```powershell
git clone https://github.com/aryan11singh/AutoHeal-Ai.git
cd AutoHeal-Ai
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-asgi.txt
cd frontend
npm ci
npm run build
cd ..
.\start_local.ps1
```

Enter a private operator password of at least 6 characters when prompted for local-only use. The standard deployment still requires 12 or more characters. Do not expose the local short-password mode through a proxy or tunnel. Sign in as `operator` at **http://127.0.0.1:5050/react/**. The classic console is at `/` and the authenticated API schema is at `/openapi.json`. Configure distinct `AUTOHEAL_VIEWER_PASSWORD` and `AUTOHEAL_COLLECTOR_PASSWORD` environment variables for restricted roles when needed. Never commit credentials.

Enable the optional advanced CPU model workbench:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-advanced.txt
.\.venv\Scripts\python.exe -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu
.\start_local.ps1 -Advanced
```

For local LLM support, install the official Ollama portable Windows CLI under `.local-runtime/ollama/` and pull `qwen2.5:0.5b-instruct` into the project-local model directory `.local-runtime/ollama-models/` using the local service. Run `start_local.ps1 -Advanced -LLM`. Runtime files and model downloads are excluded from Git. The Compose overlay below is an alternative setup; no paid LLM API key is required.

## Docker staging deployment

Configure `POSTGRES_PASSWORD`, `AUTOHEAL_PASSWORD` and `AUTOHEAL_DATABASE_URL` privately (PostgreSQL URI with host `postgres` and matching URL-encoded password). Set distinct viewer/collector credentials as needed.

```bash
docker compose -f compose.yaml -f compose.asgi.yaml up --build -d
```

The application is exposed on loopback port 5050. Optional overlays:

| Overlay | Purpose |
|---|---|
| `compose.advanced.yaml` | CPU PyTorch and advanced checkpoint inference |
| `compose.llm.yaml` | Private Ollama service; pull model before using assistant |
| `compose.monitoring.yaml` | Prometheus/Grafana; requires private viewer password file and Grafana admin password |
| `compose.tls.yaml` | NGINX HTTPS; requires TLS certificate/key paths and removes direct app port exposure |
| `compose.sso.yaml` | Keycloak OIDC; requires trusted HTTPS issuer, registered client/callback and session secret |

Example with advanced inference and private LLM:

```bash
docker compose -f compose.yaml -f compose.asgi.yaml -f compose.advanced.yaml -f compose.llm.yaml up -d postgres ollama
docker compose -f compose.yaml -f compose.asgi.yaml -f compose.advanced.yaml -f compose.llm.yaml exec ollama ollama pull qwen2.5:0.5b-instruct
docker compose -f compose.yaml -f compose.asgi.yaml -f compose.advanced.yaml -f compose.llm.yaml up --build -d
```

Keep one app worker for ownership of isolated process/fixture state. See [deployment acceptance](docs/DEPLOYMENT_ACCEPTANCE.md) and [production readiness](docs/PRODUCTION_READINESS.md) before connecting external systems.

## Recovery workflow

1. Simulate an incident in the operations console. Inspect telemetry, model scores, root-cause evidence and recovery plan.
2. Start the Live Process Recovery Lab and inject a controlled crash or latency fault into the owned Python child service.
3. Approve a permitted recovery action. Unapproved recovery is rejected.
4. Restart and verify the isolated service; inspect health, state and audit events.
5. In the Source Code Repair Lab, choose a supported fixture, generate a guard, run regression tests, approve and apply the validated patch. LLM output is restricted to a repair intent, never arbitrary code or commands.

## AI/ML evaluation

These metrics come from held-out research or controlled lab benchmarks, **not measured production accuracy**. Models are advisory and cannot authorize recovery.

| Model | Evaluation source | Holdout | Result |
|---|---|---:|---:|
| Isolation Forest | Synthetic telemetry | 600 | F1 0.9780 |
| MLP forecast | Synthetic trajectories | 600 | F1 0.7410 |
| XGBoost forecast | Synthetic trajectories | 600 | F1 0.9703 |
| LSTM autoencoder | Synthetic fault windows | 400 | F1 0.9828 |
| GNN localization | Synthetic fixed service graph | 400 | Accuracy 0.9875 |
| Measured latency logistic regression | Controlled child-process faults | 48 | F1 1.0000 |
| HDFS event-only BERT | Historical labeled block sessions | 1,985 | F1 0.6379 |
| Temporal HDFS BERT candidate | Historical labeled block sessions | 1,985 | F1 0.6718 |
| BGL alert logistic regression | Historical system logs | 600 | F1 0.5484 |

The temporal candidate increased recall from 47.44% to 56.41% while precision decreased from 97.37% to 83.02%. Both checkpoints remain available. The historical HDFS sample has 104,815 log rows and 7,940 labeled block sessions. The BERT encoder uses bounded local PyTorch and safetensors without the former vulnerable Transformers dependency.

Reports: [Model registry](models/registry.json) · [Advanced metrics](models/advanced/advanced_model_report.json) · [Temporal candidate](models/bert-temporal/temporal_report.json) · [Measured latency](models/measured_latency.json) · [BGL benchmark](models/bgl_alert_report.json).

## Security

- Operator, read-only viewer and ingestion-only collector roles; optional Keycloak OIDC/PKCE and HTTPS.
- Native FastAPI rejects duplicate or malformed JSON, nonfinite numbers, invalid Unicode, excessive nesting and requests above 64 KiB.
- Native per-direct-peer rate limits: ten failed credential attempts per 15 minutes; twenty login/callback requests per minute; thirty expensive inference/advice/repair/forecast requests per minute. Blocked requests return HTTP 429 and Retry-After.
- HTTPS/HSTS, content-security policy, anti-framing, Permissions-Policy and no-store headers for protected responses.
- No arbitrary execution; approved fixture patches and recovery actions are tested and verified.
- Single-worker in-memory rate limits reset on restart. A multi-instance rollout requires an approved shared gateway limiter and identity-provider brute-force policy; behind the isolated proxy, the direct peer is shared.

## API overview

| Endpoint | Method | Purpose |
|---|---|---|
| `/healthz?ready=1` | GET | Application/database readiness |
| `/api/overview` | GET | Incidents, telemetry and audit |
| `/api/model/health` | GET | Observation drift status |
| `/api/analyze` | POST | Submit telemetry sample |
| `/api/forecast` | POST | Six-sample risk forecast |
| `/api/logs/ingest` | POST | Structured log ingestion |
| `/api/simulate` | POST | Controlled incident simulation |
| `/api/incidents/{id}/plan` | GET | Evidence and repair plan |
| `/api/incidents/{id}/approve` | POST | Operator approval |
| `/api/incidents/{id}/recover` | POST | Approved recovery |
| `/api/assistant` | POST | Read-only AI advice |
| `/api/advanced-inference/{kind}` | POST | Advisory checkpoint inference |
| `/api/code-repair/{action}` | POST | Fixture repair lab |
| `/api/process-lab/{action}` | POST | Owned process lab |
| `/metrics` | GET | Prometheus metrics |

## Testing and verification

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe native_load_acceptance.py
```

`verify_local.ps1` rebuilds React and runs dependency, unit, Chrome browser and load checks. `-RealModels` requires CPU checkpoint dependencies and a running local Ollama service.

| Verified check | Result |
|---|---|
| GitHub Actions on merged `main` | **8/8 passed** — [Run 52258134721](https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/52258134721) |
| Local regression | 60 passed, 1 PostgreSQL-only skip, zero failures |
| Security-specific tests | 6/6 passed |
| Local read load | 200 requests, concurrency 8, zero errors, p95 132.79 ms |
| Python and frontend dependency scans | No known vulnerabilities reported by the audited runs |

CI exercises disposable Docker/PostgreSQL deployment and restore, browser, TLS, Keycloak SSO, model training, real local Ollama and dependency advisories. Local load results do not establish a production SLA.

## Project structure

```text
AutoHeal-Ai/
├── frontend/                React console
├── static/                  Classic console
├── fastapi_app.py / asgi.py  Native API and deployment
├── app.py / storage.py       Shared operations and persistence
├── security_controls.py      Strict JSON and rate limiting
├── advisor.py                Private Ollama integration
├── code_repair_lab.py        Trusted fixture repair pipeline
├── process_lab.py            Owned-process recovery
├── advanced_ml.py            Advanced model training
├── local_bert.py             Local BERT encoder
├── models/                  Checkpoints and evaluation reports
├── datasets/                Safe aggregate and measured lab artifacts
├── deployment/              TLS/identity configuration
├── monitoring/              Prometheus/Grafana
├── docs/                    Engineering documentation
├── tests/                   Regression and security tests
└── .github/workflows/        Automated staging acceptance
```

## Documentation

- [Production readiness and runbook](docs/PRODUCTION_READINESS.md)
- [Deployment acceptance](docs/DEPLOYMENT_ACCEPTANCE.md)
- [Technical report — earlier design and research context](docs/TECHNICAL_REPORT.md)
- [v15 local validation](docs/V15_LOCAL_VALIDATION.md)
- [Preserved v15 release branch](https://github.com/aryan11singh/AutoHeal-Ai/tree/release/v15-enterprise)

**Production boundary:** real enterprise rollout requires organization-approved targets, authorized telemetry and labeled outcomes, calibrated alerts, representative load and soak testing, independent security review, backup/restore controls and change approval. Keep the recovery lab isolated; do not expose it directly to the public Internet. No real company service has been repaired by this project.
