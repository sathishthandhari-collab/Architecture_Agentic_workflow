# Agent 7: The Auditor — Implementation Plan (v2)

## Status: Clean-Slate Build

There is **no audited legacy codebase** for Agent 7 in this repo. This is a clean-slate implementation plan for a new standalone repository: `banking-eval-framework`.

The goal is not just to scaffold a metrics script. The repo must be a **real platform agent** that:
- fetches golden datasets from other agents via the Audit Contract
- runs those agents against the golden inputs
- scores predictions with deterministic scorers first
- uses LLM-as-judge only when explicitly required
- logs runs to MLflow
- persists immutable per-sample audit records to Delta Lake
- exposes both FastAPI and CLI entrypoints
- runs its application layer locally or in Docker while routing all Spark/Delta operations to Databricks in both `dev` and `prod`

---

## What Must Exist In V1

| Component | Status | Quality Bar |
|---|---|---|
| **Repo scaffolding** | New | Standalone polyrepo layout with Docker, FastAPI, tests, docs, and `GEMINI.md` |
| **LangGraph evaluator runtime** | New | Deterministic DAG with circuit breaker and pre-flight logic |
| **Audit Contract client** | New | Fetches `GET /eval/dataset` from audited agents and validates payloads |
| **Batch execution engine** | New | Async HTTP, bounded concurrency, systemic failure detection (circuit breaker) |
| **Scorers** | New | Deterministic scorers for schema, logic, SQL AST, and fuzzy matching |
| **Semantic judge** | New | Optional only; structured JSON output, disabled unless dataset requires it |
| **FastAPI** | New | `POST /evaluate/{agent_name}` (Async), `GET /jobs/{job_id}`, `GET /health` |
| **CLI** | New | Operator entrypoint for local/dev execution |
| **Observability** | New | `structlog` JSON logs + MLflow params/metrics/artifacts |
| **Delta audit persistence** | New | Append-only per-sample audit rows keyed by `run_id` + `sample_id` |
| **Tests** | New | Unit, integration (no live LLM), E2E, and deployment-path checks |
| **Docs** | New | README, Databricks deployment guide, Audit Contract guide |

### What changes from the previous draft

| Area | Change | Why |
|---|---|---|
| **Execution Pattern** | Switch to **Asynchronous Jobs** | Prevents HTTP timeouts for long-running batch audits (>60s) |
| **Resiliency** | Add **Pre-flight Check** node | Validates contract/connectivity with 1 sample before burning resources on a full batch |
| **Stability** | Add **Systemic Failure Circuit Breaker** | Aborts the run if failure rate hits 100% early (e.g., first 5-10 samples) |
| **Runtime shape** | Replace CLI-only framing with **FastAPI + CLI + LangGraph** | Global guidelines require every agent to have its own API and standardized runtime |
| **Repo structure** | Add `Dockerfile`, `docker-compose.yml`, `README.md`, `pyproject.toml`, `GEMINI.md`, `src/agent/`, `src/api/` | Previous draft was missing core repo/runtime assets |
| **Audit Contract** | Treat `GET /eval/dataset` response as a **bare JSON list** of `EvaluationSample` objects | Aligns with `PLANNING_AGENT_GUIDELINES.md` |
| **Contracts** | Add typed config, state, run summary, audit log, scorer result, and error models | Previous draft left too much behavior implicit |
| **Scoring policy** | Make deterministic scorers primary; semantic judge optional and structured | Prevents unnecessary LLM cost and removes fragile float parsing |
| **Databricks plan** | Align with `databricks-connect` + Unity Catalog in both `dev` and `prod`; separate environments by catalog, not by local-vs-remote runtime | Matches updated platform standards |
| **Observability** | Add MLflow tracing/metrics discipline and `request_source: auditor` header injection | Required by Audit Contract |
| **Framework coverage** | Add explicit 8-dimension engineering coverage section | Required by global planning guidelines |

---

## Proposed Changes

### Phase 1: Foundation — Repo Setup & Environment

**Goal:** Create a standalone repo that looks like a real platform agent, not an evaluation utility script.

#### [NEW] Project scaffolding

```text
banking-eval-framework/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── pyproject.toml
├── GEMINI.md
├── config/
│   └── agents.yaml
├── data/
│   ├── runs/
├── src/
│   ├── __init__.py
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── state.py
│   │   ├── nodes.py
│   │   └── evaluator_graph.py
│   ├── api/
│   │   ├── __init__.py
│   │   └── main.py
│   ├── cli/
│   │   ├── __init__.py
│   │   └── runner.py
│   ├── clients/
│   │   ├── __init__.py
│   │   └── agent_client.py
│   ├── config/
│   │   ├── __init__.py
│   │   └── loader.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── config_models.py
│   │   ├── evaluation_models.py
│   │   ├── scoring_models.py
│   │   └── contracts/
│   │       ├── __init__.py
│   │       ├── profile_report.py
│   │       ├── dv2_spec.py
│   │       ├── build_manifest.py
│   │       ├── validation_report.py
│   │       ├── run_state.py
│   │       └── query_result.py
│   ├── observability/
│   │   ├── __init__.py
│   │   ├── mlflow_logger.py
│   │   ├── langsmith_logger.py
│   │   └── structured_logging.py
│   ├── scorers/
│   │   ├── __init__.py
│   │   ├── schema_scorer.py
│   │   ├── logic_scorer.py
│   │   ├── sql_scorer.py
│   │   ├── fuzzy_scorer.py
│   │   └── semantic_judge.py
│   ├── storage/
│   │   ├── __init__.py
│   │   └── delta_logger.py
│   └── utils/
│       ├── __init__.py
│       ├── batch_evaluator.py
│       └── scoring_router.py
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── fixtures/
│   │   ├── datasets/
│   │   ├── predictions/
│   │   └── semantic_judge/
│   ├── test_config.py
│   ├── test_client.py
│   ├── test_scorers.py
│   ├── test_graph.py
│   ├── test_api.py
│   ├── test_error_scenarios.py
│   ├── test_delta_logger.py
│   ├── test_audit_e2e.py
│   └── mock_agent_server.py
└── docs/
    ├── architecture.md
    ├── audit_contract.md
    └── databricks_deployment.md
```

#### [MODIFY] requirements — single Databricks runtime

> **Updated environment decision**
> Dev and Prod both use Databricks for Spark and Delta operations. The FastAPI application still runs locally or in Docker, but there is no local Spark / local Delta execution path in v1.

**`requirements.txt`** (single runtime for both dev and prod):
```text
databricks-connect==14.3.1
langgraph>=0.2.0
langchain-core>=0.3.0
mlflow>=2.10.0
litellm>=1.40.0
httpx>=0.27.0
pydantic>=2.6.0
fastapi>=0.110.0
uvicorn>=0.29.0
python-dotenv>=1.0.0
structlog>=24.0.0
pyyaml>=6.0.1
pandas>=2.0.0
sqlglot>=20.0.0
rapidfuzz>=3.5.0
tenacity>=8.2.0
pytest>=8.0.0
```

#### [MODIFY] `.env.example`
```text
# Runtime
APP_ENV=dev
LOG_LEVEL=INFO

# MLflow
MLFLOW_TRACKING_URI=databricks
MLFLOW_EXPERIMENT_NAME=/Shared/dev_experiments/agent-evaluation

# LLM / LiteLLM
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_api_key_here
SEMANTIC_JUDGE_ENABLED=false
SEMANTIC_JUDGE_MODEL=gemini/gemini-3.0-pro

# Batch execution
MAX_CONCURRENT_REQUESTS=10
REQUEST_TIMEOUT_SECONDS=60

# Databricks
DATABRICKS_HOST=https://dbc-xxxx.cloud.databricks.com
DATABRICKS_TOKEN=dapi_xxxx
TARGET_CATALOG=dev_banking_agents
TARGET_SCHEMA=data_vault
DEV_READ_ROW_LIMIT=1000

# LangSmith (optional)
LANGSMITH_API_KEY=lsv2_xxxx
LANGSMITH_PROJECT=agent-evaluation

# Audit storage
# Derived at runtime as {TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log
```

Environment rules:
- `APP_ENV=dev` uses `TARGET_CATALOG=dev_banking_agents`
- `APP_ENV=prod` uses `TARGET_CATALOG=prod_banking_agents`
- `APP_ENV=dev` enables read limiting on Databricks-backed table scans via `DEV_READ_ROW_LIMIT`
- `APP_ENV=prod` processes full datasets
- `MLFLOW_EXPERIMENT_NAME` should point at the environment-specific Databricks MLflow experiment path
- audit table name is derived from `TARGET_CATALOG` + `TARGET_SCHEMA`, not maintained as an independent hardcoded env var

#### [NEW] `docker-compose.yml`
- service `agent7-api`: FastAPI on `:8007`
- no local Spark service
- no local MLflow service
- shared bind mount for `data/runs/` local summary cache only
- env vars loaded from `.env`
- no UI service in v1

#### [NEW] `Dockerfile`
- Python 3.11-slim
- installs local requirements set
- starts FastAPI by default
- CLI runs via `docker compose run`

#### [NEW] `pyproject.toml`
- set project name to `banking-eval-framework`
- set version to `0.1.0`
- require Python `>=3.11`
- use `src/` package layout
- define CLI entry point for the evaluator runner
- include minimal pytest configuration only if needed for `src/` imports

---

### Phase 2: Contracts & Config — Make The Evaluator Decision-Complete

**Goal:** Define all schemas and config models so the implementation does not have to invent runtime behavior.

#### [MODIFY] Audit Contract interpretation

**External contract from audited agents**
- Endpoint: `GET /eval/dataset`
- Response: **bare JSON list** of `EvaluationSample` objects
- Each sample contains:
  - `sample_id`
  - `input`
  - `expected_output`
  - `evaluation_type`

**Internal representation in Agent 7**
- Agent 7 may wrap the fetched list in an internal `EvaluationDataset` model after validation
- Public compatibility remains the bare-list contract

**Normalization rules**
- `normalize_samples` validates each fetched item against `EvaluationSample`
- unknown `evaluation_type` values are rejected during normalization, not at scoring time
- `precision_recall` samples missing `list_evaluation_key` are rejected during normalization
- invalid samples are logged as structured run errors and excluded from downstream execution/scoring
- only normalized valid samples are passed to `run_predictions_batch`

**Environment routing rules**
- Agent 7 does not choose between local vs remote Spark execution; all Databricks reads/writes use `databricks-connect`
- Dev vs Prod separation is controlled by `APP_ENV` and `TARGET_CATALOG`
- when Agent 7 reads Databricks-backed tables for audit/retrieval support in `APP_ENV=dev`, it must apply a read limit using `DEV_READ_ROW_LIMIT`
- Agent 7 does not sample or truncate `/eval/dataset` HTTP payloads; row limiting applies only to Databricks table reads
- in v1, the primary evaluation flow is HTTP dataset fetch -> HTTP agent execution -> Databricks Delta write; Databricks read limiting applies only to audit-table validation/readback paths and future support reads

#### [NEW] Pydantic config models

Create typed config models in `src/models/config_models.py`:
- `RetryPolicyConfig`
  - `max_attempts: int = 3`
  - `backoff_multiplier: int = 2`
  - `max_wait_seconds: int = 30`
- `BatchExecutionConfig`
  - `max_concurrent_requests: int = 10`
  - `timeout_seconds: int = 60`
- `AgentEndpointConfig`
  - `dataset: str = "/eval/dataset"`
  - `execution: str`
- `ThresholdConfig`
  - `warning_rate: float`
  - `critical_rate: float`
- `AuditedAgentConfig`
  - `url: str`
  - `endpoints: AgentEndpointConfig`
  - `error_thresholds: ThresholdConfig`
- `AgentRegistryConfig`
  - `retry_policy`
  - `batch_execution`
  - `agents: dict[str, AuditedAgentConfig]`

#### [NEW] Pydantic evaluation models

Create in `src/models/evaluation_models.py`:
- `EvaluationSample`
  - `schema_version: str = "1.0.0"`
  - `sample_id: str`
  - `input: dict[str, Any]`
  - `expected_output: dict[str, Any]`
  - `evaluation_type: Literal["schema_only", "precision_recall", "semantic_match", "sql_ast_match", "fuzzy_match"]`
  - `list_evaluation_key: str | None = None`
- `EvaluationDataset`
  - `schema_version: str = "1.0.0"`
  - `dataset_hash: str`
  - `samples: list[EvaluationSample]`
- `EvaluationRunRequest`
  - `agent_name: str`
  - `max_samples: int | None = None` (`POST /evaluate/{agent_name}` defaults omitted values to `20`; CLI leaves omitted values uncapped in v1)
  - `fail_on_critical: bool = True`
  - `semantic_judge_enabled: bool | None = None`
- `EvaluationRunResponse`
  - `job_id: str`
  - `status: Literal["accepted", "running", "completed", "failed", "aborted"]`
  - `message: str`
- `PredictionRecord`
  - `run_id: str`
  - `agent_name: str`
  - `sample_id: str`
  - `evaluation_type: str`
  - `request_source: str = "auditor"`
  - `status: Literal["success", "error", "timeout"]`
  - `latency_ms: int`
  - `retry_count: int = 0`
  - `prediction: dict[str, Any] | None`
  - `target: dict[str, Any]`
  - `error: dict[str, Any] | None`
- `EvaluationRunSummary`
  - `run_id: str`
  - `agent_name: str`
  - `status: Literal["passed", "warning", "critical", "systemic_failure"]`
  - `total_samples: int`
  - `success_count: int`
  - `failure_count: int`
  - `timeout_count: int`
  - `warning_rate: float`
  - `critical_rate: float`
  - `metric_summary: dict[str, float]` with fixed keys:
    - `schema_match_mean`
    - `logic_f1_mean`
    - `sql_ast_match_mean`
    - `fuzzy_match_mean`
    - `semantic_match_mean`
    - `overall_score_mean`
    Keys for scorers not used in a run still exist with value `0.0`.
- `AuditLogRecord`
  - `run_id: str`
  - `agent_name: str`
  - `sample_id: str`
  - `evaluation_type: str`
  - `status: str`
  - `request_source: str`
  - `latency_ms: int`
  - `retry_count: int`
  - `scores: dict[str, float]`
  - `prediction_json: str | None`
  - `target_json: str`
  - `error_json: str | None`
  - `created_at: datetime`
- `ErrorPayload`
  - `code: str`
  - `message: str`
  - `detail: dict[str, Any] | None = None`

#### [NEW] Pydantic scoring models

Create in `src/models/scoring_models.py`:
- `ScoreBreakdown`
  - `metric_name: str`
  - `score: float`
  - `passed: bool`
  - `detail: dict[str, Any] | None`
- `SemanticJudgeResult`
  - `score: float`
  - `reasoning: str`

#### [MODIFY] Contract stub policy for `src/models/contracts/`

- each contract file contains only the **minimal explicit fields required by current Agent 7 v1 evaluation paths**
- do **not** invent full upstream domain models
- if an upstream contract is not actively audited in v1, define a placeholder stub with:
  - `schema_version: str = "1.0.0"`
  - `run_id: str | None = None`
  - a docstring marking it as a temporary evaluation stub
- when a specific upstream agent becomes actively audited, update that contract file with the exact minimal fields required by its scorer path
- the purpose of these files in v1 is import safety and structural validation only, not full parity with upstream repositories

#### [MODIFY] `config/agents.yaml`

Keep the existing structure, but fully define all six audited agents:
- `profiling`
- `modeling`
- `builder`
- `dq_audit`
- `orchestrator`
- `semantic`

Each agent entry must specify:
- `url`
- `endpoints.dataset`
- `endpoints.execution`
- `error_thresholds.warning_rate`
- `error_thresholds.critical_rate`

Environment rule:
- `agents.yaml` stores service base URLs only
- environment-specific Databricks behavior is controlled through shared `.env` variables (`APP_ENV`, `TARGET_CATALOG`, `TARGET_SCHEMA`) in each agent deployment, not through duplicate URL maps

Default endpoint map:
- profiling -> `/profile`
- modeling -> `/model`
- builder -> `/build`
- dq_audit -> `/validate`
- orchestrator -> `/run`
- semantic -> `/query`

---

### Phase 3: Agent Runtime — LangGraph Evaluator

**Goal:** Build Agent 7 as a real deterministic graph, not an orchestration script hidden inside `main.py`.

#### [NEW ARCHITECTURE] Deterministic DAG with Circuit Breaker

Agent 7 uses a **Deterministic DAG** LangGraph pattern with a circuit breaker for systemic failures.

**Nodes**
1. `load_agent_config`
2. `fetch_golden_dataset`
3. `normalize_samples`
4. `pre_flight_check`
5. `run_predictions_batch`
6. `score_predictions`
7. `persist_audit_artifacts`
8. `publish_mlflow_summary`

**Node behavior**
- `load_agent_config`
  - loads the requested agent entry from `config/agents.yaml`
  - fails fast on unknown `agent_name`
- `fetch_golden_dataset`
  - calls `GET /eval/dataset`
  - retries on timeout, connection failure, and HTTP 5xx
  - fails fast on empty or structurally invalid payload
- `normalize_samples`
  - validates each sample against `EvaluationSample`
  - rejects unknown `evaluation_type`
  - rejects `precision_recall` samples missing `list_evaluation_key`
  - records rejected samples as structured run errors
  - forwards only valid samples
- `pre_flight_check`
  - executes exactly **one** sample from the normalized dataset
  - if the single sample fails with a connection error or 5xx, the run is aborted immediately as a `systemic_failure`
  - prevents starting a large batch when the target agent is unreachable
- `run_predictions_batch`
  - executes the audited agent endpoint for each valid sample
  - bounded concurrency only
  - **Circuit Breaker:** if the failure rate hits 100% after the first 5 samples, the batch is aborted immediately
  - never aborts the run for isolated sample failures once the circuit breaker threshold is passed
  - assumes audited agents are already running against the correct environment catalog for the current `APP_ENV`
- `score_predictions`
  - scores per sample, not as a single batch aggregate
  - only scores `PredictionRecord` rows with `status="success"`
  - dispatches via `scoring_router.py`
  - catches scorer exceptions per sample and records a failed `ScoreBreakdown`
  - never aborts the full run on a single scorer failure
- `persist_audit_artifacts`
  - writes Delta audit rows first
  - Delta write failure is fatal
  - retries 3x with exponential backoff before hard failing the run
- `publish_mlflow_summary`
  - logs metrics and artifacts after Delta persistence succeeds
  - MLflow failure is non-fatal
  - MLflow failure is recorded as a run warning and does not invalidate successful audit persistence

**State**
- `run_id`
- `agent_name`
- `config`
- `dataset`
- `prediction_records`
- `score_results`
- `summary`
- `errors`

**Edges**
- linear happy path across all nodes
- conditional edge after `fetch_golden_dataset`: fail fast if payload invalid or empty
- conditional edge after `normalize_samples`: fail fast if zero valid samples remain after rejection
- conditional edge after `pre_flight_check`: fail fast if systemic failure detected (e.g., agent unreachable)
- conditional edge after `run_predictions_batch`: continue to scoring if at least one prediction exists; hard fail if circuit breaker tripped or all failed terminally

#### [NEW] `state.py`
- TypedDict or Pydantic state model for graph state
- include `run_id`, batch config, partial errors, raw dataset list, normalized dataset, and final summary

#### [NEW] `evaluator_graph.py`
- compiled LangGraph `StateGraph`
- exported `build_graph()` and `run_evaluation()` helpers
- no sequential free-form orchestration in API layer

#### [MODIFY] `agent_client.py`
- use `httpx.AsyncClient`
- `GET /eval/dataset` to fetch golden samples
- `POST` to execution endpoint per sample input
- attach header `request_source: auditor` to execution requests
- propagate per-sample latency
- apply `tenacity` retry for:
  - timeout
  - connection error
  - HTTP 5xx
  - HTTP 429 (Too Many Requests, handling upstream rate limits)
- return structured `PredictionRecord` with `status="timeout"` or `status="error"` instead of crashing batch execution

#### [MODIFY] `batch_evaluator.py`
- use `asyncio.Semaphore(max_concurrent_requests)`
- collect with `asyncio.gather(..., return_exceptions=True)`
- preserve ordering by `sample_id`
- convert uncaught exceptions into structured `ErrorPayload`

#### [REVIEW FIX] Resource guards
- do not allow unbounded batch concurrency
- allow `max_samples` truncation for local/dev runs
- default request timeout is 60s
- default max dataset fetch size for v1 is 200 samples unless explicitly overridden
- any Databricks-backed table read performed by Agent 7 in `APP_ENV=dev` must apply `.limit(DEV_READ_ROW_LIMIT)` before collecting or profiling results

---

### Phase 4: Scorers — Deterministic First, LLM Only When Needed

**Goal:** Make scoring predictable, cheap, and buildable without ambiguous “judge magic.”

#### [MODIFY] Scoring router policy

Create `src/utils/scoring_router.py` with fixed routing:
- `schema_only` -> `schema_scorer`
- `precision_recall` -> `logic_scorer`
- `sql_ast_match` -> `sql_scorer`
- `fuzzy_match` -> `fuzzy_scorer`
- `semantic_match` -> `semantic_judge`

Router rule:
- `scoring_router.py` must never receive an unknown `evaluation_type`; unknown values are rejected during `normalize_samples`

If `semantic_match` is requested but semantic judge is disabled:
- mark sample as scoring error
- include structured error payload
- do not silently substitute a different scorer

#### [MODIFY] `schema_scorer.py`
- recursive JSON key/shape equality
- optional value-level exact match for shared scalar keys
- output `ScoreBreakdown(metric_name="schema_match", ...)`

#### [MODIFY] `logic_scorer.py`
- compare lists of booleans / rule results / binary flags
- support intersection-based precision/recall style scoring
- when `list_evaluation_key` is present, extract that list from both prediction and target before scoring

#### [MODIFY] `sql_scorer.py`
- parse and canonicalize SQL with SQLGlot
- compare canonical AST form
- return `0.0` on parse failure with structured detail

#### [MODIFY] `fuzzy_scorer.py`
- use `rapidfuzz.fuzz.token_sort_ratio`
- normalize to `0.0 -> 1.0`
- return exact float score and threshold comparison

#### [MODIFY] `semantic_judge.py`

Semantic judge is **optional in v1**.

Rules:
- disabled by default globally via env/config
- only used for `evaluation_type="semantic_match"`
- LiteLLM prompt requests **JSON output**, not free-text float
- JSON parsed into `SemanticJudgeResult`
- parse failure becomes structured scoring error, not implicit `0.0`

Prompt contract:
```json
{
  "score": 0.0,
  "reasoning": "brief explanation"
}
```

Logging:
- per-sample tokens
- model name
- latency
- estimated cost

---

### Phase 5: API, CLI, Persistence & Observability

**Goal:** Make the evaluator operable locally, automatable by API, and observable in the same way as the rest of the platform.

#### [NEW] FastAPI (`src/api/main.py`)

Endpoints:
1. `POST /evaluate/{agent_name}`
   - request body: `EvaluationRunRequest`
   - response: `EvaluationRunResponse`
   - **Asynchronous:** returns `job_id` and `status="accepted"` immediately
   - triggers the LangGraph execution in a background task
   - when `max_samples` is omitted in the API request, default it to `20`
2. `GET /jobs/{job_id}`
   - returns the current status and latest summary if available
   - reads from the local API cache at `./data/runs/{job_id}.json`
   - returns 404 with structured error JSON if the file does not exist
3. `GET /health`
   - returns agent metadata, version, MLflow URI, semantic judge status

Rules:
- heavy evaluation work runs in background tasks using `BackgroundTasks` (FastAPI)
- API only triggers graph execution; graph owns business logic
- all errors returned as structured JSON

#### [NEW] CLI (`src/cli/runner.py` + `main.py`)

Supported flags:
- `--agent profiling`
- `--max-samples 20`
- `--fail-on-critical true|false`
- `--semantic-judge-enabled true|false`

CLI behavior:
- invokes the same graph runtime as the API
- **Synchronous:** prints progress bars and summary output for operator convenience
- detailed logs still go through `structlog`
- CLI has no default sample cap when `--max-samples` is omitted

#### [MODIFY] `mlflow_logger.py`
- create one MLflow run per evaluation execution
- log params:
  - `agent_name`
  - `run_id`
  - `total_samples`
  - `semantic_judge_enabled`
- log metrics:
  - `success_count`
  - `failure_count`
  - `timeout_count`
  - scorer averages
  - warning/critical rates
- log artifacts:
  - `dataset_snapshot.jsonl` (one validated `EvaluationSample` per line)
  - `audit_records.jsonl` (one `AuditLogRecord` per line)
  - `run_summary.json` (serialized `EvaluationRunSummary`)
- all three files are logged through `mlflow.log_artifact()`
- temporary local files may be written before upload, but MLflow artifact logging is mandatory
- Databricks MLflow is the system of record in both `dev` and `prod`
- `MLFLOW_EXPERIMENT_NAME` should resolve to the environment-specific Databricks experiment path

#### [MODIFY] `langsmith_logger.py`
- optional initialization only
- only active when semantic judge is enabled
- failure to initialize must not break evaluation runs

#### [MODIFY] `structured_logging.py`
- central `structlog` configuration
- include `run_id`, `agent_name`, `sample_id`, `node`, `duration_ms`, `status`
- no `print()` usage in repo code

#### [MODIFY] `delta_logger.py`

Implement `DeltaAuditWriter` as a Databricks-only writer:
- Spark session created via `databricks-connect`
- derives the target Unity Catalog table as `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log`
- environment examples:
  - `APP_ENV=dev` -> `dev_banking_agents.data_vault.audit_log`
  - `APP_ENV=prod` -> `prod_banking_agents.data_vault.audit_log`

Persistence rules:
- append-only writes
- one row per sample evaluation
- never overwrite completed runs
- partition by `agent_name` and `date(created_at)` in the Databricks-backed Delta table
- `run_id` + `sample_id` acts as logical uniqueness key
- there is no local file-based Delta fallback in v1
- do not hardcode catalog names in implementation code; always derive from environment config
- any Databricks audit-table readback in `APP_ENV=dev` must apply `.limit(DEV_READ_ROW_LIMIT)` before collection

Delta audit schema:
- `run_id: STRING`
- `agent_name: STRING`
- `sample_id: STRING`
- `evaluation_type: STRING`
- `status: STRING`
- `request_source: STRING`
- `latency_ms: LONG`
- `retry_count: INT`
- `scores: STRING` (JSON serialized dict)
- `prediction_json: STRING` (nullable)
- `target_json: STRING`
- `error_json: STRING` (nullable)
- `created_at: TIMESTAMP`

**Data Safety & PII Handling (Unity Catalog Dynamic Data Masking):**
- Agent 7 persists the full, raw JSON payloads (`prediction_json`, `target_json`, `error_json`) into the Delta table.
- Data safety is enforced downstream at the database layer using Databricks Unity Catalog Column-Level Security (CLS).
- A SQL policy masks the JSON columns so that only authorized principals (e.g., `auditor_admin` role) can read the raw JSON; unauthorized queries return `[MASKED]`.
- This ensures Agent 7 remains highly performant (no active DLP scanning overhead in the Python runtime) while preserving the original payloads for break-glass debugging and audits.

#### [NEW] Run summary persistence
- persist each completed run summary to `./data/runs/{run_id}.json` as a local API cache
- this file is written by a dedicated run-summary persistence step, not by `delta_logger.py`
- the same summary is also logged to MLflow as `run_summary.json`
- API retrieval does not need a database in v1

---

### Phase 6: Testing — Unit, Integration, E2E

**Goal:** Match the guideline requirement for Unit + Integration (no-LLM) + E2E (live-LLM optional).

#### [NEW] Unit tests
- `test_config.py`
  - YAML config loading
  - missing agent config
  - invalid threshold shape
- `test_client.py`
  - dataset fetch success
  - execution request header includes `request_source: auditor`
  - timeout handling
- `test_scorers.py`
  - each scorer happy path
  - parse failures
  - score normalization
- `test_delta_logger.py`
  - audit record serialization
  - append-only write contract
  - default mode uses mocked Databricks writer/session and does not require live credentials

#### [NEW] Integration tests (no live LLM)
- `test_graph.py`
  - mocked dataset fetch + mocked execution -> graph returns summary
  - partial batch failures still score successes
  - empty dataset hard-fails
- `test_api.py`
  - `POST /evaluate/{agent_name}` returns `EvaluationRunSummary`
  - `GET /health` and `GET /runs/{run_id}` behave correctly
- `test_error_scenarios.py`
  - `test_timeout_handling()`
  - `test_retry_exhaustion()`
  - `test_partial_batch_failure()`
  - `test_invalid_dataset_schema()`
- all integration tests run without live Databricks by mocking Delta persistence and any Databricks read paths

#### [NEW] E2E tests
- `tests/mock_agent_server.py`
  - minimal FastAPI app used only by tests
  - implements `GET /eval/dataset`
  - implements at least `POST /profile`
  - used through in-process test setup (`TestClient` or equivalent), not as a separately deployed service
- `test_audit_e2e.py`
  - run full evaluation against `tests/mock_agent_server.py`
  - default path uses mocked Delta persistence + mocked/temporary MLflow sink
  - create MLflow artifacts

#### [NEW] Databricks integration test path
- Databricks-backed tests are a separate, explicitly marked suite, e.g. `@pytest.mark.databricks`
- these tests require:
  - `DATABRICKS_HOST`
  - `DATABRICKS_TOKEN`
  - `APP_ENV=dev`
  - `TARGET_CATALOG`
  - `TARGET_SCHEMA`
- live Databricks tests validate real audit writes only against the **dev** catalog
- when credentials are absent, Databricks tests are skipped rather than failing the default test suite

#### [OPTIONAL] Live LLM path
- semantic-judge E2E runs only when:
  - `SEMANTIC_JUDGE_ENABLED=true`
  - `GEMINI_API_KEY` is present

---

### Phase 7: Docs, Audit Readiness & Polish

**Goal:** Make the repo implementable by an AI and usable by a human operator.

#### [NEW] README.md
- project description
- architecture diagram
- local quick start
- CLI examples
- FastAPI examples
- MLflow usage
- known limitations

#### [NEW] `docs/audit_contract.md`
- Agent 7 consumes `GET /eval/dataset`
- response is bare JSON list of `EvaluationSample`
- execution calls must carry `request_source: auditor`
- notes on golden dataset ownership: golden fixtures live in the audited agent repo, not Agent 7

#### [NEW] `docs/databricks_deployment.md`
- single Databricks runtime for both `dev` and `prod`
- `databricks-connect` setup
- Unity Catalog target configuration using `TARGET_CATALOG` and `TARGET_SCHEMA`
- dev/prod swap via `.env` only (`APP_ENV`, `TARGET_CATALOG`, MLflow experiment path)
- dev read-limiting rule using `DEV_READ_ROW_LIMIT`
- audit table derivation rule: `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log`
- Databricks Jobs execution flow
- no mention of serving endpoints

#### [NEW] `GEMINI.md`
- must include repo purpose in one short paragraph
- must include tech stack constraints (`LangGraph`, FastAPI, Pydantic, MLflow, Delta, no `print()`)
- must require deterministic scorer routing first and semantic judge only when explicitly enabled
- must require `request_source: auditor` on execution calls
- must require Delta writes to be append-only and never overwrite completed runs
- must include test commands
- must list known limitations / v1 out-of-scope items
- must forbid placeholder code

#### [OUT OF SCOPE] V1 exclusions
- no Streamlit UI
- no HITL workflow
- no evaluator-owned golden dataset repository
- no persistent relational DB for run summaries

---

## Build Sequence

| Step | What | Depends on | Deliverable |
|---|---|---|---|
| 1 | Project scaffolding + Docker + requirements | — | FastAPI app boots locally |
| 2 | Typed config + Pydantic models | Step 1 | Config and contracts validate cleanly |
| 3 | LangGraph state + evaluator graph | Step 2 | Graph runs with mocked inputs |
| 4 | Async client + bounded batch execution | Step 3 | Predictions collected with retries and partial failure support |
| 5 | **Pre-flight & Circuit Breaker logic** | Step 4 | Run aborts correctly on systemic failure |
| 6 | Deterministic scorers + scoring router | Step 5 | Per-sample score results produced |
| 7 | MLflow + Delta persistence | Step 6 | Audit artifacts and immutable rows written |
| 8 | FastAPI (Async) + CLI entrypoints | Step 7 | API (async) and CLI trigger full evaluation |
| 9 | Tests (unit + integration + E2E) | Step 8 | `pytest` green without live LLM |
| 10 | Semantic judge optional path | Step 9 | `semantic_match` works when explicitly enabled |
| 11 | README + docs + GEMINI | Step 10 | Repo is coding-ready and portfolio-ready |

---

## Verification Plan

### Automated Tests
```bash
# Unit + integration, no live LLM
pytest tests/ -v

# FastAPI-specific tests
pytest tests/test_api.py -v

# E2E against local mock server
pytest tests/test_audit_e2e.py -v

# Optional live Databricks integration path
pytest -m databricks -v

# Optional semantic judge path
SEMANTIC_JUDGE_ENABLED=true pytest tests/test_scorers.py -v -k semantic
```

### Manual Verification
- prerequisites:
  - `DATABRICKS_HOST`
  - `DATABRICKS_TOKEN`
  - `APP_ENV`
  - `TARGET_CATALOG`
  - `TARGET_SCHEMA`
  - `MLFLOW_EXPERIMENT_NAME`
- `docker-compose up` -> FastAPI on `:8007`; MLflow artifacts appear in the configured Databricks experiment
- `POST /evaluate/profiling` -> returns `EvaluationRunResponse` with `job_id` and `status="accepted"`
- `GET /jobs/{job_id}` -> returns `EvaluationRunSummary` when complete
- MLflow run contains params, metrics, and summary artifacts
- Delta audit log contains one row per evaluated sample
- failed or timed-out samples do not prevent successful samples from being scored
- `request_source: auditor` is visible in mocked execution requests
- semantic judge path does not execute unless explicitly enabled
- prod verification uses the same flow with `APP_ENV=prod` and `TARGET_CATALOG=prod_banking_agents`

---

## Resolved Questions

| Question | Answer |
|---|---|
| **Is Agent 7 just a CLI?** | No. It is a standalone agent with both FastAPI and CLI entrypoints. |
| **Does Agent 7 use LangGraph?** | Yes. Deterministic DAG to align with platform standards. |
| **What is the public dataset contract?** | `GET /eval/dataset` returns a bare JSON list of `EvaluationSample` objects. |
| **Where does golden data live?** | In the audited agent repo under its own fixtures; Agent 7 fetches it over the Audit Contract. |
| **Is semantic judge mandatory?** | No. It exists for `semantic_match` only and is disabled by default. |
| **Is there a UI in v1?** | No. MLflow is the operator-facing surface. |
| **How does Databricks deployment work?** | Via `databricks-connect` + Unity Catalog + Jobs, not serving endpoints. |
| **How are dev and prod separated?** | Both environments use Databricks; `APP_ENV` and `TARGET_CATALOG` switch between `dev_banking_agents` and `prod_banking_agents`. |

---

## Engineering Framework Coverage (8 Dimensions)

### 1. System Design ✅

| Aspect | Where | Detail |
|---|---|---|
| **Agent pattern** | `src/agent/evaluator_graph.py` | **Deterministic DAG**. Nodes run in fixed order: config -> dataset -> predictions -> scoring -> persistence -> summary. |
| **Control flow** | LangGraph `StateGraph` | Conditional stop on invalid/empty dataset; continue on partial batch failure; hard fail only on terminal run conditions. |
| **Failures** | `nodes.py` + `agent_client.py` | Dataset fetch failure -> retry then fail. Execution HTTP failure -> structured sample error. Full batch failure -> critical run. |

### 2. Tools + Contract ✅

| Aspect | Where | Detail |
|---|---|---|
| **Schemas** | `src/models/*.py` | Typed config, run request, prediction record, scorer result, audit log, and summary models. |
| **Validation** | Pydantic v2 | Config, dataset samples, and LLM semantic-judge outputs all validated through Pydantic. |
| **Resource guard** | `batch_evaluator.py` | Max concurrency, timeout, and `max_samples` limit prevent unbounded execution. |
| **Dev row limiting** | Databricks reads | Any Agent 7 Databricks table read in `APP_ENV=dev` must apply `.limit(DEV_READ_ROW_LIMIT)` before collection. In v1 this applies to audit-table validation/readback paths and future support reads, not to HTTP `/eval/dataset` fetches. |

### 3. Retrieval Engineering ✅

| Aspect | Where | Detail |
|---|---|---|
| **Retrieval posture** | `agent_client.py` + Databricks tables | Structured retrieval only: Agent 7 fetches golden datasets from audited-agent `GET /eval/dataset` and writes/read-support artifacts in Databricks. No RAG, no embeddings, no vector DB. |
| **Context management** | `semantic_judge.py` | Only target/prediction pairs are sent to the LLM; deterministic scorers avoid LLM context use on most paths. |

### 4. Reliability Engineering ✅

| Aspect | Where | Detail |
|---|---|---|
| **Retries** | `agent_client.py` | Exponential backoff for timeout/connection/HTTP 5xx. |
| **Stability** | `run_id` across models | Every evaluation run gets a UUID; per-sample audit records carry `run_id` and `sample_id`. |
| **Recovery** | graph state + append-only audit log | Partial results survive scoring/persistence and can be reconstructed from Databricks audit rows + MLflow artifacts. |
| **SLA** | docs + logs | Target: <5 min for 100 samples with default concurrency against healthy local agents. |

### 5. Security & Safety ✅

| Aspect | Where | Detail |
|---|---|---|
| **Data safety** | project scope | Synthetic banking data only. No production secrets beyond API keys/tokens in `.env`. |
| **Prompt injection posture** | semantic judge | Low surface area. Only prediction/target payloads are judged, never arbitrary user chat. |
| **Sanitization** | Pydantic + scorer routing | No LLM output is trusted without Pydantic validation; deterministic scorers preferred. |

### 6. Evaluation & Observability ✅

| Aspect | Where | Detail |
|---|---|---|
| **Testing** | `tests/` | Unit, integration, and E2E suites. Live LLM path optional. |
| **Golden sets** | audited agent repos | Served dynamically via `GET /eval/dataset`; Agent 7 does not own source golden data. |
| **Tracing** | `structlog` + Databricks MLflow | Run IDs, sample IDs, durations, retries, tokens, costs, and errors logged centrally. |
| **External evaluation** | Agent 7 role | This repo is the central evaluator for all other agents. |

### 7. Product Thinking ✅

| Aspect | Where | Detail |
|---|---|---|
| **Use case** | — | Platform developer/operator validates whether an agent still meets quality thresholds before demo or downstream orchestration. |
| **Success metrics** | config + summary | Per-agent warning/critical rates, scorer averages, batch success rate, audit artifact completeness. |
| **Cost model** | semantic judge policy | Deterministic scorers are the default; LLM cost incurred only for explicit `semantic_match` evaluations. |

### 8. Human-in-the-Loop ❌ Not Required

| Aspect | Detail |
|---|---|
| **Why no HITL** | Agent 7 scores and reports. It does not approve or mutate downstream systems. |
| **Operator interaction** | Human reviews MLflow and audit artifacts after the run if a critical threshold is exceeded. |
| **Future consideration** | Add manual approval workflow only if Agent 7 later gates deployments automatically. |
