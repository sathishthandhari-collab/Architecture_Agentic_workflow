# Task 4: Graph And Scorers

## Scope

This task covers two phases:

- **Phase 4 (Graph Runtime):** Implement the LangGraph `StateGraph`, state model, all 8 node functions, conditional abort edges, pre-flight check, and circuit breaker.
- **Phase 5 (Scoring System):** Implement the scoring router and all 5 scorers (schema, logic, SQL, fuzzy, semantic judge).

---

## Part A: Graph Runtime (Phase 4)

### Owned Files

| File | Action |
|---|---|
| `src/agent/state.py` | Replace stub with `EvaluatorState` TypedDict |
| `src/agent/nodes.py` | Extend (already has `normalize_samples` from Phase 2) with all 8 node functions |
| `src/agent/evaluator_graph.py` | Replace stub with compiled `StateGraph` and `run_evaluation()` |
| `tests/test_graph.py` | Replace stub with full graph test suite |
| `tests/test_error_scenarios.py` | Add circuit breaker and pre-flight tests |

### Dependencies

| Dependency | Source |
|---|---|
| `AuditAgentClient` | `src/clients/agent_client.py` (Phase 3) |
| `run_predictions_batch` | `src/utils/batch_evaluator.py` (Phase 3) |
| `normalize_samples` | `src/agent/nodes.py` (Phase 2) |
| Config loader | `src/config/loader.py` (Phase 2) |
| All Pydantic models | `src/models/` (Phase 2) |
| Phase 3 tests passing | `pytest tests/test_client.py -v` |

### Test-First Plan (Graph)

Write all tests in `tests/test_graph.py` and `tests/test_error_scenarios.py` before implementing nodes or graph wiring. All tests mock external dependencies (client, scorers, Delta, MLflow).

**Order:**

1. `test_evaluator_state_partial_update` — Verify `TypedDict(total=False)` allows partial state.
2. `test_graph_happy_path` — Full traversal with all mocks → `status="completed"`, summary present.
3. `test_graph_unknown_agent` — Unknown agent → `status="failed"`, error code `"unknown_agent"`.
4. `test_graph_dataset_fetch_failure` — `DatasetFetchError` → `status="failed"`, no scoring attempted.
5. `test_graph_empty_dataset_after_normalization` — All invalid samples → `status="failed"`.
6. `test_graph_preflight_failure_aborts` — Pre-flight error → `status="aborted"`.
7. `test_preflight_result_included_in_predictions` — Pre-flight success sample is in final results.
8. `test_graph_circuit_breaker_trips` — 100% failure in first 5 batch samples → `status="aborted"`.
9. `test_graph_partial_batch_failure_continues` — Mixed results → `status="completed"`, scores for successes.
10. `test_graph_delta_failure_is_fatal` — Delta write failure → `status="failed"`.
11. `test_graph_mlflow_failure_is_nonfatal` — MLflow failure → `status="completed"`, warning in errors.
12. `test_circuit_breaker_trips_at_100_percent` — Unit test for `_check_circuit_breaker(5 failures)`.
13. `test_circuit_breaker_does_not_trip_on_partial` — Unit test for `_check_circuit_breaker(4 fail + 1 success)`.
14. `test_circuit_breaker_does_not_trip_below_threshold` — Unit test for `_check_circuit_breaker(3 failures)`.

### Implementation Notes (Graph)

**`state.py`:**
- Single `EvaluatorState` TypedDict with `total=False`.
- Fields: `run_id`, `agent_name`, `agent_config`, `batch_config`, `retry_config`, `raw_dataset`, `dataset`, `prediction_records`, `score_results`, `summary`, `audit_records`, `errors`, `status`, `max_samples`, `semantic_judge_enabled`, `fail_on_critical`.

**`nodes.py` — node implementation order:**
1. `load_agent_config` — calls `load_agent_registry()` + `get_agent_config()`.
2. `fetch_golden_dataset` — creates `AuditAgentClient`, calls `fetch_dataset()`.
3. `normalize_samples_node` — wraps existing `normalize_samples()`, applies `max_samples` truncation, builds `EvaluationDataset`.
4. `pre_flight_check` — executes first sample, aborts on failure, includes result in `prediction_records`.
5. `run_predictions_batch_node` — executes remaining samples via batch evaluator, applies circuit breaker check.
6. `score_predictions` — iterates successful predictions, calls scoring router (mocked in this phase).
7. `persist_audit_artifacts` — builds `AuditLogRecord` list, calls Delta writer (mocked in this phase).
8. `publish_mlflow_summary` — computes `EvaluationRunSummary`, calls MLflow logger (mocked), writes local cache.

**`evaluator_graph.py`:**
1. `build_graph()` — creates `StateGraph(EvaluatorState)`, adds all 8 nodes, adds linear edges with 4 conditional edges after fetch/normalize/preflight/batch, calls `.compile()`.
2. `run_evaluation()` — builds initial state dict, invokes compiled graph, returns final state.
3. Conditional edge helper: `_should_continue(state)` checks `state["status"]` for `"failed"` or `"aborted"`.

**Circuit breaker:**
- `_check_circuit_breaker(records, threshold=5)` — returns `True` if all first `threshold` records have `status != "success"`. Returns `False` if fewer than `threshold` records.
- Called inside `run_predictions_batch_node` after batch results are collected.
- Only checks the batch results (excludes the pre-flight sample which already succeeded).

---

## Part B: Scoring System (Phase 5)

### Owned Files

| File | Action |
|---|---|
| `src/utils/scoring_router.py` | Implement routing logic mapped in Decision 8 |
| `src/scorers/schema_scorer.py` | Implement recursive JSON comparison + value matches |
| `src/scorers/logic_scorer.py` | Implement list precision/recall logic |
| `src/scorers/sql_scorer.py` | Implement SQLGlot AST canonicalization |
| `src/scorers/fuzzy_scorer.py` | Implement rapidfuzz token_sort_ratio |
| `src/scorers/semantic_judge.py` | Implement LiteLLM JSON structured output |
| `tests/test_scorers.py` | Write full scorer test suite |

### Dependencies

| Dependency | Source |
|---|---|
| Routing Policy | `00-decisions-to-lock.md` (Decision 8) |
| Judge Policy | `00-decisions-to-lock.md` (Decision 9) |
| `ScoreBreakdown` | `src/models/scoring_models.py` |
| `SemanticJudgeResult` | `src/models/scoring_models.py` |
| `PredictionRecord` | `src/models/evaluation_models.py` |
| `EvaluationSample` | `src/models/evaluation_models.py` |

### Test-First Plan (Scorers)

Write tests in `tests/test_scorers.py`. Ensure every test has inline `# Assert:` comments.

**Router Tests:**
1. `test_routing_schema_scorer_dispatch` — Mock schema scorer, assert `route_and_score` routes correctly and wraps output in a list.
2. `test_routing_disabled_judge` — Route `semantic_match` with `semantic_judge_enabled=False` → Assert `passed=False`, `error: semantic_judge_disabled`.
3. `test_routing_scorer_exception` — Mock scorer raising Exception → Assert caught, returns `passed=False`, `error: scorer_exception`.
4. `test_routing_mismatched_evaluation_types` — `record` and `sample` have different types → Assert `metric_name=routing_error`.

**Schema Scorer Tests:**
5. `test_schema_scorer_success_shape_and_value` — Exact structure and required scalar values match → `score=1.0`.
6. `test_schema_scorer_mismatch_missing_key` — Target has key missing from prediction → `score=0.0`.
7. `test_schema_scorer_mismatch_value` — Target scalar value differs from prediction → `score=0.0`.
8. `test_schema_scorer_malformed_input` — Prediction is a string instead of dict → `score=0.0`.

**Logic Scorer Tests:**
9. `test_logic_scorer_exact_list` — Identical lists via `list_key` → `score=1.0`, `f1=1.0`.
10. `test_logic_scorer_partial_overlap` — Lists partially overlap → Assert correct F1 math, `passed=False` if under `0.8`.
11. `test_logic_scorer_missing_list_key` — `list_key` absent from prediction → `score=0.0`.
12. `test_logic_scorer_malformed_input` — Non-list targets → `passed=False`.

**SQL Scorer Tests:**
13. `test_sql_scorer_ast_match` — Format/case differences but identical AST → `score=1.0`.
14. `test_sql_scorer_parse_failure` — Invalid SQL → `score=0.0`, `error: parse_error` in detail.
15. `test_sql_scorer_missing_sql_key` — Dict missing "sql" key → `score=0.0`, `error: missing_sql_key`.

**Fuzzy Scorer Tests:**
16. `test_fuzzy_scorer_ratio` — Similar text via "text" key → Verify ratio (e.g. `0.85`).
17. `test_fuzzy_scorer_fallback_to_json` — No "text" key → Stringifies dicts and matches → `score=1.0`.
18. `test_fuzzy_scorer_empty_input` — Empty strings → Graceful handling (no div by zero).

**Semantic Judge Tests:**
19. `test_semantic_judge_success` — Mock LiteLLM returning `{"score": 0.9, "reasoning": "ok"}` → Assert `score=0.9`, `passed=True`, all 5 detail keys present (reasoning, model, tokens, latency_ms, cost).
20. `test_semantic_judge_parse_failure` — Mock LiteLLM returning raw text (invalid JSON) → Assert `score=0.0`, `passed=False`, `error: validation_error` in detail.

### Implementation Notes (Scorers)

**`scoring_router.py`**:
- `async def route_and_score(record: PredictionRecord, sample: EvaluationSample, semantic_judge_enabled: bool) -> list[ScoreBreakdown]`
- Extract `prediction` and `target` from `record`. Pass only these dicts to downstream scorers.
- Extract `list_evaluation_key` from `sample` and pass it to the logic scorer.
- Wrap all scorer invocations in `try...except Exception`.
- Output exactly the `metric_name` expected by the run summary: `schema_match`, `logic_f1`, `sql_ast_match`, `fuzzy_match`, `semantic_match`.

**`schema_scorer.py`**:
- Value-level match is explicitly required for scalar values in the golden target.
- Pass threshold is exactly `1.0`.

**`logic_scorer.py`**:
- `f1_score = 2 * (precision * recall) / (precision + recall)`. Handle `0.0` division cleanly.
- Pass threshold is `>= 0.8`.

**`sql_scorer.py`**:
- `sqlglot.parse_one(..., dialect="databricks")` on the `"sql"` key.
- Catch `sqlglot.errors.ParseError`.
- Pass threshold is exactly `1.0`.

**`fuzzy_scorer.py`**:
- Use `rapidfuzz.fuzz.token_sort_ratio` divided by `100.0`.
- Pass threshold is `>= 0.8`.

**`semantic_judge.py`**:
- Require LLM JSON output.
- Validate via `SemanticJudgeResult`.
- Ensure the `detail` dict returns exactly: `reasoning`, `model`, `tokens`, `latency_ms`, and `cost`.
- Pass threshold is `>= 0.8`.

---

## Smoke Test

```bash
# Phase 4 graph tests
pytest tests/test_graph.py tests/test_error_scenarios.py -v

# Phase 5 scorer tests
pytest tests/test_scorers.py -v

# Verify graph compiles
python -c "from src.agent.evaluator_graph import build_graph; g = build_graph(); print('graph compiled')"

# Full regression
pytest tests/test_config.py tests/test_client.py -v
```

## Move-On Criteria (Phase 4 & 5)

- [ ] `EvaluatorState` TypedDict defined.
- [ ] All 8 node functions implemented and graph compiles.
- [ ] Circuit breaker and pre-flight abort correctly.
- [ ] `scoring_router.py` safely routes, extracts values correctly, and catches exceptions.
- [ ] All 5 scorers return exactly one `ScoreBreakdown` via the router.
- [ ] Schema scorer correctly implements optional value-level match.
- [ ] Semantic judge enforces structured JSON and passes all 5 diagnostic details.
- [ ] All 20+ tests pass with inline assertions correctly fulfilled.

## Out Of Scope (Phase 4 & 5)

- Persistence (Delta/MLflow) — Phase 6.
- API/CLI — Phase 7.
