# Phase 3: Audit Client & Batch Engine

## Purpose

Build the HTTP client and bounded-concurrency batch execution engine as standalone, testable components. After this phase completes, the evaluator can fetch golden datasets from audited agents, execute samples with retries, and collect structured prediction records — all without any LangGraph wiring, scorer logic, or persistence.

This phase removes the risk of discovering HTTP, retry, or concurrency bugs after the graph is already in place.

---

## Inputs

| Input | Location |
|---|---|
| Agent client spec | Product Spec §Phase 3 — `agent_client.py` |
| Batch evaluator spec | Product Spec §Phase 3 — `batch_evaluator.py` |
| Resource guards | Product Spec §Phase 3 — Review Fix: Resource guards |
| Retry policy config | Product Spec §Phase 2 — `RetryPolicyConfig` |
| Batch execution config | Product Spec §Phase 2 — `BatchExecutionConfig` |
| Locked decisions | `00-decisions-to-lock.md` — Decisions 4, 5, 7, 11 |

**Prior phases required:** Phase 2 must be complete (all Pydantic models, config loader, and normalization logic implemented and tested).

---

## Components

### 3.1 Agent Client — `src/clients/agent_client.py`

Implement an async HTTP client that encapsulates all communication with audited agents.

**Custom exception:**

```python
class DatasetFetchError(Exception):
    """Raised when the dataset fetch fails after all retries."""

    def __init__(self, agent_name: str, url: str, reason: str):
        self.agent_name = agent_name
        self.url = url
        self.reason = reason
        super().__init__(f"Dataset fetch failed for {agent_name} at {url}: {reason}")
```

**Client interface:**

```python
class AuditAgentClient:
    """Async client for fetching datasets and executing samples against audited agents."""

    def __init__(self, retry_config: RetryPolicyConfig, timeout_seconds: int = 60):
        """Initialize with retry policy and request timeout.

        Creates an internal httpx.AsyncClient instance.
        """
        ...

    async def fetch_dataset(self, agent_config: AuditedAgentConfig) -> list[dict]:
        """Fetch the golden dataset from GET {url}{endpoints.dataset}.

        Returns:
            Raw list of dicts (bare JSON list per Audit Contract).

        Raises:
            DatasetFetchError: After retry exhaustion on timeout/connection/5xx.
            DatasetFetchError: On empty or non-list response body.
        """
        ...

    async def execute_sample(
        self,
        agent_config: AuditedAgentConfig,
        sample: EvaluationSample,
        run_id: str,
    ) -> PredictionRecord:
        """Execute a single sample against the audited agent's execution endpoint.

        POST {url}{endpoints.execution} with sample.input as the JSON body.

        Always returns a PredictionRecord — never raises for individual sample
        failures. HTTP errors and timeouts are captured as structured
        PredictionRecord with status="error" or status="timeout".
        """
        ...

    async def close(self):
        """Close the underlying httpx.AsyncClient."""
        ...
```

**Rules:**

- Use `httpx.AsyncClient` as the HTTP transport.
- `fetch_dataset` constructs the full URL as `{agent_config.url}{agent_config.endpoints.dataset}`.
- `execute_sample` constructs the full URL as `{agent_config.url}{agent_config.endpoints.execution}`.
- All execution requests (`execute_sample`) must include the HTTP header `request_source: auditor`.
- `fetch_dataset` must **not** include the `request_source` header — it is a read-only contract endpoint.
- Per-sample latency must be measured (wall-clock, in milliseconds) and recorded in `PredictionRecord.latency_ms`.
- `execute_sample` must **never** raise an exception. All failures are captured as a structured `PredictionRecord` with `status="error"` or `status="timeout"`.
- `fetch_dataset` **may** raise `DatasetFetchError` after retry exhaustion — the graph node handles this as a run-level failure.
- The client must support use as an async context manager (`async with`) for proper resource cleanup, or expose an explicit `close()` method.

**Retry policy (via `tenacity`):**

| Setting | Value | Source |
|---|---|---|
| Max attempts | `retry_config.max_attempts` (default `3`) | `RetryPolicyConfig` |
| Backoff | Exponential with multiplier `retry_config.backoff_multiplier` (default `2`) | `RetryPolicyConfig` |
| Max wait | `retry_config.max_wait_seconds` (default `30`) seconds | `RetryPolicyConfig` |
| Retry on | `httpx.TimeoutException`, `httpx.ConnectError`, HTTP 5xx, HTTP 429 | Decision 11 |
| Do not retry on | HTTP 4xx (except 429), successful responses, `DatasetFetchError` post-exhaustion | Decision 11 |

- Use `tenacity.retry` decorator or an equivalent wrapper. Do not hand-roll retry loops.
- Apply retry to both `fetch_dataset` and `execute_sample` internal HTTP calls.
- For `execute_sample`, retry is applied to the raw HTTP call. On final failure, the method still returns a `PredictionRecord` (not an exception).

**`PredictionRecord` construction rules:**

| Scenario | `status` | `prediction` | `error` | `latency_ms` | `retry_count` |
|---|---|---|---|---|---|
| Successful response (2xx with valid JSON) | `"success"` | Parsed response JSON body | `None` | Actual | Actual retries used |
| Timeout after retries | `"timeout"` | `None` | `ErrorPayload` as dict | Total elapsed | Total attempts − 1 |
| Connection/HTTP error after retries | `"error"` | `None` | `ErrorPayload` as dict | Total elapsed | Total attempts − 1 |
| Non-JSON success response body | `"error"` | `None` | `ErrorPayload` as dict | Actual | 0 |

- `run_id`, `agent_name`, `sample_id`, `evaluation_type`, and `target` are always populated from the input arguments, regardless of success or failure.
- `request_source` is always `"auditor"`.
- `error` field, when present, must be a dict representation of an `ErrorPayload` (i.e., `ErrorPayload(...).model_dump()`).

### 3.2 Batch Evaluator — `src/utils/batch_evaluator.py`

Implement bounded async batch execution that processes all samples through the agent client.

**Interface:**

```python
"""Bounded async batch execution for evaluation samples."""


async def run_predictions_batch(
    client: AuditAgentClient,
    agent_config: AuditedAgentConfig,
    samples: list[EvaluationSample],
    batch_config: BatchExecutionConfig,
    run_id: str,
) -> list[PredictionRecord]:
    """Execute all samples against the audited agent with bounded concurrency.

    Args:
        client: The initialized AuditAgentClient.
        agent_config: Target agent configuration.
        samples: Validated evaluation samples to execute.
        batch_config: Concurrency and timeout settings.
        run_id: Current evaluation run ID.

    Returns:
        List of PredictionRecords in the same order as input samples.
        Failed samples have status="error" or status="timeout".
        Uncaught exceptions are converted to error PredictionRecords.
    """
    ...
```

**Rules:**

- Use `asyncio.Semaphore(batch_config.max_concurrent_requests)` for concurrency control.
- Use `asyncio.gather(*tasks, return_exceptions=True)` to collect results.
- **Ordering:** Output list must maintain the same positional order as the input `samples` list.
- **Exception safety:** If `asyncio.gather` returns an `Exception` object for any task, convert it to a `PredictionRecord` with `status="error"` and a structured `ErrorPayload` in the `error` field. The batch must never raise.
- Do **not** implement circuit breaker logic in this module — the circuit breaker lives in the `run_predictions_batch` graph node (Phase 4). This module is a pure concurrency wrapper.
- Do **not** implement pre-flight check logic here — that is a separate graph node (Phase 4).

**Concurrency defaults (from `BatchExecutionConfig`):**

- `max_concurrent_requests: 10`
- `timeout_seconds: 60`

### 3.3 Package Exports — `src/clients/__init__.py`

Update the clients package `__init__.py` to export `DatasetFetchError` and `AuditAgentClient`:

```python
from src.clients.agent_client import AuditAgentClient, DatasetFetchError

__all__ = ["AuditAgentClient", "DatasetFetchError"]
```

---

## TDD and Smoke-Test Gate

### Test 1: Dataset Fetch — `tests/test_client.py`

```python
"""Tests for AuditAgentClient dataset fetch and execution behavior."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.models.config_models import (
    AuditedAgentConfig,
    AgentEndpointConfig,
    ThresholdConfig,
    RetryPolicyConfig,
)


@pytest.fixture
def profiling_config():
    """Return a valid AuditedAgentConfig for profiling."""
    return AuditedAgentConfig(
        url="http://localhost:8001",
        endpoints=AgentEndpointConfig(dataset="/eval/dataset", execution="/profile"),
        error_thresholds=ThresholdConfig(warning_rate=0.1, critical_rate=0.3),
    )


@pytest.fixture
def retry_config():
    return RetryPolicyConfig()


# --- Dataset fetch tests ---


@pytest.mark.asyncio
async def test_fetch_dataset_success(profiling_config, retry_config):
    """Successful dataset fetch returns a list of dicts."""
    mock_response_data = [
        {"sample_id": "s001", "input": {}, "expected_output": {}, "evaluation_type": "schema_only"}
    ]
    # Mock httpx to return mock_response_data as JSON
    # Assert: result is a list with one dict
    # Assert: result[0]["sample_id"] == "s001"
    ...


@pytest.mark.asyncio
async def test_fetch_dataset_retry_on_5xx(profiling_config, retry_config):
    """Client retries on HTTP 500 and succeeds on a subsequent attempt."""
    # Mock httpx to return 500 on first call, 200 with valid data on second
    # Assert: result is the valid list (retry succeeded)
    ...


@pytest.mark.asyncio
async def test_fetch_dataset_retry_on_timeout(profiling_config, retry_config):
    """Client retries on timeout and succeeds on a subsequent attempt."""
    # Mock httpx to raise TimeoutException on first call, succeed on second
    # Assert: result is the valid list
    ...


@pytest.mark.asyncio
async def test_fetch_dataset_retry_exhaustion(profiling_config, retry_config):
    """Client raises DatasetFetchError after all retries are exhausted."""
    from src.clients.agent_client import DatasetFetchError
    # Mock httpx to always return 500
    # Assert: raises DatasetFetchError
    ...


@pytest.mark.asyncio
async def test_fetch_dataset_empty_response(profiling_config, retry_config):
    """Client raises DatasetFetchError on empty list response."""
    from src.clients.agent_client import DatasetFetchError
    # Mock httpx to return 200 with empty list []
    # Assert: raises DatasetFetchError
    ...


@pytest.mark.asyncio
async def test_fetch_dataset_non_list_response(profiling_config, retry_config):
    """Client raises DatasetFetchError when response is not a JSON list."""
    from src.clients.agent_client import DatasetFetchError
    # Mock httpx to return 200 with a dict instead of a list
    # Assert: raises DatasetFetchError
    ...
```

### Test 2: Execution Requests — `tests/test_client.py` (continued)

```python
@pytest.mark.asyncio
async def test_execute_sample_success(profiling_config, retry_config):
    """Successful execution returns PredictionRecord with status='success'."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx to return 200 with JSON prediction
    # Assert: record.status == "success"
    # Assert: record.prediction is not None
    # Assert: record.latency_ms > 0
    # Assert: record.request_source == "auditor"
    # Assert: record.error is None
    ...


@pytest.mark.asyncio
async def test_execute_sample_includes_auditor_header(profiling_config, retry_config):
    """Execution request must include request_source: auditor header."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx and capture the request
    # Assert: request headers contain "request_source" == "auditor"
    ...


@pytest.mark.asyncio
async def test_execute_sample_timeout(profiling_config, retry_config):
    """Timeout returns PredictionRecord with status='timeout', never raises."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx to always raise TimeoutException
    # Assert: record.status == "timeout"
    # Assert: record.prediction is None
    # Assert: record.error is not None
    # Assert: record.error["code"] is a string
    ...


@pytest.mark.asyncio
async def test_execute_sample_http_error(profiling_config, retry_config):
    """HTTP error returns PredictionRecord with status='error', never raises."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx to return 500 on all attempts
    # Assert: record.status == "error"
    # Assert: record.error is not None
    ...


@pytest.mark.asyncio
async def test_execute_sample_retry_on_429(profiling_config, retry_config):
    """Client retries on HTTP 429 and succeeds on subsequent attempt."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx to return 429 first, then 200
    # Assert: record.status == "success"
    # Assert: record.retry_count >= 1
    ...


@pytest.mark.asyncio
async def test_execute_sample_non_json_response(profiling_config, retry_config):
    """Non-JSON success response returns PredictionRecord with status='error'."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id"]},
        evaluation_type="schema_only",
    )
    # Mock httpx to return 200 with non-JSON body
    # Assert: record.status == "error"
    # Assert: record.error["code"] contains indication of parse failure
    ...
```

### Test 3: Batch Evaluator — `tests/test_client.py` (continued)

```python
@pytest.mark.asyncio
async def test_batch_preserves_ordering():
    """Batch results must be in the same order as input samples."""
    from src.models.config_models import BatchExecutionConfig
    from src.utils.batch_evaluator import run_predictions_batch
    # Create 5 samples with distinct sample_ids
    # Mock client.execute_sample to return records with matching sample_ids
    # Assert: [r.sample_id for r in results] == [s.sample_id for s in samples]
    ...


@pytest.mark.asyncio
async def test_batch_partial_failure():
    """Batch with some failing samples still returns all PredictionRecords."""
    from src.models.config_models import BatchExecutionConfig
    from src.utils.batch_evaluator import run_predictions_batch
    # Create 3 samples; mock client to succeed on 1st and 3rd, timeout on 2nd
    # Assert: len(results) == 3
    # Assert: results[0].status == "success"
    # Assert: results[1].status == "timeout"
    # Assert: results[2].status == "success"
    ...


@pytest.mark.asyncio
async def test_batch_exception_safety():
    """Uncaught exceptions in gather are converted to error PredictionRecords."""
    from src.models.config_models import BatchExecutionConfig
    from src.utils.batch_evaluator import run_predictions_batch
    # Mock client.execute_sample to raise an unexpected RuntimeError for one sample
    # Assert: corresponding result has status="error" with ErrorPayload
    # Assert: batch does not raise
    ...


@pytest.mark.asyncio
async def test_batch_bounded_concurrency():
    """Batch respects max_concurrent_requests semaphore limit."""
    from src.models.config_models import BatchExecutionConfig
    from src.utils.batch_evaluator import run_predictions_batch
    import asyncio
    # Create 10 samples with max_concurrent_requests=2
    # Track peak concurrent executions via a counter
    # Assert: peak concurrency never exceeds 2
    ...
```

### Smoke Commands

```bash
# Run all Phase 3 tests
pytest tests/test_client.py -v

# Quick validation: client module imports cleanly
python -c "from src.clients.agent_client import AuditAgentClient, DatasetFetchError; print('client OK')"

# Quick validation: batch evaluator imports cleanly
python -c "from src.utils.batch_evaluator import run_predictions_batch; print('batch OK')"

# Phase 1 + 2 regression check
pytest tests/test_config.py tests/test_scorers.py tests/test_api.py::test_health_endpoint -v
```

---

## Move-On Criteria

All of the following must be true before starting Phase 4:

- [ ] `src/clients/agent_client.py` implements `AuditAgentClient` with `fetch_dataset` and `execute_sample`.
- [ ] `DatasetFetchError` is defined and exported from `src/clients/`.
- [ ] `fetch_dataset` retries on timeout, connection error, 5xx, and 429, then raises `DatasetFetchError` on exhaustion.
- [ ] `fetch_dataset` raises `DatasetFetchError` on empty or non-list responses.
- [ ] `execute_sample` never raises — all failures become structured `PredictionRecord` with `status="error"` or `status="timeout"`.
- [ ] `execute_sample` attaches `request_source: auditor` header to every execution request.
- [ ] `execute_sample` measures and records `latency_ms` on every `PredictionRecord`.
- [ ] `src/utils/batch_evaluator.py` implements `run_predictions_batch` with `asyncio.Semaphore` bounded concurrency.
- [ ] Batch output preserves input ordering by `sample_id`.
- [ ] Uncaught exceptions in batch gather are converted to error `PredictionRecord`s — batch never raises.
- [ ] `pytest tests/test_client.py -v` passes — all dataset fetch, execution, and batch tests green.
- [ ] Phase 1 and Phase 2 smoke tests still pass (no regressions).

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- Circuit breaker logic — Phase 4 (`run_predictions_batch` graph node).
- Pre-flight check logic — Phase 4 (`pre_flight_check` graph node).
- LangGraph state, nodes, or graph wiring — Phase 4.
- Scorer logic or scoring router — Phase 5.
- Delta persistence or MLflow logging — Phase 6.
- FastAPI evaluation endpoints or CLI implementation — Phase 7.
- `max_samples` truncation — handled by the graph node in Phase 4, not by the batch evaluator.

---

## Task Card Reference

This phase is implemented by: [`tasks/03-client-and-batch.md`](tasks/03-client-and-batch.md)
