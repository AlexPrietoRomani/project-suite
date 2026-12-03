#!/usr/bin/env python3
"""Triage de solo lectura de issues y PRs abiertos de GitHub contra la rama base.

Consulta issues y PRs abiertos con `gh`, los cruza contra el `git log` reciente
de `main`/`master` y emite un plan de accion revisable en Markdown o JSON.
Clasifica cada item en `posible_duplicado`, `posiblemente_resuelto`,
`listo_para_revisar`, `requiere_reproduccion` o `stale`. Nunca ejecuta
cierres, comentarios ni merges: solo lee y propone.

Ejecucion:
    python scripts/triage_repo.py [--root PATH] [--base-branch main]
                                  [--limit N] [--stale-days N] [--json]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable
import unicodedata

CLASSIFICATIONS = (
    "posible_duplicado",
    "posiblemente_resuelto",
    "listo_para_revisar",
    "requiere_reproduccion",
    "stale",
)
CLASSIFICATION_LABELS = {
    "posible_duplicado": "Posibles duplicados",
    "posiblemente_resuelto": "Posiblemente resueltos (verificar antes de cerrar)",
    "listo_para_revisar": "Listos para revisar",
    "requiere_reproduccion": "Requieren reproduccion o trabajo previo",
    "stale": "Stale (sin actividad reciente)",
}
DEFAULT_LIMIT = 100
DEFAULT_STALE_DAYS = 30
SIMILARITY_THRESHOLD = 0.6
COMMIT_LIMIT = 300
COMMAND_TIMEOUT_SECONDS = 30
ISSUE_FIELDS = "number,title,labels,updatedAt,author,url"
PR_FIELDS = "number,title,headRefName,baseRefName,updatedAt,author,isDraft,url"
BUG_LABELS = {"bug", "defect", "error", "regression", "crash"}
BUG_WORDS = (
    "bug",
    "error",
    "falla",
    "fallo",
    "crash",
    "exception",
    "traceback",
    "no funciona",
    "broken",
    "roto",
    "rota",
)
STOPWORDS = {
    "a", "al", "and", "are", "as", "be", "by", "con", "de", "del", "el", "en",
    "es", "for", "from", "in", "is", "la", "las", "lo", "los", "of", "on", "o",
    "para", "por", "que", "se", "su", "the", "to", "un", "una", "with", "y",
    "add", "added", "adds", "fix", "fixed", "fixes", "update", "updated",
    "updates", "remove", "removed", "removes",
}
CommandRunner = Callable[[list[str], Path], tuple[int, str, str]]


def run_command(args: list[str], cwd: Path) -> tuple[int, str, str]:
    """Ejecuta un comando externo sin shell y captura su salida de forma segura.

    Args:
        args (list[str]): Argumentos exactos del comando, sin interpretacion de shell.
        cwd (Path): Directorio de trabajo donde se ejecuta el comando.

    Returns:
        tuple[int, str, str]: Codigo de salida, stdout y stderr. Devuelve `(127, "", msg)`
        si el ejecutable no existe o no puede lanzarse.
    """
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return completed.returncode, completed.stdout, completed.stderr


def _author_login(author: Any) -> str:
    """Normaliza el campo `author` de `gh` a un login de texto."""
    if isinstance(author, dict):
        return str(author.get("login") or author.get("name") or "").strip()
    return str(author or "").strip()


def _parse_timestamp(value: Any) -> datetime | None:
    """Convierte una fecha ISO 8601 de GitHub en datetime UTC, o None si es invalida."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_gh_list(
    root: Path,
    kind: str,
    limit: int,
    command_runner: CommandRunner,
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Carga issues o PRs abiertos via `gh ... list` y normaliza cada entrada."""
    fields = ISSUE_FIELDS if kind == "issue" else PR_FIELDS
    args = ["gh", kind, "list", "--state", "open", "--limit", str(limit), "--json", fields]
    code, stdout, stderr = command_runner(args, root)
    if code != 0:
        detail = (stderr or stdout).strip() or f"exit {code}"
        warnings.append(f"gh {kind} list no disponible: {detail}")
        return []
    try:
        raw_items = json.loads(stdout or "[]")
    except json.JSONDecodeError as exc:
        warnings.append(f"gh {kind} list devolvio JSON invalido: {exc}")
        return []
    if not isinstance(raw_items, list):
        warnings.append(f"gh {kind} list devolvio una estructura inesperada")
        return []

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        labels = raw.get("labels")
        items.append(
            {
                "kind": kind,
                "number": int(raw.get("number") or 0),
                "title": str(raw.get("title") or "").strip(),
                "url": str(raw.get("url") or "").strip(),
                "author": _author_login(raw.get("author")),
                "updated_at": str(raw.get("updatedAt") or ""),
                "labels": [
                    str(label.get("name", label) if isinstance(label, dict) else label).lower()
                    for label in labels or []
                ],
                "is_draft": bool(raw.get("isDraft")),
                "head_ref": str(raw.get("headRefName") or ""),
                "base_ref": str(raw.get("baseRefName") or ""),
            }
        )
    return items


def _resolve_base_branch(
    root: Path, base_branch: str, command_runner: CommandRunner, warnings: list[str]
) -> str:
    """Confirma la rama base y cae a `master` cuando la solicitada no existe."""
    code, _, _ = command_runner(["git", "rev-parse", "--verify", base_branch], root)
    if code == 0:
        return base_branch
    if base_branch == "main":
        code, _, _ = command_runner(["git", "rev-parse", "--verify", "master"], root)
        if code == 0:
            warnings.append("rama 'main' no encontrada; se usa 'master'")
            return "master"
    warnings.append(f"rama base '{base_branch}' no encontrada en git")
    return base_branch


def _load_commits(
    root: Path, base_branch: str, command_runner: CommandRunner, warnings: list[str]
) -> list[dict[str, str]]:
    """Lee los ultimos commits de la rama base para detectar referencias y similitudes."""
    fmt = "%H%x1f%ad%x1f%s%x1f%b%x1e"
    args = [
        "git", "log", base_branch, f"-n{COMMIT_LIMIT}",
        f"--pretty=format:{fmt}", "--date=short",
    ]
    code, stdout, stderr = command_runner(args, root)
    if code != 0:
        detail = (stderr or stdout).strip() or f"exit {code}"
        warnings.append(f"git log no disponible: {detail}")
        return []
    commits: list[dict[str, str]] = []
    for record in stdout.split("\x1e"):
        parts = [part.strip() for part in record.split("\x1f")]
        if len(parts) < 3 or not parts[0]:
            continue
        commits.append(
            {
                "sha": parts[0],
                "date": parts[1],
                "subject": parts[2],
                "body": parts[3] if len(parts) > 3 else "",
            }
        )
    return commits


def tokenize(text: str) -> set[str]:
    """Extrae tokens normalizados (sin acentos, minusculas) de un titulo o commit."""
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(char for char in normalized if not unicodedata.combining(char))
    tokens = set(re.findall(r"[a-z0-9]+", ascii_text.lower()))
    return {token for token in tokens if len(token) > 2 and token not in STOPWORDS}


def similarity(left: set[str], right: set[str]) -> float:
    """Calcula el indice de Jaccard entre dos conjuntos de tokens."""
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _stale_cutoff(now: datetime, stale_days: int) -> datetime:
    """Devuelve el instante de corte para considerar un item stale."""
    return now - timedelta(days=max(stale_days, 0))


def _is_bug_like(item: dict[str, Any]) -> bool:
    """Detecta issues/PRs con etiquetas o titulo de bug que requieren reproduccion."""
    labels = set(item.get("labels") or [])
    if labels & BUG_LABELS:
        return True
    title = str(item.get("title") or "").lower()
    return any(word in title for word in BUG_WORDS)


def _duplicate_matches(
    item: dict[str, Any], items: list[dict[str, Any]], threshold: float
) -> list[int]:
    """Busca items del mismo tipo con titulo suficientemente parecido."""
    tokens = tokenize(item["title"])
    matches: list[int] = []
    for other in items:
        if other is item or other["kind"] != item["kind"] or other["number"] == item["number"]:
            continue
        other_tokens = tokenize(other["title"])
        if len(tokens & other_tokens) < 2:
            continue
        if similarity(tokens, other_tokens) >= threshold:
            matches.append(other["number"])
    return matches


def _resolved_reason(
    item: dict[str, Any], commits: list[dict[str, str]], threshold: float
) -> str | None:
    """Devuelve la evidencia de resolucion si un commit referencia el item o repite su titulo."""
    number_ref = f"#{item['number']}"
    tokens = tokenize(item["title"])
    for commit in commits:
        text = f"{commit.get('subject', '')}\n{commit.get('body', '')}"
        if re.search(rf"#{item['number']}\b", text):
            return f"commit {commit['sha'][:7]} referencia {number_ref}"
        if len(tokens & tokenize(commit.get("subject", ""))) >= 2:
            if similarity(tokens, tokenize(commit.get("subject", ""))) >= threshold:
                return f"commit {commit['sha'][:7]} tiene un titulo casi identico"
    return None


def _classify(
    item: dict[str, Any],
    items: list[dict[str, Any]],
    commits: list[dict[str, str]],
    now: datetime,
    stale_days: int,
    threshold: float,
) -> tuple[str, str]:
    """Asigna una clasificacion y su motivo con evidencia para un item."""
    resolved = _resolved_reason(item, commits, threshold)
    if resolved:
        return "posiblemente_resuelto", resolved

    duplicates = _duplicate_matches(item, items, threshold)
    if duplicates:
        refs = ", ".join(f"#{number}" for number in duplicates)
        return "posible_duplicado", f"titulo similar a {refs}"

    updated = _parse_timestamp(item.get("updated_at"))
    if updated is not None and updated < _stale_cutoff(now, stale_days):
        days = (now - updated).days
        return "stale", f"sin actividad desde hace {days} dias"

    if item["kind"] == "pr":
        if item.get("is_draft"):
            return "requiere_reproduccion", "PR en borrador: falta trabajo previo a la revision"
        return "listo_para_revisar", "PR abierto y no borrador"

    if _is_bug_like(item):
        return "requiere_reproduccion", "issue de bug: reproducir antes de tocar codigo"
    return "listo_para_revisar", "issue abierto sin evidencia de duplicado ni resolucion"


def collect_report(
    root: Path,
    base_branch: str = "main",
    limit: int = DEFAULT_LIMIT,
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
    command_runner: CommandRunner = run_command,
) -> dict[str, Any]:
    """Recolecta issues, PRs y commits, y devuelve el plan de accion clasificado.

    Args:
        root (Path): Raiz del repositorio donde corren `gh` y `git`.
        base_branch (str, opcional): Rama base para el `git log`. Por defecto es 'main'.
        limit (int, opcional): Maximo de issues y PRs a consultar. Por defecto es 100.
        stale_days (int, opcional): Dias sin actividad para clasificar como stale. Por defecto 30.
        now (datetime | None, opcional): Instante de referencia; por defecto es UTC actual.
        command_runner (CommandRunner, opcional): Ejecutor inyectable de comandos.

    Returns:
        dict[str, Any]: Plan con `items`, `counts`, `warnings`, rama base y fecha de generacion.
    """
    resolved_root = Path(root).resolve()
    reference_now = now or datetime.now(timezone.utc)
    warnings: list[str] = []

    issues = _load_gh_list(resolved_root, "issue", limit, command_runner, warnings)
    pull_requests = _load_gh_list(resolved_root, "pr", limit, command_runner, warnings)
    items = issues + pull_requests

    if items:
        branch = _resolve_base_branch(resolved_root, base_branch, command_runner, warnings)
        commits = _load_commits(resolved_root, branch, command_runner, warnings)
    else:
        branch = base_branch
        commits = []

    for item in items:
        classification, reason = _classify(
            item, items, commits, reference_now, stale_days, SIMILARITY_THRESHOLD
        )
        item["classification"] = classification
        item["reason"] = reason

    counts = {name: 0 for name in CLASSIFICATIONS}
    for item in items:
        counts[item["classification"]] += 1

    return {
        "generated_at": reference_now.isoformat(),
        "root": str(resolved_root),
        "base_branch": branch,
        "stale_days": stale_days,
        "warnings": warnings,
        "counts": counts,
        "items": sorted(items, key=lambda entry: entry["classification"]),
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Renderiza el plan de accion revisable en Markdown."""
    lines = [
        "# Plan de triage de issues y PRs",
        "",
        f"- **Repo:** `{report['root']}`",
        f"- **Rama base:** `{report['base_branch']}`",
        f"- **Generado:** {report['generated_at']}",
        f"- **Stale tras:** {report['stale_days']} dias sin actividad",
        "",
        "| Clasificacion | Items |",
        "|---|---|",
    ]
    for name in CLASSIFICATIONS:
        lines.append(f"| `{name}` | {report['counts'][name]} |")

    if report["warnings"]:
        lines.extend(["", "## Advertencias", ""])
        lines.extend(f"- {warning}" for warning in report["warnings"])

    for name in CLASSIFICATIONS:
        group = [item for item in report["items"] if item["classification"] == name]
        if not group:
            continue
        lines.extend(["", f"## {CLASSIFICATION_LABELS[name]} ({len(group)})", ""])
        for item in group:
            lines.append(
                f"- [#{item['number']}]({item['url']}) {item['title']} "
                f"— @{item['author'] or 'desconocido'} — actualizado {item['updated_at'][:10]}"
            )
            lines.append(f"  - Motivo: {item['reason']}")

    lines.extend(
        [
            "",
            "---",
            "",
            "Plan de **solo lectura**. Cualquier cierre, comentario o merge requiere "
            "confirmacion explicita del usuario y respeta la autoria del PR.",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI del triage."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="Raiz del repositorio (por defecto: cwd)")
    parser.add_argument("--base-branch", default="main", help="Rama base para el git log")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Maximo de issues/PRs")
    parser.add_argument(
        "--stale-days", type=int, default=DEFAULT_STALE_DAYS, help="Dias para stale"
    )
    parser.add_argument("--json", action="store_true", help="Emite JSON en vez de Markdown")
    args = parser.parse_args(argv)

    report = collect_report(
        Path(args.root),
        base_branch=args.base_branch,
        limit=max(args.limit, 1),
        stale_days=max(args.stale_days, 0),
        command_runner=run_command,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
