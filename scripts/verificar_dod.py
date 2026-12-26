#!/usr/bin/env python3
"""
Archivo: scripts/verificar_dod.py
Fecha de modificación: 22/10/2026
Autor: project-suite

Descripción:
Validador determinista de Definition of Done (DoD) para project-suite.
Ejecuta de manera automatizada y determinista los chequeos de calidad:
compilación/sintaxis de Python, sincronización documental (diseno_db, architecture, log),
coherencia del tablero de tareas y ejecución de pruebas del proyecto.
Emite recibos auditables en formato JSONL ante veredictos en verde.

Acciones Principales:
    - Compilar y verificar sintaxis de archivos Python bajo scripts/, src/ y tests/.
    - Validar sincronía determinista de artefactos HTML y bitácoras documentales (--check).
    - Validar coherencia del índice del tablero mediante tablero.py --verificar.
    - Ejecutar suite de pruebas unitarias o comandos de prueba personalizados.
    - Emitir y persistir recibos estructurados en docs/logs/recibos/dod-receipts.jsonl.

Estructura Interna:
    - `check_python_syntax_clean`: Compila archivos Python y reporta errores sintácticos.
    - `check_docs_sync`: Valida la sincronización de documentos clave y visores HTML.
    - `check_board_sync`: Verifica coherencia del tablero de tareas y Fases.
    - `run_project_tests`: Detecta y ejecuta pruebas automáticas del repositorio.
    - `write_dod_receipt`: Persiste el recibo auditable en formato JSON Lines.
    - `run_dod_verification`: Orquesta todos los chequeos y emite el dict de veredicto.
    - `build_cli_parser`: Configura el analizador de argumentos de línea de comandos.
    - `main`: Punto de entrada CLI con soporte para banderas y salida JSON.

Entradas / Dependencias:
    - Archivos fuente Python, documentación técnica y tablero de tareas.
    - Biblioteca estándar de Python (stdlib pura: argparse, datetime, json, pathlib, subprocess, sys).

Salidas / Efectos:
    - Reporte en stdout (texto plano o JSON estructurado).
    - Archivo de recibo JSONL en docs/logs/recibos/dod-receipts.jsonl cuando el veredicto es PASS.

Ejecución:
    python scripts/verificar_dod.py [--tarea ID] [--root PATH] [--skip-tests] [--test-cmd CMD] [--no-receipt] [--json]

Ejemplo de Uso:
    python scripts/verificar_dod.py --tarea T5.1.1 --json

Argumentos:
    - --tarea: str - Identificador de la Tarea evaluada (default: GLOBAL).
    - --root: str - Ruta raíz del proyecto a evaluar (default: .).
    - --skip-tests: flag - Omite la ejecución de las pruebas.
    - --sin-pruebas: str - Motivo para cerrar sin pruebas comprobadas; queda en el recibo.
    - --test-cmd: str - Comando custom para correr pruebas.
    - --no-receipt: flag - Deshabilita la emisión del recibo JSONL.
    - --json: flag - Emite la salida en formato JSON estructurado.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

try:
    from scripts.locks import FileLock, LockBusyError, atomic_write_text  # type: ignore[import-not-found]
except ImportError:
    from locks import FileLock, LockBusyError, atomic_write_text  # type: ignore[no-redef]

# Subdirectorios estándar que contienen código fuente de Python a auditar
PYTHON_SOURCE_DIRECTORIES: tuple[str, ...] = ("scripts", "src", "tests")

# Nombre predeterminado del agente de auditoría determinista
DEFAULT_AGENT_NAME: str = "deterministic-cli"

# Ruta relativa del estado TDD RED persistido por tarea
TDD_STATE_REL_PATH: Path = Path(".project-suite") / "tdd-state.json"

# Extensiones consideradas UI a efectos del gate visual diferencial
UI_VISUAL_EXTENSIONS: tuple[str, ...] = (".html", ".css", ".tsx", ".jsx", ".astro", ".vue", ".svelte")


# Código: si el repo tiene alguno, cerrar sin pruebas comprobadas exige --sin-pruebas
CODE_EXTENSIONS: frozenset[str] = frozenset(
    ".py .ipynb .r .rmd .js .mjs .cjs .jsx .ts .tsx .astro .vue .svelte .rs .go .java .kt .scala .cs .c .h .cpp .hpp "
    ".rb .php .swift .dart .ex .lua .jl .sql .sh .ps1".split()
)


# Dentro de tests/, carpetas cuyos test_*.py son datos o dependencias
CARPETAS_SIN_PRUEBAS: frozenset[str] = frozenset({"fixtures", "node_modules", ".venv"})


def script_de(root: Path, nombre: str) -> Path:
    """La copia del repo si existe; si no, la del plugin (los repos consumidores no la tienen)."""
    propio = root / "scripts" / nombre
    return propio.resolve() if propio.is_file() else CURRENT_DIR / nombre


def comando_tablero(root: Path) -> list[str]:
    """Comando del tablero: el `boardTool` propio de config.json o el tablero.py que corresponda."""
    try:
        config = json.loads((root / ".project-suite" / "config.json").read_text(encoding="utf-8-sig"))
        herramienta = str((config.get("tools") or {}).get("boardTool") or config.get("boardTool") or "").strip()
    except (OSError, ValueError, AttributeError):
        herramienta = ""
    if herramienta.startswith("-m "):
        return [sys.executable, *herramienta.split()]
    if herramienta and (root / herramienta).is_file():
        return [sys.executable, str((root / herramienta).resolve())]
    return [sys.executable, str(script_de(root, "tablero.py"))]


def es_evidencia_visual(ruta: Path) -> bool:
    """True si `ruta` es la salida de `browser_check.mjs --out-json` (siempre trae la url mirada)."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(datos, dict) and bool(datos.get("url"))


def es_visor_generado(ruta: Path) -> bool:
    """True si es un HTML que compila render_*_html.py: su contenido lo comprueba docs_sync."""
    try:
        return ruta.suffix == ".html" and "source-sha256:" in ruta.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def check_visual_gate(root: Path, visual_evidence: str | None = None) -> dict[str, Any]:
    """Gate visual diferencial: si el diff toca UI, exige evidencia DOM/browser_check.

    Sin repo git (o si git falla) retorna SKIP limpio para no romper entornos
    temporales sin git; SKIP nunca falla el veredicto global.
    """
    skip = {
        "status": "SKIP",
        "message": "El diff no toca archivos UI; sin evidencia visual (0 tokens).",
        "ui_files": [],
    }
    changed: list[str] = []
    for cmd in (
        ["git", "diff", "--name-only", "--relative", "-z", "HEAD"],
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
    ):
        try:
            res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            return skip
        if res.returncode != 0:
            return {**skip, "message": "Sin repo git o sin commits: no puedo ver el diff.", "sin_comprobar": True}
        changed.extend(name for name in res.stdout.split("\0") if name)

    changed = [name for name in changed if not es_visor_generado(root / name)]
    if not changed:
        return {**skip, "message": "Sin cambios sin commitear: nada que mirar.", "sin_comprobar": True}

    ui_files = sorted(
        {name for name in changed if name.lower().endswith(UI_VISUAL_EXTENSIONS)}
    )
    if not ui_files:
        return skip

    if visual_evidence:
        evidence_path = Path(visual_evidence)
        if not evidence_path.is_absolute():
            evidence_path = root / evidence_path
        if es_evidencia_visual(evidence_path):
            return {
                "status": "PASS",
                "message": f"Evidencia visual presente ({visual_evidence}) para el diff UI.",
                "ui_files": ui_files,
            }
        return {
            "status": "FAIL",
            "message": f"{visual_evidence} no existe o no es la salida JSON de `browser_check.mjs --out-json`.",
            "ui_files": ui_files,
        }

    return {
        "status": "FAIL",
        "message": (
            f"El diff toca UI ({', '.join(ui_files)}) pero falta evidencia visual/DOM: "
            "corre `node scripts/browser_check.mjs inspect <url> --out-json <archivo>` "
            "y pásalo con --visual-evidence <archivo>."
        ),
        "ui_files": ui_files,
    }


def aviso_de_capturas(root: Path, tarea_id: str, ui_files: list[str]) -> str:
    """Qué falta de la revisión en pantalla de esta Tarea; vacío si no falta nada. Nunca cambia el veredicto.

    Señales: el diff toca un archivo de UI que no es prueba, ejemplo ni documento, y en
    `.project-suite/capturas/<tarea>/` hay `pc*`, `celular*` y `revision.md` con lo que se miró y se corrigió.
    """
    ajeno = re.compile(r"(^|/)(tests?|__tests__|fixtures|examples?|docs|dist|build|node_modules)/|\.(test|spec|stories)\.", re.I)
    pantallas = [f for f in ui_files if not ajeno.search(f)]
    if not pantallas:
        return ""
    rel = f".project-suite/capturas/{re.sub(r'[^A-Za-z0-9._-]+', '-', tarea_id).strip('.') or 'GLOBAL'}"
    carpeta = root / rel
    nota = carpeta / "revision.md"
    texto = nota.read_text(encoding="utf-8", errors="replace").strip() if nota.is_file() else ""
    if texto.lower().startswith("sin navegador"):
        return f"esta pantalla no se miró: {texto.splitlines()[0]}"
    fotos = {n: [p for p in carpeta.glob(f"{n}*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")] for n in ("pc", "celular")}
    falta = [{"pc": "captura de PC (pc*.png)", "celular": "captura de celular (celular*.png)"}[n] for n, l in fotos.items() if not l]
    if not texto:
        falta.append("revision.md con qué se miró y qué se corrigió")
    if falta:
        return (f"cambia una pantalla y en {rel}/ falta: {', '.join(falta)}. "
                "Sin navegador, escribe «Sin navegador: motivo» en revision.md")
    cambio = max((root / f).stat().st_mtime for f in pantallas if (root / f).is_file()) if any((root / f).is_file() for f in pantallas) else 0
    if any(max(p.stat().st_mtime for p in l) < cambio for l in fotos.values()):
        return f"las capturas de {rel}/ son anteriores al último cambio de la pantalla"
    if subprocess.run(["git", "check-ignore", "-q", rel + "/pc.png"], cwd=str(root), capture_output=True).returncode == 1:
        return f"git no ignora {rel}/: las capturas pueden tener datos internos, añade .project-suite/ a .gitignore"
    return ""


def check_python_syntax_clean(root: Path) -> dict[str, Any]:
    """
    Compila y verifica la sintaxis de todos los archivos Python bajo carpetas clave.

    Examina los directorios scripts/, src/ y tests/ si existen en la raíz del proyecto,
    compilando cada archivo .py para asegurar que no contenga errores sintácticos.

    Args:
        root (Path): Ruta raíz del repositorio o proyecto a analizar.

    Returns:
        dict[str, Any]: Diccionario con el estado ('PASS' o 'FAIL'), el número de
        archivos analizados y la lista de errores sintácticos encontrados.
    """
    checked_files = 0
    errors: list[str] = []

    for folder_name in PYTHON_SOURCE_DIRECTORIES:
        folder_path = root / folder_name
        if not folder_path.is_dir():
            continue  # El directorio no existe en este proyecto, se omite limpiamente

        for py_path in sorted(folder_path.rglob("*.py")):
            checked_files += 1
            rel_path = py_path.relative_to(root).as_posix()
            try:
                code_text = py_path.read_text(encoding="utf-8")
                compile(code_text, rel_path, "exec")
            except Exception as exc:
                errors.append(f"{rel_path}: error de sintaxis: {exc}")

    status = "FAIL" if errors else "PASS" if checked_files else "SKIP"
    return {
        "status": status,
        "checked_files": checked_files,
        "errors": errors,
    }


def check_docs_sync(root: Path) -> dict[str, Any]:
    """
    Verifica la sincronización documental determinista de artefactos y visores HTML.

    Comprueba si diseno_db.html, architecture.html y log.md están al día frente
    a sus documentos fuente invocando las herramientas correspondientes con --check.

    Args:
        root (Path): Ruta raíz del repositorio o proyecto a analizar.

    Returns:
        dict[str, Any]: Diccionario con estado global ('PASS' o 'FAIL'), desglose por
        documento ('PASS', 'FAIL' o 'SKIP') y lista de errores detallados.
    """
    checks: dict[str, str] = {}
    errors: list[str] = []

    # 1. Verificación de diseño de base de datos
    db_md = root / "docs" / "db" / "diseno_db.md"
    db_propio = (root / "scripts" / "render_db_html.py").is_file()
    db_script = script_de(root, "render_db_html.py")
    if db_md.exists() and (db_propio or db_md.with_suffix(".html").exists()):
        cmd = [sys.executable, str(db_script.resolve()), str(db_md.resolve()), "--check"]
        res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode == 0:
            checks["diseno_db"] = "PASS"
        else:
            checks["diseno_db"] = "FAIL"
            err_msg = res.stderr.strip() or res.stdout.strip() or "Drift detectado en diseno_db.html"
            errors.append(f"diseno_db: {err_msg}")
    else:
        checks["diseno_db"] = "SKIP"

    # 2. Verificación de arquitectura
    arch_md = root / "docs" / "architecture" / "architecture.md"
    arch_html = root / "docs" / "architecture" / "architecture.html"
    arch_propio = (root / "scripts" / "render_arch_html.py").is_file()
    arch_script = script_de(root, "render_arch_html.py")
    if arch_md.exists() and (arch_propio or arch_html.exists()):
        cmd = [
            sys.executable,
            str(arch_script.resolve()),
            str(arch_md.resolve()),
            "-o",
            str(arch_html.resolve()),
            "--check",
        ]
        res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode == 0:
            checks["architecture"] = "PASS"
        else:
            checks["architecture"] = "FAIL"
            err_msg = res.stderr.strip() or res.stdout.strip() or "Drift detectado en architecture.html"
            errors.append(f"architecture: {err_msg}")
    else:
        checks["architecture"] = "SKIP"

    # 3. Visor único: cubre todos los .md de docs/, también los que cambió un git pull. Se pone al día aquí mismo.
    visor = root / "docs" / "index.html"
    if visor.is_file() and "generado por render_docs.py" in visor.read_text(encoding="utf-8", errors="replace")[:400]:
        # Sin --fondo, que se va si otro proceso trabaja: aquí el PASS exige que la página corresponda a los .md.
        for extra in (["--check"], [], ["--check"], [], ["--check"]):  # y se mira otra vez: alguien pudo guardar entretanto
            res = subprocess.run([sys.executable, str(script_de(root, "render_docs.py")), "--root", str(root.resolve()), *extra],
                                 cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
            if bool(extra) == (res.returncode == 0):  # al día, o no se pudo generar
                break
        checks["visor"] = "PASS" if res.returncode == 0 else "FAIL"
        if res.returncode:
            errors.append(f"visor: {(res.stderr.strip() or res.stdout.strip() or 'docs/index.html no se pudo actualizar')[-500:]}")

    # 4. Verificación de bitácora de incidentes
    log_md = root / "docs" / "logs" / "log.md"
    log_script = root / "scripts" / "log_index.py"
    if log_md.exists() and log_script.exists():
        cmd = [sys.executable, str(log_script.resolve()), str(log_md.resolve()), "--check"]
        res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode == 0:
            checks["log_index"] = "PASS"
        else:
            checks["log_index"] = "FAIL"
            err_msg = res.stderr.strip() or res.stdout.strip() or "Drift detectado en log.md"
            errors.append(f"log_index: {err_msg}")
    else:
        checks["log_index"] = "SKIP"

    status = "FAIL" if errors else "PASS" if "PASS" in checks.values() else "SKIP"
    return {
        "status": status,
        "checks": checks,
        "errors": errors,
    }


def check_board_sync(root: Path, track: str | None = None) -> dict[str, Any]:
    """
    Verifica que el índice del tablero y sus Fases estén al día mediante tablero.py --verificar.

    Args:
        root (Path): Ruta raíz del repositorio o proyecto a analizar.
        track (str | None, opcional): Nombre del track específico a verificar.

    Returns:
        dict[str, Any]: Diccionario con estado ('PASS', 'FAIL' o 'SKIP') y mensaje informativo.
    """
    if not (root / "docs" / "task").is_dir():
        return {"status": "SKIP", "message": "docs/task/ no existen en el root: no hay tablero"}

    cmd = [*comando_tablero(root), "--verificar"]
    if track:
        cmd.extend(["--track", track])

    env = {**os.environ, "PYTHONUTF8": "1"}
    res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if res.returncode in (2, 3):  # 3 = tablero sin indice verificable; 2 = boardTool sin --verificar
        msg = (res.stdout.strip() or res.stderr.strip() or "tablero no verificable").splitlines()[-1]
        return {"status": "SKIP", "message": msg, "sin_comprobar": True}
    if res.returncode == 0:
        msg = res.stdout.strip() or "Tablero e índice sincronizados"
        return {"status": "PASS", "message": msg}

    msg = res.stderr.strip() or res.stdout.strip() or "Desincronización en el tablero"
    return {"status": "FAIL", "message": msg}


def contar_tests(salida: str) -> dict[str, int] | None:
    """Cuenta tests corridos/fallidos/omitidos segun el resumen del runner.

    Reconoce pytest, unittest, node --test, vitest, jest, playwright, cargo test, testthat, go test, mocha,
    dotnet test y bun test. En go sin -v, "corridos" cuenta paquetes.

    Devuelve None si no reconoce el resumen: mejor sin dato que un cero falso.
    """
    limpia = re.sub(r"\x1b\[[0-9;]*m", "", salida)

    unittest_ran = re.findall(r"^Ran (\d+) tests? in ", limpia, re.M)
    if unittest_ran:
        final = re.findall(r"^(?:OK|FAILED)(?: \((.*)\))?\s*$", limpia, re.M)
        partes = {k: int(v) for k, v in re.findall(r"([a-z ]+)=(\d+)", final[-1] if final else "")}
        partes = {k.strip(): v for k, v in partes.items()}
        return {
            "corridos": int(unittest_ran[-1]) - partes.get("skipped", 0),
            "fallidos": partes.get("failures", 0) + partes.get("errors", 0),
            "omitidos": partes.get("skipped", 0),
        }

    node = dict(re.findall(r"^(?:#|ℹ) (tests|fail|skipped) (\d+)\s*$", limpia, re.M))
    if "tests" in node:
        omitidos = int(node.get("skipped", 0))
        return {"corridos": int(node["tests"]) - omitidos, "fallidos": int(node.get("fail", 0)), "omitidos": omitidos}

    cargo = re.findall(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored;", limpia, re.M)
    if cargo or re.search(r"^error: could not compile ", limpia, re.M):
        pasan, fallan, omitidos = (sum(int(fila[i]) for fila in cargo) for i in range(3))
        # Sin resultados, `could not compile` es el rojo: el test aun no compila.
        return {"corridos": pasan + fallan, "fallidos": fallan if cargo else 1, "omitidos": omitidos}

    testthat = re.findall(r"\[ FAIL (\d+) \| WARN \d+ \| SKIP (\d+) \| PASS (\d+) \]", limpia)
    if testthat:
        fallan, omitidos, pasan = map(int, testthat[-1])
        return {"corridos": pasan + fallan, "fallidos": fallan, "omitidos": omitidos}

    def sumar(texto: str) -> dict[str, int]:
        return {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|skipped|todo)\b", texto)}

    # vitest y jest: `Tests  1 failed | 2 passed (3)` / `Tests:  1 failed, 3 total`
    js = re.findall(r"^\s*Tests:?\s+((?:no tests|\d+ (?:passed|failed|skipped|todo|total)).*)$", limpia, re.M)
    if js:
        partes = sumar(js[-1])
        fallidos = partes.get("failed", 0)
        if not partes:  # el archivo entero fallo al cargar
            archivos = re.findall(r"^\s*Test (?:Files|Suites):?\s+(.*)$", limpia, re.M)
            fallidos = sumar(archivos[-1]).get("failed", 0) if archivos else 0
        return {"corridos": partes.get("passed", 0) + partes.get("failed", 0), "fallidos": fallidos,
                "omitidos": partes.get("skipped", 0) + partes.get("todo", 0)}

    go = re.findall(r"^(ok|FAIL)\s+\S+\s+(?:\(cached\)|[\d.]+s|\[(?:build|setup) failed\])(.*)$", limpia, re.M)
    if go:
        if re.search(r"^--- (?:PASS|SKIP):", limpia, re.M):  # con -v hay una linea por prueba
            pasan = len(re.findall(r"^--- PASS:", limpia, re.M))
        else:
            pasan = sum(e == "ok" and "no tests" not in resto for e, resto in go)
        rotos = sum(estado == "FAIL" for estado, _ in go)
        fallan = max(len(re.findall(r"^--- FAIL:", limpia, re.M)), rotos)
        return {"corridos": pasan + fallan, "fallidos": fallan, "omitidos": len(re.findall(r"^--- SKIP:", limpia, re.M))}

    dotnet = re.findall(r"^(?:Passed|Failed)!\s+- Failed:\s+(\d+), Passed:\s+(\d+), Skipped:\s+(\d+)", limpia, re.M)
    if dotnet:
        fallan, pasan, omitidos = (sum(int(fila[i]) for fila in dotnet) for i in range(3))
        return {"corridos": pasan + fallan, "fallidos": fallan, "omitidos": omitidos}

    # mocha: `  3 passing (5ms)` / `  1 failing`; bun: ` 3 pass` / ` 1 fail` y `Ran 4 tests across 1 file.`
    corto = {}
    if re.search(r"^\s+\d+ passing \(\d+\w+\)$", limpia, re.M):
        corto = {k: int(n) for n, k in re.findall(r"^\s+(\d+) (passing|failing|pending)\b", limpia, re.M)}
    elif re.search(r"^Ran \d+ tests? across ", limpia, re.M):
        corto = {f"{k}ing": int(n) for n, k in re.findall(r"^\s*(\d+) (pass|fail|skip)$", limpia, re.M)}
    if corto:
        fallan = corto.get("failing", 0)
        return {"corridos": corto.get("passing", 0) + fallan, "fallidos": fallan,
                "omitidos": corto.get("pending", 0) + corto.get("skiping", 0)}

    # playwright: una linea por estado, `  1 failed` / `  3 passed (5.2s)`
    playwright = re.findall(r"^\s+(\d+) (failed|passed|skipped|flaky)(?: \([\d.]+m?s?\))?\s*$", limpia, re.M)
    if playwright:
        partes = {k: int(n) for n, k in playwright}
        return {"corridos": sum(partes.get(k, 0) for k in ("failed", "passed", "flaky")),
                "fallidos": partes.get("failed", 0), "omitidos": partes.get("skipped", 0)}

    for linea in reversed(limpia.splitlines()):
        if not re.search(r"\bin \d+(?:\.\d+)?s\b", linea):
            continue
        partes = {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b", linea)}
        if partes:
            fallidos = partes.get("failed", 0) + partes.get("error", 0) + partes.get("errors", 0)
            corridos = partes.get("passed", 0) + partes.get("failed", 0) + partes.get("xfailed", 0) + partes.get("xpassed", 0)
            return {"corridos": corridos, "fallidos": fallidos, "omitidos": partes.get("skipped", 0)}
    return None


def estado_git(root: Path) -> dict[str, Any]:
    """Commit actual y si el arbol esta limpio; None en ambos fuera de git o sin commits."""
    def git(*args: str) -> str | None:
        try:
            res = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
        except OSError:
            return None
        return res.stdout.strip() if res.returncode == 0 else None

    commit = git("rev-parse", "HEAD")
    cambios = git("status", "--porcelain")
    return {"commit": commit, "arbol_limpio": None if cambios is None else not cambios}


def _resultado_tests(comando: str, returncode: int, salida: str) -> dict[str, Any]:
    """Veredicto de una corrida: un codigo 0 sin ninguna prueba corrida no es verde."""
    conteo = contar_tests(salida)
    status = "PASS" if returncode == 0 else "FAIL"
    resumen = salida[-500:].strip()
    if status == "PASS" and conteo is None:
        status = "SKIP"
        resumen = f"El comando termino bien, pero no reconozco pruebas en su salida.\n{resumen}"
    if status == "PASS" and conteo and conteo["corridos"] == 0:
        status = "FAIL"
        resumen = f"El comando termino bien, pero no corrio ninguna prueba.\n{resumen}"
    return {
        "status": status,
        "command": comando,
        "returncode": returncode,
        "output_summary": resumen,
        "conteo": conteo,
    }


def _aviso_de_modulos(resultado: dict[str, Any], salida: str, root: Path) -> str:
    """Explica que modulos no encontro pytest o que pruebas pudo omitir por eso. No decide el veredicto."""
    def es_de_tests(modulo: str) -> bool:
        ruta = modulo.replace(".", "/")
        return (root / "tests" / f"{ruta}.py").is_file() and not any(
            (root / base / f"{ruta}{fin}").exists() for base in ("", "src") for fin in ("", ".py"))

    # No se sugiere pythonpath ni --test-cmd: ponen tests/ delante y un doble de prueba taparia el modulo real.
    salida = re.sub(r"\x1b\[[0-9;]*m", "", salida)
    avisos: list[str] = []
    if resultado["status"] == "FAIL":
        faltan = list(dict.fromkeys(re.findall(r"No module named '([\w.]+)'", salida)))
        avisos += [f"pytest no encuentra {m} de tests/; en las pruebas, importalo como tests.{m}" for m in faltan if es_de_tests(m)]
        if otros := [m for m in faltan if not es_de_tests(m)]:
            avisos.append(f"pytest no encontro {', '.join(otros[:3])}; si la prueba cambia de carpeta, "
                          "mira la seccion 1.20.5 del README de project-suite")
    if (resultado.get("conteo") or {}).get("omitidos"):  # tambien en FAIL: si se omitieron todas, no corrio ninguna
        # Se leen las pruebas en vez de pedir -rs: esa opcion mete el motivo en el conteo y puede romper pytest.
        for archivo in sorted((root / "tests").rglob("*.py")):
            partes = archivo.relative_to(root).parts
            if not archivo.is_file() or CARPETAS_SIN_PRUEBAS & set(partes) or not re.fullmatch(r"test_.*|.*_test", archivo.stem):
                continue
            if len(partes) == 2 and not archivo.with_name("__init__.py").exists():
                continue  # pytest agrega tests/ a la ruta: esta si encuentra sus modulos
            codigo = archivo.read_text(encoding="utf-8-sig", errors="replace")
            for pedido in re.finditer(r"importorskip\(\s*(?:modname\s*=\s*)?['\"]([\w.]+)['\"]", codigo):
                if es_de_tests(pedido[1]):
                    linea = codigo.count("\n", 0, pedido.start()) + 1
                    avisos.append(f"{'/'.join(partes)}:{linea} puede haber quedado sin correr si pytest no encuentra "
                                  f"{pedido[1]} de tests/; en ese caso, usa importorskip(\"tests.{pedido[1]}\")")
    return ". ".join(avisos[:3])


def _invisibles_para_unittest(tests_dir: Path, con_dudas: bool = False) -> list[str]:
    """Archivos de prueba que `unittest discover` no corre: estilo pytest o subcarpeta sin __init__.py."""
    def es_unittest(clase: ast.ClassDef, locales: dict[str, ast.ClassDef]) -> bool:
        """Sin ejecutar no se sabe qué es una base importada: cuenta como unittest salvo `con_dudas`."""
        bases = [ast.unparse(b) for b in clase.bases]
        return any(b != clase.name and es_unittest(locales[b], locales) if b in locales
                   else b.endswith("TestCase") or not con_dudas for b in bases if b != "object")

    fuera: list[str] = []
    for ruta in sorted({*tests_dir.rglob("test_*.py"), *tests_dir.rglob("*_test.py")}):
        relativa = ruta.relative_to(tests_dir)
        if CARPETAS_SIN_PRUEBAS.intersection(relativa.parts):
            continue
        sin_paquete = any(not (tests_dir / padre / "__init__.py").is_file() for padre in list(relativa.parents)[:-1])
        try:
            cuerpo = ast.parse(ruta.read_text(encoding="utf-8-sig")).body
        except (OSError, ValueError, SyntaxError):
            cuerpo = []
        clases = {nodo.name: nodo for nodo in cuerpo if isinstance(nodo, ast.ClassDef)}
        estilo_pytest = any(
            isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) and nodo.name.startswith("test")
            or isinstance(nodo, ast.ClassDef) and nodo.name.startswith("Test") and not es_unittest(nodo, clases)
            for nodo in cuerpo
        )
        if sin_paquete or estilo_pytest or not ruta.name.startswith("test"):
            fuera.append(relativa.as_posix())
    return fuera


def run_project_tests(
    root: Path,
    test_cmd: str | None = None,
    lock_timeout: float = 120.0,
    no_wait: bool = False,
) -> dict[str, Any]:
    """
    Ejecuta la suite de pruebas automatizadas del proyecto o un comando explícito bajo lock.

    Si se proporciona `test_cmd`, lo ejecuta directamente. De lo contrario, detecta si
    existen archivos test_*.py o *_test.py bajo tests/ y los corre con unittest, o con
    pytest si unittest dejaría alguno fuera. Si hace falta pytest y no está instalado, falla.
    Serializa la ejecución concurrente con `FileLock(root, "test-runner")`.
    """
    effective_timeout = 0.0 if no_wait else float(lock_timeout)

    if test_cmd:
        try:
            with FileLock(root, "test-runner", timeout_s=effective_timeout, owner="verificar_dod", cmd=test_cmd):
                res = subprocess.run(
                    test_cmd,
                    shell=True,
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
        except LockBusyError as exc:
            return {
                "status": "FAIL",
                "command": test_cmd,
                "returncode": 2,
                "output_summary": str(exc),
            }
        return _resultado_tests(test_cmd, res.returncode, (res.stdout + "\n" + res.stderr).strip())

    tests_dir = root / "tests"
    has_test_files = tests_dir.is_dir() and any(
        next(tests_dir.rglob(patron), None) for patron in ("test_*.py", "*_test.py")
    )
    if not has_test_files:
        return {
            "status": "SKIP",
            "command": "",
            "returncode": 0,
            "output_summary": "No se encontraron archivos test_*.py ni *_test.py en tests/",
        }

    # unittest corre tambien donde no hay pytest y arranca antes; pytest, solo si unittest dejaria pruebas fuera.
    fuera = _invisibles_para_unittest(tests_dir)
    if _invisibles_para_unittest(tests_dir, con_dudas=True) and importlib.util.find_spec("pytest"):
        # shortcut: con tests/__init__.py, o desde una subcarpeta, pytest no encuentra los modulos de tests/: FAIL y `aviso`.
        # No retocar aqui sys.path (rompe otros casos) ni correr la suite otra vez (puede tapar una roja).
        cmd = [sys.executable, "-m", "pytest", "tests", *(f"--ignore-glob=*/{c}/*" for c in sorted(CARPETAS_SIN_PRUEBAS))]
    else:
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    command_str = subprocess.list2cmdline(cmd)
    try:
        with FileLock(root, "test-runner", timeout_s=effective_timeout, owner="verificar_dod", cmd=command_str):
            res = subprocess.run(
                cmd,
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
    except LockBusyError as exc:
        return {
            "status": "FAIL",
            "command": command_str,
            "returncode": 2,
            "output_summary": str(exc),
        }
    salida = (res.stdout + "\n" + res.stderr).strip()
    resultado = _resultado_tests(command_str, res.returncode, salida)
    if "pytest" in cmd:
        try:
            aviso = _aviso_de_modulos(resultado, salida, root)
            aviso = aviso.encode("utf-8", "replace").decode("utf-8")  # un nombre de archivo raro no se podria imprimir
        except Exception:  # un aviso que falla no puede tumbar el cierre
            aviso = ""
        if aviso:
            resultado["aviso"] = aviso
    if fuera and "unittest" in cmd:
        resultado["status"] = "FAIL"
        resultado["output_summary"] = (
            f"unittest no corre {len(fuera)} archivo(s) de prueba ({', '.join(fuera[:5])}): "
            f"instala pytest o pasa --test-cmd.\n{resultado['output_summary']}"
        )
    return resultado


def _inject_no_randomly_for_pytest(test_cmd: str) -> str:
    """Inyecta `-p no:randomly` cuando el comando invoca pytest sin esa bandera."""
    if re.search(r"\bpytest\b", test_cmd) and "-p no:randomly" not in test_cmd:
        return re.sub(r"\bpytest\b", "pytest -p no:randomly", test_cmd, count=1)
    return test_cmd


def parse_test_outcomes(output: str) -> dict[str, str]:
    """Parsea resultados individuales de pytest -v y unittest -v en {test_id: PASS|FAIL|SKIP}."""
    outcomes: dict[str, str] = {}
    pending_unittest_id: str | None = None

    pytest_verbose_re = re.compile(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")
    pytest_summary_re = re.compile(r"^(FAILED|ERROR)\s+(\S+::\S+)")
    unittest_single_re = re.compile(
        r"^([^\s(]+ \([^)]+\))\s+\.\.\.\s+(ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$"
    )
    unittest_header_re = re.compile(r"^([^\s(]+ \([^)]+\))\s*$")
    unittest_tail_re = re.compile(
        r"\.\.\.\s+(ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$"
    )
    unittest_summary_re = re.compile(r"^(FAIL|ERROR):\s+([^\s(]+ \([^)]+\))\s*$")

    def map_pytest(tok: str) -> str:
        if tok in ("PASSED", "XFAIL"):
            return "PASS"
        if tok == "SKIPPED":
            return "SKIP"
        return "FAIL"

    def map_unittest(tok: str) -> str:
        if tok == "ok" or tok == "expected failure":
            return "PASS"
        if tok.startswith("skipped"):
            return "SKIP"
        return "FAIL"

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_py_v = pytest_verbose_re.match(line)
        if m_py_v:
            outcomes[m_py_v.group(1)] = map_pytest(m_py_v.group(2))
            pending_unittest_id = None
            continue

        m_py_s = pytest_summary_re.match(line)
        if m_py_s:
            outcomes.setdefault(m_py_s.group(2), "FAIL")
            pending_unittest_id = None
            continue

        m_ut_single = unittest_single_re.match(line)
        if m_ut_single:
            outcomes[m_ut_single.group(1)] = map_unittest(m_ut_single.group(2))
            pending_unittest_id = None
            continue

        if pending_unittest_id is not None:
            m_tail = unittest_tail_re.search(line)
            if m_tail:
                outcomes[pending_unittest_id] = map_unittest(m_tail.group(1))
                pending_unittest_id = None
                continue
            pending_unittest_id = None

        m_ut_hdr = unittest_header_re.match(line)
        if m_ut_hdr:
            pending_unittest_id = m_ut_hdr.group(1)
            continue

        m_ut_sum = unittest_summary_re.match(line)
        if m_ut_sum:
            outcomes.setdefault(m_ut_sum.group(2), "FAIL")

    return outcomes


def attribute_red_tests(root: Path, base_ref: str, test_cmd: str) -> dict[str, Any]:
    """Compara tests en HEAD vs un git worktree temporal en `base_ref` y los clasifica."""
    resolved_root = Path(root).resolve()
    effective_cmd = _inject_no_randomly_for_pytest(test_cmd)

    head_proc = subprocess.run(
        effective_cmd,
        shell=True,
        cwd=str(resolved_root),
        capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )
    head_output = (head_proc.stdout + "\n" + head_proc.stderr).strip()
    head_outcomes = parse_test_outcomes(head_output)

    wt_dir = Path(tempfile.mkdtemp(prefix="ps-wt-attr-"))
    base_outcomes: dict[str, str] = {}
    base_rc = 0
    base_output = ""
    try:
        subprocess.run(
            ["git", "worktree", "add", "--detach", str(wt_dir), base_ref],
            cwd=str(resolved_root),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            check=True,
        )
        base_proc = subprocess.run(
            effective_cmd,
            shell=True,
            cwd=str(wt_dir),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
        base_rc = base_proc.returncode
        base_output = (base_proc.stdout + "\n" + base_proc.stderr).strip()
        base_outcomes = parse_test_outcomes(base_output)
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_dir)],
            cwd=str(resolved_root),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
        shutil.rmtree(wt_dir, ignore_errors=True)
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=str(resolved_root),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )

    rojo_nuevo: list[str] = []
    rojo_preexistente: list[str] = []
    verde: list[str] = []
    no_corrio: list[str] = []

    all_ids = sorted(set(head_outcomes.keys()) | set(base_outcomes.keys()))
    for tid in all_ids:
        head_st = head_outcomes.get(tid)
        base_st = base_outcomes.get(tid)
        if head_st == "FAIL":
            if base_st == "FAIL":
                rojo_preexistente.append(tid)
            else:
                rojo_nuevo.append(tid)
        elif head_st == "PASS":
            verde.append(tid)
        else:
            # SKIP o ausente en HEAD habiendo corrido en base
            no_corrio.append(tid)

    # HEAD fallo sin nombrar ningun test: error de coleccion, o el comando ni siquiera existe
    if head_proc.returncode != 0 and not rojo_nuevo and not rojo_preexistente:
        ahora, antes = contar_tests(head_output), contar_tests(base_output)
        if base_rc != 0 and ahora and antes and ahora["fallidos"] <= antes["fallidos"]:
            rojo_preexistente.append("<suite>")
        else:
            rojo_nuevo.append("<suite>")

    return {
        "status": "FAIL" if rojo_nuevo else "PASS",
        "base_ref": base_ref,
        "test_cmd": effective_cmd,
        "head_returncode": head_proc.returncode,
        "base_returncode": base_rc,
        "rojo_nuevo": rojo_nuevo,
        "rojo_preexistente": rojo_preexistente,
        "verde": verde,
        "no_corrio": no_corrio,
    }


def record_red_evidence(root: Path, tarea_id: str, test_cmd: str) -> dict[str, Any]:
    """
    Ejecuta el comando de prueba para registrar evidencia RED previa (test fallando).

    Exige un código distinto de cero y al menos un test fallido reconocido: un comando mal
    escrito o un lock ocupado también salen con error, y eso no es un test en rojo.

    Args:
        root (Path): Ruta raíz del proyecto.
        tarea_id (str): Identificador de la Tarea (ej. T12.2.1).
        test_cmd (str): Comando de prueba a ejecutar.

    Returns:
        dict[str, Any]: Diccionario con el resultado del registro RED.
    """
    test_result = run_project_tests(root, test_cmd=test_cmd)
    if test_result["returncode"] == 0:
        return {
            "status": "FAIL",
            "recorded": False,
            "tarea_id": tarea_id,
            "test_cmd": test_cmd,
            "exit_code": 0,
            "summary": test_result["output_summary"],
            "message": (
                f"El comando de prueba para {tarea_id} retornó exit code 0: "
                "el test ya pasa y no constituye evidencia RED."
            ),
        }

    conteo = test_result.get("conteo")
    if not conteo or conteo["fallidos"] == 0:
        return {
            "status": "FAIL",
            "recorded": False,
            "tarea_id": tarea_id,
            "test_cmd": test_cmd,
            "exit_code": test_result["returncode"],
            "summary": test_result["output_summary"],
            "message": (
                f"El comando para {tarea_id} falló (exit code {test_result['returncode']}), pero no se reconoce "
                "ningún test fallido en su salida, así que no es evidencia RED. Revisa el comando; se reconocen "
                "pytest, unittest, node --test, vitest, jest, playwright, cargo test, testthat, go test, mocha, dotnet test y "
                f"bun test.\n{test_result['output_summary']}"
            ),
        }

    state_path = root / TDD_STATE_REL_PATH
    record = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "test_cmd": test_cmd,
        "exit_code": test_result["returncode"],
        "tests": conteo,
        "summary": test_result["output_summary"],
    }
    with FileLock(root, "tdd-state", timeout_s=15.0, owner="verificar_dod", cmd="record_red"):
        state_data: dict[str, Any] = {}
        if state_path.is_file():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                state_data = loaded if isinstance(loaded, dict) else {}
            except ValueError:
                state_data = {}
        if not isinstance(state_data.get("tasks"), dict):
            state_data["tasks"] = {}
        state_data["tasks"][tarea_id] = record
        atomic_write_text(state_path, json.dumps(state_data, indent=2, ensure_ascii=False) + "\n")

    return {
        "status": "PASS",
        "recorded": True,
        "tarea_id": tarea_id,
        "state_path": str(state_path),
        **record,
        "message": f"Evidencia RED registrada para {tarea_id} (exit_code={test_result['returncode']}).",
    }


def check_tdd_red_evidence(root: Path, tarea_id: str) -> dict[str, Any]:
    """
    Valida que exista un registro RED previo para `tarea_id` en .project-suite/tdd-state.json.

    Args:
        root (Path): Ruta raíz del proyecto.
        tarea_id (str): Identificador de la Tarea evaluada.

    Returns:
        dict[str, Any]: Diccionario con estado ('PASS' o 'FAIL') y mensaje descriptivo.
    """
    state_path = root / TDD_STATE_REL_PATH
    if not state_path.is_file():
        return {
            "status": "FAIL",
            "message": (
                f"No existe {TDD_STATE_REL_PATH.as_posix()}; "
                f"registra evidencia RED con --record-red --tarea {tarea_id} --test-cmd \"...\"."
            ),
        }

    try:
        state_data = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "status": "FAIL",
            "message": f"Archivo {TDD_STATE_REL_PATH.as_posix()} inválido: {exc}",
        }

    tasks = state_data.get("tasks") if isinstance(state_data, dict) else None
    entry = tasks.get(tarea_id) if isinstance(tasks, dict) else None
    if not isinstance(entry, dict):
        return {
            "status": "FAIL",
            "message": f"No existe evidencia RED registrada para la tarea {tarea_id} en {TDD_STATE_REL_PATH.as_posix()}.",
        }

    exit_code = entry.get("exit_code")
    timestamp = entry.get("timestamp")
    if exit_code is None or exit_code == 0 or not timestamp:
        return {
            "status": "FAIL",
            "message": f"Registro RED inválido para {tarea_id}: se requiere exit_code != 0 y timestamp.",
        }

    return {
        "status": "PASS",
        "message": f"Evidencia RED verificada ({timestamp}, exit_code={exit_code})",
        "record": entry,
    }


def check_mediciones(root: Path, tarea_id: str) -> dict[str, Any] | None:
    """Al cerrar una Fase, exige en el registro lo que declaró medir. None si no aplica."""
    from mediciones import comprobar_fase

    if not re.fullmatch(r"[Ff]\d+", tarea_id.strip()) or not (root / "docs" / "task").is_dir():
        return None
    from tablero import resolver_objetivo, resolver_track, rutas

    try:
        archivo = resolver_objetivo(rutas(root, resolver_track(root)), tarea_id)[2]
    except SystemExit as exc:  # asi avisa tablero.py
        return {"status": "SKIP", "message": f"no pude leer la Fase: {exc}", "sin_comprobar": True}
    return comprobar_fase(root, tarea_id, archivo.read_text(encoding="utf-8-sig"))


def write_dod_receipt(
    root: Path,
    tarea_id: str,
    report: dict[str, Any],
    agent_name: str = DEFAULT_AGENT_NAME,
) -> Path:
    """
    Persiste una línea estructurada de evidencia en docs/logs/recibos/dod-receipts.jsonl.

    Args:
        root (Path): Ruta raíz del repositorio o proyecto.
        tarea_id (str): Identificador de la Tarea evaluada (ej. T5.1.1).
        report (dict[str, Any]): Reporte de verificación DoD consolidado.
        agent_name (str, opcional): Nombre del agente auditor. Por defecto 'deterministic-cli'.

    Returns:
        Path: Ruta absoluta o relativa al archivo JSONL donde se escribió el recibo.
    """
    receipts_dir = root / "docs" / "logs" / "recibos"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    receipt_file = receipts_dir / "dod-receipts.jsonl"

    items_dict = report.get("items", {})

    def extract_status(val: Any, default: str) -> str:
        if isinstance(val, dict):
            return str(val.get("status", default))
        if isinstance(val, str):
            return val
        return default

    receipt_data = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "tarea_id": tarea_id,
        "status": report.get("overall_status") or report.get("status") or "PASS",
        "items": {
            "tests": extract_status(items_dict.get("tests"), "SKIP"),
            "sintaxis": extract_status(items_dict.get("sintaxis"), "SKIP"),
            "docs_sync": extract_status(items_dict.get("docs_sync"), "SKIP"),
            "tablero": extract_status(items_dict.get("tablero"), "SKIP"),
            "tdd": extract_status(items_dict.get("tdd_red_evidence"), "SKIP"),
            "visual_gate": extract_status(items_dict.get("visual_gate"), "SKIP"),
            "mediciones": extract_status(items_dict.get("mediciones"), "SKIP"),
        },
        "agente": agent_name,
        "commit": report.get("commit"),
        "arbol_limpio": report.get("arbol_limpio"),
        "comando": (items_dict.get("tests") or {}).get("command") or None,
        "tests": (items_dict.get("tests") or {}).get("conteo"),
        "duracion_s": report.get("duracion_s"),
        "sin_comprobar": report.get("sin_comprobar", []),
    }
    if report.get("sin_pruebas"):
        receipt_data["sin_pruebas"] = report["sin_pruebas"]

    # Mismo lock que tablero.py al devolver recibos desde una worktree.
    with FileLock(root, "recibos", timeout_s=15.0, owner="verificar_dod", cmd="write_dod_receipt"):
        with open(receipt_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(receipt_data, ensure_ascii=False) + "\n")

    return receipt_file


def run_dod_verification(
    root: Path,
    tarea_id: str = "GLOBAL",
    skip_tests: bool = False,
    test_cmd: str | None = None,
    write_receipt: bool = True,
    agent_name: str = DEFAULT_AGENT_NAME,
    tdd: bool = False,
    lock_timeout: float = 120.0,
    no_wait: bool = False,
    visual_evidence: str | None = None,
    sin_pruebas: str = "",
) -> dict[str, Any]:
    """
    Orquesta todos los chequeos de calidad DoD y emite el dict consolidado de veredicto.

    Determina overall_status = 'PASS' exclusivamente si ningún ítem evaluado tiene estado 'FAIL'.
    Si overall_status es 'PASS' y write_receipt es True, emite el recibo JSONL correspondiente.

    Args:
        root (Path): Ruta raíz del repositorio o proyecto.
        tarea_id (str, opcional): Identificador de la Tarea evaluada. Por defecto 'GLOBAL'.
        skip_tests (bool, opcional): Indica si deben omitirse las pruebas. Por defecto False.
        test_cmd (str | None, opcional): Comando custom de pruebas. Por defecto None.
        write_receipt (bool, opcional): Indica si debe escribirse el recibo JSONL. Por defecto True.
        agent_name (str, opcional): Nombre del agente auditor. Por defecto 'deterministic-cli'.
        tdd (bool, opcional): Si es True, exige evidencia RED previa en .project-suite/tdd-state.json.
        lock_timeout (float, opcional): Segundos de espera del lock test-runner. Por defecto 120.0.
        no_wait (bool, opcional): Si es True, falla inmediatamente si el lock test-runner está ocupado.
        sin_pruebas (str, opcional): Motivo para cerrar sin pruebas comprobadas; queda en el recibo.

    Returns:
        dict[str, Any]: Diccionario con tarea_id, overall_status, desglose de ítems y receipt_path.
    """
    inicio = time.monotonic()
    from mutar import RESPALDO_REL, restaurar_pendiente  # aqui: mutar.py importa contar_tests de este modulo

    aviso_mutacion = restaurar_pendiente(root)
    if aviso_mutacion:
        print(f"AVISO: {aviso_mutacion}", file=sys.stderr)
    git_antes = estado_git(root)
    if (root / RESPALDO_REL / "estado.json").is_file():
        tests_res = {"status": "FAIL", "command": "", "returncode": 1, "output_summary": aviso_mutacion}
    elif skip_tests:
        tests_res = {
            "status": "SKIP",
            "command": "",
            "returncode": 0,
            "output_summary": "Pruebas omitidas por bandera --skip-tests",
        }
    else:
        tests_res = run_project_tests(
            root,
            test_cmd=test_cmd,
            lock_timeout=lock_timeout,
            no_wait=no_wait,
        )

    sin_pruebas = sin_pruebas.strip() if tests_res["status"] == "SKIP" else ""
    if tests_res["status"] == "SKIP" and not sin_pruebas:
        from repo_map import collect_source_files

        if collect_source_files(root, None, set(CODE_EXTENSIONS)):
            tests_res["status"] = "FAIL"
            tests_res["output_summary"] = (
                "Hay código y no se comprobó ninguna prueba. Pasa --test-cmd con las pruebas o, si no aplican o las "
                f"comprobaste a mano, --sin-pruebas \"<motivo>\".\n{tests_res['output_summary']}"
            )

    lint_res = check_python_syntax_clean(root)
    docs_res = check_docs_sync(root)
    board_res = check_board_sync(root)
    visual_res = check_visual_gate(root, visual_evidence=visual_evidence)
    try:
        aviso_capturas = aviso_de_capturas(root, tarea_id, visual_res["ui_files"])
    except Exception:  # un aviso que falla no puede tumbar el cierre
        aviso_capturas = ""
    if aviso_capturas:
        visual_res["aviso"] = aviso_capturas.encode("utf-8", "replace").decode("utf-8")

    items: dict[str, Any] = {
        "tests": tests_res,
        "sintaxis": lint_res,
        "docs_sync": docs_res,
        "tablero": board_res,
        "visual_gate": visual_res,
    }
    checks_to_eval = [tests_res, lint_res, docs_res, board_res, visual_res]

    if (mediciones_res := check_mediciones(root, tarea_id)) is not None:
        items["mediciones"] = mediciones_res
        checks_to_eval.append(mediciones_res)

    if tdd:
        tdd_res = check_tdd_red_evidence(root, tarea_id)
        items["tdd_red_evidence"] = tdd_res
        checks_to_eval.append(tdd_res)

    failed = any(res.get("status") == "FAIL" for res in checks_to_eval)
    overall_status = "FAIL" if failed else "PASS"

    # El script solo compila la sintaxis de Python: lint y cobertura los corre el agente.
    sin_comprobar = ["lint", "cobertura"]
    if tests_res["status"] != "PASS" and not tests_res.get("conteo"):
        sin_comprobar.insert(0, "pruebas")
    if visual_res.get("sin_comprobar"):
        sin_comprobar.append("gate visual")
    if board_res.get("sin_comprobar"):
        sin_comprobar.append("tablero")
    if (mediciones_res or {}).get("sin_comprobar"):
        sin_comprobar.append("mediciones")

    report: dict[str, Any] = {
        "tarea_id": tarea_id,
        "overall_status": overall_status,
        "sin_comprobar": sin_comprobar,
        "sin_pruebas": sin_pruebas,
        **git_antes,
        "duracion_s": round(time.monotonic() - inicio, 1),
        "items": items,
        "receipt_path": None,
    }

    if overall_status == "PASS" and write_receipt:
        receipt_path = write_dod_receipt(
            root=root,
            tarea_id=tarea_id,
            report=report,
            agent_name=agent_name,
        )
        report["receipt_path"] = str(receipt_path)

    return report


def build_cli_parser() -> argparse.ArgumentParser:
    """
    Construye y configura el analizador de argumentos de línea de comandos.

    Returns:
        argparse.ArgumentParser: Objeto analizador con las opciones soportadas.
    """
    parser = argparse.ArgumentParser(
        description="Validador determinista de Definition of Done (DoD) para project-suite.",
    )
    parser.add_argument(
        "--tarea",
        default="GLOBAL",
        help="Identificador de la Tarea evaluada (ej. T5.1.1), o de la Fase que se cierra (ej. F05). Por defecto: GLOBAL.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Ruta raíz del repositorio a verificar. Por defecto: directorio actual.",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Omite la corrida de la suite de pruebas unitarias/integración.",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Comando personalizado para correr la suite de pruebas.",
    )
    parser.add_argument(
        "--sin-pruebas",
        default="",
        metavar="MOTIVO",
        help="Permite cerrar sin pruebas comprobadas (solo documentos, corredor no reconocido); queda en el recibo.",
    )
    parser.add_argument(
        "--no-receipt",
        action="store_true",
        help="No emite el recibo JSONL aunque el resultado sea PASS.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime el resultado completo en formato JSON por stdout.",
    )
    parser.add_argument(
        "--record-red",
        action="store_true",
        help="Ejecuta --test-cmd exigiendo al menos un test fallido y registra evidencia RED en .project-suite/tdd-state.json.",
    )
    parser.add_argument(
        "--tdd",
        action="store_true",
        help="Activa el check tdd_red_evidence exigiendo evidencia RED previa para --tarea.",
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=120.0,
        help="Segundos maximos de espera para el lock test-runner (default: 120.0).",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Falla inmediatamente si el lock test-runner esta ocupado.",
    )
    parser.add_argument(
        "--atribuir-rojos",
        action="store_true",
        help="Compara tests fallidos en HEAD contra --base mediante un worktree temporal.",
    )
    parser.add_argument(
        "--base",
        default="HEAD~1",
        help="Referencia base de git para --atribuir-rojos (default: HEAD~1).",
    )
    parser.add_argument(
        "--visual-evidence",
        default=None,
        help="Archivo de evidencia visual/DOM (salida de browser_check.mjs --out-json) exigido cuando el diff toca archivos UI.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """
    Punto de entrada de línea de comandos para la validación determinista de DoD.

    Args:
        argv (list[str] | None, opcional): Lista de argumentos CLI. Por defecto None (sys.argv[1:]).

    Returns:
        int: Código de salida 0 si overall_status es 'PASS', o 1 si es 'FAIL'.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = build_cli_parser()
    args = parser.parse_args(argv)

    root_path = Path(args.root).resolve()
    if not root_path.exists():
        print(f"ERROR: La ruta raíz especificada no existe: {root_path}", file=sys.stderr)
        return 1

    if args.atribuir_rojos:
        if not args.test_cmd:
            err_msg = "ERROR: --atribuir-rojos requiere especificar --test-cmd \"<comando>\"."
            if args.json:
                print(json.dumps({"status": "FAIL", "message": err_msg}, indent=2, ensure_ascii=False))
            else:
                print(err_msg, file=sys.stderr)
            return 1
        try:
            attr_res = attribute_red_tests(root=root_path, base_ref=args.base, test_cmd=args.test_cmd)
        except Exception as exc:
            err_msg = f"ERROR ejecutando atribucion de rojos contra {args.base}: {exc}"
            if args.json:
                print(json.dumps({"status": "FAIL", "message": err_msg}, indent=2, ensure_ascii=False))
            else:
                print(err_msg, file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(attr_res, indent=2, ensure_ascii=False))
        else:
            print(f"Atribucion de rojos (base={attr_res['base_ref']}):")
            print(f"  - rojo_nuevo ({len(attr_res['rojo_nuevo'])}): {', '.join(attr_res['rojo_nuevo']) or 'ninguno'}")
            print(f"  - rojo_preexistente ({len(attr_res['rojo_preexistente'])}): {', '.join(attr_res['rojo_preexistente']) or 'ninguno'}")
            print(f"  - verde ({len(attr_res['verde'])})")
            print(f"  - no_corrio ({len(attr_res['no_corrio'])})")
        return 1 if attr_res["rojo_nuevo"] else 0

    if args.record_red:
        if not args.test_cmd:
            err_msg = "ERROR: --record-red requiere especificar --test-cmd \"<comando>\"."
            if args.json:
                print(json.dumps({
                    "status": "FAIL",
                    "recorded": False,
                    "tarea_id": args.tarea,
                    "message": err_msg,
                }, indent=2, ensure_ascii=False))
            else:
                print(err_msg, file=sys.stderr)
            return 1

        red_res = record_red_evidence(root=root_path, tarea_id=args.tarea, test_cmd=args.test_cmd)
        if args.json:
            print(json.dumps(red_res, indent=2, ensure_ascii=False))
        else:
            stream = sys.stdout if red_res["status"] == "PASS" else sys.stderr
            print(red_res["message"], file=stream)
        return 0 if red_res["status"] == "PASS" else 1

    report = run_dod_verification(
        root=root_path,
        tarea_id=args.tarea,
        skip_tests=args.skip_tests,
        test_cmd=args.test_cmd,
        write_receipt=not args.no_receipt,
        tdd=args.tdd,
        lock_timeout=args.lock_timeout,
        no_wait=args.no_wait,
        visual_evidence=args.visual_evidence,
        sin_pruebas=args.sin_pruebas,
    )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        items = report["items"]
        lint_info = items["sintaxis"]
        docs_info = items["docs_sync"]
        board_info = items["tablero"]
        tests_info = items["tests"]

        print("=" * 70)
        print(f"Definition of Done: {report['tarea_id']}")
        print("=" * 70)
        print("Evaluación de Calidad:")
        print(f"  [{lint_info['status']}] Sintaxis Python ({lint_info['checked_files']} archivos)")
        if lint_info.get("errors"):
            for err in lint_info["errors"]:
                print(f"      - {err}")

        print(f"  [{docs_info['status']}] Sincronización documental")
        for doc_key, doc_status in docs_info.get("checks", {}).items():
            print(f"      * {doc_key}: {doc_status}")
        if docs_info.get("errors"):
            for err in docs_info["errors"]:
                print(f"      - {err}")

        print(f"  [{board_info['status']}] Coherencia de tablero ({board_info.get('message', '')})")
        print(f"  [{tests_info['status']}] Suite de pruebas ({tests_info.get('command') or 'ninguno'})")
        conteo = tests_info.get("conteo")
        if conteo:
            print(f"      * {conteo['corridos']} corridos, {conteo['fallidos']} fallidos, {conteo['omitidos']} omitidos")
        elif tests_info["status"] != "PASS":
            print(f"      * {report['sin_pruebas'] or (tests_info['output_summary'] or 'sin salida').splitlines()[0]}")
        if tests_info.get("aviso"):
            print(f"      * AVISO: {tests_info['aviso']}")
        if "tdd_red_evidence" in items:
            tdd_info = items["tdd_red_evidence"]
            print(f"  [{tdd_info['status']}] Evidencia TDD RED ({tdd_info.get('message', '')})")
        if "visual_gate" in items:
            visual_info = items["visual_gate"]
            print(f"  [{visual_info['status']}] Gate visual ({visual_info.get('message', '')})")
            if visual_info.get("aviso"):
                print(f"      * AVISO: {visual_info['aviso']}")

        if "mediciones" in items:
            print(f"  [{items['mediciones']['status']}] Mediciones ({items['mediciones']['message']})")

        print("-" * 70)
        pendientes = report["sin_comprobar"]
        aviso = f" con {len(pendientes)} sin comprobar ({', '.join(pendientes)})" if pendientes else ""
        print(f"VEREDICTO FINAL: {report['overall_status']}{aviso}")
        if report.get("receipt_path"):
            print(f"Recibo emitido: {report['receipt_path']}")
        else:
            print("Recibo: No emitido")
        print("=" * 70)

    return 0 if report["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
