#!/usr/bin/env python3
"""Almacén de memoria episódica en SQLite + FTS5 con poda guiada por grafo.

Guarda lecciones (memories) en bases locales/globales, las busca con FTS5
`bm25`, multiplica el puntaje por proximidad en el grafo de código y poda
las que quedan colgadas de archivos/símbolos inexistentes. Migra el
histórico de `docs/logs/log.md` de forma idempotente.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:  # Importación segura: code_graph puede no existir aún (paralelo).
    import code_graph as _code_graph_module
except Exception:  # pragma: no cover - dependencia aún no creada
    _code_graph_module = None  # type: ignore[assignment]


def _local_resolve_repo_id(root: Path) -> str:
    """Calcula el id de repo local cuando `code_graph` no está disponible."""
    resolved = root.resolve()
    digest = hashlib.sha1(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"{resolved.name}-{digest}"


def resolve_repo_id(root: Path) -> str:
    """Resuelve el id del repo, delegando en `code_graph` si está presente."""
    module = _code_graph_module
    if module is not None and hasattr(module, "resolve_repo_id"):
        return module.resolve_repo_id(root)
    try:  # Reintenta por si el módulo aparece tras la importación (tests/mocks).
        import code_graph as fresh  # noqa: PLC0415

        if hasattr(fresh, "resolve_repo_id"):
            return fresh.resolve_repo_id(root)
    except Exception:
        pass
    return _local_resolve_repo_id(root)


def _code_graph_call(name: str, *args, **kwargs):
    """Invoca una función de `code_graph` o su equivalente local de respaldo."""
    fn = globals().get(name)
    # Un mock/monkeypatch sobre el nombre global manda sobre el módulo real.
    if fn is not None and not getattr(fn, "_is_memory_store_fallback", False):
        return fn(*args, **kwargs)
    module = _code_graph_module
    if module is not None and hasattr(module, name):
        return getattr(module, name)(*args, **kwargs)
    try:
        import code_graph as fresh  # noqa: PLC0415

        if hasattr(fresh, name):
            return getattr(fresh, name)(*args, **kwargs)
    except Exception:
        pass
    if name == "get_neighborhood":
        return _fallback_neighborhood(args[0], args[1], depth=2)
    if name == "get_existing_anchors":
        return _fallback_existing_anchors(args[0])
    raise RuntimeError(f"code_graph.{name} no disponible")


def _norm_rel(path_text: str) -> str:
    """Normaliza una ruta a forma relativa POSIX sin `./` inicial."""
    value = path_text.strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def _fallback_existing_anchors(root: Path) -> tuple[set[str], set[str]]:
    """Reconstruye anclajes desde el filesystem cuando no hay grafo."""
    files: set[str] = set()
    root_resolved = root.resolve()
    try:
        proc = subprocess.run(
            ["git", "-C", str(root_resolved), "ls-files", "-z", "-co", "--exclude-standard"],
            capture_output=True, check=False, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is not None and proc.returncode == 0:
        candidates = (root_resolved / Path(raw.decode("utf-8", errors="replace")) for raw in proc.stdout.split(b"\0") if raw)
    else:
        candidates = root_resolved.rglob("*")
    for path in candidates:
        if path.is_file():
            rel = _norm_rel(str(path.relative_to(root_resolved)))
            parts = rel.split("/")
            if set(parts[:-1]) & {".git", "__pycache__", ".project-suite", "node_modules", ".venv", "venv", ".worktrees"}:
                continue
            if any(tuple(parts[index:index + 2]) in ((".claude", "worktrees"), (".codex", "worktrees")) for index in range(len(parts) - 1)):
                continue
            files.add(rel)
    return files, set()


def _fallback_neighborhood(root: Path, target: str, depth: int = 2) -> dict[str, int]:
    """Vecindad trivial sin grafo: el target en hop 0 si existe en disco."""
    normalized = _norm_rel(target)
    if (root.resolve() / normalized).exists() or normalized in _fallback_existing_anchors(root)[0]:
        return {normalized: 0}
    return {normalized: 0} if normalized else {}


def _fallback_get_neighborhood(root, target, depth=2, scope="local", db_path=None):
    return _fallback_neighborhood(root, target, depth=depth)


def _fallback_get_existing_anchors(root, scope="local", db_path=None, sync=True):
    return _fallback_existing_anchors(root)


_fallback_get_neighborhood._is_memory_store_fallback = True  # type: ignore[attr-defined]
_fallback_get_existing_anchors._is_memory_store_fallback = True  # type: ignore[attr-defined]

# Nombres públicos enlazables/mocks por los tests; si code_graph existe se usan vía _code_graph_call.
get_neighborhood = _fallback_get_neighborhood
get_existing_anchors = _fallback_get_existing_anchors


def _now_iso() -> str:
    """Devuelve la marca temporal actual en ISO-8601 UTC."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(value: str) -> datetime | None:
    """Interpreta una marca ISO-8601; devuelve None si no es válida."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def resolve_memory_db_path(root: Path, scope: str = "global") -> Path:
    """Resuelve la ruta de la DB de memoria según el scope."""
    if scope == "local":
        return root.resolve() / ".project-suite" / "memory.db"
    return Path.home() / ".project-suite" / "memory.db"


def _connect(db_path: Path) -> sqlite3.Connection:
    """Abre la DB con pragmas de concurrencia en Windows y crea el esquema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS memories(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            cue TEXT DEFAULT '',
            scope_class TEXT NOT NULL DEFAULT 'INV',
            status TEXT NOT NULL DEFAULT 'active',
            content_hash TEXT NOT NULL,
            source_key TEXT DEFAULT '',
            use_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(repo_id, content_hash)
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
            USING fts5(title, body, cue, content='memories', content_rowid='id');
        CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
            INSERT INTO memories_fts(rowid, title, body, cue)
            VALUES (new.id, new.title, new.body, new.cue);
        END;
        CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, title, body, cue)
            VALUES ('delete', old.id, old.title, old.body, old.cue);
        END;
        CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, title, body, cue)
            VALUES ('delete', old.id, old.title, old.body, old.cue);
            INSERT INTO memories_fts(rowid, title, body, cue)
            VALUES (new.id, new.title, new.body, new.cue);
        END;
        CREATE TABLE IF NOT EXISTS memory_anchors(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
            file_path TEXT DEFAULT '',
            symbol_name TEXT DEFAULT ''
        );
        """
    )
    return conn


def _content_hash(repo_id: str, kind: str, title: str, body: str, cue: str) -> str:
    """Calcula el hash de contenido usado para el dedup idempotente."""
    payload = "\x00".join([repo_id, kind, title, body, cue])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_anchors(anchors=None, file_path: str = "", symbol_name: str = "") -> list[dict[str, str]]:
    """Normaliza anclajes dados como dicts, tuplas o cadenas `ruta::símbolo`."""
    result: list[dict[str, str]] = []
    if file_path or symbol_name:
        result.append({"file_path": _norm_rel(file_path) if file_path else "", "symbol_name": symbol_name})
    if anchors:
        for item in anchors:
            if isinstance(item, dict):
                fp = str(item.get("file_path") or item.get("path") or item.get("file") or "")
                sym = str(item.get("symbol_name") or item.get("symbol") or item.get("name") or "")
            elif isinstance(item, (tuple, list)):
                fp = str(item[0]) if len(item) > 0 else ""
                sym = str(item[1]) if len(item) > 1 else ""
            else:
                text = str(item)
                if "::" in text:
                    fp, sym = text.split("::", 1)
                else:
                    fp, sym = text, ""
            result.append({"file_path": _norm_rel(fp) if fp else "", "symbol_name": sym.strip()})
    # Deduplica preservando orden.
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, str]] = []
    for anchor in result:
        key = (anchor["file_path"], anchor["symbol_name"])
        if key not in seen and (key[0] or key[1]):
            seen.add(key)
            unique.append(anchor)
    return unique


def _target_paths(root: Path, scope: str, scope_class: str, db_path: Path | None,
                  local_db_path: Path | None, global_db_path: Path | None) -> list[tuple[str, Path]]:
    """Lista los (scope, ruta) destino respetando la privacidad INV/DOM."""
    scope = (scope or "global").lower()
    scope_class = (scope_class or "INV").upper()
    local_path = local_db_path or (db_path if scope in {"local", "both"} else None) or resolve_memory_db_path(root, "local")
    global_path = global_db_path or resolve_memory_db_path(root, "global")
    if scope == "local":
        return [("local", db_path or local_path)]
    if scope == "global":
        return [("global", db_path or global_path)]
    if scope == "both":
        if scope_class == "DOM":
            return [("local", local_path)]
        return [("local", local_path), ("global", global_path)]
    raise ValueError(f"scope inválido: {scope!r} (usa local|global|both)")


def _insert_one(conn: sqlite3.Connection, repo_id: str, kind: str, title: str, body: str,
                cue: str, scope_class: str, content_hash: str, source_key: str,
                anchors: list[dict[str, str]]) -> tuple[int, bool]:
    """Inserta una memoria (o detecta dedup) y sus anclajes en la conexión dada."""
    existing = conn.execute(
        "SELECT id FROM memories WHERE repo_id=? AND content_hash=?", (repo_id, content_hash)
    ).fetchone()
    now = _now_iso()

    def reemplazar_anclajes(memory_id: int) -> None:
        conn.execute("DELETE FROM memory_anchors WHERE memory_id=?", (memory_id,))
        for anchor in anchors:
            conn.execute(
                "INSERT INTO memory_anchors(memory_id,file_path,symbol_name) VALUES (?,?,?)",
                (memory_id, anchor["file_path"], anchor["symbol_name"]),
            )

    if existing:
        # Volver a guardar una memoria obsoleta la reactiva; si no, `save` diria que si y `search` no la mostraria.
        reactivada = conn.execute(
            "UPDATE memories SET status='active', updated_at=? WHERE id=? AND status='stale'",
            (now, int(existing["id"])),
        ).rowcount
        if reactivada and anchors:
            reemplazar_anclajes(int(existing["id"]))
        return int(existing["id"]), True
    if source_key:
        edited = conn.execute(
            "SELECT id, content_hash FROM memories WHERE repo_id=? AND source_key=?",
            (repo_id, source_key),
        ).fetchone()
        if edited:
            edited_id = int(edited["id"])
            if edited["content_hash"] == content_hash:
                return edited_id, True
            try:
                conn.execute(
                    "UPDATE memories SET title=?, body=?, cue=?, scope_class=?, content_hash=?, "
                    "status='active', updated_at=? WHERE id=?",
                    (title, body, cue or "", scope_class, content_hash, now, edited_id),
                )
            except sqlite3.IntegrityError:
                clash = conn.execute(
                    "SELECT id FROM memories WHERE repo_id=? AND content_hash=?",
                    (repo_id, content_hash),
                ).fetchone()
                return int(clash["id"]), True
            reemplazar_anclajes(edited_id)
            return edited_id, True
    cursor = conn.execute(
        "INSERT INTO memories(repo_id,kind,title,body,cue,scope_class,status,content_hash,"
        "source_key,use_count,created_at,updated_at) VALUES (?,?,?,?,?,?, 'active',?,?,0,?,?)",
        (repo_id, kind, title, body, cue or "", scope_class, content_hash, source_key or "", now, now),
    )
    memory_id = int(cursor.lastrowid)
    for anchor in anchors:
        conn.execute(
            "INSERT INTO memory_anchors(memory_id,file_path,symbol_name) VALUES (?,?,?)",
            (memory_id, anchor["file_path"], anchor["symbol_name"]),
        )
    return memory_id, False


def save_memory(root: Path, *, kind: str = "lesson", title: str = "", body: str = "", cue: str = "",
                scope: str = "global", scope_class: str = "INV", anchors=None, file_path: str = "",
                symbol_name: str = "", source_key: str = "", db_path: Path | None = None,
                local_db_path: Path | None = None, global_db_path: Path | None = None,
                repo_id: str | None = None, **kwargs) -> dict:
    """Guarda una memoria con dedup idempotente y promoción INV a global."""
    # Alias tolerados para llamadores flexibles.
    kind = kwargs.get("type", kind) or kind
    body = kwargs.get("text", body) or body
    title = kwargs.get("name", title) or title
    if "content" in kwargs and not body:
        body = kwargs["content"]
    scope_class = str(kwargs.get("scope_class", kwargs.get("classification", scope_class))).upper()
    scope = str(kwargs.get("scope", scope)).lower()
    if anchors is None:
        anchors = kwargs.get("anchor")
    repo_id_value = repo_id or kwargs.get("repo_id") or resolve_repo_id(root)
    content_hash = _content_hash(repo_id_value, kind, title, body, cue)
    normalized_anchors = _normalize_anchors(anchors, file_path, symbol_name)
    targets = _target_paths(root, scope, scope_class, db_path, local_db_path, global_db_path)

    primary_id = 0
    deduplicated = False
    written: list[str] = []
    for label, path in targets:
        conn = _connect(path)
        try:
            with conn:
                memory_id, dedup = _insert_one(conn, repo_id_value, kind, title, body, cue,
                                               scope_class, content_hash, source_key, normalized_anchors)
        finally:
            conn.close()
        if not primary_id:
            primary_id = memory_id
            deduplicated = dedup
        written.append(label)
    return {
        "id": primary_id,
        "deduplicated": deduplicated,
        "repo_id": repo_id_value,
        "content_hash": content_hash,
        "kind": kind,
        "title": title,
        "scope": scope,
        "scope_class": scope_class,
        "saved_to": written,
        "anchors": normalized_anchors,
    }


def _ref(label: str, memory_id: int) -> str:
    """ID sin ambiguedad: L1 es la memoria 1 de este repo y G1 la 1 de la base global."""
    return {"local": "L", "global": "G"}.get(label, "") + str(memory_id)


def _db_paths_for_read(root: Path, scope: str, db_path: Path | None,
                       local_db_path: Path | None, global_db_path: Path | None) -> list[tuple[str, Path]]:
    """Resuelve las DBs a consultar para un scope de lectura/búsqueda."""
    scope = (scope or "global").lower()
    if db_path is not None:
        return [("explicit", db_path)]
    if scope == "local":
        return [("local", local_db_path or resolve_memory_db_path(root, "local"))]
    if scope == "global":
        return [("global", global_db_path or resolve_memory_db_path(root, "global"))]
    if scope == "both":
        return [
            ("local", local_db_path or resolve_memory_db_path(root, "local")),
            ("global", global_db_path or resolve_memory_db_path(root, "global")),
        ]
    raise ValueError(f"scope inválido: {scope!r} (usa local|global|both)")


def _read_rows(db_path: Path) -> list[dict]:
    """Lee todas las memorias con sus anclajes desde una DB existente."""
    if not db_path.exists():
        return []
    conn = _connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute("SELECT * FROM memories")]
        anchors_by_id: dict[int, list[dict]] = {}
        for anchor in conn.execute("SELECT memory_id,file_path,symbol_name FROM memory_anchors ORDER BY id"):
            anchors_by_id.setdefault(int(anchor["memory_id"]), []).append(
                {"file_path": anchor["file_path"] or "", "symbol_name": anchor["symbol_name"] or ""}
            )
        for row in rows:
            row["anchors"] = anchors_by_id.get(int(row["id"]), [])
            row["_db_path"] = str(db_path)
        return rows
    finally:
        conn.close()


def _increment_use_count(db_path: Path, memory_id: int) -> None:
    """Incrementa el contador de uso de una memoria en su DB."""
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE memories SET use_count=use_count+1 WHERE id=?", (memory_id,))
    finally:
        conn.close()


def _sanitize_fts_query(query: str) -> str:
    """Neutraliza sintaxis FTS5 (`:`, `-`, `/`, `.`…) entrecomillando cada token."""
    tokens = re.findall(r"[^\W_]+(?:_[^\W_]+)*", query, flags=re.UNICODE)
    tokens = [t for t in tokens if t]
    return " ".join(f'"{t.replace(chr(34), "")}"' for t in tokens)


#: Palabras que no distinguen una memoria de otra al relajar la busqueda.
_VACIAS = frozenset(
    "como cual cuando donde para pero porque que con sin por los las del una uno unos unas este esta estos "
    "estas eso ese esa desde hasta sobre entre hay the and for with from this that what when where how".split()
)


def _relaxed_fts_query(query: str) -> str:
    """Version OR de la consulta, sin palabras vacias ni de menos de 3 letras."""
    tokens = [t for t in _sanitize_fts_query(query).split() if len(t) > 4 and t.strip('"').lower() not in _VACIAS]
    return " OR ".join(tokens)


def _fts_has_match(path: Path, fts_query: str, include_stale: bool) -> bool:
    """True si alguna memoria visible cumple la consulta exacta."""
    if not path.exists():
        return False
    conn = _connect(path)
    try:
        return conn.execute(
            "SELECT 1 FROM memories_fts JOIN memories m ON m.id=memories_fts.rowid "
            "WHERE memories_fts MATCH ? AND (? OR m.status <> 'stale') LIMIT 1",
            (fts_query, include_stale),
        ).fetchone() is not None
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()


def search_memories(root: Path, query: str, *, target: str | None = None, scope: str = "both",
                    limit: int = 8, include_stale: bool = False, graph_scope: str = "local",
                    db_path: Path | None = None, graph_db_path: Path | None = None,
                    local_db_path: Path | None = None, global_db_path: Path | None = None,
                    read_only: bool = False, update_use_count: bool = True, **kwargs) -> list[dict]:
    """Busca memorias con FTS5 `bm25`, boosts de grafo, recencia y uso."""
    if "update_use_counts" in kwargs:
        update_use_count = bool(kwargs["update_use_count"]) if "update_use_count" in kwargs else update_use_count
    scope = str(kwargs.get("scope", scope)).lower()
    do_increment = update_use_count and not read_only and not kwargs.get("read_only", False)

    neighborhood: dict[str, int] = {}
    if target:
        try:
            raw = _code_graph_call("get_neighborhood", root, target, depth=2, scope=graph_scope, db_path=graph_db_path)
            if isinstance(raw, dict):
                neighborhood = {_norm_rel(str(k)): int(v) for k, v in raw.items()}
        except TypeError:
            try:
                neighborhood = {str(k): int(v) for k, v in _code_graph_call("get_neighborhood", root, target, 2).items()}
            except Exception:
                neighborhood = {}
        except Exception:
            neighborhood = {}

    fts_query = _sanitize_fts_query(query or "")
    partial = False
    if fts_query:
        paths = [p for _label, p in _db_paths_for_read(root, scope, db_path, local_db_path, global_db_path)]
        relaxed = _relaxed_fts_query(query)
        if relaxed and not any(_fts_has_match(p, fts_query, include_stale) for p in paths):
            fts_query, partial = relaxed, True
    results: list[dict] = []
    now = datetime.now(timezone.utc)

    for label, path in _db_paths_for_read(root, scope, db_path, local_db_path, global_db_path):
        if not path.exists():
            continue
        rows_by_id: dict[int, dict] = {}
        bm25_by_id: dict[int, float] = {}
        if fts_query:
            conn = _connect(path)
            try:
                try:
                    scored = conn.execute(
                        "SELECT m.id AS mid, bm25(memories_fts) AS score FROM memories_fts "
                        "JOIN memories m ON m.id=memories_fts.rowid WHERE memories_fts MATCH ?",
                        (fts_query,),
                    ).fetchall()
                except sqlite3.OperationalError:
                    scored = []
                for row in scored:
                    bm25_by_id[int(row["mid"])] = float(row["score"])
            finally:
                conn.close()
            all_rows = _read_rows(path)
            rows_by_id = {int(r["id"]): r for r in all_rows}
            candidate_rows = [rows_by_id[mid] for mid in bm25_by_id if mid in rows_by_id]
        else:
            candidate_rows = _read_rows(path)
            for row in candidate_rows:
                bm25_by_id[int(row["id"])] = -1.0

        for row in candidate_rows:
            if not include_stale and row.get("status") == "stale":
                continue
            raw_score = bm25_by_id.get(int(row["id"]), 0.0)
            # bm25 de FTS5: menor (más negativo) es mejor; se invierte a relevancia >= 0.
            base = max(0.25, -raw_score) if raw_score < 0 else 0.25 / (1.0 + raw_score)

            hops: int | None = None
            graph_factor = 1.0
            if target and neighborhood:
                found: list[int] = []
                for anchor in row.get("anchors") or []:
                    for key in (anchor.get("file_path", ""), anchor.get("symbol_name", "")):
                        normalized_key = _norm_rel(key)
                        if normalized_key in neighborhood:
                            found.append(neighborhood[normalized_key])
                        elif "/" not in normalized_key and normalized_key:
                            for node, hop in neighborhood.items():
                                if node.rsplit("/", 1)[-1] == normalized_key or node.split("::")[-1] == normalized_key:
                                    found.append(hop)
                if found:
                    hops = min(found)
                    graph_factor = {0: 2.5, 1: 1.6, 2: 1.2}.get(hops, 1.2)
                elif row.get("anchors"):
                    graph_factor = 0.35  # Anclada fuera del subgrafo: contamina, se penaliza.

            updated = _parse_iso(str(row.get("updated_at") or ""))
            days = max(0.0, (now - updated).total_seconds() / 86400.0) if updated else 0.0
            recency_factor = math.exp(-days / 365.0)
            use_factor = 1.0 + math.log1p(max(0, int(row.get("use_count") or 0)))
            score = base * graph_factor * recency_factor * use_factor

            result = dict(row)
            result["ref"] = _ref(label, int(row["id"]))
            result["score"] = score
            result["bm25"] = raw_score
            result["hops"] = hops
            result["partial"] = partial
            results.append(result)

    # Dedup entre DBs por (repo_id, content_hash), conservando el mayor puntaje.
    deduped: dict[tuple[str, str], dict] = {}
    for row in results:
        key = (str(row.get("repo_id") or ""), str(row.get("content_hash") or row.get("id")))
        if key not in deduped or row["score"] > deduped[key]["score"]:
            deduped[key] = row
    ranked = sorted(deduped.values(), key=lambda r: r["score"], reverse=True)[:limit]

    if do_increment:
        for row in ranked:
            db_file = Path(str(row["_db_path"]))
            _increment_use_count(db_file, int(row["id"]))
            row["use_count"] = int(row.get("use_count") or 0) + 1
    for row in ranked:
        row.pop("_db_path", None)
    return ranked


def _anchor_alive(anchor: dict, existing_files: set[str], existing_symbols: set[str], root: Path) -> bool:
    """Indica si un anclaje sigue presente. Lo que el grafo no indexa (.md, .yml...) se mira en disco."""
    file_path = _norm_rel(anchor.get("file_path") or "")
    symbol_name = (anchor.get("symbol_name") or "").strip()
    if file_path and symbol_name:
        if file_path not in existing_files:
            return (root / file_path).exists()
        return symbol_name in existing_symbols if existing_symbols else True
    if file_path:
        return file_path in existing_files or (root / file_path).exists()
    if symbol_name:
        # Sin grafo no hay forma de saber si un simbolo suelto desaparecio.
        return not existing_symbols or symbol_name in existing_symbols or symbol_name in existing_files
    return False


def prune_memories(root: Path, *, scope: str = "both", graph_scope: str = "local", dry_run: bool = False,
                   db_path: Path | None = None, graph_db_path: Path | None = None,
                   local_db_path: Path | None = None, global_db_path: Path | None = None, **kwargs) -> dict:
    """Marca `stale` las memorias cuyos anclajes ya no existen en el grafo."""
    scope = str(kwargs.get("scope", scope)).lower()
    try:
        existing = _code_graph_call("get_existing_anchors", root, scope=graph_scope,
                                    db_path=graph_db_path, sync=not dry_run)
        existing_files = {_norm_rel(str(p)) for p in (existing[0] if existing else set())}
        existing_symbols = {str(s) for s in (existing[1] if len(existing) > 1 and existing[1] else set())}
    except TypeError:
        try:
            existing = _code_graph_call("get_existing_anchors", root)
            existing_files = {_norm_rel(str(p)) for p in existing[0]}
            existing_symbols = {str(s) for s in existing[1]} if len(existing) > 1 else set()
        except Exception:
            existing_files, existing_symbols = _fallback_existing_anchors(root)
    except Exception:
        existing_files, existing_symbols = _fallback_existing_anchors(root)

    current_repo = resolve_repo_id(root)
    examined = 0
    stale_ids: list[int] = []
    for _label, path in _db_paths_for_read(root, scope, db_path, local_db_path, global_db_path):
        if not path.exists():
            continue
        stale_in_db: list[int] = []
        for row in _read_rows(path):
            if str(row.get("repo_id") or "") != current_repo:
                continue
            if row.get("status") == "stale":
                continue
            examined += 1
            anchors = row.get("anchors") or []
            if not anchors:
                continue
            if all(not _anchor_alive(a, existing_files, existing_symbols, root) for a in anchors):
                stale_in_db.append(int(row["id"]))
                stale_ids.append(int(row["id"]))
        if stale_in_db and not dry_run:
            conn = _connect(path)
            try:
                with conn:
                    conn.executemany("UPDATE memories SET status='stale', updated_at=? WHERE id=?",
                                     [(_now_iso(), mid) for mid in stale_in_db])
            finally:
                conn.close()
    return {
        "examined": examined,
        "marked_stale": len(stale_ids),
        "pruned": len(stale_ids),
        "count": len(stale_ids),
        "stale_ids": stale_ids,
        "ids": stale_ids,
        "dry_run": dry_run,
        "repo_id": current_repo,
    }


_INCIDENT_HEADER_RE = re.compile(
    r"^##\s+(\d{4}-\d{2}-\d{2})(?:\s+—\s+(.+?)(?:\s+—\s+(.+))?|\s+·\s+(.+?)(?:\s+—\s+(.+))?)$",
    re.MULTILINE,
)
_CUE_RE = re.compile(r"^\s*[-*]\s+\*\*(?:Cue(?:\s*\([^)]+\))?|Señal de disparo):\*\*\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_KIND_RE = re.compile(r"^\s*[-*]\s+\*\*Tipo(?:\s*de\s*ajuste)?:\*\*\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_PATH_RE = re.compile(r"(?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_.\-]+\.[A-Za-z0-9]{1,10}")
_SYMBOL_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)`|\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_SYMBOL_STOPWORDS = {"true", "false", "print", "if", "for", "while", "return", "import", "from"}
_H2_RE = re.compile(r"^##[ \t]+.*$", re.MULTILINE)
_H3_RE = re.compile(r"^###[ \t]+(.*)$", re.MULTILINE)
_TEMPLATE_H2_PREFIXES = ("[Plantilla", "[Ejemplo", "AAAA-MM-DD", "Índice de Cues")
# Entrada de muestra de `templates/plantilla_log.md`: no es un incidente real.
_TEMPLATE_EXAMPLE = ("2026-06-03", "Error de concurrencia al actualizar estado de procesamiento")
_TEMPLATE_H3 = {
    "1. Síntoma Observado / Reporte", "2. Hipótesis de Diagnóstico", "3. Causa Raíz",
    "4. Resolución e Implementación", "5. Verificación y Mediciones",
    "6. Lecciones Aprendidas (Retroalimentación)",
}


def _unrecognized_headers(md_text: str, parsed: int) -> list[str]:
    """Lista los encabezados `## ` (y `### ` si no se reconoció nada) que no se importan."""
    titles: list[str] = []
    for match in _H2_RE.finditer(md_text):
        line = match.group(0).rstrip()
        title = line[2:].strip()
        if not _INCIDENT_HEADER_RE.match(line) and not title.startswith(_TEMPLATE_H2_PREFIXES):
            titles.append(title)
    if not parsed:
        titles += [f"### {t.strip()}" for t in _H3_RE.findall(md_text) if t.strip() not in _TEMPLATE_H3]
    return titles


def _detect_anchors(text: str, existing_files: set[str], existing_symbols: set[str], root: Path) -> list[dict[str, str]]:
    """Autodetecta rutas y símbolos en un texto, cruzándolos con los existentes.

    Un archivo se conserva si está en `existing_files` o existe en disco; un
    símbolo solo si está en `existing_symbols`, salvo cuando ese conjunto está
    vacío (fallback sin grafo), caso en el que se conserva por no tener
    conocimiento contrario.
    """
    anchors: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add(file_path: str, symbol_name: str) -> None:
        key = (_norm_rel(file_path), symbol_name)
        if key not in seen and (key[0] or key[1]):
            seen.add(key)
            anchors.append({"file_path": key[0], "symbol_name": key[1]})

    for match in _PATH_RE.finditer(text):
        rel = _norm_rel(match.group(0).rstrip(".,;:)>\"'"))
        if rel.startswith(("http", "www.")):
            continue
        if rel in existing_files or (root / rel).exists():
            _add(rel, "")
    for match in _SYMBOL_RE.finditer(text):
        symbol = match.group(1) or match.group(2) or ""
        if not symbol or symbol.lower() in _SYMBOL_STOPWORDS:
            continue
        if not existing_symbols or symbol in existing_symbols:
            _add("", symbol)
    return anchors


def _norm_prefix(text: str) -> str:
    """Normaliza espacios y quita `…`/`...` del final para comparar títulos recortados."""
    value = re.sub(r"\s+", " ", text).strip()
    while value.endswith(("…", "...")):
        value = (value[:-1] if value.endswith("…") else value[:-3]).rstrip()
    return value


def _truncated_matches(entries: list[dict], repo_id: str,
                       db_targets: list[tuple[str, Path]]) -> dict[int, str]:
    """Asocia índice de entrada -> ref solo si una única memoria recortada casa con una única entrada."""
    seen: set[tuple[str, str]] = set()
    candidates: list[tuple[str, str]] = []
    for label, path in db_targets:
        for row in _read_rows(path):
            if str(row.get("repo_id") or "") != repo_id or str(row.get("kind") or "") != "incident":
                continue
            if str(row.get("source_key") or "").strip():
                continue
            key = (str(row.get("repo_id") or ""), str(row.get("content_hash") or row["id"]))
            if key in seen:
                continue
            seen.add(key)
            prefix = _norm_prefix(str(row.get("title") or ""))
            if len(prefix) >= 25:
                candidates.append((prefix, _ref(label, int(row["id"]))))
    headers = [[re.sub(r"\s+", " ", x).strip() for x in (e["encabezado"], e["title"])] for e in entries]
    by_entry: dict[int, list[str]] = {}
    for prefix, ref in candidates:
        hits = [i for i, h in enumerate(headers) if any(x.startswith(prefix) for x in h)]
        if len(hits) == 1:
            by_entry.setdefault(hits[0], []).append(ref)
    return {i: refs[0] for i, refs in by_entry.items() if len(refs) == 1}


def _parse_log_entries(md_text: str) -> list[dict]:
    """Extrae entradas `## YYYY-MM-DD — título — componente` y `## YYYY-MM-DD · producto — título`."""
    entries: list[dict] = []
    matches = list(_INCIDENT_HEADER_RE.finditer(md_text))
    for idx, match in enumerate(matches):
        start = match.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md_text)
        segment = md_text[start:end].rstrip()
        h2 = re.search(r"\n##\s+", segment[len(match.group(0)):])
        if h2:
            segment = segment[: len(match.group(0)) + h2.start()].rstrip()
        date = match.group(1).strip()
        if match.group(2) is not None:
            title = match.group(2).strip()
            components = (match.group(3) or "").strip()
        elif match.group(5) is not None:
            components = match.group(4).strip()
            title = match.group(5).strip()
        else:
            title = match.group(4).strip()
            components = ""
        if (date, title) == _TEMPLATE_EXAMPLE:
            continue
        cue_match = _CUE_RE.search(segment)
        kind_match = _KIND_RE.search(segment)
        raw_kind = kind_match.group(1).upper() if kind_match else ""
        if "DOM" in raw_kind:
            scope_class = "DOM"
        else:
            scope_class = "INV"
        entries.append({
            "date": date,
            "encabezado": match.group(0).split(date, 1)[1].strip(" \t—·"),
            # Con «· producto — título» el producto distingue dos entradas del mismo día y título.
            "source_key": f"log:{date}:{f'{components} — {title}' if match.group(5) else title}",
            "title": title,
            "components": components,
            "cue": cue_match.group(1).strip() if cue_match else title,
            "scope_class": scope_class,
            "body": segment.strip(),
        })
    return entries


def _side_effect_plan(root: Path, scope: str, *, gitignore_flag: bool,
                      archive_flag: bool = False, log_path: Path | None = None) -> dict:
    """Calcula, sin escribir nada, qué tocaría migrate en .gitignore/config/archive."""
    resolved = root.resolve()
    gitignore_path = resolved / ".gitignore"
    wanted = ["docs/logs/log.md", ".project-suite/*.db"]
    existing_lines: list[str] = []
    if gitignore_path.exists():
        existing_lines = gitignore_path.read_text(encoding="utf-8", errors="replace").splitlines()
    missing = [line for line in wanted if line not in {ln.strip() for ln in existing_lines}]

    config_path = resolved / ".project-suite" / "config.json"
    config: dict = {}
    config_invalid = False
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config = loaded
            else:
                config_invalid = True
        except Exception:
            config_invalid = True
    current_scope = None
    if isinstance(config.get("memory"), dict):
        current_scope = config["memory"].get("scope")
    changed_fields: list[str] = []
    if gitignore_flag and (not config_path.exists() or config_invalid or current_scope != scope):
        changed_fields = ["memory.scope"]
    archive_dest = resolved / ".project-suite" / "archive" / "log.md"
    return {
        "gitignore": {
            "path": ".gitignore",
            "exists": gitignore_path.exists(),
            "would_create": bool(gitignore_flag and not gitignore_path.exists()),
            "would_update": bool(gitignore_flag and missing),
            "already_covered": bool(gitignore_flag and not missing),
            "lines_to_add": missing if gitignore_flag else [],
            "missing_lines": missing,
            "action": ("skipped" if not gitignore_flag else
                       "create" if not gitignore_path.exists() else
                       "update" if missing else "already_covered"),
        },
        "config": {
            "path": ".project-suite/config.json",
            "exists": config_path.exists(),
            "would_create": bool(gitignore_flag and not config_path.exists()),
            "would_update": bool(changed_fields),
            "changed_fields": changed_fields,
            "would_set": {"memory.scope": scope} if gitignore_flag else {},
            "current_memory_scope": current_scope,
            "action": ("skipped" if not gitignore_flag else
                       "create" if not config_path.exists() else
                       "update" if changed_fields else "already_current"),
        },
        "archive": {
            "would_archive": bool(archive_flag),
            "source": str(log_path) if log_path else None,
            "destination": str(archive_dest),
            "action": "archive_and_unlink" if archive_flag else "keep_source",
        },
    }


def _update_gitignore_and_config(root: Path, scope: str) -> dict:
    """Añade entradas a `.gitignore` y `memory.scope` a `config.json` preservando claves.

    Solo escribe lo que falta (config no se reescribe si ya está correcto) y
    devuelve qué tocó realmente, para que migrate lo reporte sin silencios.
    """
    plan = _side_effect_plan(root, scope, gitignore_flag=True)
    gitignore_path = root.resolve() / ".gitignore"
    existing_lines: list[str] = []
    if gitignore_path.exists():
        existing_lines = gitignore_path.read_text(encoding="utf-8", errors="replace").splitlines()
    missing = plan["gitignore"]["missing_lines"]
    gitignore_updated = False
    if missing:
        prefix = "\n".join(existing_lines)
        content = (prefix + ("\n" if existing_lines and not prefix.endswith("\n") else "") + "\n".join(missing) + "\n") if existing_lines else "\n".join(missing) + "\n"
        gitignore_path.write_text(content, encoding="utf-8")
        gitignore_updated = True

    config_path = root.resolve() / ".project-suite" / "config.json"
    config_changed_fields = plan["config"]["changed_fields"]
    config_updated = False
    if config_changed_fields:
        config: dict = {}
        if config_path.exists():
            try:
                loaded = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    config = loaded
            except Exception:
                config = {}
        memory_cfg = config.get("memory") if isinstance(config.get("memory"), dict) else {}
        memory_cfg["scope"] = scope
        config["memory"] = memory_cfg
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        config_updated = True
    return {
        "gitignore_updated": gitignore_updated,
        "gitignore_added_lines": missing if gitignore_updated else [],
        "gitignore_created": bool(gitignore_updated and plan["gitignore"]["would_create"]),
        "config_updated": config_updated,
        "config_changed_fields": config_changed_fields if config_updated else [],
        "config_created": bool(config_updated and plan["config"]["would_create"]),
    }


def migrate_log_md(root: Path, *, log_path: Path | None = None, scope: str = "global", gitignore: bool = False,
                   archive: bool = False, dry_run: bool = False, db_path: Path | None = None,
                   graph_db_path: Path | None = None, local_db_path: Path | None = None,
                   global_db_path: Path | None = None, **kwargs) -> dict:
    """Migra `docs/logs/log.md` a SQLite de forma transaccional e idempotente."""
    log_path = log_path or kwargs.get("log") or (root.resolve() / "docs" / "logs" / "log.md")
    log_path = Path(log_path)
    if not log_path.is_absolute():
        log_path = (root.resolve() / log_path).resolve()
    if not log_path.exists():
        plan = _side_effect_plan(root, scope, gitignore_flag=gitignore,
                                 archive_flag=archive, log_path=log_path)
        return {"imported": 0, "skipped_duplicates": 0, "matched_truncated": [], "total": 0, "parsed": 0, "dry_run": dry_run,
                "unrecognized": 0, "unrecognized_titles": [],
                "missing_log": True, "entries": [], "entry_titles": [],
                "gitignore_updated": False, "config_updated": False, "touched_files": [],
                "gitignore": plan["gitignore"], "config": plan["config"], "archive": plan["archive"]}

    md_text = log_path.read_text(encoding="utf-8", errors="replace")
    entries = _parse_log_entries(md_text)
    unrecognized_titles = _unrecognized_headers(md_text, len(entries))
    unrecognized = len(unrecognized_titles)
    # Archivar borra el origen: con entradas sin importar se conserva.
    archive_blocked = (f"unrecognized_entries: {unrecognized} encabezados sin importar; se conserva el origen"
                       if archive and unrecognized else None)
    entry_details = [{"date": e["date"], "title": e["title"], "components": e["components"],
                      "scope_class": e["scope_class"]} for e in entries]
    entry_titles = [e["title"] for e in entries]

    repo_id_value = resolve_repo_id(root)
    imported = 0
    skipped = 0
    anchors_created = 0
    matched_truncated: list[dict[str, str]] = []
    read_targets = _db_paths_for_read(root, scope, db_path, local_db_path, global_db_path)
    known_hashes: set[str] = set()
    known_source_keys: set[str] = set()
    for _label, path in read_targets:
        for row in _read_rows(path):
            if str(row.get("repo_id") or "") == repo_id_value:
                known_hashes.add(str(row.get("content_hash")))
                sk = str(row.get("source_key") or "").strip()
                if sk:
                    known_source_keys.add(sk)
    truncated_map = _truncated_matches(entries, repo_id_value, read_targets)

    if dry_run:
        # Sin escribir DB: contrasta hashes, source_key y títulos recortados.
        for idx, entry in enumerate(entries):
            digest = _content_hash(repo_id_value, "incident", entry["title"], entry["body"], entry["cue"])
            source_key = entry["source_key"]
            if digest in known_hashes or source_key in known_source_keys:
                skipped += 1
            elif idx in truncated_map:
                skipped += 1
                matched_truncated.append({"title": entry["title"], "ref": truncated_map[idx]})
            else:
                imported += 1
                known_hashes.add(digest)
                known_source_keys.add(source_key)
        would_archive = bool(archive and not archive_blocked)
        plan = _side_effect_plan(root, scope, gitignore_flag=gitignore,
                                 archive_flag=would_archive, log_path=log_path)
        would_touch: list[str] = []
        if plan["gitignore"]["would_update"]:
            would_touch.append(".gitignore")
        if plan["config"]["would_update"]:
            would_touch.append(".project-suite/config.json")
        if would_archive:
            would_touch.append(".project-suite/archive/log.md")
        return {"imported": imported, "skipped_duplicates": skipped, "matched_truncated": matched_truncated,
                "total": len(entries),
                "parsed": len(entries), "anchors_created": 0, "dry_run": True,
                "entries": entry_details, "entry_titles": entry_titles,
                "entries_count": len(entries),
                "unrecognized": unrecognized, "unrecognized_titles": unrecognized_titles,
                "archive_error": archive_blocked,
                "gitignore": plan["gitignore"], "config": plan["config"], "archive": plan["archive"],
                "gitignore_would_update": plan["gitignore"]["would_update"],
                "gitignore_added_lines": plan["gitignore"]["lines_to_add"],
                "config_would_update": plan["config"]["would_update"],
                "config_changed_fields": plan["config"]["changed_fields"],
                "would_archive": would_archive,
                "gitignore_updated": False, "config_updated": False, "archived": False,
                "touched_files": [], "would_touch_files": would_touch}

    try:
        existing = _code_graph_call("get_existing_anchors", root, scope="local",
                                    db_path=graph_db_path, sync=True)
        existing_files = {_norm_rel(str(p)) for p in existing[0]} if existing else set()
        existing_symbols = {str(s) for s in existing[1]} if existing and len(existing) > 1 else set()
    except Exception:
        existing_files, existing_symbols = _fallback_existing_anchors(root)
    if not existing_files:
        existing_files, _ = _fallback_existing_anchors(root)

    for idx, entry in enumerate(entries):
        digest = _content_hash(repo_id_value, "incident", entry["title"], entry["body"], entry["cue"])
        source_key = entry["source_key"]
        if idx in truncated_map and digest not in known_hashes and source_key not in known_source_keys:
            skipped += 1
            matched_truncated.append({"title": entry["title"], "ref": truncated_map[idx]})
            continue
        anchors = _detect_anchors(entry["body"], existing_files, existing_symbols, root)
        targets = _target_paths(root, scope, entry["scope_class"], db_path, local_db_path, global_db_path)
        entry_imported = False
        for _label, path in targets:
            conn = _connect(path)
            try:
                with conn:  # Transacción por DB y por entrada (idempotente vía UNIQUE).
                    _mid, dedup = _insert_one(conn, repo_id_value, "incident", entry["title"], entry["body"],
                                              entry["cue"], entry["scope_class"], digest,
                                              source_key, anchors)
                    if not dedup:
                        entry_imported = True
                        anchors_created += len(anchors)
            finally:
                conn.close()
        if entry_imported:
            imported += 1
        else:
            skipped += 1

    touched_files: list[str] = []
    gitignore_updated = False
    config_updated = False
    gitignore_added_lines: list[str] = []
    config_changed_fields: list[str] = []
    if gitignore:
        side = _update_gitignore_and_config(root, scope)
        gitignore_updated = side["gitignore_updated"]
        config_updated = side["config_updated"]
        gitignore_added_lines = side["gitignore_added_lines"]
        config_changed_fields = side["config_changed_fields"]
        if gitignore_updated:
            touched_files.append(".gitignore")
        if config_updated:
            touched_files.append(".project-suite/config.json")

    archived = False
    archive_error = None
    archive_dest = root.resolve() / ".project-suite" / "archive" / "log.md"
    if archive_blocked:
        archive_error = archive_blocked
    elif archive:
        if not log_path.exists():
            archive_error = "source_missing"
        else:
            tmp_path = archive_dest.with_name(archive_dest.name + ".tmp")
            try:
                data = log_path.read_bytes()
                archive_dest.parent.mkdir(parents=True, exist_ok=True)
                tmp_path.write_bytes(data)
                if tmp_path.read_bytes() != data:
                    raise OSError("backup verification failed")
                tmp_path.replace(archive_dest)
                if archive_dest.read_bytes() != data:
                    raise OSError("backup verification failed")
                # Solo con el backup verificado se mueve el origen.
                log_path.unlink()
                archived = True
            except OSError as exc:
                # Falló el backup: el origen queda intacto (sin unlink).
                archive_error = str(exc)
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if archived:
            touched_files.append(".project-suite/archive/log.md")
    archive_info = {"would_archive": bool(archive and not archive_blocked), "archived": archived, "error": archive_error,
                    "source": str(log_path), "destination": str(archive_dest),
                    "action": "archived" if archived else ("keep_source" if not archive else "keep_source_on_error")}
    return {"imported": imported, "skipped_duplicates": skipped, "matched_truncated": matched_truncated,
            "total": len(entries),
            "parsed": len(entries), "anchors_created": anchors_created, "dry_run": False,
            "entries": entry_details, "entry_titles": entry_titles,
            "entries_count": len(entries),
            "unrecognized": unrecognized, "unrecognized_titles": unrecognized_titles,
            "gitignore_updated": gitignore_updated, "config_updated": config_updated,
            "gitignore_added_lines": gitignore_added_lines,
            "config_changed_fields": config_changed_fields,
            "touched_files": touched_files,
            "archived": archived, "archive_error": archive_error, "archive": archive_info}


def delete_memory(root: Path, ref: str, *, dry_run: bool = False,
                  local_db_path: Path | None = None,
                  global_db_path: Path | None = None) -> dict:
    """Borra una memoria (`L<n>` o `G<n>`) del mismo repo previo respaldo verificado."""
    root_path = Path(root)
    raw_ref = str(ref).strip()
    match = re.fullmatch(r"([LlGg])(\d+)", raw_ref)
    if not match:
        return {"deleted": False, "error": f"ref inválida: {raw_ref!r} (usa L<n> o G<n>)"}
    prefix = match.group(1).upper()
    memory_id = int(match.group(2))
    norm_ref = f"{prefix}{memory_id}"
    scope = "local" if prefix == "L" else "global"
    target_db = (local_db_path if prefix == "L" else global_db_path) or resolve_memory_db_path(root_path, scope)
    target_db = Path(target_db)
    if not target_db.exists():
        return {"deleted": False, "ref": norm_ref, "error": f"no existe la base de memoria: {target_db}"}

    # Solo lectura para no crear ni alterar la base en dry-run o ante un rechazo.
    ruta = quote(target_db.resolve().as_posix(), safe="/:")  # una ruta de red necesita `file:////servidor/…`
    ro_conn = sqlite3.connect(f"file://{'' if ruta.startswith('/') else '/'}{ruta}?mode=ro", uri=True)
    ro_conn.row_factory = sqlite3.Row
    try:
        row = ro_conn.execute(
            "SELECT id, repo_id, title, created_at FROM memories WHERE id=?", (memory_id,)
        ).fetchone()
    finally:
        ro_conn.close()
    if row is None:
        return {"deleted": False, "ref": norm_ref, "error": f"no existe la memoria {norm_ref}"}
    current_repo = resolve_repo_id(root_path)
    title = str(row["title"] or "")
    created_at = str(row["created_at"] or "")
    if str(row["repo_id"] or "") != current_repo:
        return {
            "deleted": False,
            "ref": norm_ref,
            "title": title,
            "error": f"{norm_ref} pertenece a otro repo ({row['repo_id']} != {current_repo})",
        }
    if dry_run:
        return {
            "deleted": False,
            "dry_run": True,
            "ref": norm_ref,
            "title": title,
            "created_at": created_at,
            "backup_path": None,
        }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    backup_path = target_db.parent / "respaldos" / f"{target_db.stem}-{stamp}.db"
    try:
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        src_conn = sqlite3.connect(str(target_db))
        dst_conn = sqlite3.connect(str(backup_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()
        chk_conn = sqlite3.connect(str(backup_path))
        try:
            integrity = chk_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or str(integrity[0]).lower() != "ok":
                raise RuntimeError(f"PRAGMA integrity_check falló: {integrity}")
            present = chk_conn.execute(
                "SELECT 1 FROM memories WHERE id=? AND repo_id=?", (memory_id, current_repo)
            ).fetchone()
            if not present:
                raise RuntimeError(f"el respaldo no contiene {norm_ref}")
        finally:
            chk_conn.close()
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        return {
            "deleted": False,
            "ref": norm_ref,
            "title": title,
            "error": f"respaldo fallido; no se borró {norm_ref}: {exc}",
        }

    conn = _connect(target_db)
    try:
        try:
            with conn:
                conn.execute("DELETE FROM memory_anchors WHERE memory_id=?", (memory_id,))
                cursor = conn.execute(
                    "DELETE FROM memories WHERE id=? AND repo_id=?", (memory_id, current_repo)
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(f"rowcount:{cursor.rowcount}")
        except RuntimeError as exc:
            if not str(exc).startswith("rowcount:"):
                raise
            affected = str(exc).split(":", 1)[1]
            return {
                "deleted": False,
                "ref": norm_ref,
                "title": title,
                "backup_path": str(backup_path),
                "error": f"se esperaba borrar 1 fila y afectó a {affected}; se deshizo",
            }
    finally:
        conn.close()
    return {
        "deleted": True,
        "dry_run": False,
        "ref": norm_ref,
        "title": title,
        "created_at": created_at,
        "backup_path": str(backup_path),
    }


def get_memory_details(ids: list[int | str], *, root: Path | None = None, scope: str = "both",
                       db_path: Path | None = None, local_db_path: Path | None = None,
                       global_db_path: Path | None = None, **kwargs) -> list[dict]:
    """Devuelve el detalle completo de las memorias indicadas (`L1`, `G1`, o `1` en todas las bases del scope)."""
    root_path = root or kwargs.get("root") or Path.cwd()
    wanted = [str(i).strip().upper() for i in ids]
    found: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    for label, path in _db_paths_for_read(root_path, scope, db_path, local_db_path, global_db_path):
        for row in _read_rows(path):
            ref = _ref(label, int(row["id"]))
            if ref not in wanted and str(row["id"]) not in wanted:
                continue
            key = (str(row.get("repo_id") or ""), str(row.get("content_hash") or row.get("id")))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            clean = dict(row)
            clean.pop("_db_path", None)
            clean["ref"] = ref
            found.append(clean)
    found.sort(key=lambda r: wanted.index(r["ref"] if r["ref"] in wanted else str(r["id"])))
    return found


def export_memories_md(root: Path, *, scope: str = "both", include_stale: bool = False,
                       db_path: Path | None = None, local_db_path: Path | None = None,
                       global_db_path: Path | None = None, **kwargs) -> str:
    """Exporta las memorias activas como documento Markdown legible."""
    scope = str(kwargs.get("scope", scope)).lower()
    lines: list[str] = ["# Memorias exportadas", ""]
    seen: set[tuple[str, str]] = set()
    rows: list[dict] = []
    for _label, path in _db_paths_for_read(root, scope, db_path, local_db_path, global_db_path):
        for row in _read_rows(path):
            key = (str(row.get("repo_id") or ""), str(row.get("content_hash") or row.get("id")))
            if key in seen:
                continue
            seen.add(key)
            if not include_stale and row.get("status") == "stale":
                continue
            rows.append(row)
    rows.sort(key=lambda r: str(r.get("created_at") or ""))
    for row in rows:
        lines.append(f"## [{row['id']}] {row.get('title', '')}")
        lines.append("")
        lines.append(f"- kind: {row.get('kind', '')} | scope_class: {row.get('scope_class', '')} | status: {row.get('status', '')}")
        if row.get("cue"):
            lines.append(f"- cue: {row['cue']}")
        anchors = row.get("anchors") or []
        if anchors:
            rendered = ", ".join(f"{a.get('file_path','')}{'::' + a['symbol_name'] if a.get('symbol_name') else ''}" for a in anchors)
            lines.append(f"- anchors: {rendered}")
        lines.append("")
        lines.append(str(row.get("body") or ""))
        lines.append("")
    return "\n".join(lines)


def format_search_compact(rows: list[dict]) -> str:
    """Formatea resultados de búsqueda en una línea por resultado."""
    lines: list[str] = []
    if any(row.get("partial") for row in rows):
        lines.append("(ninguna memoria tiene todas las palabras: coincidencias parciales, de mejor a peor)")
    for row in rows:
        hops_value = row.get("hops")
        hops_text = "-" if hops_value is None else str(hops_value)
        score = float(row.get("score") or 0.0)
        lines.append(f"{row.get('ref') or row.get('id')} | {score:.3f} | {row.get('kind', '')} | {hops_text} | {row.get('repo_id', '')} | {row.get('title', '')}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI: save, search, detail, prune, migrate, export-md."""
    for stream in (sys.stdout, sys.stderr):  # En Windows cp1252 no imprime «→».
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Memoria episódica SQLite+FTS5 (memory_store).")
    parser.add_argument("--root", default=".", help="Raíz del repo")
    sub = parser.add_subparsers(dest="command", required=True)

    def _common(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument("--root", default=argparse.SUPPRESS, help="Raíz del repo")
        subparser.add_argument("--scope", default="both")
        subparser.add_argument("--db-path", default=None)
        subparser.add_argument("--graph-db-path", default=None)
        subparser.add_argument("--local-db-path", default=None)
        subparser.add_argument("--global-db-path", default=None)

    p_save = sub.add_parser("save")
    _common(p_save)
    p_save.add_argument("--kind", default="lesson")
    p_save.add_argument("--title", required=True)
    body_group = p_save.add_mutually_exclusive_group(required=True)
    body_group.add_argument("--body")
    body_group.add_argument("--body-file", help="Archivo UTF-8 con el cuerpo")
    p_save.add_argument("--cue", default="")
    p_save.add_argument("--scope-class", default="INV")
    p_save.add_argument("--file-path", default="")
    p_save.add_argument("--symbol-name", default="")
    p_save.add_argument("--anchor", "--anchors", action="append", default=[])

    p_search = sub.add_parser("search")
    _common(p_search)
    p_search.add_argument("query", nargs="?")
    p_search.add_argument("--query", dest="query_opt", default=None)
    p_search.add_argument("--target", default=None)
    p_search.add_argument("--limit", type=int, default=8)
    p_search.add_argument("--include-stale", action="store_true")
    p_search.add_argument("--read-only", action="store_true")
    p_search.add_argument("--graph-scope", default="local")

    p_detail = sub.add_parser("detail")
    _common(p_detail)
    p_detail.add_argument("ids", nargs="+", help="IDs de search: L1 (este repo), G1 (global) o 1 (ambas)")

    p_prune = sub.add_parser("prune")
    _common(p_prune)
    p_prune.add_argument("--dry-run", action="store_true")
    p_prune.add_argument("--graph-scope", default="local")

    p_migrate = sub.add_parser("migrate")
    _common(p_migrate)
    p_migrate.add_argument("--log-path", default=None)
    p_migrate.add_argument("--gitignore", action="store_true")
    p_migrate.add_argument("--archive", action="store_true")
    p_migrate.add_argument("--dry-run", action="store_true")

    p_export = sub.add_parser("export-md")
    _common(p_export)
    p_export.add_argument("--include-stale", action="store_true")
    p_export.add_argument("--output", default=None)

    p_delete = sub.add_parser("delete")
    p_delete.add_argument("--root", default=argparse.SUPPRESS, help="Raíz del repo")
    p_delete.add_argument("--dry-run", action="store_true")
    p_delete.add_argument("--local-db-path", default=None)
    p_delete.add_argument("--global-db-path", default=None)
    p_delete.add_argument("ref", help="Referencia exacta a borrar: L<n> o G<n>")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    db_path = Path(args.db_path) if getattr(args, "db_path", None) else None
    graph_db_path = Path(args.graph_db_path) if getattr(args, "graph_db_path", None) else None
    local_db_path = Path(args.local_db_path) if getattr(args, "local_db_path", None) else None
    global_db_path = Path(args.global_db_path) if getattr(args, "global_db_path", None) else None

    if args.command == "save":
        body = Path(args.body_file).read_text(encoding="utf-8-sig") if args.body_file else args.body
        result = save_memory(root, kind=args.kind, title=args.title, body=body, cue=args.cue,
                             scope=args.scope, scope_class=args.scope_class, anchors=args.anchor or None,
                             file_path=args.file_path, symbol_name=args.symbol_name, db_path=db_path,
                             local_db_path=local_db_path, global_db_path=global_db_path)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == "search":
        query = args.query_opt or args.query or ""
        rows = search_memories(root, query, target=args.target, scope=args.scope, limit=args.limit,
                               include_stale=args.include_stale, graph_scope=args.graph_scope,
                               db_path=db_path, graph_db_path=graph_db_path, local_db_path=local_db_path,
                               global_db_path=global_db_path, read_only=args.read_only)
        print(format_search_compact(rows))
        return 0
    if args.command == "detail":
        rows = get_memory_details(args.ids, root=root, scope=args.scope, db_path=db_path,
                                  local_db_path=local_db_path, global_db_path=global_db_path)
        print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
        return 0
    if args.command == "prune":
        result = prune_memories(root, scope=args.scope, graph_scope=args.graph_scope, dry_run=args.dry_run,
                                db_path=db_path, graph_db_path=graph_db_path, local_db_path=local_db_path,
                                global_db_path=global_db_path)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == "migrate":
        result = migrate_log_md(root, log_path=Path(args.log_path) if args.log_path else None, scope=args.scope,
                                gitignore=args.gitignore, archive=args.archive, dry_run=args.dry_run,
                                db_path=db_path, graph_db_path=graph_db_path, local_db_path=local_db_path,
                                global_db_path=global_db_path)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == "export-md":
        text = export_memories_md(root, scope=args.scope, include_stale=args.include_stale, db_path=db_path,
                                  local_db_path=local_db_path, global_db_path=global_db_path)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            print(text)
        return 0
    if args.command == "delete":
        result = delete_memory(root, args.ref, dry_run=args.dry_run,
                               local_db_path=local_db_path, global_db_path=global_db_path)
        if result.get("error"):
            print(result["error"], file=sys.stderr)
            return 1
        if args.dry_run:
            print(f"{result['ref']} | {result['created_at']} | {result['title']}")
            return 0
        print(f"{result['ref']} | {result['title']} | {result['backup_path']}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
