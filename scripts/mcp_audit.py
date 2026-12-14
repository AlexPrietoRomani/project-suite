#!/usr/bin/env python3
"""Auditoría de solo lectura de servidores MCP configurados y su overhead por turno.

Inspecciona `<root>/.mcp.json`, `<root>/opencode.json` y opcionalmente una
configuración global (`--global-mcp` o `--include-global`) usando únicamente
biblioteca estándar de Python. Clasifica servidores activos al arranque vs.
lazy/deshabilitados, estima tokens por turno, detecta equivalentes CLI directos
y emite recomendaciones accionables sin modificar archivos.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

TOKENS_PER_ACTIVE_SERVER = 600

# Coste real (tokens/turno) de servers perfilados; el resto usa el fallback genérico.
SERVER_TOKEN_ESTIMATES: dict[str, int] = {
    "playwright": 5082,
    "codegraphcontext": 3200,
    "engram": 2800,
}

PLAYWRIGHT_CLI_EQUIVALENT = (
    "node scripts/browser_check.mjs (inspección/flujo CDP 0-deps) / "
    "npx playwright test (solo suites E2E del proyecto)"
)

CLI_EQUIVALENTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("github",), "gh"),
    (("playwright",), PLAYWRIGHT_CLI_EQUIVALENT),
    (("postgres", "postgresql", "sqlite"), "CLI sql"),
    (("codegraph", "codegraphcontext"), "python scripts/suite.py map / rg"),
)

# Servidores opcionales: se reconocen y se reportan sin bloquear ni exigir su presencia.
OPTIONAL_SERVER_ROLES: dict[str, str] = {
    "engram": "memoria_episodica_opcional",
}

OPTIONAL_SERVER_NOTE = (
    "Servidor '{name}' ({scope}) es opcional (rol: memoria_episodica_opcional) y "
    "complementario a Codegraph/`python scripts/suite.py map`: project-suite funciona "
    "al 100% sin el y `docs/logs/log.md` (bitacora) sigue siendo la fuente de verdad "
    "versionada en Git. Si esta activo al arranque, aplica `x-project-suite: {{startup: off}}`."
)


def detect_cli_equivalent(server_name: str) -> str | None:
    """Retorna el equivalente CLI directo para un nombre de servidor MCP, si existe."""
    lowered = server_name.strip().lower()
    for patterns, cli_cmd in CLI_EQUIVALENTS:
        if any(pat in lowered for pat in patterns):
            return cli_cmd
    return None


def server_token_estimate(server_name: str) -> int:
    """Coste real si el server está perfilado (case-insensitive), fallback genérico si no."""
    lowered = server_name.strip().lower()
    if lowered in SERVER_TOKEN_ESTIMATES:
        return SERVER_TOKEN_ESTIMATES[lowered]
    for key, cost in SERVER_TOKEN_ESTIMATES.items():
        if key in lowered:
            return cost
    return TOKENS_PER_ACTIVE_SERVER


def _safe_read_json(path: Path) -> tuple[dict[str, Any] | None, str]:
    """Lee un archivo JSON de forma segura sin lanzar excepciones de E/S o parseo."""
    if not path.is_file():
        return None, "missing"
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return None, "unreadable_or_invalid"
    if not isinstance(data, dict):
        return None, "invalid_structure"
    return data, "ok"


def _extract_servers(data: dict[str, Any], preferred_key: str) -> dict[str, dict[str, Any]]:
    """Extrae el mapa de servidores MCP desde la clave principal o alternativa."""
    servers: dict[str, dict[str, Any]] = {}
    candidate = data.get(preferred_key)
    if not isinstance(candidate, dict):
        alt_key = "mcpServers" if preferred_key != "mcpServers" else "mcp"
        candidate = data.get(alt_key)
    if not isinstance(candidate, dict):
        return servers
    for name, cfg in candidate.items():
        if isinstance(name, str) and isinstance(cfg, dict):
            servers[name] = cfg
    return servers


def _classify_server(cfg: dict[str, Any]) -> tuple[bool, str | None]:
    """Determina si un servidor está activo al arranque o lazy/deshabilitado."""
    if cfg.get("enabled") is False:
        return False, "enabled: false"
    x_ps = cfg.get("x-project-suite")
    if isinstance(x_ps, dict) and str(x_ps.get("startup", "")).strip().lower() == "off":
        return False, "x-project-suite.startup: off"
    return True, None


def audit_mcp_configs(
    root: Path,
    global_mcp_path: Path | None = None,
    include_global: bool = False,
) -> dict[str, Any]:
    """Ejecuta la auditoría read-only de configuraciones MCP locales y globales."""
    resolved_root = Path(root).resolve()

    targets: list[tuple[Path, str, str]] = [
        (resolved_root / ".mcp.json", "mcpServers", "local"),
        (resolved_root / "opencode.json", "mcp", "local"),
    ]

    effective_global: Path | None = None
    if global_mcp_path is not None:
        effective_global = Path(global_mcp_path)
    elif include_global:
        effective_global = Path.home() / ".gemini" / "config" / "mcp_config.json"

    if effective_global is not None:
        targets.append((effective_global, "mcpServers", "global"))

    sources: list[dict[str, Any]] = []
    active_at_startup: list[dict[str, Any]] = []
    lazy_or_disabled: list[dict[str, Any]] = []
    cli_equivalents: list[dict[str, str]] = []
    recommendations: list[str] = []

    for path, preferred_key, scope in targets:
        data, status = _safe_read_json(path)
        if data is None:
            sources.append(
                {
                    "path": str(path),
                    "scope": scope,
                    "exists": path.is_file(),
                    "status": status,
                    "server_count": 0,
                }
            )
            continue

        servers = _extract_servers(data, preferred_key)
        sources.append(
            {
                "path": str(path),
                "scope": scope,
                "exists": True,
                "status": status,
                "server_count": len(servers),
            }
        )

        for name in sorted(servers):
            cfg = servers[name]
            is_active, reason = _classify_server(cfg)
            cli_eq = detect_cli_equivalent(name)
            role = next(
                (value for key, value in OPTIONAL_SERVER_ROLES.items() if key in name.lower()),
                None,
            )
            entry: dict[str, Any] = {
                "name": name,
                "source": str(path),
                "scope": scope,
                "cli_equivalent": cli_eq,
            }
            if role:
                entry["role"] = role
            if cli_eq:
                cli_equivalents.append(
                    {"server": name, "source": str(path), "cli": cli_eq}
                )

            if is_active:
                active_at_startup.append(entry)
                if role:
                    recommendations.append(
                        OPTIONAL_SERVER_NOTE.format(name=name, scope=scope)
                    )
                elif cli_eq:
                    recommendations.append(
                        f"Servidor '{name}' ({scope}) tiene equivalente CLI directo '{cli_eq}': "
                        f"considera `agy mcp disable {name}` o configurar `x-project-suite: {{startup: off}}`."
                    )
                else:
                    recommendations.append(
                        f"Servidor '{name}' ({scope}) carga al arranque (~{server_token_estimate(name)} tokens/turno): "
                        f"si no se usa siempre, aplica `agy mcp disable {name}` o `x-project-suite: {{startup: off}}`."
                    )
            else:
                entry["reason"] = reason
                lazy_or_disabled.append(entry)

    estimated_tokens_per_turn = sum(
        server_token_estimate(item["name"]) for item in active_at_startup
    )

    return {
        "root": str(resolved_root),
        "sources": sources,
        "active_at_startup": active_at_startup,
        "lazy_or_disabled": lazy_or_disabled,
        "cli_equivalents": cli_equivalents,
        "estimated_tokens_per_turn": estimated_tokens_per_turn,
        "recommendations": recommendations,
    }


def format_audit_report(report: dict[str, Any]) -> str:
    """Formatea el reporte de auditoría MCP para salida legible en terminal."""
    active = report["active_at_startup"]
    lazy = report["lazy_or_disabled"]
    tokens = report["estimated_tokens_per_turn"]
    recs = report["recommendations"]

    lines = [
        "=" * 64,
        " Auditoría de Servidores MCP — project-suite",
        "=" * 64,
        f" Raíz inspeccionada       : {report['root']}",
        f" Activos al arranque      : {len(active)}",
        f" Lazy / deshabilitados    : {len(lazy)}",
        f" Overhead estimado/turno  : ~{tokens} tokens",
        "-" * 64,
    ]

    if active:
        lines.append(" Activos al arranque:")
        for item in active:
            cli_note = f" [CLI: {item['cli_equivalent']}]" if item.get("cli_equivalent") else ""
            role_note = f" [rol: {item['role']}]" if item.get("role") else ""
            lines.append(f"   - {item['name']} ({item['scope']}){cli_note}{role_note}")
    else:
        lines.append(" Activos al arranque: ninguno")

    if lazy:
        lines.append(" Lazy o deshabilitados:")
        for item in lazy:
            lines.append(f"   - {item['name']} ({item['scope']}) [{item.get('reason')}]")

    if recs:
        lines.append("-" * 64)
        lines.append(" Recomendaciones:")
        for rec in recs:
            lines.append(f"   * {rec}")

    lines.append("=" * 64)
    return "\n".join(lines)


def build_argument_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos CLI para mcp_audit.py."""
    parser = argparse.ArgumentParser(
        prog="mcp_audit.py",
        description="Auditoría read-only de servidores MCP y overhead estimado por turno.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Ruta raíz del repositorio a inspeccionar (por defecto: directorio actual).",
    )
    parser.add_argument(
        "--global-mcp",
        type=Path,
        default=None,
        help="Ruta explícita a un archivo global mcp_config.json.",
    )
    parser.add_argument(
        "--include-global",
        action="store_true",
        help="Incluye ~/.gemini/config/mcp_config.json en la inspección.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emite el reporte completo en formato JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de mcp_audit.py."""
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    report = audit_mcp_configs(
        root=args.root,
        global_mcp_path=args.global_mcp,
        include_global=args.include_global,
    )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_audit_report(report))

    return 0


if __name__ == "__main__":
    sys.exit(main())
