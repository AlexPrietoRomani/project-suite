#!/usr/bin/env python3
"""Archivo: repo_map.py
Autor: project-suite

Descripcion:
    Genera un mapa compacto de estructura, simbolos (clases, funciones, metodos
    y exports) e imports de un repositorio. Usa `ast` para Python y extractores
    regex ligeros para JS/TS/Rust/R/SQL/Astro. Es el acelerador CLI portable
    preferente frente a servidores MCP de grafo de codigo: no arranca procesos
    residentes ni consume tokens por turno.

Acciones Principales:
    - Recorre el arbol de archivos omitiendo directorios pesados.
    - Extrae imports y simbolos por lenguaje con salida textual o JSON.

Estructura Interna:
    - `build_repo_map`: recorre y extrae el mapa de un repositorio.
    - `render_text`: compone la salida compacta para agentes.
    - `main`: punto de entrada CLI.

Entradas / Dependencias:
    - Arbol de archivos bajo `--root` / `--path`.

Salidas / Efectos:
    - Imprime el mapa en stdout. No escribe archivos.

Ejecucion:
    python scripts/repo_map.py --root . --ext py,ts --max-files 100 [--json]

Argumentos:
    - --root: Path - Raiz del repositorio (por defecto: directorio actual).
    - --path: str - Subdirectorio relativo a --root.
    - --ext: str - Extensiones separadas por coma (ej: py,ts,sql).
    - --max-files: int - Maximo de archivos a mapear (por defecto: 100).
    - --json: flag - Emite el mapa estructurado en JSON compacto.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

IGNORED_DIRS = frozenset(
    {".git", "node_modules", "__pycache__", ".venv", "dist", "build", ".opencode", ".project-suite", ".worktrees"}
)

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

MAX_SIGNATURE_CHARS = 60

KIND_LABEL: dict[str, str] = {
    "class": "class",
    "function": "def",
    "method": "method",
    "interface": "interface",
    "type": "type",
    "enum": "enum",
    "variable": "const",
    "struct": "struct",
    "trait": "trait",
    "module": "mod",
    "impl": "impl",
}

_JS_FROM_RE = re.compile(
    r"""(?m)^\s*(?:import|export)\s[^'"]*?\bfrom\s+['"]([^'"]+)['"]"""
)
_JS_BARE_IMPORT_RE = re.compile(r"""(?m)^\s*import\s+['"]([^'"]+)['"]""")
_JS_REQUIRE_RE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
_JS_CLASS_RE = re.compile(
    r"(?m)^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)"
)
_JS_FUNC_RE = re.compile(
    r"(?m)^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)"
)
_JS_VARIABLE_RE = re.compile(
    r"(?m)^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    r"(?:async\s*)?(?:function\b|\(|\w+\s*=>)"
)
_JS_TYPE_RE = re.compile(
    r"(?m)^\s*(?:export\s+)?(interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)
_JS_METHOD_RE = re.compile(
    r"(?m)^\s{2,}(?:public\s+|private\s+|protected\s+|static\s+|async\s+|get\s+|set\s+)*"
    r"([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{\s*$"
)
_JS_KEYWORDS = frozenset(
    {"if", "for", "while", "switch", "catch", "else", "function", "return", "do", "try", "new"}
)

_RS_USE_RE = re.compile(r"(?m)^\s*(?:pub\s+)?use\s+([^;]+);")
_RS_SYMBOL_RE = re.compile(
    r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?(fn|struct|enum|trait|mod|impl)\s+([A-Za-z_]\w*)"
)

_R_LIB_RE = re.compile(r'''(?m)^\s*(?:library|require)\(\s*["']?([\w.]+)["']?\s*\)''')
_R_SOURCE_RE = re.compile(r'''(?m)^\s*source\(\s*["']([^"']+)["']''')
_R_FUNC_RE = re.compile(r"(?m)^\s*([A-Za-z.][\w.]*)\s*(?:<-|=)\s*function\b")
_R_SET_RE = re.compile(r'''(?m)^\s*set(?:Class|Generic|Method)\(\s*["']([\w.]+)["']''')

_SQL_OBJECT_RE = re.compile(
    r"(?im)^\s*create\s+(?:or\s+replace\s+)?(table|view|materialized\s+view|index|"
    r"schema|function|trigger)\s+(?:if\s+not\s+exists\s+)?([\w.\"`\[\]]+)"
)


def normalize_extensions(raw: str | None) -> set[str]:
    """Normaliza la lista de extensiones separadas por coma a sufijos con punto.

    Args:
        raw (str | None): Cadena como "py,ts" o ".sql"; None usa todas las soportadas.

    Returns:
        set[str]: Sufijos normalizados en minusculas (ej: {".py", ".ts"}).
    """
    if not raw:
        return set(LANG_BY_EXT)
    extensions: set[str] = set()
    for part in raw.split(","):
        token = part.strip().lower()
        if not token:
            continue
        extensions.add(token if token.startswith(".") else f".{token}")
    return extensions or set(LANG_BY_EXT)


def collect_source_files(
    root: Path, subdir: str | None, extensions: set[str]
) -> list[Path]:
    """Recolecta de forma determinista los archivos fuente que coinciden con los filtros.

    Args:
        root (Path): Raiz del repositorio.
        subdir (str | None): Subdirectorio o archivo relativo a la raiz.
        extensions (set[str]): Sufijos permitidos.

    Returns:
        list[Path]: Rutas absolutas ordenadas; vacia si la base no existe o escapa de la raiz.
    """
    resolved_root = root.resolve()
    base = (resolved_root / subdir).resolve() if subdir else resolved_root
    if not base.is_relative_to(resolved_root) or not base.exists():
        return []

    if base.is_file():
        return [base] if base.suffix.lower() in extensions else []

    try:
        proc = subprocess.run(
            ["git", "-C", str(resolved_root), "ls-files", "-z", "-co", "--exclude-standard"],
            capture_output=True, check=False, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is not None and proc.returncode == 0:
        found = []
        base_relative = base.relative_to(resolved_root)
        for raw in proc.stdout.split(b"\0"):
            if not raw:
                continue
            relative = Path(raw.decode("utf-8", errors="replace"))
            parts = relative.parts
            if relative.suffix.lower() not in extensions:
                continue
            if any(part in IGNORED_DIRS for part in parts[:-1]):
                continue
            if any(parts[index:index + 2] in ((".claude", "worktrees"), (".codex", "worktrees")) for index in range(len(parts) - 1)):
                continue
            if base_relative.parts and parts[:len(base_relative.parts)] != base_relative.parts:
                continue
            path = resolved_root / relative
            if path.is_file():
                found.append(path)
        return sorted(found)

    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        current_parts = Path(dirpath).relative_to(base).parts
        prune_worktrees = bool(current_parts and current_parts[-1] in {".claude", ".codex"})
        dirnames[:] = sorted(name for name in dirnames if name not in IGNORED_DIRS and not (prune_worktrees and name == "worktrees"))
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() in extensions:
                found.append(Path(dirpath) / filename)
    return sorted(found)


def _truncate(text: str, limit: int = MAX_SIGNATURE_CHARS) -> str:
    """Recorta un fragmento de firma para mantener el mapa compacto."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    return collapsed if len(collapsed) <= limit else f"{collapsed[: limit - 1]}…"


def _dedupe_symbols(symbols: list[dict[str, str]]) -> list[dict[str, str]]:
    """Elimina simbolos repetidos conservando el orden de aparicion."""
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, str]] = []
    for symbol in symbols:
        key = (symbol["kind"], symbol["name"])
        if key not in seen:
            seen.add(key)
            result.append(symbol)
    return result


def _symbol(kind: str, name: str, signature: str = "") -> dict[str, str]:
    """Construye la estructura canonica de un simbolo extraido."""
    return {"kind": kind, "name": name, "signature": _truncate(signature)}


def _extract_python(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Extrae imports y simbolos de un archivo Python usando `ast`."""
    tree = ast.parse(text)
    imports: list[str] = []
    symbols: list[dict[str, str]] = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(f"{'.' * node.level}{node.module or ''}")
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(base) for base in node.bases)
            symbols.append(_symbol("class", node.name, f"({bases})" if bases else ""))
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(
                        _symbol("method", child.name, f"({ast.unparse(child.args)})")
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(_symbol("function", node.name, f"({ast.unparse(node.args)})"))

    return imports, symbols


def _extract_js_like(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Extrae imports y simbolos de JS/TS/TSX/Astro con extractores regex ligeros."""
    imports = [match.group(1) for match in _JS_FROM_RE.finditer(text)]
    imports += [match.group(1) for match in _JS_BARE_IMPORT_RE.finditer(text)]
    imports += [match.group(1) for match in _JS_REQUIRE_RE.finditer(text)]

    symbols = [_symbol("class", match.group(1)) for match in _JS_CLASS_RE.finditer(text)]
    symbols += [_symbol("function", match.group(1)) for match in _JS_FUNC_RE.finditer(text)]
    symbols += [
        _symbol(match.group(1), match.group(2)) for match in _JS_TYPE_RE.finditer(text)
    ]
    symbols += [
        _symbol("variable", match.group(1)) for match in _JS_VARIABLE_RE.finditer(text)
    ]
    symbols += [
        _symbol("method", match.group(1))
        for match in _JS_METHOD_RE.finditer(text)
        if match.group(1) not in _JS_KEYWORDS
    ]
    return imports, _dedupe_symbols(symbols)


def _extract_rust(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Extrae imports (`use`) y simbolos de un archivo Rust."""
    imports = [match.group(1).strip() for match in _RS_USE_RE.finditer(text)]
    kind_map = {
        "fn": "function",
        "struct": "struct",
        "enum": "enum",
        "trait": "trait",
        "mod": "module",
        "impl": "impl",
    }
    symbols = [
        _symbol(kind_map[match.group(1)], match.group(2))
        for match in _RS_SYMBOL_RE.finditer(text)
    ]
    return imports, symbols


def _extract_r(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Extrae dependencias y funciones/clases de un archivo R."""
    imports = [match.group(1) for match in _R_LIB_RE.finditer(text)]
    imports += [match.group(1) for match in _R_SOURCE_RE.finditer(text)]

    symbols = [_symbol("function", match.group(1)) for match in _R_FUNC_RE.finditer(text)]
    symbols += [_symbol("class", match.group(1)) for match in _R_SET_RE.finditer(text)]
    return imports, _dedupe_symbols(symbols)


def _extract_sql(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Extrae objetos creados (tablas, vistas, indices...) de un archivo SQL."""
    symbols: list[dict[str, str]] = []
    for match in _SQL_OBJECT_RE.finditer(text):
        kind = re.sub(r"\s+", "_", match.group(1).lower())
        name = match.group(2).strip('"`[]')
        symbols.append(_symbol(kind, name))
    return [], symbols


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


def extract_file(path: Path, lang: str) -> dict[str, Any]:
    """Extrae imports y simbolos de un archivo segun su lenguaje.

    Args:
        path (Path): Ruta absoluta del archivo.
        lang (str): Lenguaje normalizado ("py", "js", "ts", "rs", "R", "sql"...).

    Returns:
        dict[str, Any]: Claves `imports`, `symbols` y `error` solo si hubo fallo.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"imports": [], "symbols": [], "error": "unreadable"}

    extractor = _EXTRACTORS.get(lang.lower())
    if extractor is None:
        return {"imports": [], "symbols": []}

    try:
        imports, symbols = extractor(text)
    except (SyntaxError, ValueError):
        return {"imports": [], "symbols": [], "error": "parse_error"}

    return {"imports": list(dict.fromkeys(imports)), "symbols": symbols}


def build_repo_map(
    root: Path,
    subdir: str | None = None,
    extensions: set[str] | None = None,
    max_files: int = 100,
) -> dict[str, Any]:
    """Construye el mapa estructurado de estructura, imports y simbolos del repositorio.

    Args:
        root (Path): Raiz del repositorio.
        subdir (str | None): Subdirectorio relativo a la raiz.
        extensions (set[str] | None): Sufijos permitidos; None mapea todos los lenguajes.
        max_files (int): Maximo de archivos a procesar.

    Returns:
        dict[str, Any]: Mapa con `root`, `path`, conteos de archivos y entradas por archivo.
    """
    resolved_root = Path(root).resolve()
    exts = extensions or set(LANG_BY_EXT)
    paths = collect_source_files(resolved_root, subdir, exts)
    limit = max(1, max_files)
    shown = paths[:limit]

    files: list[dict[str, Any]] = []
    for path in shown:
        lang = LANG_BY_EXT[path.suffix.lower()]
        entry: dict[str, Any] = {
            "path": path.relative_to(resolved_root).as_posix(),
            "lang": lang,
            **extract_file(path, lang),
        }
        files.append(entry)

    return {
        "root": str(resolved_root),
        "path": subdir or ".",
        "files_total": len(paths),
        "files_shown": len(shown),
        "max_files": limit,
        "truncated": len(paths) > len(shown),
        "files": files,
    }


def _render_symbol(symbol: dict[str, str]) -> str:
    """Compone la linea legible de un simbolo segun su tipo."""
    label = KIND_LABEL.get(symbol["kind"], symbol["kind"])
    return f"{label} {symbol['name']}{symbol.get('signature', '')}"


def render_text(repo_map: dict[str, Any]) -> str:
    """Compone el mapa en texto compacto de bajo consumo de tokens.

    Args:
        repo_map (dict[str, Any]): Mapa producido por `build_repo_map`.

    Returns:
        str: Bloque de texto listo para imprimir.
    """
    header = (
        f"# repo-map {Path(repo_map['root']).name} | path={repo_map['path']} | "
        f"{repo_map['files_shown']}/{repo_map['files_total']} files"
    )
    if repo_map["truncated"]:
        header += f" (truncado a {repo_map['max_files']})"

    lines = [header]
    for file_entry in repo_map["files"]:
        lines.append(f"\n{file_entry['path']} [{file_entry['lang']}]")
        if file_entry.get("error"):
            lines.append(f"  error: {file_entry['error']}")
        if file_entry["imports"]:
            lines.append("  imports: " + ", ".join(file_entry["imports"]))
        for symbol in file_entry["symbols"]:
            indent = "    " if symbol["kind"] == "method" else "  "
            lines.append(f"{indent}{_render_symbol(symbol)}")
    return "\n".join(lines)


def build_argument_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos CLI de repo_map.py."""
    parser = argparse.ArgumentParser(
        prog="repo_map.py",
        description="Genera un mapa compacto de estructura, imports y simbolos del repositorio.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Raiz del repositorio (por defecto: directorio actual).",
    )
    parser.add_argument(
        "--path",
        default=None,
        help="Subdirectorio o archivo relativo a --root.",
    )
    parser.add_argument(
        "--ext",
        default=None,
        help="Extensiones separadas por coma (ej: py,js,ts).",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=100,
        help="Maximo de archivos a mapear (por defecto: 100).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emite el mapa estructurado en JSON compacto.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de repo_map.py."""
    args = build_argument_parser().parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"Error: --root no es un directorio: {root}", file=sys.stderr)
        return 1

    repo_map = build_repo_map(
        root=root,
        subdir=args.path,
        extensions=normalize_extensions(args.ext),
        max_files=args.max_files,
    )
    if args.json:
        print(json.dumps(repo_map, ensure_ascii=False, separators=(",", ":")))
    else:
        print(render_text(repo_map))
    return 0


if __name__ == "__main__":
    sys.exit(main())
