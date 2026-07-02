# Phase N: Title

## Purpose

State why this phase exists in one paragraph. Explain what implementation risk it removes and what becomes possible after it completes.

---

## Inputs

| Input | Location |
|---|---|
| Spec section name | Product Spec §Phase N — section name |
| Locked decision | `00-decisions-to-lock.md` — Decision X |

**Prior phases required:** Phase N-1 must be complete (describe what must be working).

---

## Components

### N.1 Component Name — `src/path/to/module.py`

Describe the component and its responsibility.

**Interface:**

```python
"""Module docstring."""

def function_name(arg: Type) -> ReturnType:
    """Describe what this function does.

    Args:
        arg: Description.

    Returns:
        Description.
    """
    ...
```

**Rules:**

- Rule 1 — cite the locked decision number.
- Rule 2 — cite the product spec section.
- Rule 3 — boundary conditions and error handling.

### N.2 Next Component — `src/path/to/other.py`

Repeat the same pattern for each component in this phase.

---

## TDD and Smoke-Test Gate

### Test 1: Descriptive Name — `tests/test_file.py`

```python
def test_descriptive_name():
    """What this test proves in one sentence."""
    # Setup: describe what to mock or prepare
    # Act: describe what to call
    # Assert: describe what to verify
    ...
```

### Test 2: Next Test — `tests/test_file.py` (continued)

```python
def test_next_descriptive_name():
    """What this test proves."""
    ...
```

### Smoke Commands

```bash
# Run all Phase N tests
pytest tests/test_file.py -v

# Quick validation: module imports cleanly
python -c "from src.path.to.module import ClassName; print('OK')"

# Prior phases regression check
pytest tests/test_prior.py -v
```

---

## Move-On Criteria

All of the following must be true before starting Phase N+1:

- [ ] Component X implements interface Y with correct behavior.
- [ ] Rule Z from Decision D is enforced.
- [ ] `pytest tests/test_file.py -v` passes — all tests green.
- [ ] Prior phase smoke tests still pass (no regressions).

---

## Out Of Scope

Do **not** implement any of the following in this phase:

- Feature A — Phase M.
- Feature B — Phase M+1.

---

## Task Card Reference

This phase is implemented by: [`tasks/NN-task-name.md`](tasks/NN-task-name.md)
