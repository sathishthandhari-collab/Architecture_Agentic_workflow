from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from . import __version__
from .models import BuilderConfig
from .runner import next_task_id, render_prompt, run_task, status
from .specs import discover_tasks, load_execution_pack


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "list":
        return _list_tasks(args)
    if args.command == "render-prompt":
        return _render_prompt(args)
    if args.command == "run":
        return _run(args)
    if args.command == "status":
        return _status(args)
    if args.command == "next":
        return _next(args)

    parser.print_help()
    return 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spec-builder",
        description="Execute markdown agent specs one task at a time through a coding CLI.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List discovered task cards")
    _add_common_args(list_parser)

    render_parser = subparsers.add_parser(
        "render-prompt",
        help="Render the prompt for a task without running a coding command",
    )
    _add_common_args(render_parser)
    _add_task_args(render_parser)
    render_parser.add_argument(
        "--context-mode",
        choices=("paths", "embed"),
        default="paths",
        help="Use file paths only, or embed context file contents in the prompt.",
    )

    run_parser = subparsers.add_parser(
        "run",
        help="Run one task through the configured coding command and test gates",
    )
    _add_common_args(run_parser)
    _add_task_args(run_parser)
    run_parser.add_argument(
        "--coder-command",
        help=(
            "Command that runs the coding agent. Prompt is sent on stdin unless "
            "the command contains {prompt_file}."
        ),
    )
    run_parser.add_argument(
        "--test-command",
        action="append",
        default=[],
        help="Focused test or smoke command. May be provided multiple times.",
    )
    run_parser.add_argument(
        "--auto-smoke",
        action="store_true",
        help="Extract shell commands from Smoke sections in the task/phase docs.",
    )
    run_parser.add_argument(
        "--allow-no-tests",
        action="store_true",
        help="Allow moving through a task without a test command.",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Render prompt and record state without invoking a coding command.",
    )
    run_parser.add_argument(
        "--next",
        action="store_true",
        help="Run the first discovered task whose latest status is not passed.",
    )
    run_parser.add_argument(
        "--max-repairs",
        type=int,
        default=1,
        help="Number of repair attempts after a failed command gate.",
    )
    run_parser.add_argument(
        "--command-timeout-seconds",
        type=int,
        default=3600,
        help="Timeout for each coding or test command.",
    )
    run_parser.add_argument(
        "--context-mode",
        choices=("paths", "embed"),
        default="paths",
        help="Use file paths only, or embed context file contents in the prompt.",
    )

    status_parser = subparsers.add_parser("status", help="Show recent task runs")
    _add_common_args(status_parser)
    status_parser.add_argument("--limit", type=int, default=20)

    next_parser = subparsers.add_parser(
        "next",
        help="Print the next task that has not passed",
    )
    _add_common_args(next_parser)

    return parser


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--agent-dir",
        required=True,
        help='Agent spec directory, for example "eval agent".',
    )
    parser.add_argument(
        "--workspace",
        default=".",
        help="Directory where builder run logs and coding command execution live.",
    )
    parser.add_argument(
        "--target-repo",
        help="Implementation repository path to include in prompts and use for tests when it exists.",
    )
    parser.add_argument(
        "--state-db",
        default=".spec_builder/state.sqlite",
        help="SQLite state database path.",
    )


def _add_task_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--task",
        dest="task_id",
        help="Task id or filename stem. Defaults to the first discovered task.",
    )


def _config_from_args(args) -> BuilderConfig:
    workspace = Path(args.workspace).expanduser().resolve()
    target_repo = (
        Path(args.target_repo).expanduser().resolve()
        if getattr(args, "target_repo", None)
        else None
    )
    state_db = Path(args.state_db).expanduser()
    if not state_db.is_absolute():
        state_db = workspace / state_db

    return BuilderConfig(
        agent_dir=Path(args.agent_dir),
        workspace=workspace,
        target_repo=target_repo,
        state_db=state_db,
        coder_command=getattr(args, "coder_command", None),
        task_id=getattr(args, "task_id", None),
        context_mode=getattr(args, "context_mode", "paths"),
        test_commands=tuple(getattr(args, "test_command", []) or []),
        auto_smoke=getattr(args, "auto_smoke", False),
        allow_no_tests=getattr(args, "allow_no_tests", False),
        dry_run=getattr(args, "dry_run", False),
        max_repairs=getattr(args, "max_repairs", 1),
        command_timeout_seconds=getattr(args, "command_timeout_seconds", 3600),
    )


def _list_tasks(args) -> int:
    pack = load_execution_pack(Path(args.agent_dir))
    tasks = discover_tasks(pack)
    for task in tasks:
        phases = ", ".join(path.name for path in task.phase_paths) or "none"
        print(f"{task.task_id}\t{task.title}\tphases: {phases}")
    return 0


def _render_prompt(args) -> int:
    config = _config_from_args(args)
    prompt_path = render_prompt(config)
    print(prompt_path)
    return 0


def _run(args) -> int:
    config = _config_from_args(args)
    if getattr(args, "next", False):
        task_id = next_task_id(config)
        if task_id is None:
            print("all tasks passed")
            return 0
        config = replace(config, task_id=task_id)
    result = run_task(config)
    print(json.dumps(_result_payload(result), indent=2))
    return 0 if result.status in {"passed", "dry_run"} else 1


def _status(args) -> int:
    config = _config_from_args(args)
    print(json.dumps(status(config, args.limit), indent=2))
    return 0


def _next(args) -> int:
    config = _config_from_args(args)
    task_id = next_task_id(config)
    if task_id is None:
        print("all tasks passed")
    else:
        print(task_id)
    return 0


def _result_payload(result) -> dict[str, object]:
    return {
        "run_id": result.run_id,
        "task_id": result.task.task_id,
        "status": result.status,
        "prompt_path": str(result.prompt_path),
        "run_dir": str(result.run_dir),
        "message": result.message,
        "changed_files": result.changed_files,
    }
