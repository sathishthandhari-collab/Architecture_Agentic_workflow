# Phase 8: Testing, Docs & Polish

## Purpose

Complete the test suite, write all human-facing documentation, and define the final verification matrix. After this phase completes, the `banking-eval-framework` repository is fully tested, documented, and ready for a v1 sign-off by any operator or LLM implementation agent.

This phase introduces no new feature behavior — only tests, docs, and polish for existing functionality.

---

## Inputs

| Input | Location |
|---|---|
| Test suite requirements | Product Spec §Phase 6 — Testing |
| README requirements | Product Spec §Phase 7 — README.md |
| `docs/audit_contract.md` requirements | Product Spec §Phase 7 — audit_contract.md |
| `docs/databricks_deployment.md` requirements | Product Spec §Phase 7 — databricks_deployment.md |
| `GEMINI.md` requirements | Product Spec §Phase 7 — GEMINI.md |
| Verification plan | Product Spec — Verification Plan |
| V1 exclusions | `00-decisions-to-lock.md` — Decision 12 |
| All locked decisions | `00-decisions-to-lock.md` — Decisions 1–12 |

**Prior phases required:** Phase 7 must be complete (API and CLI endpoints implemented and tested).

---

## Components

### 8.1 Test Suite Organization

The final test suite must be organized into 4 tiers:

| Tier | Marker | Requires Live Services | Default `pytest` Run |
|---|---|---|---|
| **Unit** | (none) | No | ✅ Included |
| **Integration (no-LLM)** | (none) | No | ✅ Included |
| **E2E** | (none) | No (uses mock server) | ✅ Included |
| **Databricks live** | `@pytest.mark.databricks` | Yes — `DATABRICKS_HOST`, `DATABRICKS_TOKEN` | ❌ Skipped unless `-m databricks` |
| **Semantic judge live** | `@pytest.mark.semantic` | Yes — `SEMANTIC_JUDGE_ENABLED=true`, `GEMINI_API_KEY` | ❌ Skipped unless `-m semantic` |

**`tests/conftest.py` additions:**

```python
"""Shared fixtures and markers for the test suite."""

import pytest
import os

def pytest_configure(config):
    config.addinivalue_line("markers", "databricks: requires live Databricks credentials")
    config.addinivalue_line("markers", "semantic: requires live semantic judge (LLM)")

@pytest.fixture
def mock_data_dir(tmp_path):
    """Provide a temporary data/runs directory for API cache tests."""
    runs_dir = tmp_path / "data" / "runs"
    runs_dir.mkdir(parents=True)
    return runs_dir
```

### 8.2 Mock Agent Server — `tests/mock_agent_server.py`

A minimal FastAPI app used exclusively by E2E tests. It simulates an audited agent.

```python
"""Mock audited agent server for E2E tests.

Implements the Audit Contract:
- GET /eval/dataset — returns bare JSON list of EvaluationSample dicts
- POST /profile — accepts sample input, returns a mock prediction
"""

from fastapi import FastAPI, Request

mock_app = FastAPI(title="Mock Profiling Agent")

GOLDEN_DATASET = [
    {
        "sample_id": "e2e-s001",
        "input": {"table": "accounts", "columns": ["id", "name", "balance"]},
        "expected_output": {"columns": ["id", "name", "balance"], "row_count": 100},
        "evaluation_type": "schema_only",
    },
    {
        "sample_id": "e2e-s002",
        "input": {"table": "transactions", "columns": ["tx_id", "amount"]},
        "expected_output": {"columns": ["tx_id", "amount"], "row_count": 50},
        "evaluation_type": "schema_only",
    },
    {
        "sample_id": "e2e-s003",
        "input": {"query": "SELECT id FROM accounts"},
        "expected_output": {"query": "SELECT id FROM accounts"},
        "evaluation_type": "fuzzy_match",
    },
]

@mock_app.get("/eval/dataset")
async def eval_dataset():
    """Return golden dataset as bare JSON list."""
    return GOLDEN_DATASET

@mock_app.post("/profile")
async def profile(request: Request):
    """Return a mock prediction for the given input."""
    body = await request.json()
    # Echo back a prediction matching the expected structure
    return {"columns": body.get("columns", []), "row_count": 100}
```

**Rules:**
- Used through in-process test setup (`TestClient` or `httpx.ASGITransport`), not as a separately deployed service.
- Must return valid `EvaluationSample` dicts from `GET /eval/dataset`.
- Must accept `POST /profile` and return a JSON response.
- At least 3 golden samples covering 2+ evaluation types.

### 8.3 E2E Test — `tests/test_audit_e2e.py`

```python
"""End-to-end evaluation test against mock agent server."""

import pytest
from unittest.mock import patch, MagicMock

@pytest.mark.asyncio
async def test_full_evaluation_against_mock_server():
    """Run a complete evaluation pipeline against the mock agent server.

    Flow:
    1. Start mock agent server in-process.
    2. Override agents.yaml config to point profiling agent at mock server.
    3. Call run_evaluation("profiling", ...).
    4. Assert: status is "completed".
    5. Assert: prediction_records has entries for all golden samples.
    6. Assert: score_results has scores for successful predictions.
    7. Assert: summary contains all 6 metric_summary keys.
    8. Assert: Delta write was called (mocked).
    9. Assert: MLflow log_run was called (mocked).
    """
    ...

@pytest.mark.asyncio
async def test_e2e_partial_failure():
    """E2E with one sample causing a timeout still scores other samples."""
    # Configure mock server to timeout on one specific sample
    # Assert: status is "completed" (not failed)
    # Assert: successful samples have scores
    # Assert: timed-out sample has status="timeout" in predictions
    ...

@pytest.mark.asyncio
async def test_e2e_summary_persisted_to_local_cache():
    """After E2E run, summary is written to ./data/runs/{run_id}.json."""
    # Run evaluation with mocked Delta/MLflow
    # Assert: file exists at expected path
    # Assert: file contains valid JSON with expected fields
    ...
```

**Rules:**
- Default path mocks Delta persistence and MLflow.
- Uses `httpx.ASGITransport` to route HTTP calls to the mock server.
- Tests the full graph traversal end-to-end.
- Must not require live Databricks or LLM credentials.

### 8.4 Databricks Live Test Path — `tests/test_delta_logger.py` (extended)

```python
@pytest.mark.databricks
def test_live_delta_write_and_readback():
    """Write audit records to dev catalog and read them back.

    Requires: DATABRICKS_HOST, DATABRICKS_TOKEN, APP_ENV=dev,
              TARGET_CATALOG, TARGET_SCHEMA.
    Skipped when credentials are absent.
    """
    # Create 2 test AuditLogRecords with unique run_id
    # Write via DeltaAuditWriter
    # Read back with .limit(DEV_READ_ROW_LIMIT)
    # Assert: records exist in the table
    # Cleanup: (optional) delete test records by run_id
    ...
```

**Rules:**
- Marker: `@pytest.mark.databricks`.
- Skipped without credentials — must not fail the default test suite.
- Only writes to the **dev** catalog.
- Readback applies `.limit(DEV_READ_ROW_LIMIT)` per Decision 6.

### 8.5 Optional Live Semantic Judge Path — `tests/test_scorers.py` (extended)

```python
@pytest.mark.semantic
def test_live_semantic_judge():
    """Run semantic judge against live Gemini API.

    Requires: SEMANTIC_JUDGE_ENABLED=true, GEMINI_API_KEY.
    """
    # Create a prediction/target pair with known semantic similarity
    # Call semantic_judge.score(prediction, target)
    # Assert: score is a float between 0.0 and 1.0
    # Assert: reasoning is a non-empty string
    ...
```

### 8.6 Documentation — `README.md`

Replace the Phase 1 skeleton with a full README containing:

1. **Project description** — one paragraph describing Agent 7's role.
2. **Architecture diagram** — Mermaid diagram showing the 8-node DAG.
3. **Quick start** — local setup instructions (`pip install`, `.env` setup, `uvicorn`).
4. **CLI examples** — `eval-agent --agent profiling`, `--max-samples 20`, `--fail-on-critical false`.
5. **API examples** — `POST /evaluate/profiling`, `GET /jobs/{job_id}`, `GET /health` with `curl`.
6. **MLflow usage** — how to view evaluation runs in Databricks MLflow.
7. **Known limitations** — v1 exclusions from Decision 12.

### 8.7 Documentation — `docs/audit_contract.md`

Must contain:
- Agent 7 consumes `GET /eval/dataset` from audited agents.
- Response is a bare JSON list of `EvaluationSample` objects.
- Execution calls must carry `request_source: auditor` header.
- Golden datasets live in audited agent repos, not in Agent 7.
- `EvaluationSample` field reference.
- Example dataset JSON.

### 8.8 Documentation — `docs/databricks_deployment.md`

Must contain:
- Single Databricks runtime for both `dev` and `prod`.
- `databricks-connect` setup instructions.
- Unity Catalog target configuration: `TARGET_CATALOG`, `TARGET_SCHEMA`.
- Dev/prod swap via `.env` only (`APP_ENV`, `TARGET_CATALOG`, `MLFLOW_EXPERIMENT_NAME`).
- Dev read-limiting rule: `DEV_READ_ROW_LIMIT`.
- Audit table derivation: `{TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log`.
- Databricks Jobs execution flow.
- No mention of serving endpoints.

### 8.9 Documentation — `GEMINI.md`

Must contain:
- Repo purpose in one short paragraph.
- Tech stack: `LangGraph`, `FastAPI`, `Pydantic`, `MLflow`, `Delta`, no `print()`.
- Deterministic scorer routing first; semantic judge only when explicitly enabled.
- `request_source: auditor` requirement on execution calls.
- Delta writes are append-only; never overwrite completed runs.
- Test commands: `pytest tests/ -v`, `pytest -m databricks -v`, etc.
- Known limitations / v1 out-of-scope (from Decision 12).
- No placeholder code allowed.

---

## TDD and Smoke-Test Gate

### Test Inventory (final)

| Test File | Tests | Tier |
|---|---|---|
| `tests/test_config.py` | Config, model, normalization, contract stubs | Unit |
| `tests/test_client.py` | HTTP client, batch evaluator | Unit |
| `tests/test_scorers.py` | All scorers, routing | Unit |
| `tests/test_graph.py` | Graph happy/failure paths, pre-flight, circuit breaker | Integration |
| `tests/test_error_scenarios.py` | Circuit breaker unit tests | Unit |
| `tests/test_delta_logger.py` | Delta writer (mocked + live) | Unit + Databricks |
| `tests/test_mlflow_logger.py` | MLflow logger (mocked) | Unit |
| `tests/test_api.py` | API endpoints | Integration |
| `tests/test_cli.py` | CLI invocation | Integration |
| `tests/test_audit_e2e.py` | Full E2E against mock server | E2E |

### Final Verification Matrix

The complete command sequence for v1 sign-off:

```bash
# ── Step 1: Unit + Integration (no live services) ──
pytest tests/ -v --ignore=tests/test_audit_e2e.py -m "not databricks and not semantic"

# ── Step 2: E2E against mock server ──
pytest tests/test_audit_e2e.py -v

# ── Step 3: Full default suite ──
pytest tests/ -v -m "not databricks and not semantic"

# ── Step 4: FastAPI boot check ──
uvicorn src.api.main:app --host 0.0.0.0 --port 8007 &
curl -s http://localhost:8007/health | python -m json.tool
curl -s -X POST http://localhost:8007/evaluate/profiling \
  -H "Content-Type: application/json" \
  -d '{"agent_name":"profiling"}' | python -m json.tool
# Stop uvicorn

# ── Step 5: CLI check ──
python -m src.cli.runner --help
python -m src.cli.runner --agent profiling --max-samples 5

# ── Step 6: Docker build (if available) ──
docker compose build
docker compose up -d
curl -s http://localhost:8007/health | python -m json.tool
docker compose down

# ── Step 7: Optional — Live Databricks ──
# Requires: DATABRICKS_HOST, DATABRICKS_TOKEN, APP_ENV=dev, TARGET_CATALOG, TARGET_SCHEMA
pytest -m databricks -v

# ── Step 8: Optional — Live Semantic Judge ──
# Requires: SEMANTIC_JUDGE_ENABLED=true, GEMINI_API_KEY
pytest -m semantic -v

# ── Step 9: Doc verification ──
# Verify README.md contains: architecture diagram, quick start, CLI/API examples
# Verify docs/audit_contract.md exists with contract details
# Verify docs/databricks_deployment.md exists with deployment guide
# Verify GEMINI.md exists with repo guidance
```

### Smoke Commands

```bash
# Run full default test suite
pytest tests/ -v -m "not databricks and not semantic"

# E2E only
pytest tests/test_audit_e2e.py -v

# Verify docs exist and are non-empty
python -c "
from pathlib import Path
for f in ['README.md', 'GEMINI.md', 'docs/audit_contract.md', 'docs/databricks_deployment.md']:
    p = Path(f)
    assert p.exists(), f'{f} missing'
    assert p.stat().st_size > 200, f'{f} is a stub'
    print(f'{f}: OK ({p.stat().st_size} bytes)')
"

# Phase 1-7 regression
pytest tests/ -v -m "not databricks and not semantic"
```

---

## Move-On Criteria

All of the following must be true for v1 sign-off:

- [ ] `tests/mock_agent_server.py` implements `GET /eval/dataset` and `POST /profile`.
- [ ] `tests/test_audit_e2e.py` runs a full evaluation against mock server with mocked Delta + MLflow.
- [ ] `@pytest.mark.databricks` tests exist and skip without credentials.
- [ ] `@pytest.mark.semantic` tests exist and skip without `GEMINI_API_KEY`.
- [ ] `pytest tests/ -v -m "not databricks and not semantic"` passes — all default tests green.
- [ ] `README.md` contains architecture diagram, quick start, CLI examples, API examples, MLflow usage.
- [ ] `docs/audit_contract.md` documents the contract, headers, and golden dataset ownership.
- [ ] `docs/databricks_deployment.md` documents Databricks setup, catalog config, dev/prod swap.
- [ ] `GEMINI.md` contains repo purpose, tech stack, deterministic-first rule, test commands, v1 limitations.
- [ ] Final verification matrix (Steps 1–9) completes without failures.
- [ ] No `print()` statements remain in non-stub production code.

---

## Out Of Scope

Do **not** introduce any of the following in this phase:

- New evaluation features or scorer types.
- Streamlit UI — Decision 12.
- HITL workflow — Decision 12.
- Evaluator-owned golden dataset repository — Decision 12.
- Persistent relational database — Decision 12.
- Databricks serving endpoints — Decision 12.
- Local Spark / local Delta — Decision 12.

---

## Task Card Reference

This phase is implemented by: [`tasks/06-e2e-docs-final.md`](tasks/06-e2e-docs-final.md)
