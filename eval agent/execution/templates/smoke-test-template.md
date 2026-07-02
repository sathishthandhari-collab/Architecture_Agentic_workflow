# Smoke Test Template

## Phase / Task

Name the phase or task this smoke test validates.

## Preconditions

- Prior phase tests must be passing.
- Dependencies must be installed (`pip install -r requirements.txt`).
- Required env vars (if any): list them.

## Focused Test Commands

```bash
# Run the specific tests for this phase/task
pytest tests/test_target.py -v

# Quick validation: module imports and initializes
python -c "from src.path.to.module import ClassName; print('OK')"
```

## Regression Test Commands

```bash
# Run all prior phase tests to confirm no regressions
pytest tests/test_prior1.py tests/test_prior2.py tests/test_prior3.py -v
```

## Expected Result

- All focused tests pass (green).
- All regression tests pass (green).
- No import errors or unresolved dependencies.

## Failure Handling

If any smoke test fails:

1. Do **not** move to the next task.
2. Fix the failure in the same implementation session.
3. Re-run both focused and regression commands.
4. Move on only after all tests pass.

## Optional Live Service Commands

```bash
# Live Databricks (requires credentials)
pytest -m databricks -v

# Live semantic judge (requires GEMINI_API_KEY)
pytest -m semantic -v
```

These are skipped by default and do not block task completion.
