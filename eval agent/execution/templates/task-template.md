# Task N: Title

## Scope

One paragraph describing the smallest useful implementation slice this task covers. If the task spans multiple phases, state them explicitly (e.g., "This task covers Phase X (Component A) and Phase Y (Component B)").

---

## Owned Files

| File | Action |
|---|---|
| `src/path/to/module.py` | Replace stub with full implementation |
| `tests/test_file.py` | Replace stub with full test suite |

## Dependencies

| Dependency | Source |
|---|---|
| Locked decision name | `00-decisions-to-lock.md` (Decision N) |
| Model or class name | `src/models/file.py` (Phase N) |
| Prior task tests passing | `pytest tests/test_prior.py -v` |

## Test-First Plan

Write all tests before implementing. Tests use mocked dependencies — no live services.

**Order:**

1. `test_first_scenario` — Setup → expected behavior → assertion.
2. `test_second_scenario` — Setup → expected behavior → assertion.
3. `test_error_path` — Setup → expected failure → assertion.

## Implementation Notes

**`module.py` implementation checklist:**

1. Step 1 — what to build first.
2. Step 2 — what to build next.
3. Step 3 — wiring and integration.

**`other_module.py` implementation checklist:**

1. Step 1.
2. Step 2.

## Smoke Test

```bash
# Run this task's tests
pytest tests/test_file.py -v

# Verify imports
python -c "from src.path.to.module import ClassName; print('OK')"

# Regression check
pytest tests/test_prior1.py tests/test_prior2.py -v
```

## Move-On Criteria

- [ ] All N tests in `tests/test_file.py` pass.
- [ ] Component X behaves correctly under rule Y.
- [ ] Prior phase tests still pass.

## Out Of Scope

- Feature A — Phase/Task M.
- Feature B — Phase/Task M+1.
