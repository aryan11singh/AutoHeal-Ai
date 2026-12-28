# v15 local verification — 28 December 2026

The current working tree is a staging candidate, not a production certification. The following results were observed on the Windows local environment using the project-local Python environment and CPU PyTorch.

| Check | Observed result |
|---|---|
| Full regression with advanced CPU inference | 53 executed: 52 passed, 1 PostgreSQL skip; zero failures |
| Actual React production build and Chrome browser workflow | Passed |
| Actual local Ollama Qwen2.5 0.5B model | Downloaded; authenticated read-only incident advice with no state change |
| AI guard proposal and repair | Actual model selected validated guard; original failure and candidate regression tests, blocked application before approval, operator-approved isolated recovery |
| Checkpoint inference | XGBoost, LSTM, GNN, event-only BERT and temporal research candidate all returned advisory results |
| Native local read load | 200 requests, 0 errors, concurrency 8, p50 107.99 ms, p95 182.8 ms |
| npm dependency audit | Zero reported vulnerabilities at check time |
| YAML configuration | Syntax parsed; Compose runtime not executed |

## Model selection
The temporal HDFS candidate is additional, not a replacement. It improves recall from 47.44% to 56.41% and F1 from 63.79% to 67.18%, with precision declining from 97.37% to 83.02%. The holdout has 1,985 block sessions. It misses 34 of 78 anomalies. These are historical research results, not production telemetry accuracy.

## Release blockers
Docker is unavailable in the local environment; actual native container, PostgreSQL, TLS, and Keycloak exchange must run on an authorized staging host. The organization must supply an approved target, authorized telemetry, independent security review, production capacity goals and change control. Do not upload local model downloads, raw research logs, credentials, databases, environment directories or personal interview material. No deployment claim follows from this report.

Python dependency audit tool installed locally, but the network policy blocks PyPI; no vulnerability verdict is available locally. Run the CI dependency-security job on the release branch, including optional advanced dependencies.

## First GitHub staging run

Run 52251705698 on release/v15-enterprise: 7/8 passed (unit/PostgreSQL, Compose deployment and restore, TLS, Keycloak SSO, browser, local LLM, advanced model training). Dependency security failed because Transformers 4.57.6 had 10 reported vulnerabilities. A bounded PyTorch/safetensors BERT implementation replaces the vulnerable dependency without modifying either existing checkpoint. The 55-test local regression run passed 54 tests with one dedicated PostgreSQL test skipped; frozen logits and training/save/reload tests passed. The second staging run must verify the dependency gate; no merge until passing.

The replacement also completed an actual HDFS recall-oriented training experiment on 104,815 source rows. On 1,985 held-out sessions it reproduced precision 0.9737, recall 0.4744 and F1 0.6379. This is a separate candidate; existing baseline and temporal checkpoint files are unchanged.
