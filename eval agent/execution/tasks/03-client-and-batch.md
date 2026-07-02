# Task 3: Client And Batch Engine

## Scope

Implement the audited-agent HTTP client (`AuditAgentClient`) and the bounded async batch evaluator (`run_predictions_batch`). After this task, the evaluator can fetch golden datasets, execute samples with retries, and collect structured `PredictionRecord`s — all testable without LangGraph, scorers, or persistence.

## Owned Files

| File | Action |
|---|---|
| `src/clients/agent_client.py` | Replace stub with full implementation |
| `src/clients/__init__.py` | Add exports for `AuditAgentClient` and `DatasetFetchError` |
| `src/utils/batch_evaluator.py` | Replace stub with full implementation |
| `tests/test_client.py` | Replace stub with full test suite |

## Dependencies

| Dependency | Source |
|---|---|
| `RetryPolicyConfig` | `src/models/config_models.py` (Phase 2) |
| `BatchExecutionConfig` | `src/models/config_models.py` (Phase 2) |
| `AuditedAgentConfig` | `src/models/config_models.py` (Phase 2) |
| `EvaluationSample` | `src/models/evaluation_models.py` (Phase 2) |
| `PredictionRecord` | `src/models/evaluation_models.py` (Phase 2) |
| `ErrorPayload` | `src/models/evaluation_models.py` (Phase 2) |
| Phase 2 tests passing | `pytest tests/test_config.py tests/test_scorers.py -v` |

## Test-First Plan

Write all tests in `tests/test_client.py` before implementing the client or batch evaluator. Tests use mocked `httpx` responses — no live HTTP calls.

**Order:**

1. `test_fetch_dataset_success` — Mock `httpx` to return a JSON list. Assert result is a `list[dict]`.
2. `test_fetch_dataset_retry_on_5xx` — Mock first call as 500, second as 200. Assert success.
3. `test_fetch_dataset_retry_on_timeout` — Mock first call as `TimeoutException`, second as 200. Assert success.
4. `test_fetch_dataset_retry_exhaustion` — Mock all calls as 500. Assert `DatasetFetchError`.
5. `test_fetch_dataset_empty_response` — Mock 200 with `[]`. Assert `DatasetFetchError`.
6. `test_fetch_dataset_non_list_response` — Mock 200 with `{}`. Assert `DatasetFetchError`.
7. `test_execute_sample_success` — Mock 200 with JSON. Assert `PredictionRecord(status="success")`.
8. `test_execute_sample_includes_auditor_header` — Capture request. Assert header `request_source: auditor`.
9. `test_execute_sample_timeout` — Mock `TimeoutException`. Assert `PredictionRecord(status="timeout")`.
10. `test_execute_sample_http_error` — Mock 500 on all attempts. Assert `PredictionRecord(status="error")`.
11. `test_execute_sample_retry_on_429` — Mock 429 then 200. Assert `status="success"` and `retry_count >= 1`.
12. `test_execute_sample_non_json_response` — Mock 200 with non-JSON. Assert `PredictionRecord(status="error")`.
13. `test_batch_preserves_ordering` — 5 samples, assert output order matches input.
14. `test_batch_partial_failure` — 3 samples, 1 timeout. Assert all 3 returned.
15. `test_batch_exception_safety` — Mock unexpected exception. Assert error `PredictionRecord`.
16. `test_batch_bounded_concurrency` — 10 samples, `max_concurrent=2`. Assert peak concurrency ≤ 2.

## Implementation Notes

**`agent_client.py` implementation checklist:**

1. Define `DatasetFetchError` exception class.
2. Create `AuditAgentClient.__init__` — store `retry_config`, `timeout_seconds`, create `httpx.AsyncClient`.
3. Implement internal `_retry_request` helper using `tenacity.retry`:
   - Retry on: `httpx.TimeoutException`, `httpx.ConnectError`, HTTP 5xx, HTTP 429.
   - Config: `max_attempts`, `backoff_multiplier`, `max_wait_seconds` from `RetryPolicyConfig`.
4. Implement `fetch_dataset`:
   - `GET {url}{endpoints.dataset}`.
   - Validate response is a non-empty JSON list.
   - Raise `DatasetFetchError` on failure.
5. Implement `execute_sample`:
   - `POST {url}{endpoints.execution}` with `sample.input` as JSON body.
   - Include header `request_source: auditor`.
   - Measure `latency_ms` with `time.monotonic()`.
   - Catch all failures → return `PredictionRecord(status="error"|"timeout")`.
   - Never raise.
6. Implement `close()` to shut down the `httpx.AsyncClient`.

**`batch_evaluator.py` implementation checklist:**

1. Create semaphore: `asyncio.Semaphore(batch_config.max_concurrent_requests)`.
2. Create one coroutine per sample that acquires the semaphore before calling `client.execute_sample`.
3. Use `asyncio.gather(*tasks, return_exceptions=True)`.
4. Post-process: convert any `Exception` results to error `PredictionRecord`s.
5. Return results in input order.

## Smoke Test

```bash
# 1. Run all client and batch tests
pytest tests/test_client.py -v

# 2. Verify imports
python -c "from src.clients import AuditAgentClient, DatasetFetchError; print('OK')"
python -c "from src.utils.batch_evaluator import run_predictions_batch; print('OK')"

# 3. Regression check
pytest tests/test_config.py tests/test_scorers.py tests/test_api.py::test_health_endpoint -v
```

## Move-On Criteria

- [ ] All 16 tests in `tests/test_client.py` pass.
- [ ] `AuditAgentClient.fetch_dataset` retries on 5xx/429/timeout/connection error and raises `DatasetFetchError` on exhaustion.
- [ ] `AuditAgentClient.execute_sample` never raises — returns structured `PredictionRecord`.
- [ ] `execute_sample` includes `request_source: auditor` header.
- [ ] `run_predictions_batch` preserves input ordering and respects concurrency bound.
- [ ] Phase 1 and Phase 2 tests still pass.

## Out Of Scope

- Circuit breaker logic — Phase 4 graph node.
- Pre-flight check — Phase 4 graph node.
- `max_samples` truncation — Phase 4 normalize node.
- LangGraph wiring — Phase 4.
- Scorer logic — Phase 5.
- Delta/MLflow persistence — Phase 6.
- API/CLI endpoints — Phase 7.
