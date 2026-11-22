#!/usr/bin/env python3
"""Pruebas unitarias y E2E para `--atribuir-rojos` en scripts/verificar_dod.py.

Evalua en un repositorio git temporal con 2 commits:
- Clasificacion en `rojo_nuevo`, `rojo_preexistente`, `verde` y `no_corrio`.
- Inyeccion automatica de `-p no:randomly` cuando el comando usa `pytest`.
- Limpieza garantizada del worktree temporal (`git worktree list` queda limpio).
- Codigos de salida (1 si hay `rojo_nuevo`, 0 si solo hay `rojo_preexistente` y `verde`).
"""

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

import verificar_dod  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


class TestAtribuirRojos(unittest.TestCase):
    """Pruebas unitarias y E2E de atribucion de rojos HEAD vs base_ref."""

    def test_inject_no_randomly_for_pytest(self) -> None:
        """Inyecta `-p no:randomly` solo cuando falta en comandos pytest."""
        self.assertEqual(
            verificar_dod._inject_no_randomly_for_pytest("pytest -v tests/"),
            "pytest -p no:randomly -v tests/",
        )
        self.assertEqual(
            verificar_dod._inject_no_randomly_for_pytest("python -m pytest -p no:randomly -v"),
            "python -m pytest -p no:randomly -v",
        )
        self.assertEqual(
            verificar_dod._inject_no_randomly_for_pytest("python -m unittest discover -s tests -v"),
            "python -m unittest discover -s tests -v",
        )

    def test_parse_test_outcomes_pytest_and_unittest(self) -> None:
        """Verifica el parser para formatos pytest -v y unittest -v (1 y 2 lineas)."""
        pytest_out = (
            "tests/test_a.py::test_ok PASSED [ 33%]\n"
            "tests/test_a.py::test_bad FAILED [ 66%]\n"
            "tests/test_a.py::test_skp SKIPPED (reason) [100%]\n"
        )
        self.assertEqual(
            verificar_dod.parse_test_outcomes(pytest_out),
            {
                "tests/test_a.py::test_ok": "PASS",
                "tests/test_a.py::test_bad": "FAIL",
                "tests/test_a.py::test_skp": "SKIP",
            },
        )

        unittest_out = (
            "test_uno (test_mod.Suite.test_uno) ... ok\n"
            "test_dos (test_mod.Suite.test_dos)\n"
            "Docstring de dos lineas. ... FAIL\n"
            "test_tres (test_mod.Suite.test_tres) ... skipped 'omitido'\n"
        )
        self.assertEqual(
            verificar_dod.parse_test_outcomes(unittest_out),
            {
                "test_uno (test_mod.Suite.test_uno)": "PASS",
                "test_dos (test_mod.Suite.test_dos)": "FAIL",
                "test_tres (test_mod.Suite.test_tres)": "SKIP",
            },
        )

    def test_e2e_git_repo_attribution_and_cleanup(self) -> None:
        """Simula 2 commits git y verifica rojo_nuevo, rojo_preexistente, verde, no_corrio y worktree limpio."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            _git(repo, "config", "user.email", "test@example.com")
            _git(repo, "config", "user.name", "Tester")

            tests_dir = repo / "tests"
            tests_dir.mkdir(parents=True)
            test_file = tests_dir / "test_suite.py"

            # Commit 1 (base): test_preexistente falla, test_verde pasa, test_omitido pasa
            test_file.write_text(
                "import unittest\n\n"
                "class Suite(unittest.TestCase):\n"
                "    def test_preexistente(self):\n"
                "        self.assertEqual(1, 2)\n\n"
                "    def test_verde(self):\n"
                "        self.assertEqual(2, 2)\n\n"
                "    def test_omitido(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base commit")
            base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

            # Commit 2 (HEAD): agrega test_nuevo fallando y marca test_omitido como skip
            test_file.write_text(
                "import unittest\n\n"
                "class Suite(unittest.TestCase):\n"
                "    def test_preexistente(self):\n"
                "        self.assertEqual(1, 2)\n\n"
                "    def test_verde(self):\n"
                "        self.assertEqual(2, 2)\n\n"
                "    @unittest.skip('omitido en HEAD')\n"
                "    def test_omitido(self):\n"
                "        self.assertTrue(True)\n\n"
                "    def test_nuevo(self):\n"
                "        self.assertEqual(3, 4)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "head commit with new red")

            proc_fail = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verificar_dod.py"),
                    "--root", str(repo),
                    "--atribuir-rojos",
                    "--base", base_sha,
                    "--test-cmd", f'"{sys.executable}" -m unittest discover -s tests -v',
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_fail.returncode, 1, proc_fail.stdout + proc_fail.stderr)
            data = json.loads(proc_fail.stdout)
            self.assertEqual(data["status"], "FAIL")
            self.assertTrue(any("test_nuevo" in t for t in data["rojo_nuevo"]))
            self.assertTrue(any("test_preexistente" in t for t in data["rojo_preexistente"]))
            self.assertTrue(any("test_verde" in t for t in data["verde"]))
            self.assertTrue(any("test_omitido" in t for t in data["no_corrio"]))

            # Verificar que no quedaron worktrees residuales
            wt_list = _git(repo, "worktree", "list").stdout.strip().splitlines()
            self.assertEqual(len(wt_list), 1, f"Quedaron worktrees sin limpiar: {wt_list}")

            # Commit 3: arreglar test_nuevo -> solo queda rojo_preexistente -> exit code 0
            test_file.write_text(
                "import unittest\n\n"
                "class Suite(unittest.TestCase):\n"
                "    def test_preexistente(self):\n"
                "        self.assertEqual(1, 2)\n\n"
                "    def test_verde(self):\n"
                "        self.assertEqual(2, 2)\n\n"
                "    def test_omitido(self):\n"
                "        self.assertTrue(True)\n\n"
                "    def test_nuevo(self):\n"
                "        self.assertEqual(4, 4)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "fix new red")

            proc_ok = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verificar_dod.py"),
                    "--root", str(repo),
                    "--atribuir-rojos",
                    "--base", base_sha,
                    "--test-cmd", f'"{sys.executable}" -m unittest discover -s tests -v',
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)
            data_ok = json.loads(proc_ok.stdout)
            self.assertEqual(data_ok["status"], "PASS")
            self.assertEqual(data_ok["rojo_nuevo"], [])
            self.assertTrue(any("test_preexistente" in t for t in data_ok["rojo_preexistente"]))


if __name__ == "__main__":
    unittest.main()
