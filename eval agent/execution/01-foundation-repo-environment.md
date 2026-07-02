# Phase 1: Foundation — Repo Setup & Environment

## Purpose

Create a standalone polyrepo that looks like a real platform agent before any business logic is written. This phase removes the risk of discovering structural or import problems later when graph, scorer, or persistence code is already in place.

After this phase completes, the repo must boot a live FastAPI server, pass a Python import smoke test, and have Docker files ready for container builds.

---

## Inputs

| Input | Location |
|---|---|
| Repo layout | Product Spec §Phase 1 — Project scaffolding |
| Requirements | Product Spec §Phase 1 — `requirements.txt` |
| Environment vars | Product Spec §Phase 1 — `.env.example` |
| Docker setup | Product Spec §Phase 1 — `docker-compose.yml`, `Dockerfile` |
| Pyproject | Product Spec §Phase 1 — `pyproject.toml` |
| Locked decisions | `00-decisions-to-lock.md` — Decisions 1, 6, 12 |

**Prior phases required:** None — this is the first phase.

---

## Components

### 1.1 Directory Tree

Create the full directory tree exactly as specified in the product spec. Every directory must exist even if the files inside are initially empty `__init__.py` stubs.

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
│   └── runs/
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

**Rules:**
- Every Python file under `src/` and `tests/` must exist on disk after this phase.
- Business-logic files (`state.py`, `nodes.py`, `evaluator_graph.py`, scorers, etc.) are **stub files only** in this phase — they must contain a module docstring and nothing else.
- `__init__.py` files are empty.
- `tests/conftest.py` is empty in this phase.
- `tests/fixtures/` subdirectories are empty directories.
- `docs/` files contain a single heading and one-line placeholder.

### 1.2 `requirements.txt`

Use the exact dependency list from the product spec:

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

**Rules:**
- Do not add extra dependencies beyond this list.
- Do not split into `requirements-dev.txt` in this phase.
- Pin `databricks-connect` exactly; all others use `>=` minimum version.

### 1.3 `pyproject.toml`

```toml
[project]
name = "banking-eval-framework"
version = "0.1.0"
requires-python = ">=3.11"

[tool.setuptools.packages.find]
where = ["."]
include = ["src*"]

[project.scripts]
eval-agent = "src.cli.runner:main"

[tool.pytest.ini_options]
pythonpath = ["."]
```

**Rules:**
- Project name: `banking-eval-framework`.
- Version: `0.1.0`.
- Python: `>=3.11`.
- Use `src/` package layout — packages discovered under the root with `src*` include.
- CLI entry point: `eval-agent` → `src.cli.runner:main`.
- `pythonpath = ["."]` ensures `src.` imports work in pytest without editable installs.

### 1.4 `.env.example`

Use the exact content from the product spec:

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

### 1.5 `.gitignore`

Must include at minimum:

```text
__pycache__/
*.pyc
.env
data/runs/
.venv/
*.egg-info/
dist/
build/
.pytest_cache/
```

### 1.6 `Dockerfile`

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8007"]
```

**Rules:**
- Base image: `python:3.11-slim`.
- Installs from `requirements.txt`.
- Default command starts FastAPI on port `8007`.
- CLI runs via `docker compose run agent7-api eval-agent --agent profiling`.

### 1.7 `docker-compose.yml`

```yaml
services:
  agent7-api:
    build: .
    ports:
      - "8007:8007"
    env_file:
      - .env
    volumes:
      - ./data/runs:/app/data/runs
```

**Rules:**
- Single service: `agent7-api` on port `8007`.
- No local Spark service.
- No local MLflow service.
- Bind mount for `data/runs/` only (local summary cache).
- Env vars loaded from `.env`.

### 1.8 `src/api/main.py` — Minimal Boot

In this phase, `main.py` must contain only enough code to boot the FastAPI server and respond on `/health`:

```python
"""Agent 7: Auditor — FastAPI entrypoint."""

from fastapi import FastAPI

app = FastAPI(
    title="Agent 7: Auditor",
    version="0.1.0",
    description="Evaluation framework for the banking agent platform.",
)


@app.get("/health")
async def health():
    return {
        "agent": "auditor",
        "version": "0.1.0",
        "status": "ok",
    }
```

**Rules:**
- No evaluation logic, no background tasks, no graph imports in this phase.
- The only purpose is to prove FastAPI boots cleanly.
- Other endpoints (`POST /evaluate/{agent_name}`, `GET /jobs/{job_id}`) are **not** added until Phase 5 (`07-api-cli.md`).

### 1.9 `src/cli/runner.py` — Minimal Stub

```python
"""Agent 7: Auditor — CLI entrypoint."""


def main():
    print("eval-agent CLI placeholder — not yet implemented")


if __name__ == "__main__":
    main()
```

**Rules:**
- `print()` is allowed only in this stub. Once Phase 5 implements the real CLI, all output must go through `structlog`.
- This exists only to validate the `pyproject.toml` entry point.

### 1.10 `config/agents.yaml` — Skeleton

```yaml
retry_policy:
  max_attempts: 3
  backoff_multiplier: 2
  max_wait_seconds: 30

batch_execution:
  max_concurrent_requests: 10
  timeout_seconds: 60

agents:
  profiling:
    url: "http://localhost:8001"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/profile"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3

  modeling:
    url: "http://localhost:8002"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/model"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3

  builder:
    url: "http://localhost:8003"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/build"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3

  dq_audit:
    url: "http://localhost:8004"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/validate"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3

  orchestrator:
    url: "http://localhost:8005"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/run"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3

  semantic:
    url: "http://localhost:8006"
    endpoints:
      dataset: "/eval/dataset"
      execution: "/query"
    error_thresholds:
      warning_rate: 0.1
      critical_rate: 0.3
```

**Rules:**
- All 6 audited agents defined.
- URLs are `localhost` defaults; real URLs come from deployment config.
- `endpoints.dataset` is always `/eval/dataset`.
- `endpoints.execution` matches the product spec endpoint map.
- `error_thresholds` are configurable per agent.

### 1.11 `README.md` — Skeleton

```markdown
# banking-eval-framework

Agent 7: The Auditor — Evaluation framework for the banking agent platform.

> Full README will be written in Phase 7.
```

### 1.12 `GEMINI.md` — Skeleton

```markdown
# GEMINI.md

> Full GEMINI.md will be written in Phase 7. See `Eval-agent-product-spec.md` for requirements.
```

---

## TDD and Smoke-Test Gate

### Test 1: Package Import

**File:** `tests/test_config.py` (initial content for this phase only)

```python
"""Smoke test: verify src package is importable."""


def test_src_package_imports():
    """The src package and all subpackages must be importable."""
    import src
    import src.api.main
    import src.agent
    import src.clients
    import src.config
    import src.models
    import src.observability
    import src.scorers
    import src.storage
    import src.utils
```

**Expected result:** All imports succeed, proving the directory tree and `__init__.py` files are correct.

### Test 2: FastAPI Boot

**File:** `tests/test_api.py` (initial content for this phase only)

```python
"""Smoke test: verify FastAPI app boots and /health responds."""

from fastapi.testclient import TestClient
from src.api.main import app


client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["agent"] == "auditor"
    assert data["version"] == "0.1.0"
    assert data["status"] == "ok"
```

**Expected result:** `/health` returns `200` with correct JSON payload.

### Smoke Commands

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run Phase 1 smoke tests
pytest tests/test_config.py::test_src_package_imports -v
pytest tests/test_api.py::test_health_endpoint -v

# 3. Verify FastAPI starts manually (ctrl+c to stop)
uvicorn src.api.main:app --host 0.0.0.0 --port 8007

# 4. Verify Docker builds (optional, requires Docker)
docker compose build
```

---

## Move-On Criteria

All of the following must be true before starting Phase 2:

- [ ] Full directory tree exists on disk matching the product spec layout.
- [ ] `pip install -r requirements.txt` completes without errors.
- [ ] `pytest tests/test_config.py::test_src_package_imports` passes — all `src.*` subpackages importable.
- [ ] `pytest tests/test_api.py::test_health_endpoint` passes — `/health` returns correct JSON.
- [ ] `uvicorn src.api.main:app --port 8007` starts without errors.
- [ ] `docker compose build` succeeds (if Docker is available).
- [ ] `config/agents.yaml` exists with all 6 agents defined.
- [ ] `.env.example` exists with all required variables documented.
- [ ] No business logic exists in any file — stubs only.

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- Pydantic models (`config_models.py`, `evaluation_models.py`, `scoring_models.py`) — Phase 2.
- Config loader (`src/config/loader.py`) — Phase 2.
- HTTP client (`agent_client.py`) — Phase 3.
- LangGraph state or graph (`state.py`, `nodes.py`, `evaluator_graph.py`) — Phase 4.
- Scorer logic — Phase 5.
- Delta persistence, MLflow logging — Phase 6.
- Full API endpoints (`POST /evaluate`, `GET /jobs`) — Phase 7.
- Full CLI implementation — Phase 7.
- Tests beyond the two smoke tests defined above.

---

## Task Card Reference

This phase is implemented by: [`tasks/01-scaffold-repo.md`](tasks/01-scaffold-repo.md)
