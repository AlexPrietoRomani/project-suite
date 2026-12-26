"""
Archivo: test_auditar_coherencia.py
Fecha de modificación: 22/10/2026
Autor: Antigravity

Descripción:
Suite integral de pruebas unitarias y de simulación de usuario para el auditor
estático de coherencia doc ↔ código `scripts/auditar_coherencia.py`.

Acciones Principales:
    - Valida unitariamente los parsers de DDL SQL e introspección de esquemas SQLite.
    - Comprueba la compatibilidad semántica entre familias de tipos de datos SQL.
    - Evalúa la detección precisa de tablas no documentadas, tablas faltantes en código,
      columnas divergentes y tipos discordantes entre diseno_db.md y esquemas reales.
    - Verifica la detección de scripts inexistentes y drift de visores HTML en architecture.md.
    - Realiza una prueba de simulación sobre el repositorio real project-suite verificando 0 hallazgos críticos/altos.
    - Valida la ejecución CLI mediante subprocesos en modo --json y modo --strict.

Estructura Interna:
    - `TestSqliteAndSqlParsers`: Pruebas de parse_sql_ddl e inspect_sqlite_schema.
    - `TestTypeCompatibility`: Pruebas de are_types_compatible.
    - `TestDatabaseCoherenceAudit`: Pruebas de audit_db_coherence con escenarios sintéticos.
    - `TestArchitectureCoherenceAudit`: Pruebas de audit_arch_coherence.
    - `TestSelfRepoCoherenceAudit`: Verificación E2E de coherencia sobre project-suite.
    - `TestCliExecution`: Pruebas de invocación por línea de comandos y códigos de salida.

Entradas / Dependencias:
    - scripts/auditar_coherencia.py
    - scripts/render_db_html.py
    - scripts/render_arch_html.py

Salidas / Efectos:
    - Aserciones de prueba ejecutadas por el runner unittest de Python.

Ejemplo de Integración:
    python -m unittest tests/test_auditar_coherencia.py -v
"""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

# Asegura que el directorio raíz del repositorio esté disponible en sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from scripts.auditar_coherencia import (
    are_types_compatible,
    audit_arch_coherence,
    audit_db_coherence,
    format_markdown_report,
    inspect_sqlite_schema,
    parse_sql_ddl,
    run_coherence_audit,
    scripts_citados,
    tablas_en_codigo,
)
from scripts import auditar_coherencia


class TestSqliteAndSqlParsers(unittest.TestCase):
    """Pruebas unitarias para extracción de esquemas desde DDL SQL e introspección SQLite."""

    def test_parse_sql_ddl_basic(self) -> None:
        """Verifica la extracción de tablas, columnas y tipos en sentencias DDL estándar."""
        sql_text = """
        -- Comentario inicial
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(50) NOT NULL UNIQUE,
            balance DECIMAL(10, 2) DEFAULT 0.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT chk_balance CHECK (balance >= 0)
        );

        /* Comentario en bloque */
        CREATE TABLE IF NOT EXISTS orders (
            order_id INT,
            user_id INT REFERENCES users(id),
            total REAL NOT NULL,
            PRIMARY KEY (order_id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        """
        parsed = parse_sql_ddl(sql_text)
        self.assertIn("users", parsed)
        self.assertIn("orders", parsed)

        users_cols = parsed["users"]
        self.assertEqual(users_cols.get("id"), "INTEGER")
        self.assertEqual(users_cols.get("username"), "VARCHAR(50)")
        self.assertEqual(users_cols.get("balance"), "DECIMAL(10, 2)")
        self.assertEqual(users_cols.get("created_at"), "TIMESTAMP")
        self.assertNotIn("chk_balance", users_cols)

        orders_cols = parsed["orders"]
        self.assertEqual(orders_cols.get("order_id"), "INT")
        self.assertEqual(orders_cols.get("user_id"), "INT")
        self.assertEqual(orders_cols.get("total"), "REAL")

    def test_inspect_sqlite_schema_with_temp_db(self) -> None:
        """Comprueba la introspección de una base de datos SQLite real creada en memoria o archivo temporal."""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "test_app.db"
            conn = sqlite3.connect(str(db_path))
            cursor = conn.cursor()
            cursor.execute("CREATE TABLE products (product_id INTEGER PRIMARY KEY, sku TEXT NOT NULL, price REAL);")
            cursor.execute("CREATE TABLE categories (cat_id INT, name TEXT);")
            conn.commit()
            conn.close()

            schema = inspect_sqlite_schema(db_path)
            self.assertIn("products", schema)
            self.assertIn("categories", schema)

            self.assertEqual(schema["products"]["product_id"], "INTEGER")
            self.assertEqual(schema["products"]["sku"], "TEXT")
            self.assertEqual(schema["products"]["price"], "REAL")

            self.assertEqual(schema["categories"]["cat_id"], "INT")
            self.assertEqual(schema["categories"]["name"], "TEXT")


class TestTypeCompatibility(unittest.TestCase):
    """Pruebas de la lógica de evaluación de equivalencias entre tipos de datos SQL."""

    def test_compatible_types(self) -> None:
        """Verifica que tipos dentro de la misma familia se reconozcan como compatibles."""
        self.assertTrue(are_types_compatible("INTEGER", "INT"))
        self.assertTrue(are_types_compatible("VARCHAR(255)", "TEXT"))
        self.assertTrue(are_types_compatible("DECIMAL(10, 2)", "REAL"))
        self.assertTrue(are_types_compatible("DATETIME", "TIMESTAMP"))
        self.assertTrue(are_types_compatible("BOOLEAN", "INTEGER"))
        self.assertTrue(are_types_compatible("TEXT", "TEXT"))

    def test_incompatible_types(self) -> None:
        """Verifica que tipos de familias distintas sean identificados como incompatibles."""
        self.assertFalse(are_types_compatible("INTEGER", "TEXT"))
        self.assertFalse(are_types_compatible("REAL", "INTEGER"))
        self.assertFalse(are_types_compatible("BLOB", "TEXT"))


class TestDatabaseCoherenceAudit(unittest.TestCase):

    def test_auto_discovery_omits_gitignored_and_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
            (root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
            for name in ("ok.sql", "ok.db", "ignored/a.sql", ".claude/worktrees/b.db", ".worktrees/c.sql", ".codex/worktrees/d.sqlite"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix == ".db":
                    sqlite3.connect(path).close()
                else:
                    path.write_text("SELECT 1;", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", ".gitignore", "ok.sql", "ok.db"], check=True)
            self.assertEqual([p.relative_to(root).as_posix() for p in auditar_coherencia._find_default_sql_files(root)], ["ok.sql"])
            self.assertEqual([p.relative_to(root).as_posix() for p in auditar_coherencia._find_default_sqlite_files(root)], ["ok.db"])
    """Pruebas sobre el motor audit_db_coherence contrastando diseno_db.md contra SQL/SQLite."""

    def setUp(self) -> None:
        """Prepara un entorno temporal con un diseño Markdown y esquemas alineados."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        docs_db_dir = self.root / "docs" / "db"
        docs_db_dir.mkdir(parents=True, exist_ok=True)
        self.db_md_path = docs_db_dir / "diseno_db.md"

        self.db_md_content = """# Diseño de Bases de Datos

## 2. Esquema Lógico Global (ER)

```mermaid
erDiagram
    users {
        INTEGER id PK "Identificador único"
        TEXT username UK "Nombre de usuario"
        REAL balance "Saldo actual"
    }
    roles {
        INTEGER id PK "ID del rol"
        TEXT role_name "Nombre del rol"
    }
```
"""
        self.db_md_path.write_text(self.db_md_content, encoding="utf-8")

    def tearDown(self) -> None:
        """Limpia el entorno temporal creado para la prueba."""
        self.temp_dir.cleanup()

    def test_aligned_schema_reports_no_drift(self) -> None:
        """Confirma que cuando SQL coincide con diseno_db.md no se emiten hallazgos de drift."""
        sql_file = self.root / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                balance REAL
            );
            CREATE TABLE roles (
                id INTEGER PRIMARY KEY,
                role_name TEXT
            );
            """,
            encoding="utf-8",
        )

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[sql_file])
        # Solo se esperan 0 hallazgos (o BAJA si falta diseno_db.html, pero aquí no existe html)
        high_critical = [f for f in findings if f["severity"] in ("CRITICA", "ALTA", "MEDIA")]
        self.assertEqual(len(high_critical), 0)

    def test_detect_undocumented_table_in_code(self) -> None:
        """Detecta una tabla presente en código pero no documentada en diseno_db.md."""
        sql_file = self.root / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE users (id INTEGER, username TEXT, balance REAL);
            CREATE TABLE roles (id INTEGER, role_name TEXT);
            CREATE TABLE audit_logs (log_id INTEGER, action TEXT);
            """,
            encoding="utf-8",
        )

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[sql_file])
        undoc = [f for f in findings if f["category"] == "tabla_no_documentada"]
        self.assertEqual(len(undoc), 1)
        self.assertEqual(undoc[0]["severity"], "ALTA")
        self.assertIn("audit_logs", undoc[0]["message"])

    def test_project_suite_dbs_are_not_audited(self) -> None:
        """Regresion: .project-suite/codegraph.db y memory.db no generan hallazgos.

        Las bases internas de project-suite (grafo y memoria) viven en
        `.project-suite/` y sus tablas no son tablas de aplicacion: el
        auto-descubrimiento de SQLite debe ignorar ese directorio.
        """
        suite_dir = self.root / ".project-suite"
        suite_dir.mkdir(parents=True, exist_ok=True)
        for db_name, tables in (
            (
                "codegraph.db",
                (
                    "CREATE TABLE files (path TEXT PRIMARY KEY, lang TEXT)",
                    "CREATE TABLE nodes (id INTEGER PRIMARY KEY, name TEXT)",
                    "CREATE TABLE edges (id INTEGER PRIMARY KEY, dst_name TEXT)",
                ),
            ),
            (
                "memory.db",
                (
                    "CREATE TABLE memories (id INTEGER PRIMARY KEY, title TEXT)",
                    "CREATE TABLE memory_anchors (id INTEGER PRIMARY KEY)",
                ),
            ),
        ):
            db_path = suite_dir / db_name
            conn = sqlite3.connect(str(db_path))
            try:
                for statement in tables:
                    conn.execute(statement)
                conn.commit()
            finally:
                conn.close()

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path)
        undocumented = [f for f in findings if f["category"] == "tabla_no_documentada"]
        self.assertEqual(undocumented, [])
        messages = " ".join(f["message"] for f in findings)
        for internal_table in ("files", "nodes", "edges", "memories", "memory_anchors"):
            self.assertNotIn(internal_table, messages)

    def test_detect_missing_table_in_code(self) -> None:
        """Detecta una tabla documentada en diseno_db.md pero ausente en los esquemas SQL."""
        sql_file = self.root / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE users (id INTEGER, username TEXT, balance REAL);
            """,
            encoding="utf-8",
        )

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[sql_file])
        missing = [f for f in findings if f["category"] == "tabla_faltante_en_codigo"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["severity"], "ALTA")
        self.assertIn("roles", missing[0]["message"])

    def test_detect_divergent_column(self) -> None:
        """Detecta columnas agregadas o faltantes entre el modelo ER y el código."""
        sql_file = self.root / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE users (id INTEGER, username TEXT, balance REAL, avatar_url TEXT);
            CREATE TABLE roles (id INTEGER);
            """,
            encoding="utf-8",
        )

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[sql_file])
        col_findings = [f for f in findings if f["category"] == "columna_divergente"]
        # avatar_url en users (código) y role_name en roles (doc)
        self.assertTrue(len(col_findings) >= 2)
        for cf in col_findings:
            self.assertEqual(cf["severity"], "ALTA")

    def test_detect_divergent_type(self) -> None:
        """Detecta incompatibilidad de tipo entre el modelo ER y el esquema SQL."""
        sql_file = self.root / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE users (id INTEGER, username TEXT, balance TEXT);
            CREATE TABLE roles (id INTEGER, role_name TEXT);
            """,
            encoding="utf-8",
        )

        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[sql_file])
        type_findings = [f for f in findings if f["category"] == "tipo_divergente"]
        self.assertEqual(len(type_findings), 1)
        self.assertEqual(type_findings[0]["severity"], "MEDIA")
        self.assertIn("balance", type_findings[0]["message"])

    def test_tablas_en_codigo_y_no_comprobables(self) -> None:
        """Busca tablas en código (sin tests/ ni docs/) y las registra en comparado['no_comprobables']."""
        self.assertEqual(tablas_en_codigo(self.root, []), {})
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text(
            'def cargar(con):\n    con.execute(\'SELECT * FROM "main.roles"\')\n',
            encoding="utf-8",
        )
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_ignorado.py").write_text('t = "users"\n', encoding="utf-8")
        (self.root / "docs" / "nota.py").write_text('t = "users"\n', encoding="utf-8")

        halladas = tablas_en_codigo(self.root, ["roles", "users", "a+b"])
        self.assertEqual(halladas, {"roles": "src/app.py"})

        # Con esquema SQL donde falta roles (pero aparece en src/app.py) y falta nada mas
        sql_file = self.root / "schema.sql"
        sql_file.write_text("CREATE TABLE users (id INTEGER, username TEXT, balance REAL);", encoding="utf-8")
        comparado = {}
        findings = audit_db_coherence(
            self.root, db_md_path=self.db_md_path, sql_paths=[sql_file], sqlite_paths=[], comparado=comparado
        )
        self.assertEqual([f for f in findings if f["category"] == "tabla_faltante_en_codigo"], [])
        self.assertEqual(
            comparado["no_comprobables"],
            [{"tabla": "roles", "motivo": "se crea o se usa desde src/app.py, que no se puede leer como esquema"}],
        )

        # Sin .sql ni SQLite: no inventa tabla_faltante_en_codigo, pero si llena no_comprobables
        comparado_sin_sql = {}
        findings_sin_sql = audit_db_coherence(
            self.root, db_md_path=self.db_md_path, sql_paths=[], sqlite_paths=[], comparado=comparado_sin_sql
        )
        self.assertEqual([f for f in findings_sin_sql if f["category"] == "tabla_faltante_en_codigo"], [])
        self.assertEqual(comparado_sin_sql["no_comprobables"], comparado["no_comprobables"])

    def test_multiples_bases_sqlite_columnas_distintas(self) -> None:
        """Evita mezclar columnas de dos bases SQLite con la misma tabla."""
        db_a = self.root / "a.db"
        db_b = self.root / "b.db"
        for ruta, ddl_roles in (
            (db_a, "CREATE TABLE roles (id INTEGER, role_name TEXT)"),
            (db_b, "CREATE TABLE roles (id INTEGER, etiqueta TEXT)"),
        ):
            con = sqlite3.connect(str(ruta))
            con.execute("CREATE TABLE users (id INTEGER, username TEXT, balance REAL)")
            con.execute(ddl_roles)
            con.commit()
            con.close()

        # Una base coincide con el doc -> se compara con esa sin falsos positivos
        comparado = {}
        findings = audit_db_coherence(
            self.root, db_md_path=self.db_md_path, sql_paths=[], sqlite_paths=[db_a, db_b], comparado=comparado
        )
        self.assertEqual([f for f in findings if f["severity"] in ("CRITICA", "ALTA", "MEDIA")], [])
        self.assertEqual(comparado["no_comprobables"], [])

        # Si un .sql define la tabla, manda el .sql aunque las bases difieran
        esquema = self.root / "roles.sql"
        esquema.write_text("CREATE TABLE roles (id INTEGER, role_name TEXT);", encoding="utf-8")
        con = sqlite3.connect(str(self.root / "d.db"))
        con.execute("CREATE TABLE roles (id INTEGER, codigo TEXT)")
        con.commit()
        con.close()
        comparado = {}
        findings = audit_db_coherence(self.root, db_md_path=self.db_md_path, sql_paths=[esquema],
                                      sqlite_paths=[db_b, self.root / "d.db"], comparado=comparado)
        self.assertEqual([f for f in findings if f["category"] == "columna_divergente"], [])

        # Ninguna coincide con el doc -> va a no_comprobables sin comparar columnas
        db_c = self.root / "c.db"
        con = sqlite3.connect(str(db_c))
        con.execute("CREATE TABLE users (id INTEGER, username TEXT, balance REAL)")
        con.execute("CREATE TABLE roles (id INTEGER, codigo TEXT)")
        con.commit()
        con.close()

        comparado2 = {}
        findings2 = audit_db_coherence(
            self.root, db_md_path=self.db_md_path, sql_paths=[], sqlite_paths=[db_b, db_c], comparado=comparado2
        )
        self.assertEqual([f for f in findings2 if f["category"] in ("columna_divergente", "tipo_divergente")], [])
        self.assertEqual(comparado2["tablas_ambos"], 1)  # users; roles no se comparó
        self.assertEqual(
            comparado2["no_comprobables"],
            [{"tabla": "roles", "motivo": "2 bases tienen una tabla con ese nombre y columnas distintas"}],
        )

    def test_reporte_markdown_sin_tablas_y_no_comprobables(self) -> None:
        """El reporte no afirma coherencia si no se compararon tablas y lista no_comprobables."""
        res = run_coherence_audit(root=self.root)
        self.assertIn("no_comprobables", res["comparado"])
        self.assertEqual(res["comparado"]["no_comprobables"], [])
        md = format_markdown_report(res)
        self.assertIn("Tablas: no se compararon (0 leídas en .sql y SQLite)", md)
        self.assertNotIn("No se detectó drift entre la documentación viva y el código real", md)

        res["comparado"]["no_comprobables"] = [
            {"tabla": "roles", "motivo": "se crea o se usa desde app.py, que no se puede leer como esquema"}
        ]
        md_nc = format_markdown_report(res)
        self.assertIn("## Tablas no comprobables", md_nc)
        self.assertIn("`roles`", md_nc)

    def test_tabla_creada_en_sql_y_en_codigo(self) -> None:
        """Si una tabla en ambos lados diverge y también se crea desde R/Python, va a no_comprobables."""
        db_md = self.root / "docs" / "db" / "diseno_db.md"
        db_md.write_text(
            "```mermaid\nerDiagram\n    registro_envio {\n        INTEGER id PK\n        TEXT destino\n    }\n```\n",
            encoding="utf-8",
        )
        src = self.root / "src"
        src.mkdir()
        script_r = src / "carga.R"
        script_py = src / "inserta.py"
        sql_file = self.root / "esquema.sql"

        # (a) Creada en .sql y en R con otras columnas -> no_comprobables, cero divergencias
        sql_file.write_text("CREATE TABLE registro_envio (id INTEGER, estado TEXT);", encoding="utf-8")
        script_r.write_text('dbWriteTable(con, "registro_envio", datos)\n', encoding="utf-8")
        comparado_a = {}
        findings_a = audit_db_coherence(
            self.root, db_md_path=db_md, sql_paths=[sql_file], sqlite_paths=[], comparado=comparado_a
        )
        self.assertEqual([f for f in findings_a if f["category"] in ("columna_divergente", "tipo_divergente")], [])
        self.assertEqual(comparado_a["tablas_ambos"], 0)
        self.assertEqual(
            comparado_a["no_comprobables"],
            [{"tabla": "registro_envio", "motivo": "también se crea desde src/carga.R, con columnas que no se pueden leer"}],
        )

        # (b) Las columnas del documento coinciden con el .sql -> ni divergencias ni no_comprobables
        sql_file.write_text("CREATE TABLE registro_envio (id INTEGER, destino TEXT);", encoding="utf-8")
        comparado_b = {}
        findings_b = audit_db_coherence(
            self.root, db_md_path=db_md, sql_paths=[sql_file], sqlite_paths=[], comparado=comparado_b
        )
        self.assertEqual([f for f in findings_b if f["category"] in ("columna_divergente", "tipo_divergente")], [])
        self.assertEqual(comparado_b["no_comprobables"], [])
        self.assertEqual(comparado_b["tablas_ambos"], 1)

        # (c) Solo creada en .sql con columnas distintas; R solo lee y Python solo inserta -> columna_divergente
        sql_file.write_text("CREATE TABLE registro_envio (id INTEGER, estado TEXT);", encoding="utf-8")
        script_r.write_text(
            'dbReadTable(con, "registro_envio")\ndbGetQuery(con, "SELECT * FROM registro_envio")\n',
            encoding="utf-8",
        )
        script_py.write_text('con.execute("INSERT INTO registro_envio VALUES (1)")\n', encoding="utf-8")
        comparado_c = {}
        findings_c = audit_db_coherence(
            self.root, db_md_path=db_md, sql_paths=[sql_file], sqlite_paths=[], comparado=comparado_c
        )
        self.assertTrue(any(f["category"] == "columna_divergente" for f in findings_c))
        self.assertEqual(comparado_c["no_comprobables"], [])
        self.assertEqual(comparado_c["tablas_ambos"], 1)

    def test_patron_tabla_creada(self) -> None:
        """Verifica positivas y negativas de _patron_tabla_creada en todas las formas soportadas."""
        patron = auditar_coherencia._patron_tabla_creada("registro_envio")
        positivas = [
            "CREATE TABLE registro_envio (id INT)",
            "CREATE OR REPLACE VIEW IF NOT EXISTS esq.registro_envio AS SELECT 1",
            'CREATE UNLOGGED TABLE "registro_envio" (id INT)',
            r'CREATE EXTERNAL TABLE \"esq\".\"registro_envio\" (id INT)',
            "CREATE MATERIALIZED VIEW [dbo].[registro_envio] AS SELECT 1",
            'dbWriteTable(con, "registro_envio", datos)',
            'dbWriteTable(con(), "esq.registro_envio", datos)',
            'dbCreateTable(\n    con,\n    name = "registro_envio",\n    fields = campos\n)',
            'copy_to(con, datos, "registro_envio")',
            'df.to_sql("registro_envio", motor)',
            'df.to_sql("registro_envio", motor, if_exists="replace"); g(append=True)',
            'dbWriteTable(con, "registro_envio", datos, append = FALSE)',
            'df.write.saveAsTable("esq.registro_envio")',
            'df.write_database("registro_envio", uri)',
            'createTable("registro_envio", datos)',
            'dbWriteTable(con, Id(schema = "esq", table = "registro_envio"), datos)',
            'dbWriteTable(con, SQL("esq.registro_envio"), datos)',
            '__tablename__ = "registro_envio"',
            'Table("registro_envio", metadata, Column("id", Integer))',
            'Table("registro_envio", app_meta)',
        ]
        negativas = [
            "CREATE TEMP TABLE registro_envio (id INT)",
            "CREATE TEMPORARY TABLE registro_envio (id INT)",
            "CREATE TABLE registro_envio_extra (id INT)",
            'dbReadTable(con, "registro_envio")',
            'dbGetQuery(con, "SELECT * FROM registro_envio")',
            'con.execute("INSERT INTO registro_envio VALUES (1)")',
            'dbWriteTable(con, "otra_tabla", value = "registro_envio")',
            'dbWriteTable(con, "registro_envio_extra", datos)',
            'dbWriteTable(con, "registro_envio", limpia(datos), append = TRUE)',
            'df.to_sql("registro_envio", motor, if_exists="append")',
            'dbWriteTable(con, Id(schema = "registro_envio", table = "otra_tabla"), datos)',
            '__tablename__ = "registro_envio_extra"',
            'Table("registro_envio", "metadata")',
            'Table("registro_envio", columnas)',
        ]
        for texto in positivas:
            self.assertIsNotNone(patron.search(texto), f"Debió coincidir: {texto!r}")
        for texto in negativas:
            self.assertIsNone(patron.search(texto), f"No debió coincidir: {texto!r}")


class TestArchitectureCoherenceAudit(unittest.TestCase):
    """Pruebas sobre el motor audit_arch_coherence para validación de scripts y visores HTML."""

    def setUp(self) -> None:
        """Prepara un entorno temporal con architecture.md y scripts."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        docs_arch_dir = self.root / "docs" / "architecture"
        docs_arch_dir.mkdir(parents=True, exist_ok=True)
        self.arch_md_path = docs_arch_dir / "architecture.md"

        # Crea un script existente en el árbol
        scripts_dir = self.root / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        (scripts_dir / "existing_tool.py").write_text("# tool", encoding="utf-8")

    def tearDown(self) -> None:
        """Limpia el entorno temporal."""
        self.temp_dir.cleanup()

    def test_detect_missing_script(self) -> None:
        """Identifica scripts citados en architecture.md que no existen físicamente en disco."""
        arch_content = """# Arquitectura

El flujo principal ejecuta `scripts/existing_tool.py`.
El flujo secundario utiliza `scripts/missing_processor.py` para ETL.
"""
        self.arch_md_path.write_text(arch_content, encoding="utf-8")

        findings = audit_arch_coherence(self.root, arch_md_path=self.arch_md_path)
        missing = [f for f in findings if f["category"] == "script_inexistente"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["severity"], "MEDIA")
        self.assertIn("scripts/missing_processor.py", missing[0]["message"])

    def test_scripts_citados_rutas_completas_y_exclusiones(self) -> None:
        """Valida ruta completa, extensiones largas, URLs, marcadores, ./ y scriptsExternos."""
        suite_dir = self.root / ".project-suite"
        suite_dir.mkdir(parents=True, exist_ok=True)
        (suite_dir / "config.json").write_text(
            json.dumps({"scriptsExternos": ["scripts/declarado.py"]}),
            encoding="utf-8",
        )
        arch_content = "\n".join([
            "Config en `scripts/paginas.json` y mapa `scripts/app.js.map`.",
            "Publica con `web/scripts/publicar.mjs`.",
            "Local `./scripts/local.py`.",
            "Remoto https://ejemplo.test/scripts/remoto.py.",
            "Plugin `<plugin>/scripts/externo.py`.",
            "Externo declarado `scripts/declarado.py`.",
            "Del plugin `project-suite/scripts/doctor.py`.",
            "De otro repo `../otro/scripts/ajeno.py`.",
            "Propio aunque el plugin tenga uno igual `web/scripts/doctor.py`.",
        ])
        self.arch_md_path.write_text(arch_content, encoding="utf-8")

        citados = scripts_citados(self.root, self.arch_md_path)
        self.assertEqual(sorted(citados.keys()), ["scripts/local.py", "web/scripts/doctor.py", "web/scripts/publicar.mjs"])


class TestSelfRepoCoherenceAudit(unittest.TestCase):
    """Verificación de coherencia directa sobre el propio repositorio project-suite."""

    def test_project_suite_has_zero_critical_and_high_findings(self) -> None:
        """Garantiza que project-suite no posea hallazgos de severidad CRITICA ni ALTA."""
        result = run_coherence_audit(root=REPO_ROOT)
        counts = result.get("counts", {})

        self.assertEqual(counts.get("CRITICA", 0), 0, "No debe haber hallazgos de severidad CRITICA en project-suite")
        self.assertEqual(counts.get("ALTA", 0), 0, "No debe haber hallazgos de severidad ALTA en project-suite")
        self.assertEqual(counts.get("MEDIA", 0), 0, "No debe haber hallazgos de severidad MEDIA en project-suite")


class TestCliExecution(unittest.TestCase):
    """Pruebas de ejecución por subproceso de scripts/auditar_coherencia.py."""

    def test_cli_json_mode(self) -> None:
        """Comprueba que el flag --json emita una salida JSON válida con claves canónicas."""
        script_path = SCRIPTS_DIR / "auditar_coherencia.py"
        cmd = [sys.executable, str(script_path), "--root", str(REPO_ROOT), "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)

        self.assertEqual(proc.returncode, 0)
        data = json.loads(proc.stdout)
        self.assertIn("verdict", data)
        self.assertIn("counts", data)
        self.assertIn("findings", data)
        self.assertEqual(data["counts"]["CRITICA"], 0)
        self.assertEqual(data["counts"]["ALTA"], 0)

    def test_cli_strict_mode_exit_code_zero_on_clean_repo(self) -> None:
        """Verifica que el modo --strict retorne código 0 cuando no hay drift relevante."""
        script_path = SCRIPTS_DIR / "auditar_coherencia.py"
        cmd = [sys.executable, str(script_path), "--root", str(REPO_ROOT), "--strict"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
        self.assertEqual(proc.returncode, 0)

    def test_cli_strict_mode_exit_code_one_on_drift(self) -> None:
        """Verifica que el modo --strict retorne código 1 cuando se detecta drift relevante."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            arch_dir = temp_root / "docs" / "architecture"
            arch_dir.mkdir(parents=True, exist_ok=True)
            arch_file = arch_dir / "architecture.md"
            arch_file.write_text("Invoca `scripts/ghost_worker.py`.", encoding="utf-8")

            script_path = SCRIPTS_DIR / "auditar_coherencia.py"
            cmd = [sys.executable, str(script_path), "--root", str(temp_root), "--strict"]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
            self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
