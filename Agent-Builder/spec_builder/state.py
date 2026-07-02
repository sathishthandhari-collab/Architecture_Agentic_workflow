from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import TaskRunResult


SCHEMA = """
CREATE TABLE IF NOT EXISTS task_runs (
    run_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    task_title TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    prompt_path TEXT NOT NULL,
    run_dir TEXT NOT NULL,
    changed_files_json TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_runs_task_id_started
ON task_runs(task_id, started_at);
"""


class StateStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def start_run(self, result: TaskRunResult) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO task_runs (
                    run_id,
                    task_id,
                    task_title,
                    status,
                    started_at,
                    completed_at,
                    prompt_path,
                    run_dir,
                    changed_files_json,
                    message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.run_id,
                    result.task.task_id,
                    result.task.title,
                    result.status,
                    _now(),
                    None,
                    str(result.prompt_path),
                    str(result.run_dir),
                    json.dumps(result.changed_files),
                    result.message,
                ),
            )

    def finish_run(self, result: TaskRunResult) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE task_runs
                SET status = ?,
                    completed_at = ?,
                    changed_files_json = ?,
                    message = ?
                WHERE run_id = ?
                """,
                (
                    result.status,
                    _now(),
                    json.dumps(result.changed_files),
                    result.message,
                    result.run_id,
                ),
            )

    def latest_runs(self, limit: int = 20) -> list[dict[str, str]]:
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT run_id, task_id, task_title, status, started_at, completed_at,
                       prompt_path, run_dir, changed_files_json, message
                FROM task_runs
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_status_by_task(self) -> dict[str, str]:
        rows = self.latest_runs(limit=500)
        status_by_task: dict[str, str] = {}
        for row in rows:
            task_id = row["task_id"]
            if task_id not in status_by_task:
                status_by_task[task_id] = row["status"]
        return status_by_task

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

