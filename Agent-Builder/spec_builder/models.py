from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class TaskSpec:
    """A single markdown task card discovered from an execution pack."""

    task_id: str
    title: str
    path: Path
    phase_paths: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ExecutionPack:
    """Resolved paths for an agent execution pack."""

    repo_root: Path
    agent_dir: Path
    execution_dir: Path
    tasks_dir: Path
    master_spec: Path
    planning_guidelines: Path
    product_specs: tuple[Path, ...]
    agent_guidelines: Path | None
    decisions_file: Path | None


@dataclass(frozen=True)
class BuilderConfig:
    """Runtime options for one builder invocation."""

    agent_dir: Path
    workspace: Path
    target_repo: Path | None
    state_db: Path
    coder_command: str | None = None
    task_id: str | None = None
    context_mode: str = "paths"
    test_commands: tuple[str, ...] = ()
    auto_smoke: bool = False
    allow_no_tests: bool = False
    dry_run: bool = False
    max_repairs: int = 1
    command_timeout_seconds: int = 3600


@dataclass
class CommandResult:
    command: str
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


@dataclass
class TaskRunResult:
    run_id: str
    task: TaskSpec
    status: str
    prompt_path: Path
    run_dir: Path
    coder_results: list[CommandResult] = field(default_factory=list)
    test_results: list[CommandResult] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    message: str = ""
