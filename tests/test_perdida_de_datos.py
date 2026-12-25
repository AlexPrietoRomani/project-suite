#!/usr/bin/env python3
"""Casos en los que project-suite perdia datos o dejaba el repo bloqueado."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
for carpeta in (SCRIPTS_DIR, Path(__file__).resolve().parent):
    if str(carpeta) not in sys.path:
        sys.path.insert(0, str(carpeta))

import install_hooks  # noqa: E402
import locks  # noqa: E402
import memory_store  # noqa: E402
import tablero  # noqa: E402
from test_consumidor import Consumidor as _Consumidor, git  # noqa: E402

FASE = "## [ ] Fase {n} — {t}\n\n### [ ] SF{n}.1 — Uno\n\n#### [ ] T{n}.1.1 — Algo\n  - [ ] Paso 1\n"


class TestTablero(_Consumidor):
    def setUp(self) -> None:
        super().setUp()
        (self.root / "docs/task/fases").mkdir(parents=True)
        (self.root / "docs/plan").mkdir(parents=True)
        (self.root / "docs/plan/plan_maestro.md").write_text("# Plan\n", encoding="utf-8")
        (self.root / "docs/task/tareas.md").write_text(
            f"# Tareas\n\n{tablero.MARCA_INICIO}\n{tablero.MARCA_FIN}\n", encoding="utf-8")
        for n, t in ((1, "Alfa"), (2, "Beta")):
            (self.root / f"docs/task/fases/F0{n}-{t.lower()}.md").write_text(FASE.format(n=n, t=t), encoding="utf-8")
        self.r = tablero.rutas(self.root, None)
        tablero.escribir_indice(self.r)

    def abrir(self, fase: str) -> Path:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return tablero.crear_worktree(self.r, fase)

    def cerrar(self, wt: Path) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return tablero.cerrar_worktree(self.root, str(wt))

    def test_sync_de_dos_fases_conserva_el_indice_y_ambas_cierran(self) -> None:
        worktrees = [self.abrir("F01"), self.abrir("F02")]
        for wt in worktrees:
            fase = next((wt / "docs/task/fases").glob("F*.md"))
            fase.write_text(fase.read_text(encoding="utf-8").replace("[ ] Paso", "[X] Paso"), encoding="utf-8")
            tablero.escribir_indice(tablero.rutas(wt, None))
            self.assertEqual(tablero.sincronizar(wt)[1], [])
            self.assertTrue(tablero.verificar_indice(self.r))
        portada = (self.root / "docs/task/tareas.md").read_text(encoding="utf-8")
        self.assertIn("[X] [**F1 — Alfa**]", portada)
        self.assertIn("[X] [**F2 — Beta**]", portada)
        self.assertEqual([self.cerrar(wt) for wt in worktrees], [0, 0])

    def test_sync_lleva_lo_escrito_en_la_portada_fuera_del_indice(self) -> None:
        wt = self.abrir("F01")
        portada = wt / "docs/task/tareas.md"
        portada.write_text(portada.read_text(encoding="utf-8") + "\nNota nueva\n", encoding="utf-8")
        self.assertEqual(tablero.sincronizar(wt)[1], [])
        texto = (self.root / "docs/task/tareas.md").read_text(encoding="utf-8")
        self.assertIn("Nota nueva", texto)
        self.assertIn("F2 — Beta", texto)

    def test_si_git_no_puede_cerrar_se_conserva_project_suite(self) -> None:
        wt = self.abrir("F01")
        (wt / ".project-suite").mkdir(exist_ok=True)
        (wt / ".project-suite/mode").write_text("estricto", encoding="utf-8")
        git(self.root, "worktree", "lock", str(wt))
        self.assertEqual(self.cerrar(wt), 1)
        self.assertEqual((wt / ".project-suite/mode").read_text(encoding="utf-8"), "estricto")
        git(self.root, "worktree", "unlock", str(wt))
        self.assertEqual(self.cerrar(wt), 0)
        self.assertEqual(list(wt.parent.glob("*project-suite")) + list(wt.parent.glob(".*project-suite")), [])

    def test_el_registro_de_origen_no_aparece_en_git_status(self) -> None:
        wt = self.abrir("F01")
        self.assertTrue((wt / tablero.ORIGEN).is_file())
        self.assertNotIn(tablero.ORIGEN, git(wt, "status", "--porcelain"))

    def test_un_bloque_de_codigo_no_esconde_tareas_pendientes(self) -> None:
        for bloque in ("```python x.py```", "```python\nx = 1"):
            with self.subTest(bloque):
                texto = tablero.parse_and_rollup_texto(
                    "## [ ] Fase 1 — A\n\n### [ ] SF1.1 — B\n\n#### [X] T1.1.1 — C\n  - [X] a\n\n"
                    f"{bloque}\n\n#### [ ] T1.1.2 — D\n  - [ ] b\n")
                self.assertIn("## [/] Fase 1", texto)

    def test_next_y_validar_deps_ven_lo_que_sigue_a_un_bloque_en_linea(self) -> None:
        (self.root / "docs/task/fases/F01-alfa.md").write_text(
            "## [ ] Fase 1 — A\n\n### [ ] SF1.1 — B\n\n#### [X] T1.1.1 — C\n\n```python x.py```\n\n"
            "#### [ ] T1.1.2 — D\n- **Depende de:** T9.9.9\n", encoding="utf-8")
        tareas = tablero.cargar_grafo_tablero(self.r)["tareas"]
        self.assertEqual(tareas["T1.1.2"]["deps"], ["T9.9.9"])
        archivo = tablero.agregar_nota_tarea(self.r, "T1.1.2", "una nota")
        self.assertIn("una nota", archivo.read_text(encoding="utf-8"))

    def test_un_estado_apartado_viejo_no_impide_cerrar(self) -> None:
        wt = self.abrir("F01")
        (wt / ".project-suite").mkdir(exist_ok=True)
        viejo = wt.parent / f".{wt.name}.project-suite"
        viejo.mkdir()
        (viejo / "x").write_text("x", encoding="utf-8")
        self.assertEqual(self.cerrar(wt), 0)

    def test_no_toca_los_ejemplos_en_bloques_de_codigo(self) -> None:
        ejemplo = "```md\n### [ ] SF9.9 — Ejemplo\n#### [X] T9.9.9 — Ejemplo\n```\n"
        nuevo = tablero.parse_and_rollup_texto(FASE.format(n=1, t="Alfa") + "\n" + ejemplo)
        self.assertIn(ejemplo, nuevo)
        self.assertEqual(nuevo.count("SF9.9"), 1)


class TestLocks(_Consumidor):
    def lock(self, **kw) -> locks.FileLock:
        return locks.FileLock(self.root, "x", timeout_s=kw.pop("timeout_s", 0), **kw)

    def escribir(self, info: dict) -> Path:
        ruta = self.lock().lock_path
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(info), encoding="utf-8")
        return ruta

    def test_reintenta_borrar_si_otro_lo_tiene_abierto(self) -> None:
        lock = self.lock().acquire()
        real, fallos = Path.unlink, iter([PermissionError("abierto")] * 3)

        def unlink(ruta: Path, *a, **kw) -> None:
            fallo = next(fallos, None) if ruta == lock.lock_path else None
            if fallo:
                raise fallo
            real(ruta, *a, **kw)

        with mock.patch.object(Path, "unlink", unlink):
            lock.release()
        self.assertFalse(lock.lock_path.exists())

    def test_pid_reutilizado_no_bloquea(self) -> None:
        self.assertTrue(locks.inicio_de_proceso(os.getpid()))
        self.escribir({"pid": os.getpid(), "inicio": "otro-proceso", "token": "viejo"})
        with self.lock():
            pass

    def test_no_borra_el_lock_que_tomo_otro(self) -> None:
        lock = self.lock().acquire()
        ruta = self.escribir({"pid": os.getpid(), "token": "ajeno"})
        lock.release()
        self.assertTrue(ruta.exists())

    def test_limpieza_en_curso_de_otro_proceso_no_se_repite(self) -> None:
        """A decide que el lock es huerfano; B lo limpia y lo toma: A no debe borrar el de B."""
        ruta = self.escribir({"pid": 0})
        ruta.with_name(ruta.name + ".limpieza").touch()
        self.assertFalse(self.lock()._try_cleanup_orphan())
        self.assertTrue(ruta.exists())

    def test_cuatro_procesos_no_se_quedan_esperando(self) -> None:
        codigo = (f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); import locks\n"
                  f"for _ in range(25):\n    with locks.FileLock({str(self.root)!r}, 'x', timeout_s=30, poll_s=0.01): pass\n")
        procesos = [subprocess.Popen([sys.executable, "-c", codigo], stderr=subprocess.PIPE) for _ in range(4)]
        self.assertEqual([(p.communicate(timeout=60)[1], p.returncode) for p in procesos], [(b"", 0)] * 4)


class TestInstallHooks(_Consumidor):
    def commit(self, cwd: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
             "commit", "--allow-empty", "-m", "x"],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_repo_sin_scripts_puede_commitear_y_sigue_protegido(self) -> None:
        self.assertTrue(install_hooks.install_git_hooks(self.root)["success"])
        res = self.commit(self.root)
        self.assertEqual(res.returncode, 0, res.stderr)
        (self.root / "a.txt").write_text("ghp_" + "x" * 36, encoding="utf-8")
        git(self.root, "add", "a.txt")
        self.assertNotEqual(self.commit(self.root).returncode, 0)

    def test_si_el_plugin_se_movio_avisa_y_no_bloquea(self) -> None:
        with mock.patch.object(install_hooks, "__file__", str(self.root / "ya-no-existe.py")):
            install_hooks.install_git_hooks(self.root)
        res = self.commit(self.root)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NO corrio", res.stderr)

    def test_check_no_da_por_instalado_un_hook_que_ya_no_protege(self) -> None:
        install_hooks.install_git_hooks(self.root)
        self.assertTrue(install_hooks.check_hooks_installed(self.root)["installed"])
        hook = install_hooks.carpeta_de_hooks(self.root) / "pre-commit"
        hook.write_text(hook.read_text(encoding="utf-8").replace("/scripts/install_hooks.py", "/otra/install_hooks.py"),
                        encoding="utf-8")
        self.assertFalse(install_hooks.check_hooks_installed(self.root)["installed"])

    def test_sin_python_avisa_y_no_bloquea(self) -> None:
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no hay sh")
        guion = install_hooks._script_de_hook("--run-pre-commit").replace(Path(sys.executable).as_posix(), "/no/python")
        res = subprocess.run([sh, "-c", guion], cwd=self.root, env={**os.environ, "PATH": ""},
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NO corrio", res.stderr)

    def test_instala_desde_una_worktree(self) -> None:
        wt = self.root / "wt"
        git(self.root, "worktree", "add", "-q", str(wt))
        self.assertTrue(install_hooks.install_git_hooks(wt)["success"])
        self.assertTrue(install_hooks.check_hooks_installed(self.root)["installed"])

    def test_con_hooks_path_no_dice_que_quedo_instalado(self) -> None:
        install_hooks.install_git_hooks(self.root)
        git(self.root, "config", "core.hooksPath", ".husky")
        self.assertFalse(install_hooks.check_hooks_installed(self.root)["installed"])
        res = install_hooks.install_git_hooks(self.root)
        self.assertFalse(res["success"])
        self.assertIn("core.hooksPath", res["errors"][0])


class TestMemoria(_Consumidor):
    def setUp(self) -> None:
        super().setUp()
        self.bases = {"local_db_path": self.root / "l.db", "global_db_path": self.root / "g.db"}
        (self.root / "guia.md").write_text("x", encoding="utf-8")
        (self.root / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")

    def guardar(self, titulo: str, scope: str = "local", **kw) -> dict:
        return memory_store.save_memory(self.root, title=titulo, body=titulo, scope=scope, **self.bases, **kw)

    def podar(self, **kw) -> int:
        return memory_store.prune_memories(self.root, scope="local", graph_db_path=self.root / "grafo.db",
                                           **self.bases, **kw)["marked_stale"]

    def buscar(self, texto: str, scope: str = "local") -> list[dict]:
        return memory_store.search_memories(self.root, texto, scope=scope, read_only=True, **self.bases)

    def test_no_marca_obsoleto_lo_anclado_a_un_archivo_que_el_grafo_no_indexa(self) -> None:
        self.guardar("guia viva", file_path="guia.md")
        self.guardar("simbolo vivo", symbol_name="f")
        self.assertEqual(self.podar(dry_run=True), 0)  # sin grafo todavia
        self.assertEqual(self.podar(), 0)

    def test_volver_a_guardar_una_obsoleta_la_muestra_otra_vez(self) -> None:
        self.guardar("leccion", file_path="a.py")
        (self.root / "a.py").unlink()
        self.assertEqual(self.podar(), 1)
        self.assertEqual(self.buscar("leccion"), [])
        self.guardar("leccion", file_path="guia.md")
        self.assertEqual(len(self.buscar("leccion")), 1)
        self.assertEqual(self.podar(), 0)

    def test_ids_distinguen_local_y_global(self) -> None:
        self.guardar("memoria uno", "local")
        self.guardar("memoria dos", "global")
        self.assertEqual({r["ref"] for r in self.buscar("memoria", "both")}, {"L1", "G1"})
        detalle = memory_store.get_memory_details(["G1"], root=self.root, **self.bases)
        self.assertEqual([d["title"] for d in detalle], ["memoria dos"])


if __name__ == "__main__":
    unittest.main()
