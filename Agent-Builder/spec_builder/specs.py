from __future__ import annotations

import re
from pathlib import Path

from .models import ExecutionPack, TaskSpec


PHASE_MAP: dict[str, tuple[str, ...]] = {
    "01": ("01",),
    "02": ("02",),
    "03": ("03",),
    "04": ("04", "05"),
    "05": ("06", "07"),
    "06": ("08",),
}


def find_repo_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / "Master_Architecture_spec.md").exists():
            return candidate
    raise FileNotFoundError(
        f"Could not find Master_Architecture_spec.md from {start}"
    )


def resolve_agent_dir(path: Path, repo_root: Path | None = None) -> Path:
    candidate = path.expanduser()
    if not candidate.is_absolute():
        candidate = (repo_root or Path.cwd()) / candidate
    candidate = candidate.resolve()
    if not candidate.exists():
        raise FileNotFoundError(f"Agent directory does not exist: {candidate}")
    if not candidate.is_dir():
        raise NotADirectoryError(f"Agent path is not a directory: {candidate}")
    return candidate


def load_execution_pack(agent_dir: Path) -> ExecutionPack:
    repo_root = find_repo_root(agent_dir)
    agent_dir = resolve_agent_dir(agent_dir, repo_root)
    execution_dir = agent_dir / "execution"
    tasks_dir = execution_dir / "tasks"

    if not execution_dir.exists():
        raise FileNotFoundError(f"Missing execution directory: {execution_dir}")
    if not tasks_dir.exists():
        raise FileNotFoundError(f"Missing task directory: {tasks_dir}")

    product_specs = tuple(sorted(agent_dir.glob("*product-spec*.md")))
    agent_guidelines = _first_existing(
        agent_dir / "Agent.md",
        agent_dir / "agent.md",
        agent_dir / "GEMINI.md",
    )
    decisions_file = _first_existing(execution_dir / "00-decisions-to-lock.md")

    return ExecutionPack(
        repo_root=repo_root,
        agent_dir=agent_dir,
        execution_dir=execution_dir,
        tasks_dir=tasks_dir,
        master_spec=repo_root / "Master_Architecture_spec.md",
        planning_guidelines=repo_root / "PLANNING_AGENT_GUIDELINES.md",
        product_specs=product_specs,
        agent_guidelines=agent_guidelines,
        decisions_file=decisions_file,
    )


def discover_tasks(pack: ExecutionPack) -> list[TaskSpec]:
    task_files = sorted(
        path
        for path in pack.tasks_dir.glob("*.md")
        if path.name.lower() != "readme.md"
    )
    return [_task_from_path(path, pack.execution_dir) for path in task_files]


def select_task(tasks: list[TaskSpec], task_id: str | None) -> TaskSpec:
    if not tasks:
        raise ValueError("No task cards found")
    if task_id is None:
        return tasks[0]

    normalized = task_id.removesuffix(".md")
    for task in tasks:
        if task.task_id == normalized or task.path.stem == normalized:
            return task
    valid = ", ".join(task.task_id for task in tasks)
    raise ValueError(f"Unknown task '{task_id}'. Valid tasks: {valid}")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def build_context_paths(pack: ExecutionPack, task: TaskSpec) -> list[Path]:
    paths: list[Path] = [
        pack.master_spec,
        pack.planning_guidelines,
        *pack.product_specs,
    ]
    if pack.agent_guidelines is not None:
        paths.append(pack.agent_guidelines)
    if pack.decisions_file is not None:
        paths.append(pack.decisions_file)
    paths.extend(task.phase_paths)
    paths.append(pack.execution_dir / "README.md")
    paths.append(task.path)

    seen: set[Path] = set()
    unique_paths: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        if resolved.exists() and resolved not in seen:
            unique_paths.append(resolved)
            seen.add(resolved)
    return unique_paths


def extract_smoke_commands(paths: list[Path]) -> list[str]:
    commands: list[str] = []
    for path in paths:
        text = read_text(path)
        commands.extend(_extract_smoke_commands_from_text(text))
    return _dedupe(commands)


def _task_from_path(path: Path, execution_dir: Path) -> TaskSpec:
    stem = path.stem
    prefix_match = re.match(r"^(\d+)", stem)
    task_prefix = prefix_match.group(1) if prefix_match else stem
    title = _read_title(path) or stem.replace("-", " ").title()
    phase_paths = tuple(
        phase_path
        for phase_path in _phase_paths_for_task(task_prefix, execution_dir)
        if phase_path.exists()
    )
    return TaskSpec(
        task_id=stem,
        title=title,
        path=path.resolve(),
        phase_paths=phase_paths,
    )


def _phase_paths_for_task(task_prefix: str, execution_dir: Path) -> list[Path]:
    phase_prefixes = PHASE_MAP.get(task_prefix[:2], (task_prefix[:2],))
    phase_paths: list[Path] = []
    for phase_prefix in phase_prefixes:
        matches = sorted(execution_dir.glob(f"{phase_prefix}-*.md"))
        phase_paths.extend(matches)
    return phase_paths


def _read_title(path: Path) -> str | None:
    for line in read_text(path).splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def _first_existing(*paths: Path) -> Path | None:
    for path in paths:
        if path.exists():
            return path.resolve()
    return None


def _extract_smoke_commands_from_text(text: str) -> list[str]:
    commands: list[str] = []
    lines = text.splitlines()
    inside_smoke_section = False
    inside_code_block = False
    code_block: list[str] = []

    for line in lines:
        fence = re.match(r"^```(?:bash|shell|sh)?\s*$", line.strip())
        if fence:
            if inside_code_block:
                if inside_smoke_section:
                    commands.extend(_clean_shell_block(code_block))
                code_block = []
                inside_code_block = False
            else:
                inside_code_block = True
                code_block = []
            continue

        if inside_code_block:
            code_block.append(line)
            continue

        heading = re.match(r"^(#+)\s+(.*)$", line)
        if heading:
            heading_text = heading.group(2).lower()
            inside_smoke_section = "smoke" in heading_text

    return commands


def _clean_shell_block(lines: list[str]) -> list[str]:
    commands: list[str] = []
    skip_next_command = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            lowered_comment = stripped.lower()
            skip_next_command = any(
                marker in lowered_comment
                for marker in ("manual", "optional", "ctrl+c")
            )
            continue
        lowered = stripped.lower()
        if lowered.startswith("ctrl+"):
            continue
        if skip_next_command:
            skip_next_command = False
            continue
        commands.append(stripped)
    return commands


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        if value not in seen:
            deduped.append(value)
            seen.add(value)
    return deduped
