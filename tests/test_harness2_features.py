#!/usr/bin/env python3
"""Pruebas unitarias y de simulacion de usuario para las caracteristicas Harness2.

Cubre el validador de superficie (SurfaceSpec, presupuesto always-on, censo,
compilacion Python y referencias cruzadas a scripts) y la biblioteca de
experiencias transferibles (log_index.py, parseo de Cues, indice y busqueda).
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts.log_index import (
    CUE_INDEX_END,
    CUE_INDEX_START,
    parse_log_incidents,
    query_incidents,
    render_cue_index_block,
    update_log_index,
)
from scripts.validate_plugin import (
    ROOT,
    SURFACE_SPEC,
    check_always_on_budget,
    check_python_compiles,
    check_script_references,
    collect_surface_census,
    frontmatter,
    validate_plugin,
)


class TestSurfaceValidatorAndCensus(unittest.TestCase):
    """Pruebas unitarias para SurfaceSpec, censo de superficie y validacion de scripts."""

    def test_collect_surface_census_structure(self) -> None:
        """Verifica que collect_surface_census devuelva todas las metricas cuantitativas enteras."""
        census = collect_surface_census(ROOT)
        expected_keys = {
            "always_on_chars",
            "skills_listing_chars",
            "skills",
            "commands",
            "scripts",
            "hooks",
            "templates",
        }
        self.assertEqual(set(census.keys()), expected_keys)
        for key in expected_keys:
            self.assertIsInstance(census[key], int)
            self.assertGreaterEqual(census[key], 0)

        # Verificar valores minimos realistas del repositorio
        self.assertGreater(census["always_on_chars"], 1000)
        self.assertLessEqual(census["always_on_chars"], SURFACE_SPEC["always_on_max"])
        self.assertGreater(census["skills_listing_chars"], 1000)
        self.assertLessEqual(census["skills_listing_chars"], SURFACE_SPEC["skills_listing_max"])
        self.assertEqual(census["skills"], 25)
        self.assertGreaterEqual(census["scripts"], 5)
        self.assertEqual(census["templates"], 7)

    def test_always_on_budget_clean_repo(self) -> None:
        """Verifica que el repositorio real cumpla con todos los presupuestos de caracteres."""
        errs = check_always_on_budget(ROOT)
        self.assertEqual(errs, [], f"Presupuesto de superficie excedido en repo limpio: {errs}")

    def test_always_on_budget_exceeded_single_file(self) -> None:
        """Comprueba que se reporte error cuando un unico archivo supera max_file_chars."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            # Replicar estructura minima
            (tmp_root / "templates" / "generated").mkdir(parents=True)
            (tmp_root / "hooks").mkdir()
            (tmp_root / "skills").mkdir()

            for f in SURFACE_SPEC["always_on_files"]:
                p = tmp_root / f
                p.write_text("ok", encoding="utf-8")

            # Inflar AGENTS.md
            (tmp_root / "AGENTS.md").write_text("X" * (SURFACE_SPEC["max_file_chars"] + 50), encoding="utf-8")
            errs = check_always_on_budget(tmp_root)
            self.assertTrue(any("always-on file is" in e and "AGENTS.md" in e for e in errs))

    def test_always_on_budget_exceeded_total_surface(self) -> None:
        """Comprueba que se reporte error cuando la suma total supera always_on_max."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            (tmp_root / "templates" / "generated").mkdir(parents=True)
            (tmp_root / "hooks").mkdir()
            (tmp_root / "skills").mkdir()

            # Cada archivo dentro del limite individual (5000 < 6000), pero 4 * 5000 = 20000 > 16000
            for f in SURFACE_SPEC["always_on_files"]:
                p = tmp_root / f
                p.write_text("A" * 5000, encoding="utf-8")

            errs = check_always_on_budget(tmp_root)
            self.assertTrue(any("always-on surface is" in e for e in errs))

    def test_python_compiles_clean_and_broken(self) -> None:
        """Verifica que check_python_compiles valide sintaxis correcta y atrape errores sintacticos."""
        errs_clean = check_python_compiles(ROOT)
        self.assertEqual(errs_clean, [])

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            scripts_dir = tmp_root / "scripts"
            scripts_dir.mkdir()
            bad_file = scripts_dir / "syntax_error.py"
            bad_file.write_text("def invalid_syntax(:\n    pass\n", encoding="utf-8")

            errs_bad = check_python_compiles(tmp_root)
            self.assertEqual(len(errs_bad), 1)
            self.assertIn("python syntax error", errs_bad[0])
            self.assertIn("syntax_error.py", errs_bad[0])

    def test_script_references_clean_and_missing(self) -> None:
        """Verifica que check_script_references detecte referencias rotas a scripts/*.py."""
        errs_clean = check_script_references(ROOT)
        self.assertEqual(errs_clean, [])

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            (tmp_root / "commands").mkdir()
            (tmp_root / "scripts").mkdir()

            cmd = tmp_root / "commands" / "test_cmd.md"
            cmd.write_text("Ejecuta python scripts/unexistent_script.py para correr.", encoding="utf-8")

            errs_bad = check_script_references(tmp_root)
            self.assertTrue(any("references missing script scripts/unexistent_script.py" in e for e in errs_bad))


class TestLogIndexAndCuesLibrary(unittest.TestCase):
    """Pruebas unitarias para parseo, renderizado y consulta de Cues en log.md."""

    SYNTHETIC_LOG = """# Bitácora de Incidencias — Proyecto Sintético

<!-- indice-cues:inicio -->
<!-- indice-cues:fin -->

---

## [Plantilla Vacía - Copiar para Nuevas Entradas]

## AAAA-MM-DD — Plantilla Placeholder — Sin Componente

### 1. Síntoma Observado / Reporte
No debe parsearse.

---

## 2026-08-15 — Caída de conexión WebSocket por timeout — Gateway / WebSocket

### 1. Síntoma Observado / Reporte
*   **Qué falló:** Conexiones cerradas abruptamente a los 60 segundos de inactividad.
*   **Entorno:** Producción

### 2. Hipótesis de Diagnóstico
1. Hipótesis 1...

### 3. Causa Raíz
El reverse proxy cortaba conexiones TCP inactivas tras 60s sin paquetes keepalive.

### 4. Resolución e Implementación
Se configuró heartbeat ping/pong a nivel de protocolo cada 25s.

### 5. Verificación y Mediciones
Cero desconexiones en pruebas de 24 horas continuas.

### 6. Lecciones Aprendidas (Retroalimentación)
*   **Cue (Señal de disparo):** Conexiones WebSocket colgadas o desconectadas exactamente al minuto
*   **Dominio:** Gateway / Redes
*   **Tipo de ajuste:** INV
*   **Confianza:** alta
*   **Lección accionable:** Implementar siempre latido ping/pong bidireccional a intervalo menor que el timeout del proxy
*   **Evidencia:** Conexiones estables >24h sin reconexiones forzadas

---

## 2026-07-20 — Regresión en cálculo de recargos — Facturación

### 1. Síntoma Observado / Reporte
Descuentos negativos aplicados a órdenes corporativas.

### 6. Lecciones Aprendidas (Retroalimentación)
*   **Cue (Señal de disparo):** Importes finales inconsistentes con promociones combinadas
*   **Dominio:** Billing / Reglas de Negocio
*   **Tipo de ajuste:** DOM
*   **Confianza:** media
*   **Lección accionable:** Validar invariante de que el descuento nunca exceda el total antes de aplicar impuestos
"""

    def test_parse_log_incidents_structured(self) -> None:
        """Verifica que parse_log_incidents ignore plantillas y extraiga campos estructurados."""
        incidents = parse_log_incidents(self.SYNTHETIC_LOG)
        self.assertEqual(len(incidents), 2)

        # Primer incidente (cronologico mas reciente)
        inc1 = incidents[0]
        self.assertEqual(inc1["date"], "2026-08-15")
        self.assertEqual(inc1["title"], "Caída de conexión WebSocket por timeout")
        self.assertEqual(inc1["domain"], "Gateway / Redes")
        self.assertEqual(inc1["kind"], "INV")
        self.assertEqual(inc1["confidence"], "alta")
        self.assertIn("WebSocket colgadas", inc1["cue"])
        self.assertIn("latido ping/pong", inc1["lesson"])
        self.assertIn("Conexiones cerradas abruptamente", inc1["symptom"])

        # Segundo incidente
        inc2 = incidents[1]
        self.assertEqual(inc2["date"], "2026-07-20")
        self.assertEqual(inc2["kind"], "DOM")
        self.assertEqual(inc2["confidence"], "media")
        self.assertEqual(inc2["domain"], "Billing / Reglas de Negocio")

    def test_parse_log_incidents_middle_dot(self) -> None:
        """Reconoce «fecha · producto — título» y «fecha · título»."""
        incidents = parse_log_incidents("## 2026-01-15 · Alfa — Falla de cola\n\nUno\n\n## 2026-01-16 · Sin producto\n\nDos\n")
        self.assertEqual([i["title"] for i in incidents], ["Falla de cola", "Sin producto"])

    def test_render_cue_index_block_and_pipe_escaping(self) -> None:
        """Verifica que el bloque renderizado contenga marcadores y escape correctamente barras verticales."""
        incidents = [
            {
                "date": "2026-09-01",
                "title": "Error con tubería | en título",
                "components": "DB",
                "cue": "Uso de | en cue",
                "domain": "DB | Storage",
                "kind": "INV",
                "confidence": "alta",
                "lesson": "No romper la tabla | con pipes",
                "evidence": "Evidencia limpia",
            }
        ]
        block = render_cue_index_block(incidents)
        self.assertTrue(block.startswith(CUE_INDEX_START))
        self.assertTrue(block.endswith(CUE_INDEX_END))
        self.assertIn("\\|", block)
        self.assertIn("2026-09-01", block)
        self.assertIn("DB \\| Storage", block)

    def test_update_log_index_in_place_and_check(self) -> None:
        """Verifica la insercion y comprobacion de drift en un archivo log temporal."""
        with tempfile.NamedTemporaryFile("w+", encoding="utf-8", delete=False) as tf:
            tf.write(self.SYNTHETIC_LOG)
            tmp_path = Path(tf.name)

        try:
            # En el primer paso debe actualizar el bloque
            ok = update_log_index(tmp_path, check_only=False)
            self.assertTrue(ok)

            # Tras actualizar, check_only debe ser True
            self.assertTrue(update_log_index(tmp_path, check_only=True))

            # Si modificamos un cue en el cuerpo del incidente, check_only debe detectar drift (False)
            content = tmp_path.read_text(encoding="utf-8")
            drifted = content.replace(
                "*   **Cue (Señal de disparo):** Conexiones WebSocket colgadas",
                "*   **Cue (Señal de disparo):** Conexiones WebSocket modificadas",
            )
            tmp_path.write_text(drifted, encoding="utf-8")
            self.assertFalse(update_log_index(tmp_path, check_only=True))

            # Re-actualizar y volver a pasar check
            self.assertTrue(update_log_index(tmp_path, check_only=False))
            self.assertTrue(update_log_index(tmp_path, check_only=True))
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_query_incidents_filtering(self) -> None:
        """Verifica que query_incidents busque de forma insensible a mayusculas/minusculas."""
        incidents = parse_log_incidents(self.SYNTHETIC_LOG)

        res_ws = query_incidents(incidents, "websocket")
        self.assertEqual(len(res_ws), 1)
        self.assertEqual(res_ws[0]["date"], "2026-08-15")

        res_inv = query_incidents(incidents, "descuento")
        self.assertEqual(len(res_inv), 1)
        self.assertEqual(res_inv[0]["date"], "2026-07-20")

        res_none = query_incidents(incidents, "inexistente_termino_xyz")
        self.assertEqual(len(res_none), 0)

    def test_plantilla_log_dogfooding_check(self) -> None:
        """Verifica que templates/plantilla_log.md pase update_log_index --check de fabrica."""
        tmpl = ROOT / "templates" / "plantilla_log.md"
        self.assertTrue(tmpl.exists())
        self.assertTrue(
            update_log_index(tmpl, check_only=True),
            "templates/plantilla_log.md no tiene su indice de cues sincronizado",
        )


class TestOpenCodePluginFiles(unittest.TestCase):
    """Pruebas de integridad de los archivos plugin de OpenCode (contrato dual v1/v2)."""

    PLUGIN_FILES = ("project-suite.mjs", "index.js", "project-suite-frontmatter.cjs")

    def test_validate_plugin_mandates_opencode_plugin_files(self) -> None:
        """Verifica que validate_plugin() valide los 3 archivos de .opencode/plugins/ y falle si falta alguno."""
        clean_errs = [e for e in validate_plugin() if ".opencode/plugins/" in e]
        self.assertEqual(clean_errs, [], f"Repo limpio con errores de plugins OpenCode: {clean_errs}")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir) / "copy"
            shutil.copytree(
                ROOT,
                tmp_root,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules", "*.pyc"),
            )

            # Copia completa: ningun error sobre .opencode/plugins/
            errs = validate_plugin(tmp_root)
            self.assertEqual(
                [e for e in errs if ".opencode/plugins/" in e],
                [],
                f"Copia completa debe pasar la validacion de plugins: {errs}",
            )

            plugins_dir = tmp_root / ".opencode" / "plugins"
            for name in self.PLUGIN_FILES:
                target = plugins_dir / name
                target.unlink()
                errs = validate_plugin(tmp_root)
                self.assertTrue(
                    any(e.startswith(f"missing .opencode/plugins/{name}") for e in errs),
                    f"Debe reportar el archivo faltante {name}; errores: {errs}",
                )
                # Restaurar para las siguientes iteraciones
                shutil.copy2(ROOT / ".opencode" / "plugins" / name, target)


class TestCliAndHarnessIntegration(unittest.TestCase):
    """Pruebas de simulacion de usuario y ejecucion de comandos CLI."""

    def test_validate_plugin_checks_antigravity_hooks(self) -> None:
        """El hooks.json de la raíz (Antigravity) también debe apuntar a scripts que existen."""
        self.assertEqual([e for e in validate_plugin() if e.startswith("hooks.json")], [])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "hooks.json").write_text(
                '{"x": {"Stop": [{"command": "node ./hooks/no-existe.js"}]}}', encoding="utf-8")
            self.assertTrue([e for e in validate_plugin(Path(tmp)) if "no-existe.js" in e])

    def test_cli_validate_plugin_census(self) -> None:
        """Simula la invocacion CLI de python scripts/validate_plugin.py --census."""
        res = subprocess.run(
            [sys.executable, "scripts/validate_plugin.py", "--census"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"Error en CLI --census:\n{res.stderr}")
        data = json.loads(res.stdout)
        self.assertIn("always_on_chars", data)
        self.assertIn("skills", data)
        self.assertEqual(data["skills"], 25)

    def test_cli_log_index_check_and_query(self) -> None:
        """Simula la invocacion CLI de python scripts/log_index.py con flags --check y --query."""
        tmpl = "templates/plantilla_log.md"
        res_chk = subprocess.run(
            [sys.executable, "scripts/log_index.py", tmpl, "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_chk.returncode, 0, f"Fallo log_index.py --check:\n{res_chk.stderr}")
        self.assertIn("cue index is up to date", res_chk.stdout)

        res_q = subprocess.run(
            [sys.executable, "scripts/log_index.py", tmpl, "--query", "Deadlock"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_q.returncode, 0)
        self.assertIn("Error de concurrencia", res_q.stdout)

    def test_skills_and_standards_harness_integration(self) -> None:
        """Verifica que las skills clave y reglas contengan las referencias a Harness2."""
        bitacora_skill = (ROOT / "skills" / "bitacora" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("scripts/memory_store.py", bitacora_skill)
        self.assertIn("Cue (Señal de disparo)", bitacora_skill)
        self.assertIn("Tipo de ajuste", bitacora_skill)

        construir_skill = (ROOT / "skills" / "construir" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Clasificación `DOM` vs `INV`", construir_skill)

        verificar_dod_skill = (ROOT / "skills" / "verificar-dod" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("python scripts/log_index.py --check", verificar_dod_skill)


class TestFase11Features(unittest.TestCase):
    """Pruebas unitarias para las características de la Fase 11 (orquestación 3 niveles, auditoría en frío y Codex)."""

    def test_orquestacion_3_niveles_reference_exists_and_documents_concepts(self) -> None:
        """Verifica que orquestacion-3-niveles.md exista y documente roles, presets, topologías y configuración."""
        ref_path = ROOT / "skills" / "construir" / "references" / "orquestacion-3-niveles.md"
        self.assertTrue(ref_path.exists(), f"Falta {ref_path}")
        content = ref_path.read_text(encoding="utf-8")

        # 3 Niveles
        self.assertIn("Orquestador", content)
        self.assertIn("Especialista", content)
        self.assertIn("Ejecutor", content)

        # Presets por agente
        for agent in ("claude", "codex", "antigravity", "opencode"):
            self.assertIn(agent, content.lower())

        # Topologías y configuración
        self.assertIn("single-agent", content)
        self.assertIn("multi-agent-orca", content)
        self.assertIn("multi-agent-bridge", content)
        self.assertIn(".project-suite/orchestration.json", content)

    def test_auditoria_en_frio_reference_and_links(self) -> None:
        """Verifica que auditoria-en-frio.md exista, documente las 3 lentes y triage, y esté referenciado en skills/comandos."""
        ref_path = ROOT / "skills" / "especificar" / "references" / "auditoria-en-frio.md"
        self.assertTrue(ref_path.exists(), f"Falta {ref_path}")
        content = ref_path.read_text(encoding="utf-8")

        # 3 Lentes
        self.assertIn("zoom-out", content)
        self.assertIn("comprehension", content)
        self.assertIn("design-critic", content)

        # Matriz de triage
        self.assertIn("fix-now", content)
        self.assertIn("fix-in-fase", content)
        self.assertIn("descartar", content)

        # Referencias cruzadas en skills y comandos
        especificar_text = (ROOT / "skills" / "especificar" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("auditoria-en-frio.md", especificar_text)

        planificar_text = (ROOT / "skills" / "planificar" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("auditoria-en-frio.md", planificar_text)

        nueva_fase_text = (ROOT / "commands" / "nueva-fase.md").read_text(encoding="utf-8")
        self.assertIn("auditoria-en-frio.md", nueva_fase_text)

        review_text = (ROOT / "commands" / "review.md").read_text(encoding="utf-8")
        self.assertIn("auditoria-en-frio.md", review_text)

    def test_codex_manifests_exist_and_version_synced(self) -> None:
        """Verifica que los manifiestos de Codex existan y estén sincronizados en la versión 1.21.1."""
        claude_path = ROOT / ".claude-plugin" / "plugin.json"
        codex_path = ROOT / ".codex-plugin" / "plugin.json"
        market_path = ROOT / ".agents" / "plugins" / "marketplace.json"

        self.assertTrue(claude_path.exists(), "Falta .claude-plugin/plugin.json")
        self.assertTrue(codex_path.exists(), "Falta .codex-plugin/plugin.json")
        self.assertTrue(market_path.exists(), "Falta .agents/plugins/marketplace.json")

        claude_data = json.loads(claude_path.read_text(encoding="utf-8"))
        codex_data = json.loads(codex_path.read_text(encoding="utf-8"))
        market_data = json.loads(market_path.read_text(encoding="utf-8"))

        self.assertEqual(claude_data.get("version"), "1.21.1")
        self.assertEqual(codex_data.get("version"), "1.21.1")
        self.assertEqual(codex_data.get("version"), claude_data.get("version"))
        self.assertEqual(codex_data.get("skills"), "./skills/")
        self.assertEqual(codex_data.get("commands"), "./commands/")

        ps_plugins = [p for p in market_data.get("plugins", []) if p.get("name") == "project-suite"]
        self.assertEqual(len(ps_plugins), 1, "Debe existir project-suite en marketplace.json")
        self.assertEqual(ps_plugins[0].get("version"), "1.21.1")

    def test_validate_plugin_detects_duplicate_opencode_plugin(self) -> None:
        """Verifica que validate_plugin() detecte error si opencode.json declara redundante project-suite.mjs."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir) / "copy"
            shutil.copytree(
                ROOT,
                tmp_root,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules", "*.pyc"),
            )

            # Verificar que la copia limpia no reporte error de duplicado en opencode.json
            clean_errs = [e for e in validate_plugin(tmp_root) if "opencode.json:" in e]
            self.assertEqual(clean_errs, [])

            # Inyectar la entrada duplicada en opencode.json
            opencode_json_path = tmp_root / "opencode.json"
            cfg = json.loads(opencode_json_path.read_text(encoding="utf-8"))
            cfg["plugin"] = ["./.opencode/plugins/project-suite.mjs"]
            opencode_json_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            # Ahora validate_plugin() debe detectar el error de duplicidad
            errs = validate_plugin(tmp_root)
            self.assertTrue(
                any("redundantly declares ./.opencode/plugins/project-suite.mjs" in e for e in errs),
                f"validate_plugin() debe detectar entrada de plugin duplicada: {errs}",
            )


class TestFase12DocsAndGovernance(unittest.TestCase):
    """Pruebas estructurales para gobernanza de Verificación Activa, TDD opcional y plantilla de tareas."""

    def test_verificacion_activa_cero_confianza_ciega_in_construir(self) -> None:
        """Verifica que orquestacion-3-niveles.md y construir/SKILL.md documenten Cero Confianza Ciega."""
        orq_ref = (
            ROOT / "skills" / "construir" / "references" / "orquestacion-3-niveles.md"
        ).read_text(encoding="utf-8")
        self.assertIn("Verificación Activa", orq_ref)
        self.assertIn("Cero Confianza Ciega", orq_ref)
        self.assertIn("git diff --stat", orq_ref)
        self.assertIn("verificar_dod.py", orq_ref)
        self.assertIn("tablero.py --verificar", orq_ref)
        self.assertIn("Auditoría en Frío", orq_ref)

        construir_skill = (ROOT / "skills" / "construir" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Verificación Activa", construir_skill)
        self.assertIn("Cero Confianza Ciega", construir_skill)
        self.assertIn("tablero.py --validar-deps", construir_skill)

    def test_encargos_llevan_fuentes_originales(self) -> None:
        """Verifica que cada encargo exija las fuentes y que la entrega las reporte."""
        construir = ROOT / "skills" / "construir"
        ref = (construir / "references" / "orquestacion-3-niveles.md").read_text(encoding="utf-8")
        entrega = (construir / "references" / "plantilla-entrega.md").read_text(encoding="utf-8")
        orquestador = (ROOT / "skills" / "orquestador" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("### Fuentes en cada encargo", ref)
        self.assertIn("Fuentes en cada encargo", (construir / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("**Fuentes originales:**", orquestador)
        self.assertIn("**Fuentes leídas:**", entrega)
        self.assertIn("**Diferencias con el encargo:**", entrega)

    def test_auditoria_en_frio_obligatoria(self) -> None:
        """Verifica que auditoria-en-frio.md y reglas always-on exijan obligatoriedad."""
        frio_ref = (
            ROOT / "skills" / "especificar" / "references" / "auditoria-en-frio.md"
        ).read_text(encoding="utf-8")
        self.assertIn("regla obligatoria", frio_ref)
        self.assertIn("/nueva-fase", frio_ref)
        self.assertIn("planificar", frio_ref)
        self.assertIn("especificar", frio_ref)

        for rel in ("AGENTS.md", "CLAUDE.md", "templates/generated/rules-body.tmpl.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("Cero Confianza Ciega", txt, f"Falta Cero Confianza Ciega en {rel}")
            self.assertIn("Auditoría en Frío", txt, f"Falta Auditoría en Frío en {rel}")

    def test_tdd_gate_documented_in_testear_and_verificar_dod(self) -> None:
        """Verifica que testear y verificar-dod documenten --record-red y --tdd."""
        for skill_name in ("testear", "verificar-dod"):
            content = (ROOT / "skills" / skill_name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("--record-red", content, f"Falta --record-red en {skill_name}/SKILL.md")
            self.assertIn("--tdd", content, f"Falta --tdd en {skill_name}/SKILL.md")

    def test_plantilla_tareas_conventions(self) -> None:
        """Verifica que templates/plantilla_tareas.md documente [!], [-], Depende de y Notas de ejecución."""
        tmpl = (ROOT / "templates" / "plantilla_tareas.md").read_text(encoding="utf-8")
        self.assertIn("[!]", tmpl)
        self.assertIn("[-]", tmpl)
        self.assertIn("- **Depende de:**", tmpl)
        self.assertIn("- **Notas de ejecución:**", tmpl)


class TestFase14HigieneTokensYMcpV2(unittest.TestCase):
    """Pruebas estructurales de higiene documental, compactación de tokens y política MCP v2."""

    def test_caveman_boundaries_and_no_generic_autotrigger(self) -> None:
        """Verifica que caveman excluya docs/*.md y docstrings, y no tenga auto-trigger genérico."""
        caveman = (ROOT / "skills" / "caveman" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("Also auto-triggers when token efficiency is requested", caveman)
        self.assertIn("docs/*.md", caveman)
        self.assertIn("comments/docstrings", caveman)
        self.assertIn("write normal", caveman)

    def test_commands_count_and_help_agents_synced(self) -> None:
        """Verifica que AGENTS.md, commands/help.md y package.json reflejen los 8 comandos (/fase, /track)."""
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        help_md = (ROOT / "commands" / "help.md").read_text(encoding="utf-8")
        pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))

        self.assertIn("8 commands", agents)
        self.assertIn("/fase", agents)
        self.assertIn("/track", agents)
        self.assertIn("orquestacion", agents)

        self.assertIn("Comandos (8)", help_md)
        self.assertIn("/fase", help_md)
        self.assertIn("/track", help_md)
        self.assertIn("orquestacion", help_md)

        self.assertIn("8 commands", pkg.get("description", ""))

    def test_webapp_reference_extracted_and_skills_listing_compact(self) -> None:
        """Verifica la referencia extraída de webapp-standards y skills_listing_chars < 5500."""
        ref_path = ROOT / "skills" / "webapp-standards" / "references" / "estructura-y-deploy.md"
        self.assertTrue(ref_path.exists(), f"Falta {ref_path}")
        ref_text = ref_path.read_text(encoding="utf-8")
        self.assertIn("tests/", ref_text)
        self.assertNotIn("test/", ref_text)

        webapp_skill = (ROOT / "skills" / "webapp-standards" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("estructura-y-deploy.md", webapp_skill)
        self.assertNotIn("test/", webapp_skill)

        heavies = (
            "caveman",
            "pull-request",
            "auditar-coherencia",
            "webapp-standards",
            "construir",
            "visualizar-datos",
            "generar-diagramas",
            "testear",
            "verificar-dod",
        )
        for name in heavies:
            fm = frontmatter(ROOT / "skills" / name / "SKILL.md")
            self.assertIsNotNone(fm)
            desc = fm.get("description", "")
            self.assertLessEqual(len(desc), 200, f"{name} description excede 200 chars ({len(desc)})")

        census = collect_surface_census(ROOT)
        self.assertLess(census["skills_listing_chars"], 5500)

    def test_mcp_v2_policy_in_init_command(self) -> None:
        """Verifica que commands/init.md documente CLI primero y startup off bajo demanda."""
        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        self.assertIn("CLI/Script primero", init_md)
        self.assertIn('"startup":"off"', init_md)
        self.assertIn('"enabled":false', init_md)
        self.assertIn("Tool Search", init_md)

    def test_surface_spec_strict_compliance(self) -> None:
        """Verifica cumplimiento estricto de SURFACE_SPEC (<6000 por archivo, <16000 total)."""
        errs = check_always_on_budget(ROOT)
        self.assertEqual(errs, [], f"SURFACE_SPEC violado: {errs}")
        census = collect_surface_census(ROOT)
        self.assertLess(census["always_on_chars"], SURFACE_SPEC["always_on_max"])
        for rel in SURFACE_SPEC["always_on_files"]:
            n = len((ROOT / rel).read_text(encoding="utf-8"))
            self.assertLess(n, SURFACE_SPEC["max_file_chars"], f"{rel} excede 6000 chars: {n}")


class TestFase15HardeningOperativo(unittest.TestCase):
    """Pruebas estructurales para el hardening operativo de Fase 15 (v1.9.2)."""

    def test_semantic_commit_uses_safe_file_or_heredoc(self) -> None:
        """Verifica que semantic-commit/SKILL.md exija -F / <<'EOF' y advierta sobre backticks."""
        sc = (ROOT / "skills" / "semantic-commit" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("git commit -F - <<'EOF'", sc)
        self.assertIn("git commit -F <tmp>", sc)
        self.assertIn("backticks", sc)

    def test_pull_request_safe_merge_and_stacked_prs_guard(self) -> None:
        """Verifica que pull-request/SKILL.md no use --delete-branch por defecto y exija MERGED + gh pr list --base."""
        pr = (ROOT / "skills" / "pull-request" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("--merge --delete-branch", pr)
        self.assertIn("gh pr merge <url-o-numero> --merge", pr)
        self.assertIn("MERGED", pr)
        self.assertIn("gh pr list --base", pr)
        self.assertIn("protectedBranches", pr)

    def test_plantilla_entrega_exists_and_linked_in_construir(self) -> None:
        """Verifica que plantilla-entrega.md exista con 'Qué NO se verificó' y esté enlazada desde construir."""
        tpl = ROOT / "skills" / "construir" / "references" / "plantilla-entrega.md"
        self.assertTrue(tpl.exists(), f"Falta {tpl}")
        tpl_text = tpl.read_text(encoding="utf-8")
        self.assertIn("Qué NO se verificó", tpl_text)
        self.assertIn("Listo para revisión", tpl_text)

        construir = (ROOT / "skills" / "construir" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("plantilla-entrega.md", construir)

    def test_init_mentions_duplicate_installations_and_config_json(self) -> None:
        """Verifica que commands/init.md documente instalaciones duplicadas y .project-suite/config.json."""
        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        self.assertIn("instalaciones duplicadas", init_md.lower())
        self.assertIn(".project-suite/config.json", init_md)
        self.assertIn("protectedBranches", init_md)


class TestFase16OrquestadorPddMcpAudit(unittest.TestCase):
    """Pruebas estructurales para Fase 16 (v1.10.0): skill orquestador, PDD-Kit, klav y mcp-audit."""

    def test_orquestador_skill_structure_modes_and_antigravity_preset(self) -> None:
        """Verifica skills/orquestador/SKILL.md: frontmatter <= 190, modos, /clear, agy -p y preset neon/helium/flash."""
        skill_path = ROOT / "skills" / "orquestador" / "SKILL.md"
        self.assertTrue(skill_path.exists(), f"Falta {skill_path}")
        fm = frontmatter(skill_path)
        self.assertIsNotNone(fm)
        self.assertEqual(fm.get("name"), "orquestador")
        desc = fm.get("description", "")
        self.assertLessEqual(len(desc), 190, f"description de orquestador excede 190 chars ({len(desc)})")

        content = skill_path.read_text(encoding="utf-8")
        low = content.lower()
        self.assertIn("orquestador", low)
        self.assertIn("directo", low)
        self.assertIn("/clear", content)
        self.assertIn("agy -p", content)
        self.assertIn("neon", content)
        self.assertIn("helium", content)
        self.assertIn("flash", content)
        self.assertIn("conteo-back", content)

        orq_ref = (
            ROOT / "skills" / "construir" / "references" / "orquestacion-3-niveles.md"
        ).read_text(encoding="utf-8")
        for token in ("neon", "helium", "flash", "agy -p", "/clear", "conteo-back"):
            self.assertIn(token, orq_ref, f"Falta '{token}' en orquestacion-3-niveles.md")

    def test_pdd_kit_verifiable_invariants_documented(self) -> None:
        """Verifica que especificar, planificar y plantilla-entrega documenten invariantes críticos verificables."""
        targets = (
            ROOT / "skills" / "especificar" / "SKILL.md",
            ROOT / "skills" / "planificar" / "SKILL.md",
            ROOT / "skills" / "construir" / "references" / "plantilla-entrega.md",
        )
        for path in targets:
            txt = path.read_text(encoding="utf-8")
            self.assertIn("Invariantes críticos verificables", txt, f"Falta sección de invariantes en {path}")
            self.assertIn("PDD-Kit", txt, f"Falta referencia PDD-Kit en {path}")
            self.assertIn("scripts/mutar.py", txt, f"Falta scripts/mutar.py en {path}")

    def test_klav_secrets_and_mcp_audit_documented(self) -> None:
        """Verifica regla de cero exposición de secretos (klav) y mcp-audit en backend-standards e init.md."""
        targets = (
            ROOT / "skills" / "backend-standards" / "SKILL.md",
            ROOT / "commands" / "init.md",
        )
        for path in targets:
            txt = path.read_text(encoding="utf-8")
            self.assertIn("klav", txt, f"Falta regla klav en {path}")
            self.assertIn(".env.example", txt, f"Falta .env.example en {path}")
            self.assertIn("scripts/suite.py mcp-audit", txt, f"Falta mcp-audit en {path}")
            self.assertIn("agy mcp", txt, f"Falta agy mcp disable/enable en {path}")

    def test_always_on_surface_spec_and_25_skills_synced(self) -> None:
        """Verifica SURFACE_SPEC (<6000/archivo, <16000 total) y 25 skills + orquestador + preset Antigravity."""
        errs = check_always_on_budget(ROOT)
        self.assertEqual(errs, [], f"SURFACE_SPEC violado: {errs}")
        census = collect_surface_census(ROOT)
        self.assertEqual(census["skills"], 25)
        self.assertLess(census["always_on_chars"], SURFACE_SPEC["always_on_max"])
        for rel in SURFACE_SPEC["always_on_files"]:
            n = len((ROOT / rel).read_text(encoding="utf-8"))
            self.assertLess(n, SURFACE_SPEC["max_file_chars"], f"{rel} excede 6000 chars: {n}")

        for rel in ("AGENTS.md", "CLAUDE.md", "templates/generated/rules-body.tmpl.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("orquestador", txt, f"Falta orquestador en {rel}")
            self.assertIn("25 skills", txt, f"Falta '25 skills' en {rel}")
            self.assertIn("neon -> helium -> flash", txt, f"Falta preset neon -> helium -> flash en {rel}")


class TestFase17EvolucionGentleYRepoMap(unittest.TestCase):
    """Pruebas estructurales para Fase 17 (v1.11.0): delegacion-total, --blind, triage-repo y repo_map."""

    def test_delegacion_total_mode_documented(self) -> None:
        """Verifica delegacion-total en commands/modo.md, orquestacion-3-niveles.md y el runtime de hooks."""
        modo = (ROOT / "commands" / "modo.md").read_text(encoding="utf-8")
        self.assertIn("delegacion-total", modo)
        orq = (
            ROOT / "skills" / "construir" / "references" / "orquestacion-3-niveles.md"
        ).read_text(encoding="utf-8")
        self.assertIn("delegacion-total", orq)
        self.assertIn("100%", orq)
        cfg = (ROOT / "hooks" / "project-suite-config.js").read_text(encoding="utf-8")
        self.assertIn("'delegacion-total'", cfg)
        instr = (ROOT / "hooks" / "project-suite-instructions.js").read_text(encoding="utf-8")
        self.assertIn("DELEGACION_TOTAL_TEXT", instr)

    def test_blind_adversarial_review_two_judges(self) -> None:
        """Verifica --blind + Juez A + Juez B en commands/review.md y skills/verificar-dod/SKILL.md."""
        for rel in ("commands/review.md", "skills/verificar-dod/SKILL.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            for token in ("--blind", "Juez A", "Juez B"):
                self.assertIn(token, txt, f"Falta '{token}' en {rel}")

    def test_triage_repo_skill_and_script(self) -> None:
        """Verifica la skill triage-repo y scripts/triage_repo.py, con barrera de confirmación."""
        skill = ROOT / "skills" / "triage-repo" / "SKILL.md"
        script = ROOT / "scripts" / "triage_repo.py"
        self.assertTrue(skill.exists(), f"Falta {skill}")
        self.assertTrue(script.exists(), f"Falta {script}")
        fm = frontmatter(skill)
        self.assertIsNotNone(fm)
        self.assertEqual(fm.get("name"), "triage-repo")
        txt = skill.read_text(encoding="utf-8")
        self.assertIn("triage_repo.py", txt)
        self.assertIn("confirmación", txt)

    def test_repo_map_cli_and_optional_engram(self) -> None:
        """Verifica scripts/repo_map.py + suite.py map y Engram opcional en init.md / bitacora."""
        repo_map = ROOT / "scripts" / "repo_map.py"
        self.assertTrue(repo_map.exists(), f"Falta {repo_map}")
        self.assertIn("build_repo_map", repo_map.read_text(encoding="utf-8"))
        suite = (ROOT / "scripts" / "suite.py").read_text(encoding="utf-8")
        self.assertIn("repo_map.py", suite)
        self.assertIn("triage_repo.py", suite)
        for rel in ("commands/init.md", "skills/bitacora/SKILL.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("Engram", txt, f"Falta Engram en {rel}")
            self.assertIn("opcional", txt.lower(), f"Falta 'opcional' en {rel}")
            self.assertIn("suite.py map", txt, f"Falta suite.py map en {rel}")


class TestFase18UiSdkYHooksTriHarness(unittest.TestCase):
    """Pruebas estructurales para Fase 18 (v1.12.0): @ui-sdk opt-in y hooks híbridos tri-harness."""

    def test_ui_sdk_opt_in_in_frontend_standards_and_init(self) -> None:
        """Verifica @ui-sdk como opt-in en frontend-standards e init, sin reemplazar Playwright."""
        frontend = (ROOT / "skills" / "frontend-standards" / "SKILL.md").read_text(encoding="utf-8")
        for token in (
            "@ui-sdk",
            "ui-sdk.dev",
            "0.1.0-beta",
            "createAgent",
            "document.modelContext",
            "npx playwright test",
            "opt-in",
        ):
            self.assertIn(token, frontend, f"Falta '{token}' en skills/frontend-standards/SKILL.md")

        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        for token in ("@ui-sdk", "--ui-sdk", "uiSdk", "protectSpecs", "postEditLint", "stopGate"):
            self.assertIn(token, init_md, f"Falta '{token}' en commands/init.md")

    def test_tri_harness_hook_registries_and_engine(self) -> None:
        """Verifica hooks.json raíz, hooks/hooks.json y el motor compartido de guardas."""
        root_hooks = ROOT / "hooks.json"
        claude_hooks = ROOT / "hooks" / "hooks.json"
        engine = ROOT / "hooks" / "project-suite-guardrails.js"
        for path in (root_hooks, claude_hooks, engine):
            self.assertTrue(path.exists(), f"Falta {path.relative_to(ROOT)}")

        root_text = json.dumps(json.loads(root_hooks.read_text(encoding="utf-8")))
        for token in (
            "project-suite-session",
            "project-suite-spec-guard",
            "project-suite-post-lint",
            "project-suite-stop-gate",
            "project-suite-agy-hook.js",
            "SessionStart",
            "PreToolUse",
            "PostToolUse",
            "Stop",
        ):
            self.assertIn(token, root_text, f"Falta '{token}' en hooks.json raíz")

        claude_data = json.loads(claude_hooks.read_text(encoding="utf-8"))
        events = claude_data.get("hooks")
        self.assertIsInstance(events, dict, "hooks/hooks.json debe tener un objeto 'hooks'")
        for event in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
            self.assertIn(event, events, f"Falta {event} en hooks/hooks.json")
            self.assertIsInstance(events[event], list)
            self.assertTrue(events[event], f"{event} vacío en hooks/hooks.json")
        for event in ("PreToolUse", "PostToolUse", "Stop"):
            entry = events[event][0]
            self.assertIsInstance(entry.get("hooks"), list)
            self.assertTrue(entry["hooks"])
            self.assertEqual(entry["hooks"][0].get("type"), "command")
            command = entry["hooks"][0].get("command", "") + entry["hooks"][0].get("commandWindows", "")
            self.assertIn("node", command.lower(), f"{event} no invoca node")

        engine_text = engine.read_text(encoding="utf-8")
        for fn in ("checkSpecWriteGuard", "runPostEditLint", "evaluateStopGate", "alreadyContinued"):
            self.assertIn(fn, engine_text, f"Falta '{fn}' en project-suite-guardrails.js")

    def test_surface_spec_intact(self) -> None:
        """Verifica que SURFACE_SPEC siga intacto (always_on_chars <= 16000)."""
        errs = check_always_on_budget(ROOT)
        self.assertEqual(errs, [], f"SURFACE_SPEC violado: {errs}")
        census = collect_surface_census(ROOT)
        self.assertLessEqual(census["always_on_chars"], 16000)
        self.assertLessEqual(census["always_on_chars"], SURFACE_SPEC["always_on_max"])


class TestFase19OrcaAntigravityYUnhobbling(unittest.TestCase):
    """Pruebas estructurales para Fase 19 (v1.13.0): Orca/Antigravity explícitos y Unhobbling."""

    def test_antigravity_enable_subagent_tools_and_model_flag(self) -> None:
        """Verifica EnableSubagentTools y --model en orquestacion-3-niveles.md."""
        orq_ref = (
            ROOT / "skills" / "construir" / "references" / "orquestacion-3-niveles.md"
        ).read_text(encoding="utf-8")
        self.assertIn("EnableSubagentTools", orq_ref)
        self.assertIn("--model", orq_ref)
        self.assertIn("worker-start", orq_ref)

    def test_n1_to_n3_flexibility_for_simple_tasks(self) -> None:
        """Verifica la flexibilidad N1->N3 directo en tareas simples (orquestador/construir)."""
        for rel in ("skills/orquestador/SKILL.md", "skills/construir/SKILL.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("directo a N3", txt, f"Falta 'directo a N3' en {rel}")
            self.assertIn("tarea simple", txt.lower(), f"Falta 'tarea simple' en {rel}")
        orquestador = (ROOT / "skills" / "orquestador" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("N1 -> N3", orquestador)

    def test_executor_externo_documented_in_init(self) -> None:
        """Verifica executorExterno opt-in (default null) documentado en commands/init.md."""
        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        for token in ("executorExterno", "vigenteHasta", "sin datos sensibles"):
            self.assertIn(token, init_md, f"Falta '{token}' en commands/init.md")
        self.assertIn("`null`", init_md)

    def test_unhobbling_always_on_budget_le_15500(self) -> None:
        """Verifica el presupuesto Unhobbling: always_on_chars <= 15500 (censo validate_plugin.py)."""
        self.assertEqual(check_always_on_budget(ROOT), [])
        census = collect_surface_census(ROOT)
        self.assertLessEqual(census["always_on_chars"], 15500)


class TestFase20FrontendDesignYImpeccable(unittest.TestCase):
    """Pruebas estructurales para Fase 20 (v1.13.1): skill frontend-design + vocabulario Impeccable."""

    def test_frontend_design_skill_and_references_exist(self) -> None:
        """Verifica skills/frontend-design/SKILL.md y sus 3 referencias progresivas."""
        base = ROOT / "skills" / "frontend-design"
        for rel in (
            "references/critique-y-polish.md",
            "references/tipografia-color-layout.md",
            "references/reportes-html.md",
        ):
            ref = base / rel
            alt = base / Path(rel).name
            self.assertTrue(ref.exists() or alt.exists(), f"Falta referencia {rel} en skills/frontend-design/")
        skill = base / "SKILL.md"
        self.assertTrue(skill.exists(), f"Falta {skill}")

    def test_impeccable_vocabulary_and_frontend_standards_link(self) -> None:
        """Verifica el vocabulario clave (polish/distill/critique/impeccable/Apache-2.0) y el enlace desde frontend-standards."""
        skill_txt = (ROOT / "skills" / "frontend-design" / "SKILL.md").read_text(encoding="utf-8")
        for token in ("polish", "distill", "critique", "impeccable", "Apache-2.0"):
            self.assertIn(token, skill_txt, f"Falta '{token}' en skills/frontend-design/SKILL.md")
        frontend_txt = (ROOT / "skills" / "frontend-standards" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("frontend-design", frontend_txt, "Falta enlace a frontend-design en skills/frontend-standards/SKILL.md")

    def test_census_25_skills_and_always_on_budget(self) -> None:
        """Verifica census['skills'] == 25 y always_on_chars <= 15500."""
        census = collect_surface_census(ROOT)
        self.assertEqual(census["skills"], 25)
        self.assertLessEqual(census["always_on_chars"], 15500)


class TestFase21MotorUnificadoYMigracion(unittest.TestCase):
    """Pruebas estructurales para Fase 21 (v1.14.0): motor unificado nativo y migración de memoria."""

    def test_unified_engine_scripts_exist(self) -> None:
        """Verifica que existan code_graph.py, memory_store.py y project_suite_mcp.py."""
        for rel in ("scripts/code_graph.py", "scripts/memory_store.py", "scripts/project_suite_mcp.py"):
            self.assertTrue((ROOT / rel).exists(), f"Falta {rel}")

    def test_init_documents_project_suite_ctx_and_memory_migrate(self) -> None:
        """Verifica que commands/init.md documente project-suite-ctx y suite.py memory migrate."""
        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        self.assertIn("project-suite-ctx", init_md)
        self.assertIn("memory migrate", init_md)

    def test_census_always_on_budget_le_15500(self) -> None:
        """Verifica always_on_chars <= 15500 (censo validate_plugin.py)."""
        census = collect_surface_census(ROOT)
        self.assertLessEqual(census["always_on_chars"], 15500)


if __name__ == "__main__":
    unittest.main()


class TestFase27InspectorCdpYGateVisual(unittest.TestCase):
    """Verifica la documentaci?n del inspector CDP y el presupuesto de superficie."""

    def test_inspector_and_visual_gate_documented(self) -> None:
        self.assertTrue((ROOT / "scripts" / "browser_check.mjs").exists())
        init_md = (ROOT / "commands" / "init.md").read_text(encoding="utf-8")
        self.assertNotIn('"@playwright/mcp@', init_md)
        self.assertIn("browser_check.mjs", (ROOT / "skills" / "frontend-standards" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("browser_check.mjs", (ROOT / "skills" / "verificar-dod" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertLessEqual(collect_surface_census(ROOT)["always_on_chars"], 15500)
