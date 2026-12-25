#!/usr/bin/env python3
"""Casos en los que verificar_dod.py y mutar.py aprobaban sin haber comprobado nada."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import install_hooks  # noqa: E402
import mutar  # noqa: E402
import verificar_dod  # noqa: E402

PY = f'"{sys.executable}"'
TEST_CASE = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        {cuerpo}\n"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=cwd, check=True, capture_output=True,
    )


class Temporal(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def escribir(self, ruta: str, texto: str) -> Path:
        archivo = self.root / ruta
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(texto, encoding="utf-8")
        return archivo


class TestSuite(Temporal):
    def test_comando_verde_con_cero_pruebas_no_pasa(self) -> None:
        self.escribir("tests/otro.py", "")
        res = verificar_dod.run_project_tests(self.root, test_cmd=f'{PY} -c "print(\'Ran 0 tests in 0.0s\')"')
        self.assertEqual(res["status"], "FAIL")
        self.assertIn("no corrio ninguna prueba", res["output_summary"])

    def test_comando_verde_sin_resumen_queda_sin_comprobar(self) -> None:
        informe = verificar_dod.run_dod_verification(
            root=self.root, tarea_id="T1", test_cmd=f'{PY} -c "pass"', write_receipt=False)
        self.assertIn("pruebas", informe["sin_comprobar"])

    def test_sin_pytest_falla_si_unittest_deja_archivos_fuera(self) -> None:
        self.escribir("tests/test_ok.py", TEST_CASE.format(cuerpo="pass"))
        self.escribir("tests/unit/test_roto.py", "def test_x():\n    assert False\n")
        with mock.patch.object(verificar_dod.importlib.util, "find_spec", return_value=None):
            res = verificar_dod.run_project_tests(self.root)
        self.assertEqual(res["status"], "FAIL")
        self.assertIn("unit/test_roto.py", res["output_summary"])

    def test_invisibles_para_unittest(self) -> None:
        self.escribir("tests/test_ok.py", TEST_CASE.format(cuerpo="pass"))
        self.escribir("tests/paquete/__init__.py", "")
        self.escribir("tests/paquete/test_ok.py", TEST_CASE.format(cuerpo="pass"))
        self.escribir("tests/suelta/test_ok.py", TEST_CASE.format(cuerpo="pass"))
        self.escribir("tests/test_funcion.py", "def test_x():\n    pass\n")
        self.escribir("tests/algo_test.py", TEST_CASE.format(cuerpo="pass"))
        self.assertEqual(
            sorted(verificar_dod._invisibles_para_unittest(self.root / "tests")),
            ["algo_test.py", "suelta/test_ok.py", "test_funcion.py"],
        )

    def test_reconoce_otros_runners(self) -> None:
        casos = {
            "      Tests  1 failed | 2 passed (3)\n": (3, 1, 0),
            "Tests:       1 failed, 1 skipped, 2 passed, 4 total\n": (3, 1, 1),
            " Test Files  1 failed (1)\n      Tests  no tests\n": (0, 1, 0),
            "  1 failed\n    [chromium] › a.spec.ts:3:1 › x\n  3 passed (5.2s)\n": (4, 1, 0),
            "test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured\n"
            "test result: FAILED. 1 passed; 2 failed; 1 ignored; 0 measured\n": (6, 2, 1),
            "error: could not compile `x` (test) due to 1 previous error\n": (0, 1, 0),
            "[ FAIL 1 | WARN 0 | SKIP 2 | PASS 7 ]\n": (8, 1, 2),
        }
        for texto, (corridos, fallidos, omitidos) in casos.items():
            with self.subTest(texto):
                self.assertEqual(verificar_dod.contar_tests(texto),
                                 {"corridos": corridos, "fallidos": fallidos, "omitidos": omitidos})


class TestRojo(Temporal):
    def test_comando_inexistente_no_es_evidencia_red(self) -> None:
        res = verificar_dod.record_red_evidence(self.root, "T1", "comando-que-no-existe-xyz")
        self.assertEqual(res["status"], "FAIL")
        self.assertFalse((self.root / verificar_dod.TDD_STATE_REL_PATH).exists())

    def test_atribuir_rojos_no_aprueba_un_comando_inexistente(self) -> None:
        git(self.root, "init", "-q")
        self.escribir("a.txt", "a")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")
        res = verificar_dod.attribute_red_tests(self.root, "HEAD", "comando-que-no-existe-xyz")
        self.assertEqual(res["status"], "FAIL")


class TestGateVisual(Temporal):
    def setUp(self) -> None:
        super().setUp()
        git(self.root, "init", "-q")
        self.escribir("a.txt", "a")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")

    def test_ve_nombres_con_tilde(self) -> None:
        self.escribir("diseño.css", "a{}")
        self.assertEqual(verificar_dod.check_visual_gate(self.root)["status"], "FAIL")

    def test_cualquier_archivo_no_es_evidencia(self) -> None:
        self.escribir("a.css", "a{}")
        for texto in ("no es json", "{}", "[]"):
            self.escribir("e.json", texto)
            self.assertEqual(verificar_dod.check_visual_gate(self.root, visual_evidence="e.json")["status"], "FAIL", texto)

    def test_despues_del_commit_queda_sin_comprobar(self) -> None:
        self.assertTrue(verificar_dod.check_visual_gate(self.root).get("sin_comprobar"))


class TestMutar(Temporal):
    def setUp(self) -> None:
        super().setUp()
        self.src = self.escribir("calc.py", "def suma(a, b):\n    return a + b\n")
        self.escribir("test_calc.py", "from calc import suma\n" + TEST_CASE.format(cuerpo="self.assertEqual(suma(2, 3), 5)"))

    def mutar(self, cmd: str) -> tuple[int, dict]:
        return mutar.run_mutation_check(self.root, self.src, "a + b", "a - b", cmd)

    def test_comando_inexistente_no_mata_al_mutante(self) -> None:
        self.assertEqual(self.mutar("comando-que-no-existe-xyz")[0], 3)

    def test_fallo_sin_test_reconocido_no_mata_al_mutante(self) -> None:
        rc, _ = self.mutar(f'{PY} -c "import calc, sys; sys.exit(calc.suma(2, 3) != 5)"')
        self.assertEqual(rc, 3)

    def test_mata_aunque_el_mutante_mida_igual_y_se_escriba_en_el_mismo_segundo(self) -> None:
        self.assertEqual(self.mutar(f"{PY} -m unittest test_calc")[0], 0)
        self.assertIn("a + b", self.src.read_text(encoding="utf-8"))

    def interrumpir(self) -> Path:
        """Deja el arbol como si hubieran matado a mutar.py con el mutante escrito."""
        carpeta = self.root / mutar.RESPALDO_REL
        carpeta.mkdir(parents=True)
        original = self.src.read_bytes()
        mutado = original.replace(b"a + b", b"a - b")
        (carpeta / "original.bin").write_bytes(original)
        (carpeta / "estado.json").write_text(json.dumps(
            {"archivo": str(self.src), "sha256_mutado": mutar.hashlib.sha256(mutado).hexdigest()}), encoding="utf-8")
        self.src.write_bytes(mutado)
        return carpeta

    def test_verificar_dod_restaura_una_mutacion_interrumpida(self) -> None:
        carpeta = self.interrumpir()
        verificar_dod.run_dod_verification(self.root, "T1", skip_tests=True, write_receipt=False)
        self.assertIn("a + b", self.src.read_text(encoding="utf-8"))
        self.assertFalse((carpeta / "estado.json").exists())

    def test_no_pisa_lo_editado_despues_de_la_interrupcion(self) -> None:
        carpeta = self.interrumpir()
        self.src.write_text("mi trabajo\n", encoding="utf-8")
        self.assertIn("original.bin", mutar.restaurar_pendiente(self.root))
        self.assertEqual(self.src.read_text(encoding="utf-8"), "mi trabajo\n")
        self.assertTrue((carpeta / "original.bin").exists())


class TestSecretosConTilde(Temporal):
    def test_escanea_archivos_con_tilde_y_renombrados(self) -> None:
        git(self.root, "init", "-q")
        self.escribir("viejo.txt", "linea\n" * 40)
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")
        git(self.root, "mv", "viejo.txt", "contraseñas.txt")
        self.escribir("contraseñas.txt", "linea\n" * 40 + "ghp_" + "x" * 36 + "\n")
        git(self.root, "add", ".")
        self.assertTrue(install_hooks.scan_staged_secrets(self.root))


if __name__ == "__main__":
    unittest.main()
