# Technical report — AutoHeal AI

## Problem and objective

Operational failures increase downtime and engineer workload. AutoHeal demonstrates an AIOps workflow: telemetry collection, unsupervised anomaly detection, supervised short-horizon risk estimation, evidence-supported incident triage, operator-approved remediation and verifiable rollback. The target is an explainable, safe portfolio demo rather than an unbounded production repair agent.

## Components and decisions

- Flask/REST API: avoids frontend build/tooling overhead, keeps deployment inspectable.
- SQLite transactional state: incidents, service state, samples, aggregate logs and audit events. Separate database per test.
- Isolation Forest: appropriate for normal-only anomaly training. Scores below zero indicate anomaly under the model's fitted offset.
- MLP: consumes flattened six-step vector. A separate seeded synthetic generator creates evaluation windows. Inputs should be time-aligned; model does not infer cadence from timestamp.
- Rules for log triage: maps known warning/error patterns to evidence categories. Per-service P95 uses available numeric latencies only.
- Repair planner: each simulated failure maps to one specific configuration patch. The bounded mock-order handler rejects requests if worker, queue, dependency or route is unhealthy. Recovery is committed atomically only after successful validation; failure retains the initial state. No arbitrary command execution.
- Operator authentication: optional local, mandatory container startup. Cross-origin protections and restricted action allowlist. Production authentication and TLS are future infrastructure.

## Validation

Isolation Forest confusion matrix: TN 391, FP 9, FN 0, TP 200. Precision 0.957, recall 1.000, F1 0.978.
MLP confusion matrix: TN 413, FP 35, FN 42, TP 110. Precision 0.759, recall 0.724, F1 0.741.

Both matrices use independent synthetic tests; no production claims are warranted. The MLP misses a non-trivial proportion of defined next-sample threshold crossings and should not control unattended remediation. Real telemetry, calibration, chronological splits, service-specific SLOs and drift monitoring are needed.

## Demo acceptance checklist

- [ ] Load dashboard and inspect CPU/memory metrics.
- [ ] Simulate each fault: CPU, memory, latency, errors.
- [ ] Inspect proposal and unhealthy service status.
- [ ] Attempt recovery before approval: rejected.
- [ ] Approve; intentionally test rollback; service remains unhealthy.
- [ ] Recover; probe succeeds and incident resolves.
- [ ] Forecast stable and rising examples; compare scores.
- [ ] Analyze example JSONL logs and ingest an aggregate batch.
- [ ] Restart app; confirm persisted incidents, service state and batches.
- [ ] Enable operator authentication and confirm unauthenticated request is rejected.

Automated unit/integration tests cover the backend behaviors, collector parsing, validation and authentication. Visual UI acceptance and Docker deployment must be executed on a machine where localhost and Docker are available.

## v4 integrations

Optional PostgreSQL adapter uses a separate database, parameter binding and incident-row locking. Local LLM advice uses the fixed loopback Ollama API with bounded output and no authority to act. MLflow export validates model artifacts before logging synthetic metrics and model files. The default SQLite and advisor-contract tests pass; real PostgreSQL, Ollama, MLflow and Docker runtime checks require those services and remain pending.

## v5 operations hardening

Scoped roles, stored ingestion request identities and observation-only model monitoring were added. These contracts are tested in SQLite. Deployment acceptance still requires PostgreSQL CI, real log/telemetry connectors, production identity and TLS, measured load tests and authorized canary recovery integration.

## v6 measured validation

A real owned Python application child was launched, its actual PID and RSS sampled, health response measured, deliberately exited with code 42, then restarted only after approval. A new PID and successful health response were verified. Three controlled cycles produced 15 measured observations. The real loopback HTTP smoke benchmark returned 60 successful responses out of 60 with concurrency 4 (P95 203.21 ms in the recorded run). These are bounded local measurements, not production capacity or real-world ML training. Optional Prometheus/Grafana configuration, OpenTelemetry dependencies, LogHub CSV import, and Locust scenario were added; live external runtime validation remains pending.

## v7 measured lab classifier

144 observed probe timings were collected in 12 owned application sessions. A Logistic Regression model uses only log-transformed actual round-trip latency; the 40 ms artificial fault defines the label. Eight sessions trained the model (96 samples), four independent later sessions evaluated it (48 samples: 24 normal, 24 degraded). Held-out confusion matrix [[24,0],[0,24]], F1=1.0 under this controlled lab condition. Do not report this as real production accuracy or general failure detection: the delay is designed to be easily separable and workload diversity is limited. The CSV hash is stored in the non-executable JSON coefficient artifact.
