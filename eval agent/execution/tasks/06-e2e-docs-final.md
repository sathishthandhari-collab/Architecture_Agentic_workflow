# Task 6: E2E, Docs & Final Gates

## Scope

This task covers Phase 8 — the final phase of the v1 implementation. It completes the test suite with E2E tests against a mock agent server, writes all documentation, and defines the final verification matrix.

No new feature behavior is introduced. This task exists only to make the existing implementation testable, documented, and sign-off ready.

---

## Owned Files

| File | Action |
|---|---|
| `tests/conftest.py` | Add pytest markers and shared fixtures |
| `tests/mock_agent_server.py` | Implement mock audited agent (GET /eval/dataset + POST /profile) |
| `tests/test_audit_e2e.py` | Implement full E2E evaluation test suite |
| `tests/test_delta_logger.py` | Extend with `@pytest.mark.databricks` live test |
| `tests/test_scorers.py` | Extend with `@pytest.mark.semantic` live test |
| `README.md` | Replace skeleton with full README |
| `GEMINI.md` | Replace skeleton with full GEMINI.md |
| `docs/audit_contract.md` | Replace placeholder with full contract docs |
| `docs/databricks_deployment.md` | Replace placeholder with full deployment guide |

## Dependencies

| Dependency | Source |
|---|---|
| All locked decisions | `00-decisions-to-lock.md` (Decisions 1–12) |
| V1 exclusions | `00-decisions-to-lock.md` (Decision 12) |
| `run_evaluation()` | `src/agent/evaluator_graph.py` (Phase 4) |
| All Pydantic models | `src/models/` (Phase 2) |
| All scorers | `src/scorers/` (Phase 5) |
| Delta writer | `src/storage/delta_logger.py` (Phase 6) |
| MLflow logger | `src/observability/mlflow_logger.py` (Phase 6) |
| API + CLI | `src/api/main.py`, `src/cli/runner.py` (Phase 7) |
| Phase 7 tests passing | `pytest tests/test_api.py tests/test_cli.py -v` |

## Test-First Plan

Write the E2E test first, confirm it fails, then implement the mock server and docs.

**Order:**

1. `test_full_evaluation_against_mock_server` — Define the E2E test skeleton. It should fail because `mock_agent_server.py` is a stub.
2. Implement `tests/mock_agent_server.py` with `GET /eval/dataset` (3+ golden samples) and `POST /profile`.
3. Wire the E2E test to use `httpx.ASGITransport` pointing at the mock server.
4. Mock `DeltaAuditWriter` and `MLflowLogger` in the E2E test.
5. Run the E2E test and verify it passes.
6. Add `test_e2e_partial_failure` — one timeout sample, others succeed.
7. Add `test_e2e_summary_persisted_to_local_cache` — verify local cache file exists.
8. Add `@pytest.mark.databricks` live test in `test_delta_logger.py`.
9. Add `@pytest.mark.semantic` live test in `test_scorers.py`.
10. Write `README.md` — architecture diagram, quick start, CLI/API examples, MLflow usage, limitations.
11. Write `docs/audit_contract.md` — contract details, headers, golden dataset ownership.
12. Write `docs/databricks_deployment.md` — Databricks setup, catalog config, dev/prod swap.
13. Write `GEMINI.md` — repo purpose, tech stack, deterministic-first, test commands, limitations.
14. Run final verification matrix.

## Implementation Notes

**`tests/conftest.py`:**
- Register `databricks` and `semantic` markers.
- Add `mock_data_dir` fixture (tmp_path for API cache tests).

**`tests/mock_agent_server.py`:**
- Minimal FastAPI with `GET /eval/dataset` returning bare JSON list.
- `POST /profile` returning mock prediction matching expected structure.
- At least 3 golden samples covering `schema_only` and `fuzzy_match` types.
- Used via `httpx.ASGITransport` in tests, not as a deployed service.

**`tests/test_audit_e2e.py`:**
- Override config loader to point `profiling` agent at mock server.
- Mock `DeltaAuditWriter.write_batch` and `MLflowLogger.log_run`.
- Call `run_evaluation("profiling", ...)` with `semantic_judge_enabled=False`.
- Assert full pipeline completion and correct artifacts.

**Documentation content requirements:**

| File | Required Sections |
|---|---|
| `README.md` | Description, architecture diagram (Mermaid), quick start, CLI examples, API examples, MLflow usage, known limitations |
| `docs/audit_contract.md` | Contract overview, `GET /eval/dataset` spec, `request_source: auditor` header, golden dataset ownership, `EvaluationSample` schema, example JSON |
| `docs/databricks_deployment.md` | Single runtime, `databricks-connect` setup, Unity Catalog config, dev/prod swap, `DEV_READ_ROW_LIMIT`, audit table derivation, Jobs flow, no serving endpoints |
| `GEMINI.md` | Repo purpose, tech stack, deterministic-first rule, `request_source` header, append-only Delta, test commands, v1 limitations, no placeholder code |

## Smoke Test

```bash
# E2E tests
pytest tests/test_audit_e2e.py -v

# Full default suite (no live services)
pytest tests/ -v -m "not databricks and not semantic"

# Optional live Databricks
pytest -m databricks -v

# Optional live semantic judge
pytest -m semantic -v

# Verify docs exist and are not stubs
python -c "
from pathlib import Path
for f in ['README.md', 'GEMINI.md', 'docs/audit_contract.md', 'docs/databricks_deployment.md']:
    p = Path(f)
    assert p.exists(), f'{f} missing'
    assert p.stat().st_size > 200, f'{f} still a stub'
    print(f'{f}: OK')
"
```

## Move-On Criteria (Final — v1 Sign-Off)

- [ ] `tests/mock_agent_server.py` implements `GET /eval/dataset` and `POST /profile`.
- [ ] `test_full_evaluation_against_mock_server` passes with mocked Delta + MLflow.
- [ ] `test_e2e_partial_failure` passes — timeout samples don't prevent scoring.
- [ ] `test_e2e_summary_persisted_to_local_cache` passes.
- [ ] `@pytest.mark.databricks` live test exists and skips without credentials.
- [ ] `@pytest.mark.semantic` live test exists and skips without API key.
- [ ] `pytest tests/ -v -m "not databricks and not semantic"` — all green.
- [ ] `README.md` is complete (not a stub).
- [ ] `docs/audit_contract.md` is complete.
- [ ] `docs/databricks_deployment.md` is complete.
- [ ] `GEMINI.md` is complete.
- [ ] Final verification matrix (Steps 1–9 from `08-testing-docs-polish.md`) passes.
- [ ] No `print()` in non-stub production code.
- [ ] All locked decisions (1–12) are honored in the implementation.

## Out Of Scope

- New evaluation features.
- Streamlit UI — Decision 12.
- HITL workflow — Decision 12.
- Persistent relational DB — Decision 12.
- Databricks serving endpoints — Decision 12.
- Local Spark / local Delta — Decision 12.
