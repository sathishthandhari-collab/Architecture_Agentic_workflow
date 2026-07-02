# Phase 4: LangGraph Runtime

## Purpose

Wire the HTTP client, batch engine, and normalization logic into a deterministic LangGraph `StateGraph`. After this phase completes, a single `run_evaluation()` call drives the full evaluation pipeline — config → dataset → normalize → pre-flight → batch → score → persist → publish — with conditional abort edges and a circuit breaker, all testable with fully mocked dependencies.

This phase removes the risk of free-form orchestration leaking into the API or CLI layers.

---

## Inputs

| Input | Location |
|---|---|
| Node list and behavior | Product Spec §Phase 3 — Node behavior |
| Edge policy | Product Spec §Phase 3 — Edges |
| State fields | Product Spec §Phase 3 — State |
| Pre-flight check | Product Spec §Phase 3 — `pre_flight_check` + Decision 4 |
| Circuit breaker | Product Spec §Phase 3 — `run_predictions_batch` + Decision 5 |
| Graph exports | Product Spec §Phase 3 — `evaluator_graph.py` |
| Locked decisions | `00-decisions-to-lock.md` — Decisions 3, 4, 5, 8, 10 |

**Prior phases required:** Phase 3 must be complete (`AuditAgentClient` and `run_predictions_batch` are implemented and tested).

---

## Components

### 4.1 Graph State — `src/agent/state.py`

Define the graph state as a `TypedDict`:

```python
"""Evaluator graph state definition."""

from typing import TypedDict
from src.models.config_models import AuditedAgentConfig, BatchExecutionConfig, RetryPolicyConfig
from src.models.evaluation_models import (
    EvaluationDataset,
    EvaluationRunSummary,
    ErrorPayload,
    PredictionRecord,
)
from src.models.scoring_models import ScoreBreakdown


class EvaluatorState(TypedDict, total=False):
    # --- Identity ---
    run_id: str
    agent_name: str

    # --- Config (set by load_agent_config) ---
    agent_config: AuditedAgentConfig
    batch_config: BatchExecutionConfig
    retry_config: RetryPolicyConfig

    # --- Dataset (set by fetch / normalize) ---
    raw_dataset: list[dict]
    dataset: EvaluationDataset

    # --- Execution (set by pre_flight / run_predictions) ---
    prediction_records: list[PredictionRecord]

    # --- Scoring (set by score_predictions) ---
    score_results: dict[str, list[ScoreBreakdown]]
    # key = sample_id, value = list of ScoreBreakdown for that sample

    # --- Output ---
    summary: EvaluationRunSummary
    audit_records: list[dict]  # serialized AuditLogRecord dicts for Delta write

    # --- Error tracking ---
    errors: list[ErrorPayload]
    status: str  # "running" | "completed" | "failed" | "aborted"

    # --- Request overrides ---
    max_samples: int | None
    semantic_judge_enabled: bool
    fail_on_critical: bool
```

**Rules:**

- Use `total=False` so nodes can return partial state updates (LangGraph convention).
- `run_id` is set once at graph entry and never mutated.
- `errors` is an append-only list; nodes add to it but never clear it.
- `status` transitions: `"running"` → `"completed"` | `"failed"` | `"aborted"`.
- `score_results` is keyed by `sample_id` for per-sample score lookup.

### 4.2 Node Functions — `src/agent/nodes.py`

Extend the file that already contains `normalize_samples` (from Phase 2) with all remaining node functions. Each node takes `EvaluatorState` and returns a `dict` of partial state updates.

**Node 1: `load_agent_config`**

```python
async def load_agent_config(state: EvaluatorState) -> dict:
    """Load the requested agent entry from config/agents.yaml.

    Sets: agent_config, batch_config, retry_config.
    Fail-fast: Adds ErrorPayload and sets status="failed" if agent_name is unknown.
    """
    ...
```

- Calls `load_agent_registry()` and `get_agent_config()` from `src/config/loader.py`.
- On `KeyError` (unknown agent): returns `{"status": "failed", "errors": [ErrorPayload(code="unknown_agent", ...)]}`

**Node 2: `fetch_golden_dataset`**

```python
async def fetch_golden_dataset(state: EvaluatorState) -> dict:
    """Fetch golden dataset from the audited agent's /eval/dataset endpoint.

    Sets: raw_dataset.
    Fail-fast: Sets status="failed" on DatasetFetchError.
    """
    ...
```

- Creates an `AuditAgentClient` using `state["retry_config"]` and `state["batch_config"].timeout_seconds`.
- Calls `client.fetch_dataset(state["agent_config"])`.
- On `DatasetFetchError`: returns `{"status": "failed", "errors": [...]}`.
- On success: returns `{"raw_dataset": result}`.

**Node 3: `normalize_samples`** (already implemented as a function in Phase 2)

```python
async def normalize_samples_node(state: EvaluatorState) -> dict:
    """Validate raw dataset items into typed EvaluationSample objects.

    Sets: dataset (EvaluationDataset), errors (appended).
    Fail-fast: Sets status="failed" if zero valid samples remain.
    Applies max_samples truncation if set.
    """
    ...
```

- Calls the existing `normalize_samples(state["raw_dataset"])` function.
- If `state["max_samples"]` is set, truncates the valid list to that limit.
- Wraps valid samples into an `EvaluationDataset` (with computed `dataset_hash`).
- If zero valid samples remain: returns `{"status": "failed", "errors": [...]}`.
- Appends any rejection errors to `state["errors"]`.

**Node 4: `pre_flight_check`**

```python
async def pre_flight_check(state: EvaluatorState) -> dict:
    """Execute exactly one sample to verify the target agent is reachable.

    Sets: prediction_records (initialized with the pre-flight result).
    Abort: Sets status="aborted" if the single sample fails with connection
           error or HTTP 5xx (systemic_failure).
    """
    ...
```

- Takes the **first** sample from `state["dataset"].samples`.
- Calls `client.execute_sample(...)` for that one sample.
- If the result has `status="error"` or `status="timeout"`: returns `{"status": "aborted", "errors": [ErrorPayload(code="preflight_failed", ...)]}`.
- If the result has `status="success"`: returns `{"prediction_records": [result]}`. The pre-flight sample is **included** in downstream results — it is not discarded and re-run.

**Node 5: `run_predictions_batch`**

```python
async def run_predictions_batch_node(state: EvaluatorState) -> dict:
    """Execute remaining samples with bounded concurrency and circuit breaker.

    Sets: prediction_records (extended with batch results).
    Abort: Sets status="aborted" if circuit breaker trips.
    """
    ...
```

- Determines remaining samples: all samples **except** the first (already executed by pre-flight).
- If no remaining samples (dataset had only 1 sample): skips batch, keeps existing `prediction_records`.
- Calls `run_predictions_batch(...)` from `src/utils/batch_evaluator.py` for the remaining samples.
- **Circuit Breaker** (inline in this node, not in `batch_evaluator.py`):
  - After collecting batch results, checks the first 5 results (or all results if fewer than 5).
  - If failure rate is 100% among those first 5: sets `status="aborted"` with `ErrorPayload(code="circuit_breaker_tripped", ...)`.
  - Once past the 5-sample threshold without 100% failure, the run never aborts for isolated failures.
- Extends `state["prediction_records"]` with batch results (pre-flight result + batch results).

**Circuit breaker implementation detail:**

```python
def _check_circuit_breaker(records: list[PredictionRecord], threshold: int = 5) -> bool:
    """Return True if the circuit breaker should trip.

    Trips if all of the first `threshold` records have status != 'success'.
    Returns False if fewer than `threshold` records exist (not enough data).
    """
    if len(records) < threshold:
        return False
    first_n = records[:threshold]
    return all(r.status != "success" for r in first_n)
```

**Node 6: `score_predictions`**

```python
async def score_predictions(state: EvaluatorState) -> dict:
    """Score each successful prediction using the scoring router.

    Sets: score_results.
    Never aborts the run — per-sample scorer failures are recorded
    as failed ScoreBreakdown entries.
    """
    ...
```

- Iterates over `state["prediction_records"]` where `status="success"`.
- Calls `scoring_router.route_and_score(record)` for each (implemented in Phase 5).
- Catches per-sample scorer exceptions and records a failed `ScoreBreakdown`.
- Does **not** abort the run on any scorer failure.
- In this phase, the scorer router is called as a dependency — the actual scorer implementations are Phase 5. Tests in this phase mock the scorer router.

**Node 7: `persist_audit_artifacts`**

```python
async def persist_audit_artifacts(state: EvaluatorState) -> dict:
    """Write per-sample audit rows to Delta Lake.

    Sets: audit_records, status.
    Fatal: Delta write failure sets status="failed" after 3 retries.
    """
    ...
```

- Constructs `AuditLogRecord` for each prediction+score pair.
- Calls `DeltaAuditWriter.write_batch(records)` (implemented in Phase 6).
- Retries Delta write 3x with exponential backoff (using `tenacity`).
- Delta write failure after retries is **fatal** — sets `status="failed"`.
- In this phase, the Delta writer is mocked in tests.

**Node 8: `publish_mlflow_summary`**

```python
async def publish_mlflow_summary(state: EvaluatorState) -> dict:
    """Compute run summary, log to MLflow, and persist local cache.

    Sets: summary, status.
    Non-fatal: MLflow failure is logged as a warning, does not fail the run.
    """
    ...
```

- Computes `EvaluationRunSummary` from prediction records, scores, and thresholds.
- `metric_summary` always contains all 6 keys (unused scorers = `0.0`).
- `status` is determined by comparing error rates against `agent_config.error_thresholds`:
  - `failure_count / total_samples >= critical_rate` → `"critical"`
  - `failure_count / total_samples >= warning_rate` → `"warning"`
  - Otherwise → `"passed"`
- Calls `MLflowLogger.log_run(summary, ...)` (implemented in Phase 6).
- Writes `./data/runs/{run_id}.json` local cache.
- MLflow failure is **non-fatal**: logged as a run warning, appended to `errors`.
- Local cache failure is **non-fatal**.
- Sets final `status="completed"` (unless already set to `"critical"` or `"warning"` by threshold logic — note: the summary `status` field captures threshold result; the graph `status` captures run completion state).

**Clarification — `state["status"]` vs `summary.status`:**

| Field | Values | Meaning |
|---|---|---|
| `state["status"]` | `running`, `completed`, `failed`, `aborted` | Run lifecycle — did the graph finish? |
| `summary.status` | `passed`, `warning`, `critical`, `systemic_failure` | Quality verdict — did the agent pass? |

- Graph sets `state["status"] = "completed"` when it reaches `publish_mlflow_summary` and finishes without fatal error.
- `summary.status` reflects the quality assessment based on thresholds.
- If the run was aborted (circuit breaker / pre-flight), `summary.status = "systemic_failure"` and `state["status"] = "aborted"`.

### 4.3 Graph Compilation — `src/agent/evaluator_graph.py`

```python
"""Evaluator LangGraph StateGraph — deterministic DAG."""

from langgraph.graph import StateGraph, END
from src.agent.state import EvaluatorState


def build_graph() -> StateGraph:
    """Build and compile the evaluator StateGraph.

    Returns a compiled graph ready for invocation.
    """
    ...


async def run_evaluation(
    agent_name: str,
    run_id: str,
    max_samples: int | None = None,
    semantic_judge_enabled: bool = False,
    fail_on_critical: bool = True,
) -> EvaluatorState:
    """Execute a full evaluation run.

    This is the single entry point used by both the API and CLI layers.

    Args:
        agent_name: Name of the agent to evaluate (must exist in agents.yaml).
        run_id: Unique identifier for this evaluation run.
        max_samples: Optional sample cap.
        semantic_judge_enabled: Whether to enable semantic judge scoring.
        fail_on_critical: Whether to raise on critical threshold breach.

    Returns:
        Final EvaluatorState with summary, audit records, and any errors.
    """
    ...
```

**Graph wiring:**

```
load_agent_config
    │
    ▼
fetch_golden_dataset ──[fail]──► END (status=failed)
    │
    ▼
normalize_samples ─────[fail]──► END (status=failed)
    │
    ▼
pre_flight_check ──────[abort]─► END (status=aborted)
    │
    ▼
run_predictions_batch ─[abort]─► END (status=aborted)
    │
    ▼
score_predictions
    │
    ▼
persist_audit_artifacts ─[fail]► END (status=failed)
    │
    ▼
publish_mlflow_summary
    │
    ▼
END (status=completed)
```

**Conditional edge implementation:**

After nodes that can fail/abort, add a conditional edge that checks `state["status"]`:

```python
def _should_continue(state: EvaluatorState) -> str:
    """Return 'continue' or 'end' based on current run status."""
    if state.get("status") in ("failed", "aborted"):
        return "end"
    return "continue"
```

Each conditional edge uses this pattern:
- `"continue"` → next node in sequence.
- `"end"` → `END`.

**Rules:**

- `build_graph()` returns a **compiled** graph (call `.compile()` before returning).
- `run_evaluation()` creates the initial state dict, invokes the compiled graph, and returns the final state.
- All node functions are `async` — use `langgraph`'s async invocation.
- The graph must be importable and compilable without live Databricks, MLflow, or HTTP connections. Dependencies are resolved at invocation time, not at import time.
- No business logic lives in `evaluator_graph.py` — it only wires nodes and edges.
- No orchestration logic lives in `src/api/main.py` or `src/cli/runner.py` — they call `run_evaluation()` only.

---

## TDD and Smoke-Test Gate

### Test 1: State Model — `tests/test_graph.py`

```python
"""Tests for the evaluator LangGraph runtime."""


def test_evaluator_state_partial_update():
    """EvaluatorState supports partial updates (total=False)."""
    from src.agent.state import EvaluatorState
    # Create a partial state with only run_id and agent_name
    state: EvaluatorState = {"run_id": "r001", "agent_name": "profiling"}
    assert state["run_id"] == "r001"
    assert "config" not in state  # Not set yet — partial is OK
```

### Test 2: Graph Happy Path — `tests/test_graph.py`

```python
@pytest.mark.asyncio
async def test_graph_happy_path():
    """Full graph traversal with mocked dependencies produces a completed summary."""
    # Mock: config loader returns valid profiling config
    # Mock: client.fetch_dataset returns 3 valid samples
    # Mock: client.execute_sample returns success PredictionRecords
    # Mock: scoring_router returns ScoreBreakdown with score=1.0
    # Mock: DeltaAuditWriter.write_batch succeeds
    # Mock: MLflowLogger.log_run succeeds
    # Invoke: run_evaluation("profiling", "test-run-001")
    # Assert: final state status == "completed"
    # Assert: summary is not None
    # Assert: summary.status == "passed"
    # Assert: len(prediction_records) == 3
    ...
```

### Test 3: Graph Failure Paths — `tests/test_graph.py`

```python
@pytest.mark.asyncio
async def test_graph_unknown_agent():
    """Unknown agent_name fails fast at load_agent_config."""
    # Invoke: run_evaluation("nonexistent_agent", "test-run-002")
    # Assert: status == "failed"
    # Assert: errors contain "unknown_agent"
    ...


@pytest.mark.asyncio
async def test_graph_dataset_fetch_failure():
    """Dataset fetch failure fails fast — no scoring or persistence attempted."""
    # Mock: client.fetch_dataset raises DatasetFetchError
    # Assert: status == "failed"
    # Assert: prediction_records is empty or missing
    ...


@pytest.mark.asyncio
async def test_graph_empty_dataset_after_normalization():
    """If all samples are invalid, graph fails fast after normalize."""
    # Mock: client.fetch_dataset returns samples with invalid evaluation_types
    # Assert: status == "failed"
    # Assert: errors contain normalization rejections
    ...


@pytest.mark.asyncio
async def test_graph_preflight_failure_aborts():
    """Pre-flight check failure aborts as systemic_failure."""
    # Mock: client.execute_sample returns status="error" for the first sample
    # Assert: status == "aborted"
    # Assert: no batch execution attempted
    ...


@pytest.mark.asyncio
async def test_graph_circuit_breaker_trips():
    """Circuit breaker trips when first 5 batch samples all fail."""
    # Mock: pre-flight succeeds (1 sample), then next 5 all fail
    # Assert: status == "aborted"
    # Assert: errors contain "circuit_breaker_tripped"
    ...


@pytest.mark.asyncio
async def test_graph_partial_batch_failure_continues():
    """Partial batch failures still produce scores for successful samples."""
    # Mock: 10 samples, 2 fail, 8 succeed
    # Assert: status == "completed"
    # Assert: score_results has entries for the 8 successful samples
    ...


@pytest.mark.asyncio
async def test_graph_delta_failure_is_fatal():
    """Delta write failure after retries sets status to failed."""
    # Mock: all execution and scoring succeeds
    # Mock: DeltaAuditWriter.write_batch raises after retries
    # Assert: status == "failed"
    ...


@pytest.mark.asyncio
async def test_graph_mlflow_failure_is_nonfatal():
    """MLflow failure is logged as warning, does not fail the run."""
    # Mock: all execution, scoring, and Delta persistence succeeds
    # Mock: MLflowLogger.log_run raises
    # Assert: status == "completed"
    # Assert: errors contain MLflow warning
    ...
```

### Test 4: Circuit Breaker Unit — `tests/test_error_scenarios.py`

```python
def test_circuit_breaker_trips_at_100_percent_failure():
    """Circuit breaker returns True when all first 5 records fail."""
    from src.agent.nodes import _check_circuit_breaker
    from src.models.evaluation_models import PredictionRecord
    records = [_make_failed_record(f"s{i}") for i in range(5)]
    assert _check_circuit_breaker(records, threshold=5) is True


def test_circuit_breaker_does_not_trip_on_partial_failure():
    """Circuit breaker returns False when some of first 5 succeed."""
    from src.agent.nodes import _check_circuit_breaker
    records = [_make_failed_record("s0")] * 4 + [_make_success_record("s4")]
    assert _check_circuit_breaker(records, threshold=5) is False


def test_circuit_breaker_does_not_trip_below_threshold():
    """Circuit breaker returns False when fewer than threshold records exist."""
    from src.agent.nodes import _check_circuit_breaker
    records = [_make_failed_record(f"s{i}") for i in range(3)]
    assert _check_circuit_breaker(records, threshold=5) is False
```

### Test 5: Pre-flight Inclusion — `tests/test_graph.py`

```python
@pytest.mark.asyncio
async def test_preflight_result_included_in_predictions():
    """Pre-flight sample result is included in final prediction_records."""
    # Mock: 3 samples, pre-flight on first succeeds, batch on remaining 2 succeeds
    # Assert: len(prediction_records) == 3
    # Assert: prediction_records[0].sample_id == first sample's ID
    ...
```

### Smoke Commands

```bash
# Run all Phase 4 tests
pytest tests/test_graph.py -v
pytest tests/test_error_scenarios.py -v

# Quick validation: graph compiles without live dependencies
python -c "from src.agent.evaluator_graph import build_graph; g = build_graph(); print('graph compiled')"

# Phase 1 + 2 + 3 regression check
pytest tests/test_config.py tests/test_scorers.py tests/test_client.py tests/test_api.py::test_health_endpoint -v
```

---

## Move-On Criteria

All of the following must be true before starting Phase 5:

- [ ] `src/agent/state.py` defines `EvaluatorState` as a `TypedDict` with all required fields.
- [ ] `src/agent/nodes.py` implements all 8 node functions (`load_agent_config`, `fetch_golden_dataset`, `normalize_samples_node`, `pre_flight_check`, `run_predictions_batch_node`, `score_predictions`, `persist_audit_artifacts`, `publish_mlflow_summary`).
- [ ] `src/agent/evaluator_graph.py` compiles a `StateGraph` with all 8 nodes and 4 conditional abort edges.
- [ ] `run_evaluation()` accepts `agent_name`, `run_id`, `max_samples`, `semantic_judge_enabled`, `fail_on_critical` and returns the final `EvaluatorState`.
- [ ] Pre-flight check executes exactly one sample and aborts on failure.
- [ ] Pre-flight result is included in downstream `prediction_records` (not discarded).
- [ ] Circuit breaker trips at 100% failure after first 5 batch samples.
- [ ] Circuit breaker does not trip on partial failure or below threshold.
- [ ] `max_samples` truncation is applied during `normalize_samples_node`.
- [ ] Delta and MLflow dependencies are mocked in all tests — no live connections required.
- [ ] `pytest tests/test_graph.py tests/test_error_scenarios.py -v` passes.
- [ ] Phase 1, 2, and 3 smoke tests still pass (no regressions).

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- Scorer algorithms (schema, logic, SQL, fuzzy, semantic) — Phase 5. Mock the scoring router.
- Delta audit writer implementation — Phase 6. Mock `DeltaAuditWriter`.
- MLflow logger implementation — Phase 6. Mock `MLflowLogger`.
- Structured logging configuration — Phase 6.
- FastAPI endpoints (`POST /evaluate`, `GET /jobs`) — Phase 7.
- CLI implementation — Phase 7.
- E2E tests with mock agent server — Phase 8.

---

## Task Card Reference

This phase is implemented by the graph portion of: [`tasks/04-graph-and-scorers.md`](tasks/04-graph-and-scorers.md)
