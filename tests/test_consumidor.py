#!/usr/bin/env python3
"""Pruebas de project-suite dentro de un repo consumidor: sin scripts/ propios, con worktrees.

Cubre el cierre honesto y el recibo (verificar_dod), el candado de maquina y los respaldos (locks),
el cierre seguro de worktrees (tablero), la busqueda parcial (memory_store) y doctor.
"""

from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import doctor  # noqa: E402
import locks  # noqa: E402
import memory_store  # noqa: E402
import nueva_fase  # noqa: E402
import tablero  # noqa: E402
import verificar_dod  # noqa: E402

FASE = "## [ ] Fase 1 — Alfa\n\n### [ ] Sub fase 1.1 — Uno\n\n- [ ] Tarea 1.1.1: algo\n"


def git(cwd: Path, *args: str) -> str:
    """Corre git con una identidad de prueba y falla si git falla."""
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


class Consumidor(unittest.TestCase):
    """Repo temporal con git, docs ignorados y sin scripts/."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        (self.root / ".gitignore").write_text("docs/\n.project-suite/\n*.dat\n.claude/\nnode_modules/\n", encoding="utf-8")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")

    def tablero(self, indice: bool = True) -> None:
        """Crea un tablero de una fase, con el indice al dia o viejo."""
        (self.root / "docs/task/fases").mkdir(parents=True)
        (self.root / "docs/task/fases/F01-alfa.md").write_text(FASE, encoding="utf-8")
        (self.root / "docs/task/tareas.md").write_text(
            f"# Tablero\n\n{tablero.MARCA_INICIO}\n{tablero.MARCA_FIN}\n", encoding="utf-8")
        if indice:
            tablero.escribir_indice(tablero.rutas(self.root, None))


class TestCierre(Consumidor):
    """verificar_dod no puede dar por comprobado lo que no miro."""

    def test_tablero_viejo_falla_aunque_el_repo_no_tenga_scripts(self) -> None:
        self.tablero(indice=False)
        self.assertEqual(verificar_dod.check_board_sync(self.root)["status"], "FAIL")
        tablero.escribir_indice(tablero.rutas(self.root, None))
        self.assertEqual(verificar_dod.check_board_sync(self.root)["status"], "PASS")

    def test_tablero_sin_marcadores_queda_sin_comprobar(self) -> None:
        self.tablero()
        (self.root / "docs/task/tareas.md").write_text("# a mano\n", encoding="utf-8")
        res = verificar_dod.check_board_sync(self.root)
        self.assertEqual((res["status"], res.get("sin_comprobar")), ("SKIP", True))

    def test_board_tool_propio_manda(self) -> None:
        self.tablero()
        (self.root / "indice.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        (self.root / ".project-suite").mkdir(exist_ok=True)
        (self.root / ".project-suite/config.json").write_text('{"boardTool": "-m indice"}', encoding="utf-8")
        self.assertEqual(verificar_dod.check_board_sync(self.root)["status"], "FAIL")

    def test_recibo_dice_que_se_corrio_y_sobre_que_commit(self) -> None:
        self.tablero()
        (self.root / "test_x.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n\n"
            "    @unittest.skip('x')\n    def test_b(self):\n        pass\n", encoding="utf-8")
        cmd = f'"{sys.executable}" -m unittest test_x'
        salida = io.StringIO()
        with redirect_stdout(salida):
            code = verificar_dod.main(["--root", str(self.root), "--tarea", "1.1.1", "--test-cmd", cmd])
        self.assertEqual(code, 0, salida.getvalue())
        recibo = json.loads((self.root / "docs/logs/recibos/dod-receipts.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(recibo["commit"], git(self.root, "rev-parse", "HEAD"))
        self.assertIs(recibo["arbol_limpio"], False)
        self.assertEqual(recibo["comando"], cmd)
        self.assertEqual(recibo["tests"], {"corridos": 1, "fallidos": 0, "omitidos": 1})
        self.assertEqual(recibo["sin_comprobar"], ["lint", "cobertura"])

    def test_veredicto_nombra_lo_no_comprobado(self) -> None:
        salida = io.StringIO()
        with redirect_stdout(salida):
            verificar_dod.main(["--root", str(self.root), "--skip-tests", "--no-receipt"])
        self.assertIn("PASS con 4 sin comprobar (pruebas, lint, cobertura, gate visual)", salida.getvalue())

    def test_contar_tests(self) -> None:
        casos = {
            "==== 2 failed, 5 passed, 1 skipped in 0.12s ====": (7, 2, 1),
            "12 passed, 1 error in 3.40s (0:00:03)": (12, 1, 0),
            "Ran 4 tests in 0.1s\n\nFAILED (failures=1, errors=1, skipped=1)": (3, 2, 1),
            "Ran 3 tests in 0.1s\n\nOK": (3, 0, 0),
            "ℹ tests 9\nℹ pass 8\nℹ fail 1\nℹ skipped 0\n": (9, 1, 0),
        }
        for texto, (corridos, fallidos, omitidos) in casos.items():
            with self.subTest(texto):
                self.assertEqual(verificar_dod.contar_tests(texto),
                                 {"corridos": corridos, "fallidos": fallidos, "omitidos": omitidos})
        self.assertIsNone(verificar_dod.contar_tests("listo, 3 passed el filtro"))


class TestLocks(Consumidor):
    """Candado comun a la maquina y respaldos del plan."""

    def test_lock_global_se_comparte_entre_repos_y_se_puede_consultar(self) -> None:
        casa = self.root.parent / "casa"
        casa.mkdir()
        otro = self.root.parent / "otro"
        otro.mkdir()
        with mock.patch.object(locks.Path, "home", return_value=casa), redirect_stdout(io.StringIO()) as out:
            base = ["--global", "--name", "pytest", "--root"]
            locks.main([*base, str(otro), "--status"])
            with locks.FileLock(casa, "pytest", owner="repo-a", cmd="pytest"):
                ocupado = locks.main([*base, str(otro), "--no-wait", "--run", "exit 0"])
                locks.main([*base, str(otro), "--status"])
        self.assertEqual(ocupado, 2)
        self.assertRegex(out.getvalue(), r"(?s)^LIBRE.*OCUPADO por repo-a")

    def test_respaldar_guarda_lo_anterior_sin_repetir_y_con_tope(self) -> None:
        plan = self.root / "docs/plan/plan_maestro.md"
        plan.parent.mkdir(parents=True)
        plan.write_text("v0", encoding="utf-8")
        primero = locks.respaldar(self.root, plan)
        self.assertEqual(locks.respaldar(self.root, plan), primero)
        reloj = iter(range(primero_ms := int(primero.stem) + 1, primero_ms + 100))
        with mock.patch.object(locks.time, "time_ns", side_effect=lambda: next(reloj) * 1_000_000):
            for i in range(1, 30):
                plan.write_text(f"v{i}", encoding="utf-8")
                locks.respaldar(self.root, plan)
        with mock.patch.object(locks, "_respaldar", side_effect=OSError("disco")), redirect_stderr(io.StringIO()):
            self.assertIsNone(locks.respaldar(self.root, plan))
        copias = sorted(primero.parent.glob("*.bak"))
        self.assertEqual(len(copias), locks.MAX_RESPALDOS)
        self.assertEqual(copias[-1].read_text(encoding="utf-8"), "v29")

    def test_nueva_fase_respalda_el_plan(self) -> None:
        plan = self.root / "docs/plan/plan_maestro.md"
        plan.parent.mkdir(parents=True)
        plan.write_text("# Plan original\n", encoding="utf-8")
        nueva_fase.append_phase_to_plan(plan, "### [ ] Fase 2 — Beta\n")
        copias = list((self.root / ".project-suite/respaldos").rglob("*.bak"))
        self.assertEqual([c.read_text(encoding="utf-8") for c in copias], ["# Plan original\n"])


class TestWorktrees(Consumidor):
    """Una worktree nace con el estado del repo y no se cierra si se pierde algo."""

    def abrir(self) -> Path:
        self.tablero()
        (self.root / ".project-suite").mkdir(exist_ok=True)
        (self.root / ".project-suite/mode").write_text("relajado", encoding="utf-8")
        (self.root / ".project-suite/reglas.md").write_text("- sin fecha\n", encoding="utf-8")
        (self.root / ".project-suite/config.json").write_text('{"worktreeRequiere": ["datos.dat"]}', encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            destino = tablero.crear_worktree(tablero.rutas(self.root, None), "F01")
        self.aviso = out.getvalue()
        return destino

    def cerrar(self, wt: Path, *extra: bool) -> tuple[int, str]:
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            code = tablero.cerrar_worktree(self.root, str(wt), *extra)
        return code, out.getvalue()

    def test_nace_con_modo_y_reglas_y_avisa_lo_que_falta(self) -> None:
        wt = self.abrir()
        self.assertEqual((wt / ".project-suite/mode").read_text(encoding="utf-8"), "relajado")
        self.assertTrue((wt / ".project-suite/reglas.md").is_file())
        self.assertIn("datos.dat", self.aviso)

    def test_limpia_se_cierra_y_conserva_la_rama(self) -> None:
        wt = self.abrir()
        rama = git(wt, "branch", "--show-current")
        # El tablero principal avanzo despues: la copia de la worktree no tiene nada propio.
        (self.root / "docs/task/fases/F01-alfa.md").write_text(FASE + "\nmas\n", encoding="utf-8")
        code, salida = self.cerrar(wt)
        self.assertEqual(code, 0, salida)
        self.assertFalse(wt.exists())
        self.assertIn(rama, git(self.root, "branch", "--list", rama))

    def test_no_se_cierra_con_trabajo_que_se_perderia(self) -> None:
        wt = self.abrir()
        casos = {
            "nuevo ñ.txt": "sin commitear",
            "docs/task/fases/F01-alfa.md": "ignorados",
            "docs/logs/log.md": "historial",
            ".project-suite/memory.db": "historial",
            ".project-suite/pendientes.md": "ignorados",
        }
        for rel, motivo in casos.items():
            with self.subTest(rel):
                previo = (wt / rel).read_bytes() if (wt / rel).is_file() else None
                (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                (wt / rel).write_text("solo aqui", encoding="utf-8")
                code, salida = self.cerrar(wt)
                self.assertEqual(code, 1)
                self.assertIn(motivo, salida)
                self.assertTrue((wt / rel).is_file())
                (wt / rel).unlink() if previo is None else (wt / rel).write_bytes(previo)

        (wt / "node_modules").mkdir()
        (wt / "node_modules/x.js").write_text("1", encoding="utf-8")
        (wt / "solo.dat").write_text("1", encoding="utf-8")
        self.assertEqual(self.cerrar(wt)[0], 1)
        (wt / "docs/logs/log.md").write_text("historia", encoding="utf-8")
        self.assertEqual(self.cerrar(wt, True)[0], 1)
        (wt / "docs/logs/log.md").unlink()
        self.assertEqual(self.cerrar(wt, True)[0], 0)

    def test_ciclo_completo_conserva_los_recibos(self) -> None:
        wt = self.abrir()
        recibos = self.root / tablero.RECIBOS
        recibos.parent.mkdir(parents=True)
        recibos.write_text('{"tarea_id": "previa"}\n', encoding="utf-8")
        fase = wt / "docs/task/fases/F01-alfa.md"
        fase.write_text(fase.read_text(encoding="utf-8").replace("[ ] Tarea", "[X] Tarea"), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(verificar_dod.main(["--root", str(wt), "--tarea", "1.1.1", "--skip-tests"]), 0)
            verificar_dod.main(["--root", str(wt), "--tarea", "1.1.2", "--skip-tests"])
        self.assertEqual(tablero.sincronizar(wt)[1], [])
        # El repo principal cambia su configuracion despues: no es trabajo de la worktree.
        (self.root / ".project-suite/config.json").write_text("{}", encoding="utf-8")
        (self.root / ".project-suite/reglas.md").write_text("- otra\n", encoding="utf-8")
        code, salida = self.cerrar(wt)
        self.assertEqual(code, 0, salida)
        ids = [json.loads(l)["tarea_id"] for l in recibos.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(ids, ["previa", "1.1.1", "1.1.2"])
        self.assertIn("[X] Tarea", (self.root / "docs/task/fases/F01-alfa.md").read_text(encoding="utf-8"))

    def test_no_se_cierra_con_commits_sueltos(self) -> None:
        wt = self.abrir()
        git(wt, "checkout", "-q", "--detach")
        git(wt, "commit", "-q", "--allow-empty", "-m", "suelto")
        code, salida = self.cerrar(wt)
        self.assertEqual(code, 1)
        self.assertIn("HEAD suelto", salida)

    def test_no_se_cierra_con_carpeta_enlazada_afuera(self) -> None:
        wt = self.abrir()
        ajena = self.root.parent / "ajena"
        ajena.mkdir()
        (ajena / "valioso.txt").write_text("1", encoding="utf-8")
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(wt / "node_modules"), str(ajena)],
                           check=True, capture_output=True)
        else:
            (wt / "node_modules").symlink_to(ajena, target_is_directory=True)
        code, salida = self.cerrar(wt, True)
        self.assertEqual(code, 1)
        self.assertIn("enlazadas", salida)
        self.assertTrue((ajena / "valioso.txt").is_file())

    def test_solo_cierra_worktrees_de_este_repo(self) -> None:
        self.assertEqual(self.cerrar(self.root)[0], 1)
        self.assertEqual(self.cerrar(self.root.parent)[0], 1)


class TestMemoria(Consumidor):
    """Una frase larga encuentra lo parecido, y lo dice."""

    def test_busqueda_relajada_solo_si_la_exacta_no_da_nada(self) -> None:
        db = self.root / "m.db"
        for titulo in ("candado de pytest", "colores del mapa"):
            memory_store.save_memory(self.root, kind="lesson", title=titulo, content=titulo, db_path=db)

        def buscar(q: str) -> list[dict]:
            return memory_store.search_memories(self.root, q, db_path=db, read_only=True)

        self.assertEqual([(r["title"], r["partial"]) for r in buscar("candado pytest")], [("candado de pytest", False)])
        parcial = buscar("como evito que dos sesiones choquen por el candado")
        self.assertEqual([(r["title"], r["partial"]) for r in parcial], [("candado de pytest", True)])
        self.assertIn("coincidencias parciales", memory_store.format_search_compact(parcial))
        self.assertEqual(buscar("inexistente rarisimo"), [])


class TestDoctor(Consumidor):
    """Diagnostica sin escribir; activa sin crear documentos."""

    def test_diagnostico_no_escribe_y_activar_es_minimo(self) -> None:
        (self.root / ".gitignore").unlink()
        antes = sorted(p.name for p in self.root.iterdir())
        self.assertIn("no esta activo", dict((t, d) for _, t, d in doctor.diagnosticar(self.root))["modo"])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), antes)

        doctor.activar(self.root, "relajado")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), sorted([*antes, ".project-suite"]))
        self.assertNotIn(".project-suite", git(self.root, "status", "--porcelain"))
        self.assertIn(("OK", "modo", "relajado"), doctor.diagnosticar(self.root))

        self.assertIn("ya estaba activo", doctor.activar(self.root, "estricto"))
        self.assertEqual((self.root / ".project-suite/mode").read_text(encoding="utf-8"), "relajado")

    def test_distingue_skills_identicas_de_distintas(self) -> None:
        for nombre, texto in (("caveman", None), ("bitacora", "otra cosa"), ("propia", "x")):
            destino = self.root / ".claude/skills" / nombre
            destino.mkdir(parents=True)
            original = ROOT / "skills" / nombre / "SKILL.md"
            (destino / "SKILL.md").write_text(texto or original.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(doctor._skills_duplicadas(self.root), (["caveman"], ["bitacora"]))


if __name__ == "__main__":
    unittest.main()
