# AutoHeal AI v8 â€” Industry-Oriented AIOps Portfolio Project

AutoHeal AI detects anomalous application telemetry, forecasts next-sample failure risk, triages structured logs, and demonstrates a controlled self-healing loop against an isolated mock application. It is a complete **local portfolio release**, not a validated production service.

## Quick start

```sh
python -m pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5050**. On Windows, `start.bat` launches the app after dependencies are installed. The server starts in local demo mode, listening only on loopback. No API keys, internet service or paid LLM required. Python 3.12+ recommended; development tested on 3.13.

To enable authentication before launching, set `AUTOHEAL_PASSWORD` in your shell to a private password of at least 12 characters. The browser prompts for an assigned username and password; `operator` has full sandbox permissions. Optional `viewer` and `collector` have restricted roles. Do not store a real password in source control. Basic authentication is intended for loopback or HTTPS-protected access only.

## Deployment acceptance (v8)

`deployment_check.py` runs explicit, authenticated local HTTP acceptance against an already-started test stack. It checks login, role restrictions, expected database backend, a controlled crash of an AutoHeal-owned process, approval-gated restart, metrics and ingestion idempotency. It refuses to start if a process lab is already active and stops only the child it started. Configure distinct operator/viewer/collector passwords in your shell, then run:

```sh
python deployment_check.py --database SQLite
# After the optional PostgreSQL + Prometheus + Grafana Compose stack is started:
python deployment_check.py --database PostgreSQL --monitoring
```

The GitHub Actions workflow now includes a disposable PostgreSQL service database integration test and a separate container deployment acceptance job: it generates ephemeral CI-only credentials, starts the four-service Compose stack, verifies actual scrape and dashboard availability, and cleans up its own test volumes. The first remote deployment acceptance job passed; see Remote CI evidence below. The local authenticated SQLite HTTP acceptance was executed successfully. The child process inherits only minimal environment values, not operator/database credentials.

## Measured telemetry ML (v7)

A third model, measured-lab latency Logistic Regression, learns from real request round-trip latency in isolated child process sessions rather than from generated metric arrays. The worker applies a bounded 40 ms artificial delay on an explicit operator action. Label 0 is a normal request and label 1 a request after controlled fault injection; the only model input is measured `log1p(probe_latency_ms)`. Each session starts a different worker; 8 sessions (96 measurements) train the model and 4 later sessions (48 measurements) are held out. No session identifiers, labels, process states or actions are model features. The recorded benchmark F1 is 1.0 because this is an easily separable, controlled fault. It is not evidence of 100% production accuracy. Scheduling jitter, noisy real workloads, gradual degradation, and novel faults may change accuracy.

Build the dataset and inert JSON coefficient artifact locally:

```sh
python train_measured.py --sessions 12 --per-class 6
```

The supplied `datasets/measured_latency.csv` records 144 actual probe measurements and `models/measured_latency.json` contains the fitted coefficient, intercept, held-out confusion matrix and SHA-256 of the training/evaluation CSV. Infer on current process latency through `/api/process-lab`; model report at `/api/process-lab/model`. Dashboard and Prometheus expose the measured score. The score is uncalibrated and informational, never an approval or trigger for recovery. Use the Live Process Recovery Lab's Inject latency degradation action, inspect the measured score, approve and restart; no production processes are touched.

## Live owned-process recovery (v6)

The Live Process Recovery Lab creates a real Python child application under AutoHeal's ownership. It accepts only a bounded mock-order health request, a deliberate self-crash command, or a graceful stop. AutoHeal sends a health probe over a private pipe, records the PID, real RSS and round-trip latency, detects exit code 42 on controlled failure, requires operator approval and starts a new child. Only the child created by this application is affected; no external PID or shell command is accepted. A single server worker is required because process ownership is in memory. The supervisor closes its owned process on normal shutdown; pipe EOF exits the worker. Process event records are persistent, but process ownership is not reconstructed across restarts.

Use the dashboard controls in order: Start worker, Inject crash, Approve restart, Restart and verify, Stop worker. Alternatively:

```sh
python capture_telemetry.py --cycles 3
python http_smoke.py --requests 60 --concurrency 4
```

`datasets/process_lab_observed.csv` contains 15 measured events from three actual controlled child-process recovery cycles. `datasets/http_smoke_report.json` records a real loopback HTTP benchmark: 60/60 success, concurrency 4, mixed read-only API requests; process crash/restart separately verified over HTTP. This is local lab evidence, not a production dataset, capacity claim or new ML training set. The original Isolation Forest and MLP benchmarks remain synthetic; v7 adds the separate measured-lab classifier.

## Monitoring stack (optional)

`/metrics` exposes Prometheus-format gauges for owned child health, RSS, observed probe latency, incident counts and aggregate log batches. For authenticated local collection configure the viewer password.

The optional Compose overlay provisions Prometheus and a Grafana operations dashboard. Set `AUTOHEAL_VIEWER_PASSWORD`, set `PROMETHEUS_VIEWER_PASSWORD_FILE` to a private file containing exactly the same password (outside the repository), and set `GRAFANA_ADMIN_PASSWORD`. After configuring the PostgreSQL/operator environment from the v4 instructions, run:

```sh
docker compose -f compose.yaml -f compose.monitoring.yaml up --build
```

Prometheus is loopback-bound at 9090 and Grafana at 3000. Grafana connects to Prometheus internally. The dashboard is provisioned automatically; the container stack passed remote CI deployment acceptance. Review and pin updated image versions before production.

For optional OpenTelemetry traces, install `requirements-otel.txt` and explicitly run the app with the local console trace exporter:

```sh
python -m pip install -r requirements-otel.txt
opentelemetry-instrument --traces_exporter console --metrics_exporter none --logs_exporter none python app.py
```

Configure OTLP only with a destination you are authorized to send tracing data to. Do not capture credentials or request bodies. This optional instrumentation has not been live-tested here. See https://opentelemetry.io/docs/languages/python/distro/ .

Optional Locust read-only scenario: `python -m pip install -r requirements-loadtest.txt`, then `locust -f locustfile.py --host=http://127.0.0.1:5050`. Select modest load on a server you own. Locust runtime was not available here; the included `http_smoke.py` was executed.

## Real structured application log import

LogHub (https://github.com/logpai/loghub) provides system logs for academic/research use, including HDFS and BGL. Acquire a structured CSV according to its terms; do not include private or unsanitized sensitive logs in the repository. Import pre-parsed CSV with Level, Content and optional Component fields:

```sh
python loghub_import.py path/to/structured.csv --limit 2000
python loghub_import.py path/to/structured.csv --limit 2000 --ingest
```

The first command validates/triages locally; the second sends aggregate-analysis inputs to the local AutoHeal service. The importer has a row-mapping test but no external LogHub dataset was downloaded or used for model evaluation. It does not handle raw unparsed log files or anomaly ground-truth label alignment.

## Production-oriented hardening (v5)

- Optional operator/viewer/collector roles enforced server-side. Set `AUTOHEAL_PASSWORD`, `AUTOHEAL_VIEWER_PASSWORD`, and `AUTOHEAL_COLLECTOR_PASSWORD` to distinct private passwords of at least 12 characters. The operator can investigate and approve sandbox recovery; viewer has GET-only access; collector can only POST log ingestion. Use the matching username for HTTP Basic authentication. The user-facing demo stays loopback-only; deployment requires TLS and a real identity solution.
- Idempotent log ingestion: supply `Idempotency-Key` (1-100 safe characters). Repeating the same key and payload returns the existing batch; reusing a key with changed payload returns 409. The service stores a request digest and batch identity, not raw logs. The collector retries transient connection/5xx failures up to three times with the same key per batch. Restart and rotation offsets are not durable yet.
- Model monitoring: `/api/model/health` examines up to 100 observation samples, excluding simulations and recoveries. It requires at least 20 observations and reports high anomaly rate or median shifts of at least 3 baseline standard deviations. This is a heuristic investigation signal, not ground-truth accuracy or proven distribution drift.

## Optional enterprise integrations (v4)

The default local SQLite release still works without additional services. The PostgreSQL adapter, local LLM advisor and MLflow export are optional and do not consume the ChatGPT allowance. Their live external-service tests require installed runtimes.

### PostgreSQL configuration

Install the optional driver: `python -m pip install -r requirements-postgres.txt`. Set `AUTOHEAL_DATABASE_URL` to a PostgreSQL connection URI such as `postgresql://autoheal:<URL-encoded-password>@127.0.0.1:5432/autoheal`. The app will initialize its tables and uses row-level locking for incident transitions. For Compose, set `POSTGRES_PASSWORD`, `AUTOHEAL_PASSWORD`, and `AUTOHEAL_DATABASE_URL` (host `postgres`, not 127.0.0.1) privately; run `docker compose up --build`. Only the app port is published on loopback. Use a fresh PostgreSQL database; data is not automatically migrated from SQLite.

### Local LLM advice

Install Ollama separately and obtain a local model suitable for your hardware. Set `AUTOHEAL_OLLAMA_MODEL` to the exact installed model name, ensure Ollama is serving locally on port 11434, then restart the desktop app. Click AI advice on a sandbox incident. The optional advisor passes only generated metric evidence and the allowlisted plan to the local model; it never executes generated text, approves repairs or sends raw logs. No paid API key is required. Keep it disabled if the runtime is unavailable. This loopback adapter is intended for desktop use; a separate container requires deliberate networking configuration.

### MLflow tracking

`python -m pip install -r requirements-mlflow.txt` installs the optional tracker. Export using `python mlflow_export.py --tracking-uri <your-tracking-uri>` after `python train.py`. The script verifies artifact hashes, then logs synthetic benchmark metrics, model artifacts, and registry metadata using MLflow. Only invoke with a trusted tracking destination.

## One-command seeded demo

Run `python demo.py` for a deterministic console report, or `python demo.py --serve` for a seeded dashboard at http://127.0.0.1:5050. It uses a temporary database independent of normal project data. Four synthetic incidents are injected, one is recovered after approval and a deliberate rollback test, three logs are ingested, and stable/rising risk estimates are compared. The temporary state is removed when the demo exits.

## Five-minute demo

1. Open the dashboard; live CPU and memory show the machine running the app.
2. In Simulation Lab, select a fault and click **Run simulation**. Isolation Forest flags abnormal metrics and creates a corresponding isolated service instance.
3. Select **Plan** to inspect its evidence, allowlisted patch and health verification steps. Approve the plan.
4. Click **Test rollback** to force a failed validation. The previous state is retained and the audit trail records the rollback. Click **Recover** to apply the correct patch; a real bounded in-process mock-order probe now succeeds.
5. In Failure Risk Forecast, choose stable or rising example, then Estimate risk. Submit your own six regularly spaced metric samples if available.
6. In Log Intelligence, load example logs, analyze them, and save an aggregate batch. View incoming batches. No raw log messages are retained or echoed.

## Architecture

```mermaid
flowchart LR
  A[Host metrics / API / log collector] --> B[Flask REST API]
  B --> C[Isolation Forest anomaly detection]
  B --> D[MLP next-sample risk]
  B --> E[Structured log triage]
  C --> F[Incident and rule-based repair plan]
  F --> G[Operator approval]
  G --> H[Isolated service patch & probe]
  H --> I[Rollback or resolve]
  C & D & E & I --> J[SQLite metadata and audit]
  J --> K[Responsive dashboard]
```

## AI/ML and model registry

| Model | Inputs | Training / test | Synthetic F1 |
|---|---|---:|---:|
| Isolation Forest (100 trees) | CPU %, memory %, latency ms, error rate % | 1,800 / 600 | 0.978 |
| MLP (32, 16 hidden units) | Six chronological four-feature readings | 2,400 / 600 | 0.741 |

The anomaly model sees normal synthetic training data. Its held-out evaluation has 400 normal and 200 anomalous observations. The MLP learns on separately generated windows and predicts whether the next reading exceeds a defined threshold: CPU 85%, memory 85%, latency 900 ms or error rate 5%. Risk scores are uncalibrated; threshold-based labels and synthetic traces are not real outage measurements.

`models/registry.json` records the versions, evaluation, scikit-learn version and SHA-256 of the accompanying trained joblib files. Regenerate with `python train.py`. Only load trusted artifacts with compatible library versions; joblib files can execute code when loaded. The app fits the models once per process from deterministic code rather than loading untrusted files.

## Structured log collector

```sh
python collector.py examples/application.jsonl
python collector.py path/to/your/application.jsonl --follow
```

The collector reads a user-selected JSON Lines file and sends batches only to `127.0.0.1:5050`. If authentication is enabled, prefer the scoped `AUTOHEAL_COLLECTOR_PASSWORD`; otherwise set the same `AUTOHEAL_PASSWORD` in its environment. It never prints raw messages or credentials; invalid records are counted. It retries transient delivery failures with a stable per-batch idempotency key and stops after repeated failure. It does not support log rotation, durable offsets or durable deduplication across process restarts, so restart may reprocess previous lines. The service stores only aggregate summaries, including service names, counts, error rate and P95 latency; sanitize confidential identifiers before collection.

## API reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/healthz` | Public liveness only |
| GET | `/api/overview` | Local metrics, incidents, model metadata, samples and audit |
| POST | `/api/analyze` | `cpu`, `memory`, `latency`, `errors` numeric metric vector |
| GET | `/api/forecast/model` | Forecast evaluation |
| POST | `/api/forecast` | `samples`: exactly 6 ordered metric vectors |
| POST | `/api/logs` | `entries`: up to 200 logs with service, level, message, optional latency_ms |
| POST | `/api/logs/ingest` | Analyze and persist an aggregate batch |
| GET | `/api/logs/batches` | Recent aggregate batches |
| POST | `/api/simulate` | `scenario`: cpu, memory, latency or errors |
| GET | `/api/incidents/{id}/plan` | Evidence and allowlisted repair plan |
| GET | `/api/lab/{id}` | Actual in-process sandbox probe (503 unhealthy / 200 healthy) |
| POST | `/api/incidents/{id}/approve` | Approve an open sandbox incident |
| POST | `/api/incidents/{id}/rollback-test` | Deliberate validation failure, state retained |
| POST | `/api/incidents/{id}/recover` | Apply and validate an approved sandbox repair |

## Test and deploy

```sh
python -m unittest discover -s tests -v
node --check static/app.js
python train.py
```

GitHub Actions runs Python 3.12 tests and a disposable authenticated PostgreSQL/Prometheus/Grafana Compose acceptance job on push. The source is published at https://github.com/aryan11singh/AutoHeal-Ai. See the Actions history for current job results.

Dockerfile is included (Gunicorn, non-root process, health check, persistent data). Build and run on a machine where Docker is installed:

```sh
docker build -t autoheal-ai:8.0 .
# Set AUTOHEAL_PASSWORD privately in your shell before running this command.
docker run --rm -p 127.0.0.1:5050:5050 -e AUTOHEAL_PASSWORD -v autoheal-data:/data autoheal-ai:8.0
```

The container requires a password; no password is embedded. The port mapping is loopback-only. Docker is unavailable in the local authoring environment; the remote CI container deployment acceptance passed. A production deployment also requires TLS, a proper identity provider, rate limits, reliable collectors, retention, backups, real data evaluation, load/security testing and operational approval policies. Do not expose this lab directly to the public internet.

## Project scope and limitations

- Mock recovery changes isolated mock state. V6 also starts, probes, intentionally crashes and restarts only an AutoHeal-owned application child process. It never runs arbitrary shell commands, touches unrelated host processes or edits production software. The mock service probe is executed against that state, not a production service. Post-recovery telemetry is synthetic and labeled accordingly.
- Repair planner selects deterministic allowlisted patches using ML-triggered incidents and probe evidence; not an unrestricted autonomous agent. Optional local LLM advice is informational only. Structured log pattern analysis is heuristic, not proven root-cause inference.
- SQLite remains the validated local default. Optional PostgreSQL, MLflow and local LLM adapters are included; PostgreSQL passed disposable remote deployment acceptance; MLflow and Ollama runtime validation remain pending. Data migration from SQLite, production OpenTelemetry connectors and multi-user RBAC require deployment infrastructure and separate validation.
- Authentication uses three configurable HTTP Basic roles; no enterprise SSO, identity lifecycle or individual accounts. Cross-origin POST protection and security headers are baseline mitigations only.
- Automated API and service-function tests pass. Browser-based end-to-end render verification has not been completed because the in-app browser could not reach localhost.

See `docs/TECHNICAL_REPORT.md` for a demonstration and verification checklist. Never claim validated production performance from synthetic model scores.


## Operational readiness (v10)

- GET /healthz is the liveness probe; GET /healthz?ready=1 additionally verifies a database connection and returns a generic 503 when unavailable. Docker and deployment acceptance use the readiness variant. It does not disclose connection details.
- SQLite backup and restore-to-new-file: run `python backup_database.py autoheal.db backup.db`, then `python backup_database.py backup.db restored.db`. Use a private directory on a supported filesystem. The snapshot is checked for integrity and required tables before publication; existing paths are never overwritten. Restore into a fresh file; stop the app before switching its database settings. Encrypt and retain backups according to organizational policy.
- The disposable CI stack includes a PostgreSQL dump/restore drill with row-count comparison. The first remote deployment acceptance job passed, including the restore drill; see evidence below. See [production readiness runbook](docs/PRODUCTION_READINESS.md) for the deployment gates and outstanding work.

### Remote CI evidence

The deployment-acceptance job in [first GitHub Actions run](https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/51638415426) passed: PostgreSQL database, readiness, scoped authorization, controlled child-process recovery, idempotent ingestion, Prometheus scraping, Grafana dashboard and PostgreSQL dump/restore row-count comparison. The separate unit job exposed a PostgreSQL test URL encoding issue; the regression fix uses percent-encoded spaces for libpq. The follow-up [CI run](https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/51638827658) passed both jobs and all 32 tests, including the PostgreSQL test. These results validate a disposable CI stack, not production workloads or enterprise security compliance.

### Browser and dependency assurance (v11)

The workflow adds a real headless Chromium acceptance job using a disposable local SQLite database and temporary role credentials. It exercises the dashboard, simulation plan/approval/rollback/recovery, forecast, log analysis, controlled real worker restart, persistence, viewer permissions and mobile layout overflow. Run locally after installing the optional browser dependency:

    python -m pip install -r requirements.txt -r requirements-browser.txt
    python -m playwright install chromium
    python browser_acceptance.py

A separate dependency-security job uses pip-audit against requirements-deploy.txt, the same manifest used in Docker (including PostgreSQL and Gunicorn). It checks known package advisories for the resolved dependency set, not an independent penetration test or a container OS vulnerability scan. Unpinned transitive resolution may change; production release requires an approved lockfile and image scan.

### Real system-log research benchmark (v11)

The public LogHub Blue Gene/L (BGL) sample contains genuine historical supercomputer logs with alert labels. An offline, class-balanced Logistic Regression benchmark uses 2,000 records: the oldest 1,400 train, the latest 600 evaluate. Only categorical type, component and severity plus aggregate counts by label/split are distributed; raw messages, node IDs and timestamps are not included.

| Method | Precision | Recall | F1 | False positives |
|---|---:|---:|---:|---:|
| Logistic Regression | 0.378 | 1.000 | 0.548 | 56 |
| Non-INFO severity baseline | 0.286 | 1.000 | 0.444 | 85 |

The measured improvement is on this particular chronological holdout only. Alert labels are correlated with severity, and the 34 holdout alerts are a small sample. This is same-record alert detection, not future failure prediction, not production-wide accuracy, and the classifier does not authorize remediation.

Reproduce: `python bgl_benchmark.py`. Report: `models/bgl_alert_report.json`; privacy-minimized source counts: `datasets/bgl_alert_counts.json`. Source: [LogHub BGL](https://github.com/logpai/loghub/tree/master/BGL), BGL_2k.log_structured.csv, source blob 8ed3a917564276091890ba6f323e5284b09f0227. Research attribution: Adam J. Oliner and Jon Stearley, What Supercomputers Say: A Study of Five System Logs (DSN 2007); Jieming Zhu et al., Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics (ISSRE 2023). This public research benchmark does not substitute for authorized telemetry of the intended deployment.

## HTTPS staging overlay (v12)

The optional Compose TLS overlay removes the backend's published port and exposes only the loopback HTTPS reverse proxy at https://127.0.0.1:8443. Provide an appropriate certificate and key from a private directory via AUTOHEAL_TLS_CERT_FILE and AUTOHEAL_TLS_KEY_FILE (never commit keys). Configure the standard PostgreSQL/operator/viewer/collector environment variables, then:

    docker compose -f compose.yaml -f compose.tls.yaml up --build
    python tls_acceptance.py

The acceptance script verifies certificates against the specified trust file, checks authentication, authorization, cross-origin write blocking, request size limits, security headers and ingestion idempotency, then performs 200 bounded concurrent read requests. The CI stack generates a disposable localhost certificate; real deployment requires the organization's trusted certificate, reviewed networking and identity configuration. Do not enable AUTOHEAL_TRUST_TLS_PROXY on a directly reachable backend. Gunicorn trusts only the single proxy's scheme header, not forwarded host, address or identity.

## Keycloak SSO (staging integration)

The optional Keycloak mode uses OIDC authorization code + PKCE, signature/issuer/audience/nonce validation through Authlib, a secure ten-minute local session and explicit client role mapping. Configure Keycloak realm roles autoheal-operator and autoheal-viewer and an ID-token mapper called autoheal_roles. Unknown roles fail closed; Basic human operator/viewer authentication is not accepted when SSO is enabled. A scoped collector may still ingest using its distinct service credential. The app stores no access/refresh tokens in its cookie. The sign-out button ends only the AutoHeal session, not the global Keycloak session; immediate session revocation and organization-wide logout must be designed with the actual identity team.

Use an HTTPS Keycloak issuer reachable from the application container, a confidential client with standard flow and S256 PKCE, exact callback URI, private client secret and a random session signing secret. The TLS and SSO overlays are optional:

    docker compose -f compose.yaml -f compose.tls.yaml -f compose.sso.yaml up --build

The overlay reads AUTOHEAL_OIDC_ISSUER, AUTOHEAL_OIDC_CLIENT_ID, AUTOHEAL_OIDC_CLIENT_SECRET, AUTOHEAL_OIDC_CALLBACK and AUTOHEAL_SESSION_SECRET from the environment, never source. The CI job launches actual disposable Keycloak with an ephemeral realm, role accounts and TLS certificate, exercising browser sign-in and role denial. Keycloak start-dev is for disposable testing, not production; production needs a hardened persistent Keycloak deployment, proper certificate and DNS, MFA, provisioning, revocation and audit governance.

## Advanced ML research pipeline (v13)

The optional CPU training job implements four additional models and saves checkpoints and evaluation reports as the Actions artifact advanced-ml-models. Install requirements-advanced.txt plus PyTorch CPU from the official wheel index and run:

    python advanced_ml.py --hdfs-logs /private/HDFS_100k.log_structured.csv --hdfs-labels /private/anomaly_label.csv

The CI runner obtains the freely available research sample and block labels from [Loglizer HDFS](https://github.com/logpai/loglizer/tree/master/data/HDFS). Raw logs, block identifiers and addresses are not included in artifacts. It groups event IDs into disjoint block sessions, uses a training-only vocabulary, and trains a small BERT architecture from scratch on actual block-level anomaly labels. It is not a pretrained NLP model or a prediction of future failures. Reference: Wei Xu et al., Detecting Large-Scale System Problems by Mining Console Logs (SOSP 2009); Jieming Zhu et al., Loghub (ISSRE 2023).

XGBoost predicts next-sample threshold crossings on synthetic telemetry; LSTM autoencoder learns normalized normal windows and calibrates a reconstruction threshold on separate normal samples; a two-layer graph neural network ranks the root node in a synthetic service dependency network. These three experiments are controlled benchmarks, not target-company performance. No model can authorize a repair. Code and data plumbing are present; the latest advanced-model-training job establishes actual training metrics and downloadable model artifacts.

## Bounded source-code repair laboratory (v13)

A new dashboard panel demonstrates actual source transformations on two developer-authored Python fixtures (division by zero and a null attribute error). It generates an AST guard and unified diff; tests run in a fresh isolated temporary fixture directory with a fixed subprocess and timeout. The original fixture must fail and the candidate must pass before human approval. A forced validation failure retains the old source; successful approved application replaces only the in-memory fixture source. No external code, arbitrary path, command or raw LLM output is accepted. The lab's state is ephemeral, in a single server worker. This is real source patch generation and verification within a bounded lab, not general autonomous LLM code repair or deployment to a real service.

### Verified advanced model results

| Model | Held-out size | Result | Data |
|---|---:|---|---|
| XGBoost | 600 | F1 0.9703 | Synthetic |
| LSTM autoencoder | 400 | F1 0.9828 | Synthetic |
| Graph neural network | 400 | Accuracy 0.9875 | Synthetic |
| BERT | 1,985 | F1 0.6379; recall 0.4744 | Historical HDFS |

The BERT evaluation used 104,815 historical log rows and 7,940 labeled block sessions; it missed 41 of 78 test anomalies, so it is not suitable as a sole production detector. The [training run](https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/51643382308) provides reproducible evidence. The authenticated dashboard exposes the offline report; advanced research models are not part of live decision-making.


## v14 local AI assistant and checkpoint inference

Free, self-hosted Ollama integration: configure the normal Compose database and role credentials, then:

    docker compose -f compose.yaml -f compose.llm.yaml up -d ollama postgres
    docker compose -f compose.yaml -f compose.llm.yaml exec ollama ollama pull qwen2.5:0.5b-instruct
    docker compose -f compose.yaml -f compose.llm.yaml up --build -d

The dashboard assistant offers overview, incident and source-patch explanation. It sends bounded numeric observations and allowlisted fixture details to the private model, never raw log messages, and has no tools or state-changing privileges. Treat all text as untrusted suggestions. Model is optional; disabled or unavailable requests fail closed. The CPU-friendly Qwen model is downloaded separately, not bundled. The staging overlay uses the official Ollama image; pin a reviewed digest and model version for deployment. References: https://docs.ollama.com/docker and https://ollama.com/library/qwen2.5.

Enable actual advanced checkpoint inference:

    docker compose -f compose.yaml -f compose.advanced.yaml up --build -d

The four checkpoints are verified against SHA-256 manifest before loading. The XGBoost score is also returned by the existing forecast API when enabled. The model workbench supports explicit raw six-sample XGBoost metrics, normalized LSTM windows, fixed-topology normalized GNN features, and structured HDFS event IDs. Results are advisory-only. Synthetic training does not establish production accuracy, and BERT remains limited by recall. No optional ML or LLM result can approve a recovery.

The Flask backend and classic UI remain a compatibility path. See the v15 section for the native FastAPI/React migration. General-purpose repository repair and target-environment validation remain distinct work.

### Recall-oriented HDFS candidate experiment

The optional experiment in bert_recall_experiment.py keeps the original outer holdout separate, splits the original training partition into train and validation, tunes epoch and anomaly threshold only on validation with a precision floor, then evaluates the held-out test data once. Candidate weights and metrics are uploaded separately, and do not replace the published baseline automatically.

The optional local AI patch button asks the LLM to classify the repair intent into one of two structured guard types. A trusted local AST generator inserts that guard into the developer-owned fixture; the resulting candidate is compared to the exact known-good AST and rejected if it differs. Only the locally generated canonical fixture source is executed in tests. Approval and validation remain mandatory; this is intentionally not arbitrary external repository repair.

Verified recall experiment: on the original 1,985 held-out block sessions, the candidate had precision 0.9737, recall 0.4744, F1 0.6379, identical to v13. No improvement was established, so the baseline remains active. See https://github.com/aryan11singh/AutoHeal-Ai/actions/runs/51801495468 .


## Native FastAPI + React (v15 local migration)

The same domain operations are registered directly with Flask or the native FastAPI router; the ASGI application does not proxy to Flask. Native authentication, body limits, security headers, scope-restricted collector credentials and optional Keycloak session integration are preserved. The React console is served at /react/; the classic console remains at / for compatibility. The native API schema is available at /openapi.json for authenticated users.

Local setup on Windows (project-isolated CPU inference and private LLM):

    python -m venv --system-site-packages .venv
    .venv/Scripts/python.exe -m pip install -r requirements.txt -r requirements-asgi.txt -r requirements-advanced.txt -r requirements-browser.txt
    .venv/Scripts/python.exe -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu
    cd frontend
    npm ci
    npm run build

Install official Ollama portable Windows CLI under .local-runtime/ollama and pull qwen2.5:0.5b-instruct with the local service running. Use start_local.ps1 with -Advanced and -LLM to enable optional inference. Runtime, downloaded raw public research logs, credentials and node_modules are ignored by both Git and Docker.

Production-style native overlay (requires Docker):

    docker compose -f compose.yaml -f compose.asgi.yaml up --build -d

Combine with compose.advanced.yaml, compose.llm.yaml, compose.monitoring.yaml, compose.tls.yaml and compose.sso.yaml as needed. Keep one app worker while the owned process/fixture lab state remains in-memory. The native container uses a multi-stage React build and Uvicorn with default forwarded-header processing disabled; the isolated TLS overlay enables only the trusted scheme adapter. The previously validated Flask container remains an explicit compatibility fallback.

### Temporal HDFS BERT candidate (v15)

The separately versioned checkpoint uses structured event IDs and relative inter-event gap buckets. On the same 1,985 held-out historical HDFS sessions, recall improved from 0.4744 to 0.5641 (44/78 anomalies detected), F1 from 0.6379 to 0.6718, while precision fell from 0.9737 to 0.8302. The threshold (0.98) was selected on validation data only. The baseline is retained; neither detector is suitable as a sole production gate. The candidate is available as `bert-temporal` in the model workbench and is advisory only. Use event/gap pairs like `[{"event":"E5","gap":"start"},{"event":"E10","gap":"1"}]`; buckets 0–8 correspond to searchsorted cutoffs [0,1,3,10,30,120,600,3600] seconds, with start/backward for missing or reversed timing. No raw logs, identifiers or absolute timestamps are shipped. See `models/bert-temporal/temporal_report.json`.

### BERT dependency hardening

The release security audit flagged the former Transformers 4.x dependency. The fixed AutoHeal event-classifier architecture now runs using a bounded local PyTorch encoder and strictly loaded safetensors. No hub access or generic model loader is used. The original trained checkpoints and published historical metrics are preserved; regression tests compare both checkpoint logits to frozen reference outputs, and exercise training and checkpoint save/reload. Newly trained research artifacts are separate experiments.

### Native security hardening

The FastAPI transport additionally rejects ambiguous or malformed JSON, limits repeated failed credentials and expensive POST operations, and applies HTTPS/HSTS and Permissions-Policy headers. This is bounded single-worker protection, not a shared multi-node limiter; see `docs/PRODUCTION_READINESS.md` for rate windows and production gateway requirements.
