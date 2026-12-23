#!/usr/bin/env python3
"""Pruebas unitarias y de simulacion de usuario para scripts/code_graph.py."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import code_graph  # noqa: E402


def _write(path: Path, content: str) -> None:
    """Crea un archivo de prueba creando sus directorios padre."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _bump_mtime(path: Path) -> None:
    """Fuerza un `mtime_ns` posterior para que la sincronizacion detecte el cambio."""
    stat_result = path.stat()
    os.utime(path, ns=(stat_result.st_atime_ns, stat_result.st_mtime_ns + 1_000_000_000))


def _make_python_repo(repo: Path) -> None:
    """Crea un repo Python minimo: a.py llama a b.bar y hereda de b.Base."""
    _write(
        repo / "b.py",
        "class Base:\n"
        "    pass\n\n\n"
        "def bar(value):\n"
        "    return value + 1\n",
    )
    _write(
        repo / "a.py",
        "from b import bar, Base\n\n\n"
        "class Worker(Base):\n"
        "    def run(self):\n"
        "        return bar(1)\n\n\n"
        "def main():\n"
        "    return Worker().run()\n",
    )


def _db_rows(db_path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    """Lee filas crudas de la base del grafo para aserciones de esquema/datos."""
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


class TestPathsAndSchema(unittest.TestCase):
    """Valida `resolve_repo_id`, scopes y el esquema SQLite."""

    def test_resolve_repo_id_y_scopes(self) -> None:
        """Cada scope resuelve su ruta y el repo_id es estable entre llamadas."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir) / "mi_repo"
            repo.mkdir()
            repo_id = code_graph.resolve_repo_id(repo)
            self.assertTrue(repo_id.startswith("mi_repo-"))
            self.assertEqual(len(repo_id.rsplit("-", 1)[1]), 8)
            self.assertEqual(repo_id, code_graph.resolve_repo_id(repo))

            self.assertEqual(
                code_graph.resolve_graph_db_path(repo),
                repo / ".project-suite" / "codegraph.db",
            )
            with mock.patch.object(Path, "home", return_value=Path(tmp_dir) / "home"):
                self.assertEqual(
                    code_graph.resolve_graph_db_path(repo, scope="global"),
                    Path(tmp_dir) / "home" / ".project-suite" / "graphs" / f"{repo_id}.db",
                )

    def test_esquema_pragmas_e_indices(self) -> None:
        """La base local usa WAL, claves foraneas, indices y FTS5 sobre nodos."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            db_path = repo / ".project-suite" / "codegraph.db"
            self.assertTrue(db_path.is_file())

            conn = sqlite3.connect(str(db_path))
            try:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                    )
                }
                indexes = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'index'"
                    )
                }
                fts_hits = conn.execute(
                    "SELECT name FROM nodes_fts WHERE nodes_fts MATCH 'bar'"
                ).fetchall()
            finally:
                conn.close()
            self.assertEqual(mode.lower(), "wal")
            self.assertTrue({"files", "nodes", "edges", "nodes_fts"} <= tables)
            self.assertTrue(
                {
                    "idx_nodes_file_path",
                    "idx_nodes_name",
                    "idx_nodes_qualname",
                    "idx_edges_src_id",
                    "idx_edges_dst_name",
                    "idx_edges_dst_id",
                    "idx_edges_src_file",
                }
                <= indexes
            )
            self.assertTrue(fts_hits)

    def test_migrates_legacy_edge_and_fts_schema(self) -> None:
        """Migra la columna de arista y reconstruye FTS con docstrings."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            db = Path(tmp_dir) / "legacy.db"
            conn = sqlite3.connect(db)
            conn.executescript(
                "CREATE TABLE files(path TEXT PRIMARY KEY, lang TEXT, mtime_ns INTEGER, size INTEGER, sha256 TEXT);"
                "CREATE TABLE nodes(id INTEGER PRIMARY KEY, file_path TEXT, name TEXT, qualname TEXT, kind TEXT, line_start INTEGER, line_end INTEGER, signature TEXT);"
                "CREATE TABLE edges(id INTEGER PRIMARY KEY, src_id INTEGER, src_file TEXT, dst_name TEXT, dst_id INTEGER, kind TEXT, line INTEGER);"
                "CREATE VIRTUAL TABLE nodes_fts USING fts5(name, qualname, file_path, signature);"
            )
            conn.close()
            migrated = code_graph._connect(db)
            try:
                self.assertIn("via", {row[1] for row in migrated.execute("PRAGMA table_info(edges)")})
                self.assertIn("docstring", {row[1] for row in migrated.execute("PRAGMA table_info(nodes_fts)")})
            finally:
                migrated.close()


class TestIncrementalSync(unittest.TestCase):
    """Valida la sincronizacion incremental (skip/touch/edit/delete)."""

    def test_segunda_corrida_salta_todo(self) -> None:
        """Sin cambios, la segunda corrida omite todos los archivos."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            first = code_graph.sync_graph(repo)
            self.assertEqual(first["indexed_files"], 2)
            self.assertEqual(first["skipped_files"], 0)

            second = code_graph.sync_graph(repo)
            self.assertEqual(second["indexed_files"], 0)
            self.assertEqual(second["skipped_files"], 2)
            self.assertEqual(second["deleted_files"], 0)

    def test_editar_un_archivo_reindexa_solo_ese(self) -> None:
        """Editar un archivo reindexa solo ese; el resto se omite."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            _write(
                repo / "a.py",
                "from b import bar\n\n\n"
                "def extra():\n"
                "    return bar(2)\n",
            )
            _bump_mtime(repo / "a.py")
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["indexed_files"], 1)
            self.assertEqual(stats["skipped_files"], 1)
            names = {row[0] for row in _db_rows(_db_path(repo), "SELECT name FROM nodes")}
            self.assertIn("extra", names)
            self.assertNotIn("Worker", names)

    def test_touch_sin_cambio_de_contenido_solo_actualiza_stat(self) -> None:
        """Si el hash no cambio, solo se actualizan mtime/size (sin re-parsear)."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            target = repo / "a.py"
            original = target.read_text(encoding="utf-8")
            _write(target, original)
            _bump_mtime(target)
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["indexed_files"], 0)
            self.assertEqual(stats["updated_files"], 1)

    def test_borrar_archivo_elimina_en_cascada(self) -> None:
        """Borrar un archivo elimina su fila, nodos y aristas en cascada."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            (repo / "b.py").unlink()
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["deleted_files"], 1)
            db_path = _db_path(repo)
            self.assertEqual(
                _db_rows(db_path, "SELECT COUNT(*) FROM nodes WHERE file_path = 'b.py'"),
                [(0,)],
            )
            self.assertEqual(
                _db_rows(db_path, "SELECT COUNT(*) FROM edges WHERE src_file = 'b.py'"),
                [(0,)],
            )
            remaining = {row[0] for row in _db_rows(db_path, "SELECT name FROM nodes")}
            self.assertNotIn("bar", remaining)

    def test_syntax_error_no_aborta_la_indexacion(self) -> None:
        """Un archivo con SyntaxError se tolera y el resto se indexa igual."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "roto.py", "def roto(:\n    pass\n")
            _write(repo / "bien.py", "def bien():\n    return 1\n")
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["error_files"], 1)
            self.assertTrue(stats["errors"])
            names = {row[0] for row in _db_rows(_db_path(repo), "SELECT name FROM nodes")}
            self.assertIn("bien", names)

    def test_ignora_directorios_pesados(self) -> None:
        """Los directorios ignorados no entran al indice."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "ok.py", "def ok():\n    return 1\n")
            _write(repo / "node_modules" / "x.js", "function oculto() {}\n")
            _write(repo / ".git" / "y.py", "def oculto_py():\n    pass\n")
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["indexed_files"], 1)

    def test_sync_file_reindexa_un_archivo_y_refresca_callers(self) -> None:
        """El grafo vivo expone enseguida al caller agregado por sync_file."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "target.py", "def target():\n    return 1\n")
            _write(repo / "caller.py", "from target import target\n\ndef caller():\n    return target()\n")
            code_graph.sync_graph(repo)
            _write(
                repo / "caller.py",
                "from target import target\n\n"
                "def caller():\n    return target()\n\n"
                "def fresh_caller():\n    return target()\n",
            )
            stats = code_graph.sync_file(repo, "caller.py")
            self.assertEqual(stats["indexed_files"], 1)
            names = {
                row["name"]
                for row in code_graph.query_callers(
                    repo, "target", depth=1, db_path=_db_path(repo)
                )
            }
            self.assertIn("fresh_caller", names)

    def test_sync_file_resolucion_acotada_sin_resolve_all_edges(self) -> None:
        """sync_file no usa _resolve_all_edges y refresca salientes y entrantes."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "b.py", "def helper():\n    return 1\n")
            _write(repo / "a.py", "def usuario(x):\n    return x.helper()\n")
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            def edge(src_file: str, dst_name: str) -> tuple:
                """(dst_id, ambiguous, archivo destino) de una arista CALLS."""
                rows = _db_rows(
                    db_path,
                    "SELECT e.dst_id, e.ambiguous, n.file_path FROM edges e"
                    " LEFT JOIN nodes n ON n.id = e.dst_id"
                    " WHERE e.kind = 'CALLS' AND e.src_file = ? AND e.dst_name = ?"
                    " ORDER BY e.id",
                    (src_file, dst_name),
                )
                self.assertEqual(len(rows), 1)
                return rows[0]

            self.assertEqual(edge("a.py", "helper")[1:], (0, "b.py"))
            with mock.patch.object(code_graph, "_resolve_all_edges") as resolve_all:
                # Renombrar helper -> renamed en b.py: la entrante de a.py se suelta.
                _write(repo / "b.py", "def renamed():\n    return 1\n")
                code_graph.sync_file(repo, "b.py")
                resolve_all.assert_not_called()
                self.assertIsNone(edge("a.py", "helper")[0])

                # Reanadir helper en b.py con saliente a renamed: ambas se enlazan.
                _write(
                    repo / "b.py",
                    "def renamed():\n    return 1\n\n\n"
                    "def helper():\n    return renamed()\n",
                )
                code_graph.sync_file(repo, "b.py")
                resolve_all.assert_not_called()
                self.assertEqual(edge("a.py", "helper")[1:], (0, "b.py"))
                self.assertEqual(edge("b.py", "renamed")[1:], (0, "b.py"))

                # Duplicar helper en c.py: la entrante de a.py pasa a ambigua.
                _write(repo / "c.py", "def helper():\n    return 2\n")
                code_graph.sync_file(repo, "c.py")
                resolve_all.assert_not_called()
                dst_id, ambiguous, _ = edge("a.py", "helper")
                self.assertIsNone(dst_id)
                self.assertEqual(ambiguous, 1)

    def test_sync_file_elimina_archivo_borrado_o_ignorado(self) -> None:
        """La actualización puntual limpia filas cuando el archivo desaparece o se ignora."""
        import subprocess

        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            target = repo / "target.py"
            _write(target, "def target():\n    return 1\n")
            code_graph.sync_graph(repo)
            target.unlink()
            self.assertEqual(code_graph.sync_file(repo, target)["deleted_files"], 1)
            _write(repo / "ignored.py", "def ignored():\n    return 1\n")
            code_graph.sync_file(repo, "ignored.py")
            _write(repo / ".gitignore", "ignored.py\n")
            self.assertEqual(code_graph.sync_file(repo, "ignored.py")["deleted_files"], 1)

    def test_sync_graph_guarda_head_y_sync_if_head_changed(self) -> None:
        """El metadato last_head detecta un commit nuevo y sincroniza el grafo."""
        import subprocess

        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            source = repo / "source.py"
            _write(source, "def old_symbol():\n    return 1\n")
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "source.py"], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "initial"],
                check=True,
            )
            db_path = _db_path(repo)
            code_graph.sync_graph(repo)
            head = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True, capture_output=True, text=True,
            ).stdout.strip()
            self.assertEqual(_db_rows(db_path, "SELECT value FROM meta WHERE key='last_head'"), [(head,)])
            _write(source, "def new_symbol():\n    return 2\n")
            subprocess.run(["git", "-C", str(repo), "add", "source.py"], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "update"],
                check=True,
            )
            changed = code_graph.sync_if_head_changed(repo, db_path=db_path)
            self.assertIsNotNone(changed)
            names = {row[0] for row in _db_rows(db_path, "SELECT name FROM nodes")}
            self.assertIn("new_symbol", names)
            self.assertNotIn("old_symbol", names)


def _db_path(repo: Path) -> Path:
    """Ruta de la base local de un repo de prueba."""
    return repo / ".project-suite" / "codegraph.db"


class TestGitAwareWalk(unittest.TestCase):
    """Dentro de un repo git solo se indexa lo que git conoce."""

    def _git(self, repo: Path, *args: str) -> None:
        """Ejecuta git en `repo` con identidad local fija."""
        import subprocess

        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
            capture_output=True,
        )

    def _make_repo(self, repo: Path) -> None:
        """Repo con un .py versionado, una carpeta ignorada y una worktree anidada."""
        self._git(repo, "init", "-q")
        _write(repo / ".gitignore", "datos/\n")
        _write(repo / "ok.py", "def ok():\n    return 1\n")
        _write(repo / "datos" / "pesado.py", "def pesado():\n    return 2\n")
        _write(repo / ".claude" / "worktrees" / "x" / "copia.py", "def copia():\n    return 3\n")
        self._git(repo, "add", ".gitignore", "ok.py")

    def _indexed(self, repo: Path) -> set[str]:
        """Rutas indexadas en la base del repo."""
        return {row[0] for row in _db_rows(_db_path(repo), "SELECT path FROM files")}

    def test_indexa_versionados_y_omite_ignorados_y_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            code_graph.sync_graph(repo)
            self.assertEqual(self._indexed(repo), {"ok.py"})

    def test_archivo_nuevo_sin_ignorar_se_indexa(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            _write(repo / "nuevo.py", "def nuevo():\n    return 4\n")
            code_graph.sync_graph(repo)
            self.assertEqual(self._indexed(repo), {"ok.py", "nuevo.py"})

    def test_archivo_que_deja_de_listarse_se_borra_del_indice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            _write(repo / "nuevo.py", "def nuevo():\n    return 4\n")
            code_graph.sync_graph(repo)
            self.assertIn("nuevo.py", self._indexed(repo))
            _write(repo / ".gitignore", "datos/\nnuevo.py\n")
            stats = code_graph.sync_graph(repo)
            self.assertEqual(self._indexed(repo), {"ok.py"})
            self.assertEqual(stats["deleted_files"], 1)

    def test_fuera_de_git_cae_al_recorrido_de_disco(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "ok.py", "def ok():\n    return 1\n")
            _write(repo / "datos" / "otro.py", "def otro():\n    return 2\n")
            self.assertIsNone(code_graph._git_listed_files(repo.resolve()))
            code_graph.sync_graph(repo)
            self.assertEqual(self._indexed(repo), {"ok.py", "datos/otro.py"})

    def test_omite_worktrees_git_y_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            _write(repo / ".worktrees" / "x.py", "def x(): pass\n")
            _write(repo / ".codex" / "worktrees" / "x.py", "def x(): pass\n")
            self.assertEqual({p.relative_to(repo).as_posix() for p in code_graph._collect_files(repo)}, {"ok.py"})
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(repo / "ok.py", "x = 1\n")
            _write(repo / ".worktrees" / "x.py", "x = 1\n")
            _write(repo / ".codex" / "worktrees" / "x.py", "x = 1\n")
            self.assertEqual({p.relative_to(repo).as_posix() for p in code_graph._collect_files(repo)}, {"ok.py"})


class TestPythonExtraction(unittest.TestCase):
    """Valida la extraccion Python con `ast` (nodos, aristas, resolucion dst_id)."""

    def test_nodos_y_aristas_python(self) -> None:
        """Clases/herencia/decoradores/imports/llamadas quedan en el grafo."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "mod.py",
                "import os\n"
                "from util import helper\n\n\n"
                "@decorate_me\n"
                "class Service(Base):\n"
                "    def run(self, x):\n"
                "        return helper(x)\n\n\n"
                "def top():\n"
                "    return helper(1)\n",
            )
            _write(repo / "util.py", "def helper(v):\n    return v\n")
            _write(repo / "base.py", "class Base:\n    pass\n")
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            kinds = {
                (row[0], row[1])
                for row in _db_rows(db_path, "SELECT kind, name FROM nodes")
            }
            self.assertIn(("class", "Service"), kinds)
            self.assertIn(("method", "run"), kinds)
            self.assertIn(("function", "top"), kinds)
            self.assertIn(("function", "helper"), kinds)

            edge_kinds = {
                row[0] for row in _db_rows(db_path, "SELECT DISTINCT kind FROM edges")
            }
            self.assertTrue({"IMPORTS", "CALLS", "INHERITS", "DECORATES"} <= edge_kinds)

            inherits = _db_rows(
                db_path,
                "SELECT dst_name FROM edges WHERE kind = 'INHERITS'",
            )
            self.assertEqual(inherits, [("Base",)])
            decorates = _db_rows(
                db_path,
                "SELECT dst_name FROM edges WHERE kind = 'DECORATES'",
            )
            self.assertEqual(decorates, [("decorate_me",)])

            # dst_id resuelto: la llamada a helper apunta al nodo helper.
            resolved = _db_rows(
                db_path,
                "SELECT COUNT(*) FROM edges e JOIN nodes n ON n.id = e.dst_id"
                " WHERE e.kind = 'CALLS' AND e.dst_name = 'helper' AND n.name = 'helper'",
            )
            self.assertEqual(resolved, [(2,)])

            signature = _db_rows(
                db_path,
                "SELECT signature FROM nodes WHERE name = 'run'",
            )[0][0]
            self.assertIn("self, x", signature)
            bounds = _db_rows(
                db_path,
                "SELECT line_start, line_end FROM nodes WHERE name = 'run'",
            )[0]
            self.assertLessEqual(bounds[0], bounds[1])


class TestRegexExtraction(unittest.TestCase):
    """Valida la extraccion JS/TS/Rust/R/SQL/Astro con limpieza de comentarios."""

    def test_js_calls_imports_herencia_sin_falsos_positivos(self) -> None:
        """JS extrae extends/import/calls; comentarios y strings no disparan falsos."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "app.ts",
                "import { util } from './util';\n"
                "// const fantasma = util(99);\n"
                "const texto = \"util(42)\";\n\n"
                "export class App extends Base {\n"
                "  start() {\n"
                "    return util(texto);\n"
                "  }\n"
                "}\n\n"
                "export function main() {\n"
                "  const app = new App();\n"
                "  return app.start();\n"
                "}\n",
            )
            _write(repo / "util.ts", "export function util(v: string) { return v; }\n")
            _write(repo / "base.ts", "export class Base {}\n")
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            kinds = {
                (row[0], row[1])
                for row in _db_rows(db_path, "SELECT kind, name FROM nodes")
            }
            self.assertIn(("class", "App"), kinds)
            self.assertIn(("function", "util"), kinds)
            self.assertIn(("method", "start"), kinds)
            self.assertNotIn(("variable", "fantasma"), kinds)

            edge_kinds = {
                row[0] for row in _db_rows(db_path, "SELECT DISTINCT kind FROM edges")
            }
            self.assertTrue({"IMPORTS", "CALLS", "INHERITS"} <= edge_kinds)
            self.assertEqual(
                _db_rows(db_path, "SELECT dst_name FROM edges WHERE kind = 'INHERITS'"),
                [("Base",)],
            )
            callers = code_graph.query_callers(repo, "util", depth=1)
            self.assertEqual({row["name"] for row in callers}, {"start"})

    def test_sql_tablas_y_referencias(self) -> None:
        """SQL extrae tablas creadas y aristas REFERENCES/TABLE."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "schema.sql",
                "-- comentario con create table falsa (x int)\n"
                "CREATE TABLE autores (id INTEGER PRIMARY KEY);\n"
                "CREATE TABLE libros (\n"
                "  id INTEGER PRIMARY KEY,\n"
                "  autor_id INTEGER REFERENCES autores(id)\n"
                ");\n"
                "SELECT * FROM libros;\n",
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)
            kinds = {
                (row[0], row[1])
                for row in _db_rows(db_path, "SELECT kind, name FROM nodes")
            }
            self.assertIn(("table", "autores"), kinds)
            self.assertIn(("table", "libros"), kinds)
            self.assertEqual(
                _db_rows(
                    db_path,
                    "SELECT dst_name FROM edges WHERE kind = 'REFERENCES'",
                ),
                [("autores",)],
            )
            table_edges = _db_rows(
                db_path, "SELECT dst_name FROM edges WHERE kind = 'TABLE'"
            )
            self.assertIn(("libros",), table_edges)

    def test_rust_y_r(self) -> None:
        """Rust y R extraen simbolos, imports y llamadas basicas."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "main.rs",
                "use std::fmt;\n\n"
                "pub fn principal() {\n"
                "    helper();\n"
                "}\n\n"
                "fn helper() {}\n",
            )
            _write(
                repo / "script.R",
                "library(dplyr)\n"
                "mi_funcion <- function(x) {\n"
                "  otra(x)\n"
                "}\n"
                "otra <- function(x) x + 1\n",
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)
            names = {row[0] for row in _db_rows(db_path, "SELECT name FROM nodes")}
            self.assertTrue({"principal", "helper", "mi_funcion", "otra"} <= names)
            imports = {
                row[0]
                for row in _db_rows(
                    db_path, "SELECT dst_name FROM edges WHERE kind = 'IMPORTS'"
                )
            }
            self.assertTrue(any("std::fmt" in item for item in imports))
            self.assertIn("dplyr", imports)


class TestQueries(unittest.TestCase):
    """Valida callers/callees/impact/dead-code/path/neighborhood/anchors."""

    def test_callers_callees_y_transitividad(self) -> None:
        """La recursion respeta la profundidad en ambas direcciones."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            direct = code_graph.query_callers(repo, "bar", depth=1)
            self.assertEqual({row["name"] for row in direct}, {"run"})
            self.assertEqual(direct[0]["hop"], 1)

            deep = code_graph.query_callers(repo, "bar", depth=2)
            self.assertEqual({row["name"] for row in deep}, {"run", "main"})
            hops = {row["name"]: row["hop"] for row in deep}
            self.assertEqual(hops["main"], 2)

            callees = code_graph.query_callees(repo, "main", depth=2)
            # main instancia Worker (hop 1) y llama a run; de ahi bar y Base (hop 2).
            self.assertEqual(
                {row["name"] for row in callees}, {"run", "Worker", "bar", "Base"}
            )
            missing = code_graph.query_callers(repo, "inexistente")
            self.assertEqual(missing, [])

    def test_fixture_parity_callers_and_find(self) -> None:
        """Compara los callers de AC1 y busca por nombre y docstring."""
        fixture = ROOT / "tests" / "fixtures" / "paridad_codegraph"
        with tempfile.TemporaryDirectory() as tmp_dir:
            db = Path(tmp_dir) / "fixture.db"
            code_graph.sync_graph(fixture, db_path=db)
            # Golden AC1 written by hand: target -> exact direct callers + edge metadata.
            expected = {
                "formatPrice": {
                    ("renderOrder", "orders.ts", "CALLS", ""),
                    ("OrdersPage", "OrderCard.astro", "CALLS", ""),
                },
                "normalizeItem": {
                    ("formatPrice", "types.ts", "CALLS", ""),
                    ("formatForReceipt", "types.ts", "CALLS", ""),
                    ("formatForEmail", "types.ts", "CALLS", ""),
                },
                "OrderRecord": {
                    ("formatPrice", "types.ts", "USES_TYPE", ""),
                    ("formatForReceipt", "types.ts", "USES_TYPE", ""),
                    ("formatForEmail", "types.ts", "USES_TYPE", ""),
                    ("handleItem", "types.ts", "USES_TYPE", ""),
                    ("processItems", "types.ts", "USES_TYPE", ""),
                    ("renderOrder", "orders.ts", "USES_TYPE", ""),
                },
                "CurrencyCode": {
                    ("OrderRecord", "types.ts", "USES_TYPE", ""),
                    ("currencyLabel", "types.ts", "USES_TYPE", ""),
                },
                "handleItem": {("processItems", "types.ts", "CALLS", "callback")},
                "OrderCard": {("OrdersPage", "OrderCard.astro", "RENDERS", "")},
                "classify_order": {("test_classify_order", "test_pricing.py", "CALLS", "")},
            }
            actual = {}
            for symbol in expected:
                actual[symbol] = {
                    (row["name"], row["file_path"], row["edge_kind"], row.get("via", ""))
                    for row in code_graph.query_callers(fixture, symbol, depth=1, db_path=db)
                }
            self.assertEqual(actual, expected)

            by_name = code_graph.query_find(fixture, "normalizeItem", db_path=db)
            self.assertEqual(by_name["results"][0]["name"], "normalizeItem")
            by_doc = code_graph.query_find(fixture, "tarifa de envío", db_path=db)
            self.assertEqual(by_doc["results"][0]["name"], "classify_order")
            self.assertIn("Clasifica un pedido", by_doc["results"][0]["code"])
            by_identifiers = code_graph.query_find(
                fixture, identifiers=["normalize", "formatPrice"], limit=3, db_path=db
            )
            self.assertEqual(
                [row["name"] for row in by_identifiers["results"]],
                ["formatPrice", "normalizeItem"],
            )

    def test_find_identificador_unico_sin_ruido_subtoken(self) -> None:
        """`normalizeItem` rankea primero y excluye matches solo por el sub-token `item`."""
        fixture = ROOT / "tests" / "fixtures" / "paridad_codegraph"
        with tempfile.TemporaryDirectory() as tmp_dir:
            db = Path(tmp_dir) / "fixture.db"
            code_graph.sync_graph(fixture, db_path=db)
            by_name = code_graph.query_find(fixture, "normalizeItem", db_path=db)
            names = [row["name"] for row in by_name["results"]]
            self.assertEqual(names[0], "normalizeItem")
            self.assertNotIn("handleItem", names)
            self.assertNotIn("processItems", names)
            # La busqueda por palabra de docstring (termino unico) sigue intacta.
            by_doc_word = code_graph.query_find(fixture, "Clasifica", db_path=db)
            self.assertIn(
                "classify_order",
                [row["name"] for row in by_doc_word["results"]],
            )

    def test_callback_mutation_breaks_ac1(self) -> None:
        """Comprueba que quitar callbacks rompe la expectativa AC1."""
        fixture = ROOT / "tests" / "fixtures" / "paridad_codegraph"
        original = code_graph._extract_js_like

        def without_callbacks(text: str, family: str = "js"):
            nodes, edges = original(text, family)
            return nodes, [edge for edge in edges if edge.get("via") != "callback"]

        with tempfile.TemporaryDirectory() as tmp_dir:
            db = Path(tmp_dir) / "mutant.db"
            with mock.patch.dict(
                code_graph._EXTRACTORS,
                {"js": without_callbacks, "ts": without_callbacks, "tsx": without_callbacks, "astro": without_callbacks},
            ):
                code_graph.sync_graph(fixture, db_path=db)
                mutated = code_graph.query_callers(fixture, "handleItem", depth=1, db_path=db)
            self.assertNotEqual(
                {(row["name"], row.get("via", "")) for row in mutated},
                {("processItems", "callback")},
            )  # The AC1 assertion goes red under this mutation.

    def test_impact_por_simbolo_y_por_archivo(self) -> None:
        """Impacto acepta simbolo o ruta de archivo e incluye filas de archivo."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            by_symbol = code_graph.query_impact(repo, "bar", depth=2)
            self.assertEqual(
                {row["name"] for row in by_symbol},
                {"bar", "run", "main", "a.py", "b.py"},
            )
            by_file = code_graph.query_impact(repo, "b.py", depth=1)
            file_rows = [row for row in by_file if row["kind"] == "file"]
            self.assertEqual({row["name"] for row in file_rows}, {"b.py", "a.py"})
            self.assertIn("bar", {row["name"] for row in by_file})
            self.assertIn("run", {row["name"] for row in by_file})

    def test_dead_code_excluye_entradas(self) -> None:
        """Dead-code excluye main, dunder, test_* y el arbol tests/."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "mod.py",
                "def usada():\n"
                "    return 1\n\n\n"
                "def muerta():\n"
                "    return 2\n\n\n"
                "def main():\n"
                "    return usada()\n\n\n"
                "def __extra__():\n"
                "    return 3\n",
            )
            _write(repo / "tests" / "test_algo.py", "def test_caso():\n    pass\n")
            dead = {row["name"] for row in code_graph.query_dead_code(repo)}
            self.assertEqual(dead, {"muerta"})

    def test_path_mas_corto_y_sin_camino(self) -> None:
        """`query_path` devuelve el camino dirigido mas corto o vacio."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            path = code_graph.query_path(repo, "main", "bar", max_depth=5)
            self.assertEqual([row["name"] for row in path], ["main", "run", "bar"])
            self.assertEqual([row["hop"] for row in path], [0, 1, 2])
            self.assertEqual(code_graph.query_path(repo, "bar", "main"), [])

    def test_neighborhood_y_anchors(self) -> None:
        """Vecindario con hop 0 en el objetivo; anchors con archivos y nombres."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            neighborhood = code_graph.get_neighborhood(repo, "bar", depth=1)
            self.assertEqual(neighborhood.get("bar"), 0)
            self.assertEqual(neighborhood.get("b.py"), 0)
            self.assertEqual(neighborhood.get("run"), 1)
            self.assertEqual(neighborhood.get("a.py"), 1)

            files, symbols = code_graph.get_existing_anchors(repo)
            self.assertEqual(files, {"a.py", "b.py"})
            self.assertTrue({"bar", "run", "main", "Worker", "Base"} <= symbols)

            # sync=False sobre la base ya sincronizada lee sin tocarla.
            files_ro, symbols_ro = code_graph.get_existing_anchors(repo, sync=False)
            self.assertEqual(files_ro, {"a.py", "b.py"})
            self.assertTrue({"bar", "run", "main", "Worker", "Base"} <= symbols_ro)

    def test_existing_anchors_sin_sync_no_crea_db(self) -> None:
        """sync=False sin base previa devuelve vacios y no crea codegraph.db."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            files, symbols = code_graph.get_existing_anchors(repo, sync=False)
            self.assertEqual((files, symbols), (set(), set()))
            self.assertFalse((repo / ".project-suite" / "codegraph.db").exists())

    def test_format_compact_una_linea_por_item(self) -> None:
        """`format_compact` emite una linea por fila y vacio sin filas."""
        rows = [
            {"name": "run", "qualname": "Worker.run", "kind": "method",
             "file_path": "a.py", "line_start": 5, "hop": 1},
            {"name": "bar", "qualname": "bar", "kind": "function",
             "file_path": "b.py", "line_start": 5, "hop": 2},
        ]
        text = code_graph.format_compact(rows)
        lines = text.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("hop1", lines[0])
        self.assertIn("a.py:5", lines[0])
        self.assertEqual(code_graph.format_compact([]), "")


class TestLiveRepoRegressions(unittest.TestCase):
    """Regresiones de las pruebas en vivo sobre el propio repo (Fase 21)."""

    def test_same_file_preference_en_dst_id_y_dead_code(self) -> None:
        """Mismo simbolo en dos archivos: la arista resuelve al de su archivo."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "a.py",
                "def helper():\n"
                "    return 1\n\n\n"
                "def usuario():\n"
                "    return helper()\n",
            )
            _write(repo / "b.py", "def helper():\n    return 2\n")
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            resolved = _db_rows(
                db_path,
                "SELECT n.file_path FROM edges e JOIN nodes n ON n.id = e.dst_id"
                " WHERE e.kind = 'CALLS' AND e.dst_name = 'helper' AND e.src_file = 'a.py'",
            )
            self.assertEqual(resolved, [("a.py",)])

            # El helper de b.py queda muerto; el de a.py no (referenciado ahi).
            dead = {
                (row["name"], row["file_path"])
                for row in code_graph.query_dead_code(repo)
            }
            self.assertIn(("helper", "b.py"), dead)
            self.assertNotIn(("helper", "a.py"), dead)

            # Preferencia same-file tambien por qualname duplicado (C.run).
            _write(
                repo / "c1.py",
                "class C:\n    def run(self):\n        return 1\n",
            )
            _write(
                repo / "c2.py",
                "class C:\n    def run(self):\n        return 2\n",
            )
            code_graph.sync_graph(repo)
            conn = code_graph._connect(db_path)
            try:
                conn.execute(
                    "INSERT INTO edges(src_id, src_file, dst_name, dst_id, kind, line)"
                    " VALUES (NULL, 'c1.py', 'C.run', NULL, 'CALLS', 1)"
                )
                code_graph._resolve_all_edges(conn)
                conn.commit()
            finally:
                conn.close()
            target_files = _db_rows(
                db_path,
                "SELECT n.file_path FROM edges e JOIN nodes n ON n.id = e.dst_id"
                " WHERE e.dst_name = 'C.run' AND e.src_file = 'c1.py'",
            )
            self.assertEqual(target_files, [("c1.py",)])

    def test_references_python_no_marca_muertos(self) -> None:
        """Nombres cargados que coinciden con simbolos del archivo emiten REFERENCES."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "despacho.py",
                "def extractor():\n"
                "    return 'py'\n\n\n"
                "def callback():\n"
                "    return 1\n\n\n"
                "EXTRACTORS = {'py': extractor}\n"
                "CALLBACKS = [callback]\n\n\n"
                "def register():\n"
                "    return callback\n\n\n"
                "def orphan():\n"
                "    return 0\n",
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            reference_dsts = {
                row[0]
                for row in _db_rows(
                    db_path,
                    "SELECT dst_name FROM edges WHERE kind = 'REFERENCES'"
                    " AND src_file = 'despacho.py'",
                )
            }
            self.assertIn("extractor", reference_dsts)
            self.assertIn("callback", reference_dsts)

            # extractor/callback tienen entrantes (REFERENCES): no son dead_code.
            dead_names = {row["name"] for row in code_graph.query_dead_code(repo)}
            self.assertNotIn("extractor", dead_names)
            self.assertNotIn("callback", dead_names)
            self.assertIn("orphan", dead_names)

            # Impacto: el modulo aparece como invocante del extractor.
            impact = code_graph.query_impact(repo, "extractor", depth=1)
            self.assertIn("<module>", {row["name"] for row in impact})

    def test_nodo_module_y_llamadas_top_level(self) -> None:
        """Cada archivo tiene nodo <module>; las llamadas top-level cuelgan de el."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "entry.py",
                "def check():\n"
                "    return 1\n\n\n"
                "check()\n",
            )
            _write(
                repo / "hook.js",
                "function checkSpecWriteGuard() { return true; }\n"
                "checkSpecWriteGuard();\n",
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            modules = _db_rows(
                db_path,
                "SELECT file_path, line_start FROM nodes WHERE kind = 'module'"
                " ORDER BY file_path",
            )
            self.assertEqual(
                modules, [("entry.py", 1), ("hook.js", 1)]
            )

            py_callers = {
                row["name"] for row in code_graph.query_callers(repo, "check", depth=1)
            }
            self.assertIn("<module>", py_callers)

            js_callers = {
                row["name"]
                for row in code_graph.query_callers(
                    repo, "checkSpecWriteGuard", depth=1
                )
            }
            self.assertIn("<module>", js_callers)

            # El modulo nunca es dead_code y `check` tampoco (lo llama el modulo).
            dead_names = {row["name"] for row in code_graph.query_dead_code(repo)}
            self.assertNotIn("<module>", dead_names)
            self.assertNotIn("check", dead_names)
            self.assertNotIn("checkSpecWriteGuard", dead_names)


class TestScopesAndCli(unittest.TestCase):
    """Valida scope global (sin tocar el HOME real) y el CLI `main`."""

    def test_scope_global_usa_home_simulado(self) -> None:
        """Con scope global la base vive en el HOME simulado, no en el repo."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir) / "repo_global"
            repo.mkdir()
            fake_home = Path(tmp_dir) / "home"
            _make_python_repo(repo)
            with mock.patch.object(Path, "home", return_value=fake_home):
                stats = code_graph.sync_graph(repo, scope="global")
                expected = (
                    fake_home
                    / ".project-suite"
                    / "graphs"
                    / f"{code_graph.resolve_repo_id(repo)}.db"
                )
                self.assertEqual(Path(stats["db_path"]), expected)
                self.assertTrue(expected.is_file())
                self.assertFalse((repo / ".project-suite" / "codegraph.db").exists())
                callers = code_graph.query_callers(repo, "bar", depth=1, scope="global")
            self.assertEqual({row["name"] for row in callers}, {"run"})

    def test_cli_index_callers_path_y_dead_code(self) -> None:
        """El CLI indexa y consulta por subcomandos, en texto y en JSON."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)

            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(code_graph.main(["index", "--root", str(repo)]), 0)
            self.assertIn("indexed_files=2", out.getvalue())

            out = io.StringIO()
            with redirect_stdout(out):
                rc = code_graph.main(
                    ["callers", "--root", str(repo), "--target", "bar",
                     "--depth", "1", "--json"]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual([row["name"] for row in payload], ["run"])

            out = io.StringIO()
            with redirect_stdout(out):
                rc = code_graph.main(["find", "bar", "--root", str(repo), "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["results"][0]["name"], "bar")

            out = io.StringIO()
            with redirect_stdout(out):
                rc = code_graph.main(
                    ["path", "--root", str(repo), "--src", "main", "--dst", "bar"]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(out.getvalue().splitlines()), 3)
            self.assertIn("main", out.getvalue().splitlines()[0])

            out = io.StringIO()
            with redirect_stdout(out):
                rc = code_graph.main(["dead-code", "--root", str(repo), "--json"])
            self.assertEqual(rc, 0)
            self.assertIsInstance(json.loads(out.getvalue()), list)

    def test_cli_index_file_reindexa_sin_index_completo(self) -> None:
        """index --file modifica el símbolo sin solicitar un index general."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            _write(repo / "a.py", "def fresh():\n    return 42\n")
            output = io.StringIO()
            with redirect_stdout(output):
                result = code_graph.main(
                    ["index", "--root", str(repo), "--file", "a.py", "--json"]
                )
            self.assertEqual(result, 0)
            self.assertEqual(json.loads(output.getvalue())["indexed_files"], 1)
            names = {row[0] for row in _db_rows(_db_path(repo), "SELECT name FROM nodes")}
            self.assertIn("fresh", names)

    def test_cli_errores(self) -> None:
        """El CLI devuelve 1 sin root valido o sin target en subcomandos de consulta."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(
                    code_graph.main(["index", "--root", str(repo / "nope")]), 1
                )
            with redirect_stderr(err):
                self.assertEqual(code_graph.main(["callers", "--root", str(repo)]), 1)


class TestForceReindex(unittest.TestCase):
    """Valida `--force`/`--rebuild` y auto-reindex por `extractor_version`."""

    def test_force_and_rebuild_reindex_all_files(self) -> None:
        """`force=True` y CLI `--force`/`--rebuild` reindexan todo; lo normal salta."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)

            second = code_graph.sync_graph(repo)
            self.assertGreater(second["skipped_files"], 0)
            self.assertEqual(second["indexed_files"], 0)
            self.assertFalse(second["forced"])

            forced = code_graph.sync_graph(repo, force=True)
            self.assertGreater(forced["indexed_files"], 0)
            self.assertEqual(forced["skipped_files"], 0)
            self.assertTrue(forced["forced"])

            for flag in ("--force", "--rebuild"):
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = code_graph.main(
                        ["index", "--root", str(repo), flag, "--json"]
                    )
                self.assertEqual(rc, 0)
                payload = json.loads(out.getvalue())
                self.assertGreater(payload["indexed_files"], 0)
                self.assertEqual(payload["skipped_files"], 0)
                self.assertTrue(payload["forced"])

    def test_extractor_version_mismatch_triggers_auto_reindex(self) -> None:
        """Version vieja o ausente fuerza reindexado y se actualiza en `meta`."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _make_python_repo(repo)
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            def _set_version(value: str | None) -> None:
                conn = sqlite3.connect(str(db_path))
                try:
                    if value is None:
                        conn.execute(
                            "DELETE FROM meta WHERE key = 'extractor_version'"
                        )
                    else:
                        conn.execute(
                            "INSERT OR REPLACE INTO meta(key, value)"
                            " VALUES ('extractor_version', ?)",
                            (value,),
                        )
                    conn.commit()
                finally:
                    conn.close()

            for stale in ("1.16.0", None):
                _set_version(stale)
                reindexed = code_graph.sync_graph(repo)
                self.assertTrue(reindexed["forced"])
                self.assertGreater(reindexed["indexed_files"], 0)
                self.assertEqual(reindexed["skipped_files"], 0)
                self.assertEqual(
                    _db_rows(
                        db_path,
                        "SELECT value FROM meta WHERE key = 'extractor_version'",
                    ),
                    [(code_graph.EXTRACTOR_VERSION,)],
                )
                following = code_graph.sync_graph(repo)
                self.assertFalse(following["forced"])
                self.assertEqual(following["indexed_files"], 0)
                self.assertGreater(following["skipped_files"], 0)


class TestResolucionDeEnlaces(unittest.TestCase):
    """Una llamada solo se enlaza con respaldo; lo dudoso queda sin confirmar."""

    def _links(self, files: dict[str, str]) -> tuple[Path, set[tuple[str, str, str]]]:
        """Indexa los archivos y devuelve (repo, {(origen, nombre, destino)})."""
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        repo = Path(tmp_dir.name)
        for name, content in files.items():
            _write(repo / name, content)
        code_graph.sync_graph(repo)
        rows = _db_rows(
            _db_path(repo),
            "SELECT e.src_file, e.dst_name, n.file_path FROM edges e JOIN nodes n ON n.id = e.dst_id"
            " WHERE e.kind = 'CALLS'",
        )
        return repo, set(rows)

    def test_metodo_comun_no_se_enlaza_a_otro_lenguaje_ni_a_un_test(self) -> None:
        """`lista.append()` no apunta a un metodo homonimo de un test de TS."""
        _, links = self._links({
            "app.py": "def f(xs, cur):\n    xs.append(1)\n    cur.lanzar()\n",
            "web/a.test.ts": "const doble = {\n  append(x) { return x; },\n};\n",
            "tests/test_x.py": "class Falso:\n    def lanzar(self):\n        return 1\n",
        })
        self.assertEqual({link for link in links if link[0] == "app.py"}, set())

    def test_import_decide_entre_homonimos(self) -> None:
        """Con dos `guardar`, gana el archivo importado, tambien con alias."""
        _, links = self._links({
            "pkg/uno.py": "def guardar():\n    return 1\n",
            "pkg/dos.py": "def guardar():\n    return 2\n",
            "a.py": "from pkg.dos import guardar as g\n\ndef f():\n    return g()\n",
            "b.py": "import pkg.uno as u\n\ndef f():\n    return u.guardar()\n",
            "pkg/c.py": "from .uno import guardar\n\ndef f():\n    return guardar()\n",
        })
        self.assertIn(("a.py", "g", "pkg/dos.py"), links)
        self.assertIn(("b.py", "guardar", "pkg/uno.py"), links)
        self.assertIn(("pkg/c.py", "guardar", "pkg/uno.py"), links)
        self.assertEqual(len(links), 3)

    def test_reexportado_y_libreria_externa(self) -> None:
        """Un reexport llega a su definicion; `subprocess.run` no es de este repo."""
        _, links = self._links({
            "pkg/__init__.py": "from .motor import arrancar\n",
            "pkg/motor.py": "def arrancar():\n    return 1\n",
            "tarea.py": "class Tarea:\n    def run(self):\n        return 1\n",
            "a.py": "import subprocess\nfrom pkg import arrancar\n\n"
                    "def f():\n    subprocess.run([])\n    return arrancar()\n",
        })
        self.assertEqual({link for link in links if link[0] == "a.py"}, {("a.py", "arrancar", "pkg/motor.py")})

    def test_metodo_unico_se_enlaza_y_el_dudoso_se_cuenta(self) -> None:
        """Sin import, un metodo unico se enlaza; con dos queda sin confirmar y no es codigo muerto."""
        repo, links = self._links({
            "m1.py": "class A:\n    def calcular(self):\n        return 1\n\n    def unico(self):\n        return 1\n",
            "m2.py": "class B:\n    def calcular(self):\n        return 2\n",
            "a.py": "def f(x):\n    x.unico()\n    return x.calcular()\n",
        })
        self.assertEqual({link for link in links if link[0] == "a.py"}, {("a.py", "unico", "m1.py")})
        self.assertEqual(code_graph.count_unconfirmed(repo, "calcular"), 1)
        self.assertEqual(code_graph.count_unconfirmed(repo, "unico"), 0)
        self.assertNotIn("calcular", {row["name"] for row in code_graph.query_dead_code(repo)})

    def test_js_respeta_import_relativo_alias_y_paquete(self) -> None:
        """TS enlaza por la ruta importada; un paquete externo no se enlaza."""
        _, links = self._links({
            "src/uno.ts": "export function pinta() { return 1; }\n",
            "src/dos.ts": "export function pinta() { return 2; }\nexport function render() { return 3; }\n",
            "src/a.ts": "import { pinta } from './dos';\nexport function f() {\n  return pinta();\n}\n",
            "src/b.ts": "import * as u from '@/uno';\nexport function f() {\n  return u.pinta();\n}\n",
            "src/c.ts": "import { render } from 'react-dom';\nexport function f() {\n  return render();\n}\n",
        })
        self.assertEqual(links, {("src/a.ts", "pinta", "src/dos.ts"), ("src/b.ts", "pinta", "src/uno.ts")})

    def test_sync_file_deja_los_mismos_enlaces_que_el_recalculo_completo(self) -> None:
        """Editar, crear o borrar un archivo no pierde alias, imports ni rutas con punto."""
        repo, _ = self._links({
            "m.py": "def f():\n    return 1\n\n\ndef h():\n    return 1\n",
            "a.py": "from m import f as g\n\n\ndef usa():\n    return g()\n",
            "b.py": "from m import h\n\nTABLA = [h]\n",
            "u.ts": "export function pinta() { return 1; }\n",
            "v.ts": "import { pinta as p } from './u';\nexport function w() {\n  return p();\n}\n",
            "q.sql": "CREATE TABLE ventas (id INT);\n",
            "r.sql": "CREATE VIEW v AS SELECT * FROM esquema.ventas;\n",
        })
        links = (
            "SELECT e.src_file, e.dst_name, e.kind, e.ambiguous, n.file_path, n.qualname"
            " FROM edges e LEFT JOIN nodes n ON n.id = e.dst_id ORDER BY 1, 2, 3, 5, 6"
        )
        steps = [
            ("m.py", "# nota\ndef f():\n    return 1\n\n\ndef h():\n    return 1\n"),
            ("m.py", "def h():\n    return 1\n"),
            ("m.py", "def h():\n    return 1\n\n\ndef f():\n    return 2\n"),
            ("u.ts", "// nota\nexport function pinta() { return 1; }\n"),
            ("q.sql", "-- nota\nCREATE TABLE ventas (id INT);\n"),
            ("otro/m.py", "def f():\n    return 3\n"),
            ("m.py", None),
        ]
        for name, content in steps:
            with self.subTest(archivo=name, contenido=content):
                if content is None:
                    (repo / name).unlink()
                else:
                    _write(repo / name, content)
                code_graph.sync_file(repo, name)
                incremental = _db_rows(_db_path(repo), links)
                code_graph.sync_graph(repo, force=True)
                self.assertEqual(incremental, _db_rows(_db_path(repo), links))

    def test_consulta_repara_enlaces_colgados(self) -> None:
        """Un indice con destinos borrados se repara solo en la siguiente consulta."""
        repo, _ = self._links({
            "m.py": "def f():\n    return 1\n",
            "a.py": "from m import f as g\n\n\ndef usa():\n    return g()\n",
        })
        conn = sqlite3.connect(str(_db_path(repo)))
        try:
            conn.execute("UPDATE edges SET dst_id = 99999 WHERE dst_id IS NOT NULL")
            conn.commit()
        finally:
            conn.close()
        self.assertEqual([row["name"] for row in code_graph.query_callers(repo, "f", 1)], ["usa"])

    def test_enlace_se_retira_al_volverse_dudoso(self) -> None:
        """Si aparece un segundo homonimo, el enlace anterior no se queda pegado."""
        repo, links = self._links({
            "m1.py": "class A:\n    def calcular(self):\n        return 1\n",
            "a.py": "def f(x):\n    return x.calcular()\n",
        })
        self.assertEqual(len(links), 1)
        _write(repo / "m2.py", "class B:\n    def calcular(self):\n        return 2\n")
        self.assertEqual(code_graph.query_callers(repo, "calcular"), [])


class TestReindexFixes(unittest.TestCase):
    """Regresiones: template strings, genericos vs RENDERS y ranking de find."""

    def test_split_identifier_tokens(self) -> None:
        """`snake_case` y `camelCase` conservan el original mas sub-tokens."""
        self.assertEqual(
            code_graph._split_identifier_tokens("verificar_cobertura"),
            "verificar_cobertura verificar cobertura",
        )
        self.assertEqual(
            code_graph._split_identifier_tokens("rotuloDeMetodos"),
            "rotuloDeMetodos rotulo de metodos",
        )

    def test_template_literal_preserva_llamadas(self) -> None:
        """Llamadas solo dentro de `${...}` generan CALLS; el literal no."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "tpl.ts",
                "export function f(x: number): string { return String(x); }\n"
                "export function g(): string { return `texto ${f(1)} util(99)`; }\n"
                "export function h(): string { return `${f({ v: 1 })}`; }\n"
                'export function i(): string { return `a ${f("x")} b`; }\n',
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)
            callers = {
                row["name"]
                for row in code_graph.query_callers(repo, "f", depth=1, db_path=db_path)
            }
            self.assertTrue({"g", "h", "i"} <= callers)
            falsos = _db_rows(
                db_path,
                "SELECT COUNT(*) FROM edges WHERE dst_name = 'util' AND kind = 'CALLS'",
            )
            self.assertEqual(falsos, [(0,)])

    def test_genericos_no_generan_renders(self) -> None:
        """`pedirJson<T>(...)` es USES_TYPE/CALLS, nunca RENDERS; JSX si."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "api.ts",
                "export interface ClimaDeLaSemana { dia: string }\n"
                "export function pedirJson<T>(url: string): Promise<T> { return fetch(url); }\n"
                "export function cargar(url: string) { return pedirJson<ClimaDeLaSemana>(url); }\n"
                "export function cargarEstado() { return useState<ClimaDeLaSemana>(); }\n",
            )
            _write(
                repo / "view.tsx",
                "export function Vista() { return <ClimaCard />; }\n"
                "export function otra() { return pedirJson<ClimaDeLaSemana>('/x'); }\n",
            )
            _write(
                repo / "page.astro",
                "---\n"
                "function Pagina() { return <FantasmaCard />; }\n"
                "---\n"
                "<script>const x = <ScriptCard />;</script>\n"
                "<ClimaCard />\n",
            )
            code_graph.sync_graph(repo)
            db_path = _db_path(repo)

            def count(kind: str, dst: str) -> int:
                return _db_rows(
                    db_path,
                    "SELECT COUNT(*) FROM edges WHERE kind = ? AND dst_name = ?",
                    (kind, dst),
                )[0][0]

            self.assertGreaterEqual(count("USES_TYPE", "ClimaDeLaSemana"), 1)
            self.assertEqual(count("RENDERS", "ClimaDeLaSemana"), 0)
            self.assertEqual(count("RENDERS", "ClimaCard"), 2)
            self.assertEqual(count("RENDERS", "FantasmaCard"), 0)
            self.assertEqual(count("RENDERS", "ScriptCard"), 0)
            callers = {
                row["name"]
                for row in code_graph.query_callers(repo, "pedirJson", depth=1, db_path=db_path)
            }
            self.assertTrue({"cargar", "otra"} <= callers)

    def test_query_find_ranking_multiword_y_camel(self) -> None:
        """`cobertura plantas aborto` y `rotuloDeMetodos` rankean primeros."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _write(
                repo / "cobertura.py",
                "def verificar_cobertura():\n"
                '    """Cobertura de plantas y aborto en el listado."""\n'
                "    return True\n",
            )
            _write(
                repo / "backend" / "distractores.py",
                "def helper_uno():\n"
                '    """cobertura"""\n'
                "    return 1\n\n\n"
                "def helper_dos():\n"
                '    """plantas"""\n'
                "    return 2\n\n\n"
                "def helper_tres():\n"
                '    """aborto"""\n'
                "    return 3\n\n\n"
                "def helper_cuatro():\n"
                '    """cobertura"""\n'
                "    return 4\n\n\n"
                "def helper_cinco():\n"
                '    """plantas"""\n'
                "    return 5\n",
            )
            _write(
                repo / "rotulos.py",
                "def rotuloDeMetodos():\n"
                '    """Rotulos de metodos."""\n'
                "    return []\n\n\n"
                "def usar_rotulo():\n"
                "    return rotuloDeMetodos()\n",
            )
            multi = code_graph.query_find(repo, "cobertura plantas aborto")
            self.assertEqual(multi["results"][0]["name"], "verificar_cobertura")

            camel = code_graph.query_find(repo, "rotuloDeMetodos")
            self.assertEqual(camel["results"][0]["name"], "rotuloDeMetodos")
            self.assertIn("def rotuloDeMetodos", camel["results"][0]["code"])
            self.assertGreaterEqual(camel["results"][0]["callers_count"], 1)


class TestPromptIndex(unittest.TestCase):
    """Valida el indice compacto `codegraph-prompt-index.json` precomputado."""

    def _load_prompt_index(self, repo: Path) -> dict:
        """Lee el JSON del indice junto a `codegraph.db`."""
        path = repo / ".project-suite" / code_graph.PROMPT_INDEX_FILENAME
        return json.loads(path.read_text(encoding="utf-8"))

    def _make_repo(self, repo: Path) -> None:
        """Repo minimo: `target` recibe un import y dos llamadas desde `caller.py`."""
        _write(repo / "target.py", "def target():\n    return 1\n")
        _write(
            repo / "caller.py",
            "def caller():\n"
            "    return target()\n\n\n"
            "def other():\n"
            "    return target()\n\n\n"
            "from target import target\n",
        )

    def test_sync_graph_genera_prompt_index_exacto(self) -> None:
        """sync_graph crea el indice con version 1 y entradas exactas."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            code_graph.sync_graph(repo)
            prompt_path = repo / ".project-suite" / "codegraph-prompt-index.json"
            self.assertTrue(prompt_path.is_file())
            self.assertEqual(code_graph.EXTRACTOR_VERSION, "1.19.2")
            payload = self._load_prompt_index(repo)
            self.assertEqual(payload["version"], 1)
            self.assertEqual(
                payload["byName"],
                {
                    "caller": [["caller", "function", "caller.py", 1, 0]],
                    "other": [["other", "function", "caller.py", 5, 0]],
                    "target": [["target", "function", "target.py", 1, 3]],
                },
            )
            self.assertNotIn("<module>", payload["byName"])
            raw = prompt_path.read_text(encoding="utf-8")
            self.assertNotIn("\n", raw)
            self.assertNotIn(": ", raw)

    def test_sync_file_actualiza_prompt_index(self) -> None:
        """sync_file refleja al instante un simbolo recien agregado."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            code_graph.sync_graph(repo)
            self.assertNotIn("fresh_symbol", self._load_prompt_index(repo)["byName"])
            _write(
                repo / "fresh.py",
                "def fresh_symbol():\n    return target()\n\n\nfrom target import target\n",
            )
            stats = code_graph.sync_file(repo, "fresh.py")
            self.assertEqual(stats["indexed_files"], 1)
            payload = self._load_prompt_index(repo)
            self.assertEqual(
                payload["byName"]["fresh_symbol"],
                [["fresh_symbol", "function", "fresh.py", 1, 0]],
            )
            # La nueva llamada y su import tambien suben el conteo de invocantes de target.
            self.assertEqual(payload["byName"]["target"][0][4], 5)

    def test_sync_graph_regenera_prompt_index_borrado(self) -> None:
        """Sin cambios de fuente, sync_graph regenera el indice si falta."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self._make_repo(repo)
            code_graph.sync_graph(repo)
            before = self._load_prompt_index(repo)
            prompt_path = repo / ".project-suite" / code_graph.PROMPT_INDEX_FILENAME
            prompt_path.unlink()
            self.assertFalse(prompt_path.exists())
            stats = code_graph.sync_graph(repo)
            self.assertEqual(stats["indexed_files"], 0)
            self.assertTrue(prompt_path.is_file())
            self.assertEqual(self._load_prompt_index(repo), before)


if __name__ == "__main__":
    unittest.main()
