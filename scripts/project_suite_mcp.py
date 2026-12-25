#!/usr/bin/env python3
"""Archivo: project_suite_mcp.py
Autor: project-suite

Descripcion:
    Servidor MCP minimo (JSON-RPC 2.0 sobre stdio, solo biblioteca estandar)
    que expone la memoria contextual y el grafo de codigo de un repositorio
    como 4 tools ultra-compactas de revelacion progresiva: `ctx_search`,
    `ctx_detail`, `ctx_graph` y `ctx_remember`. Soporta framing por
    `Content-Length` (estilo LSP, `\r\n\r\n` o `\n\n`) y por linea JSON
    (NDJSON), respondiendo en el formato que el cliente uso en cada mensaje.

Acciones Principales:
    - Despacha `initialize` / `ping` / `tools/list` / `tools/call`.
    - Delega la memoria en `memory_store.py` y el grafo en `code_graph.py`.
    - Nunca escribe en `stdout` fuera del protocolo (los errores van a `stderr`).

Estructura Interna:
    - `serve`: bucle de lectura/escritura de mensajes con framing dual.
    - `handle_request`: despacha JSON-RPC a los handlers de tools.

Entradas / Dependencias:
    - Flags `--root`, `--memory-scope`, `--graph-scope`, `--memory-db`, `--graph-db`.

Salidas / Efectos:
    - Respuestas JSON-RPC en `stdout`; detalles en las DBs de memoria/grafo.

Ejecucion:
    python scripts/project_suite_mcp.py --root . [--memory-scope both] [--graph-scope local]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))


def _load_module(name: str):  # type: ignore[no-untyped-def]
    """Importa un modulo hermano tolerando su ausencia (devuelve None)."""
    try:
        return __import__(name)
    except Exception:  # pragma: no cover - dependencia ausente
        return None


memory_store = _load_module("memory_store")
code_graph = _load_module("code_graph")

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "project-suite-ctx"


def _load_server_version() -> str:
    """Lee la versión del plugin desde sus manifiestos con fallback estable."""
    for manifest_name in ("plugin.json", "package.json"):
        manifest_path = _SCRIPTS_DIR.parent / manifest_name
        try:
            version = json.loads(manifest_path.read_text(encoding="utf-8")).get("version")
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(version, str) and version:
            return version
    return "1.16.0"


SERVER_VERSION = _load_server_version()

MEMORY_SCOPES = ("local", "global", "both")
GRAPH_SCOPES = ("local", "global")
MEMORY_KINDS = ("incident", "decision", "pattern", "preference")
SCOPE_CLASSES = ("INV", "DOM")
GRAPH_ACTIONS = ("callers", "callees", "impact", "dead_code", "path", "find")


class ToolError(ValueError):
    """Error de validacion de una llamada a tool (se devuelve con `isError`)."""


def _tool_definitions() -> list[dict]:
    """Declara las 4 tools compactas expuestas por el servidor."""
    return [
        {
            "name": "ctx_search",
            "description": (
                "Busca memorias por texto (FTS5) y devuelve un indice compacto "
                "`id | score | kind | hops | repo_id | title`, sin el cuerpo. Úsala ante un error o antes de "
                "decidir algo ya discutido; luego lee con ctx_detail los IDs que sirvan."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Texto a buscar."},
                    "target": {
                        "type": "string",
                        "description": "Simbolo o archivo para el boost de proximidad del grafo.",
                    },
                    "scope": {"type": "string", "enum": list(MEMORY_SCOPES), "default": "both", "description": "Memoria de este repo (`local`), la compartida (`global`) o ambas."},
                    "limit": {"type": "integer", "default": 8, "description": "Máximo de resultados."},
                    "include_stale": {"type": "boolean", "default": False, "description": "Incluye memorias marcadas obsoletas porque su código ya no existe."},
                },
                "required": ["query"],
            },
        },
        {
            "name": "ctx_detail",
            "description": "Recupera el cuerpo completo de memorias por ID. Pide solo los IDs relevantes que dio ctx_search o ctx_graph.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ids": {
                        "type": "array",
                        "items": {"type": ["string", "integer"]},
                        "description": "IDs tal como los dio ctx_search: `L1` (este repo) o `G1` (global).",
                    },
                    "scope": {"type": "string", "enum": list(MEMORY_SCOPES), "default": "both", "description": "Usa el mismo scope con el que ctx_search dio los IDs."},
                },
                "required": ["ids"],
            },
        },
        {
            "name": "ctx_graph",
            "description": (
                "Consulta el grafo de codigo (callers/callees/impact/dead_code/path/find) "
                "y devuelve el subgrafo compacto mas los IDs de memorias activas "
                "ancladas al objetivo. Úsala para ubicar un símbolo o medir el impacto de un cambio antes "
                "de buscar con grep. `find` busca simbolos por texto o nombre; para texto literal, usa grep."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(GRAPH_ACTIONS),
                        "description": "Tipo de consulta de grafo.",
                    },
                    "target": {"type": "string", "description": "Simbolo o archivo objetivo."},
                    "query": {
                        "type": "string",
                        "description": "Texto o nombre de simbolo a buscar cuando action=find.",
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10,
                        "description": "Maximo de resultados cuando action=find.",
                    },
                    "src": {"type": "string", "description": "Origen (solo action=path)."},
                    "dst": {"type": "string", "description": "Destino (solo action=path)."},
                    "depth": {
                        "type": "integer",
                        "description": "default 1 for callers/callees, 2 for impact, 5 for path",
                    },
                    "scope": {"type": "string", "enum": list(GRAPH_SCOPES), "default": "local", "description": "Grafo de este repo (`local`) o el global."},
                    "full": {
                        "type": "boolean",
                        "default": False,
                        "description": "Incluye el cuerpo completo del símbolo en vez de sus primeras 12 líneas.",
                    },
                },
                "required": ["action"],
            },
        },
        {
            "name": "ctx_remember",
            "description": (
                "Guarda una lección para sesiones futuras: un error resuelto, una decisión o un patrón. "
                "No la uses para notas de la tarea en curso. Repetir la misma no la duplica. Devuelve "
                "`{id, deduplicated, scope}`."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(MEMORY_KINDS), "description": "incident = error resuelto; decision = elección con su motivo; pattern = práctica reutilizable; preference = gusto del usuario."},
                    "title": {"type": "string", "description": "Resumen de una línea; es lo que muestra ctx_search."},
                    "body": {"type": "string", "description": "Contenido completo: qué pasó, causa, solución y cómo se verificó. Sin credenciales."},
                    "cue": {"type": "string", "description": "Senal de disparo para recuperar la memoria."},
                    "anchors": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Anclajes `ruta` o `ruta::simbolo`.",
                    },
                    "scope_class": {"type": "string", "enum": list(SCOPE_CLASSES), "default": "INV", "description": "INV = lección técnica reutilizable en otros repos; DOM = propia de este proyecto, no sale de él con scope `both`."},
                    "scope": {"type": "string", "enum": list(MEMORY_SCOPES), "default": "both", "description": "Dónde guardar: `both` = este repo y, si es INV, también la global; `local` o `global` = solo ahí."},
                },
                "required": ["kind", "title", "body"],
            },
        },
    ]


def _require_memory_store():  # type: ignore[no-untyped-def]
    """Devuelve `memory_store` o lanza un error limpio para la tool."""
    if memory_store is None:
        raise ToolError("memory_store no disponible")
    return memory_store


def _require_code_graph():  # type: ignore[no-untyped-def]
    """Devuelve `code_graph` o lanza un error limpio para la tool."""
    if code_graph is None:
        raise ToolError("code_graph no disponible")
    return code_graph


def _validate_scope(value: object, allowed: tuple[str, ...], label: str) -> str:
    """Valida un scope contra los permitidos, en minusculas."""
    if not isinstance(value, str) or value.lower() not in allowed:
        raise ToolError(f"{label} invalido: {value!r} (usa {'|'.join(allowed)})")
    return value.lower()


def _as_int(value: object, label: str) -> int:
    """Convierte un valor a entero o lanza un error limpio de tool."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ToolError(f"{label} debe ser un entero: {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"{label} debe ser un entero: {value!r}") from exc


def _anchored_memory_ids(config: dict, root: Path, target: str | None) -> list[str]:
    """Busca IDs de memorias activas ancladas literalmente a `target`."""
    if not target:
        return []
    store = _require_memory_store()
    rows = store.search_memories(
        root,
        "",
        target=target,
        scope=config["memory_scope"],
        limit=200,
        include_stale=False,
        graph_scope=config["graph_scope"],
        db_path=config["memory_db"],
        graph_db_path=config["graph_db"],
        read_only=True,
    )
    normalized = target.replace("\\", "/")
    tail = normalized.rsplit(".", 1)[-1] if "." in normalized else normalized
    found: list[str] = []
    for row in rows:
        anchors = row.get("anchors") or []
        for anchor in anchors:
            file_path = str(anchor.get("file_path") or "").replace("\\", "/")
            symbol_name = str(anchor.get("symbol_name") or "")
            candidates = {file_path, symbol_name, file_path.rsplit("/", 1)[-1]}
            if symbol_name:
                candidates.add(f"{file_path}::{symbol_name}")
                candidates.add(f"{file_path.rsplit('/', 1)[-1]}::{symbol_name}")
            if normalized in candidates or (tail in candidates and "/" in normalized):
                ref = str(row.get("ref") or row["id"])
                if ref not in found:
                    found.append(ref)
                break
    return found


def _format_graph_with_code(
    root: Path, rows: list[dict], full: bool = False, max_chars: int = 12000
) -> tuple[str, bool]:
    """Añade fragmentos de fuente numerados dentro de un presupuesto común."""
    graph = _require_code_graph()
    sections = [graph.format_compact(rows)] if rows else []
    used_chars = 0
    truncated = False
    for row in rows:
        file_path = row.get("file_path")
        line_start = row.get("line_start")
        line_end = row.get("line_end")
        if row.get("kind") == "file" or not file_path or not line_start:
            continue
        source_path = (root / Path(str(file_path))).resolve()
        try:
            source_path.relative_to(root.resolve())
            lines = source_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        start = max(1, int(line_start))
        stop = min(len(lines), int(line_end or start))
        if not full:
            stop = min(stop, start + 11)
        snippet = "\n".join(
            f"{number}: {lines[number - 1]}"
            for number in range(start, stop + 1)
        )
        remaining = max_chars - used_chars
        if remaining <= 0:
            truncated = True
            break
        symbol = row.get("qualname") or row.get("name")

        def encode_section(code: str) -> str:
            """Codifica el fragmento como un campo de código visible en MCP."""
            return "code: " + json.dumps(
                {"symbol": symbol, "code": code}, ensure_ascii=False
            )

        section = encode_section(snippet)
        if len(section) > remaining:
            low, high = 0, len(snippet)
            while low < high:
                middle = (low + high + 1) // 2
                if len(encode_section(snippet[:middle])) <= remaining:
                    low = middle
                else:
                    high = middle - 1
            if low == 0:
                truncated = True
                break
            section = encode_section(snippet[:low])
            truncated = True
        sections.append(section)
        used_chars += len(section)
        if truncated:
            break
    if truncated:
        sections.append("truncated: true")
        sections.append(
            "truncation_note: los fragmentos de código superaron el presupuesto "
            f"de {max_chars} caracteres; los fragmentos restantes se omitieron."
        )
    return "\n".join(section for section in sections if section), truncated


def _sync_graph_if_head_changed(config: dict) -> None:
    """Compara HEAD antes de consultar; evita instalar hooks post-merge por harness."""
    graph = _require_code_graph()
    graph.sync_if_head_changed(
        config["root"],
        db_path=config["graph_db"],
        scope=config["graph_scope"],
    )


def call_tool(name: str, arguments: dict, config: dict) -> dict:
    """Ejecuta una tool y devuelve su resultado MCP (`content`/`isError`)."""
    root: Path = config["root"]
    try:
        if not isinstance(arguments, dict):
            raise ToolError("arguments debe ser un objeto")
        if name == "ctx_search":
            query = arguments.get("query")
            if not isinstance(query, str):
                raise ToolError("ctx_search requiere query (string)")
            scope = _validate_scope(arguments.get("scope", config["memory_scope"]), MEMORY_SCOPES, "scope")
            limit = _as_int(arguments.get("limit", 8), "limit")
            store = _require_memory_store()
            rows = store.search_memories(
                root,
                query,
                target=arguments.get("target") or None,
                scope=scope,
                limit=max(0, limit),
                include_stale=bool(arguments.get("include_stale", False)),
                graph_scope=config["graph_scope"],
                db_path=config["memory_db"],
                graph_db_path=config["graph_db"],
            )
            formatter = getattr(store, "format_search_compact", None)
            text = formatter(rows) if callable(formatter) else "\n".join(
                f"{row.get('ref') or row.get('id')} | {row.get('score', 0)} | {row.get('kind', '')} | "
                f"{row.get('hops') if row.get('hops') is not None else '-'} | {row.get('repo_id', '')} | {row.get('title', '')}"
                for row in rows
            )
            return {"content": [{"type": "text", "text": text}]}

        if name == "ctx_detail":
            ids = arguments.get("ids")
            if not isinstance(ids, list) or not ids:
                raise ToolError("ctx_detail requiere ids (array no vacio)")
            if not all(re.fullmatch(r"[LlGg]?\d+", str(item).strip()) for item in ids):
                raise ToolError("ids invalidos: usa los de ctx_search, como L1 o G1")
            scope = _validate_scope(arguments.get("scope", config["memory_scope"]), MEMORY_SCOPES, "scope")
            store = _require_memory_store()
            rows = store.get_memory_details(
                ids, root=root, scope=scope, db_path=config["memory_db"]
            )
            text = json.dumps(rows, ensure_ascii=False, default=str)
            return {"content": [{"type": "text", "text": text}]}

        if name == "ctx_graph":
            graph = _require_code_graph()
            _sync_graph_if_head_changed(config)
            action = arguments.get("action")
            if not isinstance(action, str):
                raise ToolError("ctx_graph requiere action")
            action = action.replace("-", "_")
            if action not in GRAPH_ACTIONS:
                raise ToolError(
                    f"accion desconocida: {action!r} (usa {'|'.join(GRAPH_ACTIONS)})"
                )
            scope = _validate_scope(arguments.get("scope", config["graph_scope"]), GRAPH_SCOPES, "scope")
            depth_given = "depth" in arguments and arguments["depth"] is not None
            default_depth = 1 if action in ("callers", "callees") else 2
            depth = _as_int(arguments["depth"], "depth") if depth_given else default_depth
            db_path = config["graph_db"]
            target = arguments.get("target") or None
            if action == "path":
                src, dst = arguments.get("src"), arguments.get("dst")
                if not src or not dst:
                    raise ToolError("ctx_graph path requiere src y dst")
                max_depth = depth if depth_given else 5
                rows = graph.query_path(root, src, dst, max_depth=max_depth, scope=scope, db_path=db_path)
                anchor_target = target or src
            elif action == "dead_code":
                rows = graph.query_dead_code(root, scope=scope, db_path=db_path)
                anchor_target = target
            elif action == "find":
                find_query = arguments.get("query") or target
                if not isinstance(find_query, str) or not find_query:
                    raise ToolError("ctx_graph find requiere query")
                limit = _as_int(arguments.get("limit", 10), "limit")
                rows = graph.query_find(
                    root,
                    find_query,
                    limit=max(0, limit),
                    full=bool(arguments.get("full", False)),
                    scope=scope,
                    db_path=db_path,
                )
                # query_find devuelve {'results': [...]} (dict), no una lista.
                if isinstance(rows, dict):
                    rows = rows.get("results") or rows.get("symbols") or rows.get("rows") or []
                # Normaliza alias (symbol/type/file/line) a las claves de format_compact/_format_graph_with_code.
                rows = [
                    {
                        **row,
                        "name": row.get("name") or row.get("symbol") or "",
                        "kind": row.get("kind") or row.get("type") or "",
                        "file_path": row.get("file_path") or row.get("file") or row.get("path") or "",
                        "line_start": row.get("line_start") or row.get("line"),
                        "line_end": row.get("line_end") or row.get("line_start") or row.get("line"),
                    }
                    for row in rows
                ]
                anchor_target = find_query
            else:
                if not target:
                    raise ToolError(f"ctx_graph {action} requiere target")
                query_fn = {
                    "callers": graph.query_callers,
                    "callees": graph.query_callees,
                    "impact": graph.query_impact,
                }[action]
                rows = query_fn(root, target, depth=depth, scope=scope, db_path=db_path)
                anchor_target = target
            text, _ = _format_graph_with_code(
                root, rows, full=bool(arguments.get("full", False))
            )
            if action == "find" and "callers_count" not in text:
                counts = [
                    f"{row.get('name') or row.get('qualname') or ''} callers_count={row['callers_count']}"
                    for row in rows
                    if row.get("callers_count") is not None
                ]
                if counts:
                    text = f"{text}\n" + "\n".join(counts) if text else "\n".join(counts)
            if action in ("callers", "impact"):
                pending = graph.count_unconfirmed(root, target, scope=scope, db_path=db_path)
                if pending:
                    note = graph.UNCONFIRMED_NOTE.format(count=pending, name=target)
                    text = f"{text}\n{note}" if text else note
            memory_ids = _anchored_memory_ids(config, root, anchor_target)
            memories_line = "memories: " + ",".join(str(mid) for mid in memory_ids)
            text = f"{text}\n{memories_line}" if text else memories_line
            return {"content": [{"type": "text", "text": text}]}

        if name == "ctx_remember":
            kind = arguments.get("kind")
            if kind not in MEMORY_KINDS:
                raise ToolError(
                    f"kind invalido: {kind!r} (usa {'|'.join(MEMORY_KINDS)})"
                )
            title, body = arguments.get("title"), arguments.get("body")
            if not isinstance(title, str) or not title:
                raise ToolError("ctx_remember requiere title (string no vacio)")
            if not isinstance(body, str) or not body:
                raise ToolError("ctx_remember requiere body (string no vacio)")
            scope = _validate_scope(arguments.get("scope", config["memory_scope"]), MEMORY_SCOPES, "scope")
            scope_class = arguments.get("scope_class", "INV")
            if not isinstance(scope_class, str) or scope_class.upper() not in SCOPE_CLASSES:
                raise ToolError(f"scope_class invalido: {scope_class!r} (usa INV|DOM)")
            anchors = arguments.get("anchors") or None
            if anchors is not None and not (
                isinstance(anchors, list) and all(isinstance(item, str) for item in anchors)
            ):
                raise ToolError("anchors debe ser un array de strings")
            store = _require_memory_store()
            memory_db = config["memory_db"]
            result = store.save_memory(
                root,
                kind=kind,
                title=title,
                body=body,
                cue=str(arguments.get("cue") or ""),
                scope=scope,
                scope_class=scope_class.upper(),
                anchors=anchors,
                # Con DB explicita se evita tocar el HOME real en cualquier scope.
                db_path=memory_db,
                local_db_path=memory_db,
                global_db_path=memory_db,
            )
            payload = {
                "id": result.get("id"),
                "deduplicated": bool(result.get("deduplicated")),
                "scope": result.get("scope", scope),
            }
            return {
                "content": [
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                ]
            }

        raise ToolError(f"tool desconocida: {name!r}")
    except ToolError as exc:
        return {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}
    except Exception as exc:  # Nunca tirar abajo el proceso por una tool.
        print(f"project_suite_mcp: error en tool {name}: {exc}", file=sys.stderr)
        return {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}


def handle_request(request: object, config: dict) -> dict | None:
    """Despacha un mensaje JSON-RPC; devuelve None para notificaciones."""
    if not isinstance(request, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "request invalido"},
        }
    method = request.get("method")
    is_notification = "id" not in request or (
        isinstance(method, str) and method.startswith("notifications/")
    )
    if not isinstance(method, str):
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "error": {"code": -32600, "message": "method requerido"},
        }
    if method.startswith("notifications/") or is_notification:
        return None

    request_id = request.get("id")
    params = request.get("params") if isinstance(request.get("params"), dict) else {}

    if method == "initialize":
        result: dict = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": _tool_definitions()}
    elif method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(tool_name, str):
            result = {
                "content": [{"type": "text", "text": "error: tools/call requiere name"}],
                "isError": True,
            }
        else:
            result = call_tool(tool_name, arguments, config)
    else:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"metodo desconocido: {method}"},
        }
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _read_messages(stream):  # type: ignore[no-untyped-def]
    """Genera `(body_bytes, framing)` soportando Content-Length y NDJSON."""
    while True:
        first_line = stream.readline()
        if not first_line:
            return
        if first_line.startswith(b"\xef\xbb\xbf"):
            first_line = first_line[3:]
        if first_line.strip() == b"":
            continue
        stripped = first_line.lstrip()
        if stripped.startswith(b"{"):
            yield first_line, "ndjson"
            continue

        # Bloque de cabeceras hasta la linea en blanco (Content-Length puede
        # no ser la primera linea ni la unica cabecera presente).
        def _length_of(line: bytes) -> int | None:
            """Extrae el valor de Content-Length de una linea de cabecera."""
            if line.lower().startswith(b"content-length:"):
                try:
                    return int(line.split(b":", 1)[1].strip())
                except ValueError:
                    return None
            return None

        content_length = _length_of(first_line)
        while True:
            line = stream.readline()
            if not line or line in (b"\r\n", b"\n"):
                break
            if line.startswith(b"\xef\xbb\xbf"):
                line = line[3:]
            found = _length_of(line)
            if found is not None:
                content_length = found
        if content_length is None:
            # Linea desconocida: se ignora y se continua con el siguiente mensaje.
            print(f"project_suite_mcp: cabecera ignorada: {first_line[:80]!r}", file=sys.stderr)
            continue
        body = b""
        remaining = content_length
        while remaining > 0:
            chunk = stream.read(remaining)
            if not chunk:
                return
            body += chunk
            remaining -= len(chunk)
        yield body, "cl"


def _write_message(stream, payload: dict, framing: str) -> None:
    """Escribe una respuesta JSON-RPC en el framing usado por el cliente."""
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "cl":
        stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
    else:
        stream.write(data + b"\n")
    stream.flush()


def serve(config: dict, stdin_buffer=None, stdout_buffer=None) -> int:
    """Sirve mensajes hasta EOF; nunca escribe logs en `stdout`."""
    stdin_buffer = stdin_buffer if stdin_buffer is not None else sys.stdin.buffer
    stdout_buffer = stdout_buffer if stdout_buffer is not None else sys.stdout.buffer
    for body, framing in _read_messages(stdin_buffer):
        try:
            request = json.loads(body.decode("utf-8"))
        except Exception as exc:
            print(f"project_suite_mcp: JSON invalido: {exc}", file=sys.stderr)
            _write_message(
                stdout_buffer,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "parse error"},
                },
                framing,
            )
            continue
        try:
            response = handle_request(request, config)
        except Exception as exc:  # pragma: no cover - red de seguridad
            print(f"project_suite_mcp: error interno: {exc}", file=sys.stderr)
            response = {
                "jsonrpc": "2.0",
                "id": request.get("id") if isinstance(request, dict) else None,
                "error": {"code": -32603, "message": "internal error"},
            }
        if response is not None:
            _write_message(stdout_buffer, response, framing)
    return 0


def build_argument_parser() -> argparse.ArgumentParser:
    """Construye el parser de flags del servidor MCP."""
    parser = argparse.ArgumentParser(
        prog="project_suite_mcp.py",
        description="Servidor MCP stdio de memoria contextual y grafo (project-suite).",
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="Raiz del repositorio.")
    parser.add_argument(
        "--memory-scope", default="both", choices=list(MEMORY_SCOPES),
        help="Scope de memoria por defecto (por defecto: both).",
    )
    parser.add_argument(
        "--graph-scope", default="local", choices=list(GRAPH_SCOPES),
        help="Scope de grafo por defecto (por defecto: local).",
    )
    parser.add_argument("--memory-db", type=Path, default=None, help="Ruta explicita de la DB de memoria.")
    parser.add_argument("--graph-db", type=Path, default=None, help="Ruta explicita de la DB del grafo.")
    return parser


def _resolve_root(root: Path) -> Path:
    """Resuelve un root relativo al cwd real de la worktree del proceso."""
    if root == Path("."):
        return Path.cwd().resolve()
    return root.resolve()


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del servidor MCP stdio."""
    args = build_argument_parser().parse_args(argv)
    config = {
        "root": _resolve_root(args.root),
        "memory_scope": args.memory_scope,
        "graph_scope": args.graph_scope,
        "memory_db": Path(args.memory_db) if args.memory_db else None,
        "graph_db": Path(args.graph_db) if args.graph_db else None,
    }
    return serve(config)


if __name__ == "__main__":
    sys.exit(main())
