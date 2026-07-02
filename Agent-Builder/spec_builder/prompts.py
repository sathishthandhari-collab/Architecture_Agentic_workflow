from __future__ import annotations

from pathlib import Path

from .models import BuilderConfig, CommandResult, ExecutionPack, TaskSpec
from .specs import build_context_paths, read_text


def render_initial_prompt(
    pack: ExecutionPack,
    task: TaskSpec,
    config: BuilderConfig,
) -> str:
    context_paths = build_context_paths(pack, task)
    path_lines = "\n".join(
        f"- `{_display_path(path, pack.repo_root)}`" for path in context_paths
    )
    task_text = read_text(task.path)
    embedded_context = _render_embedded_context(
        context_paths,
        pack.repo_root,
        enabled=config.context_mode == "embed",
    )

    target_repo = (
        str(config.target_repo.resolve())
        if config.target_repo is not None
        else "[not configured]"
    )

    return f"""# Spec Builder Task Execution Prompt

You are executing exactly one implementation task from a banking agent execution pack.

## Operating Rules

- Treat the product spec and locked decisions as binding.
- Do not redesign the product or broaden the task scope.
- Implement only the task card below and the phase requirements it references.
- Follow test-first development: write or identify the focused failing test first, then implement the smallest working slice.
- Do not skip smoke tests when the task defines them.
- Do not revert unrelated user changes or unrelated generated files.
- You are not alone in the codebase; accommodate existing changes instead of overwriting them.
- If a requirement is ambiguous, make the smallest conservative implementation and record the assumption in your final message.

## Workspace

- Spec repository root: `{pack.repo_root}`
- Agent spec directory: `{pack.agent_dir}`
- Implementation workspace: `{config.workspace.resolve()}`
- Target implementation repo: `{target_repo}`

## Required Context Files

Read these files before editing code:

{path_lines}

{embedded_context}

## Task Card

Source: `{_display_path(task.path, pack.repo_root)}`

```markdown
{task_text}
```

## Required Final Response

End with:

- Files changed.
- Tests added or updated.
- Commands run and results.
- Any blocker or assumption.
"""


def render_repair_prompt(
    original_prompt_path: Path,
    failed_results: list[CommandResult],
    attempt_number: int,
) -> str:
    failure_text = "\n\n".join(_format_command_result(result) for result in failed_results)
    return f"""# Spec Builder Repair Prompt

The previous task attempt did not pass its required command gate.

Original prompt file:
`{original_prompt_path}`

Repair attempt: {attempt_number}

## Instructions

- Read the original prompt file and keep the same task scope.
- Inspect the failure output below.
- Fix the smallest code slice needed to make the failing command pass.
- Do not rewrite unrelated files.
- Re-run the failing command after the fix.

## Failure Output

{failure_text}

## Required Final Response

End with:

- Files changed.
- Commands re-run and results.
- Remaining blocker, if any.
"""


def _render_embedded_context(paths: list[Path], repo_root: Path, enabled: bool) -> str:
    if not enabled:
        return ""
    blocks: list[str] = ["## Embedded Context"]
    for path in paths:
        blocks.append(f"\n### `{_display_path(path, repo_root)}`\n")
        blocks.append("```markdown")
        blocks.append(read_text(path))
        blocks.append("```")
    return "\n".join(blocks)


def _format_command_result(result: CommandResult) -> str:
    stdout = _tail(result.stdout)
    stderr = _tail(result.stderr)
    return f"""### Command

```bash
{result.command}
```

Exit code: `{result.returncode}`

Stdout:

```text
{stdout}
```

Stderr:

```text
{stderr}
```"""


def _tail(text: str, max_chars: int = 12000) -> str:
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


def _display_path(path: Path, repo_root: Path) -> str:
    try:
        return str(path.relative_to(repo_root))
    except ValueError:
        return str(path)

