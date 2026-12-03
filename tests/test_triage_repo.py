#!/usr/bin/env python3
"""Pruebas unitarias y de simulacion de usuario para scripts/triage_repo.py.

Cubre el parseo de `gh issue list` / `gh pr list`, la lectura de `git log`,
la clasificacion (duplicados, referencias ya resueltas, stale, bugs y PRs),
la degradacion segura sin `gh`, la salida Markdown y `--json`, y garantiza
que el script nunca invoca comandos mutantes de GitHub.
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import triage_repo  # noqa: E402

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)
READ_ONLY_PREFIXES = (
    ("gh", "issue", "list"),
    ("gh", "pr", "list"),
    ("git", "rev-parse"),
    ("git", "log"),
)


def author(login: str) -> dict[str, str]:
    """Construye el objeto `author` que devuelve `gh --json author`."""
    return {"login": login}


def issue(
    number: int,
    title: str,
    updated_at: str = "2026-05-20T10:00:00Z",
    labels: list[str] | None = None,
) -> dict:
    """Construye un issue crudo con la forma de `gh issue list --json`."""
    return {
        "number": number,
        "title": title,
        "labels": [{"name": name} for name in labels or []],
        "updatedAt": updated_at,
        "author": author("octocat"),
        "url": f"https://github.com/o/r/issues/{number}",
    }


def pull_request(
    number: int,
    title: str,
    updated_at: str = "2026-05-20T10:00:00Z",
    is_draft: bool = False,
) -> dict:
    """Construye un PR crudo con la forma de `gh pr list --json`."""
    return {
        "number": number,
        "title": title,
        "headRefName": f"feature-{number}",
        "baseRefName": "main",
        "updatedAt": updated_at,
        "author": author("hubot"),
        "isDraft": is_draft,
        "url": f"https://github.com/o/r/pull/{number}",
    }


def git_log(commits: list[tuple[str, str, str]]) -> str:
    """Serializa commits al formato %H%x1f%ad%x1f%s%x1f%b%x1e que consume el script."""
    records = []
    for sha, date, subject in commits:
        records.append(f"{sha}\x1f{date}\x1f{subject}\x1f\x1e")
    return "".join(records)


class FakeRunner:
    """Ejecutor de comandos falso que devuelve salidas prefabricadas y registra llamadas."""

    def __init__(
        self,
        issues: list[dict] | None = None,
        prs: list[dict] | None = None,
        commits: list[tuple[str, str, str]] | None = None,
        gh_exit: int = 0,
    ) -> None:
        self.issues = issues or []
        self.prs = prs or []
        self.commits = commits or []
        self.gh_exit = gh_exit
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str, str]:
        self.calls.append(tuple(args))
        if args[:3] == ["gh", "issue", "list"]:
            if self.gh_exit != 0:
                return self.gh_exit, "", "gh: not authenticated"
            return 0, json.dumps(self.issues), ""
        if args[:3] == ["gh", "pr", "list"]:
            if self.gh_exit != 0:
                return self.gh_exit, "", "gh: not authenticated"
            return 0, json.dumps(self.prs), ""
        if args[:2] == ["git", "rev-parse"]:
            return 0, "abc123\n", ""
        if args[:2] == ["git", "log"]:
            return 0, git_log(self.commits), ""
        return 1, "", f"unexpected command: {args}"


def report_for(runner: FakeRunner) -> dict:
    """Ejecuta collect_report con el runner falso y un reloj fijo."""
    return triage_repo.collect_report(
        Path("."), base_branch="main", now=NOW, command_runner=runner
    )


class TestTriageClassification(unittest.TestCase):
    """Pruebas de clasificacion de issues, PRs y commits."""

    def test_similar_titles_are_possible_duplicates(self) -> None:
        """Dos issues con el mismo titulo normalizado se marcan como posibles duplicados."""
        runner = FakeRunner(
            issues=[
                issue(1, "Add triage command to suite cli"),
                issue(2, "Add triage command to suite cli"),
            ]
        )
        report = report_for(runner)
        classifications = [item["classification"] for item in report["items"]]
        self.assertEqual(classifications, ["posible_duplicado", "posible_duplicado"])
        self.assertIn("#2", report["items"][0]["reason"])

    def test_commit_reference_marks_item_resolved(self) -> None:
        """Un commit de la rama base que referencia #NN marca el issue como resuelto."""
        runner = FakeRunner(
            issues=[issue(7, "Crash when config is empty")],
            commits=[("deadbeef1234567", "2026-05-10", "fix: guard empty config (#7)")],
        )
        report = report_for(runner)
        item = report["items"][0]
        self.assertEqual(item["classification"], "posiblemente_resuelto")
        self.assertIn("#7", item["reason"])

    def test_similar_commit_subject_marks_item_resolved(self) -> None:
        """Un commit con titulo casi identico (sin referencia) cuenta como posible resolucion."""
        runner = FakeRunner(
            issues=[issue(9, "Support windows paths in scaffold")],
            commits=[("cafe1234", "2026-05-11", "feat: support windows paths in scaffold")],
        )
        report = report_for(runner)
        self.assertEqual(report["items"][0]["classification"], "posiblemente_resuelto")

    def test_old_item_is_stale(self) -> None:
        """Un item sin actividad mas alla de --stale-days se clasifica stale."""
        runner = FakeRunner(
            issues=[issue(3, "Document legacy importer", updated_at="2020-01-01T00:00:00Z")]
        )
        report = report_for(runner)
        self.assertEqual(report["items"][0]["classification"], "stale")
        self.assertIn("dias", report["items"][0]["reason"])

    def test_bug_label_requires_reproduction(self) -> None:
        """Un issue con label bug requiere reproduccion antes de tocar codigo."""
        runner = FakeRunner(issues=[issue(4, "Import fails", labels=["bug"])])
        report = report_for(runner)
        self.assertEqual(report["items"][0]["classification"], "requiere_reproduccion")

    def test_pr_ready_and_draft_classification(self) -> None:
        """Un PR no borrador esta listo para revisar; un borrador requiere trabajo previo."""
        runner = FakeRunner(
            prs=[
                pull_request(20, "Refactor triage pipeline"),
                pull_request(21, "Draft triage pipeline", is_draft=True),
            ]
        )
        report = report_for(runner)
        by_number = {item["number"]: item for item in report["items"]}
        self.assertEqual(by_number[20]["classification"], "listo_para_revisar")
        self.assertEqual(by_number[21]["classification"], "requiere_reproduccion")
        self.assertIn("borrador", by_number[21]["reason"])

    def test_no_gh_degrades_safely(self) -> None:
        """Sin `gh` disponible el plan se genera igual, con advertencias y cero items."""
        runner = FakeRunner(gh_exit=127)
        report = report_for(runner)
        self.assertEqual(report["items"], [])
        self.assertTrue(any("gh issue list" in warning for warning in report["warnings"]))
        markdown = triage_repo.render_markdown(report)
        self.assertIn("## Advertencias", markdown)
        self.assertIn("| `stale` | 0 |", markdown)

    def test_only_read_only_commands_are_invoked(self) -> None:
        """El script jamas invoca comandos mutantes de gh ni escribe en GitHub."""
        runner = FakeRunner(
            issues=[issue(5, "Pending docs")],
            prs=[pull_request(6, "Pending docs pr")],
            commits=[("abc", "2026-05-01", "docs: pending docs")],
        )
        report_for(runner)
        self.assertTrue(runner.calls)
        for call in runner.calls:
            self.assertTrue(
                any(call[: len(prefix)] == prefix for prefix in READ_ONLY_PREFIXES),
                f"comando no permitido (mutante): {call}",
            )


class TestTriageRenderingAndCli(unittest.TestCase):
    """Pruebas de la salida Markdown, `--json` y el flujo CLI completo."""

    def test_markdown_plan_has_summary_groups_and_safety_note(self) -> None:
        """El plan Markdown incluye resumen, secciones por clasificacion y aviso de solo lectura."""
        runner = FakeRunner(
            issues=[
                issue(1, "Add triage command to suite cli"),
                issue(2, "Add triage command to suite cli"),
                issue(4, "Import fails", labels=["bug"]),
            ]
        )
        markdown = triage_repo.render_markdown(report_for(runner))
        self.assertIn("# Plan de triage de issues y PRs", markdown)
        self.assertIn("| `posible_duplicado` | 2 |", markdown)
        self.assertIn("## Posibles duplicados (2)", markdown)
        self.assertIn("## Requieren reproduccion o trabajo previo (1)", markdown)
        self.assertIn("solo lectura", markdown)
        self.assertIn("confirmacion explicita", markdown)

    def test_cli_json_emits_parseable_report(self) -> None:
        """`--json` imprime un informe JSON con counts, items y warnings."""
        runner = FakeRunner(issues=[issue(8, "Update readme wording")])
        buffer = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(triage_repo, "run_command", runner):
                with contextlib.redirect_stdout(buffer):
                    exit_code = triage_repo.main(
                        ["--root", tmp_dir, "--json", "--stale-days", "10000"]
                    )
        self.assertEqual(exit_code, 0)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data["base_branch"], "main")
        self.assertEqual(data["counts"]["listo_para_revisar"], 1)
        self.assertEqual(data["items"][0]["number"], 8)
        self.assertIn("warnings", data)

    def test_cli_markdown_is_default_output(self) -> None:
        """Sin `--json` la salida por defecto es el plan Markdown."""
        runner = FakeRunner(issues=[issue(10, "Fix typo in help output")])
        buffer = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(triage_repo, "run_command", runner):
                with contextlib.redirect_stdout(buffer):
                    exit_code = triage_repo.main(["--root", tmp_dir])
        self.assertEqual(exit_code, 0)
        self.assertIn("# Plan de triage", buffer.getvalue())

    def test_tokenize_and_similarity_ignore_accents_and_stopwords(self) -> None:
        """La tokenizacion ignora acentos, stopwords y tokens de menos de tres letras."""
        left = triage_repo.tokenize("Corrige configuración de rutas")
        right = triage_repo.tokenize("corrige configuracion de rutas")
        self.assertEqual(left, right)
        self.assertNotIn("de", left)
        self.assertEqual(triage_repo.similarity(left, right), 1.0)
        self.assertEqual(triage_repo.similarity(set(), right), 0.0)


if __name__ == "__main__":
    unittest.main()
