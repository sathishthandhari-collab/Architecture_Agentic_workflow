from __future__ import annotations

import json
import os
import shlex
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .models import BuilderConfig, CommandResult, TaskRunResult
from .prompts import render_initial_prompt, render_repair_prompt
from .specs import (
    build_context_paths,
    discover_tasks,
    extract_smoke_commands,
    load_execution_pack,
    select_task,
)
from .state import StateStore


def render_prompt(config: BuilderConfig) -> Path:
    pack = load_execution_pack(config.agent_dir)
    task = select_task(discover_tasks(pack), config.task_id)
    run_dir = _new_run_dir(config.workspace, task.task_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    prompt = render_initial_prompt(pack, task, config)
    prompt_path = run_dir / "prompt.md"
    prompt_path.write_text(prompt, encoding="utf-8")
    return prompt_path


def run_task(config: BuilderConfig) -> TaskRunResult:
    pack = load_execution_pack(config.agent_dir)
    task = select_task(discover_tasks(pack), config.task_id)
    run_dir = _new_run_dir(config.workspace, task.task_id)
    run_dir.mkdir(parents=True, exist_ok=True)

    prompt = render_initial_prompt(pack, task, config)
    prompt_path = run_dir / "prompt.md"
    prompt_path.write_text(prompt, encoding="utf-8")

    result = TaskRunResult(
        run_id=run_dir.name,
        task=task,
        status="dry_run" if config.dry_run else "running",
        prompt_path=prompt_path,
        run_dir=run_dir,
        message="Prompt rendered" if config.dry_run else "Task started",
    )
    state = StateStore(config.state_db)
    state.start_run(result)

    if config.dry_run:
        _write_result_summary(result)
        state.finish_run(result)
        return result

    if not config.coder_command:
        result.status = "failed"
        result.message = "Missing --coder-command"
        _write_result_summary(result)
        state.finish_run(result)
        return result

    test_commands = _resolve_test_commands(config, pack, task)
    if not test_commands and not config.allow_no_tests:
        result.status = "needs_tests"
        result.message = (
            "No test commands configured. Pass --test-command, use --auto-smoke, "
            "or set --allow-no-tests."
        )
        _write_result_summary(result)
        state.finish_run(result)
        return result

    failed_tests: list[CommandResult] = []
    attempts = config.max_repairs + 1
    for attempt in range(1, attempts + 1):
        active_prompt_path = prompt_path
        if attempt > 1:
            repair_prompt = render_repair_prompt(prompt_path, failed_tests, attempt - 1)
            active_prompt_path = run_dir / f"repair-{attempt - 1}.md"
            active_prompt_path.write_text(repair_prompt, encoding="utf-8")

        coder_result = _run_coder_command(
            config.coder_command,
            active_prompt_path,
            prompt_text=active_prompt_path.read_text(encoding="utf-8"),
            cwd=config.workspace,
            timeout_seconds=config.command_timeout_seconds,
        )
        result.coder_results.append(coder_result)
        _write_command_log(run_dir, f"coder-{attempt}.log", coder_result)
        if not coder_result.ok:
            failed_tests = [coder_result]
            continue

        failed_tests = []
        result.test_results = []
        for index, command in enumerate(test_commands, start=1):
            test_result = _run_shell_command(
                command,
                cwd=_test_cwd(config),
                timeout_seconds=config.command_timeout_seconds,
            )
            result.test_results.append(test_result)
            _write_command_log(run_dir, f"test-{attempt}-{index}.log", test_result)
            if not test_result.ok:
                failed_tests.append(test_result)
                break

        if not failed_tests:
            result.status = "passed"
            result.message = "Coder command and test gates passed"
            break

    if failed_tests and result.status == "running":
        result.status = "failed"
        result.message = "Task failed after repair attempts"

    result.changed_files = _changed_files(config)
    _write_result_summary(result)
    state.finish_run(result)
    return result


def status(config: BuilderConfig, limit: int = 20) -> list[dict[str, str]]:
    state = StateStore(config.state_db)
    return state.latest_runs(limit=limit)


def next_task_id(config: BuilderConfig) -> str | None:
    pack = load_execution_pack(config.agent_dir)
    tasks = discover_tasks(pack)
    state = StateStore(config.state_db)
    statuses = state.latest_status_by_task()
    for task in tasks:
        if statuses.get(task.task_id) != "passed":
            return task.task_id
    return None


def _resolve_test_commands(
    config: BuilderConfig,
    pack,
    task,
) -> tuple[str, ...]:
    commands = list(config.test_commands)
    if config.auto_smoke:
        commands.extend(extract_smoke_commands(build_context_paths(pack, task)))
    return tuple(_dedupe(commands))


def _run_coder_command(
    command: str,
    prompt_path: Path,
    prompt_text: str,
    cwd: Path,
    timeout_seconds: int,
) -> CommandResult:
    if "{prompt_file}" in command:
        rendered = command.replace("{prompt_file}", shlex.quote(str(prompt_path)))
        return _run_shell_command(rendered, cwd=cwd, timeout_seconds=timeout_seconds)

    args = shlex.split(command)
    try:
        completed = subprocess.run(
            args,
            input=prompt_text,
            cwd=cwd,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            command=command,
            returncode=124,
            stdout=_timeout_output(exc.stdout),
            stderr=f"Command timed out after {timeout_seconds} seconds.",
        )
    return CommandResult(
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def _run_shell_command(
    command: str,
    cwd: Path,
    timeout_seconds: int = 3600,
) -> CommandResult:
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            shell=True,
            text=True,
            capture_output=True,
            check=False,
            executable="/bin/bash" if os.name != "nt" else None,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            command=command,
            returncode=124,
            stdout=_timeout_output(exc.stdout),
            stderr=f"Command timed out after {timeout_seconds} seconds.",
        )
    return CommandResult(
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def _test_cwd(config: BuilderConfig) -> Path:
    if config.target_repo is not None and config.target_repo.exists():
        return config.target_repo.resolve()
    return config.workspace.resolve()


def _changed_files(config: BuilderConfig) -> list[str]:
    candidates = []
    if config.target_repo is not None:
        candidates.append(config.target_repo.resolve())
    candidates.append(config.workspace.resolve())

    for candidate in candidates:
        if (candidate / ".git").exists():
            result = _run_shell_command(
                "git status --short",
                cwd=candidate,
                timeout_seconds=30,
            )
            if result.ok:
                return [
                    line.strip()
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
    return []


def _new_run_dir(workspace: Path, task_id: str) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = uuid.uuid4().hex[:8]
    return workspace.resolve() / ".spec_builder" / "runs" / f"{timestamp}-{task_id}-{suffix}"


def _write_command_log(run_dir: Path, name: str, result: CommandResult) -> None:
    path = run_dir / name
    path.write_text(
        "\n".join(
            [
                f"$ {result.command}",
                f"exit_code={result.returncode}",
                "",
                "STDOUT",
                result.stdout,
                "",
                "STDERR",
                result.stderr,
            ]
        ),
        encoding="utf-8",
    )


def _write_result_summary(result: TaskRunResult) -> None:
    path = result.run_dir / "result.json"
    payload = {
        "run_id": result.run_id,
        "task_id": result.task.task_id,
        "task_title": result.task.title,
        "status": result.status,
        "prompt_path": str(result.prompt_path),
        "run_dir": str(result.run_dir),
        "message": result.message,
        "changed_files": result.changed_files,
        "coder_results": [
            {
                "command": command.command,
                "returncode": command.returncode,
            }
            for command in result.coder_results
        ],
        "test_results": [
            {
                "command": command.command,
                "returncode": command.returncode,
            }
            for command in result.test_results
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        if value not in seen:
            deduped.append(value)
            seen.add(value)
    return deduped


def _timeout_output(output: str | bytes | None) -> str:
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output
