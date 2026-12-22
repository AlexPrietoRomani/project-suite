#!/usr/bin/env python3
"""Pruebas unitarias y CLI para scripts/mcp_audit.py."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import mcp_audit  # noqa: E402


class TestMcpAudit(unittest.TestCase):
    """Pruebas unitarias y de simulación CLI para mcp_audit."""

    def test_clean_repo_zero_mcps(self) -> None:
        """Un repo limpio con .mcp.json y opencode.json vacíos reporta 0 activos y 0 tokens."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
            (repo / "opencode.json").write_text('{"mcp": {}}\n', encoding="utf-8")

            report = mcp_audit.audit_mcp_configs(repo)
            self.assertEqual(report["active_at_startup"], [])
            self.assertEqual(report["lazy_or_disabled"], [])
            self.assertEqual(report["estimated_tokens_per_turn"], 0)
            self.assertEqual(report["recommendations"], [])

    def test_active_vs_lazy_and_disabled_classification(self) -> None:
        """Clasifica correctamente servidores activos vs startup=off / enabled=false y estima tokens."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "github": {"command": "npx", "args": ["-y", "@mcp/github"]},
                            "context7": {
                                "command": "npx",
                                "x-project-suite": {"startup": "off"},
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            (repo / "opencode.json").write_text(
                json.dumps(
                    {
                        "mcp": {
                            "playwright": {"type": "local"},
                            "sqlite-local": {"type": "local", "enabled": False},
                        }
                    }
                ),
                encoding="utf-8",
            )

            report = mcp_audit.audit_mcp_configs(repo)
            active_names = [s["name"] for s in report["active_at_startup"]]
            lazy_names = [s["name"] for s in report["lazy_or_disabled"]]

            self.assertEqual(sorted(active_names), ["github", "playwright"])
            self.assertEqual(sorted(lazy_names), ["context7", "sqlite-local"])
            # github genérico (600) + playwright perfilado (5082)
            self.assertEqual(report["estimated_tokens_per_turn"], 600 + 5082)

    def test_missing_and_invalid_global_mcp_no_crash(self) -> None:
        """--global-mcp inexistente o con JSON inválido no debe lanzar excepciones."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            missing_global = repo / "no_existe_mcp_config.json"

            report_missing = mcp_audit.audit_mcp_configs(
                repo, global_mcp_path=missing_global
            )
            self.assertEqual(report_missing["estimated_tokens_per_turn"], 0)
            self.assertEqual(report_missing["sources"][-1]["status"], "missing")

            bad_json = repo / "corrupto.json"
            bad_json.write_text("{json invalido", encoding="utf-8")
            report_bad = mcp_audit.audit_mcp_configs(repo, global_mcp_path=bad_json)
            self.assertEqual(report_bad["estimated_tokens_per_turn"], 0)
            self.assertEqual(
                report_bad["sources"][-1]["status"], "unreadable_or_invalid"
            )

    def test_cli_equivalents_and_recommendations(self) -> None:
        """Detecta equivalentes CLI (github, playwright, postgres, sqlite, codegraph) y emite recomendaciones."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "github": {"command": "gh-mcp"},
                            "playwright": {"command": "pw-mcp"},
                            "postgres-db": {"command": "pg-mcp"},
                            "sqlite-app": {"command": "sq-mcp"},
                            "codegraphcontext": {"command": "uvx"},
                        }
                    }
                ),
                encoding="utf-8",
            )

            report = mcp_audit.audit_mcp_configs(repo)
            eq_map = {item["server"]: item["cli"] for item in report["cli_equivalents"]}
            self.assertEqual(eq_map["github"], "gh")
            self.assertIn("node scripts/browser_check.mjs", eq_map["playwright"])
            self.assertIn("inspección/flujo CDP 0-deps", eq_map["playwright"])
            self.assertIn("npx playwright test", eq_map["playwright"])
            self.assertIn("solo suites E2E del proyecto", eq_map["playwright"])
            self.assertEqual(eq_map["postgres-db"], "CLI sql")
            self.assertEqual(eq_map["sqlite-app"], "CLI sql")
            self.assertEqual(
                eq_map["codegraphcontext"], "python scripts/suite.py map / rg"
            )
            # playwright 5082 + codegraphcontext 3200 + 3 genéricos a 600
            self.assertEqual(
                report["estimated_tokens_per_turn"], 5082 + 3200 + 3 * 600
            )

            recs_text = "\n".join(report["recommendations"])
            self.assertIn("agy mcp disable github", recs_text)
            self.assertIn("x-project-suite: {startup: off}", recs_text)
            self.assertIn("python scripts/suite.py map", recs_text)

    def test_engram_recognized_as_optional_episodic_memory(self) -> None:
        """Reconoce engram con rol memoria_episodica_opcional y lo reporta junto a la bitacora."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "engram": {"command": "uvx", "args": ["engram", "mcp"]},
                            "engram-lazy": {
                                "command": "uvx",
                                "x-project-suite": {"startup": "off"},
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            report = mcp_audit.audit_mcp_configs(repo)
            active = {s["name"]: s for s in report["active_at_startup"]}
            lazy = {s["name"]: s for s in report["lazy_or_disabled"]}

            self.assertEqual(active["engram"]["role"], "memoria_episodica_opcional")
            self.assertEqual(
                lazy["engram-lazy"]["role"], "memoria_episodica_opcional"
            )
            recs_text = "\n".join(report["recommendations"])
            self.assertIn("opcional", recs_text)
            self.assertIn("memoria global", recs_text)
            self.assertNotIn("docs/logs/log.md", recs_text)
            self.assertIn("startup: off", recs_text)
            # Solo 'engram' está activo: coste perfilado 2800, 'engram-lazy' no suma.
            self.assertEqual(report["estimated_tokens_per_turn"], 2800)

    def test_server_token_estimates_real_costs(self) -> None:
        """Costes reales perfilados (case-insensitive) y fallback genérico de 600."""
        self.assertEqual(
            mcp_audit.SERVER_TOKEN_ESTIMATES,
            {"playwright": 5082, "codegraphcontext": 3200, "engram": 2800},
        )
        self.assertEqual(mcp_audit.TOKENS_PER_ACTIVE_SERVER, 600)
        self.assertEqual(mcp_audit.server_token_estimate("playwright"), 5082)
        self.assertEqual(mcp_audit.server_token_estimate("Playwright"), 5082)
        self.assertEqual(mcp_audit.server_token_estimate("PLAYWRIGHT"), 5082)
        self.assertEqual(mcp_audit.server_token_estimate("codegraphcontext"), 3200)
        self.assertEqual(mcp_audit.server_token_estimate("engram"), 2800)
        self.assertEqual(mcp_audit.server_token_estimate("github"), 600)
        self.assertEqual(mcp_audit.server_token_estimate("cualquiera"), 600)

        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "Playwright": {"command": "pw-mcp"},
                            "github": {"command": "gh-mcp"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            report = mcp_audit.audit_mcp_configs(repo)
            self.assertEqual(report["estimated_tokens_per_turn"], 5082 + 600)
            recs_text = "\n".join(report["recommendations"])
            self.assertIn("node scripts/browser_check.mjs", recs_text)
            self.assertIn("npx playwright test", recs_text)

    def test_cli_json_flag_subprocess(self) -> None:
        """Verifica la ejecución CLI con --root, --global-mcp y --json."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            (repo / ".mcp.json").write_text(
                json.dumps({"mcpServers": {"github": {"command": "gh-mcp"}}}),
                encoding="utf-8",
            )
            missing_global = repo / "missing_global.json"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "mcp_audit.py"),
                    "--root",
                    str(repo),
                    "--global-mcp",
                    str(missing_global),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(len(payload["active_at_startup"]), 1)
            self.assertEqual(payload["estimated_tokens_per_turn"], 600)
            self.assertEqual(payload["cli_equivalents"][0]["cli"], "gh")


if __name__ == "__main__":
    unittest.main()
