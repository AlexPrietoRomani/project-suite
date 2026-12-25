#!/usr/bin/env python3
"""Pruebas unitarias y E2E para el gate TDD (--record-red y --tdd) en verificar_dod.py.

Evalua:
- `--record-red --tarea <ID> --test-cmd "<cmd>"` exigiendo fallo (!= 0) y persistencia en
  `.project-suite/tdd-state.json`.
- Rechazo (exit code 1) cuando el test ya pasa en `--record-red`.
- Check `tdd_red_evidence` con `--tdd` (desactivado por defecto) y registro `"tdd"` en el
  recibo JSONL `docs/logs/recibos/dod-receipts.jsonl`.
- Flujo completo RED -> GREEN por CLI en directorio temporal aislado.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
VERIFICAR_DOD_SCRIPT = SCRIPTS_DIR / "verificar_dod.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from verificar_dod import (  # noqa: E402
    check_tdd_red_evidence,
    record_red_evidence,
    run_dod_verification,
)


ROJO = """import unittest


class T(unittest.TestCase):
    def test_rojo(self):
        self.fail("red expected")
"""


def comando_rojo(root: Path) -> str:
    """Deja en `root` un test que falla y devuelve el comando que lo corre."""
    (root / "test_rojo.py").write_text(ROJO, encoding="utf-8")
    return f'"{sys.executable}" -m unittest test_rojo'


class TestRecordRedEvidence(unittest.TestCase):
    """Pruebas unitarias para record_red_evidence y --record-red."""

    def test_record_red_fails_when_test_already_passes(self) -> None:
        """Si el comando de prueba retorna 0, debe fallar y no persistir tdd-state.json."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = record_red_evidence(
                root=root,
                tarea_id="T12.2.1",
                test_cmd=f'"{sys.executable}" -c "assert 1 == 1"',
            )
            self.assertEqual(res["status"], "FAIL")
            self.assertFalse(res["recorded"])
            self.assertFalse((root / ".project-suite" / "tdd-state.json").exists())

    def test_record_red_persists_when_test_fails(self) -> None:
        """Si el comando de prueba falla (!= 0), persiste timestamp, test_cmd, exit_code y summary."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd_fail = comando_rojo(root)
            res = record_red_evidence(root=root, tarea_id="T12.2.1", test_cmd=cmd_fail)
            self.assertEqual(res["status"], "PASS")
            self.assertTrue(res["recorded"])

            state_file = root / ".project-suite" / "tdd-state.json"
            self.assertTrue(state_file.is_file())
            data = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertIn("T12.2.1", data["tasks"])
            entry = data["tasks"]["T12.2.1"]
            self.assertTrue(entry["timestamp"])
            self.assertEqual(entry["test_cmd"], cmd_fail)
            self.assertNotEqual(entry["exit_code"], 0)
            self.assertIn("red expected", entry["summary"])

            # Registrar otra tarea preserva la anterior
            res2 = record_red_evidence(
                root=root,
                tarea_id="T12.2.2",
                test_cmd=cmd_fail,
            )
            self.assertEqual(res2["status"], "PASS")
            data2 = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertIn("T12.2.1", data2["tasks"])
            self.assertEqual(data2["tasks"]["T12.2.2"]["tests"]["fallidos"], 1)


class TestCheckTddRedEvidenceAndDod(unittest.TestCase):
    """Pruebas unitarias para check_tdd_red_evidence y flag --tdd en DoD."""

    def test_tdd_disabled_by_default(self) -> None:
        """Sin --tdd, run_dod_verification pasa aunque no exista tdd-state.json."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = run_dod_verification(root=root, tarea_id="T12.2.1", skip_tests=True, write_receipt=False)
            self.assertEqual(report["overall_status"], "PASS")
            self.assertNotIn("tdd_red_evidence", report["items"])

    def test_tdd_enabled_fails_without_evidence_and_passes_with_evidence(self) -> None:
        """Con tdd=True exige evidencia RED en tdd-state.json y emite 'tdd' en recibo JSONL."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fail_report = run_dod_verification(
                root=root,
                tarea_id="T12.2.1",
                skip_tests=True,
                write_receipt=True,
                tdd=True,
            )
            self.assertEqual(fail_report["overall_status"], "FAIL")
            self.assertEqual(fail_report["items"]["tdd_red_evidence"]["status"], "FAIL")
            self.assertIsNone(fail_report["receipt_path"])

            # Registrar evidencia RED
            record_red_evidence(
                root=root,
                tarea_id="T12.2.1",
                test_cmd=comando_rojo(root),
            )
            check = check_tdd_red_evidence(root, "T12.2.1")
            self.assertEqual(check["status"], "PASS")

            pass_report = run_dod_verification(
                root=root,
                tarea_id="T12.2.1",
                skip_tests=True,
                write_receipt=True,
                tdd=True,
                sin_pruebas="solo se prueba --tdd",
            )
            self.assertEqual(pass_report["overall_status"], "PASS")
            self.assertEqual(pass_report["items"]["tdd_red_evidence"]["status"], "PASS")

            receipt_path = Path(pass_report["receipt_path"])
            receipt = json.loads(receipt_path.read_text(encoding="utf-8").strip().splitlines()[-1])
            self.assertEqual(receipt["items"]["tdd"], "PASS")


class TestVerificarDodTddCliE2E(unittest.TestCase):
    """Simulacion E2E por CLI del ciclo completo RED -> GREEN con verificar_dod.py."""

    def test_e2e_cli_red_to_green_flow(self) -> None:
        """Simula flujo completo CLI: fallo sin RED, rechazo si pasa en RED, registro RED y DoD verde."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests_dir = root / "tests"
            tests_dir.mkdir(parents=True)
            test_file = tests_dir / "test_feature.py"
            test_file.write_text(
                "import unittest\n\n"
                "class TestFeature(unittest.TestCase):\n"
                "    def test_behavior(self):\n"
                "        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            cmd_test = f'"{sys.executable}" -B -m unittest tests/test_feature.py'

            # 1. Sin evidencia RED previa, --tdd debe fallar
            dod_no_red = subprocess.run(
                [
                    sys.executable,
                    str(VERIFICAR_DOD_SCRIPT),
                    "--root", str(root),
                    "--tarea", "T12.2.1",
                    "--skip-tests",
                    "--tdd",
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(dod_no_red.returncode, 1)
            self.assertEqual(json.loads(dod_no_red.stdout)["overall_status"], "FAIL")

            # 2. --record-red sin --test-cmd debe fallar con codigo 1
            missing_cmd = subprocess.run(
                [
                    sys.executable,
                    str(VERIFICAR_DOD_SCRIPT),
                    "--root", str(root),
                    "--record-red",
                    "--tarea", "T12.2.1",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(missing_cmd.returncode, 1)

            # 3. --record-red con test fallando -> exit 0 y crea tdd-state.json
            rec_red = subprocess.run(
                [
                    sys.executable,
                    str(VERIFICAR_DOD_SCRIPT),
                    "--root", str(root),
                    "--record-red",
                    "--tarea", "T12.2.1",
                    "--test-cmd", cmd_test,
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(rec_red.returncode, 0, rec_red.stdout + rec_red.stderr)
            self.assertTrue((root / ".project-suite" / "tdd-state.json").is_file())

            # 4. Arreglar el test (GREEN) y verificar que --record-red rechaza un test que ya pasa
            test_file.write_text(
                "import unittest\n\n"
                "class TestFeature(unittest.TestCase):\n"
                "    def test_behavior(self):\n"
                "        self.assertEqual(2, 2)\n",
                encoding="utf-8",
            )
            rec_false_red = subprocess.run(
                [
                    sys.executable,
                    str(VERIFICAR_DOD_SCRIPT),
                    "--root", str(root),
                    "--record-red",
                    "--tarea", "T12.2.9",
                    "--test-cmd", cmd_test,
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(rec_false_red.returncode, 1)
            self.assertIn("ya pasa", rec_false_red.stderr)

            # 5. Ejecutar DoD completo con --tdd en GREEN -> exit 0 y recibo con tdd=PASS
            dod_green = subprocess.run(
                [
                    sys.executable,
                    str(VERIFICAR_DOD_SCRIPT),
                    "--root", str(root),
                    "--tarea", "T12.2.1",
                    "--test-cmd", cmd_test,
                    "--tdd",
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(dod_green.returncode, 0, dod_green.stdout + dod_green.stderr)
            payload = json.loads(dod_green.stdout)
            self.assertEqual(payload["overall_status"], "PASS")
            self.assertEqual(payload["items"]["tdd_red_evidence"]["status"], "PASS")
            receipt_lines = (root / "docs" / "logs" / "recibos" / "dod-receipts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(receipt_lines[-1])["items"]["tdd"], "PASS")


if __name__ == "__main__":
    unittest.main()
