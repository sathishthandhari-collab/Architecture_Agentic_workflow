# Phase 2: Contracts & Config — Make The Evaluator Decision-Complete

## Purpose

Define every typed schema and configuration model so that no downstream implementation phase has to invent runtime behavior. After this phase completes, the evaluator's entire data surface — config loading, evaluation samples, scoring results, audit records, and error payloads — is fully typed, validated, and unit-tested.

This phase removes the risk of later phases discovering missing fields, ambiguous validation rules, or contract mismatches.

---

## Inputs

| Input | Location |
|---|---|
| Config models | Product Spec §Phase 2 — Pydantic config models |
| Evaluation models | Product Spec §Phase 2 — Pydantic evaluation models |
| Scoring models | Product Spec §Phase 2 — Pydantic scoring models |
| Contract stub policy | Product Spec §Phase 2 — Contract stub policy for `src/models/contracts/` |
| Agents YAML | Product Spec §Phase 2 — `config/agents.yaml` |
| Audit contract | Product Spec §Phase 2 — Audit Contract interpretation |
| Locked decisions | `00-decisions-to-lock.md` — Decisions 2, 7, 8, 9, 10, 11 |

**Prior phases required:** Phase 1 must be complete (repo boots, imports work).

---

## Components

### 2.1 Config Models — `src/models/config_models.py`

Implement the following Pydantic v2 models exactly:

```python
class RetryPolicyConfig(BaseModel):
    max_attempts: int = 3
    backoff_multiplier: int = 2
    max_wait_seconds: int = 30

class BatchExecutionConfig(BaseModel):
    max_concurrent_requests: int = 10
    timeout_seconds: int = 60

class AgentEndpointConfig(BaseModel):
    dataset: str = "/eval/dataset"
    execution: str

class ThresholdConfig(BaseModel):
    warning_rate: float
    critical_rate: float

class AuditedAgentConfig(BaseModel):
    url: str
    endpoints: AgentEndpointConfig
    error_thresholds: ThresholdConfig

class AgentRegistryConfig(BaseModel):
    retry_policy: RetryPolicyConfig = RetryPolicyConfig()
    batch_execution: BatchExecutionConfig = BatchExecutionConfig()
    agents: dict[str, AuditedAgentConfig]
```

**Rules:**
- All models use `pydantic.BaseModel`.
- `AgentEndpointConfig.execution` has no default — it must be explicitly set per agent.
- `ThresholdConfig` fields have no defaults — they must be explicitly set per agent.
- `AgentRegistryConfig.agents` is a `dict[str, AuditedAgentConfig]` where keys are agent names (e.g., `profiling`, `modeling`).
- Defaults for `retry_policy` and `batch_execution` use the nested model defaults if not provided in YAML.

### 2.2 Evaluation Models — `src/models/evaluation_models.py`

Implement all models exactly as specified in the product spec:

```python
from datetime import datetime
from typing import Any, Literal


class EvaluationSample(BaseModel):
    schema_version: str = "1.0.0"
    sample_id: str
    input: dict[str, Any]
    expected_output: dict[str, Any]
    evaluation_type: Literal[
        "schema_only",
        "precision_recall",
        "semantic_match",
        "sql_ast_match",
        "fuzzy_match",
    ]
    list_evaluation_key: str | None = None


class EvaluationDataset(BaseModel):
    schema_version: str = "1.0.0"
    dataset_hash: str
    samples: list[EvaluationSample]


class EvaluationRunRequest(BaseModel):
    agent_name: str
    max_samples: int | None = None
    fail_on_critical: bool = True
    semantic_judge_enabled: bool | None = None


class EvaluationRunResponse(BaseModel):
    job_id: str
    status: Literal["accepted", "running", "completed", "failed", "aborted"]
    message: str


class PredictionRecord(BaseModel):
    run_id: str
    agent_name: str
    sample_id: str
    evaluation_type: str
    request_source: str = "auditor"
    status: Literal["success", "error", "timeout"]
    latency_ms: int
    retry_count: int = 0
    prediction: dict[str, Any] | None = None
    target: dict[str, Any]
    error: dict[str, Any] | None = None


class EvaluationRunSummary(BaseModel):
    run_id: str
    agent_name: str
    status: Literal["passed", "warning", "critical", "systemic_failure"]
    total_samples: int
    success_count: int
    failure_count: int
    timeout_count: int
    warning_rate: float
    critical_rate: float
    metric_summary: dict[str, float]
    # Fixed keys: schema_match_mean, logic_f1_mean, sql_ast_match_mean,
    # fuzzy_match_mean, semantic_match_mean, overall_score_mean
    # Keys for unused scorers still exist with value 0.0.


class AuditLogRecord(BaseModel):
    run_id: str
    agent_name: str
    sample_id: str
    evaluation_type: str
    status: str
    request_source: str
    latency_ms: int
    retry_count: int
    scores: dict[str, float]
    prediction_json: str | None = None
    target_json: str
    error_json: str | None = None
    created_at: datetime


class ErrorPayload(BaseModel):
    code: str
    message: str
    detail: dict[str, Any] | None = None
```

**Rules:**
- `EvaluationSample.evaluation_type` uses `Literal` — Pydantic will reject unknown types at validation time.
- `EvaluationRunRequest.max_samples` is `None` by default. The API layer defaults omitted values to `20`; the CLI leaves them uncapped. This defaulting logic lives in the API/CLI layer, **not** in the model.
- `EvaluationRunSummary.metric_summary` must always contain exactly 6 keys: `schema_match_mean`, `logic_f1_mean`, `sql_ast_match_mean`, `fuzzy_match_mean`, `semantic_match_mean`, `overall_score_mean`. Keys for scorers not used in a run still exist with value `0.0`.
- `AuditLogRecord.scores` is a `dict[str, float]` — JSON-serialized at the Delta write layer, not here.
- `AuditLogRecord.prediction_json` and `error_json` are nullable strings — serialization to JSON string happens at the persistence layer.

### 2.3 Scoring Models — `src/models/scoring_models.py`

```python
class ScoreBreakdown(BaseModel):
    metric_name: str
    score: float
    passed: bool
    detail: dict[str, Any] | None = None


class SemanticJudgeResult(BaseModel):
    score: float
    reasoning: str
```

**Rules:**
- `ScoreBreakdown.metric_name` must match one of: `schema_match`, `logic_f1`, `sql_ast_match`, `fuzzy_match`, `semantic_match`.
- `ScoreBreakdown.passed` is determined by the individual scorer (threshold-based or exact-match).
- `SemanticJudgeResult` is the Pydantic model that the LLM JSON output is parsed into.

### 2.4 Contract Stubs — `src/models/contracts/`

Each contract file contains only the **minimal explicit fields required by current Agent 7 v1 evaluation paths**.

**Files and content:**

| File | Stub Content |
|---|---|
| `profile_report.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |
| `dv2_spec.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |
| `build_manifest.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |
| `validation_report.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |
| `run_state.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |
| `query_result.py` | `schema_version`, `run_id`, docstring marking as temporary eval stub |

**Example stub:**

```python
"""Temporary evaluation stub for the Profiling Agent contract.

This model contains only the minimal fields required by Agent 7 v1 evaluation
paths. When the Profiling Agent becomes actively audited, update this file
with the exact minimal fields required by its scorer path.
"""

from pydantic import BaseModel


class ProfileReportStub(BaseModel):
    schema_version: str = "1.0.0"
    run_id: str | None = None
```

**Rules:**
- Do **not** invent full upstream domain models.
- If an upstream contract is not actively audited in v1, use the minimal stub.
- Purpose: import safety and structural validation only.
- When a specific upstream agent becomes actively audited, the stub is replaced with the actual minimal fields needed by its scorer path.

### 2.5 Config Loader — `src/config/loader.py`

Implement a config loader that:

1. Reads `config/agents.yaml` from disk.
2. Parses the YAML content into an `AgentRegistryConfig` Pydantic model.
3. Validates the entire config through Pydantic on load.
4. Exposes a function to look up a single agent by name.
5. Raises a clear error on unknown agent name.

**Interface:**

```python
def load_agent_registry(config_path: str = "config/agents.yaml") -> AgentRegistryConfig:
    """Load and validate the agent registry config from YAML."""
    ...


def get_agent_config(registry: AgentRegistryConfig, agent_name: str) -> AuditedAgentConfig:
    """Look up a single agent config by name. Raises KeyError on unknown agent."""
    ...
```

**Rules:**
- Use `pyyaml` for YAML parsing.
- Config path default is `config/agents.yaml` (relative to repo root).
- `get_agent_config` raises `KeyError` with a descriptive message if the agent name is not found.
- No env var interpolation in this phase — URLs in YAML are used as-is. Environment-specific behavior is handled by `.env` variables at the Databricks and MLflow layers, not by swapping YAML URLs.

### 2.6 Normalization Logic — `src/agent/nodes.py` (partial)

In this phase, implement only the `normalize_samples` function as a standalone utility. It will be wired into the LangGraph DAG in Phase 4.

**Interface:**

```python
def normalize_samples(
    raw_samples: list[dict],
) -> tuple[list[EvaluationSample], list[ErrorPayload]]:
    """Validate each raw sample dict against EvaluationSample.

    Returns:
        - valid: list of validated EvaluationSample objects
        - errors: list of ErrorPayload for rejected samples
    """
    ...
```

**Validation rules (from product spec and Decision 7):**
1. Each item is validated against `EvaluationSample` via Pydantic.
2. Unknown `evaluation_type` values → rejected with `ErrorPayload(code="invalid_evaluation_type", ...)`.
3. `precision_recall` samples missing `list_evaluation_key` → rejected with `ErrorPayload(code="missing_list_evaluation_key", ...)`.
4. Any other Pydantic `ValidationError` → rejected with `ErrorPayload(code="validation_error", ...)`.
5. Only valid samples are returned in the first element of the tuple.

**Rules:**
- This function is a pure data validation function — no HTTP, no graph state, no side effects.
- Error payloads include enough detail for structured logging (sample_id if available, field name, error message).
- Do not import LangGraph in this file during this phase.

---

## TDD and Smoke-Test Gate

### Test 1: Config Loading — `tests/test_config.py`

Extend the existing smoke test file with focused config tests:

```python
def test_load_agent_registry_from_yaml():
    """agents.yaml must parse into a valid AgentRegistryConfig."""
    from src.config.loader import load_agent_registry
    registry = load_agent_registry()
    assert len(registry.agents) == 6
    assert "profiling" in registry.agents
    assert "semantic" in registry.agents


def test_get_agent_config_known():
    """Looking up a known agent name returns its config."""
    from src.config.loader import load_agent_registry, get_agent_config
    registry = load_agent_registry()
    config = get_agent_config(registry, "profiling")
    assert config.endpoints.execution == "/profile"
    assert config.endpoints.dataset == "/eval/dataset"


def test_get_agent_config_unknown():
    """Looking up an unknown agent name raises KeyError."""
    from src.config.loader import load_agent_registry, get_agent_config
    registry = load_agent_registry()
    import pytest
    with pytest.raises(KeyError):
        get_agent_config(registry, "nonexistent_agent")


def test_config_validation_missing_execution():
    """AgentEndpointConfig without execution field must fail validation."""
    from src.models.config_models import AgentEndpointConfig
    import pytest
    with pytest.raises(Exception):  # Pydantic ValidationError
        AgentEndpointConfig()  # execution has no default


def test_threshold_config_requires_both_rates():
    """ThresholdConfig requires both warning_rate and critical_rate."""
    from src.models.config_models import ThresholdConfig
    import pytest
    with pytest.raises(Exception):
        ThresholdConfig(warning_rate=0.1)  # missing critical_rate
```

### Test 2: Evaluation Model Validation — `tests/test_config.py` (continued)

```python
def test_evaluation_sample_valid():
    """A well-formed EvaluationSample must validate successfully."""
    from src.models.evaluation_models import EvaluationSample
    sample = EvaluationSample(
        sample_id="s001",
        input={"table": "accounts"},
        expected_output={"columns": ["id", "name"]},
        evaluation_type="schema_only",
    )
    assert sample.sample_id == "s001"
    assert sample.schema_version == "1.0.0"


def test_evaluation_sample_invalid_type():
    """An unknown evaluation_type must be rejected by Pydantic."""
    from src.models.evaluation_models import EvaluationSample
    import pytest
    with pytest.raises(Exception):
        EvaluationSample(
            sample_id="s002",
            input={"table": "accounts"},
            expected_output={"columns": ["id"]},
            evaluation_type="unknown_type",
        )


def test_evaluation_run_request_defaults():
    """EvaluationRunRequest defaults must match the product spec."""
    from src.models.evaluation_models import EvaluationRunRequest
    req = EvaluationRunRequest(agent_name="profiling")
    assert req.max_samples is None  # No default in model; API/CLI applies defaults
    assert req.fail_on_critical is True
    assert req.semantic_judge_enabled is None


def test_evaluation_run_summary_metric_keys():
    """EvaluationRunSummary.metric_summary must accept the 6 fixed keys."""
    from src.models.evaluation_models import EvaluationRunSummary
    summary = EvaluationRunSummary(
        run_id="r001",
        agent_name="profiling",
        status="passed",
        total_samples=10,
        success_count=10,
        failure_count=0,
        timeout_count=0,
        warning_rate=0.0,
        critical_rate=0.0,
        metric_summary={
            "schema_match_mean": 1.0,
            "logic_f1_mean": 0.0,
            "sql_ast_match_mean": 0.0,
            "fuzzy_match_mean": 0.0,
            "semantic_match_mean": 0.0,
            "overall_score_mean": 1.0,
        },
    )
    assert len(summary.metric_summary) == 6


def test_prediction_record_defaults():
    """PredictionRecord defaults must match the product spec."""
    from src.models.evaluation_models import PredictionRecord
    rec = PredictionRecord(
        run_id="r001",
        agent_name="profiling",
        sample_id="s001",
        evaluation_type="schema_only",
        status="success",
        latency_ms=150,
        target={"columns": ["id"]},
    )
    assert rec.request_source == "auditor"
    assert rec.retry_count == 0
    assert rec.prediction is None
    assert rec.error is None


def test_audit_log_record_nullable_fields():
    """AuditLogRecord nullable fields must accept None."""
    from src.models.evaluation_models import AuditLogRecord
    from datetime import datetime
    rec = AuditLogRecord(
        run_id="r001",
        agent_name="profiling",
        sample_id="s001",
        evaluation_type="schema_only",
        status="success",
        request_source="auditor",
        latency_ms=150,
        retry_count=0,
        scores={"schema_match": 1.0},
        target_json='{"columns": ["id"]}',
        created_at=datetime.utcnow(),
    )
    assert rec.prediction_json is None
    assert rec.error_json is None
```

### Test 3: Scoring Model Validation — `tests/test_scorers.py` (initial)

```python
def test_score_breakdown_valid():
    """ScoreBreakdown must accept valid metric data."""
    from src.models.scoring_models import ScoreBreakdown
    sb = ScoreBreakdown(
        metric_name="schema_match",
        score=0.95,
        passed=True,
        detail={"missing_keys": []},
    )
    assert sb.score == 0.95


def test_semantic_judge_result_valid():
    """SemanticJudgeResult must accept score + reasoning."""
    from src.models.scoring_models import SemanticJudgeResult
    result = SemanticJudgeResult(score=0.8, reasoning="Good match on key fields")
    assert result.score == 0.8
    assert "Good match" in result.reasoning
```

### Test 4: Normalization Logic — `tests/test_config.py` (continued)

```python
def test_normalize_samples_valid():
    """Valid samples must pass normalization."""
    from src.agent.nodes import normalize_samples
    raw = [
        {
            "sample_id": "s001",
            "input": {"table": "accounts"},
            "expected_output": {"columns": ["id"]},
            "evaluation_type": "schema_only",
        }
    ]
    valid, errors = normalize_samples(raw)
    assert len(valid) == 1
    assert len(errors) == 0


def test_normalize_samples_unknown_type():
    """Samples with unknown evaluation_type must be rejected."""
    from src.agent.nodes import normalize_samples
    raw = [
        {
            "sample_id": "s002",
            "input": {"table": "accounts"},
            "expected_output": {"columns": ["id"]},
            "evaluation_type": "made_up_type",
        }
    ]
    valid, errors = normalize_samples(raw)
    assert len(valid) == 0
    assert len(errors) == 1
    assert errors[0].code == "invalid_evaluation_type" or errors[0].code == "validation_error"


def test_normalize_samples_precision_recall_missing_key():
    """precision_recall samples without list_evaluation_key must be rejected."""
    from src.agent.nodes import normalize_samples
    raw = [
        {
            "sample_id": "s003",
            "input": {"rules": [True, False]},
            "expected_output": {"flags": [True, False, True]},
            "evaluation_type": "precision_recall",
            # list_evaluation_key intentionally omitted
        }
    ]
    valid, errors = normalize_samples(raw)
    assert len(valid) == 0
    assert len(errors) == 1
    assert errors[0].code == "missing_list_evaluation_key"


def test_normalize_samples_mixed():
    """A batch with both valid and invalid samples must return both lists."""
    from src.agent.nodes import normalize_samples
    raw = [
        {
            "sample_id": "s001",
            "input": {"table": "accounts"},
            "expected_output": {"columns": ["id"]},
            "evaluation_type": "schema_only",
        },
        {
            "sample_id": "s002",
            "input": {},
            "expected_output": {},
            "evaluation_type": "fake_type",
        },
    ]
    valid, errors = normalize_samples(raw)
    assert len(valid) == 1
    assert len(errors) == 1
```

### Test 5: Contract Stubs — `tests/test_config.py` (continued)

```python
def test_contract_stubs_importable():
    """All contract stub modules must be importable."""
    from src.models.contracts.profile_report import ProfileReportStub
    from src.models.contracts.dv2_spec import Dv2SpecStub
    from src.models.contracts.build_manifest import BuildManifestStub
    from src.models.contracts.validation_report import ValidationReportStub
    from src.models.contracts.run_state import RunStateStub
    from src.models.contracts.query_result import QueryResultStub

    # All stubs must have schema_version default
    assert ProfileReportStub().schema_version == "1.0.0"
    assert Dv2SpecStub().schema_version == "1.0.0"
```

### Smoke Commands

```bash
# Run all Phase 2 tests
pytest tests/test_config.py -v
pytest tests/test_scorers.py::test_score_breakdown_valid -v
pytest tests/test_scorers.py::test_semantic_judge_result_valid -v

# Quick validation: config loads from YAML
python -c "from src.config.loader import load_agent_registry; r = load_agent_registry(); print(f'{len(r.agents)} agents loaded')"

# Quick validation: normalization works
python -c "
from src.agent.nodes import normalize_samples
v, e = normalize_samples([{'sample_id': 's1', 'input': {}, 'expected_output': {}, 'evaluation_type': 'schema_only'}])
print(f'valid={len(v)}, errors={len(e)}')
"
```

---

## Move-On Criteria

All of the following must be true before starting Phase 3:

- [ ] `src/models/config_models.py` implements all 6 config models with correct types and defaults.
- [ ] `src/models/evaluation_models.py` implements all 8 evaluation models with correct types and defaults.
- [ ] `src/models/scoring_models.py` implements `ScoreBreakdown` and `SemanticJudgeResult`.
- [ ] All 6 contract stubs exist under `src/models/contracts/` with `schema_version` and `run_id`.
- [ ] `src/config/loader.py` loads `config/agents.yaml` into `AgentRegistryConfig` and raises on unknown agents.
- [ ] `normalize_samples` in `src/agent/nodes.py` validates, rejects unknown types, rejects `precision_recall` missing `list_evaluation_key`, and returns `(valid, errors)`.
- [ ] `pytest tests/test_config.py -v` passes — all config, model, normalization, and contract stub tests green.
- [ ] `pytest tests/test_scorers.py -v` passes — scoring model tests green.
- [ ] Phase 1 smoke tests still pass (no regressions).

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- HTTP client (`agent_client.py`) — Phase 3.
- Batch execution logic (`batch_evaluator.py`) — Phase 3.
- LangGraph state or graph wiring (`state.py`, `evaluator_graph.py`) — Phase 4.
- Scorer business logic (schema comparison, SQL AST parsing, fuzzy matching) — Phase 5.
- Delta persistence or MLflow logging — Phase 6.
- FastAPI evaluation endpoints or CLI implementation — Phase 7.
- Scoring router (`scoring_router.py`) — Phase 5.
- Environment-specific behavior (dev row limiting, catalog switching) — Phases 3/6.

---

## Task Card Reference

This phase is implemented by: [`tasks/02-config-and-models.md`](tasks/02-config-and-models.md)
