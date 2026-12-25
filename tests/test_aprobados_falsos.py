#!/usr/bin/env python3
"""Casos en los que verificar_dod.py y mutar.py aprobaban sin haber comprobado nada."""

from __future__ import annotations

from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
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

    def test_con_codigo_no_se_cierra_sin_pruebas_salvo_motivo_en_el_recibo(self) -> None:
        self.escribir("docs/guia.md", "# Guia\n")
        base = ["--root", str(self.root), "--tarea", "T1"]
        casos = ([], ["--skip-tests"], ["--test-cmd", "echo nada"])
        self.assertEqual(verificar_dod.main(base), 0, "un repo solo de documentos no se bloquea")
        self.escribir("src/app.ts", "export const a = 1\n")
        for extra in casos:
            with self.subTest(extra), redirect_stdout(io.StringIO()) as salida:
                self.assertEqual(verificar_dod.main([*base, *extra]), 1)
                self.assertNotIn("[PASS] Suite de pruebas", salida.getvalue())
                self.assertIn("--sin-pruebas", salida.getvalue())
        with redirect_stdout(io.StringIO()) as salida:
            self.assertEqual(verificar_dod.main([*base, *casos[2], "--sin-pruebas", "corredor propio, 12 en verde"]), 0)
        self.assertNotIn("[PASS] Suite de pruebas", salida.getvalue())
        recibos = (self.root / "docs/logs/recibos/dod-receipts.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(recibos[-1])["sin_pruebas"], "corredor propio, 12 en verde")
        self.assertEqual(len(recibos), 2)

    def test_el_motivo_no_tapa_pruebas_que_fallan(self) -> None:
        self.escribir("src/app.py", "")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(verificar_dod.main(
                ["--root", str(self.root), "--test-cmd", f'{PY} -c "raise SystemExit(1)"', "--sin-pruebas", "x"]), 1)

    def test_una_clase_sin_unittest_se_detecta_y_los_fixtures_no_cuentan(self) -> None:
        tests = self.root / "tests"
        self.escribir("tests/test_a.py", "import unittest\nclass B: pass\nclass TestX(B):\n    def test_y(self): assert False\n")
        self.escribir("tests/test_b.py", "import unittest\nclass B(unittest.TestCase): pass\nclass TestX(B): pass\n")
        self.escribir("tests/fixtures/demo/test_demo.py", "def test_x():\n    assert False\n")
        self.escribir("tests/test_c.py", "from base import Base\nclass TestX(Base): pass\n")
        self.escribir("tests/test_d.py", "from base import DemoTestCase\nclass TestX(DemoTestCase): pass\n")
        self.assertEqual(verificar_dod._invisibles_para_unittest(tests), ["test_a.py"])
        self.assertEqual(verificar_dod._invisibles_para_unittest(tests, con_dudas=True), ["test_a.py", "test_c.py"])

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_una_base_importada_se_corre_con_pytest(self) -> None:
        self.escribir("tests/logging/__init__.py", "")  # pytest ya cargo el estandar: no estorba
        self.escribir("tests/base.py", "import unittest\nclass Base(unittest.TestCase): pass\nclass Suelta: pass\n")
        caso = "from base import Base, Suelta\nclass TestA({}):\n    def test_x(self): assert {}\n"
        self.escribir("tests/test_a.py", caso.format("Base", True))
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual((res["status"], res["conteo"]["corridos"]), ("PASS", 1), res["output_summary"])
        self.escribir("tests/test_a.py", caso.format("Suelta", False))
        self.assertEqual(verificar_dod.run_project_tests(self.root)["status"], "FAIL")

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_con_init_en_tests_da_fail_y_dice_como_resolverlo(self) -> None:
        self.escribir("tests/__init__.py", "")
        self.escribir("tests/fixtures/demo/test_ejemplo.py", "def test_x(): assert False\n")
        self.escribir("tests/base.py", "import unittest\nclass Base(unittest.TestCase): pass\n")
        self.escribir("tests/test_a.py", "from base import Base\nclass TestA(Base):\n    def test_x(self): pass\n")
        with redirect_stdout(io.StringIO()) as salida:
            self.assertEqual(verificar_dod.main(["--root", str(self.root), "--tarea", "T1"]), 1)
        self.assertIn("importalo como tests.base", salida.getvalue())
        self.escribir("tests/test_a.py", "from tests.base import Base\nclass TestA(Base):\n    def test_x(self): pass\n")
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual((res["status"], "aviso" in res), ("PASS", False), res["output_summary"])

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_el_remedio_sirve_en_una_subcarpeta_y_no_tapa_un_modulo_roto(self) -> None:
        self.escribir("pytest.ini", "[pytest]\npythonpath = src\n")
        self.escribir("src/calc.py", "def suma(a, b): return a - b\n")
        self.escribir("tests/calc.py", "def suma(a, b): return a + b\n")  # doble de prueba
        self.escribir("tests/ayuda.py", "")
        prueba = "import calc\n{}\ndef test_x(): assert calc.suma(2, 2) == {}\n"
        for importa, resultado, status, avisa in (
            ("import ayuda", 0, "FAIL", True), ("import tests.ayuda", 0, "PASS", False), ("import tests.ayuda", 40, "FAIL", False),
        ):
            with self.subTest(importa=importa, resultado=resultado):
                self.escribir("tests/unit/test_a.py", prueba.format(importa, resultado))
                res = verificar_dod.run_project_tests(self.root)
                self.assertEqual((res["status"], "como tests.ayuda" in res.get("aviso", "")), (status, avisa), res["output_summary"])

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_una_omitida_por_un_modulo_de_tests_solo_avisa(self) -> None:
        for ruta in ("tests/ayuda.py", "tests/en_la_raiz.py", "en_la_raiz.py", "tests/en_src.py", "src/en_src.py",
                     "tests/redis_demo/ajustes.py", "tests/redis_demo/cluster.py"):
            self.escribir(ruta, "import libreria_externa\n")
        self.escribir("tests/otra/test_b.py", "def test_x(): pass\n")
        avisan = [
            "pytest.importorskip('ayuda')",
            "pytest.importorskip(\n    modname='ayuda',\n    reason='sin ayuda',\n)",
            "pytest.importorskip('redis_demo.cluster')",  # puede ser la libreria: por eso no da FAIL
        ]
        no_avisan = [
            "nombre = 'ayuda'; pytest.importorskip(nombre)",
            "pytest.importorskip('libreria_externa', reason='opcional')",
            "pytest.importorskip('en_la_raiz', reason='opcional')",
            "pytest.importorskip('en_src')",
            "pytest.importorskip('redis_demo')",
            "pytest.skip('hoy no', allow_module_level=True)",
        ]
        archivos = {f"import pytest\n{x}\ndef test_x(): assert False\n": x in avisan for x in avisan + no_avisan}
        archivos["import pytest\ndef test_x():\n    pytest.importorskip('ayuda', reason='sin ayuda')\n    assert False\n"] = True
        una_omitida = {"status": "PASS", "conteo": {"omitidos": 1}}
        for texto, avisa in archivos.items():
            with self.subTest(texto):
                self.escribir("tests/unit/test_a.py", texto)
                aviso = verificar_dod._aviso_de_modulos(una_omitida, "", self.root)
                self.assertEqual("puede haber quedado sin correr" in aviso, avisa, aviso)
        self.assertEqual(verificar_dod._aviso_de_modulos({"status": "PASS", "conteo": {"omitidos": 0}}, "", self.root), "")
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual((res["status"], res["conteo"]["omitidos"]), ("PASS", 1), res["output_summary"])
        with redirect_stdout(io.StringIO()) as salida:
            verificar_dod.main(["--root", str(self.root), "--tarea", "T1"])
        self.assertRegex(salida.getvalue(), r"AVISO: tests.unit.test_a.py:3 puede haber quedado sin correr")
        (self.root / "tests/otra/test_b.py").unlink()  # todas omitidas: no corrio ninguna y no es verde, pero dice por que
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual((res["status"], res["conteo"]["corridos"]), ("FAIL", 0), res["output_summary"])
        self.assertIn("puede haber quedado sin correr", res["aviso"])
        self.escribir("tests/otra/test_b.py", "def test_x(): pass\n")
        with mock.patch.object(verificar_dod, "_aviso_de_modulos", side_effect=[RuntimeError, "carpeta_\udcf1"]):
            res = verificar_dod.run_project_tests(self.root)
            self.assertEqual((res["status"], "aviso" in res), ("PASS", False))
            res = verificar_dod.run_project_tests(self.root)
            self.assertEqual((res["status"], res["aviso"]), ("PASS", "carpeta_?"))  # se puede imprimir

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_el_motivo_o_la_forma_de_una_omitida_no_cambia_el_veredicto(self) -> None:
        self.escribir("tests/test_a.py", "import pytest\ndef test_ok(): pass\n"
                      "def test_motivo(): pytest.skip('nada:\\nRan 0 tests in 0.000s')\ndef test_red(): raise OSError\n")
        self.escribir("tests/conftest.py", "import pytest\n@pytest.hookimpl(hookwrapper=True)\n"
                      "def pytest_runtest_makereport(item, call):\n    rep = (yield).get_result()\n"
                      "    if call.excinfo and call.excinfo.errisinstance(OSError):\n"
                      "        rep.outcome, rep.longrepr = 'skipped', 'sin red'\n")
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual((res["status"], res["conteo"]["omitidos"]), ("PASS", 2), res["output_summary"])

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_un_modulo_que_falta_tras_cambiar_de_carpeta_se_nombra(self) -> None:
        self.escribir("tests/test_a.py", (
            "def test_x(tmp_path, monkeypatch):\n    (tmp_path / 'solo_alla.py').write_text('')\n"
            "    monkeypatch.chdir(tmp_path)\n    import solo_alla\n"))
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual(res["status"], "FAIL", res["output_summary"])
        self.assertRegex(res["aviso"], "no encontro solo_alla; .*1.20.5 del README")

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_una_roja_da_fail_y_se_corre_una_sola_vez(self) -> None:
        self.escribir("tests/__init__.py", "")
        self.escribir("tests/ayuda.py", "")
        cuenta = "    with open('veces', 'a') as f: f.write('x')\n"
        for fallo, avisa in (("assert 1 == 2", False), ("import no_existe", True), ("import ayuda", True)):
            with self.subTest(fallo):
                self.escribir("veces", "")
                self.escribir("tests/test_a.py", f"def test_x():\n{cuenta}    {fallo}\n")
                res = verificar_dod.run_project_tests(self.root)
                self.assertEqual((res["status"], "aviso" in res), ("FAIL", avisa), res["output_summary"])
                self.assertEqual((self.root / "veces").read_text(encoding="utf-8"), "x")

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "necesita pytest")
    def test_pytest_ve_los_mismos_modulos_que_a_mano(self) -> None:
        for ruta, texto in {
            "app_demo.py": "", "tests/ayuda.py": "", "escondido.py": "", "otro_demo.py": "O = 'raiz'\n",
            "comandos/hola.py": "", "config_demo.py": "O = 'raiz'\n",
            "paquete/__init__.py": "", "homonimo/__init__.py": "V = 1\n", "datos/homonimo/x.txt": "",
            "demo.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: demo\nVersion: 1\n",
            "tests/test_a.py": """
import importlib.metadata, sys, pytest

def test_tras_cambiar_de_carpeta_se_importa_de_la_raiz_y_de_tests(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import app_demo, ayuda

def test_la_raiz_no_sale_dos_veces_en_un_paquete_sin_init():
    import comandos
    assert len(list(comandos.__path__)) == 1

def test_la_raiz_no_sale_dos_veces_en_los_metadatos():
    assert [d.metadata["Name"] for d in importlib.metadata.distributions()].count("demo") == 1

def test_gana_el_modulo_de_la_raiz(tmp_path, monkeypatch):
    (tmp_path / "config_demo.py").write_text("O = 'actual'")
    monkeypatch.chdir(tmp_path)
    import config_demo
    assert config_demo.O == "raiz"  # como en `python -m pytest`

def test_gana_el_paquete_de_la_raiz(tmp_path, monkeypatch):
    (tmp_path / "paquete").mkdir()
    (tmp_path / "paquete/principal.py").write_text("")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ImportError):  # como en `python -m pytest`
        import paquete.principal

def test_gana_el_paquete_de_la_raiz_a_una_carpeta_homonima(monkeypatch):
    monkeypatch.chdir("datos")
    import homonimo
    assert homonimo.V == 1

def test_syspath_prepend_da_prioridad_a_la_carpeta_de_la_prueba(tmp_path, monkeypatch):
    (tmp_path / "otro_demo.py").write_text("O = 'actual'")
    monkeypatch.syspath_prepend(tmp_path)
    import otro_demo
    assert otro_demo.O == "actual"

def test_no_aparece_un_modulo_que_la_prueba_quito_de_la_ruta(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", [str(tmp_path)])
    with pytest.raises(ImportError):
        importlib.import_module("escondido")
""",
        }.items():
            self.escribir(ruta, texto)
        res = verificar_dod.run_project_tests(self.root)
        self.assertEqual(res["status"], "PASS", res["output_summary"])

    @unittest.skipUnless(importlib.util.find_spec("pytest") and sys.version_info >= (3, 11), "necesita pytest y 3.11")
    def test_un_modulo_de_la_raiz_no_tapa_al_estandar_con_safepath(self) -> None:
        self.escribir("colorsys.py", "raise RuntimeError\n")
        self.escribir("tests/test_a.py", "def test_x():\n    import colorsys\n    colorsys.rgb_to_hsv\n")
        with mock.patch.dict(os.environ, {"PYTHONSAFEPATH": "1"}):
            res = verificar_dod.run_project_tests(self.root)
        self.assertEqual(res["status"], "PASS", res["output_summary"])

    def test_una_mutacion_en_curso_no_deja_cerrar(self) -> None:
        self.escribir(f"{mutar.RESPALDO_REL.as_posix()}/estado.json", "{}")
        with mutar.FileLock(self.root, mutar.LOCK_MUTACION):
            informe = verificar_dod.run_dod_verification(self.root, "T1", skip_tests=True)
        self.assertEqual((informe["overall_status"], informe["receipt_path"]), ("FAIL", None))

    def test_un_mutante_que_no_compila_no_cuenta_como_muerto(self) -> None:
        archivo = self.escribir("m.py", "x = 1 + 2\n")
        codigo, res = mutar.run_mutation_check(self.root, archivo, "1 + 2", "1 +* 2", f'{PY} -c "pass"')
        self.assertEqual((codigo, archivo.read_text(encoding="utf-8")), (3, "x = 1 + 2\n"), res)

    def test_atribuir_rojos_cuenta_los_que_no_tienen_nombre(self) -> None:
        guion = "import sys; n = open('n').read(); print(f'# tests 5\\n# fail {n}'); sys.exit(1)"
        self.escribir("correr.py", guion)
        self.escribir("n", "1")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        cmd = f"{PY} correr.py"
        self.assertEqual(verificar_dod.attribute_red_tests(self.root, "HEAD", cmd)["rojo_nuevo"], [])
        self.escribir("n", "2")
        self.assertEqual(verificar_dod.attribute_red_tests(self.root, "HEAD", cmd)["rojo_nuevo"], ["<suite>"])

    def test_gate_visual_ignora_visores_generados_y_avisa_sin_commits(self) -> None:
        git(self.root, "init", "-q")
        self.assertTrue(verificar_dod.check_visual_gate(self.root).get("sin_comprobar"))
        self.escribir("docs/a.html", "<!-- source-sha256: abc -->")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.escribir("docs/a.html", "<!-- source-sha256: def -->")
        self.assertEqual(verificar_dod.check_visual_gate(self.root)["status"], "SKIP")
        self.assertEqual(verificar_dod.check_visual_gate(self.root / "docs")["status"], "SKIP", "proyecto en subcarpeta")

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
            "--- FAIL: TestA (0.00s)\n    a_test.go:5: mal\nFAIL\nFAIL\tdemo\t0.2s\nok  \tdemo/b\t(cached)\n": (2, 1, 0),
            "--- SKIP: TestA (0.00s)\nok  \tdemo\t0.2s\n": (0, 0, 1),
            "  3 passing records\n1 failed in 0.10s\n": (1, 1, 0),
            "FAIL\tdemo [build failed]\n": (1, 1, 0),
            "ok  \tdemo\t0.1s [no tests to run]\n": (0, 0, 0),
            "  3 passing (5ms)\n  1 pending\n  2 failing\n": (5, 2, 1),
            "Failed!  - Failed:     1, Passed:     2, Skipped:     0, Total:     3, Duration: 5 ms": (3, 1, 0),
            " 3 pass\n 1 fail\nRan 4 tests across 1 file. [9.00ms]\n": (4, 1, 0),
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
