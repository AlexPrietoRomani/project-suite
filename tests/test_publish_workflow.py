#!/usr/bin/env python3
"""Pruebas unitarias estructurales para el workflow `.github/workflows/publish-npm.yml`.

Valida en Python stdlib pura:
- Existencia y nombre canónico del workflow (`Publish to npm`).
- Triggers `push.tags` (`v*`) y `workflow_dispatch` con input `dry_run` sin duplicar `release`.
- Bloque `concurrency` y permisos de mínimo privilegio (`id-token: write` solo en `publish`).
- Job `verify` con gates de CI y validación de versión tag vs `package.json`.
- Job `publish` con `needs: verify`, Node 24, idempotencia vía `npm view`, soporte `dry_run`,
  Trusted Publishing OIDC nativo sin contaminar `.npmrc` y fallback con `NPM_TOKEN`.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "publish-npm.yml"


def _extract_top_section(content: str, section_name: str) -> str:
    """Extrae un bloque de primer nivel del YAML hasta el siguiente bloque de primer nivel."""
    pattern = re.compile(rf"^{re.escape(section_name)}:\s*\n(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", re.M | re.S)
    match = pattern.search(content)
    return match.group(1) if match else ""


def _extract_job_block(jobs_content: str, job_name: str) -> str:
    """Extrae el bloque de un job específico (indentado a 2 espacios) bajo `jobs:`."""
    pattern = re.compile(rf"^  {re.escape(job_name)}:\s*\n(.*?)(?=^  [A-Za-z0-9_-]+:|\Z)", re.M | re.S)
    match = pattern.search(jobs_content)
    return match.group(1) if match else ""


class TestPublishNpmWorkflow(unittest.TestCase):
    """Valida la estructura, seguridad e idempotencia de publish-npm.yml."""

    def setUp(self) -> None:
        self.assertTrue(
            WORKFLOW_PATH.is_file(),
            f"No existe el workflow en {WORKFLOW_PATH}",
        )
        self.content = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.jobs_section = _extract_top_section(self.content, "jobs")

    def test_workflow_name_and_triggers_no_duplicate_release(self) -> None:
        """Verifica nombre, trigger push tags v*, workflow_dispatch.dry_run y ausencia de release."""
        self.assertRegex(self.content, re.compile(r"^name:\s*Publish to npm\s*$", re.M))

        on_block = _extract_top_section(self.content, "on")
        self.assertTrue(on_block, "Falta el bloque 'on:'")
        self.assertIn("push:", on_block)
        self.assertIn("tags:", on_block)
        self.assertRegex(on_block, r"-\s*['\"]?v\*['\"]?")
        self.assertIn("workflow_dispatch:", on_block)
        self.assertIn("dry_run:", on_block)
        self.assertIn("type: boolean", on_block)
        self.assertIn("default: false", on_block)
        self.assertNotRegex(
            on_block,
            re.compile(r"^\s*release:\s*$", re.M),
            "No debe duplicar trigger 'release:' con push.tags",
        )

    def test_concurrency_and_least_privilege_permissions(self) -> None:
        """Verifica concurrency y permisos mínimos: contents: read global, id-token: write solo en publish."""
        conc_block = _extract_top_section(self.content, "concurrency")
        self.assertIn("group: publish-npm-${{ github.ref }}", conc_block)
        self.assertIn("cancel-in-progress: false", conc_block)

        top_perms = _extract_top_section(self.content, "permissions")
        self.assertIn("contents: read", top_perms)
        self.assertNotIn("id-token:", top_perms)

        verify_block = _extract_job_block(self.jobs_section, "verify")
        self.assertNotIn("id-token: write", verify_block)

        publish_block = _extract_job_block(self.jobs_section, "publish")
        self.assertIn("permissions:", publish_block)
        self.assertIn("contents: read", publish_block)
        self.assertIn("id-token: write", publish_block)

    def test_verify_job_gates_and_tag_version_check(self) -> None:
        """Verifica que verify corra los gates de CI en Python 3.11 + Node 24 y valide tag vs package.json."""
        verify_block = _extract_job_block(self.jobs_section, "verify")
        self.assertTrue(verify_block, "Falta el job 'verify'")
        self.assertIn("runs-on: ubuntu-latest", verify_block)
        self.assertIn('"3.11"', verify_block)
        self.assertIn('"24"', verify_block)

        required_gates = [
            "python scripts/validate_plugin.py --census",
            "python scripts/test_validate_plugin.py",
            "python scripts/test_tablero.py",
            "python scripts/render_arch_html.py --check",
            "python scripts/log_index.py templates/plantilla_log.md --check",
            "python -m unittest discover -s tests -v",
            "npm test",
        ]
        for gate in required_gates:
            self.assertIn(gate, verify_block, f"Falta gate obligatorio en verify: {gate}")

        self.assertIn("github.ref_type == 'tag'", verify_block)
        self.assertIn("${GITHUB_REF_NAME#v}", verify_block)
        self.assertIn("require('./package.json').version", verify_block)

    def test_publish_job_idempotency_dry_run_and_oidc_or_token(self) -> None:
        """Verifica needs: verify, idempotencia npm view, dry_run, OIDC limpio y NPM_TOKEN."""
        publish_block = _extract_job_block(self.jobs_section, "publish")
        self.assertTrue(publish_block, "Falta el job 'publish'")
        self.assertIn("needs: verify", publish_block)
        self.assertIn("runs-on: ubuntu-latest", publish_block)
        self.assertIn("actions/setup-node@v4", publish_block)
        self.assertIn('"24"', publish_block)
        self.assertNotIn("registry-url", publish_block, "No debe fijar registry-url para no contaminar .npmrc en OIDC")

        # Idempotencia con npm view y $GITHUB_OUTPUT
        self.assertIn("npm view", publish_block)
        self.assertIn("already_published=true", publish_block)
        self.assertIn("$GITHUB_OUTPUT", publish_block)
        self.assertIn("steps.npm_check.outputs.already_published != 'true'", publish_block)

        # Dry run, NPM_TOKEN y OIDC con --provenance --access public
        self.assertIn("inputs.dry_run", publish_block)
        self.assertIn("npm publish --dry-run", publish_block)
        self.assertIn("secrets.NPM_TOKEN", publish_block)
        self.assertIn("NODE_AUTH_TOKEN", publish_block)
        self.assertIn('npm config set //registry.npmjs.org/:_authToken "$NPM_TOKEN"', publish_block)
        self.assertIn("npm publish --provenance --access public", publish_block)


if __name__ == "__main__":
    unittest.main()
