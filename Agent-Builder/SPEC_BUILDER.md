# Spec Builder

`spec_builder` is a local, stdlib-only execution orchestrator for the agent execution packs in this repository.

It does not replace the coding model. It drives a configured coding CLI one task at a time, records state, and enforces command gates before moving on.

## Basic Usage

Use `python3 -m spec_builder` in this workspace. If your shell maps `python` to Python 3, `python -m spec_builder` is also fine.

List task cards:

```bash
python3 -m spec_builder list --agent-dir "eval agent"
```

Render a prompt without running a coding agent:

```bash
python3 -m spec_builder render-prompt \
  --agent-dir "eval agent" \
  --task 01-scaffold-repo \
  --target-repo "../banking-eval-framework"
```

Dry-run a task and record state:

```bash
python3 -m spec_builder run \
  --agent-dir "eval agent" \
  --task 01-scaffold-repo \
  --target-repo "../banking-eval-framework" \
  --dry-run
```

Run a task through a coding CLI:

```bash
python3 -m spec_builder run \
  --agent-dir "eval agent" \
  --task 01-scaffold-repo \
  --target-repo "../banking-eval-framework" \
  --coder-command "codex exec --model gpt-5.5" \
  --test-command "pytest tests/test_config.py -v" \
  --max-repairs 2 \
  --command-timeout-seconds 3600
```

If the coding command needs a prompt file path instead of stdin, use `{prompt_file}`:

```bash
python3 -m spec_builder run \
  --agent-dir "eval agent" \
  --task 01-scaffold-repo \
  --coder-command "some-coder --prompt {prompt_file}" \
  --test-command "pytest tests/ -v"
```

Show recent runs:

```bash
python3 -m spec_builder status --agent-dir "eval agent"
```

Show the next task that has not passed:

```bash
python3 -m spec_builder next --agent-dir "eval agent"
```

Run the next not-yet-passed task:

```bash
python3 -m spec_builder run \
  --agent-dir "eval agent" \
  --next \
  --target-repo "../banking-eval-framework" \
  --coder-command "codex exec --model gpt-5.5" \
  --test-command "pytest tests/ -v"
```

## How It Works

For each run, the builder:

1. Discovers task cards from `execution/tasks/`.
2. Maps task cards to relevant phase docs.
3. Renders a bounded coding prompt with the authority chain and file paths.
4. Invokes the configured coding command.
5. Runs explicit `--test-command` gates, or smoke commands from docs when `--auto-smoke` is enabled.
6. Sends a repair prompt when a command gate fails and `--max-repairs` allows another attempt.
7. Records the run in `.spec_builder/state.sqlite`.
8. Writes run artifacts under `.spec_builder/runs/`.

The default context mode uses file paths because CLI coding agents can inspect the workspace directly. Use `--context-mode embed` only for API-style tools that cannot read files.

## Recommended Workflow

Use strong models for implementation and review. Use this builder for orchestration:

```text
execution task card
  -> builder prompt
  -> coding CLI
  -> focused test
  -> repair loop
  -> smoke gate
  -> checkpoint
  -> next task
```

Do not let tasks pass without tests unless you deliberately use `--allow-no-tests`.
