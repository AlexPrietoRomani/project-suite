#!/usr/bin/env python3
"""Pruebas unitarias y de simulacion CLI para inteligencia del tablero y CLI unificado.

Evalua:
- Estados [!] (bloqueada) y [-] (diferida/descartada) con reglas de roll-up e indice.
- Parseo de `- **Depende de:**` y validacion completa de DAG (`--validar-deps`).
- Seleccion de tareas listas (`--next [--json] [--fase FNN]`) y paralelizacion.
- Calculo determinista de complejidad (`--complejidad [--umbral N] [--json]`).
- Registro de notas de ejecucion (`--nota <T-ID> "<mensaje>"`) sin romper `--verificar`.
- Delegacion de `scripts/suite.py board` hacia los nuevos flags de `scripts/tablero.py`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from suite import dispatch_subcommand  # noqa: E402
import tablero  # noqa: E402


def _crear_repo_sintetico(tmp_dir: str, fases_md: dict[str, str]) -> Path:
    """Crea un repositorio minimo git con plan_maestro, tareas.md y archivos de Fase."""
    raiz = Path(tmp_dir)
    (raiz / ".git").mkdir(parents=True, exist_ok=True)
    (raiz / "docs" / "plan").mkdir(parents=True, exist_ok=True)
    (raiz / "docs" / "plan" / "plan_maestro.md").write_text("# Plan\n", encoding="utf-8")
    fases_dir = raiz / "docs" / "task" / "fases"
    fases_dir.mkdir(parents=True, exist_ok=True)
    (raiz / "docs" / "task" / "tareas.md").write_text(
        "# Tablero\n\n<!-- indice-tareas:inicio -->\n<!-- indice-tareas:fin -->\n",
        encoding="utf-8",
    )
    for nombre, contenido in fases_md.items():
        (fases_dir / nombre).write_text(contenido, encoding="utf-8")
    return raiz


class TestEstadosBloqueadaDiferidaRollup(unittest.TestCase):
    """Pruebas unitarias para los estados [!] y [-] en patrones, roll-up e indice."""

    def test_calc_rollup_reglas_completas(self) -> None:
        """Verifica todas las combinaciones de roll-up con [X], [/], [ ], [!] y [-]."""
        # Todos [-] -> [-]
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "-"}, {"estado": "-"}]), "-")
        # [X] y [-] (al menos un [X]) -> [X]
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "X"}, {"estado": "-"}]), "X")
        # Algun [!] -> [!] (nunca [X])
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "X"}, {"estado": "!"}]), "!")
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "-"}, {"estado": "!"}]), "!")
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "/"}, {"estado": "!"}]), "!")
        # [/] o mezcla [X]/[ ] -> [/]
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "X"}, {"estado": " "}]), "/")
        self.assertEqual(tablero.calc_rollup_estado([{"estado": "/"}, {"estado": "-"}]), "/")
        # Todos [ ] o mezcla [ ]/[-] -> [ ]
        self.assertEqual(tablero.calc_rollup_estado([{"estado": " "}, {"estado": " "}]), " ")
        self.assertEqual(tablero.calc_rollup_estado([{"estado": " "}, {"estado": "-"}]), " ")

    def test_rollup_e_indice_propagan_bloqueada_y_diferida(self) -> None:
        """Comprueba que [!] y [-] suban de acciones a tareas, subfases, fase e indice."""
        contenido_f01 = (
            "## [ ] Fase 1 — Prueba Estados\n\n"
            "### [ ] SF1.1 — Bloqueada\n\n"
            "#### [ ] T1.1.1 — Tarea con accion bloqueada\n"
            "  - [X] A1.1.1.1 — Paso listo\n"
            "  - [!] A1.1.1.2 — Paso bloqueado\n\n"
            "### [ ] SF1.2 — Diferida\n\n"
            "#### [ ] T1.2.1 — Tarea descartada\n"
            "  - [-] A1.2.1.1 — Paso diferido\n\n"
            "### [ ] SF1.3 — Mixta X y diferida\n\n"
            "#### [ ] T1.3.1 — Tarea completada con descarte\n"
            "  - [X] A1.3.1.1 — Paso hecho\n"
            "  - [-] A1.3.1.2 — Paso no necesario\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-prueba-estados.md": contenido_f01})
            r = tablero.rutas(raiz, None)
            tablero.escribir_indice(r)

            fase_txt = (raiz / "docs" / "task" / "fases" / "F01-prueba-estados.md").read_text(encoding="utf-8")
            indice_txt = (raiz / "docs" / "task" / "tareas.md").read_text(encoding="utf-8")

            self.assertIn("#### [!] T1.1.1 — Tarea con accion bloqueada", fase_txt)
            self.assertIn("### [!] SF1.1 — Bloqueada", fase_txt)
            self.assertIn("#### [-] T1.2.1 — Tarea descartada", fase_txt)
            self.assertIn("### [-] SF1.2 — Diferida", fase_txt)
            self.assertIn("#### [X] T1.3.1 — Tarea completada con descarte", fase_txt)
            self.assertIn("### [X] SF1.3 — Mixta X y diferida", fase_txt)
            # Fase tiene SF1.1[!], SF1.2[-], SF1.3[X] -> debe quedar [!]
            self.assertIn("## [!] Fase 1 — Prueba Estados", fase_txt)
            self.assertIn("- [!] [**F1 — Prueba Estados**](fases/F01-prueba-estados.md)", indice_txt)
            self.assertIn("  - [-] SF1.2 — Diferida", indice_txt)
            self.assertTrue(tablero.verificar_indice(r))


class TestValidarDeps(unittest.TestCase):
    """Pruebas unitarias y CLI para `--validar-deps`."""

    def test_dag_valido_retorna_cero(self) -> None:
        """Un DAG aciclico con referencias validas entre Fases y Subfases pasa."""
        f01 = (
            "## [ ] Fase 1 — Base\n\n"
            "### [X] SF1.1 — Setup\n\n"
            "#### [X] T1.1.1 — Inicializar\n"
            "  - [X] A1.1.1.1 — Paso\n"
        )
        f02 = (
            "## [ ] Fase 2 — Modulo\n\n"
            "### [ ] SF2.1 — Servicio\n"
            "- **Depende de:** SF1.1\n\n"
            "#### [ ] T2.1.1 — Endpoint\n"
            "- **Depende de:** T1.1.1\n"
            "  - [ ] A2.1.1.1 — Paso\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-base.md": f01, "F02-modulo.md": f02})
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--validar-deps"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("OK: DAG valido", proc.stdout)

    def test_recolecta_todas_las_referencias_inexistentes_y_todos_los_ciclos(self) -> None:
        """Verifica que --validar-deps no se detenga en el primer error y reporte todo."""
        f01 = (
            "## [ ] Fase 1 — Ciclos y Rotas\n\n"
            "### [ ] SF1.1 — Subfase A\n"
            "- **Depende de:** SF9.9\n\n"
            "#### [ ] T1.1.1 — Tarea A1\n"
            "- **Depende de:** T1.1.2, T99.1.1\n"
            "  - [ ] A1.1.1.1 — Paso\n\n"
            "#### [ ] T1.1.2 — Tarea A2\n"
            "- **Depende de:** T1.1.1\n"
            "  - [ ] A1.1.2.1 — Paso\n\n"
            "### [ ] SF1.2 — Subfase B\n\n"
            "#### [ ] T1.2.1 — Auto ciclo\n"
            "- **Depende de:** T1.2.1, T88.8.8\n"
            "  - [ ] A1.2.1.1 — Paso\n\n"
            "#### [ ] T1.2.2 — Segundo ciclo\n"
            "- **Depende de:** T1.2.3\n\n"
            "#### [ ] T1.2.3 — Cierre segundo ciclo\n"
            "- **Depende de:** T1.2.2\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-ciclos.md": f01})
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--validar-deps", "--json"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["valido"])

            destinos_rotos = {ref["destino"] for ref in data["referencias_inexistentes"]}
            self.assertEqual(destinos_rotos, {"SF9.9", "T99.1.1", "T88.8.8"})

            conjuntos_ciclos = [frozenset(c) for c in data["ciclos"]]
            self.assertIn(frozenset({"T1.1.1", "T1.1.2"}), conjuntos_ciclos)
            self.assertIn(frozenset({"T1.2.1"}), conjuntos_ciclos)
            self.assertIn(frozenset({"T1.2.2", "T1.2.3"}), conjuntos_ciclos)


class TestNextComplejidadYNotas(unittest.TestCase):
    """Pruebas unitarias y E2E para --next, --complejidad y --nota."""

    def test_next_filtra_dependencias_bloqueadas_diferidas_y_marca_paralelas(self) -> None:
        """Valida seleccion --next, filtro --fase y grupos paralelizables."""
        f01 = (
            "## [/] Fase 1 — Preparacion\n\n"
            "### [/] SF1.1 — Base\n\n"
            "#### [X] T1.1.1 — Hecha\n"
            "  - [X] A1.1.1.1 — Paso\n\n"
            "#### [-] T1.1.2 — Diferida\n"
            "  - [-] A1.1.2.1 — Paso\n\n"
            "#### [!] T1.1.3 — Bloqueada\n"
            "  - [!] A1.1.3.1 — Paso\n"
        )
        f02 = (
            "## [ ] Fase 2 — Construccion\n\n"
            "### [ ] SF2.1 — Paralelas\n\n"
            "#### [ ] T2.1.1 — Lista A (depende de X)\n"
            "- **Depende de:** T1.1.1\n\n"
            "#### [/] T2.1.2 — Lista B (depende de -)\n"
            "- **Depende de:** T1.1.2\n\n"
            "#### [ ] T2.1.3 — Esperando a T2.1.1\n"
            "- **Depende de:** T2.1.1\n\n"
            "#### [ ] T2.1.4 — Esperando a bloqueada\n"
            "- **Depende de:** T1.1.3\n\n"
            "#### [!] T2.1.5 — Excluida por bloqueada\n\n"
            "#### [-] T2.1.6 — Excluida por diferida\n\n"
            "### [ ] SF2.2 — Subfase con dependencia\n"
            "- **Depende de:** SF2.1\n\n"
            "#### [ ] T2.2.1 — No lista por SF2.1\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-prep.md": f01, "F02-const.md": f02})
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--next", "--json", "--fase", "F02"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            ids_listas = [t["id"] for t in data["next_tasks"]]
            self.assertEqual(ids_listas, ["T2.1.1", "T2.1.2"])
            self.assertTrue(all(t["parallelizable"] for t in data["next_tasks"]))
            self.assertEqual(data["parallel_groups"], [{"subfase": "SF2.1", "tasks": ["T2.1.1", "T2.1.2"]}])

    def test_complejidad_formula_determinista_y_umbrales(self) -> None:
        """Verifica la formula 1-10 y recomendaciones N3, N2 y Dividir."""
        f01 = (
            "## [ ] Fase 1 — Complejidad\n\n"
            "### [ ] SF1.1 — Casos\n\n"
            "#### [ ] T1.1.1 — Simple completa\n"
            "- **Entregable:** `scripts/a.py`\n\n"
            "> **🧠 Explicación:** Breve.\n\n"
            "> **💡 Cómo hacerlo:** ejemplo.\n\n"
            "- **Tests de la Tarea:**\n"
            "  - **Test Unitario:** ok\n"
            "- **Acciones:**\n"
            "  - [ ] A1.1.1.1 — Una accion\n\n"
            "#### [ ] T1.1.2 — Media (sin bloques = +1)\n"
            "- **Depende de:** T1.1.1\n"
            "- **Entregable:** `scripts/a.py`, `scripts/b.py`, `tests/test_a.py`, `docs/doc.md`\n"
            "- **Acciones:**\n"
            "  - [ ] A1.1.2.1 — Uno\n"
            "  - [ ] A1.1.2.2 — Dos\n"
            "  - [ ] A1.1.2.3 — Tres\n"
            "  - [ ] A1.1.2.4 — Cuatro\n\n"
            "#### [ ] T1.1.3 — Muy compleja\n"
            "- **Depende de:** T1.1.1, T1.1.2\n"
            "- **Entregable:** `a.py`, `b.py`, `c.py`, `d.py`, `e.py`\n"
            "- **Acciones:**\n"
            "  - [ ] A1.1.3.1 — 1\n"
            "  - [ ] A1.1.3.2 — 2\n"
            "  - [ ] A1.1.3.3 — 3\n"
            "  - [ ] A1.1.3.4 — 4\n"
            "  - [ ] A1.1.3.5 — 5\n"
            "  - [ ] A1.1.3.6 — 6\n"
            "  - [ ] A1.1.3.7 — 7\n"
            "  - [ ] A1.1.3.8 — 8\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-comp.md": f01})
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--complejidad", "--json"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            por_id = {t["id"]: t for t in data["tasks"]}

            # T1.1.1: base(1) + acc(1//2=0) + deps(0) + arch(1//2=0) + bloques(0) = 1
            self.assertEqual(por_id["T1.1.1"]["score"], 1)
            self.assertEqual(por_id["T1.1.1"]["recomendacion"], "N3 (Ejecutor)")

            # T1.1.2: base(1) + acc(4//2=2) + deps(1) + arch(4//2=2) + falta(1) = 7
            self.assertEqual(por_id["T1.1.2"]["score"], 7)
            self.assertEqual(por_id["T1.1.2"]["recomendacion"], "N2 (Especialista)")

            # T1.1.3: base(1) + acc(min(4, 8//2)=4) + deps(2) + arch(min(2, 5//2)=2) + falta(1) = 10
            self.assertEqual(por_id["T1.1.3"]["score"], 10)
            self.assertEqual(por_id["T1.1.3"]["recomendacion"], "Dividir antes de construir")

            # Verificar --umbral personalizado
            proc_u = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--complejidad", "--umbral", "7", "--json"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_u.returncode, 0)
            data_u = json.loads(proc_u.stdout)
            self.assertEqual(data_u["sobre_umbral"], ["T1.1.2", "T1.1.3"])

    def test_nota_inserta_anexa_falla_inexistente_y_no_rompe_verificar(self) -> None:
        """Valida --nota en insercion, anexado sin duplicar header, error en ID inexistente y --verificar."""
        f01 = (
            "## [ ] Fase 1 — Notas\n\n"
            "### [ ] SF1.1 — Subfase\n\n"
            "#### [ ] T1.1.1 — Primera tarea\n"
            "- **Objetivo:** Algo\n\n"
            "#### [ ] T1.1.2 — Segunda tarea\n"
            "- **Objetivo:** Otra cosa\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-notas.md": f01})
            r = tablero.rutas(raiz, None)
            tablero.escribir_indice(r)
            self.assertTrue(tablero.verificar_indice(r))

            # Primera nota en T1.1.1
            p1 = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--nota", "T1.1.1", "Primer avance"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)

            # Segunda nota en T1.1.1 (anexa sin duplicar encabezado)
            p2 = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--nota", "T1.1.1", "Segundo avance"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)

            # Nota al final del archivo (T1.1.2)
            p3 = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--nota", "T1.1.2", "Cierre EOF"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(p3.returncode, 0, p3.stderr)

            fase_txt = (raiz / "docs" / "task" / "fases" / "F01-notas.md").read_text(encoding="utf-8")
            self.assertEqual(fase_txt.count("- **Notas de ejecución:**"), 2)
            self.assertRegex(
                fase_txt,
                r"  - \d{4}-\d{2}-\d{2} \d{2}:\d{2} — Primer avance\n  - \d{4}-\d{2}-\d{2} \d{2}:\d{2} — Segundo avance",
            )
            self.assertRegex(fase_txt, r"  - \d{4}-\d{2}-\d{2} \d{2}:\d{2} — Cierre EOF")

            # No debe romper --verificar
            pv = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--verificar"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(pv.returncode, 0, pv.stdout + pv.stderr)

            # Tarea inexistente -> stderr y exit code 1
            p_err = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "tablero.py"), "--nota", "T99.9.9", "No existe"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(p_err.returncode, 1)
            self.assertIn("T99.9.9", p_err.stderr)


class TestSuiteBoardDelegation(unittest.TestCase):
    """Verifica que scripts/suite.py board delegue limpiamente los nuevos flags."""

    def test_suite_board_delega_nuevos_flags(self) -> None:
        """Simula invocacion completa via suite.py board sobre un repositorio temporal."""
        f01 = (
            "## [ ] Fase 1 — Suite Board\n\n"
            "### [ ] SF1.1 — Delegacion\n\n"
            "#### [ ] T1.1.1 — Tarea lista\n"
            "- **Objetivo:** Probar delegacion\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raiz = _crear_repo_sintetico(tmp, {"F01-suite-board.md": f01})
            (raiz / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copy2(SCRIPTS_DIR / "suite.py", raiz / "scripts" / "suite.py")
            shutil.copy2(SCRIPTS_DIR / "tablero.py", raiz / "scripts" / "tablero.py")

            r_next = subprocess.run(
                [sys.executable, "scripts/suite.py", "board", "--next", "--json", "--fase", "F01"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_next.returncode, 0, r_next.stderr)
            self.assertEqual(json.loads(r_next.stdout)["next_tasks"][0]["id"], "T1.1.1")

            r_deps = dispatch_subcommand("board", ["--validar-deps"], root=raiz)
            self.assertEqual(r_deps, 0)

            r_comp = dispatch_subcommand("board", ["--complejidad", "--umbral", "5", "--json"], root=raiz)
            self.assertEqual(r_comp, 0)

            r_nota = dispatch_subcommand("board", ["--nota", "T1.1.1", "Delegado por suite"], root=raiz)
            self.assertEqual(r_nota, 0)
            fase_txt = (raiz / "docs" / "task" / "fases" / "F01-suite-board.md").read_text(encoding="utf-8")
            self.assertIn("Delegado por suite", fase_txt)


if __name__ == "__main__":
    unittest.main()
