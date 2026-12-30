# v20 Intelligence design

## Intent
Extend the existing private workspace console with evidence-linked investigations, alert correlation, readable model explanations and incident summaries. Keep the existing v19 deployment working while validating a new release branch.

## Approach
Use bounded on-demand processing of tenant-scoped existing incident, sample, and aggregate-log records. This is the free-first approach approved by the user. A persistent vector database, always-on cloud workers, and hosted LLM inference are not required for this release. Local Ollama can optionally improve read-only explanations when explicitly configured; the retrieval-backed, deterministic answer remains functional without the LLM. Use existing Isolation Forest model predictions for explanations; feature sensitivity is not SHAP unless actual SHAP is separately installed and validated. Correlation is advisory, never a database merge or authorization. Postmortems distinguish observed data, hypothesis, and verified resolution. No arbitrary execution or automatic approval.

## Constraints
- Keep workspace isolation and owner/MFA recovery requirements; no cross-tenant records or secrets.
- Existing Render + Neon free deployment and accounts remain unchanged until CI passes.
- Prefer existing dependencies; bound the number of inputs and response size. No external requests by default.
- Support empty data and unavailable optional models with explicit states; do not present synthetic metrics as real production evidence.
- No resume/interview preparation documents in the public repository.

## Subsequent releases
v21: Kubernetes staging, trace ingestion and dependency visualization, alert integrations, then authorized external infrastructure tests. v22: member MFA, recovery codes, verified account recovery and key rotation, with safe migrations. v23: candidate retraining with evaluation gates, draft GitHub repair integration, policy-controlled recovery and operational reporting. Third-party services need authorized credentials; real cloud/provider testing remains separate from free staging. Each release requires its own design, tests and validation before deployment.
