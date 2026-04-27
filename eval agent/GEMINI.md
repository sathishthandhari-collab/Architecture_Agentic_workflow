# Agent 7: Auditor — AI Assistant Guidelines

## 1. Global Platform Standards

### A. Core Technology Stack
- **Data operations:** Use PySpark DataFrames and Delta Lake for persisted audit artifacts, routed through **Databricks** in both `dev` and `prod`.
- **Contracts:** All public and internal I/O models must use **Pydantic v2**.
- **Logging:** Use `structlog` for structured JSON logging. Never use `print()`.
- **Orchestration:** Use **LangGraph** compiled state graphs for the evaluator runtime.
- **API:** Use **FastAPI** with non-blocking execution via `run_in_threadpool`.
- **Observability:** Use **MLflow** for params, metrics, and artifacts.

### B. Infrastructure Context
- The FastAPI application can run locally or in Docker, but all Spark / Delta operations run remotely on Databricks through `databricks-connect`.
- Dev and Prod both use Databricks and are separated by catalog, not by local-vs-remote data paths.
- Default environment mapping:
  - `APP_ENV=dev` -> `TARGET_CATALOG=dev_banking_agents`
  - `APP_ENV=prod` -> `TARGET_CATALOG=prod_banking_agents`
- In `APP_ENV=dev`, any Agent 7 Databricks table read must apply the configured row limit before collection.
- Derive the audit table from environment config as `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log`.
- Do not hardcode `dev_banking_agents` or `prod_banking_agents` in implementation code.
- Do not redesign the repo around Databricks serving endpoints.

### C. AI Coding Rules
- No placeholders or TODO stubs.
- Do not invent new public contracts when the Audit Contract already defines them.
- This platform is not a RAG system. Do not introduce embeddings, vector DBs, or text chunking.

---

## 2. Local Agent Context (Agent 7: Auditor)

### A. Mission
Agent 7 evaluates other platform agents by fetching their golden datasets, executing them on those inputs, scoring predictions against expected outputs, and publishing reproducible audit artifacts.

This repo exists to provide a single, repeatable evaluation surface for the platform. It is not a generic metrics sandbox and it is not a UI-first tool. The primary outputs are API responses, MLflow artifacts, and append-only Delta audit records.
Those Delta audit records live in Unity Catalog, not in a local file-backed Delta path.

### B. Architecture Pattern
- Agent 7 uses a **Deterministic DAG** LangGraph pattern.
- Node order is fixed:
  - `load_agent_config`
  - `fetch_golden_dataset`
  - `normalize_samples`
  - `run_predictions_batch`
  - `score_predictions`
  - `persist_audit_artifacts`
  - `publish_mlflow_summary`
- Do not replace this with ad-hoc orchestration buried in the API layer.

### C. Public Contract Rules
- Audited agents expose `GET /eval/dataset`.
- That endpoint returns a **bare JSON list** of `EvaluationSample` objects.
- All execution requests sent by Agent 7 must include header:
  - `request_source: auditor`
- Unknown `evaluation_type` values must be rejected during normalization, before scoring begins.

### D. Scoring Strategy
- Deterministic scorers are primary:
  - schema
  - logic
  - SQL AST
  - fuzzy
- `semantic_judge` is optional and only used for `evaluation_type="semantic_match"`.
- Do not silently fall back from `semantic_match` to another scorer.

### E. LLM Safety
- Any LLM response must be requested as structured JSON and parsed through Pydantic.
- Do not parse free-text floats or trust raw natural-language scores.
- If semantic judge parsing fails, return a structured scoring error.

### F. Reliability Guardrails
- Batch execution must be concurrency-limited.
- Timeouts and HTTP 5xx should retry with exponential backoff.
- Partial batch failures must not abort successful sample evaluations.
- Audit persistence is append-only.
- Delta writes must never overwrite completed runs.
- There is no local file-based Delta fallback in v1.
- `POST /evaluate/{agent_name}` is synchronous in v1; API callers wait for the final summary.
- Dev row limiting applies to Databricks table reads only, not to HTTP `/eval/dataset` payload fetches.

### G. Testing Protocol
- Unit tests cover config, client behavior, scorers, and audit serialization.
- Integration tests run without live LLM access.
- E2E tests run against a local mock agent service.
- Live semantic-judge tests run only when explicitly enabled by env vars.
- Default tests mock Databricks-backed persistence and do not require live Databricks credentials.
- Live Databricks tests must be clearly marked and skipped when Databricks env vars are absent.

Run commands:
```bash
pytest tests/ -v
pytest tests/test_api.py -v
pytest tests/test_audit_e2e.py -v
SEMANTIC_JUDGE_ENABLED=true pytest tests/test_scorers.py -v -k semantic
```

### H. Known Limitations
- No Streamlit UI in v1.
- No HITL workflow in v1.
- No evaluator-owned golden dataset repository.
- No persistent relational database for run summaries.
- Run summaries may be cached locally for API retrieval, but the system of record for audit data is Databricks Delta + Databricks MLflow.
