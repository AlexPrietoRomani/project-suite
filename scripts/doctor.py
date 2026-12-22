#!/usr/bin/env python3
"""Diagnostico de project-suite en un repo y activacion minima sin scaffolding.

Run: python scripts/doctor.py [--root DIR] [--activar [MODO]]
Sin --activar solo lee. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MODOS = ("estricto", "relajado", "delegacion-total", "off")


def _git(root: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def _estado_ignorado(root: Path) -> bool:
    # Ruta de un archivo de dentro: `.project-suite/` como patron no casa con una carpeta que aun no existe.
    return _git(root, "check-ignore", ".project-suite/mode") is not None


def _texto(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").lstrip("\ufeff")


def _skills_duplicadas(root: Path) -> tuple[list[str], list[str]]:
    """Skills del plugin copiadas en .claude/skills: (identicas, distintas)."""
    iguales, distintas = [], []
    for copia in sorted((root / ".claude" / "skills").glob("*/SKILL.md")):
        original = PLUGIN_ROOT / "skills" / copia.parent.name / "SKILL.md"
        if original.is_file() and original.resolve() != copia.resolve():
            (iguales if _texto(original) == _texto(copia) else distintas).append(copia.parent.name)
    return iguales, distintas


def _estado_grafo(root: Path) -> str:
    db = root / ".project-suite" / "codegraph.db"
    if not db.is_file():
        return "sin indexar (opcional)"
    conn = None
    try:
        conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        fila = conn.execute("SELECT value FROM meta WHERE key = 'last_head'").fetchone()
    except sqlite3.Error as exc:
        return f"no se pudo leer: {exc}"
    finally:
        if conn is not None:
            conn.close()
    if not fila:
        return "indexado, sin commit de referencia"
    if fila[0] == _git(root, "rev-parse", "HEAD"):
        return "al dia con HEAD"
    detras = _git(root, "rev-list", "--count", f"{fila[0]}..HEAD")
    return f"{detras} commits detras de HEAD" if detras else "indexado en un commit que ya no existe aqui"


def diagnosticar(root: Path) -> list[tuple[str, str, str]]:
    """Filas (nivel, tema, detalle); nivel es OK, INFO o AVISO. No escribe nada."""
    filas: list[tuple[str, str, str]] = []
    version = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    filas.append(("INFO", "plugin", f"{version} en {PLUGIN_ROOT}"))

    archivo_modo = root / ".project-suite" / "mode"
    con_plan = any((root / "docs" / "plan").glob("**/plan_maestro.md"))
    if archivo_modo.is_file():
        modo = _texto(archivo_modo).strip().lower()
        filas.append(("OK", "modo", modo) if modo in MODOS
                     else ("AVISO", "modo", f"'{modo}' no es valido; usa {', '.join(MODOS)}"))
    elif con_plan:
        filas.append(("INFO", "modo", "sin archivo de modo: hay plan, asi que arranca en estricto"))
    else:
        filas.append(("INFO", "modo", "project-suite no esta activo aqui (doctor.py --activar)"))

    if _git(root, "rev-parse", "--git-dir") is None:
        filas.append(("AVISO", "git", "no es un repo git"))
    elif _estado_ignorado(root):
        filas.append(("OK", "ignore", ".project-suite/ no entra en los commits"))
    elif (root / ".project-suite").is_dir():
        filas.append(("AVISO", "ignore", ".project-suite/ no esta ignorado: puede colarse en un commit"))

    con_tablero = (root / "docs" / "task").is_dir()
    filas.append(("INFO", "docs", f"plan: {'si' if con_plan else 'no'}; tablero: {'si' if con_tablero else 'no'}"))
    filas.append(("INFO", "grafo", _estado_grafo(root)))
    reglas = (root / ".project-suite" / "reglas.md").is_file()
    filas.append(("INFO", "reglas", ".project-suite/reglas.md presente" if reglas else "sin .project-suite/reglas.md (opcional)"))

    iguales, distintas = _skills_duplicadas(root)
    if iguales:
        filas.append(("AVISO", "skills", f"copias identicas al plugin en .claude/skills, sobran: {', '.join(iguales)}"))
    if distintas:
        filas.append(("AVISO", "skills", f"copias distintas al plugin en .claude/skills, revisa antes de quitar: {', '.join(distintas)}"))
    return filas


def activar(root: Path, modo: str) -> str:
    """Crea solo .project-suite/mode y lo ignora localmente. No toca un modo ya elegido."""
    comun = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if comun is None:
        raise SystemExit("no es un repo git: activa project-suite en la raiz de un repo.")
    archivo_modo = root / ".project-suite" / "mode"
    if archivo_modo.is_file():
        return f"ya estaba activo en modo {_texto(archivo_modo).strip()}; cambialo con /modo."
    if not _estado_ignorado(root):
        exclude = Path(comun) / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        previo = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        separador = "" if not previo or previo.endswith("\n") else "\n"
        exclude.write_text(f"{previo}{separador}.project-suite/\n", encoding="utf-8")
    archivo_modo.parent.mkdir(exist_ok=True)
    archivo_modo.write_text(modo, encoding="utf-8")
    return f"activado en modo {modo}. No se creo ningun documento."


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Diagnostica project-suite en un repo; --activar lo enciende sin crear docs.")
    ap.add_argument("--root", default=".", help="raiz del repo (default: directorio actual)")
    ap.add_argument("--activar", nargs="?", const="relajado", choices=MODOS, metavar="MODO",
                    help=f"crea .project-suite/mode (default: relajado; opciones: {', '.join(MODOS)})")
    a = ap.parse_args(argv)

    raiz = Path(_git(Path(a.root), "rev-parse", "--show-toplevel") or a.root).resolve()
    if a.activar:
        print(activar(raiz, a.activar))
    for nivel, tema, detalle in diagnosticar(raiz):
        print(f"[{nivel:<5}] {tema}: {detalle}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
