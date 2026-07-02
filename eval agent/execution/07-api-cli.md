# Phase 7: API & CLI

## Purpose

Expose the LangGraph evaluation runtime through two entrypoints — a FastAPI async API and a synchronous CLI — so that the evaluator can be triggered by both automated callers and human operators. After this phase completes, `POST /evaluate/{agent_name}` fires a background evaluation and returns a `job_id`, `GET /jobs/{job_id}` retrieves the result from local cache, and `eval-agent --agent profiling` runs a synchronous evaluation from the terminal.

Both entrypoints call the same `run_evaluation()` function — no business logic is duplicated.

---

## Inputs

| Input | Location |
|---|---|
| API mode (async) | `00-decisions-to-lock.md` — Decision 1 |
| Endpoint list and response models | `00-decisions-to-lock.md` — Decision 2 |
| `EvaluationRunRequest` | `src/models/evaluation_models.py` (Phase 2) |
| `EvaluationRunResponse` | `src/models/evaluation_models.py` (Phase 2) |
| `EvaluationRunSummary` | `src/models/evaluation_models.py` (Phase 2) |
| `run_evaluation()` | `src/agent/evaluator_graph.py` (Phase 4) |
| Semantic judge default | `00-decisions-to-lock.md` — Decision 9 |
| Local run cache | `00-decisions-to-lock.md` — Decision 10 |

**Prior phases required:** Phase 6 must be complete (Delta writer, MLflow logger, structured logging, and local cache all implemented and tested).

---

## Components

### 7.1 FastAPI — `src/api/main.py`

Replace the Phase 1 minimal boot with the full API implementation.

**Interface:**

```python
"""Agent 7: Auditor — FastAPI entrypoint."""

import os, uuid, json
from pathlib import Path
from fastapi import FastAPI, BackgroundTasks, HTTPException
from src.models.evaluation_models import (
    EvaluationRunRequest, EvaluationRunResponse, EvaluationRunSummary,
)
from src.agent.evaluator_graph import run_evaluation

app = FastAPI(title="Agent 7: Auditor", version="0.1.0")
DATA_DIR = Path("./data/runs")

@app.post("/evaluate/{agent_name}", response_model=EvaluationRunResponse)
async def evaluate_agent(
    agent_name: str, request: EvaluationRunRequest, background_tasks: BackgroundTasks,
):
    """Trigger an async evaluation run. Returns job_id immediately."""
    ...

@app.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Return summary from ./data/runs/{job_id}.json or 404."""
    ...

@app.get("/health")
async def health():
    """Return agent metadata, version, MLflow URI, semantic judge status."""
    ...
```

**Rules:**

- `POST /evaluate/{agent_name}`:
  - `agent_name` from URL path is authoritative — overrides `request.agent_name`.
  - Generates `job_id` and `run_id` via `uuid.uuid4()`.
  - When `request.max_samples` is `None`, default to `20`. Defaulting happens here, **not** in the model.
  - When `request.semantic_judge_enabled` is `None`, resolve from `SEMANTIC_JUDGE_ENABLED` env var.
  - Returns `EvaluationRunResponse(job_id=..., status="accepted", message="Evaluation started")`.
  - Adds background task calling `run_evaluation()`. Do **not** use `run_in_threadpool` (Decision 1).

- Background task (`_run_background_evaluation`):
  - Calls `run_evaluation(agent_name, run_id, max_samples, semantic_judge_enabled, fail_on_critical)`.
  - Writes `EvaluationRunSummary` to `./data/runs/{job_id}.json` after completion.
  - On graph failure/abort, writes partial state to cache so `GET /jobs/{job_id}` can report it.
  - Catches unhandled exceptions, logs via `structlog`, writes error to cache.

- `GET /jobs/{job_id}`:
  - Reads `./data/runs/{job_id}.json`. Returns content or `404` with `{"code":"job_not_found","message":"No job found with id {job_id}"}`.

- `GET /health`:
  - Returns: `agent`, `version`, `status`, `mlflow_tracking_uri`, `mlflow_experiment`, `semantic_judge_enabled`, `semantic_judge_model`.

### 7.2 CLI — `src/cli/runner.py`

Replace the Phase 1 stub with the full CLI.

**Interface:**

```python
"""Agent 7: Auditor — CLI entrypoint."""

import argparse, asyncio, uuid, sys, json
from src.agent.evaluator_graph import run_evaluation
from src.observability.structured_logging import configure_logging

def main():
    """Parse arguments and run a synchronous evaluation."""
    ...

def _parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    ...
```

**Flags:**

| Flag | Type | Default | Description |
|---|---|---|---|
| `--agent` | `str` | Required | Agent name from `agents.yaml` |
| `--max-samples` | `int` | `None` (uncapped) | Max samples to evaluate |
| `--fail-on-critical` | `bool` | `True` | Exit non-zero on critical/systemic_failure |
| `--semantic-judge-enabled` | `bool` | env-derived | Enable semantic judge |

**Rules:**

- **Synchronous:** Uses `asyncio.run(run_evaluation(...))`.
- **No default sample cap** when `--max-samples` is omitted. Different from API's default of `20`.
- **Exit code:** `1` if `--fail-on-critical` and summary status is `critical` or `systemic_failure`; `0` otherwise.
- **Output:** Print `EvaluationRunSummary` as JSON to stdout. All other logging via `structlog`.
- Calls `configure_logging()` at start.

---

## TDD and Smoke-Test Gate

### Test 1: API Endpoints — `tests/test_api.py`

```python
"""Tests for FastAPI endpoints."""
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
from src.api.main import app

client = TestClient(app)

def test_evaluate_returns_accepted():
    """POST /evaluate/{agent_name} returns status='accepted' with job_id."""
    with patch("src.api.main.run_evaluation", new_callable=AsyncMock):
        response = client.post("/evaluate/profiling", json={"agent_name": "profiling"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "accepted"
        assert "job_id" in data
        assert data["message"] == "Evaluation started"

def test_evaluate_defaults_max_samples_to_20():
    """When max_samples omitted, API defaults it to 20."""
    # Mock run_evaluation, verify max_samples=20 passed to background task
    ...

def test_evaluate_respects_explicit_max_samples():
    """When max_samples=50, API passes 50 through."""
    ...

def test_evaluate_agent_name_from_path():
    """agent_name from URL path overrides request body."""
    ...

def test_get_job_not_found():
    """GET /jobs/{job_id} returns 404 for nonexistent job."""
    response = client.get("/jobs/nonexistent-id")
    assert response.status_code == 404
    assert response.json()["code"] == "job_not_found"

def test_get_job_found():
    """GET /jobs/{job_id} returns summary from cache file."""
    # Write a test cache file, then GET it
    ...

def test_health_endpoint_full():
    """GET /health returns metadata, MLflow URI, semantic judge status."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["agent"] == "auditor"
    assert data["version"] == "0.1.0"
    assert "mlflow_tracking_uri" in data
    assert isinstance(data["semantic_judge_enabled"], bool)
```

### Test 2: CLI — `tests/test_cli.py`

```python
"""Tests for the CLI runner."""
from unittest.mock import patch, AsyncMock, MagicMock
import pytest, sys

def test_cli_calls_run_evaluation():
    """CLI invokes run_evaluation with correct agent_name."""
    with patch("src.cli.runner.run_evaluation", new_callable=AsyncMock) as mock:
        mock.return_value = _make_mock_state()
        from src.cli.runner import main
        with patch.object(sys, "argv", ["eval-agent", "--agent", "profiling"]):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 0

def test_cli_no_default_max_samples():
    """CLI does not default max_samples when omitted."""
    # Assert max_samples=None passed to run_evaluation
    ...

def test_cli_explicit_max_samples():
    """CLI passes --max-samples 50 to run_evaluation."""
    ...

def test_cli_fail_on_critical_exit_code():
    """CLI exits 1 on critical when --fail-on-critical true."""
    with patch("src.cli.runner.run_evaluation", new_callable=AsyncMock) as mock:
        mock.return_value = _make_mock_state(summary_status="critical")
        with patch.object(sys, "argv", ["eval-agent", "--agent", "profiling"]):
            with pytest.raises(SystemExit) as exc:
                from src.cli.runner import main
                main()
            assert exc.value.code == 1

def test_cli_no_fail_on_critical():
    """CLI exits 0 when --fail-on-critical false, even on critical."""
    ...

def _make_mock_state(summary_status="passed"):
    return {
        "run_id": "test-run", "agent_name": "profiling", "status": "completed",
        "summary": MagicMock(
            status=summary_status,
            model_dump=lambda: {"status": summary_status, "run_id": "test-run"},
        ),
        "errors": [],
    }
```

### Smoke Commands

```bash
# Phase 7 tests
pytest tests/test_api.py tests/test_cli.py -v

# API boots with all endpoints
python -c "
from fastapi.testclient import TestClient
from src.api.main import app
c = TestClient(app)
print('health:', c.get('/health').status_code)
print('404 job:', c.get('/jobs/fake').status_code)
"

# CLI help
python -m src.cli.runner --help

# Phase 1-6 regression
pytest tests/test_config.py tests/test_client.py tests/test_scorers.py tests/test_graph.py tests/test_delta_logger.py -v
```

---

## Move-On Criteria

- [ ] `POST /evaluate/{agent_name}` returns `EvaluationRunResponse` with `job_id` and `status="accepted"`.
- [ ] Background task uses `run_evaluation()` via `BackgroundTasks`, not `run_in_threadpool`.
- [ ] API defaults `max_samples` to `20` when omitted.
- [ ] `GET /jobs/{job_id}` returns summary from cache or `404`.
- [ ] `GET /health` returns metadata, MLflow URI, semantic judge status.
- [ ] CLI implements `--agent`, `--max-samples`, `--fail-on-critical`, `--semantic-judge-enabled`.
- [ ] CLI has no default sample cap.
- [ ] CLI exits `1` on critical/systemic_failure when `--fail-on-critical` is `true`.
- [ ] Both call `run_evaluation()` — no duplicated logic.
- [ ] `pytest tests/test_api.py tests/test_cli.py -v` passes.
- [ ] Phase 1–6 tests still pass.

---

## Out Of Scope

- Scorer logic — Phase 5.
- Delta/MLflow changes — Phase 6.
- E2E tests with mock server — Phase 8.
- Documentation — Phase 8.

---

## Task Card Reference

This phase is implemented by the API & CLI portion of: [`tasks/05-persistence-api-cli.md`](tasks/05-persistence-api-cli.md)
