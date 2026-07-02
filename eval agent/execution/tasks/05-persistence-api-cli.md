# Task 5: Persistence, API & CLI

## Scope

This task covers two phases:

- **Phase 6 (Persistence & Observability):** Implement Delta Lake audit logging, MLflow logging, structured logging, LangSmith integration, and local caching.
- **Phase 7 (API & CLI):** Expose the graph via FastAPI and CLI endpoints.

> **Note:** The API & CLI portion of this task depends on the Phase 7 spec, which is pending. The persistence portion below is fully specified.

---

## Part A: Persistence & Observability (Phase 6)

### Owned Files

| File | Action |
|---|---|
| `src/storage/delta_logger.py` | Implement `DeltaAuditWriter` via `databricks-connect` |
| `src/observability/mlflow_logger.py` | Implement `MLflowLogger` |
| `src/observability/structured_logging.py` | Implement `structlog` JSON configuration |
| `src/observability/langsmith_logger.py` | Implement optional LangSmith initialization |
| `src/storage/local_cache.py` | Implement atomic JSON write for run summaries |
| `tests/test_delta_logger.py` | Write full Delta persistence test suite |
| `tests/test_mlflow_logger.py` | Write full MLflow test suite |
| `tests/test_observability.py` | Write full logging and tracing test suite |
| `tests/test_local_cache.py` | Write full local cache test suite |

### Dependencies

| Dependency | Source |
|---|---|
| Databricks Rules | `00-decisions-to-lock.md` (Decision 6) |
| Persistence Policy | `00-decisions-to-lock.md` (Decision 10) |
| `AuditLogRecord` | `src/models/evaluation_models.py` |
| `EvaluationRunSummary` | `src/models/evaluation_models.py` |
| `EvaluationSample` | `src/models/evaluation_models.py` |
| `structlog` library | PyPI requirement |
| `mlflow` library | PyPI requirement |
| `databricks-connect` | PyPI requirement |

### Test-First Plan (Persistence)

Write tests across the following four files. Ensure every test has inline `# Assert:` comments.

**Delta Logger Tests (`tests/test_delta_logger.py`):**
1. `test_delta_table_derivation` — Mock DatabricksSession, verify table name is `catalog.schema.audit_log`.
2. `test_delta_serialization_rules` — Pass an `AuditLogRecord`, verify `scores` is a JSON string, and `prediction`/`error`/`target` are extracted as strings in the resulting DataFrame structure.
3. `test_delta_write_batch_append` — Mock `saveAsTable`, assert `.write.format("delta").mode("append").partitionBy("agent_name", "date(created_at)")` was called.
4. `test_delta_write_retries_on_failure` — Mock `saveAsTable` to fail twice, succeed third time. Assert called 3 times.
5. `test_delta_read_limit_dev` — Mock `read_audit_log` with `env="dev"`, assert `.limit(row_limit)` is appended to query.
6. `test_live_delta_write` — Live integration test using `@pytest.mark.databricks` writing to the dev catalog.

**MLflow Logger Tests (`tests/test_mlflow_logger.py`):**
7. `test_mlflow_log_params` — Mock `mlflow.log_params`, verify 4 exact params are passed (`agent_name`, `run_id`, `total_samples`, `semantic_judge_enabled`).
8. `test_mlflow_log_metrics` — Mock `mlflow.log_metrics`, verify 11 exact metrics are passed (counts + 6 scorer keys + rates).
9. `test_mlflow_log_artifacts` — Mock `mlflow.log_artifact`, verify called 3 times with JSON/JSONL temp files.
10. `test_mlflow_failure_is_nonfatal` — Raise exception in `log_run`, assert it is caught and logs a warning without crashing.

**Structured & LangSmith Logging Tests (`tests/test_observability.py`):**
11. `test_setup_logging_configures_json` — Call `setup_logging`, verify `JSONRenderer` is in the processor chain.
12. `test_init_langsmith_enabled` — Mock `SEMANTIC_JUDGE_ENABLED=true` and `LANGSMITH_API_KEY`, assert returns True and sets `LANGCHAIN_TRACING_V2`.
13. `test_init_langsmith_nonfatal` — Mock `os.environ` to raise KeyError, assert returns False and does not crash.

**Local Cache Tests (`tests/test_local_cache.py`):**
14. `test_persist_run_summary_atomic` — Mock `Path` and `os.replace`, verify temporary `.tmp` file is used before replacement.
15. `test_persist_run_summary_nonfatal` — Mock `open()` to raise PermissionError, assert caught gracefully and logs warning.

### Implementation Notes (Persistence)

**`delta_logger.py`**:
- Require exactly the 13 schema columns via `StructType` mapping.
- explicitly JSON serialize: `scores` (from dict to str), `prediction_json` (from dict to str or None), `error_json` (from dict to str or None), `target_json` (from dict to str).
- Do not use `mode("overwrite")`.
- `read_audit_log` must conditionally append `.limit(row_limit)` if `env == "dev"`.
- Use `tenacity` for the 3x retry on `saveAsTable`.

**`mlflow_logger.py`**:
- Use `with mlflow.start_run(...)` block.
- Metrics dictionary must extract exact metric keys: `schema_match_mean`, `logic_f1_mean`, `sql_ast_match_mean`, `fuzzy_match_mean`, `semantic_match_mean`, `overall_score_mean`.
- Artifact temp files: write `.jsonl` for `dataset_snapshot` and `audit_records` (using `model_dump_json()` iteratively) and `.json` for the run summary.
- Catch `Exception` on the entire block.

**`structured_logging.py`**:
- Call `structlog.configure` and set `processors=[..., structlog.processors.JSONRenderer()]`.

**`langsmith_logger.py`**:
- Set environment variables `LANGCHAIN_TRACING_V2=true` and `LANGCHAIN_PROJECT="agent-evaluation"`.
- Catch all exceptions.

**`local_cache.py`**:
- Write summary via `model_dump_json()` to `{base_dir}/{run_id}.json.tmp`.
- `os.replace` to `{base_dir}/{run_id}.json`.
- Catch `OSError`.

---

## Part B: API & CLI (Phase 7)

> **Pending:** This section will be expanded when `07-api-cli.md` is finalized. It will cover:
> - `src/api/main.py` (`POST /evaluate`, `GET /jobs`, `GET /health`)
> - FastAPI BackgroundTasks integration
> - `src/cli/runner.py`

---

## Smoke Test

```bash
# Phase 6 persistence tests
pytest tests/test_delta_logger.py tests/test_mlflow_logger.py tests/test_observability.py tests/test_local_cache.py -v

# Quick validation: modules import cleanly
python -c "from src.storage.delta_logger import DeltaAuditWriter; print('delta OK')"
python -c "from src.observability.mlflow_logger import MLflowLogger; print('mlflow OK')"

# Full regression
pytest tests/test_config.py tests/test_client.py tests/test_scorers.py tests/test_graph.py -v
```

## Move-On Criteria (Phase 6)

- [ ] `DeltaAuditWriter` correctly implements the 13-column schema mapping and JSON serialization.
- [ ] `DeltaAuditWriter` uses `.mode("append")`, partitions correctly, and handles retries without local fallback.
- [ ] `read_audit_log` correctly applies `.limit(row_limit)` when `APP_ENV == "dev"`.
- [ ] `MLflowLogger` correctly extracts and logs the 4 params and 11 metrics.
- [ ] `MLflowLogger` correctly formats `.jsonl` and `.json` artifacts and deletes temp files.
- [ ] `setup_logging()` configures `structlog` for JSON output.
- [ ] `init_langsmith()` and `persist_run_summary()` are both implemented and exception-safe (non-fatal).
- [ ] All 15 tests across Delta, MLflow, observability, and local cache pass cleanly.

## Out Of Scope (Phase 6)

- API and CLI endpoints (Phase 7).
- Orchestration graph logic (Phase 4).
- PII masking logic in Python (handled downstream by Unity Catalog).
