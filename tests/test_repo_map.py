#!/usr/bin/env python3
"""Pruebas unitarias y de simulación de usuario para scripts/repo_map.py."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import repo_map  # noqa: E402
import suite  # noqa: E402


def _write(path: Path, content: str) -> None:
    """Crea un archivo de prueba creando sus directorios padre."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class TestPythonExtraction(unittest.TestCase):
    """Valida la extracción con `ast` de imports, clases, métodos y funciones."""

    def test_ast_symbols_and_imports(self) -> None:
        """Extrae imports y simbolos de un modulo Python en un mapa sintetico."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "pkg" / "mod.py",
                "import os\n"
                "from pathlib import Path\n\n"
                "class Service(Base):\n"
                "    def run(self, value):\n"
                "        return value\n\n"
                "def helper(a, b=1):\n"
                "    return a\n",
            )

            data = repo_map.build_repo_map(repo, extensions={".py"})
            self.assertEqual(data["files_total"], 1)
            entry = data["files"][0]
            self.assertEqual(entry["path"], "pkg/mod.py")
            self.assertEqual(entry["lang"], "py")
            self.assertEqual(entry["imports"], ["os", "pathlib"])

            kinds = {(s["kind"], s["name"]) for s in entry["symbols"]}
            self.assertIn(("class", "Service"), kinds)
            self.assertIn(("method", "run"), kinds)
            self.assertIn(("function", "helper"), kinds)

            signature = next(s["signature"] for s in entry["symbols"] if s["name"] == "run")
            self.assertEqual(signature, "(self, value)")

    def test_unparseable_python_reports_error_without_crash(self) -> None:
        """Un archivo Python con sintaxis invalida se marca como error y no aborta el mapa."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "broken.py", "def oops(:\n")

            data = repo_map.build_repo_map(repo, extensions={".py"})
            self.assertEqual(data["files_shown"], 1)
            self.assertEqual(data["files"][0]["error"], "parse_error")
            self.assertEqual(data["files"][0]["symbols"], [])


class TestRegexExtraction(unittest.TestCase):
    """Valida los extractores regex de JS/TS y SQL."""

    def test_typescript_symbols_and_imports(self) -> None:
        """Extrae imports, clase, metodo, funcion e interfaz de un archivo TS."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "web" / "app.ts",
                "import { useState } from 'react';\n"
                "import './styles.css';\n"
                "export class Store {\n"
                "  connect(url: string) {\n"
                "  }\n"
                "}\n"
                "export function greet(name: string) {\n"
                "}\n"
                "export interface Props { title: string }\n",
            )

            entry = repo_map.build_repo_map(repo, extensions={".ts"})["files"][0]
            self.assertEqual(entry["lang"], "ts")
            self.assertEqual(entry["imports"], ["react", "./styles.css"])

            kinds = {(s["kind"], s["name"]) for s in entry["symbols"]}
            self.assertIn(("class", "Store"), kinds)
            self.assertIn(("method", "connect"), kinds)
            self.assertIn(("function", "greet"), kinds)
            self.assertIn(("interface", "Props"), kinds)

    def test_sql_objects(self) -> None:
        """Extrae tablas y vistas de un archivo SQL sin imports."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "db" / "schema.sql",
                "CREATE TABLE users (\n  id INTEGER PRIMARY KEY\n);\n"
                "create or replace view active_users as select 1;\n",
            )

            entry = repo_map.build_repo_map(repo, extensions={".sql"})["files"][0]
            self.assertEqual(entry["imports"], [])
            kinds = {(s["kind"], s["name"]) for s in entry["symbols"]}
            self.assertEqual(kinds, {("table", "users"), ("view", "active_users")})


class TestFilters(unittest.TestCase):
    """Valida los filtros --ext, --path, --max-files y la omision de directorios pesados."""

    def test_ignored_directories(self) -> None:
        """node_modules, __pycache__ y .opencode quedan fuera del mapa."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "src" / "main.py", "x = 1\n")
            _write(repo / "node_modules" / "lib" / "dep.js", "export const x = 1;\n")
            _write(repo / "__pycache__" / "main.py", "x = 1\n")
            _write(repo / ".opencode" / "plugin.py", "x = 1\n")

            data = repo_map.build_repo_map(repo)
            self.assertEqual([f["path"] for f in data["files"]], ["src/main.py"])

    def test_extension_filter(self) -> None:
        """--ext limita los sufijos procesados y normaliza mayusculas."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "a.py", "x = 1\n")
            _write(repo / "b.txt", "x = 1\n")
            _write(repo / "c.R", "f <- function(x) x\n")

            self.assertEqual(repo_map.normalize_extensions("py,ts"), {".py", ".ts"})
            data = repo_map.build_repo_map(repo, extensions=repo_map.normalize_extensions("r"))
            self.assertEqual([f["path"] for f in data["files"]], ["c.R"])

    def test_path_and_max_files(self) -> None:
        """--path y --max-files recortan el mapa y marcan truncado."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "src" / "a.py", "x = 1\n")
            _write(repo / "src" / "b.py", "x = 1\n")
            _write(repo / "src" / "c.py", "x = 1\n")
            _write(repo / "other" / "d.py", "x = 1\n")

            data = repo_map.build_repo_map(repo, subdir="src", max_files=1)
            self.assertEqual(data["files_total"], 3)
            self.assertEqual(data["files_shown"], 1)
            self.assertTrue(data["truncated"])
            self.assertEqual(data["files"][0]["path"], "src/a.py")

    def test_path_outside_root_returns_empty(self) -> None:
        """Un --path absoluto fuera de la raiz no expone archivos externos."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir) / "repo"
            outside = Path(tmp_dir) / "outside"
            _write(repo / "a.py", "x = 1\n")
            _write(outside / "secret.py", "x = 1\n")

            data = repo_map.build_repo_map(repo, subdir=str(outside))
            self.assertEqual(data["files_total"], 0)

    def test_gitaware_ignores_and_subdir_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            _write(repo / ".gitignore", "ignored/\n")
            for name in ("src/a.py", "ignored/b.py", ".claude/worktrees/c.py", ".worktrees/d.py", ".project-suite/e.py", ".codex/worktrees/f.py"):
                _write(repo / name, "x = 1\n")
            subprocess.run(["git", "-C", str(repo), "add", ".gitignore", "src/a.py"], check=True)
            self.assertEqual([p.relative_to(repo).as_posix() for p in repo_map.collect_source_files(repo, None, {".py"})], ["src/a.py"])
            self.assertEqual([p.relative_to(repo).as_posix() for p in repo_map.collect_source_files(repo, "src", {".py"})], ["src/a.py"])
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "ok.py", "x = 1\n")
            _write(repo / ".worktrees" / "skip.py", "x = 1\n")
            self.assertEqual([p.relative_to(repo).as_posix() for p in repo_map.collect_source_files(repo, None, {".py"})], ["ok.py"])


class TestCli(unittest.TestCase):
    """Simula la ejecución de scripts/repo_map.py como subproceso."""

    def test_cli_json(self) -> None:
        """--json emite un mapa estructurado con los filtros aplicados."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "app.py", "import json\n")
            _write(repo / "web.ts", "export class App {\n}\n")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "repo_map.py"),
                    "--root",
                    str(repo),
                    "--ext",
                    "py,ts",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["files_shown"], 2)
            self.assertFalse(payload["truncated"])
            paths = {entry["path"] for entry in payload["files"]}
            self.assertEqual(paths, {"app.py", "web.ts"})

    def test_cli_text_output(self) -> None:
        """La salida por defecto es texto compacto con cabecera, imports y simbolos."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "app.py", "import json\n\ndef run():\n    pass\n")

            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "repo_map.py"), "--root", str(repo)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("# repo-map", proc.stdout)
            self.assertIn("app.py [py]", proc.stdout)
            self.assertIn("imports: json", proc.stdout)
            self.assertIn("def run()", proc.stdout)


class TestSuiteRegistration(unittest.TestCase):
    """Verifica el registro de map/triage en el CLI unificado."""

    def test_map_and_triage_registered(self) -> None:
        """suite.py delega map -> repo_map.py y triage -> triage_repo.py."""
        self.assertEqual(suite.SUBCOMMAND_SCRIPTS["map"], "repo_map.py")
        self.assertEqual(suite.SUBCOMMAND_SCRIPTS["triage"], "triage_repo.py")


if __name__ == "__main__":
    unittest.main()
