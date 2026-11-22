#!/usr/bin/env python3
"""Pruebas unitarias y E2E para locks.py, mutar.py y proteccion concurrente en tablero.py.

Evalua:
- Adquisicion y liberacion atomica de FileLock en `.project-suite/locks/<name>.lock`.
- Limpieza automatica de locks huerfanos cuando el PID dueno esta muerto (`is_pid_alive`).
- Modo `--no-wait` (`timeout_s=0`) lanzando LockBusyError / exit code 2 si hay PID vivo.
- Espera en cola (`timeout_s > 0`) cuando un proceso hijo libera el lock a tiempo.
- `atomic_write_text` incluyendo deteccion de modificacion concurrente (`ConcurrentModificationError`).
- Proteccion de `tablero.py` (`escribir_indice`, `actualizar_rollup`, `agregar_nota_tarea`, `sincronizar`).
- `mutar.py` con 0, 1 y 2 ocurrencias, mutante muerto (0), mutante sobreviviente (1) y restauracion garantizada en `finally`.
"""

from __future__ import annotations

import hashlib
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

import locks  # noqa: E402
import mutar  # noqa: E402
import tablero  # noqa: E402


class TestFileLockAndAtomicWrite(unittest.TestCase):
    """Pruebas unitarias y de concurrencia real para scripts/locks.py."""

    def test_is_pid_alive_current_and_dead_process(self) -> None:
        """Verifica is_pid_alive con el proceso actual y con un subproceso ya terminado."""
        import os

        self.assertTrue(locks.is_pid_alive(os.getpid()))
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = proc.pid
        proc.wait()
        self.assertFalse(locks.is_pid_alive(dead_pid))
        self.assertFalse(locks.is_pid_alive(-1))

    def test_orphan_lock_from_dead_pid_is_cleaned_automatically(self) -> None:
        """Un lock cuyo PID dueno ya murio se limpia y adquiere sin bloquear."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = subprocess.Popen([sys.executable, "-c", "pass"])
            dead_pid = proc.pid
            proc.wait()

            lock_dir = root / ".project-suite" / "locks"
            lock_dir.mkdir(parents=True)
            orphan_path = lock_dir / "board.lock"
            orphan_path.write_text(
                json.dumps({"pid": dead_pid, "owner": "muerto", "acquired_at": "2026-01-01", "cmd": "x"}),
                encoding="utf-8",
            )

            with locks.FileLock(root, "board", timeout_s=0.0, owner="nuevo", cmd="test"):
                self.assertTrue(orphan_path.is_file())
                data = json.loads(orphan_path.read_text(encoding="utf-8"))
                self.assertEqual(data["owner"], "nuevo")
            self.assertFalse(orphan_path.exists())

    def test_no_wait_fails_with_code_2_when_held_by_live_pid(self) -> None:
        """Mientras un subproceso vivo mantiene el lock, --no-wait falla con exit code 2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(3.0)"],
            )
            try:
                lock_dir = root / ".project-suite" / "locks"
                lock_dir.mkdir(parents=True)
                (lock_dir / "test-runner.lock").write_text(
                    json.dumps({"pid": holder.pid, "owner": "holder", "acquired_at": "2026-01-01", "cmd": "sleep"}),
                    encoding="utf-8",
                )

                with self.assertRaises(locks.LockBusyError):
                    with locks.FileLock(root, "test-runner", timeout_s=0.0):
                        pass

                cli_res = subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPTS_DIR / "locks.py"),
                        "--root", str(root),
                        "--name", "test-runner",
                        "--no-wait",
                        "--run", f'"{sys.executable}" -c "print(1)"',
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(cli_res.returncode, 2)
                self.assertIn("LOCK OCUPADO", cli_res.stderr)
            finally:
                holder.terminate()
                holder.wait()

    def test_queue_waits_and_acquires_when_lock_released(self) -> None:
        """Un segundo proceso esperando con --timeout adquiere el lock cuando el primero termina."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_file = root / "order.txt"
            p1 = subprocess.Popen(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "locks.py"),
                    "--root", str(root),
                    "--name", "queue-test",
                    "--timeout", "5",
                    "--run", f'"{sys.executable}" -c "import time; time.sleep(0.3); open(r\'{out_file}\', \'a\').write(\'1\\n\')"',
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Breve pausa para que p1 adquiera primero
            import time
            time.sleep(0.1)
            p2 = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "locks.py"),
                    "--root", str(root),
                    "--name", "queue-test",
                    "--timeout", "5",
                    "--run", f'"{sys.executable}" -c "open(r\'{out_file}\', \'a\').write(\'2\\n\')"',
                ],
                capture_output=True,
                text=True,
            )
            rc1 = p1.wait(timeout=10)
            self.assertEqual(rc1, 0)
            self.assertEqual(p2.returncode, 0)
            self.assertEqual(out_file.read_text(encoding="utf-8").splitlines(), ["1", "2"])

    def test_atomic_write_and_tablero_lock_integration(self) -> None:
        """Verifica atomic_write_text con expected_sha256 y escritura protegida en tablero.py."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "sample.txt"
            target.write_text("hola", encoding="utf-8")
            bad_hash = hashlib.sha256(b"otro").hexdigest()
            with self.assertRaises(locks.ConcurrentModificationError):
                locks.atomic_write_text(target, "nuevo", expected_sha256=bad_hash)
            self.assertEqual(target.read_text(encoding="utf-8"), "hola")

            # Tablero protegido: escribir_indice + agregar_nota_tarea dejan lock limpio
            (root / ".git").mkdir()
            (root / "docs" / "plan").mkdir(parents=True)
            (root / "docs" / "plan" / "plan_maestro.md").write_text("# Plan\n", encoding="utf-8")
            (root / "docs" / "task" / "fases").mkdir(parents=True)
            (root / "docs" / "task" / "tareas.md").write_text(
                "# Tareas\n\n<!-- indice-tareas:inicio -->\n<!-- indice-tareas:fin -->\n",
                encoding="utf-8",
            )
            (root / "docs" / "task" / "fases" / "F01-test.md").write_text(
                "## [ ] Fase 1 — Test\n\n### [ ] SF1.1 — Sub\n\n#### [ ] T1.1.1 — Tarea\n  - [X] A1.1.1.1 — Paso\n",
                encoding="utf-8",
            )
            r = tablero.rutas(root, None)
            self.assertTrue(tablero.escribir_indice(r))
            self.assertIsNotNone(tablero.agregar_nota_tarea(r, "T1.1.1", "Nota segura"))
            self.assertFalse((root / ".project-suite" / "locks" / "board.lock").exists())
            self.assertTrue(tablero.verificar_indice(r))


class TestMutarScript(unittest.TestCase):
    """Pruebas unitarias y E2E para scripts/mutar.py."""

    def test_zero_and_multiple_occurrences_exit_2_without_modifying(self) -> None:
        """Si --target aparece 0 o >1 veces, retorna 2 y no toca el archivo."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "calc.py"
            original = "def add(a, b):\n    return a + b\n\ndef add2(x, y):\n    return a + b\n"
            src.write_text(original, encoding="utf-8")

            rc0, res0 = mutar.run_mutation_check(
                root=root,
                file_path=src,
                target="return a - b",
                replacement="return a * b",
                test_cmd=f'"{sys.executable}" -c "pass"',
            )
            self.assertEqual(rc0, 2)
            self.assertEqual(res0["occurrences"], 0)
            self.assertEqual(src.read_text(encoding="utf-8"), original)

            rc2, res2 = mutar.run_mutation_check(
                root=root,
                file_path=src,
                target="return a + b",
                replacement="return a - b",
                test_cmd=f'"{sys.executable}" -c "pass"',
            )
            self.assertEqual(rc2, 2)
            self.assertEqual(res2["occurrences"], 2)
            self.assertEqual(res2["lines"], [2, 5])
            self.assertEqual(src.read_text(encoding="utf-8"), original)

    def test_mutant_killed_and_mutant_survived_always_restore_file(self) -> None:
        """Mutante muerto retorna 0, mutante sobreviviente retorna 1, y siempre restaura el archivo."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "calc.py"
            original_crlf = "def suma(a, b):\r\n    return a + b\r\n"
            src.write_bytes(original_crlf.encode("utf-8"))

            test_file = root / "test_calc.py"
            test_file.write_text(
                "import unittest\nfrom calc import suma\n\n"
                "class T(unittest.TestCase):\n"
                "    def test_suma(self):\n"
                "        self.assertEqual(suma(2, 3), 5)\n",
                encoding="utf-8",
            )

            # Mutante muerto (tests detectan a - b != 5) -> exit 0
            killed_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "mutar.py"),
                    "--root", str(root),
                    "--file", "calc.py",
                    "--target", "return a + b",
                    "--replacement", "return a - b",
                    "--test-cmd", f'"{sys.executable}" -m unittest test_calc.py',
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(killed_proc.returncode, 0, killed_proc.stdout + killed_proc.stderr)
            self.assertTrue(json.loads(killed_proc.stdout)["killed"])
            self.assertEqual(src.read_bytes(), original_crlf.encode("utf-8"))

            # Mutante sobreviviente (test trivial no detecta mutacion) -> exit 1
            survived_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "mutar.py"),
                    "--root", str(root),
                    "--file", "calc.py",
                    "--target", "return a + b",
                    "--replacement", "return a - b",
                    "--test-cmd", f'"{sys.executable}" -c "assert True"',
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(survived_proc.returncode, 1)
            self.assertFalse(json.loads(survived_proc.stdout)["killed"])
            self.assertEqual(src.read_bytes(), original_crlf.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
