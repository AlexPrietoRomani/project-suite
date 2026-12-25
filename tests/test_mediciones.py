"""Registro de mediciones: solo agrega, un valor vigente por clave y el cierre de Fase lo comprueba."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "scripts"), str(Path(__file__).resolve().parent)]

import mediciones  # noqa: E402
import verificar_dod  # noqa: E402
from test_consumidor import Consumidor as _Consumidor, git  # noqa: E402


class TestMediciones(_Consumidor):
    def setUp(self) -> None:
        super().setUp()
        (self.root / ".gitignore").write_text("docs/task/\ndocs/plan/\n.project-suite/\n", encoding="utf-8")
        git(self.root, "commit", "-qam", "versiona docs/")
        self.registro = self.root / mediciones.REGISTRO

    def correr(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(RAIZ / "scripts/mediciones.py"), *args], cwd=self.root,
                              capture_output=True, text=True, encoding="utf-8")

    def medir(self, clave: str = "modelo.mae", valor: str = "3.1", fase: str = "F01", *extra: str):
        return self.correr("agregar", "--clave", clave, "--valor", valor, "--unidad", "g", "--datos", "corte-1",
                           "--fase", fase, "--comando", "python evaluar.py", *extra)

    def filas(self) -> list[dict]:
        return [json.loads(x) for x in self.registro.read_text(encoding="utf-8").splitlines()]

    def test_un_valor_nuevo_reemplaza_al_vigente_sin_tocar_su_linea(self) -> None:
        self.assertEqual(self.medir().returncode, 0)
        primera = self.registro.read_bytes()
        res = self.medir(valor="2.9", fase="f2")
        self.assertIn("Reemplaza a: modelo.mae = 3.1", res.stdout)
        self.assertTrue(self.registro.read_bytes().startswith(primera))
        antes, ahora = self.filas()
        self.assertEqual((ahora["reemplaza"], ahora["fase"], ahora["valor"]), (antes["id"], "F02", 2.9))
        self.assertEqual(ahora["commit"], git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(self.correr("verificar").returncode, 0)

    def test_consultar_muestra_solo_lo_vigente_y_la_historia_aparte(self) -> None:
        self.medir()
        self.medir(valor="2.9")
        self.medir(clave="otra.cosa", fase="F03")
        self.assertNotIn("3.1 g · F01", self.correr("consultar", "--clave", "modelo").stdout)
        self.assertEqual(len(self.correr("consultar", "--clave", "modelo", "--historia").stdout.splitlines()), 2)
        self.assertEqual(len(json.loads(self.correr("consultar", "--fase", "f3", "--json").stdout)), 1)

    def test_agregar_rechaza_lo_que_no_se_podria_auditar(self) -> None:
        self.assertNotEqual(self.medir(clave="Con Espacios").returncode, 0)
        self.assertNotEqual(self.medir(valor="NaN").returncode, 0)
        self.assertNotEqual(self.medir("modelo.mae", "1", "F01", "--commit", "noexiste").returncode, 0)
        self.assertNotEqual(self.medir("modelo.mae", "1", "F01", "--reemplaza", "m-inventado").returncode, 0)
        self.assertFalse(self.registro.exists())

    def test_avisa_si_git_ignora_el_registro(self) -> None:
        self.assertNotIn("git ignora", self.medir().stdout)
        (self.root / ".gitignore").write_text("docs/\n.project-suite/\n", encoding="utf-8")
        self.assertIn("git ignora", self.medir(clave="otra").stdout)
        self.assertIn("git ignora", self.correr("verificar").stdout)

    def test_agregar_a_la_vez_no_pierde_lineas(self) -> None:
        with ThreadPoolExecutor(4) as grupo:
            salidas = list(grupo.map(lambda n: self.medir(clave=f"clave.{n}"), range(6)))
        self.assertEqual([s.returncode for s in salidas], [0] * 6, [s.stderr for s in salidas])
        self.assertEqual(len(self.filas()), 6)

    def test_dos_ramas_se_unen_y_el_doble_vigente_se_resuelve(self) -> None:
        self.medir()
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        base = git(self.root, "rev-parse", "--abbrev-ref", "HEAD")
        for rama, valor in (("a", "2.5"), ("b", "2.7")):
            git(self.root, "checkout", "-q", "-b", rama, base)
            self.medir(valor=valor)
            git(self.root, "commit", "-qam", rama)
        git(self.root, "merge", "-q", "a", "-m", "unir")
        res = self.correr("verificar")
        self.assertEqual(res.returncode, 1)
        self.assertIn("2 valores vigentes", res.stdout)
        self.assertNotEqual(self.medir(valor="2.6").returncode, 0)
        ids = [f["id"] for f in self.filas()[1:]]
        self.assertEqual(self.medir("modelo.mae", "2.6", "F01", "--reemplaza", *ids).returncode, 0)
        self.assertEqual(self.correr("verificar").returncode, 0)

    def test_verificar_encuentra_cada_dano(self) -> None:
        self.medir()
        fila = self.filas()[0]
        casos = {
            "no es JSON": "{roto",
            "falta 'datos'": json.dumps({**fila, "id": "x", "datos": ""}),
            "que no existe": json.dumps({**fila, "id": "x", "reemplaza": "m-nada"}),
            "2 valores vigentes": json.dumps({**fila, "id": "x"}),
            "id repetido": json.dumps(fila),
            "no existe en este repo": json.dumps({**fila, "id": "x", "reemplaza": fila["id"], "commit": "0" * 40}),
        }
        bueno = self.registro.read_text(encoding="utf-8")
        for esperado, linea in casos.items():
            with self.subTest(esperado):
                self.registro.write_text(bueno + linea + "\n", encoding="utf-8")
                res = self.correr("verificar")
                self.assertEqual(res.returncode, 1)
                self.assertIn(esperado, res.stdout)

    def fase(self, texto: str) -> None:
        (self.root / "docs/plan").mkdir(parents=True, exist_ok=True)
        (self.root / "docs/plan/plan_maestro.md").write_text("# Plan\n", encoding="utf-8")
        (self.root / "docs/task/fases").mkdir(parents=True, exist_ok=True)
        (self.root / "docs/task/fases/F01-uno.md").write_text(f"## [ ] Fase 1 — Uno\n\n{texto}\n", encoding="utf-8")

    def item(self, tarea: str = "F01") -> str | None:
        res = verificar_dod.check_mediciones(self.root, tarea)
        return res and res["status"]

    def test_cerrar_la_fase_exige_lo_que_declaro(self) -> None:
        self.fase("- **Mediciones:** `modelo.mae`, `modelo.sesgo`")
        sin_registro = verificar_dod.check_mediciones(self.root, "F01")
        self.assertEqual((sin_registro["status"], sin_registro["sin_comprobar"]), ("SKIP", True))
        self.medir()
        self.assertEqual(self.item(), "FAIL")
        self.assertEqual(verificar_dod.run_dod_verification(
            self.root, "F01", skip_tests=True, write_receipt=False)["overall_status"], "FAIL")
        self.medir(clave="modelo.sesgo")
        self.assertEqual(self.item("F1"), "PASS")
        self.assertIsNone(self.item("T1.1.1"))
        self.fase("- **Mediciones:** mae")
        self.assertEqual(self.item(), "FAIL", "clave mal escrita")

    def test_la_declaracion_admite_sublista_y_no_toma_la_linea_siguiente(self) -> None:
        casos = {
            "- **Mediciones:**\n  - `a.x`\n  - `b.y`\n- **Entregable:** `foo.py`": ["a.x", "b.y"],
            "- **Mediciones:** `a.x`,\n  - `b.y`": ["a.x", "b.y"],
            "**Mediciones:**\n- `a.x`\n\n- `b.y`\n\nVer `foo.py`": ["a.x", "b.y"],
            "- **Mediciones:**\n  - `a.x`\n\n  - `b.y`\n\n- `foo.py`": ["a.x", "b.y"],
            "- **Mediciones:**\n\n  - `a.x` con una nota\n    larga\n  - `b.y`\n## Otra `foo.py`": ["a.x", "b.y"],
            "- **Mediciones:** `a.x`,\n  `b.y`\n- Ver `foo.py`": ["a.x", "b.y"],
            "```x```\n- **Mediciones:** `a.x`\n```\n`foo.py`\n```": ["a.x"],
            "- **Mediciones:** ninguna": [],
            "- **Mediciones:**\n  ninguna": [],
            "**Mediciones:**\n1. `a.x`\n\n2. `b.y`": ["a.x", "b.y"],
            "- **Mediciones:** ninguna\n  (solo documentos)": [],
            "**Mediciones:** Ninguna.\n- [ ] Paso 1 con `foo.py`": [],
            "**Mediciones:** `a.x`\n\n- `foo.py`": ["a.x"],
        }
        for texto, claves in casos.items():
            with self.subTest(texto):
                self.assertEqual(mediciones.claves_declaradas(texto), (claves, []))

    def test_una_declaracion_vacia_queda_sin_comprobar(self) -> None:
        for texto in ("- **Mediciones:**\n- **Entregable:** `foo.py`", "  - **Mediciones:**\n  - **Entregable:** `foo.py`"):
            self.assertEqual(mediciones.claves_declaradas(texto), ([], [""]))
            self.assertTrue(mediciones.comprobar_fase(self.root, "F01", texto)["sin_comprobar"])

    def test_coma_decimal_se_rechaza_y_negativo_con_exponente_entra(self) -> None:
        self.assertIn("punto decimal", self.medir(valor="3,1").stderr)
        self.assertEqual(self.correr("agregar", "--clave", "a.b", "--valor=-1e-5", "--unidad", "-", "--datos", "c",
                                     "--fase", "F1", "--comando", "x").returncode, 0)
        self.assertEqual(self.filas()[0]["valor"], -1e-5)

    def test_sin_declaracion_no_estorba_aunque_el_registro_este_danado(self) -> None:
        self.fase("```\n- **Mediciones:** `ejemplo`\n```")
        self.medir()
        self.registro.write_text("{roto\n", encoding="utf-8")
        self.assertEqual(self.item(), "SKIP")


del _Consumidor  # que unittest no la corra tambien aqui
