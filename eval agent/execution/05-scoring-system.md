# Phase 5: Scoring System

## Purpose

Implement the five deterministic and LLM-based scorers and the routing logic to dispatch prediction records to the correct scorer. After this phase, the evaluator can assign standardized `ScoreBreakdown` objects (numeric scores, pass/fail status, and diagnostic detail) to individual samples based entirely on their `evaluation_type`.

This phase isolates all evaluation logic from the orchestration graph, ensuring that scoring algorithms are individually testable and predictable.

---

## Inputs

| Input | Location |
|---|---|
| Scorer Routing Policy | `00-decisions-to-lock.md` — Decision 8 |
| Semantic Judge Enablement Policy | `00-decisions-to-lock.md` — Decision 9 |
| EvaluationSample Model | Product Spec §Phase 2 — `src/models/evaluation_models.py` |
| PredictionRecord Model | Product Spec §Phase 2 — `src/models/evaluation_models.py` |
| ScoreBreakdown Model | Product Spec §Phase 2 — `src/models/scoring_models.py` |
| SemanticJudgeResult Model | Product Spec §Phase 2 — `src/models/scoring_models.py` |

**Prior phases required:** Phase 2 (Pydantic models) and Phase 4 (Graph runtime logic) must be complete.

---

## Components

### 5.1 Scoring Router — `src/utils/scoring_router.py`

The central dispatcher for all scoring operations. It inspects the `evaluation_type` and routes the payload to the specific algorithm.

**Interface:**

```python
"""Routing logic for prediction scoring."""

from src.models.evaluation_models import PredictionRecord, EvaluationSample
from src.models.scoring_models import ScoreBreakdown
from src.scorers import schema_scorer, logic_scorer, sql_scorer, fuzzy_scorer, semantic_judge

async def route_and_score(
    record: PredictionRecord,
    sample: EvaluationSample,
    semantic_judge_enabled: bool = False
) -> list[ScoreBreakdown]:
    """Route a prediction to the correct scorer based on evaluation_type.
    
    Args:
        record: The completed prediction from the audited agent.
        sample: The original golden dataset sample (contains list_evaluation_key).
        semantic_judge_enabled: Whether LLM calls are permitted for semantic_match.
        
    Returns:
        List of ScoreBreakdown objects.
    """
    ...
```

**Metric Name Mapping:**

The router enforces that the resulting `ScoreBreakdown.metric_name` exactly matches one of the fixed keys expected by the run summary:

| `evaluation_type` | Scorer Module | Expected `metric_name` |
|---|---|---|
| `schema_only` | `schema_scorer.py` | `schema_match` |
| `precision_recall` | `logic_scorer.py` | `logic_f1` |
| `sql_ast_match` | `sql_scorer.py` | `sql_ast_match` |
| `fuzzy_match` | `fuzzy_scorer.py` | `fuzzy_match` |
| `semantic_match` | `semantic_judge.py` | `semantic_match` |

**Rules:**

1. **Input Validation:** The router must verify that `record.evaluation_type` matches `sample.evaluation_type`. If there is a mismatch, return a failed `ScoreBreakdown` immediately with `metric_name="routing_error"` and `score=0.0`.
2. **Payload Extraction:** The router extracts `prediction = record.prediction` and `target = record.target`. It passes these explicitly to the downstream scorers. It does not pass the full `PredictionRecord` object to the individual scorers.
3. **Plumbing `list_evaluation_key`:** For `precision_recall`, the router extracts `sample.list_evaluation_key` and passes it as a kwarg to the logic scorer.
4. **Judge Enablement:** If `evaluation_type == "semantic_match"` but `semantic_judge_enabled == False`:
   - Do **not** substitute a different scorer.
   - Return a failed `ScoreBreakdown` with `metric_name="semantic_match"`, `score=0.0`, `passed=False`, and a `detail` dict containing `{"error": "semantic_judge_disabled"}`.
5. **Async Propagation:** Because `semantic_judge` is async (LiteLLM call), `route_and_score` must be an `async def` function. It should `await` the semantic judge, but can call the deterministic scorers synchronously.
6. **Exception Safety:** The router must wrap every scorer invocation in a broad `try...except Exception:` block.
   - If an exception occurs, catch it.
   - Return `[ScoreBreakdown(metric_name=expected_metric, score=0.0, passed=False, detail={"error": "scorer_exception", "message": str(e)})]`.
   - The router must **never** raise an exception to the LangGraph node.
7. **Return Shape:** The interface returns `list[ScoreBreakdown]`. In v1, each scorer returns exactly one breakdown, so the router wraps the scorer's single `ScoreBreakdown` output in a list: `return [breakdown]`.

---

### 5.2 Schema Scorer — `src/scorers/schema_scorer.py`

Performs structural validation of the prediction against the target.

**Interface:**

```python
"""Deterministic recursive JSON schema scorer."""

from src.models.scoring_models import ScoreBreakdown

def score(prediction: dict, target: dict) -> ScoreBreakdown:
    """Evaluate recursive JSON key/shape equality."""
    ...
```

**Rules:**

1. **Recursive Key Match:** Traverse the `target` dict recursively. Ensure every key present in the `target` exists in the `prediction`, and that the data types (dict, list, str, int, bool) match for nested structures.
2. **Optional Value-Level Match:** If a scalar key in the `target` (string, int, boolean) has a non-null, non-empty value, the scorer must assert that the `prediction`'s value for that key is an exact match. This allows the golden dataset to enforce both shape ("must have a 'status' key") and value ("'status' must be 'active'").
3. **Extra Keys:** The `prediction` is allowed to contain extra keys not defined in the `target`. Only the keys defined in the `target` are asserted.
4. **Threshold:** If both structure and required scalar values match completely, `score=1.0` and `passed=True`. If any key is missing, type mismatches, or scalar value mismatches, `score=0.0` and `passed=False`.
5. **Diagnostic Detail:** If `passed=False`, the `detail` dict must contain a list of mismatched paths (e.g., `{"mismatches": ["root.customer.id (missing)", "root.status (value mismatch)"]}`).
6. **Output Metric:** Always return `metric_name="schema_match"`.

---

### 5.3 Logic Scorer — `src/scorers/logic_scorer.py`

Evaluates intersection-based precision, recall, and F1 on lists.

**Interface:**

```python
"""Deterministic list intersection scorer."""

from src.models.scoring_models import ScoreBreakdown

def score(prediction: dict, target: dict, list_key: str | None = None) -> ScoreBreakdown:
    """Evaluate precision/recall logic on lists."""
    ...
```

**Rules:**

1. **Key Extraction:** If `list_key` is provided, extract the lists using `prediction.get(list_key, [])` and `target.get(list_key, [])`. If `list_key` is `None`, treat the prediction and target as lists themselves (if they are lists).
2. **Type Safety:** If the extracted targets are not lists, return `score=0.0`, `passed=False`, and a `detail` error indicating invalid types.
3. **Intersection Calculation:** Convert lists to sets of strings (serialize dicts to sorted JSON strings if list elements are objects) to compute intersection.
4. **Metrics:** Compute:
   - `true_positives = len(pred_set & target_set)`
   - `false_positives = len(pred_set - target_set)`
   - `false_negatives = len(target_set - pred_set)`
   - `precision = TP / (TP + FP)` (handle div by zero → 0.0)
   - `recall = TP / (TP + FN)` (handle div by zero → 0.0)
   - `f1_score = 2 * (precision * recall) / (precision + recall)` (handle div by zero -> 0.0)
5. **Threshold:** `passed = True` if `f1_score >= 0.8` (fixed threshold).
6. **Diagnostic Detail:** The `detail` dict must include `{"precision": p, "recall": r, "missing_elements": [...], "extra_elements": [...]}`.
7. **Output Metric:** Always return `metric_name="logic_f1"`.

---

### 5.4 SQL Scorer — `src/scorers/sql_scorer.py`

Evaluates SQL semantic equivalence, ignoring formatting, aliases, and casing.

**Interface:**

```python
"""Deterministic SQL AST canonicalization scorer."""

from src.models.scoring_models import ScoreBreakdown

def score(prediction: dict, target: dict) -> ScoreBreakdown:
    """Evaluate SQL AST equivalence using SQLGlot."""
    ...
```

**Rules:**

1. **Key Extraction:** Extract the SQL string from `target.get("sql")` and `prediction.get("sql")`. If the "sql" key is missing from either, return `score=0.0`, `passed=False` with `detail={"error": "missing_sql_key"}`.
2. **Canonicalization:** Use `sqlglot.parse_one(sql_string).sql(dialect="databricks")` to generate canonical forms for both prediction and target.
3. **Parse Failure:** If `sqlglot` raises `sqlglot.errors.ParseError`, catch it. Return `score=0.0`, `passed=False`, and place the stringified parse error in `detail={"error": "parse_error", "message": "..."}`.
4. **AST Comparison:** Compare the canonicalized SQL strings for exact string equality.
5. **Threshold:** If AST matches, `score=1.0` and `passed=True`. Else, `score=0.0` and `passed=False`.
6. **Diagnostic Detail:** Include `{"canonical_prediction": "...", "canonical_target": "..."}` in the `detail` on mismatch.
7. **Output Metric:** Always return `metric_name="sql_ast_match"`.

---

### 5.5 Fuzzy Scorer — `src/scorers/fuzzy_scorer.py`

Evaluates fuzzy text similarity for outputs like entity descriptions or generated documentation.

**Interface:**

```python
"""Deterministic fuzzy string matching scorer."""

from src.models.scoring_models import ScoreBreakdown

def score(prediction: dict, target: dict) -> ScoreBreakdown:
    """Evaluate fuzzy text match using RapidFuzz."""
    ...
```

**Rules:**

1. **Key Extraction:** Extract strings from `target.get("text")` and `prediction.get("text")`. If the "text" key is missing, serialize the entire `prediction` and `target` dictionaries to JSON strings and compare those.
2. **Algorithm:** Use `rapidfuzz.fuzz.token_sort_ratio(pred_str, target_str)`. This ignores word order but penalizes missing/extra words.
3. **Normalization:** `rapidfuzz` returns `0 - 100`. Normalize this to `0.0 - 1.0` by dividing by 100.
4. **Threshold:** `passed = True` if `score >= 0.8` (fixed deterministic threshold).
5. **Diagnostic Detail:** Include `{"ratio": score, "prediction_length": len(pred), "target_length": len(target)}` in `detail`.
6. **Output Metric:** Always return `metric_name="fuzzy_match"`.

---

### 5.6 Semantic Judge — `src/scorers/semantic_judge.py`

Calls the LLM to assess semantic equivalence when deterministic scoring falls short.

**Interface:**

```python
"""LLM-as-a-judge semantic equivalence scorer."""

import os
from src.models.scoring_models import ScoreBreakdown, SemanticJudgeResult

async def score(prediction: dict, target: dict) -> ScoreBreakdown:
    """Evaluate semantic equivalence using LiteLLM."""
    ...
```

**Rules:**

1. **Model Setup:** Read the model string from `os.getenv("SEMANTIC_JUDGE_MODEL", "gemini/gemini-3.0-pro")`.
2. **Prompt Contract:** The prompt must include both the JSON-serialized prediction and target. It must explicitly request output in JSON format conforming to the `SemanticJudgeResult` schema: `{"score": float, "reasoning": "string"}`.
3. **LLM Call:** Use `litellm.acompletion(...)` (async completion). Enable `response_format={"type": "json_object"}` if the provider supports it, or append formatting instructions to the system prompt.
4. **Pydantic Validation:** Parse the LLM string response using `SemanticJudgeResult.model_validate_json(llm_output)`.
5. **Parse Failure:** If the output is malformed and fails validation, catch the Pydantic `ValidationError`. Return `score=0.0`, `passed=False`, and put the raw LLM output and the validation error inside `detail`. **No implicit zeros — failures must be explicitly diagnosable.**
6. **Threshold:** `passed = True` if the parsed `score >= 0.8`.
7. **Per-Sample Logging (Diagnostic Detail):** The `detail` dict **must** include the reasoning and cost metadata exactly as follows:
   - `reasoning: str` (from parsed model)
   - `model: str` (the LiteLLM model name)
   - `tokens: int` (from `response.usage.total_tokens` or 0)
   - `latency_ms: int` (measured around the `acompletion` call)
   - `cost: float` (extracted from LiteLLM response metadata if available, or 0.0)
8. **Output Metric:** Always return `metric_name="semantic_match"`.

---

## TDD and Smoke-Test Gate

### Test 1: Scoring Router — `tests/test_scorers.py`

```python
"""Tests for the scoring system (router and individual scorers)."""

import pytest
from unittest.mock import patch, MagicMock
from src.utils import scoring_router
from src.models.evaluation_models import PredictionRecord, EvaluationSample

@pytest.fixture
def base_record():
    return PredictionRecord(
        run_id="run1", agent_name="agent", sample_id="s1", evaluation_type="schema_only",
        status="success", latency_ms=100, prediction={"k": "v"}, target={"k": "v"}, error=None
    )

@pytest.fixture
def base_sample():
    return EvaluationSample(
        sample_id="s1", evaluation_type="schema_only", input={}, expected_output={"k": "v"}
    )

@pytest.mark.asyncio
async def test_routing_schema_scorer_dispatch(base_record, base_sample):
    """Router correctly dispatches schema_only to schema_scorer."""
    # Assert: route_and_score returns a list of 1 breakdown
    # Assert: breakdown.metric_name == "schema_match"
    # Assert: breakdown.score == 1.0
    ...

@pytest.mark.asyncio
async def test_routing_disabled_judge(base_record, base_sample):
    """Router returns failed breakdown when semantic judge disabled."""
    base_record.evaluation_type = "semantic_match"
    base_sample.evaluation_type = "semantic_match"
    
    # Call route_and_score(record, sample, semantic_judge_enabled=False)
    # Assert: breakdown[0].passed is False
    # Assert: breakdown[0].detail["error"] == "semantic_judge_disabled"
    ...

@pytest.mark.asyncio
async def test_routing_scorer_exception(base_record, base_sample):
    """Router catches internal scorer exceptions and returns failed breakdown."""
    # Mock schema_scorer.score to raise RuntimeError("mock error")
    # Call route_and_score(record, sample)
    # Assert: breakdown[0].passed is False
    # Assert: breakdown[0].detail["error"] == "scorer_exception"
    # Assert: "mock error" in breakdown[0].detail["message"]
    ...

@pytest.mark.asyncio
async def test_routing_mismatched_evaluation_types(base_record, base_sample):
    """Router catches mismatched sample/record types."""
    base_record.evaluation_type = "schema_only"
    base_sample.evaluation_type = "fuzzy_match"
    # Assert: breakdown[0].metric_name == "routing_error"
    ...
```

### Test 2: Schema Scorer — `tests/test_scorers.py`

```python
def test_schema_scorer_success_shape_and_value():
    """Schema scorer returns 1.0 on exact key match and scalar value match."""
    from src.scorers.schema_scorer import score
    target = {"id": "123", "nested": {"status": "active"}}
    prediction = {"id": "123", "nested": {"status": "active"}, "extra": "ignored"}
    
    # Assert: result.score == 1.0
    # Assert: result.passed is True
    ...

def test_schema_scorer_mismatch_missing_key():
    """Schema scorer returns 0.0 on missing target keys."""
    from src.scorers.schema_scorer import score
    target = {"id": "123", "name": "bob"}
    prediction = {"id": "123"}
    
    # Assert: result.score == 0.0
    # Assert: result.passed is False
    # Assert: "mismatches" list in detail contains reference to missing "name" key
    ...

def test_schema_scorer_mismatch_value():
    """Schema scorer returns 0.0 on mismatched target scalar values."""
    from src.scorers.schema_scorer import score
    target = {"id": "123"}
    prediction = {"id": "999"}
    
    # Assert: result.score == 0.0
    # Assert: "mismatches" list in detail contains reference to value mismatch
    ...
    
def test_schema_scorer_malformed_input():
    """Schema scorer handles non-dict input gracefully."""
    from src.scorers.schema_scorer import score
    # Assert: calling score(prediction="not_a_dict", target={"a": "b"}) returns score=0.0
    ...
```

### Test 3: Logic Scorer — `tests/test_scorers.py`

```python
def test_logic_scorer_exact_list():
    """Logic scorer returns 1.0 for identical list contents via list_key."""
    from src.scorers.logic_scorer import score
    target = {"items": ["a", "b", "c"]}
    prediction = {"items": ["c", "b", "a"]}
    
    # Call score(prediction, target, list_key="items")
    # Assert: result.score == 1.0
    # Assert: result.detail["precision"] == 1.0
    ...

def test_logic_scorer_partial_overlap():
    """Logic scorer computes correct F1 for partial overlap."""
    from src.scorers.logic_scorer import score
    target = {"items": ["a", "b", "c"]}
    prediction = {"items": ["b", "c", "d"]}
    
    # Call score(prediction, target, list_key="items")
    # TP=2, FP=1, FN=1 -> Prec=0.66, Rec=0.66, F1=0.66
    # Assert: result.score == pytest.approx(0.666, 0.01)
    # Assert: result.passed is False (since 0.66 < 0.8)
    ...

def test_logic_scorer_missing_list_key():
    """Logic scorer handles missing list_key gracefully."""
    from src.scorers.logic_scorer import score
    target = {"items": ["a"]}
    prediction = {"other": ["a"]}
    
    # Call score(prediction, target, list_key="items")
    # Extracted prediction list is [], target is ["a"]. F1 = 0.0
    # Assert: result.score == 0.0
    ...

def test_logic_scorer_malformed_input():
    """Logic scorer handles non-list extraction targets gracefully."""
    from src.scorers.logic_scorer import score
    target = {"items": "not a list"}
    prediction = {"items": ["a"]}
    # Assert: score(..., list_key="items") returns passed=False
    ...
```

### Test 4: SQL Scorer — `tests/test_scorers.py`

```python
def test_sql_scorer_ast_match():
    """SQL scorer matches semantically identical but formatted differently SQL."""
    from src.scorers.sql_scorer import score
    target = {"sql": "SELECT id, name FROM users"}
    prediction = {"sql": "select id,\nname from users;"}
    
    # Assert: result.score == 1.0
    # Assert: result.passed is True
    ...

def test_sql_scorer_parse_failure():
    """SQL scorer returns 0.0 with ParseError detail on invalid SQL."""
    from src.scorers.sql_scorer import score
    target = {"sql": "SELECT id FROM users"}
    prediction = {"sql": "SELECT id FROM"} # invalid syntax
    
    # Assert: result.score == 0.0
    # Assert: result.passed is False
    # Assert: result.detail["error"] == "parse_error"
    ...
    
def test_sql_scorer_missing_sql_key():
    """SQL scorer returns 0.0 if 'sql' key is missing from prediction."""
    from src.scorers.sql_scorer import score
    target = {"sql": "SELECT id FROM users"}
    prediction = {"query": "SELECT id FROM users"}
    
    # Assert: result.score == 0.0
    # Assert: result.detail["error"] == "missing_sql_key"
    ...
```

### Test 5: Fuzzy Scorer — `tests/test_scorers.py`

```python
def test_fuzzy_scorer_ratio():
    """Fuzzy scorer returns correct ratio between 0.0 and 1.0."""
    from src.scorers.fuzzy_scorer import score
    target = {"text": "The quick brown fox"}
    prediction = {"text": "The quick brown cat"}
    
    # Call score
    # Assert: result.score > 0.5 and result.score < 1.0
    # Assert: "ratio" in result.detail
    ...
    
def test_fuzzy_scorer_fallback_to_json():
    """Fuzzy scorer serializes to JSON if 'text' key is missing."""
    from src.scorers.fuzzy_scorer import score
    target = {"data": "quick fox"}
    prediction = {"data": "quick fox"}
    
    # Call score
    # Assert: result.score == 1.0
    ...
```

### Test 6: Semantic Judge — `tests/test_scorers.py`

```python
@pytest.mark.asyncio
async def test_semantic_judge_success():
    """Semantic judge parses valid LiteLLM JSON output correctly."""
    from src.scorers.semantic_judge import score
    # Mock litellm.acompletion to return {"score": 0.95, "reasoning": "Good match"}
    # Assert: result.score == 0.95
    # Assert: result.passed is True (0.95 >= 0.8)
    # Assert: result.detail contains "reasoning", "tokens", "model", "latency_ms", "cost"
    ...

@pytest.mark.asyncio
async def test_semantic_judge_parse_failure():
    """Semantic judge parse failure returns explicitly diagnosable error breakdown."""
    from src.scorers.semantic_judge import score
    # Mock litellm.acompletion to return "I think it is a 0.5" (invalid JSON)
    # Assert: result.score == 0.0
    # Assert: result.passed is False
    # Assert: "validation_error" in result.detail
    ...
```

### Smoke Commands

```bash
# Run all Phase 5 tests
pytest tests/test_scorers.py -v

# Quick validation: router module imports cleanly
python -c "from src.utils.scoring_router import route_and_score; print('router OK')"

# Phase 1-4 regression check
pytest tests/test_config.py tests/test_client.py tests/test_graph.py -v
```

---

## Move-On Criteria

All of the following must be true before starting Phase 6:

- [ ] `scoring_router.py` exactly maps `evaluation_type` to specific scorers and expected `metric_name`s.
- [ ] Router accurately extracts `prediction` and `target` from `PredictionRecord`.
- [ ] Router correctly extracts `list_evaluation_key` from the `EvaluationSample` and passes it to the logic scorer.
- [ ] Router catches scorer exceptions and never raises.
- [ ] Router correctly handles disabled semantic judge, safely returning an error breakdown.
- [ ] Schema scorer implements value-level matching on scalar keys.
- [ ] Logic scorer accurately implements intersection-based F1 logic with a `0.8` pass threshold.
- [ ] SQL scorer strictly parses SQL using `sqlglot` and handles ParseErrors gracefully.
- [ ] Semantic judge extracts and records all 5 diagnostic metrics (reasoning, model, tokens, latency, cost).
- [ ] All 20+ tests in `test_scorers.py` have inline assertion comments and pass cleanly.

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- LangGraph node integration (already implemented in Phase 4's `score_predictions` node).
- Persistence of score results to Delta or MLflow (Phase 6).
- API or CLI (Phase 7).

---

## Task Card Reference

This phase is implemented by the scorer portion of: [`tasks/04-graph-and-scorers.md`](tasks/04-graph-and-scorers.md)
