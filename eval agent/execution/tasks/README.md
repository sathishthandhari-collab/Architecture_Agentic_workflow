# Task Cards

This folder should contain the smaller implementation packets used by the next LLM session.

## Suggested Task Count

Start with 6 task cards:
- `01-scaffold-repo.md`
- `02-config-and-models.md`
- `03-client-and-batch.md`
- `04-graph-and-scorers.md`
- `05-persistence-api-cli.md`
- `06-e2e-docs-final.md`

Split any task further if it would require editing too many unrelated files or cannot be smoke-tested in under a few commands.

## Required Task Shape

Each task card should contain:
- Scope.
- Files owned by the task.
- Dependencies.
- Test-first plan.
- Implementation steps.
- Focused smoke test.
- Move-on criteria.
- Out-of-scope items.

## TDD Rule

A task is not complete until its focused test and smoke test pass. If the smoke test fails, the same LLM session should fix that failure before starting the next task.
