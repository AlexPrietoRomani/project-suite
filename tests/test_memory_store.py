"""Tests de `scripts/memory_store.py`: dedup, scopes, FTS5, grafo, poda y migración."""

from __future__ import annotations

import json
import os
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import memory_store  # noqa: E402


class MemoryStoreTests(unittest.TestCase):
    """Cubre el contrato SF21.2 sin tocar nunca la DB real del usuario."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "repo"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "scripts" / "a.py").write_text("def foo():\n    pass\n", encoding="utf-8")
        (self.root / "scripts" / "b.py").write_text("def bar():\n    pass\n", encoding="utf-8")
        self.home = self.base / "home"
        self.home.mkdir()
        patcher = mock.patch.object(Path, "home", classmethod(lambda cls: self.home))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.local_db = self.root / ".project-suite" / "memory.db"
        self.global_db = self.home / ".project-suite" / "memory.db"

    def tearDown(self) -> None:
        pass

    def test_fallback_anchors_respect_gitignore_and_exclusions(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        (self.root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
        for name in ("scripts/a.py", "ignored/x.py", ".claude/worktrees/x.py", ".worktrees/x.py", ".venv/x.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", ".gitignore", "scripts/a.py"], check=True)
        self.assertEqual(
            memory_store._fallback_existing_anchors(self.root)[0],
            {".gitignore", "scripts/a.py", "scripts/b.py"},
        )

    def test_save_and_dedup(self) -> None:
        first = memory_store.save_memory(self.root, title="Lección WAL", body="Usar WAL en Windows",
                                         scope="local", db_path=self.local_db)
        second = memory_store.save_memory(self.root, title="Lección WAL", body="Usar WAL en Windows",
                                          scope="local", db_path=self.local_db)
        self.assertFalse(first["deduplicated"])
        self.assertTrue(second["deduplicated"])
        self.assertEqual(first["id"], second["id"])
        rows = memory_store.search_memories(self.root, "WAL", scope="local", db_path=self.local_db)
        self.assertEqual(len(rows), 1)

    def test_inv_vs_dom_in_both_scope(self) -> None:
        memory_store.save_memory(self.root, title="Invariante", body="Lección transferible windows",
                                 scope="both", scope_class="INV", db_path=self.local_db,
                                 global_db_path=self.global_db)
        memory_store.save_memory(self.root, title="Dominio", body="Esquema propio del proyecto",
                                 scope="both", scope_class="DOM", db_path=self.local_db,
                                 global_db_path=self.global_db)
        local_rows = memory_store._read_rows(self.local_db)
        global_rows = memory_store._read_rows(self.global_db)
        self.assertEqual({r["title"] for r in local_rows}, {"Invariante", "Dominio"})
        self.assertEqual([r["title"] for r in global_rows], ["Invariante"])

    def test_search_fts_special_chars(self) -> None:
        memory_store.save_memory(self.root, title="Ruta tablero",
                                 body="Editar scripts/tablero.py ante error cp1252 al imprimir",
                                 scope="local", db_path=self.local_db)
        rows = memory_store.search_memories(self.root, "scripts/tablero.py cp1252:", scope="local", db_path=self.local_db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Ruta tablero")

    def test_graph_ranking_boost(self) -> None:
        memory_store.save_memory(self.root, title="Cerca", body="error zumbido modulo",
                                 scope="local", db_path=self.local_db,
                                 anchors=[{"file_path": "scripts/a.py"}])
        memory_store.save_memory(self.root, title="Lejos", body="error zumbido modulo",
                                 scope="local", db_path=self.local_db,
                                 anchors=[{"file_path": "scripts/b.py"}])
        original = memory_store.get_neighborhood
        memory_store.get_neighborhood = lambda root, target, depth=2, scope="local", db_path=None: {
            "scripts/a.py": 0, "scripts/b.py": 2}
        try:
            rows = memory_store.search_memories(self.root, "zumbido", target="scripts/a.py",
                                                scope="local", db_path=self.local_db, read_only=True)
        finally:
            memory_store.get_neighborhood = original
        self.assertEqual(rows[0]["title"], "Cerca")
        self.assertEqual(rows[0]["hops"], 0)
        self.assertGreater(rows[0]["score"], rows[1]["score"])
        compact = memory_store.format_search_compact(rows)
        first = compact.splitlines()[0].split(" | ")
        self.assertEqual(first[3:], ["0", rows[0]["repo_id"], "Cerca"])

    def test_small_db_positive_scores_and_hop0_beats_unconnected(self) -> None:
        # DB diminuta: las 3 filas contienen el término -> bm25≈0/positivo en FTS5.
        memory_store.save_memory(self.root, title="HopCero", body="fallo comun aqui",
                                 scope="local", db_path=self.local_db,
                                 anchors=[{"file_path": "scripts/a.py"}])
        memory_store.save_memory(self.root, title="SinConexion", body="fallo comun aqui",
                                 scope="local", db_path=self.local_db,
                                 anchors=[{"file_path": "scripts/otro.py"}])
        memory_store.save_memory(self.root, title="Libre", body="fallo comun aqui",
                                 scope="local", db_path=self.local_db)
        original = memory_store.get_neighborhood
        memory_store.get_neighborhood = lambda root, target, depth=2, scope="local", db_path=None: {
            "scripts/a.py": 0, "scripts/b.py": 1}
        try:
            rows = memory_store.search_memories(self.root, "fallo comun", target="scripts/a.py",
                                                scope="local", db_path=self.local_db, read_only=True)
        finally:
            memory_store.get_neighborhood = original
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row["score"] > 0 for row in rows), rows)
        by_title = {row["title"]: row for row in rows}
        self.assertGreater(by_title["HopCero"]["score"], by_title["SinConexion"]["score"])
        self.assertEqual(by_title["HopCero"]["hops"], 0)

    def test_prune_marks_stale_when_file_disappears(self) -> None:
        memory_store.save_memory(self.root, title="Anclada", body="lección anclada",
                                 scope="local", db_path=self.local_db,
                                 anchors=[{"file_path": "scripts/a.py"}])
        memory_store.save_memory(self.root, title="Sin ancla", body="lección libre",
                                 scope="local", db_path=self.local_db)
        (self.root / "scripts" / "a.py").unlink()
        original = memory_store.get_existing_anchors
        memory_store.get_existing_anchors = lambda root, scope="local", db_path=None, sync=True: ({"scripts/b.py"}, set())
        try:
            preview = memory_store.prune_memories(self.root, scope="local", db_path=self.local_db, dry_run=True)
            self.assertEqual(preview["marked_stale"], 1)
            active = memory_store.search_memories(self.root, "anclada", scope="local", db_path=self.local_db)
            self.assertEqual(len(active), 1)  # dry-run no marcó nada
            result = memory_store.prune_memories(self.root, scope="local", db_path=self.local_db)
            self.assertEqual(result["marked_stale"], 1)
        finally:
            memory_store.get_existing_anchors = original
        self.assertEqual(memory_store.search_memories(self.root, "anclada", scope="local", db_path=self.local_db), [])
        self.assertEqual(len(memory_store.search_memories(self.root, "anclada", scope="local",
                                                          db_path=self.local_db, include_stale=True)), 1)

    def _write_log(self) -> Path:
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "# Bitácora\n\n"
            "## 2026-01-02 — Error cp1252 en tablero — scripts\n\n"
            "### 1. Síntoma\nFalla al imprimir en scripts/tablero.py\n\n"
            "### 6. Lecciones aprendidas\n"
            "- **Cue:** UnicodeEncodeError cp1252\n"
            "- **Tipo:** DOM\n"
            "- **Lección accionable:** Forzar utf-8 en stdout de scripts/tablero.py\n",
            encoding="utf-8",
        )
        return log_path

    def test_migrate_dry_run_idempotent_and_gitignore(self) -> None:
        log_path = self._write_log()
        (self.root / "scripts" / "tablero.py").write_text("def tablero():\n    pass\n", encoding="utf-8")
        (self.root / ".project-suite").mkdir(exist_ok=True)
        (self.root / ".project-suite" / "config.json").write_text('{"otra": 1}\n', encoding="utf-8")

        dry = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                          dry_run=True, db_path=self.local_db, gitignore=True)
        self.assertEqual(dry["imported"], 1)
        self.assertFalse(self.local_db.exists())
        ps_dir = self.root / ".project-suite"
        for db_name in ("codegraph.db", "codegraph.db-wal", "codegraph.db-shm", "memory.db"):
            self.assertFalse((ps_dir / db_name).exists(), db_name)
        self.assertFalse((self.root / ".gitignore").exists())

        first = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                            db_path=self.local_db, gitignore=True)
        self.assertEqual((first["imported"], first["skipped_duplicates"]), (1, 0))
        second = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local", db_path=self.local_db)
        self.assertEqual((second["imported"], second["skipped_duplicates"]), (0, 1))

        self.assertIn("docs/logs/log.md", (self.root / ".gitignore").read_text(encoding="utf-8"))
        config_text = (self.root / ".project-suite" / "config.json").read_text(encoding="utf-8")
        self.assertIn('"otra": 1', config_text)
        self.assertIn('"scope": "local"', config_text)
        self.assertTrue(log_path.exists())  # Sin --archive no se borra.

        rows = memory_store.search_memories(self.root, "cp1252", scope="local", db_path=self.local_db)
        self.assertEqual(len(rows), 1)
        self.assertTrue(any(a["file_path"] == "scripts/tablero.py" for a in rows[0]["anchors"]))

    def test_migrate_two_part_header(self) -> None:
        """Cabecera de dos partes (sin componente) tambien se importa."""
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "# Bitácora\n\n"
            "## 2026-01-02 — Error cp1252 en tablero — scripts\n\n"
            "### 1. Síntoma\nFalla en scripts/tablero.py\n\n"
            "## 2026-01-03 — Fallo en CI por directorios sin trackear\n\n"
            "### 1. Síntoma\nFalta el directorio en ubuntu-latest\n",
            encoding="utf-8",
        )
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db)
        self.assertEqual(result["parsed"], 2)
        self.assertEqual(result["imported"], 2)

    def test_parse_titulo_con_guion_interno(self) -> None:
        """Titulo con `—` interno: se trunca en el primer `—` y el resto es `components`."""
        entries = memory_store._parse_log_entries(
            "## 2026-01-04 — Fallo — causa raíz en CI\n\n### Síntoma\nAlgo\n"
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["title"], "Fallo")
        self.assertEqual(entries[0]["components"], "causa raíz en CI")
        self.assertEqual(entries[0]["cue"], "Fallo")

    def test_migrate_anclas_solo_vivas_y_prune_dry_run(self) -> None:
        """Solo sobreviven anclas al grafo o a disco; tras re-migrar, prune dry-run no marca stale."""
        (self.root / "scripts" / "tablero.py").write_text("def tablero():\n    pass\n", encoding="utf-8")
        (self.root / "docs").mkdir(parents=True, exist_ok=True)
        (self.root / "docs" / "nota.md").write_text("nota\n", encoding="utf-8")
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "# Bitácora\n\n"
            "## 2026-01-02 — Error cp1252 en tablero — scripts\n\n"
            "### 1. Síntoma\n"
            "Falla en scripts/tablero.py y scripts/inexistente.py; ver docs/nota.md; "
            "usar `foo` y `simbolo_inexistente`.\n\n"
            "- **Cue:** cp1252\n",
            encoding="utf-8",
        )
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["anchors_created"], 3)
        rows = memory_store._read_rows(self.local_db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            {(a["file_path"], a["symbol_name"]) for a in rows[0]["anchors"]},
            {("scripts/tablero.py", ""), ("docs/nota.md", ""), ("", "foo")},
        )
        preview = memory_store.prune_memories(self.root, scope="local", db_path=self.local_db, dry_run=True)
        self.assertEqual(preview["marked_stale"], 0)

    def test_migrate_edicion_actualiza_misma_fila(self) -> None:
        """Editar el cuerpo conservando el titulo actualiza la fila por `source_key`."""
        log_path = self._write_log()
        (self.root / "scripts" / "tablero.py").write_text("def tablero():\n    pass\n", encoding="utf-8")
        first = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                            db_path=self.local_db)
        self.assertEqual((first["imported"], first["skipped_duplicates"]), (1, 0))
        rows_before = memory_store._read_rows(self.local_db)
        self.assertEqual(len(rows_before), 1)

        edited = log_path.read_text(encoding="utf-8").replace(
            "Falla al imprimir en scripts/tablero.py",
            "Falla al imprimir en scripts/tablero.py con zumbidoeditado",
        )
        log_path.write_text(edited, encoding="utf-8")
        second = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db)
        self.assertEqual((second["imported"], second["skipped_duplicates"]), (0, 1))
        rows = memory_store._read_rows(self.local_db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], rows_before[0]["id"])
        self.assertIn("zumbidoeditado", rows[0]["body"])

        found = memory_store.search_memories(self.root, "zumbidoeditado", scope="local",
                                             db_path=self.local_db)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["id"], rows_before[0]["id"])

        third = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                            db_path=self.local_db)
        self.assertEqual((third["imported"], third["skipped_duplicates"]), (0, 1))
        self.assertEqual(len(memory_store._read_rows(self.local_db)), 1)

    def test_migrate_archive_moves_log(self) -> None:
        log_path = self._write_log()
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db, archive=True)
        self.assertEqual(result["imported"], 1)
        self.assertFalse(log_path.exists())
        self.assertTrue((self.root / ".project-suite" / "archive" / "log.md").exists())

    def test_migrate_without_archive_log_byte_identical(self) -> None:
        """Sin --archive, log.md queda byte a byte igual (incluso con --gitignore)."""
        log_path = self._write_log()
        before_bytes = log_path.read_bytes()
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db, gitignore=True)
        self.assertEqual(result["imported"], 1)
        self.assertTrue(log_path.exists())
        self.assertEqual(before_bytes, log_path.read_bytes())

    def test_migrate_dry_run_lists_everything_and_writes_nothing(self) -> None:
        """--dry-run lista entradas/.gitignore/config/archive sin escribir nada."""
        log_path = self._write_log()
        before_bytes = log_path.read_bytes()
        dry = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                          dry_run=True, db_path=self.local_db,
                                          gitignore=True, archive=True)
        self.assertEqual(dry["total"], 1)
        self.assertEqual(dry["entries_count"], 1)
        self.assertEqual(dry["entry_titles"], ["Error cp1252 en tablero"])
        self.assertEqual(dry["entries"][0]["title"], "Error cp1252 en tablero")
        self.assertEqual(dry["gitignore"]["lines_to_add"],
                         ["docs/logs/log.md", ".project-suite/*.db"])
        self.assertTrue(dry["gitignore"]["would_create"])
        self.assertTrue(dry["gitignore_would_update"])
        self.assertEqual(dry["config"]["would_set"], {"memory.scope": "local"})
        self.assertIn("memory.scope", dry["config"]["changed_fields"])
        self.assertTrue(dry["config"]["would_create"])
        self.assertTrue(dry["config_would_update"])
        self.assertTrue(dry["archive"]["would_archive"])
        self.assertTrue(dry["would_archive"])
        self.assertTrue(dry["archive"]["destination"].endswith(
            ".project-suite/archive/log.md") or dry["archive"]["destination"].endswith(
            ".project-suite\\archive\\log.md"))
        self.assertIn(".gitignore", dry["would_touch_files"])
        self.assertIn(".project-suite/config.json", dry["would_touch_files"])
        self.assertEqual(dry["touched_files"], [])
        self.assertFalse(dry["gitignore_updated"])
        self.assertFalse(dry["config_updated"])
        # Nada en disco: ni DB, ni .gitignore, ni config.json, ni archive; log intacto.
        self.assertFalse(self.local_db.exists())
        self.assertFalse((self.root / ".gitignore").exists())
        self.assertFalse((self.root / ".project-suite" / "config.json").exists())
        self.assertFalse((self.root / ".project-suite" / "archive" / "log.md").exists())
        self.assertEqual(before_bytes, log_path.read_bytes())

    def test_migrate_reports_gitignore_and_config_changes(self) -> None:
        """migrate real sin --archive reporta en el dict qué tocó en .gitignore/config."""
        log_path = self._write_log()
        (self.root / ".project-suite").mkdir(exist_ok=True)
        (self.root / ".project-suite" / "config.json").write_text('{"otra": 1}\n', encoding="utf-8")
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db, gitignore=True)
        self.assertTrue(result["gitignore_updated"])
        self.assertTrue(result["config_updated"])
        self.assertIn("docs/logs/log.md", result["gitignore_added_lines"])
        self.assertIn("memory.scope", result["config_changed_fields"])
        self.assertIn(".gitignore", result["touched_files"])
        self.assertIn(".project-suite/config.json", result["touched_files"])
        self.assertIn('"gitignore_updated": true', json.dumps(result))
        # Segunda pasada: ya cubierto y correcto -> no reporta cambios nuevos.
        again = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                            db_path=self.local_db, gitignore=True)
        self.assertFalse(again["gitignore_updated"])
        self.assertFalse(again["config_updated"])
        self.assertEqual(again["touched_files"], [])

    def _run_cli(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        """Ejecuta la CLI real con HOME temporal (nunca la DB del usuario)."""
        script = Path(__file__).resolve().parent.parent / "scripts" / "memory_store.py"
        return subprocess.run(
            [sys.executable, str(script), *args, "--root", str(self.root), "--scope", "global",
             "--global-db-path", str(self.global_db)],
            capture_output=True,
            env={**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), **env},
        )

    def test_cli_prints_utf8_under_cp1252(self) -> None:
        env = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        saved = self._run_cli("save", "--title", "Flecha → rota", "--body", "cuerpo", **env)
        self.assertEqual(saved.returncode, 0, saved.stderr)
        found = self._run_cli("search", "flecha", "--read-only", **env)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn("Flecha → rota", found.stdout.decode("utf-8"))

    def test_cli_save_body_file_xor_body(self) -> None:
        body_file = self.base / "cuerpo.md"
        body_file.write_text("línea uno\nlínea dos → fin\n", encoding="utf-8-sig")
        saved = self._run_cli("save", "--title", "Forense", "--body-file", str(body_file))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        rows = memory_store._read_rows(self.global_db)
        self.assertEqual(rows[0]["body"], "línea uno\nlínea dos → fin\n")
        both = self._run_cli("save", "--title", "x", "--body", "a", "--body-file", str(body_file))
        self.assertEqual(both.returncode, 2)
        self.assertIn(b"not allowed with", both.stderr)
        neither = self._run_cli("save", "--title", "x")
        self.assertEqual(neither.returncode, 2)
        self.assertIn(b"--body-file", neither.stderr)

    def test_migrate_unrecognized_headers_block_archive(self) -> None:
        log_path = self._write_log()
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write("\n## 2026-12-15 · Conteo — x\n\ntexto\n\n## 21/12/2026 — Otro\n\ntexto\n")
        before = log_path.read_bytes()
        expected = ["21/12/2026 — Otro"]
        for dry_run in (True, False):
            result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="global",
                                                 db_path=self.global_db, archive=True, dry_run=dry_run)
            self.assertEqual(result["parsed"], 2)
            self.assertEqual(result["unrecognized"], 1)
            self.assertEqual(result["unrecognized_titles"], expected)
            self.assertIn("unrecognized_entries", result["archive_error"])
            self.assertFalse(result["archive"]["would_archive"])
            self.assertEqual(log_path.read_bytes(), before)
            self.assertFalse((self.root / ".project-suite" / "archive" / "log.md").exists())

    def test_migrate_only_h3_entries_are_reported(self) -> None:
        log_path = self.root / "log.md"
        log_path.write_text("# Log\n\n### L49 — Fallo\n\ntexto\n", encoding="utf-8")
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="global",
                                             db_path=self.global_db, archive=True)
        self.assertEqual((result["parsed"], result["unrecognized"]), (0, 1))
        self.assertEqual(result["unrecognized_titles"], ["### L49 — Fallo"])
        self.assertTrue(log_path.exists())

    def test_migrate_pristine_template_imports_nothing(self) -> None:
        template = Path(__file__).resolve().parent.parent / "templates" / "plantilla_log.md"
        result = memory_store.migrate_log_md(self.root, log_path=template, scope="global",
                                             db_path=self.global_db, dry_run=True)
        self.assertEqual((result["imported"], result["parsed"], result["unrecognized"]), (0, 0, 0))

    def test_export_and_detail_and_cli(self) -> None:
        saved = memory_store.save_memory(self.root, title="Exportable", body="cuerpo exportable único",
                                         cue="señal-x", scope="local", db_path=self.local_db)
        md = memory_store.export_memories_md(self.root, scope="local", db_path=self.local_db)
        self.assertIn("Exportable", md)
        self.assertIn("cuerpo exportable único", md)
        details = memory_store.get_memory_details([saved["id"]], root=self.root, scope="local", db_path=self.local_db)
        self.assertEqual(details[0]["title"], "Exportable")

        rc = memory_store.main(["--root", str(self.root), "search", "exportable",
                                "--scope", "local", "--db-path", str(self.local_db)])
        self.assertEqual(rc, 0)
        rc = memory_store.main(["--root", str(self.root), "export-md",
                                "--scope", "local", "--db-path", str(self.local_db)])
        self.assertEqual(rc, 0)

    def test_migrate_middle_dot_headers_and_classic_unchanged(self) -> None:
        """Reconoce `· Producto — Título` y `· Título`, sin alterar el formato clásico."""
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "# Bitácora\n\n"
            "## 2026-01-15 · Producto — Error de cola al reiniciar\n\nDetalle A\n\n"
            "## 2026-01-16 · Falla sin componente alguno\n\nDetalle B\n\n"
            "## 2026-01-02 — Título clásico — modulo\n\nDetalle C\n",
            encoding="utf-8",
        )
        entries = memory_store._parse_log_entries(log_path.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 3)
        self.assertEqual((entries[0]["date"], entries[0]["title"], entries[0]["components"]),
                         ("2026-01-15", "Error de cola al reiniciar", "Producto"))
        self.assertEqual((entries[1]["date"], entries[1]["title"], entries[1]["components"]),
                         ("2026-01-16", "Falla sin componente alguno", ""))
        self.assertEqual((entries[2]["date"], entries[2]["title"], entries[2]["components"]),
                         ("2026-01-02", "Título clásico", "modulo"))
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                             db_path=self.local_db)
        self.assertEqual((result["parsed"], result["imported"]), (3, 3))
        rows = {r["title"]: r for r in memory_store._read_rows(self.local_db)}
        self.assertEqual(rows["Título clásico"]["source_key"], "log:2026-01-02:Título clásico")
        self.assertEqual(
            rows["Título clásico"]["content_hash"],
            memory_store._content_hash(rows["Título clásico"]["repo_id"], "incident",
                                       entries[2]["title"], entries[2]["body"], entries[2]["cue"]),
        )

    def test_migrate_same_day_and_title_in_two_products(self) -> None:
        """Dos productos con el mismo título y día son dos incidentes: ninguno pisa al otro."""
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("## 2026-01-15 · Alfa — Arreglo de fechas\n\nUno\n\n"
                            "## 2026-01-15 · Beta — Arreglo de fechas\n\nDos\n", encoding="utf-8")
        result = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local", db_path=self.local_db)
        self.assertEqual(result["imported"], 2)
        self.assertEqual(len(memory_store._read_rows(self.local_db)), 2)
        log_path.write_text("## 2026-01-20 · Alfa — Otro arreglo\n\nUno\n\n"
                            "## 2026-01-20 · Alfa — Otro arreglo\n\nDos\n", encoding="utf-8")
        cuentas = [memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                               db_path=self.local_db, dry_run=ensayo)["imported"]
                   for ensayo in (True, False)]
        self.assertEqual(cuentas, [1, 1])  # el ensayo anuncia lo mismo que hace la importación

    def test_migrate_skips_truncated_saved_incident(self) -> None:
        """No duplica incidentes guardados con título recortado y avisa en matched_truncated."""
        log_path = self.root / "docs" / "logs" / "log.md"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "## 2026-02-01 — Fallo grave al serializar payloads grandes en worker — cola\n\nCuerpo 1\n\n"
            "## 2026-02-02 — Otro problema repetido en entorno alfa — api\n\nCuerpo 2\n\n"
            "## 2026-02-03 — Otro problema repetido en entorno beta — api\n\nCuerpo 3\n\n"
            "## 2026-02-04 — Prefijo corto distinto en archivo nuevo — ui\n\nCuerpo 4\n",
            encoding="utf-8",
        )
        saved = memory_store.save_memory(
            self.root, kind="incident",
            title="Fallo grave al serializar payloads…",
            body="resumen guardado manualmente", scope="local", db_path=self.local_db,
        )
        # Dos entradas empiezan igual: ante ambigüedad debe importarse.
        memory_store.save_memory(
            self.root, kind="incident",
            title="Otro problema repetido en entorno...",
            body="resumen ambiguo", scope="local", db_path=self.local_db,
        )
        # Menos de 25 caracteres tras quitar puntos: no casa.
        memory_store.save_memory(
            self.root, kind="incident",
            title="Prefijo corto distinto…",
            body="resumen corto", scope="local", db_path=self.local_db,
        )
        expected_match = [{"title": "Fallo grave al serializar payloads grandes en worker", "ref": f"L{saved['id']}"}]
        dry = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                          local_db_path=self.local_db, dry_run=True)
        self.assertEqual((dry["imported"], dry["skipped_duplicates"]), (3, 1))
        self.assertEqual(dry["matched_truncated"], expected_match)

        real = memory_store.migrate_log_md(self.root, log_path=log_path, scope="local",
                                           local_db_path=self.local_db)
        self.assertEqual((real["imported"], real["skipped_duplicates"]), (3, 1))
        self.assertEqual(real["matched_truncated"], expected_match)
        rows = {r["id"]: r for r in memory_store._read_rows(self.local_db)}
        self.assertEqual(rows[saved["id"]]["title"], "Fallo grave al serializar payloads…")

    def test_delete_memory_backup_and_guards(self) -> None:
        """Borra solo la ref pedida tras respaldar y rechaza ref inválida, inexistente u otro repo."""
        other_root = self.base / "otro-repo"
        other_root.mkdir()
        first = memory_store.save_memory(self.root, title="Entrada borrable alfa",
                                         body="texto unico alfa borrar", scope="local",
                                         local_db_path=self.local_db,
                                         anchors=[{"file_path": "scripts/a.py"}])
        second = memory_store.save_memory(self.root, title="Entrada estable beta",
                                          body="texto unico beta conservar", scope="local",
                                          local_db_path=self.local_db)
        ref_del = f"L{first['id']}"

        # Número suelto, basura y varias refs en CLI no tocan la base.
        before = self.local_db.read_bytes()
        for bad in (str(first["id"]), "X1", ""):
            res = memory_store.delete_memory(self.root, bad, local_db_path=self.local_db)
            self.assertFalse(res["deleted"])
            self.assertIn("ref inválida", res["error"])
        rc_multi = self._run_cli("delete", ref_del, f"L{second['id']}")
        self.assertNotEqual(rc_multi.returncode, 0)
        self.assertEqual(self.local_db.read_bytes(), before)

        # Inexistente y otro repo se niegan.
        missing = memory_store.delete_memory(self.root, "L999", local_db_path=self.local_db)
        self.assertFalse(missing["deleted"])
        wrong_repo = memory_store.delete_memory(other_root, ref_del, local_db_path=self.local_db)
        self.assertFalse(wrong_repo["deleted"])
        self.assertIn("otro repo", wrong_repo["error"])

        # dry-run no modifica el archivo ni crea respaldo.
        dry = memory_store.delete_memory(self.root, ref_del, dry_run=True, local_db_path=self.local_db)
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["deleted"])
        self.assertEqual(dry["title"], "Entrada borrable alfa")
        self.assertTrue(dry["created_at"])
        self.assertEqual(self.local_db.read_bytes(), before)
        self.assertFalse((self.local_db.parent / "respaldos").exists())

        # Borrado real (acepta minúsculas) deja respaldo íntegro con la fila.
        deleted = memory_store.delete_memory(self.root, ref_del.lower(), local_db_path=self.local_db)
        self.assertTrue(deleted["deleted"])
        backup = Path(deleted["backup_path"])
        self.assertTrue(backup.exists())
        self.assertEqual(backup.parent, self.local_db.parent / "respaldos")
        backup_ids = {r["id"] for r in memory_store._read_rows(backup)}
        self.assertIn(first["id"], backup_ids)

        # La borrada ya no aparece en search ni FTS; la otra sigue.
        self.assertEqual(memory_store.search_memories(self.root, "alfa", scope="local",
                                                      local_db_path=self.local_db), [])
        kept = memory_store.search_memories(self.root, "beta", scope="local",
                                            local_db_path=self.local_db)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["id"], second["id"])

    def test_delete_dry_run_missing_db_does_not_create(self) -> None:
        """dry-run sobre una base inexistente no crea la base ni respaldos."""
        ghost_db = self.base / "no-existe" / "memory.db"
        res = memory_store.delete_memory(self.root, "G1", dry_run=True, global_db_path=ghost_db)
        self.assertFalse(res["deleted"])
        self.assertFalse(ghost_db.exists())
        self.assertFalse((ghost_db.parent / "respaldos").exists())


if __name__ == "__main__":
    unittest.main()
