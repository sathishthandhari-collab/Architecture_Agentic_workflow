# Phase 6: Persistence & Observability

## Purpose

Implement Delta Lake audit logging, MLflow tracking, structured logging, LangSmith integration, and local caching. After this phase, the evaluator will durably persist all run outcomes to Databricks (satisfying the audit contract) and emit observable traces and logs for operational monitoring.

---

## Inputs

| Input | Location |
|---|---|
| Databricks Runtime Rule | `00-decisions-to-lock.md` — Decision 6 |
| Persistence Policy | `00-decisions-to-lock.md` — Decision 10 |
| EvaluationRunSummary Model | Product Spec §Phase 2 — `src/models/evaluation_models.py` |
| AuditLogRecord Model | Product Spec §Phase 2 — `src/models/evaluation_models.py` |
| EvaluationSample Model | Product Spec §Phase 2 — `src/models/evaluation_models.py` |

**Prior phases required:** Phase 2 (Pydantic models) and Phase 4 (Graph runtime logic) must be complete.

---

## Components

### 6.1 Delta Audit Writer — `src/storage/delta_logger.py`

The system-of-record persistence layer, connecting exclusively to Databricks via `databricks-connect`.

**Interface:**

```python
"""Delta Lake audit logging via databricks-connect."""

from databricks.connect import DatabricksSession
from src.models.evaluation_models import AuditLogRecord
import pandas as pd

class DeltaAuditWriter:
    def __init__(self, catalog: str, schema: str):
        """Initialize the Spark session and configure the target table."""
        self.table_name = f"{catalog}.{schema}.audit_log"
        self.spark = DatabricksSession.builder.getOrCreate()

    def write_batch(self, records: list[AuditLogRecord]) -> None:
        """Serialize and append evaluation records to the Delta table.
        
        Retries 3x with exponential backoff. Write failure is fatal.
        """
        ...
        
    def read_audit_log(self, env: str, row_limit: int = 1000) -> pd.DataFrame:
        """Read back the audit log. Applies limit automatically if dev environment."""
        ...
```

**Rules (Per Decision 6 & 10):**

1. **Target Table Derivation:** The target table must always be built dynamically as `{catalog}.{schema}.audit_log`. Never hardcode `dev_banking_agents` or `prod_banking_agents`.
2. **Serialization Rules:** Before converting `AuditLogRecord`s to a Spark DataFrame, the writer must explicitly format these fields:
   - `scores`: JSON-serialize the `dict[str, float]`.
   - `prediction_json`: If `prediction` dict exists, serialize to JSON string. Else `None`.
   - `error_json`: If `error` dict exists, serialize to JSON string. Else `None`.
   - `target_json`: Serialize `target` dict to JSON string.
3. **Schema Mapping:** The PySpark DataFrame must match the following 13 columns exactly (use `StructType` to enforce this during DataFrame creation):
   - `run_id`: StringType
   - `agent_name`: StringType
   - `sample_id`: StringType
   - `evaluation_type`: StringType
   - `status`: StringType
   - `request_source`: StringType
   - `latency_ms`: LongType
   - `retry_count`: IntegerType
   - `scores`: StringType (serialized JSON dict)
   - `prediction_json`: StringType (nullable)
   - `target_json`: StringType
   - `error_json`: StringType (nullable)
   - `created_at`: TimestampType
4. **Append & Partition:** Use `.write.format("delta").mode("append").partitionBy("agent_name", "date(created_at)").saveAsTable(self.table_name)`. `saveAsTable` automatically creates the table if it does not exist.
5. **No Overwrites / Local Fallback:** Never use `mode("overwrite")` on completed runs. There is no local file-based Delta fallback in v1; if `databricks-connect` fails, the write fails.
6. **Fatal Retries:** Wrap the `saveAsTable` call with `@tenacity.retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2))`. If this exhausts, the exception bubbles up and fails the graph node.
7. **PII and Data Safety:** The Python runtime does not scan or mask PII. It writes the full JSON payloads directly to Delta. Column-Level Security (CLS) in Unity Catalog handles masking downstream.
8. **Dev Row Limiting:** `read_audit_log` must accept the current environment (`APP_ENV`). If `APP_ENV == "dev"`, it MUST append `.limit(row_limit)` to the query before calling `.toPandas()`.

---

### 6.2 MLflow Logger — `src/observability/mlflow_logger.py`

The observability record writer for tracking evaluation runs.

**Interface:**

```python
"""MLflow tracking integration."""

import mlflow
from src.models.evaluation_models import EvaluationRunSummary, AuditLogRecord, EvaluationSample

class MLflowLogger:
    def __init__(self, experiment_name: str):
        """Set the active MLflow experiment."""
        mlflow.set_experiment(experiment_name)

    def log_run(
        self, 
        summary: EvaluationRunSummary, 
        dataset: list[EvaluationSample], 
        audit_records: list[AuditLogRecord]
    ) -> None:
        """Log params, metrics, and artifacts to MLflow. Non-fatal on failure."""
        ...
```

**Rules (Per Decision 10):**

1. **Isolation:** Use `with mlflow.start_run(run_name=summary.run_id):` to scope the logging.
2. **Params:** Call `mlflow.log_params` with exactly 4 parameters:
   - `agent_name`: `summary.agent_name`
   - `run_id`: `summary.run_id`
   - `total_samples`: `summary.total_samples`
   - `semantic_judge_enabled`: boolean (pass via param or derive from graph config)
3. **Metrics:** Call `mlflow.log_metrics` extracting values from `summary`:
   - `success_count`
   - `failure_count`
   - `timeout_count`
   - `warning_rate`
   - `critical_rate`
   - Plus all exactly 6 keys from `summary.metric_summary`: `schema_match_mean`, `logic_f1_mean`, `sql_ast_match_mean`, `fuzzy_match_mean`, `semantic_match_mean`, `overall_score_mean`.
4. **Artifact Formats:** Create temporary files, log them via `mlflow.log_artifact()`, then delete the temp files:
   - `dataset_snapshot.jsonl`: One `EvaluationSample.model_dump_json()` per line.
   - `audit_records.jsonl`: One `AuditLogRecord.model_dump_json()` per line.
   - `run_summary.json`: The complete formatted `summary.model_dump_json()`.
5. **Non-fatal Execution:** Wrap the entire `log_run` body in `try...except Exception`. If an error occurs, log it as a warning via `structlog` and return. It must not crash the pipeline.

---

### 6.3 Structured Logging — `src/observability/structured_logging.py`

Centralized JSON logging configuration.

**Interface:**

```python
"""Structlog configuration."""

import structlog
import logging

def setup_logging(log_level: str = "INFO") -> None:
    """Configure structlog to output JSON logs with required fields."""
    ...
```

**Rules:**

1. **JSON Output:** Configure `structlog.processors.JSONRenderer()` as the final formatter.
2. **Global Context:** Developers must bind `run_id` and `agent_name` to the logger at the start of a graph run.
3. **Required Fields:** Ensure log lines contain `run_id`, `agent_name`, `sample_id` (when applicable), `node` (current LangGraph node), `duration_ms` (for tool/API calls), and `status`.
4. **No Print Statements:** The codebase must exclusively use `structlog.get_logger()`. No raw `print()` calls.
5. **Startup Hook:** `setup_logging()` must be called once during API startup or CLI initialization.

---

### 6.4 LangSmith Logger — `src/observability/langsmith_logger.py`

Optional LLM tracing.

**Interface:**

```python
"""Optional LangSmith tracing initialization."""

import os
import structlog

logger = structlog.get_logger()

def init_langsmith() -> bool:
    """Enable LangSmith tracing if semantic judge is enabled. Non-fatal."""
    ...
```

**Rules:**

1. **Trigger:** Only initialize if `os.getenv("SEMANTIC_JUDGE_ENABLED") == "true"` and `os.getenv("LANGSMITH_API_KEY")` is present.
2. **Environment Variables:** Sets `LANGCHAIN_TRACING_V2=true` and `LANGCHAIN_PROJECT` in `os.environ` if conditions are met.
3. **Failure Isolation:** Wrap in `try...except Exception`. Return `False` and log a warning if initialization fails. Must not break evaluation runs.

---

### 6.5 Local Run Cache — `src/storage/local_cache.py`

Persists summaries to disk for fast API retrieval.

**Interface:**

```python
"""Local file caching for run summaries."""

import json
from pathlib import Path
from src.models.evaluation_models import EvaluationRunSummary

def persist_run_summary(summary: EvaluationRunSummary, base_dir: str = "./data/runs") -> None:
    """Atomically write the run summary to disk. Non-fatal."""
    ...
```

**Rules:**

1. **Atomicity:** Write the JSON to a temporary file `base_dir/{run_id}.json.tmp`, then use `os.replace` to overwrite `base_dir/{run_id}.json` safely.
2. **Directory Creation:** Ensure `base_dir` exists; create using `Path(base_dir).mkdir(parents=True, exist_ok=True)`.
3. **Non-fatal:** Catch `IOError` or `PermissionError`, log a warning via `structlog`, and return cleanly.

---

## TDD and Smoke-Test Gate

### Test 1: Delta Logger — `tests/test_delta_logger.py`

```python
import pytest
from unittest.mock import MagicMock, patch

def test_delta_table_derivation():
    """Delta logger correctly derives the table name from catalog and schema."""
    from src.storage.delta_logger import DeltaAuditWriter
    writer = DeltaAuditWriter("dev_banking", "data_vault")
    # Assert: writer.table_name == "dev_banking.data_vault.audit_log"
    ...

def test_delta_serialization_rules():
    """AuditLogRecord is serialized correctly before Spark DataFrame creation."""
    # Mock DatabricksSession
    # Create AuditLogRecord with nested prediction/target/scores dicts
    # Call write_batch
    # Assert: the data passed to createDataFrame has strings for scores, prediction_json, etc.
    # Assert: JSON payload matches expected string dumps
    ...

def test_delta_write_batch_append():
    """Delta logger uses append mode and partitionBy."""
    # Mock DatabricksSession, DataFrame, and DataFrameWriter
    # Call write_batch
    # Assert: .write.format("delta").mode("append").partitionBy("agent_name", "date(created_at)").saveAsTable(...) was called
    ...

def test_delta_write_retries_on_failure():
    """Delta logger retries 3x on write failure using tenacity."""
    # Mock saveAsTable to throw Exception twice, succeed on third
    # Assert: saveAsTable was called exactly 3 times
    # Assert: write_batch completes without raising
    ...

def test_delta_read_limit_dev():
    """read_audit_log applies DEV_READ_ROW_LIMIT in dev environment."""
    # Mock DatabricksSession.table("...")
    # Call read_audit_log(env="dev", row_limit=10)
    # Assert: .limit(10) was called on the Spark DataFrame before .toPandas()
    ...

@pytest.mark.databricks
def test_live_delta_write():
    """Live test against dev catalog. Skips if DATABRICKS_HOST missing."""
    # Write a test record and read it back
    ...
```

### Test 2: MLflow Logger — `tests/test_mlflow_logger.py`

```python
import pytest
from unittest.mock import patch, MagicMock

def test_mlflow_log_params():
    """MLflowLogger logs the 4 required parameters."""
    # Mock mlflow.log_params
    # Call log_run
    # Assert: log_params called with agent_name, run_id, total_samples, semantic_judge_enabled
    ...

def test_mlflow_log_metrics():
    """MLflowLogger logs exactly 11 required metrics."""
    # Mock mlflow.log_metrics
    # Call log_run
    # Assert: log_metrics called with dict containing exactly the 11 keys from summary
    ...

def test_mlflow_log_artifacts():
    """MLflowLogger creates and logs 3 formatted artifact files."""
    # Mock mlflow.log_artifact and file operations
    # Call log_run
    # Assert: log_artifact called 3 times (dataset_snapshot.jsonl, audit_records.jsonl, run_summary.json)
    ...

def test_mlflow_failure_is_nonfatal():
    """Exceptions within log_run are caught and do not raise."""
    # Mock mlflow.set_experiment to raise Exception
    # Call log_run
    # Assert: Returns cleanly, logs warning
    ...
```

### Test 3: Structured & LangSmith Logging — `tests/test_observability.py`

```python
def test_setup_logging_configures_json():
    """setup_logging configures structlog with JSONRenderer."""
    # Call setup_logging()
    # Assert: structlog.processors.JSONRenderer is in the processor chain
    ...

def test_init_langsmith_enabled():
    """init_langsmith sets env vars if conditions met."""
    # Mock os.environ to contain SEMANTIC_JUDGE_ENABLED="true" and LANGSMITH_API_KEY
    # Call init_langsmith()
    # Assert: Returns True, LANGCHAIN_TRACING_V2="true" in os.environ
    ...

def test_init_langsmith_nonfatal():
    """init_langsmith catches errors and returns False."""
    # Mock os.environ to raise KeyError
    # Call init_langsmith()
    # Assert: Returns False, no exception raised
    ...
```

### Test 4: Local Cache — `tests/test_local_cache.py`

```python
def test_persist_run_summary_atomic():
    """persist_run_summary writes tmp file then replaces."""
    # Mock Path and os.replace
    # Call persist_run_summary
    # Assert: write to .tmp, then os.replace(.tmp, .json)
    ...

def test_persist_run_summary_nonfatal():
    """persist_run_summary catches IO errors and returns cleanly."""
    # Mock open() to raise PermissionError
    # Call persist_run_summary
    # Assert: Returns cleanly, logs warning
    ...
```

### Smoke Commands

```bash
# Run all Phase 6 tests
pytest tests/test_delta_logger.py tests/test_mlflow_logger.py tests/test_observability.py tests/test_local_cache.py -v

# Quick validation: modules import cleanly
python -c "from src.storage.delta_logger import DeltaAuditWriter; print('delta OK')"
python -c "from src.observability.mlflow_logger import MLflowLogger; print('mlflow OK')"

# Phase 1-5 regression check
pytest tests/test_config.py tests/test_client.py tests/test_graph.py tests/test_scorers.py -v
```

---

## Move-On Criteria

All of the following must be true before starting Phase 7:

- [ ] `DeltaAuditWriter` correctly implements the 13-column schema mapping and JSON serialization.
- [ ] `DeltaAuditWriter` uses `.mode("append")`, partitions correctly, and handles retries without local fallback.
- [ ] `read_audit_log` correctly applies `.limit(row_limit)` when `APP_ENV == "dev"`.
- [ ] `MLflowLogger` correctly extracts and logs the 4 params and 11 metrics.
- [ ] `MLflowLogger` correctly formats `.jsonl` and `.json` artifacts and deletes temp files.
- [ ] `setup_logging()` configures `structlog` for JSON output.
- [ ] `init_langsmith()` and `persist_run_summary()` are both implemented and exception-safe (non-fatal).
- [ ] All 15+ tests across Delta, MLflow, observability, and local cache pass cleanly.

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- API and CLI endpoints (Phase 7).
- Orchestration graph logic (Phase 4).
- PII masking logic in Python (handled downstream by Unity Catalog).

---

## Task Card Reference

This phase is implemented by the persistence portion of: [`tasks/05-persistence-api-cli.md`](tasks/05-persistence-api-cli.md)