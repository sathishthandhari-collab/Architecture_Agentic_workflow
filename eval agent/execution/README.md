# Agent 7 Execution Pack

This folder is the handoff scaffold for turning `Eval-agent-product-spec.md` into a test-driven implementation plan.

## File Count Decision

Use 10 primary execution documents:
- `README.md`
- `00-decisions-to-lock.md`
- `01-foundation-repo-environment.md`
- `02-contracts-config.md`
- `03-audit-client-batch-engine.md`
- `04-langgraph-runtime.md`
- `05-scoring-system.md`
- `06-persistence-observability.md`
- `07-api-cli.md`
- `08-testing-docs-polish.md`

Use 7 task support documents under `tasks/`: one README plus 6 modular task-card placeholders.

Use 3 templates under `templates/` so the next LLM session writes consistent phase docs, task cards, and smoke-test gates.

Total scaffold: 20 markdown files.

## How The Next LLM Session Should Use This

1. Read `../Eval-agent-product-spec.md`.
2. Read `../Agent.md`.
3. Fill `00-decisions-to-lock.md` first.
4. Expand one phase file at a time.
5. Break each phase into small task cards.
6. For every task card, define the failing test first.
7. Implement only that task.
8. Run the task smoke test.
9. Fix failures before moving to the next task.

## Required TDD Rule

Every implementation task must follow this loop:

1. Write or identify the smallest relevant test.
2. Run the test and confirm it fails for the expected reason.
3. Implement the smallest working code slice.
4. Run the focused test.
5. Run the task smoke test.
6. Move on only after tests pass.

## Guardrails

- Keep the master spec as the source of truth.
- Resolve contradictions in `00-decisions-to-lock.md` before writing implementation tasks.
- Do not let a phase file become a second product spec.
- Do not combine unrelated components in a single implementation task.
- Do not skip smoke tests after a code slice passes unit tests.
