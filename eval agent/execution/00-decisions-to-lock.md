# 00 — Decisions To Lock Before Implementation

## Purpose

This file captures **final, binding implementation decisions** that must not drift while the Eval Agent (Agent 7) is being built. Every decision below was resolved by treating `Eval-agent-product-spec.md` as the authoritative source, with `Agent.md` updated to match.

An LLM building from the execution specs must treat every entry here as a hard constraint. If a later phase doc or task card conflicts with this file, **this file wins**.

---

## Authority Chain

| Priority | Document | Role |
|---|---|---|
| 1 | `Eval-agent-product-spec.md` | Product-level source of truth |
| 2 | `Agent.md` | AI assistant guardrails (aligned to product spec) |
| 3 | `execution/00-decisions-to-lock.md` | This file — locked implementation decisions |
| 4 | Phase docs (`01-` through `08-`) | Implementation details for each phase |
| 5 | Task cards (`tasks/`) | Atomic implementation units |

---

## Locked Decisions

### Decision 1: API Mode — Asynchronous

| Attribute | Value |
|---|---|
| **Choice** | Asynchronous job-based API |
| **Source** | Product Spec §Phase 5, `POST /evaluate/{agent_name}` |
| **Resolved Conflict** | `Agent.md` previously said synchronous; updated to match product spec |

**Rules:**
- `POST /evaluate/{agent_name}` returns `EvaluationRunResponse` with `job_id` and `status="accepted"` immediately.
- The LangGraph evaluation runs inside a FastAPI `BackgroundTask`.
- Callers poll `GET /jobs/{job_id}` for status and results.
- Do **not** use `run_in_threadpool` — this is a fire-and-forget background job, not a blocking-made-async call.

---

### Decision 2: Endpoint List and Response Models

| Attribute | Value |
|---|---|
| **Choice** | 3 endpoints in v1 |
| **Source** | Product Spec §Phase 5 |

**Endpoint contract:**

| Method | Path | Request Body | Response Model | Behavior |
|---|---|---|---|---|
| `POST` | `/evaluate/{agent_name}` | `EvaluationRunRequest` | `EvaluationRunResponse` | Async — returns `job_id`, triggers background evaluation |
| `GET` | `/jobs/{job_id}` | — | `EvaluationRunSummary` or `404` | Reads from `./data/runs/{job_id}.json` local cache |
| `GET` | `/health` | — | JSON object | Returns agent metadata, version, MLflow URI, semantic judge status |

**`EvaluationRunRequest` defaults:**
- `max_samples`: when omitted in the API request, default to `20`. CLI leaves omitted values uncapped.
- `semantic_judge_enabled`: when omitted, inherits from global `SEMANTIC_JUDGE_ENABLED` env var (default: `false`).
- `fail_on_critical`: defaults to `true`.

---

### Decision 3: LangGraph Node List and Edge Policy

| Attribute | Value |
|---|---|
| **Choice** | 8-node deterministic DAG with conditional abort edges |
| **Source** | Product Spec §Phase 3 |
| **Resolved Conflict** | `Agent.md` previously listed 7 nodes (missing `pre_flight_check`); updated to 8 |

**Node order (fixed, non-negotiable):**

```
1. load_agent_config
2. fetch_golden_dataset
3. normalize_samples
4. pre_flight_check
5. run_predictions_batch
6. score_predictions
7. persist_audit_artifacts
8. publish_mlflow_summary
```

**Conditional edges (abort paths):**

| After Node | Condition | Action |
|---|---|---|
| `fetch_golden_dataset` | Payload invalid, empty, or HTTP failure after retries | Fail fast → run status `failed` |
| `normalize_samples` | Zero valid samples remain after rejection | Fail fast → run status `failed` |
| `pre_flight_check` | Single sample fails with connection error or 5xx | Abort → run status `systemic_failure` |
| `run_predictions_batch` | Circuit breaker trips OR all predictions failed | Abort → run status `systemic_failure` or `critical` |

**Happy path:** Linear traversal through all 8 nodes.

---

### Decision 4: Pre-flight Check

| Attribute | Value |
|---|---|
| **Choice** | Included in v1 |
| **Source** | Product Spec §Phase 3, Node 4 |

**Rules:**
- Executes exactly **one** sample from the normalized dataset against the target agent.
- If the single sample fails with a connection error or HTTP 5xx, the entire run is aborted immediately as `systemic_failure`.
- If the single sample succeeds, it is included in the prediction results (not discarded and re-run).
- Prevents burning resources on a full batch when the target agent is unreachable.

---

### Decision 5: Circuit Breaker

| Attribute | Value |
|---|---|
| **Choice** | Included in v1 |
| **Source** | Product Spec §Phase 3, `run_predictions_batch` |

**Rules:**
- Lives inside `run_predictions_batch`, not as a separate node.
- Monitors failure rate during batch execution.
- **Trigger:** If failure rate hits 100% after the first 5 samples, the batch is aborted immediately.
- Once the circuit breaker threshold (5 samples) is passed without 100% failure, the run never aborts for isolated sample failures.
- Circuit breaker abort sets run status to `systemic_failure`.

---

### Decision 6: Databricks Runtime Rule

| Attribute | Value |
|---|---|
| **Choice** | Single Databricks runtime for both dev and prod |
| **Source** | Product Spec §Phase 1, §Phase 5 |

**Rules:**
- All Spark/Delta operations use `databricks-connect`. There is no local Spark or local Delta execution path in v1.
- FastAPI runs locally or in Docker; Databricks handles compute and storage.
- Dev vs Prod separation is controlled solely by `APP_ENV` and `TARGET_CATALOG`:
  - `APP_ENV=dev` → `TARGET_CATALOG=dev_banking_agents`
  - `APP_ENV=prod` → `TARGET_CATALOG=prod_banking_agents`
- Audit table name is derived at runtime: `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log`
- **Never** hardcode catalog names in implementation code.
- In `APP_ENV=dev`, any Databricks table read must apply `.limit(DEV_READ_ROW_LIMIT)` before collection.
- Dev row limiting applies **only** to Databricks table reads, **not** to HTTP `/eval/dataset` payload fetches.
- Do **not** redesign around Databricks serving endpoints.

---

### Decision 7: Audit Contract Interpretation

| Attribute | Value |
|---|---|
| **Choice** | Bare JSON list of `EvaluationSample` objects |
| **Source** | Product Spec §Phase 2 |

**Rules:**
- Audited agents expose `GET /eval/dataset`.
- Response is a **bare JSON list** — no wrapper object.
- Agent 7 may wrap the fetched list in an internal `EvaluationDataset` model after validation.
- All execution requests sent by Agent 7 must include header `request_source: auditor`.
- `normalize_samples` validates each item against `EvaluationSample`:
  - Unknown `evaluation_type` values → rejected.
  - `precision_recall` samples missing `list_evaluation_key` → rejected.
  - Invalid samples → logged as structured errors, excluded from downstream execution.
- Agent 7 does **not** own golden datasets; they live in the audited agent repos.

---

### Decision 8: Scorer Routing Policy

| Attribute | Value |
|---|---|
| **Choice** | Fixed routing map, deterministic first |
| **Source** | Product Spec §Phase 4 |

**Routing table (exhaustive — no other types are valid in v1):**

| `evaluation_type` | Scorer | Module |
|---|---|---|
| `schema_only` | Schema scorer | `schema_scorer.py` |
| `precision_recall` | Logic scorer | `logic_scorer.py` |
| `sql_ast_match` | SQL AST scorer | `sql_scorer.py` |
| `fuzzy_match` | Fuzzy scorer | `fuzzy_scorer.py` |
| `semantic_match` | Semantic judge | `semantic_judge.py` |

**Rules:**
- `scoring_router.py` must never receive an unknown `evaluation_type` — those are rejected during `normalize_samples`.
- If `semantic_match` is requested but semantic judge is disabled globally → mark sample as scoring error with structured `ErrorPayload`. Do **not** silently substitute a different scorer.
- Per-sample scorer exceptions are caught and recorded as a failed `ScoreBreakdown`. A single scorer failure must never abort the full run.

---

### Decision 9: Semantic Judge Enablement Policy

| Attribute | Value |
|---|---|
| **Choice** | Disabled by default, opt-in only |
| **Source** | Product Spec §Phase 4 |

**Rules:**
- Global default: `SEMANTIC_JUDGE_ENABLED=false` (env var).
- Per-request override: `semantic_judge_enabled` field in `EvaluationRunRequest`.
- Only used for `evaluation_type="semantic_match"`.
- LLM call via LiteLLM, requesting structured JSON output: `{"score": float, "reasoning": string}`.
- Response parsed into `SemanticJudgeResult` via Pydantic.
- Parse failure → structured scoring error, **not** implicit `0.0`.
- Per-sample logging: tokens, model name, latency, estimated cost.

---

### Decision 10: Persistence Policy

| Attribute | Value |
|---|---|
| **Choice** | Delta first (fatal), MLflow second (non-fatal), local cache third (non-fatal) |
| **Source** | Product Spec §Phase 5 |

**Delta Lake (system of record):**
- Append-only, one row per sample evaluation.
- Table: `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log` (derived, never hardcoded).
- Partition by `agent_name` and `date(created_at)`.
- Logical uniqueness key: `run_id` + `sample_id`.
- Never overwrite completed runs.
- Write failure is **fatal** — retry 3x with exponential backoff, then hard fail the run.
- No local file-based Delta fallback in v1.
- PII/data safety handled downstream via Unity Catalog Column-Level Security, not in the Python runtime.

**MLflow (observability record):**
- One MLflow run per evaluation execution.
- Logs params (`agent_name`, `run_id`, `total_samples`, `semantic_judge_enabled`).
- Logs metrics (counts, scorer averages, warning/critical rates).
- Logs artifacts: `dataset_snapshot.jsonl`, `audit_records.jsonl`, `run_summary.json`.
- MLflow failure is **non-fatal** — recorded as a run warning, does not invalidate audit persistence.
- MLflow target: Databricks-hosted, resolved via `MLFLOW_EXPERIMENT_NAME`.

**Local run summary cache:**
- Each completed run writes to `./data/runs/{run_id}.json`.
- Used by `GET /jobs/{job_id}` for API retrieval.
- Written by a dedicated run-summary persistence step, not by `delta_logger.py`.
- Failure to write local cache is non-fatal.

---

### Decision 11: Retry and Resilience Policy

| Attribute | Value |
|---|---|
| **Choice** | Tenacity-based retry with bounded concurrency |
| **Source** | Product Spec §Phase 3 |
| **Resolved Conflict** | `Agent.md` previously omitted HTTP 429 from retry policy; updated to include it |

**Retry targets (via `tenacity`):**
- Timeout
- Connection error
- HTTP 5xx
- HTTP 429 (Too Many Requests)

**Retry config (from `RetryPolicyConfig`):**
- `max_attempts: 3`
- `backoff_multiplier: 2`
- `max_wait_seconds: 30`

**Batch concurrency:**
- `asyncio.Semaphore(max_concurrent_requests)` — default `10`.
- `asyncio.gather(..., return_exceptions=True)` — preserve ordering by `sample_id`.
- Default request timeout: `60s`.
- Default max dataset fetch size: `200` samples unless explicitly overridden.

**Resource guards:**
- `max_samples` truncation for local/dev runs.
- Any Databricks table read in `APP_ENV=dev` must apply `.limit(DEV_READ_ROW_LIMIT)`.
- Uncaught exceptions converted into structured `ErrorPayload`.

---

### Decision 12: V1 Out-of-Scope List

| Attribute | Value |
|---|---|
| **Source** | Product Spec §Phase 7 |

**Explicitly excluded from v1:**
- No Streamlit UI
- No HITL (Human-in-the-Loop) workflow
- No evaluator-owned golden dataset repository (golden data lives in audited agent repos)
- No persistent relational database for run summaries (local JSON cache + MLflow + Delta only)
- No Databricks serving endpoints
- No local Spark / local Delta execution path
- No RAG, embeddings, or vector DB

---

## Testing Discipline

All locked decisions above must be verifiable through the test suite. The mapping:

| Decision | Verified By |
|---|---|
| Async API mode | `test_api.py` — POST returns `202`-style accepted response with `job_id` |
| Endpoint contracts | `test_api.py` — all 3 endpoints respond with correct models |
| 8-node DAG | `test_graph.py` — graph traverses all 8 nodes in order |
| Pre-flight check | `test_graph.py` — systemic failure abort on unreachable agent |
| Circuit breaker | `test_error_scenarios.py` — batch aborts at 100% failure after 5 samples |
| Databricks runtime | `test_delta_logger.py` — mocked `databricks-connect` session; `@pytest.mark.databricks` for live |
| Audit contract | `test_client.py` — bare list parsing, `request_source` header |
| Scorer routing | `test_scorers.py` — each type routes to correct scorer |
| Semantic judge disabled | `test_scorers.py` — disabled judge returns scoring error, not fallback |
| Delta persistence | `test_delta_logger.py` — append-only, derived table name |
| MLflow non-fatal | `test_graph.py` — MLflow failure does not fail the run |
| Retry + 429 | `test_client.py`, `test_error_scenarios.py` — retry on 429/5xx/timeout |

---

## Completion Checklist

- [x] Every contradiction between `Eval-agent-product-spec.md` and `Agent.md` is listed
- [x] `Agent.md` has been updated to match the product spec
- [x] Each contradiction has one chosen answer with rationale
- [x] API mode locked: asynchronous with `BackgroundTasks`
- [x] Endpoint list locked: 3 endpoints with typed request/response models
- [x] LangGraph DAG locked: 8 nodes with 4 conditional abort edges
- [x] Databricks runtime locked: single runtime, catalog-based environment separation
- [x] Audit contract locked: bare JSON list, `request_source: auditor` header
- [x] Scorer routing locked: 5-type fixed map, deterministic first
- [x] Semantic judge locked: disabled by default, structured JSON output
- [x] Persistence locked: Delta fatal → MLflow non-fatal → local cache non-fatal
- [x] Retry policy locked: timeout + 5xx + 429 + connection error, 3 attempts
- [x] Out-of-scope locked: no UI, no HITL, no local Delta, no RAG
- [x] All decisions traceable to phase docs and task cards
