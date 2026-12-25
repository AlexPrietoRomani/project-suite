"""Los comandos que las skills mandan correr funcionan tal como están escritos, y desde el repo del usuario."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import project_suite_mcp  # noqa: E402
import suite  # noqa: E402
from auditar_coherencia import audit_arch_coherence  # noqa: E402

TEXTOS = [p for c in ("skills", "commands") for p in (ROOT / c).rglob("*.md")]


def _correr(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class TestComandos(unittest.TestCase):
    def test_ningun_texto_junta_opciones_excluyentes_del_tablero(self) -> None:
        excluyentes = {"--next", "--validar-deps", "--complejidad", "--indice", "--verificar", "--sync", "--rutas"}
        for path in [*TEXTOS, ROOT / "docs/architecture/architecture.md"]:
            for orden in re.findall(r"tablero\.py ([^`\n]*)`", path.read_text(encoding="utf-8")):
                self.assertLess(len(excluyentes & set(orden.split())), 2, f"{path.name}: {orden}")

    def test_atribuir_rojos_siempre_lleva_test_cmd(self) -> None:
        for path in TEXTOS:
            for orden in re.findall(r"--atribuir-rojos[^`]*`", path.read_text(encoding="utf-8")):
                if "--base" in orden:
                    self.assertIn("--test-cmd", orden, path.name)

    def test_los_readme_solo_nombran_subcomandos_que_existen(self) -> None:
        validos = {*suite.SUBCOMMAND_SCRIPTS, "html", "status"}
        for nombre in ("README.md", "README-es.md"):
            fila = next(l for l in (ROOT / nombre).read_text(encoding="utf-8").splitlines()
                        if l.startswith("| `scripts/suite.py`"))
            self.assertLessEqual(set(re.findall(r"`([a-z-]+)`", fila)), validos, nombre)

    def test_el_argumento_no_se_repite_en_el_texto(self) -> None:
        for nombre in ("modo", "nueva-fase", "track"):
            texto = (ROOT / "commands" / f"{nombre}.md").read_text(encoding="utf-8")
            self.assertEqual(texto.count("$ARGUMENTS"), 1, nombre)


class TestDesdeElRepoDelUsuario(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)

    def test_suite_html_revisa_el_repo_y_no_el_plugin(self) -> None:
        (self.repo / "docs/db").mkdir(parents=True)
        (self.repo / "docs/db/diseno_db.md").write_text("# BD\n", encoding="utf-8")
        res = _correr(str(ROOT / "scripts/suite.py"), "html", "--check", cwd=self.repo)
        self.assertNotEqual(res.returncode, 0, res.stdout)

    def test_suite_status_ve_los_tableros_por_track(self) -> None:
        for track in ("web", "datos"):
            for base, archivo in (("plan", "plan_maestro.md"), ("task", "tareas.md")):
                (self.repo / "docs" / base / track).mkdir(parents=True)
                (self.repo / "docs" / base / track / archivo).write_text("# x\n", encoding="utf-8")
        res = _correr(str(ROOT / "scripts/suite.py"), "status", "--json", cwd=self.repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["tareas_md"]["exists"])

    def test_auditar_acepta_scripts_externos_declarados(self) -> None:
        (self.repo / "docs/architecture").mkdir(parents=True)
        (self.repo / "docs/architecture/architecture.md").write_text(
            "Usa scripts/ajeno.py, scripts/tablero.py y scripts/perdido.py\n", encoding="utf-8")
        (self.repo / ".project-suite").mkdir()
        (self.repo / ".project-suite/config.json").write_text(
            '{"scriptsExternos": ["scripts/ajeno.py"]}', encoding="utf-8")
        citados = [h["code_location"] for h in audit_arch_coherence(self.repo)
                   if h["category"] == "script_inexistente"]
        self.assertEqual(citados, ["scripts/perdido.py"])

    def test_ctx_graph_muestra_codigo_en_lenguajes_sin_linea_final(self) -> None:
        lineas = [f"linea {n}" for n in range(1, 31)]
        (self.repo / "a.ts").write_text("\n".join(lineas), encoding="utf-8")
        fila = {"kind": "function", "name": "f", "file_path": "a.ts", "line_start": 5, "line_end": 5}
        corto, _ = project_suite_mcp._format_graph_with_code(self.repo, [fila])
        completo, _ = project_suite_mcp._format_graph_with_code(self.repo, [fila], full=True)
        self.assertIn("16: linea 16", corto)
        self.assertNotIn("17: linea 17", corto)
        self.assertIn("30: linea 30", completo)


if __name__ == "__main__":
    unittest.main()
