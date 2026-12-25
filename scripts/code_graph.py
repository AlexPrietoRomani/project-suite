#!/usr/bin/env python3
"""Archivo: code_graph.py
Autor: project-suite

Descripcion:
    Indice incremental SQLite (WAL) del grafo de codigo de un repositorio:
    archivos, simbolos (nodos) y aristas (imports, llamadas, herencia,
    decoradores, referencias SQL...). Extrae con `ast` para Python y con
    regex sobre texto limpio de comentarios/strings para el resto de
    lenguajes, sin dependencias externas. Expone consultas transitivas
    (`WITH RECURSIVE`) de callers/callees/impacto/camino y una CLI minima.

Acciones Principales:
    - Sincroniza el indice de forma perezosa e incremental (`sync_graph`).
    - Resuelve `edges.dst_id` contra `nodes(name|qualname)` tras indexar.
    - Responde consultas de grafo y vecindarios para `memory_store` y el MCP.

Estructura Interna:
    - `sync_graph`: recorre el arbol y mantiene `files`/`nodes`/`edges` al dia.
    - `query_callers` / `query_callees` / `query_impact` / `query_path`: grafo.
    - `get_neighborhood` / `get_existing_anchors`: apoyo a `memory_store.py`.
    - `main`: subcomandos `index`, `callers`, `callees`, `impact`, `dead-code`, `path`.

Entradas / Dependencias:
    - Arbol de archivos bajo `root`; solo biblioteca estandar.

Salidas / Efectos:
    - Base SQLite en `root/.project-suite/codegraph.db` (scope local) o en
      `~/.project-suite/graphs/<repo_id>.db` (scope global).

Ejecucion:
    python scripts/code_graph.py index --root . [--scope local|global] [--json]
    python scripts/code_graph.py callers --root . --target run --depth 2
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import posixpath
import re
import sqlite3
import subprocess
import sys
from collections import deque
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from locks import atomic_write_text  # noqa: E402

IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "dist",
        "build",
        ".opencode",
        ".project-suite",
        ".worktrees",
    }
)

SUPPORTED_EXTENSIONS = frozenset(
    {".py", ".js", ".mjs", ".ts", ".tsx", ".rs", ".r", ".sql", ".astro"}
)

EXTRACTOR_VERSION = "1.19.2"
UNCONFIRMED_NOTE = "sin confirmar: {count} llamadas a `{name}` sin destino claro; revisalas con grep"
PROMPT_INDEX_FILENAME = "codegraph-prompt-index.json"

LANG_BY_EXT: dict[str, str] = {
    ".py": "py",
    ".js": "js",
    ".mjs": "js",
    ".ts": "ts",
    ".tsx": "tsx",
    ".rs": "rs",
    ".r": "R",
    ".sql": "sql",
    ".astro": "astro",
}

MAX_SIGNATURE_CHARS = 200

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS files(
    path TEXT PRIMARY KEY,
    lang TEXT,
    mtime_ns INTEGER,
    size INTEGER,
    sha256 TEXT
);
CREATE TABLE IF NOT EXISTS nodes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
    name TEXT NOT NULL,
    qualname TEXT NOT NULL,
    kind TEXT NOT NULL,
    line_start INTEGER,
    line_end INTEGER,
    signature TEXT,
    docstring TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS edges(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
    src_file TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
    dst_name TEXT NOT NULL,
    dst_id INTEGER,
    kind TEXT NOT NULL,
    line INTEGER,
    via TEXT DEFAULT '',
    origin TEXT DEFAULT '',
    ambiguous INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nodes_file_path ON nodes(file_path);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_qualname ON nodes(qualname);
CREATE INDEX IF NOT EXISTS idx_edges_src_id ON edges(src_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst_name ON edges(dst_name);
CREATE INDEX IF NOT EXISTS idx_edges_dst_id ON edges(dst_id);
CREATE INDEX IF NOT EXISTS idx_edges_src_file ON edges(src_file);
"""

# ---------------------------------------------------------------------------
# Rutas, conexion y esquema
# ---------------------------------------------------------------------------


def resolve_repo_id(root: Path) -> str:
    """Calcula un identificador estable y sin colisiones para un repositorio.

    Args:
        root (Path): Raiz del repositorio.

    Returns:
        str: `"<nombre>-<hash8>"` sobre la ruta resuelta en minusculas.
    """
    resolved = Path(root).resolve()
    suffix = hashlib.sha1(str(resolved).lower().encode("utf-8")).hexdigest()[:8]
    return f"{resolved.name}-{suffix}"


def resolve_graph_db_path(root: Path, scope: str = "local") -> Path:
    """Resuelve la ruta de la base del grafo segun el alcance.

    Args:
        root (Path): Raiz del repositorio.
        scope (str): `"local"` (dentro del repo) o `"global"` (en el HOME).

    Returns:
        Path: Ruta de `codegraph.db` (local) o de `<repo_id>.db` (global).
    """
    if scope == "global":
        return Path.home() / ".project-suite" / "graphs" / f"{resolve_repo_id(root)}.db"
    return Path(root) / ".project-suite" / "codegraph.db"


def _resolve_db_path(root: Path, scope: str, db_path: Path | None) -> Path:
    """Prioriza `db_path` explicito sobre la ruta derivada del alcance."""
    return Path(db_path) if db_path is not None else resolve_graph_db_path(root, scope)


def _connect(db_path: Path) -> sqlite3.Connection:
    """Abre la base con WAL/`busy_timeout`/FK activados y el esquema creado.

    Args:
        db_path (Path): Ruta del archivo SQLite.

    Returns:
        sqlite3.Connection: Conexion lista para usar.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.executescript(_SCHEMA_SQL)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(edges)")}
    if "via" not in columns:
        conn.execute("ALTER TABLE edges ADD COLUMN via TEXT DEFAULT ''")
    if "origin" not in columns:
        conn.execute("ALTER TABLE edges ADD COLUMN origin TEXT DEFAULT ''")
        conn.execute("ALTER TABLE edges ADD COLUMN ambiguous INTEGER DEFAULT 0")
    node_columns = {row[1] for row in conn.execute("PRAGMA table_info(nodes)")}
    if "docstring" not in node_columns:
        conn.execute("ALTER TABLE nodes ADD COLUMN docstring TEXT DEFAULT ''")
    try:
        fts_columns = {row[1] for row in conn.execute("PRAGMA table_info(nodes_fts)")}
        if not {"name", "qualname", "file_path", "signature", "docstring"} <= fts_columns:
            if fts_columns:
                conn.execute("DROP TABLE nodes_fts")
            conn.execute("CREATE VIRTUAL TABLE nodes_fts USING fts5(name, qualname, file_path, signature, docstring)")
            for row in conn.execute("SELECT id,name,qualname,file_path,signature,docstring FROM nodes").fetchall():
                conn.execute(
                    "INSERT INTO nodes_fts(rowid,name,qualname,file_path,signature,docstring) VALUES (?,?,?,?,?,?)",
                    (row[0], _split_identifier_tokens(row[1]), row[2], _split_identifier_tokens(row[3]), row[4], row[5]),
                )
    except sqlite3.OperationalError:
        # SQLite builds without FTS5 retain the indexed nodes table for LIKE fallback.
        pass
    return conn


def _open_synced(
    root: Path, scope: str, db_path: Path | None
) -> tuple[sqlite3.Connection, Path]:
    """Sincroniza el indice (perezoso) y devuelve una conexion abierta."""
    resolved_db = _resolve_db_path(root, scope, db_path)
    sync_graph(root, db_path=resolved_db, scope=scope)
    return _connect(resolved_db), resolved_db


# ---------------------------------------------------------------------------
# Limpieza de texto (comentarios/strings) para extractores regex
# ---------------------------------------------------------------------------

_FAMILY_LINE_COMMENT: dict[str, str] = {"js": "//", "rs": "//", "r": "#", "sql": "--"}
_FAMILY_QUOTES: dict[str, str] = {
    "js": "'\"`",
    "rs": "'\"",
    "r": "'\"",
    "sql": "'\"",
}


def _family(lang: str) -> str:
    """Mapea un lenguaje normalizado a su familia de limpieza."""
    lowered = lang.lower()
    if lowered in {"js", "ts", "tsx", "astro"}:
        return "js"
    if lowered == "rs":
        return "rs"
    if lowered == "r":
        return "r"
    if lowered == "sql":
        return "sql"
    return "js"


def _clean_text(text: str, family: str, strip_strings: bool) -> str:
    """Blanquea comentarios (y opcionalmente strings) conservando saltos de linea.

    El resultado tiene la misma longitud y las mismas posiciones que la
    entrada, de modo que los numeros de linea calculados sobre el texto
    limpio coinciden con el original.

    Args:
        text (str): Codigo fuente.
        family (str): Familia de sintaxis (`js`, `rs`, `r`, `sql`).
        strip_strings (bool): Si blanquea tambien el contenido de los literales.

    Returns:
        str: Texto limpio con espacios donde habia comentarios/strings.
    """
    line_comment = _FAMILY_LINE_COMMENT.get(family, "//")
    quotes = _FAMILY_QUOTES.get(family, "'\"`")
    allow_block = family in {"js", "rs", "sql"}
    out = list(text)
    length = len(text)
    i = 0

    def blank(start: int, end: int) -> None:
        for pos in range(start, end):
            if out[pos] != "\n":
                out[pos] = " "

    def scan_string(start: int) -> int:
        """Devuelve el fin (exclusivo) del literal `'...'`/`"..."` en `start`."""
        quote = text[start]
        j = start + 1
        while j < length:
            if text[j] == "\\" and family != "sql":
                j += 2
                continue
            if text[j] == quote:
                if family == "sql" and j + 1 < length and text[j + 1] == quote:
                    j += 2
                    continue
                return j + 1
            if text[j] == "\n":
                return j
            j += 1
        return length

    def process_template_expr(start: int) -> int:
        """Procesa el interior de un `${...}`; devuelve tras la `}` de cierre.

        Preserva el codigo (llaves anidadas incluidas); solo blanquea
        comentarios y, si `strip_strings`, los literales internos.
        """
        depth = 1
        pos = start
        while pos < length:
            if allow_block and text.startswith("/*", pos):
                end = text.find("*/", pos + 2)
                end = length if end < 0 else end + 2
                blank(pos, end)
                pos = end
                continue
            if text.startswith(line_comment, pos):
                end = text.find("\n", pos)
                end = length if end < 0 else end
                blank(pos, end)
                pos = end
                continue
            char = text[pos]
            if char in ("'", '"'):
                end = scan_string(pos)
                if strip_strings:
                    blank(pos, end)
                pos = end
                continue
            if char == "`":
                pos = process_template(pos)
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    if strip_strings:
                        blank(pos, pos + 1)
                    return pos + 1
            pos += 1
        return pos

    def process_template(start: int) -> int:
        """Procesa un template literal; preserva el codigo de cada `${...}`.

        shortcut: sin expresiones `${}` anidadas via llaves en strings del
        literal externo; se resuelve por escape y por el escaneo de expr.
        """
        pos = start + 1
        segment_start = start
        while pos < length:
            char = text[pos]
            if char == "\\" and family != "sql":
                pos += 2
                continue
            if char == "`":
                if strip_strings:
                    blank(segment_start, pos + 1)
                return pos + 1
            if char == "$" and pos + 1 < length and text[pos + 1] == "{":
                if strip_strings:
                    blank(segment_start, pos + 2)
                pos = process_template_expr(pos + 2)
                segment_start = pos
                continue
            pos += 1
        if strip_strings:
            blank(segment_start, length)
        return length

    while i < length:
        char = text[i]
        if allow_block and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = length if end < 0 else end + 2
            blank(i, end)
            i = end
            continue
        if text.startswith(line_comment, i):
            end = text.find("\n", i)
            end = length if end < 0 else end
            blank(i, end)
            i = end
            continue
        if char == "`" and "`" in quotes:
            i = process_template(i)
            continue
        if char in quotes:
            end = scan_string(i)
            if strip_strings:
                blank(i, end)
            i = end
            continue
        i += 1
    return "".join(out)


def _line_at(text: str, pos: int) -> int:
    """Calcula la linea (1-based) de una posicion dentro del texto."""
    return text.count("\n", 0, pos) + 1


def _line_text(text: str, pos: int) -> str:
    """Extrae la linea completa que contiene la posicion, recortada."""
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    line = text[start : end if end >= 0 else len(text)]
    return line.strip()[:MAX_SIGNATURE_CHARS]


def _split_identifier_tokens(text: str) -> str:
    """Separa identificadores en sub-tokens conservando el token original.

    Ej.: `verificar_cobertura` -> `"verificar_cobertura verificar cobertura"`;
    `rotuloDeMetodos` -> `"rotuloDeMetodos rotulo de metodos"`.
    """
    if not text:
        return ""
    originals: list[str] = []
    sub_tokens: list[str] = []
    for chunk in re.findall(r"[\w$]+", text, flags=re.UNICODE):
        originals.append(chunk)
        spaced = re.sub(
            r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", chunk
        )
        for piece in re.split(r"[_$]+", spaced):
            if piece:
                sub_tokens.append(piece.lower())
    return " ".join([*originals, *sub_tokens])


def _truncate(text: str) -> str:
    """Colapsa espacios y acota una firma a `MAX_SIGNATURE_CHARS` caracteres."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    return collapsed if len(collapsed) <= MAX_SIGNATURE_CHARS else collapsed[:MAX_SIGNATURE_CHARS]


# ---------------------------------------------------------------------------
# Extractores: devuelven (nodes, edges) con src_key = qualname origen o None
# ---------------------------------------------------------------------------


def _node(
    name: str,
    qualname: str,
    kind: str,
    line_start: int,
    line_end: int,
    signature: str = "",
    docstring: str = "",
) -> dict:
    """Construye un nodo crudo listo para enlazar e insertar."""
    return {
        "name": name,
        "qualname": qualname,
        "kind": kind,
        "line_start": line_start,
        "line_end": line_end,
        "signature": _truncate(signature),
        "docstring": docstring,
    }


def _edge(src_key: str | None, dst_name: str, kind: str, line: int, origin: str = "") -> dict:
    """Construye una arista cruda; `src_key` se resuelve a `src_id` al insertar.

    `origin` dice de donde sale el nombre segun el propio archivo: ruta importada
    (`pkg.mod.f` en Python, `./mod#f` en JS), `ATTR` si cuelga de un objeto
    desconocido, `SELF` si cuelga de self/this, `STAR` si hay `import *`, o vacio.
    """
    return {"src_key": src_key, "dst_name": dst_name, "kind": kind, "line": line, "origin": origin}


ATTR, SELF, STAR = "@attr", "@self", "@star"


def _python_imports(tree: ast.AST) -> tuple[dict[str, str], bool]:
    """Devuelve {nombre local: ruta importada} y si hay algun `import *`."""
    bound: dict[str, str] = {}
    star = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                bound[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    star = True
                    continue
                path = ".".join(part for part in (node.module, alias.name) if part)
                bound[alias.asname or alias.name] = "." * node.level + path
    return bound, star


def _python_origin(expr: ast.expr, bound: dict[str, str], star: bool) -> str:
    """Clasifica el origen de una expresion invocable (ver `_edge`)."""
    while isinstance(expr, ast.Subscript):
        expr = expr.value
    attrs: list[str] = []
    root = expr
    while isinstance(root, ast.Attribute):
        attrs.insert(0, root.attr)
        root = root.value
    if isinstance(root, ast.Name):
        if root.id in bound:
            return ".".join([bound[root.id], *attrs])
        if not attrs:
            return STAR if star else ""
        if root.id in ("self", "cls") and len(attrs) == 1:
            return SELF
    return ATTR


def _call_target_name(func: ast.expr) -> str:
    """Extrae el nombre destino de una expresion invocable de Python."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Call):
        return _call_target_name(func.func)
    if isinstance(func, ast.Subscript):
        return _call_target_name(func.value)
    return ast.unparse(func) if hasattr(ast, "unparse") else ""


MODULE_NAME = "<module>"


def _extract_python(text: str) -> tuple[list[dict], list[dict]]:
    """Extrae nodos y aristas de Python recorriendo el AST con contexto.

    Emite aristas `REFERENCES` cuando un `ast.Name` en carga coincide con un
    simbolo definido en el mismo archivo (tablas de despacho, callbacks),
    ademas de las llamadas. El contexto de nivel superior es el nodo modulo
    (`<module>`), salvo en los imports, que conservan `src_id` nulo.
    """
    tree = ast.parse(text)
    nodes: list[dict] = []
    edges: list[dict] = []
    references: list[tuple[str | None, str, int]] = []
    bound, star = _python_imports(tree)

    def visit(
        node: ast.AST, prefix: str, ctx: str | None, parent_is_class: bool
    ) -> None:
        """Visita un nodo del AST manteniendo cualificado y contexto actual."""
        if isinstance(node, ast.ClassDef):
            qualname = f"{prefix}{node.name}"
            bases = ", ".join(ast.unparse(base) for base in node.bases)
            nodes.append(
                _node(
                    node.name,
                    qualname,
                    "class",
                    node.lineno,
                    node.end_lineno or node.lineno,
                    f"({bases})" if bases else (node.name + "()"),
                )
            )
            for base in node.bases:
                edges.append(
                    _edge(qualname, _call_target_name(base), "INHERITS", node.lineno, _python_origin(base, bound, star))
                )
            for decorator in node.decorator_list:
                edges.append(
                    _edge(qualname, _call_target_name(decorator), "DECORATES", node.lineno, _python_origin(decorator, bound, star))
                )
            for child in node.body:
                visit(child, f"{qualname}.", qualname, True)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = f"{prefix}{node.name}"
            kind = "method" if parent_is_class else "function"
            signature = f"({ast.unparse(node.args)})"
            if node.returns is not None:
                signature += f" -> {ast.unparse(node.returns)}"
            nodes.append(
                _node(
                    node.name,
                    qualname,
                    kind,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    signature,
                    ast.get_docstring(node) or "",
                )
            )
            for decorator in node.decorator_list:
                edges.append(
                    _edge(qualname, _call_target_name(decorator), "DECORATES", node.lineno, _python_origin(decorator, bound, star))
                )
            for stmt in node.body:
                visit(stmt, f"{qualname}.", qualname, False)
            return
        if isinstance(node, ast.Import):
            src_key = None if ctx == MODULE_NAME else ctx
            for alias in node.names:
                edges.append(_edge(src_key, alias.name, "IMPORTS", node.lineno, alias.name))
            return
        if isinstance(node, ast.ImportFrom):
            src_key = None if ctx == MODULE_NAME else ctx
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                dst = f"{module}.{alias.name}" if module.strip(".") else alias.name
                path = ".".join(part for part in (node.module, alias.name) if part)
                edges.append(_edge(src_key, dst, "IMPORTS", node.lineno, "." * node.level + path))
            return
        if isinstance(node, ast.Call):
            dst = _call_target_name(node.func)
            if dst:
                edges.append(_edge(ctx, dst, "CALLS", node.lineno, _python_origin(node.func, bound, star)))
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            references.append((ctx, node.id, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, prefix, ctx, False)

    for stmt in tree.body:
        visit(stmt, "", MODULE_NAME, False)

    defined_names = {node["name"] for node in nodes}
    seen_references: set[tuple[str | None, str, int]] = set()
    for ctx_key, name, line in references:
        key = (ctx_key, name, line)
        if name in defined_names and key not in seen_references:
            seen_references.add(key)
            edges.append(_edge(ctx_key, name, "REFERENCES", line))
    return nodes, edges


_JS_FROM_RE = re.compile(
    r"""(?m)^\s*(?:import|export)\s[^'"]*?\bfrom\s+['"]([^'"]+)['"]"""
)
_JS_BARE_IMPORT_RE = re.compile(r"""(?m)^\s*import\s+['"]([^'"]+)['"]""")
_JS_REQUIRE_RE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
_JS_DYNAMIC_IMPORT_RE = re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)""")
_JS_CLASS_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+"
    r"([A-Za-z_$][\w$]*)\s*(?:extends\s+([A-Za-z_$][\w$.]*))?"
    r"\s*(?:implements\s+([^\{]+))?"
)
_JS_FUNCTION_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*"
    r"([A-Za-z_$][\w$]*)\s*(?:<[^()<>][^()]*>)?\s*(\([^)]*\))"
)
_JS_VARIABLE_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)"
    r"\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b[^\n]*|(\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)"
)
_JS_TYPE_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+)?(interface|type|enum)\s+([A-Za-z_$][\w$]*)"
    r"\s*(?:extends\s+([A-Za-z_$][\w$.]*(?:\s*,\s*[A-Za-z_$][\w$.]*)*))?"
)
_JS_METHOD_RE = re.compile(
    r"(?m)^[ \t]{2,}(?:public\s+|private\s+|protected\s+|static\s+|async\s+|get\s+|set\s+)*"
    r"([A-Za-z_$][\w$]*)\s*(\([^)]*\))\s*(?::[^\{]+)?\{"
)
_JS_INLINE_METHOD_RE = re.compile(
    r"[{,]\s*([A-Za-z_$][\w$]*)\s*(\([^)]*\))\s*(?::[^{}]+)?\s*\{"
)
_JS_ARROW_RE = re.compile(r"(?m)^[ \t]*(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*(?:async\s*)?(?:\(([^\n]*?)\)|([A-Za-z_$][\w$]*))\s*(?::\s*([^=\n]+))?=>")
_JS_FUNCTION_VALUE_RE = re.compile(r"(?m)^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?function\s*\(([^)]*)\)")
_JS_TYPE_DECL_RE = re.compile(r"(?m)^[ \t]*(?:export\s+)?(?:declare\s+)?(interface|type|enum)\s+([A-Za-z_$][\w$]*)")
_JS_TYPED_RE = re.compile(r"\b[A-Za-z_$][\w$]*\s*:\s*([A-Z][A-Za-z_$][\w$]*)|\)\s*:\s*([A-Z][A-Za-z_$][\w$]*)|\b(?:extends|implements)\s+([A-Z][A-Za-z_$][\w$]*)|<[A-Z][\w$]*(?:\s*,\s*[^>]*)?>")
_CALL_RE = re.compile(r"([A-Za-z_$][\w$]*)\s*(?:<[^()<>][^()]*>)?\s*\(")
_RECEIVER_RE = re.compile(r"(?:([A-Za-z_$][\w$]*)|[)\]])?\s*(?:\?\.|\.|::)\s*$")
_JS_BINDING_RE = re.compile(
    r"""(?m)^\s*import\s+([^'"();]+?)\s+from\s+['"]([^'"]+)['"]"""
    r"""|^\s*(?:const|let|var)\s+([^=;]+?)\s*=\s*(?:await\s+import|require)\(\s*['"]([^'"]+)['"]"""
)
_JS_KEYWORDS = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "catch",
        "else",
        "function",
        "return",
        "do",
        "try",
        "new",
        "typeof",
        "await",
        "class",
        "super",
    }
)

_RS_USE_RE = re.compile(r"(?m)^[ \t]*(?:pub(?:\([^)]*\))?\s+)?use\s+([^;]+);")
_RS_SYMBOL_RE = re.compile(
    r"(?m)^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(fn|struct|enum|trait|mod|impl|type|const|static)"
    r"\s+([A-Za-z_]\w*)"
)
_RS_IMPL_FOR_RE = re.compile(
    r"(?m)^[ \t]*impl\s*(?:<[^>]*>)?\s*([A-Za-z_][\w:]*)"
    r"(?:\s+for\s+([A-Za-z_][\w:]*(?:<[^>]*>)?))?"
)
_RS_EXTENDS_RE = re.compile(r"\bwhere\b")
_R_LIB_RE = re.compile(r'''(?m)^[ \t]*(?:library|require)\(\s*["']?([\w.]+)["']?\s*\)''')
_R_SOURCE_RE = re.compile(r'''(?m)^[ \t]*source\(\s*["']([^"']+)["']''')
_R_FUNC_RE = re.compile(
    r"(?m)^[ \t]*([A-Za-z.][\w.]*)\s*(?:<-|=)\s*function\s*(\([^)]*\))"
)
_R_SET_RE = re.compile(r'''(?m)^[ \t]*set(?:Class|Generic|Method)\(\s*["']([\w.]+)["']''')
_SQL_OBJECT_RE = re.compile(
    r"(?im)^[ \t]*create\s+(?:or\s+replace\s+)?"
    r"(table|view|materialized\s+view|index|schema|function|procedure|trigger|sequence)"
    r"\s+(?:if\s+not\s+exists\s+)?([\w.\"`\[\]]+)"
)
_SQL_REFERENCE_RE = re.compile(r"(?i)\breferences\s+([\w.\"`\[\]]+)")
_SQL_FROM_RE = re.compile(r"(?i)\b(?:from|join|into|update)\s+([\w.\"`\[\]]+)")

_RS_KEYWORDS = frozenset(
    {"if", "for", "while", "return", "match", "else", "unsafe", "move", "impl", "fn"}
)
_R_KEYWORDS = frozenset(
    {"if", "for", "while", "return", "function", "library", "require", "source"}
)


def _calls_from_cleaned(
    cleaned: str,
    symbols: list[dict],
    symbol_positions: dict[int, str],
    keywords: frozenset[str],
    call_kind: str = "CALLS",
    bound: dict[str, str] | None = None,
) -> list[dict]:
    """Genera aristas de llamada atribuyendo cada llamada al simbolo previo.

    Las llamadas sin simbolo previo se atribuyen al nodo modulo del archivo.
    """
    edges: list[dict] = []
    ordered = sorted(symbols, key=lambda item: item["_pos"])
    qualnames_by_pos = [
        (item["_pos"], item["qualname"], _line_at(cleaned, item["_pos"]))
        for item in ordered
    ]

    # Profundidad de llaves antes de cada posicion (los strings ya estan
    # blanqueados): a profundidad 0 la llamada es de nivel superior.
    brace_depths = [0] * (len(cleaned) + 1)
    depth = 0
    for idx, char in enumerate(cleaned):
        brace_depths[idx] = depth
        if char == "{":
            depth += 1
        elif char == "}" and depth > 0:
            depth -= 1
    brace_depths[len(cleaned)] = depth

    def enclosing(pos: int) -> tuple[str, int]:
        """Devuelve (qualname, linea) del ultimo simbolo previo o el modulo."""
        current: tuple[str, int] = (MODULE_NAME, -1)
        for start, qualname, line in qualnames_by_pos:
            if start > pos:
                break
            current = (qualname, line)
        return current

    for match in _CALL_RE.finditer(cleaned):
        name = match.group(1)
        if name in keywords:
            continue
        if match.start(1) in symbol_positions:
            continue
        prefix = cleaned[max(0, match.start(1) - 24) : match.start(1)]
        if re.search(r"\bfunction\s*\*?\s*$", prefix):
            continue
        src_key, src_line = enclosing(match.start(1))
        call_line = _line_at(cleaned, match.start(1))
        # Nivel superior (profundidad 0 y otro renglon) cuelga del modulo;
        # el cuerpo de una sola linea (R, arrow sin llaves) comparte renglon.
        if brace_depths[match.start(1)] == 0 and src_line != call_line:
            src_key = MODULE_NAME
        receiver = _RECEIVER_RE.search(cleaned, max(0, match.start(1) - 80), match.start(1))
        if receiver is None:
            origin = (bound or {}).get(name, "")
        elif receiver.group(1) in ("this", "self", "Self"):
            origin = SELF
        elif receiver.group(1) in (bound or {}):
            origin = f"{bound[receiver.group(1)].split('#')[0]}#{name}"
        else:
            origin = ATTR
        edges.append(_edge(src_key, name, call_kind, call_line, origin))
    return edges


def _js_bindings(text: str) -> dict[str, str]:
    """Devuelve {nombre local: `ruta#nombre exportado`} de los imports de JS/TS."""
    bound: dict[str, str] = {}
    for match in _JS_BINDING_RE.finditer(text):
        clause, spec = (match.group(1), match.group(2)) if match.group(2) else (match.group(3), match.group(4))
        named = re.search(r"\{([^}]*)\}", clause)
        for item in (named.group(1).split(",") if named else ()):
            parts = re.split(r"\s+as\s+|\s*:\s*", re.sub(r"^\s*type\s+", "", item).strip())
            if parts[0]:
                bound[parts[-1]] = f"{spec}#{parts[0]}"
        outside = re.sub(r"\{[^}]*\}", "", clause)
        for item in outside.split(","):
            local = re.sub(r"^\s*(?:type\s+)?(?:\*\s*as\s+)?", "", item).strip()
            if local:
                bound[local] = f"{spec}#{local}"
    return bound


def _template_excluded_spans(text: str) -> list[tuple[int, int]]:
    """Intervalos fuera de la plantilla Astro: frontmatter y `<script>`."""
    spans: list[tuple[int, int]] = []
    frontmatter = re.match(r"\A---[^\S\r\n]*\r?\n", text)
    if frontmatter:
        closing = re.search(r"(?m)^---[^\S\r\n]*\r?$", text[frontmatter.end():])
        end = frontmatter.end() + closing.end() if closing else len(text)
        spans.append((0, end))
    for match in re.finditer(r"(?is)<script\b[^>]*>.*?(?:</script\s*>|\Z)", text):
        spans.append(match.span())
    return spans


def _is_generic_call(text: str, start: int) -> bool:
    """True si el `<...>` en `start` es argumento de tipo seguido de `(`.

    shortcut: un `>` dentro de una funcion-tipo (`() => void`) cierra el
    escaneo; el lookbehind por identificador cubre el caso habitual.
    """
    depth = 0
    for pos in range(start, min(len(text), start + 500)):
        if text[pos] == "<":
            depth += 1
        elif text[pos] == ">":
            depth -= 1
            if depth == 0:
                return text[pos + 1:].lstrip().startswith("(")
    return False


def _extract_js_like(text: str, family: str = "js") -> tuple[list[dict], list[dict]]:
    """Extrae simbolos, imports, herencia y llamadas de JS/TS/TSX/Astro."""
    no_comments = _clean_text(text, family, strip_strings=False)
    cleaned = _clean_text(text, family, strip_strings=True)

    bound = _js_bindings(no_comments)
    edges: list[dict] = []
    for pattern in (_JS_FROM_RE, _JS_BARE_IMPORT_RE, _JS_REQUIRE_RE, _JS_DYNAMIC_IMPORT_RE):
        for match in pattern.finditer(no_comments):
            edges.append(
                _edge(
                    None, match.group(1), "IMPORTS", _line_at(no_comments, match.start()),
                    f"{match.group(1)}#{match.group(1).rsplit('/', 1)[-1].split('.')[0]}",
                )
            )

    raw_symbols: list[dict] = []
    definition_positions: set[int] = set()

    for match in _JS_CLASS_RE.finditer(cleaned):
        name = match.group(1)
        raw_symbols.append(
            {**_node(name, name, "class", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))
        if match.group(2):
            edges.append(_edge(name, match.group(2).split(".")[-1], "INHERITS", _line_at(cleaned, match.start())))
        if match.group(3):
            for parent in match.group(3).split(","):
                parent = parent.strip().split("<")[0].strip().split(".")[-1]
                if parent:
                    edges.append(_edge(name, parent, "IMPLEMENTS", _line_at(cleaned, match.start())))

    seen_variables: set[str] = set()
    for match in _JS_FUNCTION_RE.finditer(cleaned):
        name = match.group(1)
        raw_symbols.append(
            {**_node(name, name, "function", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))

    for pattern in (_JS_ARROW_RE, _JS_FUNCTION_VALUE_RE):
        for match in pattern.finditer(cleaned):
            name = match.group(1)
            if name in seen_variables:
                continue
            seen_variables.add(name)
            raw_symbols.append({**_node(name, name, "function", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)})
            definition_positions.add(match.start(1))

    for match in _JS_VARIABLE_RE.finditer(cleaned):
        name = match.group(1)
        if name in seen_variables:
            continue
        seen_variables.add(name)
        raw_symbols.append(
            {**_node(name, name, "function" if "=>" in _line_text(cleaned, match.start()) or "function" in _line_text(cleaned, match.start()) else "variable", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))

    for match in _JS_TYPE_RE.finditer(cleaned):
        kind, name = match.group(1), match.group(2)
        raw_symbols.append(
            {**_node(name, name, kind, _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))
        if match.group(3):
            for parent in match.group(3).split(","):
                parent = parent.strip().split(".")[-1]
                if parent:
                    edges.append(_edge(name, parent, "INHERITS", _line_at(cleaned, match.start())))

    for match in (*_JS_METHOD_RE.finditer(cleaned), *_JS_INLINE_METHOD_RE.finditer(cleaned)):
        name = match.group(1)
        if name in _JS_KEYWORDS or name in {"constructor"}:
            continue
        raw_symbols.append(
            {**_node(name, name, "method", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))

    # TypeScript type declarations are nodes and their uses are explicit edges.
    declared_types = {m.group(2) for m in _JS_TYPE_DECL_RE.finditer(cleaned)}
    imported_types: set[str] = set()
    for match in _JS_TYPE_DECL_RE.finditer(cleaned):
        name = match.group(2)
        raw_symbols.append({**_node(name, name, match.group(1), _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(2)})
        definition_positions.add(match.start(2))
    for match in re.finditer(r"(?m)^\s*import\s+(?:type\s+)?\{([^}]+)\}\s+from\s+['\"][^'\"]+['\"]", no_comments):
        for imported in match.group(1).split(","):
            type_name = re.sub(r"^\s*type\s+", "", imported).strip().split(" as ")[0]
            if type_name:
                imported_types.add(type_name)
                edges.append(_edge(None, type_name, "IMPORTS", _line_at(no_comments, match.start())))

    # Dedupe conservando la primera aparicion de cada (kind, name).
    seen: set[tuple[str, str]] = set()
    symbols: list[dict] = []
    symbol_positions: dict[int, str] = {}
    for symbol in sorted(raw_symbols, key=lambda item: item["_pos"]):
        key = (symbol["kind"], symbol["name"])
        if key in seen:
            continue
        seen.add(key)
        symbol_positions[symbol["_pos"]] = symbol["qualname"]
        symbols.append(symbol)

    edges += _calls_from_cleaned(cleaned, symbols, definition_positions, _JS_KEYWORDS, bound=bound)
    generic_wrappers = {"Promise", "Array", "Record", "Readonly", "Partial", "Pick", "Omit", "Map", "Set"}
    for match in _JS_TYPED_RE.finditer(no_comments):
        candidates = [part for part in match.groups()[:3] if part]
        if not candidates and match.group(0).startswith("<"):
            candidates = re.findall(r"[A-Z][A-Za-z0-9_$]*", match.group(0))
        if not candidates:
            continue
        owner = next((s["qualname"] for s in reversed(symbols) if s.get("_pos", -1) <= match.start()), MODULE_NAME)
        for type_name in candidates:
            if type_name in generic_wrappers and len(candidates) > 1:
                continue
            if type_name in declared_types or type_name in imported_types or type_name[0].isupper():
                edges.append(_edge(owner, type_name, "USES_TYPE", _line_at(no_comments, match.start())))
    for match in re.finditer(r"<([^>\n]+)>", no_comments):
        owner = next((s["qualname"] for s in reversed(symbols) if s.get("_pos", -1) <= match.start()), MODULE_NAME)
        for type_name in re.findall(r"\b[A-Z][A-Za-z0-9_$]*\b", match.group(1)):
            if type_name not in generic_wrappers:
                edges.append(_edge(owner, type_name, "USES_TYPE", _line_at(no_comments, match.start())))
    # Named function arguments to callback-like invocation sites.
    for match in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*\(([^()\n]*)\)", cleaned):
        args = match.group(2)
        names = re.findall(r"\b([A-Za-z_$][\w$]*)\b", args)
        if not names:
            continue
        prefix = cleaned[max(0, match.start(1)-30):match.start(1)]
        call_name = match.group(1)
        if call_name in _JS_KEYWORDS or not (call_name in {"map", "filter", "setTimeout", "addEventListener", "onEvent"} or call_name.startswith("on")):
            continue
        for name in names:
            if name in {"true", "false", "null"}:
                continue
            edge = _edge(next((s["qualname"] for s in reversed(symbols) if s.get("_pos", -1) <= match.start()), MODULE_NAME), name, "CALLS", _line_at(cleaned, match.start()))
            edge["via"] = "callback"
            edges.append(edge)
    excluded_spans = _template_excluded_spans(no_comments)
    for match in re.finditer(r"(?<![\w$\])])<([A-Z][A-Za-z0-9_$]*)\b", no_comments):
        if any(start <= match.start() < end for start, end in excluded_spans):
            continue
        if _is_generic_call(no_comments, match.start()):
            continue
        owner = next((s["qualname"] for s in reversed(symbols) if s.get("_pos", -1) <= match.start()), MODULE_NAME)
        edges.append(_edge(owner, match.group(1), "RENDERS", _line_at(no_comments, match.start())))
    for edge in edges:
        if not edge["origin"]:
            edge["origin"] = bound.get(edge["dst_name"], "")
    for symbol in symbols:
        symbol.pop("_pos", None)
    return symbols, edges


def _extract_rust(text: str) -> tuple[list[dict], list[dict]]:
    """Extrae simbolos, imports, impls y llamadas de Rust."""
    no_comments = _clean_text(text, "rs", strip_strings=False)
    cleaned = _clean_text(text, "rs", strip_strings=True)

    edges: list[dict] = []
    for match in _RS_USE_RE.finditer(no_comments):
        edges.append(_edge(None, match.group(1).strip(), "IMPORTS", _line_at(no_comments, match.start())))

    kind_map = {
        "fn": "function",
        "struct": "struct",
        "enum": "enum",
        "trait": "trait",
        "mod": "module",
        "impl": "impl",
        "type": "type",
        "const": "variable",
        "static": "variable",
    }
    symbols: list[dict] = []
    definition_positions: set[int] = set()
    for match in _RS_SYMBOL_RE.finditer(cleaned):
        name = match.group(2)
        symbols.append(
            {**_node(name, name, kind_map[match.group(1)], _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(2)}
        )
        definition_positions.add(match.start(2))

    for match in _RS_IMPL_FOR_RE.finditer(cleaned):
        trait_name = match.group(1).split("::")[-1]
        target = (match.group(2) or "").split("::")[-1].split("<")[0]
        if target:
            edges.append(_edge(target, trait_name, "IMPLEMENTS", _line_at(cleaned, match.start())))

    symbols.sort(key=lambda item: item["_pos"])
    deduped: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for symbol in symbols:
        key = (symbol["kind"], symbol["name"])
        if key not in seen:
            seen.add(key)
            deduped.append(symbol)
    edges += _calls_from_cleaned(cleaned, deduped, definition_positions, _RS_KEYWORDS)
    for symbol in deduped:
        symbol.pop("_pos", None)
    # Un `impl` sin nombre propio no genera nodo util; se conserva tal cual.
    return deduped, edges


def _extract_r(text: str) -> tuple[list[dict], list[dict]]:
    """Extrae funciones, clases S3/S4, imports y llamadas de R."""
    no_comments = _clean_text(text, "r", strip_strings=False)
    cleaned = _clean_text(text, "r", strip_strings=True)

    edges: list[dict] = []
    for pattern in (_R_LIB_RE, _R_SOURCE_RE):
        for match in pattern.finditer(no_comments):
            edges.append(_edge(None, match.group(1), "IMPORTS", _line_at(no_comments, match.start())))

    symbols: list[dict] = []
    definition_positions: set[int] = set()
    for match in _R_FUNC_RE.finditer(cleaned):
        name = match.group(1)
        symbols.append(
            {**_node(name, name, "function", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))
    for match in _R_SET_RE.finditer(cleaned):
        name = match.group(1)
        symbols.append(
            {**_node(name, name, "class", _line_at(cleaned, match.start()), _line_at(cleaned, match.start()), _line_text(cleaned, match.start())), "_pos": match.start(1)}
        )
        definition_positions.add(match.start(1))

    symbols.sort(key=lambda item: item["_pos"])
    edges += _calls_from_cleaned(cleaned, symbols, definition_positions, _R_KEYWORDS)
    for symbol in symbols:
        symbol.pop("_pos", None)
    return symbols, edges


def _sql_name(raw: str) -> str:
    """Normaliza un nombre SQL quitando comillas y el esquema (`schema.name`)."""
    cleaned_name = raw.strip().strip('"`[]')
    return cleaned_name.split(".")[-1].strip('"`[]')


def _extract_sql(text: str) -> tuple[list[dict], list[dict]]:
    """Extrae objetos creados y aristas `REFERENCES`/`TABLE` de SQL."""
    no_comments = _clean_text(text, "sql", strip_strings=False)

    symbols: list[dict] = []
    edges: list[dict] = []
    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[int, str]] = []
    for match in _SQL_OBJECT_RE.finditer(no_comments):
        kind = re.sub(r"\s+", "_", match.group(1).lower())
        full_name = match.group(2).strip('"`[]')
        name = _sql_name(match.group(2))
        key = (kind, name)
        if key not in seen:
            seen.add(key)
            symbols.append(
                _node(name, full_name, kind, _line_at(no_comments, match.start()), _line_at(no_comments, match.start()), _line_text(no_comments, match.start()))
            )
        ordered.append((match.start(), name))

    def enclosing(pos: int) -> str:
        """Devuelve el qualname del ultimo objeto creado antes de `pos` o el modulo."""
        current: str = MODULE_NAME
        for start, name in ordered:
            if start > pos:
                break
            current = name
        return current

    for match in _SQL_REFERENCE_RE.finditer(no_comments):
        edges.append(
            _edge(enclosing(match.start()), _sql_name(match.group(1)), "REFERENCES", _line_at(no_comments, match.start()))
        )
    for match in _SQL_FROM_RE.finditer(no_comments):
        edges.append(
            _edge(enclosing(match.start()), _sql_name(match.group(1)), "TABLE", _line_at(no_comments, match.start()))
        )
    return symbols, edges


_EXTRACTORS = {
    "py": _extract_python,
    "js": _extract_js_like,
    "ts": _extract_js_like,
    "tsx": _extract_js_like,
    "astro": _extract_js_like,
    "rs": _extract_rust,
    "r": _extract_r,
    "sql": _extract_sql,
}


def _extract_file(text: str, lang: str) -> tuple[list[dict], list[dict]]:
    """Despacha al extractor del lenguaje; el lenguaje desconocido no aporta nada."""
    extractor = _EXTRACTORS.get(lang.lower())
    if extractor is None:
        return [], []
    if lang.lower() in {"js", "ts", "tsx", "astro"}:
        return extractor(text, _family(lang))
    return extractor(text)


# ---------------------------------------------------------------------------
# Sincronizacion incremental
# ---------------------------------------------------------------------------


def _git_listed_files(resolved: Path) -> list[Path] | None:
    """Lista con git los archivos versionados o sin ignorar; None si no aplica.

    Usa `git ls-files -co --exclude-standard` (rastreados + nuevos no ignorados),
    de modo que `.gitignore` se respeta. Devuelve None si `git` no existe o la
    ruta no es un repo, para que el llamador use el recorrido de disco.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(resolved), "ls-files", "-z", "-co", "--exclude-standard"],
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    found: list[Path] = []
    for raw in proc.stdout.split(b"\0"):
        if not raw:
            continue
        rel = Path(raw.decode("utf-8", errors="replace"))
        parts = rel.parts
        if rel.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        if any(part in IGNORED_DIRS for part in parts[:-1]):
            continue
        if any(parts[index:index + 2] in ((".claude", "worktrees"), (".codex", "worktrees")) for index in range(len(parts) - 1)):
            continue
        path = resolved / rel
        if path.is_file():
            found.append(path)
    return sorted(found)


def _git_head(root: Path) -> str | None:
    """Devuelve el HEAD actual o None si la ruta no pertenece a un repo Git."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root.resolve()), "rev-parse", "HEAD"],
            capture_output=True,
            check=False,
            timeout=60,
            text=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _is_excluded_path(relative_path: Path) -> bool:
    """Indica si una ruta relativa cae en una carpeta no indexable."""
    parts = relative_path.parts
    if relative_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return True
    if any(part in IGNORED_DIRS for part in parts[:-1]):
        return True
    return any(
        parts[index:index + 2] in ((".claude", "worktrees"), (".codex", "worktrees"))
        for index in range(len(parts) - 1)
    )


def _git_path_is_ignored(root: Path, relative_path: Path) -> bool:
    """Comprueba una ruta con Git sin enumerar el repositorio."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", "--", relative_path.as_posix()],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _store_last_head(conn: sqlite3.Connection, root: Path) -> None:
    """Guarda el HEAD Git si root pertenece a un repositorio."""
    head = _git_head(root)
    if head:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('last_head', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (head,),
        )


def sync_if_head_changed(
    root: Path, db_path: Path | None = None, scope: str = "local"
) -> dict | None:
    """Sincroniza el grafo si su HEAD registrado quedó desactualizado."""
    resolved_db = _resolve_db_path(root, scope, db_path)
    if not resolved_db.is_file():
        return None
    current_head = _git_head(Path(root))
    if current_head is None:
        return None
    conn = _connect(resolved_db)
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'last_head'").fetchone()
        last_head = row[0] if row else None
    finally:
        conn.close()
    if last_head == current_head:
        return None
    return sync_graph(Path(root), db_path=resolved_db, scope=scope)


def sync_file(
    root: Path,
    file_path: Path | str,
    scope: str = "local",
    db_path: Path | None = None,
    force: bool = False,
) -> dict:
    """Reindexa un único archivo o lo quita si desapareció o se ignora.

    Args:
        root (Path): Raíz del repositorio.
        file_path (Path | str): Ruta absoluta o relativa al repositorio.
        scope (str): Alcance de la base cuando db_path es None.
        db_path (Path | None): Ruta explícita de la base.

    Returns:
        dict: Estadísticas del archivo actualizado, eliminado o rechazado.
    """
    resolved_root = Path(root).resolve()
    raw_path = Path(file_path)
    resolved_path = (
        (resolved_root / raw_path).resolve() if not raw_path.is_absolute() else raw_path.resolve()
    )
    resolved_db = _resolve_db_path(resolved_root, scope, db_path)
    stats: dict = {
        "indexed_files": 0, "skipped_files": 0, "updated_files": 0,
        "deleted_files": 0, "error_files": 0, "errors": [],
        "nodes": 0, "edges": 0, "db_path": str(resolved_db),
        "forced": bool(force),
    }
    try:
        relative_path = resolved_path.relative_to(resolved_root)
    except ValueError:
        stats["errors"].append("ruta_fuera_de_root")
        stats["error_files"] = 1
        return stats

    excluded = _is_excluded_path(relative_path) or _git_path_is_ignored(
        resolved_root, relative_path
    )
    if excluded or not resolved_path.is_file():
        if resolved_db.is_file():
            conn = _connect(resolved_db)
            try:
                old_names = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM nodes WHERE file_path = ?",
                        (relative_path.as_posix(),),
                    )
                }
                stats["deleted_files"] = _delete_file_rows(
                    conn, [relative_path.as_posix()]
                )
                _resolve_edges_for_file(conn, relative_path.as_posix(), old_names)
                conn.commit()
                _write_prompt_index(conn, resolved_db)
                stats["nodes"] = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
                stats["edges"] = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            finally:
                conn.close()
        stats["deleted"] = stats["deleted_files"]
        stats["indexed"] = 0
        stats["skipped"] = 0
        stats["unchanged_files"] = 0
        return stats

    try:
        raw = resolved_path.read_bytes()
        stat_result = resolved_path.stat()
    except OSError as exc:
        stats["errors"].append(f"{relative_path.as_posix()}: {exc}")
        stats["error_files"] = 1
        return stats

    rel = relative_path.as_posix()
    lang = LANG_BY_EXT.get(
        resolved_path.suffix.lower(), resolved_path.suffix.lower().lstrip(".")
    )
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
        nodes, edges = _extract_file(text, lang)
    except (UnicodeDecodeError, SyntaxError, ValueError) as exc:
        stats["errors"].append(f"{rel}: {exc}")
        stats["error_files"] = 1
        nodes, edges = [], []
    nodes = [_node(MODULE_NAME, MODULE_NAME, "module", 1, 1), *nodes]

    conn = _connect(resolved_db)
    try:
        affected_names: set[str] = set()
        old = conn.execute("SELECT sha256 FROM files WHERE path = ?", (rel,)).fetchone()
        if old is not None and old[0] == digest and not force:
            conn.execute(
                "UPDATE files SET mtime_ns = ?, size = ?, lang = ? WHERE path = ?",
                (stat_result.st_mtime_ns, stat_result.st_size, lang, rel),
            )
            stats["skipped_files"] = 1
            stats["updated_files"] = 1
        else:
            old_names = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM nodes WHERE file_path = ?", (rel,)
                )
            }
            if old is not None:
                node_ids = [
                    row[0]
                    for row in conn.execute(
                        "SELECT id FROM nodes WHERE file_path = ?", (rel,)
                    )
                ]
                for node_id in node_ids:
                    try:
                        conn.execute("DELETE FROM nodes_fts WHERE rowid = ?", (node_id,))
                    except sqlite3.OperationalError:
                        pass
                conn.execute("DELETE FROM files WHERE path = ?", (rel,))
            conn.execute(
                "INSERT INTO files(path, lang, mtime_ns, size, sha256) VALUES (?,?,?,?,?)",
                (rel, lang, stat_result.st_mtime_ns, stat_result.st_size, digest),
            )
            qual_to_id: dict[str, int] = {}
            name_to_id: dict[str, int] = {}
            for node in nodes:
                cursor = conn.execute(
                    "INSERT INTO nodes(file_path, name, qualname, kind, line_start, line_end, signature, docstring) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        rel, node["name"], node["qualname"], node["kind"],
                        node["line_start"], node["line_end"], node["signature"], node.get("docstring", ""),
                    ),
                )
                node_id = int(cursor.lastrowid)
                qual_to_id[node["qualname"]] = node_id
                name_to_id.setdefault(node["name"], node_id)
                try:
                    conn.execute(
                        "INSERT INTO nodes_fts(rowid, name, qualname, file_path, signature, docstring) VALUES (?,?,?,?,?,?)",
                        (node_id, _split_identifier_tokens(node["name"]), node["qualname"], _split_identifier_tokens(rel), node["signature"], node.get("docstring", "")),
                    )
                except sqlite3.OperationalError:
                    pass
            for edge in edges:
                source = edge["src_key"]
                source_id = (
                    qual_to_id.get(source, name_to_id.get(source))
                    if source is not None else None
                )
                conn.execute(
                    "INSERT INTO edges(src_id, src_file, dst_name, dst_id, kind, line, via, origin) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        source_id, rel, edge["dst_name"], None,
                        edge["kind"], edge["line"], edge.get("via", ""), edge["origin"],
                    ),
                )
            new_names = {node["name"] for node in nodes}
            affected_names = old_names | new_names
            stats["indexed_files"] = 1
        version = conn.execute("SELECT value FROM meta WHERE key = 'extractor_version'").fetchone()
        # Un indice de otra version no trae `origin`: la proxima consulta lo rehace entero.
        if version is None or version[0] == EXTRACTOR_VERSION:
            _resolve_edges_for_file(conn, rel, affected_names)
        conn.commit()
        _write_prompt_index(conn, resolved_db)
        stats["nodes"] = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        stats["edges"] = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    finally:
        conn.close()
    stats["indexed"] = stats["indexed_files"]
    stats["skipped"] = stats["skipped_files"]
    stats["deleted"] = stats["deleted_files"]
    stats["unchanged_files"] = stats["skipped_files"]
    return stats


def _collect_files(root: Path) -> list[Path]:
    """Devuelve las rutas indexables, ordenadas.

    En un repo git solo indexa lo que git conoce (rastreado o sin ignorar),
    sin `.claude/worktrees/`. Fuera de git, o si `git` falla, recorre el disco
    ignorando `IGNORED_DIRS`.
    """
    resolved = root.resolve()
    listed = _git_listed_files(resolved)
    if listed is not None:
        return listed
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(resolved):
        current_parts = Path(dirpath).relative_to(resolved).parts
        prune_worktrees = bool(current_parts and current_parts[-1] in {".claude", ".codex"})
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in IGNORED_DIRS and not (prune_worktrees and name == "worktrees")
        )
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() in SUPPORTED_EXTENSIONS:
                found.append(Path(dirpath) / filename)
    return sorted(found)


def _delete_file_rows(conn: sqlite3.Connection, rel_paths: list[str]) -> int:
    """Elimina filas de `files` (cascada sobre nodos/aristas y FTS) y cuenta."""
    deleted = 0
    for rel_path in rel_paths:
        node_ids = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM nodes WHERE file_path = ?", (rel_path,)
            )
        ]
        for node_id in node_ids:
            try:
                conn.execute("DELETE FROM nodes_fts WHERE rowid = ?", (node_id,))
            except sqlite3.OperationalError:
                pass
        conn.execute("DELETE FROM files WHERE path = ?", (rel_path,))
        deleted += 1
    return deleted


_JS_FAMILY = frozenset({"js", "mjs", "ts", "tsx", "astro"})
_JS_ALIAS_RE = re.compile(r"^(?:@|~|\$lib|src)/")
_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|e2e)/|(?:^|/)(?:test_[^/]*|conftest|[^/]*_test)\.py$|\.(?:test|spec)\.[a-z]+$"
)
#: Metodos de tipos de la biblioteca estandar: `x.get()` casi nunca es del repo.
_PY_COMMON = frozenset(
    name
    for owner in (
        str, bytes, list, dict, set, tuple, int, float, io.TextIOWrapper, io.BytesIO, Path,
        sqlite3.Connection, sqlite3.Cursor, re.Pattern, re.Match, datetime, deque,
    )
    for name in dir(owner)
    if not name.startswith("_")
) | frozenset(  # Los mas usados de pandas y numpy, que no son dependencia de este script.
    """agg aggregate all any apply assign astype clip cumsum describe diff drop drop_duplicates dropna fillna filter
    groupby head iterrows itertuples map max mean median melt merge min nunique pivot pivot_table plot query quantile
    rank reindex rename reset_index resample reshape rolling round sample set_index shift sort_values std sum tail
    to_csv to_dict to_excel to_list to_numpy to_parquet tolist transform unique value_counts var where""".split()
)
_JS_COMMON = frozenset(
    """add addEventListener all allSettled append appendChild apply assign at before after bind blur call cancel
    catch charAt charCodeAt click clear clearInterval clearTimeout clone cloneNode close closest concat contains
    createElement define delete disconnect dispatchEvent end entries error every exec fetch fill filter finally find
    findIndex findLast flat flatMap focus forEach freeze from fromEntries get getAttribute getBoundingClientRect
    getElementById getItem getTime has hasAttribute includes indexOf info insertBefore isArray isFinite isInteger isNaN
    item join json keys lastIndexOf localeCompare log map match matchAll matches max min next normalize now observe of
    on open padEnd padStart parse parseFloat parseInt play pop post preventDefault push put querySelector
    querySelectorAll race random read reduce reject remove removeAttribute removeChild removeEventListener removeItem
    repeat replace replaceAll replaceChildren reset resolve reverse round scrollIntoView search select send set
    setAttribute setInterval setItem setTimeout shift slice some sort splice split startsWith endsWith stopPropagation
    stringify submit substring test text then toFixed toggle toISOString toLocaleString toLowerCase toString
    toUpperCase trim trimEnd trimStart unshift update values warn write""".split()
)


def _edge_family(path: str) -> str:
    """Agrupa por lenguaje: solo se enlaza dentro de la misma familia."""
    ext = path.rsplit(".", 1)[-1].lower()
    return "js" if ext in _JS_FAMILY else ext


class _ModuleIndex:
    """Traduce rutas importadas a archivos del repo."""

    def __init__(self, paths: list[str]) -> None:
        """Indexa cada archivo (sin extension) y cada carpeta por todos sus sufijos."""
        self.paths = set(paths)
        self.files: dict[tuple[str, str], set[str]] = {}
        self.dirs: dict[str, set[str]] = {}
        for path in paths:
            family = _edge_family(path)
            stem = path.rsplit(".", 1)[0]
            for index_name in ("/__init__", "/index"):
                stem = stem[: -len(index_name)] if stem.endswith(index_name) else stem
            parts = stem.split("/")
            for start in range(len(parts)):
                self.files.setdefault((family, "/".join(parts[start:])), set()).add(path)
            folders = path.split("/")[:-1]
            for end in range(1, len(folders) + 1):
                for start in range(end):
                    self.dirs.setdefault("/".join(folders[start:end]), set()).add("/".join(folders[:end]) + "/")

    def _exact(self, family: str, stem: str) -> set[str]:
        """Archivos cuya ruta completa sin extension es `stem`."""
        found = self.files.get((family, stem), set())
        return {p for p in found if p.rsplit(".", 1)[0] in (stem, f"{stem}/__init__", f"{stem}/index")}

    def python(self, origin: str, src_file: str) -> tuple[set[str], set[str]] | None:
        """Devuelve (archivos, carpetas) del modulo importado, o None si es externo."""
        level = len(origin) - len(origin.lstrip("."))
        parts = [part for part in origin.lstrip(".").split(".") if part]
        folder = src_file.split("/")[:-1]
        if level:
            base = folder[: len(folder) - level + 1]
            for end in range(len(parts), 0, -1):
                stem = "/".join([*base, *parts[:end]])
                files = self._exact("py", stem)
                if files:
                    return files, {stem + "/"}
            return self._exact("py", "/".join(base)), {"/".join(base) + "/" if base else ""}
        if parts[0] in sys.stdlib_module_names and not self._exact("py", "/".join([*folder, parts[0]])):
            return None
        for end in range(len(parts), 0, -1):
            stem = "/".join(parts[:end])
            files = self.files.get(("py", stem), set())
            folders = self.dirs.get(stem, set())
            if files or folders:
                near = {p for p in files if p.split("/")[:-1] == folder}
                return near or files, folders
        return None

    def js(self, spec: str, src_file: str) -> tuple[set[str], set[str]] | None:
        """Igual que `python`, para rutas relativas o con alias de JS/TS."""
        # shortcut: un paquete propio de un monorepo cuenta como externo; leer package.json si hace falta.
        if spec.startswith("."):
            target = posixpath.normpath(posixpath.join(posixpath.dirname(src_file), spec))
            if target in self.paths:
                return {target}, set()
            stem = re.sub(r"\.(?:js|mjs|ts|tsx)$", "", target)
            return self._exact("js", stem) or self._exact("js", target), {target + "/"}
        if not _JS_ALIAS_RE.match(spec):
            return None
        stem = re.sub(r"\.(?:js|mjs|ts|tsx|astro)$", "", spec.split("/", 1)[1])
        return self.files.get(("js", stem), set()), self.dirs.get(stem, set())


def _resolve_all_edges(conn: sqlite3.Connection) -> None:
    """Enlaza `edges.dst_id` solo con respaldo y marca lo dudoso en `edges.ambiguous`.

    Orden: lo que dice el import, el mismo archivo, un homonimo en un archivo
    importado y, por ultimo, un nombre unico en el lenguaje que no sea de un test
    ni de la biblioteca estandar. Si hay candidatos sin respaldo, `ambiguous = 1`.
    """
    edges = conn.execute(
        "SELECT id, dst_name, dst_id, kind, src_file, origin, ambiguous FROM edges"
    ).fetchall()
    _resolve_edges(conn, edges)


def _has_dangling_edges(conn: sqlite3.Connection) -> bool:
    """True si algun enlace apunta a un simbolo que ya no existe."""
    return conn.execute(
        "SELECT 1 FROM edges WHERE dst_id IS NOT NULL"
        " AND dst_id NOT IN (SELECT id FROM nodes) LIMIT 1"
    ).fetchone() is not None


def _resolve_edges_for_file(
    conn: sqlite3.Connection, rel_path: str, affected_names: set[str]
) -> None:
    """Como `_resolve_all_edges`, pero solo sobre las aristas afectadas por un archivo.

    Son las salientes de `rel_path` y las que buscan un nombre de
    `affected_names`. El nombre buscado puede no ser `dst_name`: con un alias
    (`import f as g`) esta al final de `origin`, y en `m.f`, al final de la ruta.
    """
    # shortcut: un archivo nuevo o borrado puede cambiar a que archivo apunta un import aunque
    # no defina el nombre buscado; eso se corrige en el siguiente `sync_graph` con cambios.
    columns = "SELECT id, dst_name, dst_id, kind, src_file, origin, ambiguous FROM edges"
    edges = {row["id"]: row for row in conn.execute(f"{columns} WHERE src_file = ?", (rel_path,))}
    for name in affected_names:
        edges.update((row["id"], row) for row in conn.execute(f"{columns} WHERE dst_name = ?", (name,)))
    if affected_names:
        tails = tuple(sep + name for name in affected_names for sep in ".:/#")
        for row in conn.execute(
            f"{columns} WHERE origin NOT IN ('', ?, ?, ?) OR dst_name GLOB '*[.:/]*'", (ATTR, SELF, STAR)
        ):
            origin = row["origin"] or ""
            if origin.endswith(tails) or origin in affected_names or row["dst_name"].endswith(tails):
                edges[row["id"]] = row
    _resolve_edges(conn, list(edges.values()))


def _resolve_edges(conn: sqlite3.Connection, edges: list) -> None:
    """Aplica la logica de `_resolve_all_edges` unicamente sobre `edges`."""
    by_name: dict[tuple[str, str], list[sqlite3.Row]] = {}
    in_file: dict[tuple[str, str], int] = {}
    # Lo de nivel superior primero: un `f` anidado no tapa al `f` del modulo.
    for row in conn.execute(
        "SELECT id, name, qualname, file_path, kind FROM nodes ORDER BY qualname <> name, id"
    ):
        by_name.setdefault((_edge_family(row["file_path"]), row["name"]), []).append(row)
        in_file.setdefault((row["file_path"], row["name"]), row["id"])
    for row in conn.execute("SELECT id, qualname, file_path FROM nodes ORDER BY id"):
        in_file.setdefault((row["file_path"], row["qualname"]), row["id"])
    modules = _ModuleIndex([row[0] for row in conn.execute("SELECT path FROM files")])

    module_cache: dict[tuple[str, str], tuple[str, tuple[set[str], set[str]] | None]] = {}

    def imported(origin: str, src_file: str) -> tuple[str, tuple[set[str], set[str]] | None]:
        """Separa el nombre pedido y localiza el modulo de donde sale."""
        folder = posixpath.dirname(src_file)
        key = (origin, folder)
        if key not in module_cache:
            if _edge_family(src_file) == "js":
                spec, _, name = origin.partition("#")
                module_cache[key] = (name, modules.js(spec, src_file))
            else:
                module_cache[key] = (origin.rsplit(".", 1)[-1], modules.python(origin, src_file))
        return module_cache[key]

    imported_files: dict[str, set[str]] = {}
    for row in conn.execute(
        "SELECT src_file, origin FROM edges"
        " WHERE kind = 'IMPORTS' AND origin IS NOT NULL AND origin != ''"
    ):
        place = imported(row["origin"], row["src_file"])[1]
        if place:
            imported_files.setdefault(row["src_file"], set()).update(place[0])

    def lookup(name: str, origin: str, kind: str, src_file: str) -> tuple[int | None, int]:
        """Devuelve (id del destino, 1 si hay candidatos sin confirmar)."""
        family = _edge_family(src_file)
        if origin and origin not in (ATTR, SELF, STAR):
            name, place = imported(origin, src_file)
            if place is None:
                return None, 0
            files, folders = place
            for path in sorted(files):
                if (path, name) in in_file:
                    return in_file[(path, name)], 0
            inside = [
                node for node in by_name.get((family, name), ())
                if any(node["file_path"].startswith(folder) for folder in folders)
                and not _TEST_PATH_RE.search(node["file_path"])
            ]
            if len(inside) == 1:
                return inside[0]["id"], 0
            if kind == "IMPORTS":
                return None, 0
        elif family == "js" and "#" in origin:
            return None, 0

        common = _PY_COMMON if family == "py" else _JS_COMMON if family == "js" else frozenset()
        is_common = name in common and origin != SELF and (origin or family == "js")
        candidates = by_name.get((family, name), [])
        if (src_file, name) in in_file and not (is_common and origin == ATTR):
            return in_file[(src_file, name)], 0
        if not candidates:
            tail = re.split(r"[.:/]", name)[-1]
            return lookup(tail, "", kind, src_file) if tail and tail != name else (None, 0)
        if family == "sql":
            return candidates[0]["id"], 0
        if family == "py" and not origin:
            return None, 0  # Nombre suelto sin import: es un builtin o una variable local.
        if is_common:
            return None, 1
        near = [node for node in candidates if node["file_path"] in imported_files.get(src_file, ())]
        if len(near) == 1:
            return near[0]["id"], 0
        real = [
            node for node in candidates
            if not _TEST_PATH_RE.search(node["file_path"])
            and not (node["kind"] == "function" and "." in node["qualname"] and family == "py")
        ]
        if len(real) == 1:
            return real[0]["id"], 0
        return None, 1 if real else 0

    cache: dict[tuple[str, str, str, str], tuple[int | None, int]] = {}
    changes: list[tuple[int | None, int, int]] = []
    for row in edges:
        key = (row["dst_name"], row["origin"] or "", row["kind"], row["src_file"])
        if key not in cache:
            cache[key] = lookup(*key)
        dst_id, ambiguous = cache[key]
        if dst_id != row["dst_id"] or ambiguous != row["ambiguous"]:
            changes.append((dst_id, ambiguous, row["id"]))
    conn.executemany("UPDATE edges SET dst_id = ?, ambiguous = ? WHERE id = ?", changes)


def _write_prompt_index(con: sqlite3.Connection, db_path: Path) -> Path:
    """Escribe el indice compacto para el gancho de prompt.

    Agrupa los nodos (sin `<module>`) por `name.lower()` con su conteo de
    aristas entrantes, ordenados por `callers_count DESC, file_path ASC,
    line_start ASC` y limitado a 5 homologos por nombre. La escritura es
    atomica y el JSON va minificado en UTF-8.

    Args:
        con (sqlite3.Connection): Conexion abierta a la base del grafo.
        db_path (Path): Ruta de `codegraph.db`; el indice va en su carpeta.

    Returns:
        Path: Ruta del `codegraph-prompt-index.json` escrito.
    """
    rows = con.execute(
        """
        SELECT n.name, n.kind, n.file_path, n.line_start,
               COUNT(e.id) AS callers_count
        FROM nodes n LEFT JOIN edges e ON e.dst_id = n.id
        WHERE n.name <> ?
        GROUP BY n.id
        ORDER BY callers_count DESC, n.file_path ASC, n.line_start ASC
        """,
        (MODULE_NAME,),
    ).fetchall()
    by_name: dict[str, list[list]] = {}
    for row in rows:
        entries = by_name.setdefault(row["name"].lower(), [])
        if len(entries) < 5:
            entries.append(
                [
                    row["name"],
                    row["kind"],
                    row["file_path"],
                    row["line_start"] or 0,
                    int(row["callers_count"]),
                ]
            )
    payload = {
        "version": 1,
        "byName": {key: by_name[key] for key in sorted(by_name)},
    }
    target = Path(db_path).parent / PROMPT_INDEX_FILENAME
    target.parent.mkdir(parents=True, exist_ok=True)
    # Nombre temporal unico: dos sincronizaciones a la vez no se pisan el archivo a medio escribir.
    return atomic_write_text(target, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def sync_graph(
    root: Path, db_path: Path | None = None, scope: str = "local", force: bool = False
) -> dict:
    """Sincroniza el grafo con el disco de forma incremental y tolerante a errores.

    Omite sin leer los archivos cuyo `(mtime_ns, size)` no cambio. Si el
    contenido cambio pero el hash no, solo actualiza `mtime_ns`/`size`. Si
    desaparecio un archivo, lo elimina en cascada. Un archivo con
    `SyntaxError`/`UnicodeDecodeError`/`OSError` no aborta la sincronizacion.

    Args:
        root (Path): Raiz del repositorio a indexar.
        db_path (Path | None): Ruta explicita de la base; None la deriva de `scope`.
        scope (str): `"local"` o `"global"` cuando `db_path` es None.
        force (bool): Fuerza reindexado completo ignorando `mtime`/`sha256`.

    Returns:
        dict: Estadisticas de la corrida (`indexed_files`, `skipped_files`,
        `updated_files`, `deleted_files`, `error_files`, `errors`, `nodes`,
        `edges`, `db_path`, `forced`).
    """
    root = Path(root)
    resolved_db = _resolve_db_path(root, scope, db_path)
    stats: dict = {
        "indexed_files": 0,
        "skipped_files": 0,
        "updated_files": 0,
        "deleted_files": 0,
        "error_files": 0,
        "errors": [],
        "nodes": 0,
        "edges": 0,
        "db_path": str(resolved_db),
        "forced": False,
    }
    if not root.is_dir():
        stats["errors"].append(f"root_no_existe:{root}")
        _connect(resolved_db).close()
        return stats

    disk_files = _collect_files(root)
    rel_paths: dict[str, Path] = {}
    for path in disk_files:
        rel_paths[path.relative_to(root.resolve()).as_posix()] = path

    conn = _connect(resolved_db)
    try:
        version_row = conn.execute(
            "SELECT value FROM meta WHERE key = 'extractor_version'"
        ).fetchone()
        stored_version = version_row[0] if version_row else None
        should_force = bool(force or stored_version != EXTRACTOR_VERSION)
        stats["forced"] = should_force
        if should_force:
            try:
                conn.execute("DELETE FROM nodes_fts")
            except sqlite3.OperationalError:
                pass
            conn.execute("DELETE FROM edges")
            conn.execute("DELETE FROM nodes")
            conn.execute("DELETE FROM files")
        existing = {
            row["path"]: row
            for row in conn.execute(
                "SELECT path, mtime_ns, size, sha256 FROM files"
            ).fetchall()
        }

        # Borrado en cascada de archivos que ya no existen en disco.
        missing = [path for path in existing if path not in rel_paths]
        if missing:
            stats["deleted_files"] += _delete_file_rows(conn, missing)

        for rel_path in sorted(rel_paths):
            path = rel_paths[rel_path]
            lang = LANG_BY_EXT.get(path.suffix.lower(), path.suffix.lower().lstrip("."))
            try:
                stat_result = path.stat()
            except OSError as exc:
                stats["errors"].append(f"{rel_path}: {exc}")
                stats["error_files"] += 1
                continue
            mtime_ns, size = stat_result.st_mtime_ns, stat_result.st_size
            row = existing.get(rel_path)
            if (
                row is not None
                and row["mtime_ns"] == mtime_ns
                and row["size"] == size
            ):
                stats["skipped_files"] += 1
                continue

            try:
                raw = path.read_bytes()
            except OSError as exc:
                stats["errors"].append(f"{rel_path}: {exc}")
                stats["error_files"] += 1
                continue
            digest = hashlib.sha256(raw).hexdigest()
            if row is not None and row["sha256"] == digest:
                conn.execute(
                    "UPDATE files SET mtime_ns = ?, size = ? WHERE path = ?",
                    (mtime_ns, size, rel_path),
                )
                stats["updated_files"] += 1
                stats["skipped_files"] += 1
                continue

            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                stats["errors"].append(f"{rel_path}: {exc}")
                stats["error_files"] += 1
                text = raw.decode("utf-8", errors="replace")
                nodes, edges = [], []
            else:
                try:
                    nodes, edges = _extract_file(text, lang)
                except (SyntaxError, ValueError) as exc:
                    stats["errors"].append(f"{rel_path}: {exc}")
                    stats["error_files"] += 1
                    nodes, edges = [], []

            # Nodo modulo ligero por archivo: origen real de las llamadas y
            # referencias de nivel superior (excluido de dead_code).
            nodes = [
                _node(MODULE_NAME, MODULE_NAME, "module", 1, 1),
                *nodes,
            ]
            if row is not None:
                node_ids = [
                    r[0]
                    for r in conn.execute(
                        "SELECT id FROM nodes WHERE file_path = ?", (rel_path,)
                    )
                ]
                for node_id in node_ids:
                    try:
                        conn.execute("DELETE FROM nodes_fts WHERE rowid = ?", (node_id,))
                    except sqlite3.OperationalError:
                        pass
                # La cascada limpia nodos y aristas del archivo previo.
                conn.execute("DELETE FROM files WHERE path = ?", (rel_path,))
            conn.execute(
                "INSERT INTO files(path, lang, mtime_ns, size, sha256) VALUES (?,?,?,?,?)",
                (rel_path, lang, mtime_ns, size, digest),
            )
            qual_to_id: dict[str, int] = {}
            name_to_id: dict[str, int] = {}
            for node in nodes:
                cursor = conn.execute(
                    "INSERT INTO nodes(file_path, name, qualname, kind, line_start, line_end, signature, docstring)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (
                        rel_path,
                        node["name"],
                        node["qualname"],
                        node["kind"],
                        node["line_start"],
                        node["line_end"],
                        node["signature"],
                        node.get("docstring", ""),
                    ),
                )
                node_id = int(cursor.lastrowid)
                qual_to_id[node["qualname"]] = node_id
                name_to_id.setdefault(node["name"], node_id)
                try:
                    conn.execute(
                        "INSERT INTO nodes_fts(rowid,name,qualname,file_path,signature,docstring) VALUES (?,?,?,?,?,?)",
                        (node_id, _split_identifier_tokens(node["name"]), node["qualname"], _split_identifier_tokens(rel_path), node["signature"], node.get("docstring", "")),
                    )
                except sqlite3.OperationalError:
                    pass
            for edge in edges:
                src_key = edge["src_key"]
                src_id = None
                if src_key is not None:
                    src_id = qual_to_id.get(src_key, name_to_id.get(src_key))
                conn.execute(
                    "INSERT INTO edges(src_id, src_file, dst_name, dst_id, kind, line, via, origin)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (src_id, rel_path, edge["dst_name"], None, edge["kind"], edge["line"], edge.get("via", ""), edge["origin"]),
                )
            stats["indexed_files"] += 1

        if stats["indexed_files"] or stats["deleted_files"] or should_force or _has_dangling_edges(conn):
            _resolve_all_edges(conn)
        _store_last_head(conn, root.resolve())
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('extractor_version', ?)",
            (EXTRACTOR_VERSION,),
        )
        conn.commit()
        stats["nodes"] = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        stats["edges"] = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        changed = (
            stats["indexed_files"] or stats["updated_files"]
            or stats["deleted_files"] or stats["error_files"]
        )
        prompt_index = Path(resolved_db).parent / PROMPT_INDEX_FILENAME
        if changed or not prompt_index.is_file():
            _write_prompt_index(conn, resolved_db)
    finally:
        conn.close()
    # Alias comodos para consumidores que esperan nombres cortos.
    stats["indexed"] = stats["indexed_files"]
    stats["skipped"] = stats["skipped_files"]
    stats["deleted"] = stats["deleted_files"]
    stats["unchanged_files"] = stats["skipped_files"]
    return stats


# ---------------------------------------------------------------------------
# Consultas de grafo
# ---------------------------------------------------------------------------


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict]:
    """Convierte filas SQLite a dicts planos."""
    return [dict(row) for row in rows]


def _target_node_ids(conn: sqlite3.Connection, target: str) -> list[int]:
    """Resuelve un nombre o cualificado a los ids de nodos coincidentes."""
    return [
        row[0]
        for row in conn.execute(
            "SELECT id FROM nodes WHERE name = ? OR qualname = ?", (target, target)
        ).fetchall()
    ]


def _walk(
    conn: sqlite3.Connection, target: str, depth: int, direction: str
) -> list[dict]:
    """Recorre `direction` (`callers`/`callees`) con `WITH RECURSIVE` hasta `depth`."""
    depth = max(0, int(depth))
    target_ids = _target_node_ids(conn, target)
    if not target_ids or depth == 0:
        return []
    placeholders = ",".join("?" * len(target_ids))
    join_clause = (
        "JOIN edges e ON e.dst_id = w.id"
        if direction == "callers"
        else "JOIN edges e ON e.src_id = w.id"
    )
    next_id = "e.src_id" if direction == "callers" else "e.dst_id"
    sql = f"""
    WITH RECURSIVE walk(id, hop, edge_kind, line, via) AS (
        SELECT id, 0, '', NULL, '' FROM nodes WHERE id IN ({placeholders})
        UNION
        SELECT {next_id}, w.hop + 1, e.kind, e.line, e.via
        FROM walk w {join_clause}
        WHERE w.hop < ? AND {next_id} IS NOT NULL
    )
    SELECT n.name, n.qualname, n.kind, n.file_path, n.line_start, n.line_end,
           MIN(w.hop) AS hop, w.edge_kind, w.line, w.via
    FROM walk w JOIN nodes n ON n.id = w.id
    WHERE w.hop > 0
    GROUP BY n.id
    ORDER BY hop, n.name, n.qualname
    """
    rows = conn.execute(sql, (*target_ids, depth)).fetchall()
    result = _rows_to_dicts(rows)
    for item in result:
        if not item.get("via"):
            item.pop("via", None)
    return result


def query_callers(
    root: Path,
    target: str,
    depth: int = 2,
    scope: str = "local",
    db_path: Path | None = None,
) -> list[dict]:
    """Devuelve quienes llaman (directa o transitivamente) a `target`.

    Args:
        root (Path): Raiz del repositorio.
        target (str): Nombre o cualificado del simbolo buscado.
        depth (int): Hop maximo a recorrer.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        list[dict]: Nodos invocantes con `hop` (1 = llamada directa).
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        return _walk(conn, target, depth, "callers")
    finally:
        conn.close()


def query_find(
    root: Path, query: str = "", *, identifiers: list[str] | None = None,
    limit: int = 10, full: bool = False, scope: str = "local",
    db_path: Path | None = None,
) -> dict:
    """Busca símbolos y adjunta el código fuente del resultado.

    Args:
        root: Raíz del repositorio que contiene los archivos indexados.
        query: Texto para buscar por nombre, firma o docstring.
        identifiers: Nombres extraídos de una consulta que se buscan en lote.
        limit: Número máximo de símbolos devueltos.
        full: Incluye el resto del archivo en el fragmento de código.
        scope: Alcance de la base cuando `db_path` no está definido.
        db_path: Ruta explícita de la base SQLite.

    Returns:
        dict: Diccionario con la lista de símbolos y sus fragmentos de código.
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        identifiers = [x.strip() for x in (identifiers or []) if x.strip()]
        params: list = []
        if identifiers:
            clauses = []
            for ident in identifiers:
                clauses.append("lower(n.name)=lower(?) OR lower(n.name) LIKE lower(?)")
                params.extend((ident, ident + "%"))
            rank_sql = "CASE " + " ".join("WHEN lower(n.name)=lower(?) THEN 0" for _ in identifiers) + " " + " ".join("WHEN lower(n.name) LIKE lower(?) THEN 1" for _ in identifiers) + " ELSE 999 END"
            rank_params = identifiers + [ident + "%" for ident in identifiers]
            sql = "SELECT n.*, (SELECT COUNT(*) FROM edges e WHERE e.dst_id=n.id) callers_count, " + rank_sql + " rank FROM nodes n WHERE " + " OR ".join(f"({c})" for c in clauses) + " ORDER BY rank, n.file_path, n.line_start LIMIT ?"
            params = rank_params + params + [max(1, limit)]
        else:
            q = query.strip()
            if not q:
                return {"results": []}
            q_lower = q.lower()
            stopwords = {
                "de", "la", "el", "en", "para", "por", "con", "the", "of", "to",
                "and", "in", "los", "las", "un", "una", "del", "al",
            }
            terms: set[str] = set()
            for raw in re.findall(r"[\w$]+", q, flags=re.UNICODE):
                for token in _split_identifier_tokens(raw).lower().split():
                    if len(token) > 1 and token not in stopwords:
                        terms.add(token)
            if not terms:
                terms = {q_lower}
            # FTS5: OR de terminos con prefijo si >= 3 chars (operadores citados).
            fts_expr = " OR ".join(
                ('"' + token.replace('"', '""') + '"*') if len(token) >= 3
                else ('"' + token.replace('"', '""') + '"')
                for token in sorted(terms)
            )
            candidates: dict[int, dict] = {}
            bm25_by_id: dict[int, float] = {}
            try:
                for row in conn.execute(
                    "SELECT n.*, (SELECT COUNT(*) FROM edges e WHERE e.dst_id=n.id) callers_count,"
                    " bm25(nodes_fts) AS bm25_score FROM nodes n"
                    " JOIN nodes_fts ON nodes_fts.rowid = n.id"
                    " WHERE nodes_fts MATCH ? ORDER BY bm25(nodes_fts)",
                    (fts_expr,),
                ).fetchall():
                    item = dict(row)
                    candidates[item["id"]] = item
                    bm25_by_id[item["id"]] = float(item.get("bm25_score") or 0.0)
            except sqlite3.OperationalError:
                pass
            like_clauses = []
            like_params: list[str] = []
            for token in sorted(terms):
                like_clauses.append(
                    "(n.name LIKE ? OR n.qualname LIKE ? OR n.file_path LIKE ?"
                    " OR n.signature LIKE ? OR n.docstring LIKE ?)"
                )
                like_params.extend([f"%{token}%"] * 5)
            like_clauses.append("(n.name LIKE ? OR lower(n.name)=lower(?) OR lower(n.name) LIKE lower(?))")
            like_params.extend(("%" + q + "%", q, q + "%"))
            for row in conn.execute(
                "SELECT n.*, (SELECT COUNT(*) FROM edges e WHERE e.dst_id=n.id) callers_count"
                f" FROM nodes n WHERE {' OR '.join(like_clauses)}",
                like_params,
            ).fetchall():
                item = dict(row)
                candidates.setdefault(item["id"], item)

            def _tokens(value: object) -> set[str]:
                return set(_split_identifier_tokens(str(value or "")).lower().split())

            single_term = bool(q) and not any(ch.isspace() for ch in q)
            strong_ids: set[int] = set()
            ranked = []
            for item in candidates.values():
                if single_term and q_lower in " ".join(
                    str(item.get(field) or "").lower()
                    for field in ("name", "qualname", "file_path", "signature", "docstring")
                ):
                    strong_ids.add(item["id"])
                name_tokens = _tokens(item.get("name"))
                file_tokens = _tokens(item.get("file_path"))
                sig_tokens = _tokens(item.get("signature"))
                doc_tokens = _tokens(item.get("docstring"))
                all_tokens = name_tokens | file_tokens | sig_tokens | doc_tokens
                name_lower = str(item.get("name") or "").lower()
                exact_or_prefix = (
                    2 if name_lower == q_lower
                    else 1 if q_lower and name_lower.startswith(q_lower)
                    else 0
                )
                matched = len(terms & all_tokens)
                weighted = sum(
                    (10 if token in name_tokens else 0)
                    + (4 if token in file_tokens else 0)
                    + (3 if token in sig_tokens else 0)
                    + (1 if token in doc_tokens else 0)
                    for token in terms
                )
                ranked.append((
                    -exact_or_prefix, -matched, -weighted,
                    bm25_by_id.get(item["id"], 0.0),
                    str(item.get("file_path") or ""), item.get("line_start") or 0,
                    str(item.get("name") or ""), item,
                ))
            # Consulta de identificador unico: con un match fuerte, fuera el ruido
            # que solo coincide por un sub-token parcial (ej. "item" en handleItem).
            if single_term and strong_ids:
                ranked = [entry for entry in ranked if entry[7]["id"] in strong_ids]
            ranked.sort(key=lambda entry: entry[:7])
            rows = [entry[7] for entry in ranked[: max(1, limit)]]
        if identifiers:
            rows = conn.execute(sql, params).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item.pop("rank", None)
            item.pop("bm25_score", None)
            path = Path(root) / item["file_path"]
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                start = max(1, item["line_start"] or 1)
                end = len(lines) if full else min(len(lines), start + 11)
                item["snippet"] = "\n".join(f"{i}: {lines[i-1]}" for i in range(start, end+1))
                item["code"] = item["snippet"]
            except OSError:
                item["snippet"] = item["code"] = ""
            results.append(item)
        return {"results": results}
    finally:
        conn.close()


def query_callees(
    root: Path,
    target: str,
    depth: int = 2,
    scope: str = "local",
    db_path: Path | None = None,
) -> list[dict]:
    """Devuelve a quienes llama (directa o transitivamente) `target`.

    Args:
        root (Path): Raiz del repositorio.
        target (str): Nombre o cualificado del simbolo buscado.
        depth (int): Hop maximo a recorrer.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        list[dict]: Nodos invocados con `hop` (1 = llamada directa).
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        return _walk(conn, target, depth, "callees")
    finally:
        conn.close()


def query_impact(
    root: Path,
    target: str,
    depth: int = 2,
    scope: str = "local",
    db_path: Path | None = None,
) -> list[dict]:
    """Devuelve nodos y archivos impactados al cambiar `target`.

    Acepta un nombre/cualificado de simbolo o una ruta relativa POSIX de
    archivo. Para un simbolo incluye el propio simbolo (`hop` 0) y sus
    invocantes transitivos; para un archivo incluye sus simbolos en
    `hop` 0 y los invocantes de estos. Ademas emite una fila por archivo
    afectado (`kind="file"`).

    Args:
        root (Path): Raiz del repositorio.
        target (str): Simbolo o ruta relativa de archivo.
        depth (int): Hop maximo para invocantes.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        list[dict]: Filas con `hop` ordenadas por hop y nombre.
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        normalized = target.replace("\\", "/")
        file_row = conn.execute(
            "SELECT path FROM files WHERE path = ?", (normalized,)
        ).fetchone()
        rows: list[dict] = []
        affected_files: dict[str, int] = {}

        def note_file(file_path: str, hop: int) -> None:
            """Registra el hop minimo conocido para un archivo afectado."""
            if file_path not in affected_files or hop < affected_files[file_path]:
                affected_files[file_path] = hop

        if file_row is not None:
            base_rows = conn.execute(
                "SELECT name, qualname, kind, file_path, line_start, line_end,"
                " 0 AS hop, '' AS edge_kind, NULL AS line, '' AS via FROM nodes WHERE file_path = ?",
                (normalized,),
            ).fetchall()
            rows.extend(_rows_to_dicts(base_rows))
            note_file(normalized, 0)
            seeds = [
                row["name"] for row in base_rows
            ] + [row["qualname"] for row in base_rows]
            seen_names: set[str] = set()
            for seed in seeds:
                if seed in seen_names:
                    continue
                seen_names.add(seed)
                for caller in _walk(conn, seed, depth, "callers"):
                    caller = dict(caller)
                    caller["_seed_file"] = normalized
                    rows.append(caller)
                    note_file(caller["file_path"], caller["hop"])
        else:
            target_ids = _target_node_ids(conn, target)
            if not target_ids:
                return []
            placeholders = ",".join("?" * len(target_ids))
            base_rows = conn.execute(
                "SELECT name, qualname, kind, file_path, line_start, line_end,"
                f" 0 AS hop, '' AS edge_kind, NULL AS line, '' AS via FROM nodes WHERE id IN ({placeholders})",
                tuple(target_ids),
            ).fetchall()
            rows.extend(_rows_to_dicts(base_rows))
            for row in base_rows:
                note_file(row["file_path"], 0)
            for caller in _walk(conn, target, depth, "callers"):
                rows.append(caller)
                note_file(caller["file_path"], caller["hop"])

        # Dedup por cualificado conservando el hop minimo.
        best: dict[tuple[str, str], dict] = {}
        for row in rows:
            key = (row.get("file_path", ""), row.get("qualname", row.get("name", "")))
            row.pop("_seed_file", None)
            if key not in best or row.get("hop", 0) < best[key].get("hop", 0):
                best[key] = row
        result = list(best.values())
        for file_path, hop in sorted(affected_files.items()):
            result.append(
                {
                    "name": file_path,
                    "qualname": file_path,
                    "kind": "file",
                    "file_path": file_path,
                    "line_start": None,
                    "line_end": None,
                    "hop": hop,
                    "edge_kind": "",
                    "line": None,
                    "via": "",
                }
            )
        result.sort(key=lambda r: (r.get("hop", 0), r.get("kind") == "file", r.get("name", "")))
        return result
    finally:
        conn.close()


def count_unconfirmed(
    root: Path, target: str, scope: str = "local", db_path: Path | None = None
) -> int:
    """Cuenta llamadas al nombre de `target` que no se pudieron atribuir a un simbolo."""
    conn = _connect(_resolve_db_path(Path(root), scope, db_path))
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM edges WHERE ambiguous = 1 AND dst_name = ?",
            (re.split(r"[.:]", target)[-1],),
        ).fetchone()[0]
    finally:
        conn.close()


def query_dead_code(
    root: Path, scope: str = "local", db_path: Path | None = None
) -> list[dict]:
    """Devuelve simbolos sin aristas entrantes ni llamadas sin confirmar a su nombre.

    Excluye `main`, dunder (`__*__`), `test_*` y todo lo bajo `tests/`.

    Args:
        root (Path): Raiz del repositorio.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        list[dict]: Simbolos sin referencias entrantes.
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        rows = conn.execute(
            """
            SELECT n.name, n.qualname, n.kind, n.file_path, n.line_start, n.line_end,
                   n.signature
            FROM nodes n
            WHERE NOT EXISTS (
                SELECT 1 FROM edges e WHERE e.dst_id = n.id
            )
            AND n.name NOT IN (SELECT dst_name FROM edges WHERE ambiguous = 1)
            AND n.name <> 'main'
            AND n.kind <> 'module'
            AND substr(n.name, 1, 2) <> '__'
            AND substr(n.name, 1, 5) <> 'test_'
            AND n.file_path NOT LIKE 'tests/%'
            AND n.file_path NOT LIKE '%/tests/%'
            ORDER BY n.file_path, n.line_start, n.name
            """
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def query_path(
    root: Path,
    src: str,
    dst: str,
    max_depth: int = 5,
    scope: str = "local",
    db_path: Path | None = None,
) -> list[dict]:
    """Devuelve el camino mas corto dirigido de `src` a `dst` (invocante -> invocado).

    Args:
        root (Path): Raiz del repositorio.
        src (str): Simbolo origen (nombre o cualificado).
        dst (str): Simbolo destino (nombre o cualificado).
        max_depth (int): Longitud maxima del camino en aristas.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        list[dict]: Nodos del camino en orden con `hop` creciente; vacio si no hay camino.
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        src_ids = set(_target_node_ids(conn, src))
        dst_ids = set(_target_node_ids(conn, dst))
        if not src_ids or not dst_ids:
            return []

        adjacency: dict[int, list[tuple[int, str]]] = {}
        edges = conn.execute(
            "SELECT src_id, dst_id, kind FROM edges WHERE src_id IS NOT NULL AND dst_id IS NOT NULL"
        ).fetchall()
        for edge in edges:
            adjacency.setdefault(edge["src_id"], []).append((edge["dst_id"], edge["kind"]))

        # BFS con multiples fuentes; cada nodo guarda su mejor padre y arista.
        parent: dict[int, tuple[int | None, str]] = {}
        queue: deque[tuple[int, int]] = deque()
        for node_id in sorted(src_ids):
            parent[node_id] = (None, "")
            queue.append((node_id, 0))
        found: int | None = None
        if src_ids & dst_ids:
            found = sorted(src_ids & dst_ids)[0]
        while queue and found is None:
            node_id, hop = queue.popleft()
            if hop >= max_depth:
                continue
            for next_id, kind in sorted(adjacency.get(node_id, [])):
                if next_id in parent:
                    continue
                parent[next_id] = (node_id, kind)
                if next_id in dst_ids:
                    found = next_id
                    queue.clear()
                    break
                queue.append((next_id, hop + 1))
        if found is None:
            return []

        chain: list[int] = []
        edge_kinds: list[str] = []
        cursor: int | None = found
        while cursor is not None:
            chain.append(cursor)
            prev, kind = parent[cursor]
            edge_kinds.append(kind)
            cursor = prev
        chain.reverse()
        edge_kinds.reverse()

        rows_by_id = {
            row["id"]: dict(row)
            for row in conn.execute(
                f"SELECT id, name, qualname, kind, file_path, line_start, line_end FROM nodes WHERE id IN ({','.join('?' * len(chain))})",
                tuple(chain),
            ).fetchall()
        }
        result: list[dict] = []
        for idx, node_id in enumerate(chain):
            row = rows_by_id.get(node_id, {"id": node_id})
            row = {**row, "hop": idx, "edge_kind": edge_kinds[idx] if idx < len(edge_kinds) else ""}
            result.append(row)
        return result
    finally:
        conn.close()


def get_neighborhood(
    root: Path,
    target: str,
    depth: int = 2,
    scope: str = "local",
    db_path: Path | None = None,
) -> dict[str, int]:
    """Devuelve el vecindario de `target` como mapa clave -> hop minimo.

    Las claves son nombres de simbolo, cualificados y rutas POSIX de los
    archivos de los simbolos vecinos (y del propio objetivo, `hop` 0).
    Se recorren aristas en ambas direcciones (invocantes e invocados).

    Args:
        root (Path): Raiz del repositorio.
        target (str): Simbolo (nombre/cualificado) o ruta de archivo.
        depth (int): Hop maximo a explorar.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.

    Returns:
        dict[str, int]: Clave -> hop minimo (0 para el objetivo).
    """
    conn, _ = _open_synced(Path(root), scope, db_path)
    try:
        normalized = target.replace("\\", "/")
        file_row = conn.execute(
            "SELECT path FROM files WHERE path = ?", (normalized,)
        ).fetchone()
        if file_row is not None:
            seed_ids = [
                row[0]
                for row in conn.execute(
                    "SELECT id FROM nodes WHERE file_path = ?", (normalized,)
                ).fetchall()
            ]
        else:
            seed_ids = _target_node_ids(conn, target)
        if not seed_ids:
            return {target: 0} if file_row is None else {normalized: 0}

        adjacency: dict[int, set[int]] = {}
        for edge in conn.execute(
            "SELECT src_id, dst_id FROM edges WHERE src_id IS NOT NULL AND dst_id IS NOT NULL"
        ).fetchall():
            adjacency.setdefault(edge["src_id"], set()).add(edge["dst_id"])
            adjacency.setdefault(edge["dst_id"], set()).add(edge["src_id"])

        node_rows = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, name, qualname, file_path FROM nodes"
            ).fetchall()
        }

        hop_of: dict[int, int] = {node_id: 0 for node_id in seed_ids}
        queue: deque[int] = deque(sorted(seed_ids))
        while queue:
            node_id = queue.popleft()
            hop = hop_of[node_id]
            if hop >= max(0, int(depth)):
                continue
            for neighbor in sorted(adjacency.get(node_id, ())):
                if neighbor not in hop_of:
                    hop_of[neighbor] = hop + 1
                    queue.append(neighbor)

        result: dict[str, int] = {}

        def note(key: str | None, hop: int) -> None:
            """Registra el hop minimo para una clave de vecindario."""
            if key and (key not in result or hop < result[key]):
                result[key] = hop

        if file_row is not None:
            note(normalized, 0)
        for node_id, hop in hop_of.items():
            row = node_rows.get(node_id)
            if not row:
                continue
            note(row["name"], hop)
            note(row["qualname"], hop)
            note(row["file_path"], hop)
        return result
    finally:
        conn.close()


def get_existing_anchors(
    root: Path, scope: str = "local", db_path: Path | None = None, sync: bool = True
) -> tuple[set[str], set[str]]:
    """Devuelve los archivos y simbolos existentes para detectar referencias stale.

    Args:
        root (Path): Raiz del repositorio.
        scope (str): Alcance de la base cuando `db_path` es None.
        db_path (Path | None): Ruta explicita de la base.
        sync (bool): Si es False, lee la base ya sincronizada en modo solo
            lectura sin crearla ni tocarla; sin base devuelve conjuntos vacios.

    Returns:
        tuple[set[str], set[str]]: `(archivos_posix, nombres_de_simbolo)`.
    """
    if sync:
        conn, _ = _open_synced(Path(root), scope, db_path)
    else:
        resolved = _resolve_db_path(Path(root), scope, db_path).resolve()
        if not resolved.exists():
            return set(), set()
        try:
            conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
        except Exception:
            return set(), set()
    try:
        files = {
            row[0] for row in conn.execute("SELECT path FROM files").fetchall()
        }
        symbols = {
            row[0] for row in conn.execute("SELECT DISTINCT name FROM nodes").fetchall()
        }
        return files, symbols
    except Exception:
        if not sync:
            return set(), set()
        raise
    finally:
        conn.close()


def format_compact(rows: list[dict]) -> str:
    """Formatea filas del grafo como una linea por item, minimo gasto de tokens.

    Args:
        rows (list[dict]): Filas devueltas por las consultas del grafo.

    Returns:
        str: Bloque de texto con una linea por fila; vacio si no hay filas.
    """
    lines: list[str] = []
    for row in rows:
        hop = row.get("hop")
        kind = row.get("kind", "")
        name = row.get("name", "")
        qualname = row.get("qualname", "")
        file_path = row.get("file_path", "")
        line_start = row.get("line_start")
        label = name or qualname
        if qualname and qualname != name:
            label = f"{name} ({qualname})" if name else qualname
        parts: list[str] = []
        if hop is not None:
            parts.append(f"hop{hop}")
        if kind:
            parts.append(kind)
        parts.append(label)
        location = file_path
        if line_start:
            location = f"{location}:{line_start}" if location else f":{line_start}"
        if location:
            parts.append(f"[{location}]")
        if row.get("edge_kind"):
            parts.append(f"via {row['edge_kind']}")
        lines.append(" ".join(part for part in parts if part))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_argument_parser() -> argparse.ArgumentParser:
    """Construye el parser CLI con los subcomandos del grafo."""
    parser = argparse.ArgumentParser(
        prog="code_graph.py",
        description="Indice incremental y consultas del grafo de codigo.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        """Agrega los argumentos compartidos a un subcomando."""
        sub.add_argument("--root", type=Path, default=Path.cwd(), help="Raiz del repositorio.")
        sub.add_argument("--scope", default="local", choices=("local", "global"), help="Alcance de la base.")
        sub.add_argument("--json", action="store_true", help="Emite JSON compacto.")

    index_parser = subparsers.add_parser("index", help="Sincroniza el indice.")
    add_common(index_parser)
    index_parser.add_argument("--file", type=Path, default=None, help="Reindexa un archivo sin recorrer el repo.")
    index_parser.add_argument("--force", "--rebuild", action="store_true", help="Fuerza reindexado completo ignorando mtime/sha256.")

    for command in ("callers", "callees", "impact"):
        sub = subparsers.add_parser(command, help=f"Consulta {command}.")
        add_common(sub)
        sub.add_argument("target_pos", nargs="?", default=None, help="Simbolo o archivo objetivo.")
        sub.add_argument("--target", default=None, help="Simbolo o archivo objetivo.")
        sub.add_argument("--depth", type=int, default=2, help="Hop maximo (por defecto: 2).")

    dead_parser = subparsers.add_parser("dead-code", help="Lista simbolos sin uso.")
    add_common(dead_parser)

    find_parser = subparsers.add_parser("find", help="Busca simbolos y devuelve codigo fuente.")
    add_common(find_parser)
    find_parser.add_argument("query_pos", nargs="?", default="")
    find_parser.add_argument("--identifiers", default="")
    find_parser.add_argument("--limit", type=int, default=10)
    find_parser.add_argument("--full", action="store_true")

    path_parser = subparsers.add_parser("path", help="Camino mas corto entre dos simbolos.")
    add_common(path_parser)
    path_parser.add_argument("src_pos", nargs="?", default=None, help="Simbolo origen.")
    path_parser.add_argument("dst_pos", nargs="?", default=None, help="Simbolo destino.")
    path_parser.add_argument("--src", default=None, help="Simbolo origen.")
    path_parser.add_argument("--dst", default=None, help="Simbolo destino.")
    path_parser.add_argument("--depth", type=int, default=5, help="Longitud maxima (por defecto: 5).")
    path_parser.add_argument("--max-depth", type=int, default=None, help="Alias de --depth.")
    return parser


def _emit(rows: list[dict], as_json: bool) -> None:
    """Imprime el resultado de una consulta en JSON o formato compacto."""
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    else:
        text = format_compact(rows)
        if text:
            print(text)


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de code_graph.py."""
    args = build_argument_parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"Error: --root no es un directorio: {root}", file=sys.stderr)
        return 1

    if args.command == "index":
        stats = (
            sync_file(root, args.file, scope=args.scope, force=args.force)
            if args.file is not None
            else sync_graph(root, scope=args.scope, force=args.force)
        )
        if args.json:
            print(json.dumps(stats, ensure_ascii=False, separators=(",", ":"), default=str))
        else:
            for key in ("indexed_files", "skipped_files", "updated_files", "deleted_files", "error_files", "nodes", "edges", "forced"):
                print(f"{key}={stats[key]}")
            print(f"db_path={stats['db_path']}")
        return 0

    if args.command == "dead-code":
        _emit(query_dead_code(root, scope=args.scope), args.json)
        return 0

    if args.command == "find":
        result = query_find(root, args.query_pos, identifiers=args.identifiers.split(",") if args.identifiers else None, limit=args.limit, full=args.full, scope=args.scope)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        else:
            for item in result["results"]:
                print(f"{item['name']} {item['file_path']}:{item['line_start']}\n{item['snippet']}")
        return 0

    if args.command == "path":
        src = args.src or args.src_pos
        dst = args.dst or args.dst_pos
        if not src or not dst:
            print("Error: path requiere --src y --dst.", file=sys.stderr)
            return 1
        max_depth = args.max_depth if args.max_depth is not None else args.depth
        _emit(query_path(root, src, dst, max_depth=max_depth, scope=args.scope), args.json)
        return 0

    target = args.target or args.target_pos
    if not target:
        print(f"Error: {args.command} requiere --target.", file=sys.stderr)
        return 1
    query = {
        "callers": query_callers,
        "callees": query_callees,
        "impact": query_impact,
    }[args.command]
    _emit(query(root, target, depth=args.depth, scope=args.scope), args.json)
    pending = count_unconfirmed(root, target, scope=args.scope) if args.command != "callees" else 0
    if pending:
        print(UNCONFIRMED_NOTE.format(count=pending, name=target), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
