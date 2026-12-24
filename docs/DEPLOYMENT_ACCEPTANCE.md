# Deployment acceptance checklist

## Portfolio release (validated locally)

- [x] ML anomaly detection and forecast trained with reproducible synthetic splits.
- [x] Persistent incidents, audit, aggregate logs and model artifacts.
- [x] Isolated service probe, approval, recovery and rollback.
- [x] Viewer/operator/collector authorization tested.
- [x] Same-key ingestion deduplication and conflicting payload protection tested.
- [x] Model monitoring excludes simulation data.
- [x] One-command seeded demo and test suite.
- [x] Actual authenticated local deployment acceptance: role restrictions, crash/recovery, metrics, idempotent log ingestion.
- [x] Remote CI full-stack deployment acceptance passed, including PostgreSQL restore drill (see run 51638415426).
- [x] Actual owned application child crash, approval-gated restart, fresh PID and successful probe.
- [x] 15 measured child events and bounded actual loopback HTTP benchmark (60/60).
- [x] 144 observed probe measurements; independent session holdout for measured controlled-latency classifier.
- [x] Prometheus-format metrics and optional Grafana/Prometheus Compose configuration.
- [x] Docker, PostgreSQL, CI, optional local LLM/MLflow configuration included.

## Production acceptance (requires authorized environment)

- [ ] Verify the latest complete GitHub Actions run and repeat acceptance on the authorized target environment.
- [ ] Configure HTTPS, organization identity provider, account provisioning and audit policy.
- [ ] Connect approved real telemetry sources; calibrate models on chronological holdout with labeled outcomes and evaluate false negatives and alert fatigue.
- [ ] Implement durable collection offsets, rotation, retries and monitoring for service-level objectives.
- [ ] Establish database backup/restore, retention, disaster recovery, capacity and load tests.
- [ ] Define named service-specific safe recovery adapters with scoped credentials, protected approvals, canary validation, and tested rollback. No credentials or real targets supplied with this project.
- [ ] Run penetration/security review, runtime browser tests, and organizational acceptance testing.
- [ ] Validate actual recovery on non-production services before enabling narrowly scoped production changes.

Do not expose the demo directly to the Internet or call synthetic model accuracy production performance. No real production service has been accessed or repaired.
