from __future__ import annotations

import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from spec_builder.cli import main
from spec_builder.models import BuilderConfig
from spec_builder.runner import next_task_id, render_prompt, run_task
from spec_builder.specs import discover_tasks, extract_smoke_commands, load_execution_pack


class SpecBuilderTests(unittest.TestCase):
    def test_discovers_eval_agent_tasks(self) -> None:
        pack = load_execution_pack(Path("eval agent"))

        tasks = discover_tasks(pack)

        self.assertEqual(
            [task.task_id for task in tasks],
            [
                "01-scaffold-repo",
                "02-config-and-models",
                "03-client-and-batch",
                "04-graph-and-scorers",
                "05-persistence-api-cli",
                "06-e2e-docs-final",
            ],
        )
        graph_task = next(
            task for task in tasks if task.task_id == "04-graph-and-scorers"
        )
        self.assertEqual(
            [path.name for path in graph_task.phase_paths],
            [
                "04-langgraph-runtime.md",
                "05-scoring-system.md",
            ],
        )

    def test_render_prompt_references_authority_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=tmp_path / "banking-eval-framework",
                state_db=tmp_path / "state.sqlite",
                task_id="01-scaffold-repo",
            )

            prompt_path = render_prompt(config)
            prompt = prompt_path.read_text(encoding="utf-8")

            self.assertIn("Spec Builder Task Execution Prompt", prompt)
            self.assertIn("Master_Architecture_spec.md", prompt)
            self.assertIn("00-decisions-to-lock.md", prompt)
            self.assertIn("01-scaffold-repo.md", prompt)
            self.assertIn("banking-eval-framework", prompt)

    def test_dry_run_records_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_db = tmp_path / "state.sqlite"
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=tmp_path / "banking-eval-framework",
                state_db=state_db,
                task_id="02-config-and-models",
                dry_run=True,
            )

            result = run_task(config)

            self.assertEqual(result.status, "dry_run")
            self.assertTrue(result.prompt_path.exists())
            with sqlite3.connect(state_db) as conn:
                rows = conn.execute("SELECT task_id, status FROM task_runs").fetchall()
            self.assertEqual(rows, [("02-config-and-models", "dry_run")])

    def test_run_requires_test_gate_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=tmp_path / "banking-eval-framework",
                state_db=tmp_path / "state.sqlite",
                task_id="03-client-and-batch",
                coder_command=_python_success_command(),
            )

            result = run_task(config)

            self.assertEqual(result.status, "needs_tests")
            self.assertIn("No test commands configured", result.message)

    def test_run_invokes_coder_and_test_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            marker = tmp_path / "marker.txt"
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=None,
                state_db=tmp_path / "state.sqlite",
                task_id="03-client-and-batch",
                coder_command=(
                    f"{sys.executable} -c "
                    f"\"from pathlib import Path; Path('{marker}').write_text(input())\""
                ),
                test_commands=(f"test -s {marker}",),
                max_repairs=0,
            )

            result = run_task(config)

            self.assertEqual(result.status, "passed")
            self.assertTrue(marker.exists())
            self.assertTrue(result.coder_results[0].ok)
            self.assertTrue(result.test_results[0].ok)

    def test_repair_loop_uses_failed_test_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            marker = tmp_path / "repair-marker.txt"
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=None,
                state_db=tmp_path / "state.sqlite",
                task_id="03-client-and-batch",
                coder_command=(
                    f"{sys.executable} -c "
                    "\"import sys; from pathlib import Path; "
                    f"p=Path('{marker}'); "
                    "prompt=sys.stdin.read(); "
                    "p.write_text('ok') if 'Repair Prompt' in prompt else None\""
                ),
                test_commands=(f"test -s {marker}",),
                max_repairs=1,
            )

            result = run_task(config)

            self.assertEqual(result.status, "passed")
            self.assertEqual(len(result.coder_results), 2)
            self.assertTrue((result.run_dir / "repair-1.md").exists())

    def test_next_task_uses_passing_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = BuilderConfig(
                agent_dir=Path("eval agent"),
                workspace=tmp_path,
                target_repo=None,
                state_db=tmp_path / "state.sqlite",
                task_id="01-scaffold-repo",
                coder_command=_python_success_command(),
                test_commands=(f"{sys.executable} -c \"print('ok')\"",),
                max_repairs=0,
            )

            result = run_task(config)

            self.assertEqual(result.status, "passed")
            self.assertEqual(next_task_id(config), "02-config-and-models")

    def test_extract_smoke_commands_from_phase_docs(self) -> None:
        pack = load_execution_pack(Path("eval agent"))
        task = next(
            task for task in discover_tasks(pack) if task.task_id == "01-scaffold-repo"
        )

        commands = extract_smoke_commands([*task.phase_paths])

        self.assertIn("pip install -r requirements.txt", commands)
        self.assertIn("pytest tests/test_config.py::test_src_package_imports -v", commands)
        self.assertIn("pytest tests/test_api.py::test_health_endpoint -v", commands)
        self.assertNotIn("uvicorn src.api.main:app --host 0.0.0.0 --port 8007", commands)
        self.assertNotIn("docker compose build", commands)

    def test_cli_list_outputs_tasks(self) -> None:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            exit_code = main(["list", "--agent-dir", "eval agent"])

        self.assertEqual(exit_code, 0)
        self.assertIn("01-scaffold-repo", stdout.getvalue())

    def test_cli_run_next_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(
                    [
                        "run",
                        "--agent-dir",
                        "eval agent",
                        "--workspace",
                        tmp,
                        "--state-db",
                        "state.sqlite",
                        "--next",
                        "--dry-run",
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertIn('"task_id": "01-scaffold-repo"', stdout.getvalue())


def _python_success_command() -> str:
    return f"{sys.executable} -c \"import sys; sys.stdin.read(); print('ok')\""


if __name__ == "__main__":
    unittest.main()
