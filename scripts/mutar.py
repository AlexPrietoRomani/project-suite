#!/usr/bin/env python3
"""Ejecutor determinista de prueba de mutacion puntual para project-suite.

Aplica una mutacion unica (target -> replacement) sobre un archivo, ejecuta una
suite de pruebas esperando que falle (mutante muerto = PASS), y restaura siempre
el contenido byte-a-byte original en un bloque try...finally. Si matan el proceso a
mitad, el original queda en .project-suite/mutacion/ y la siguiente corrida de este
script o de verificar_dod.py lo devuelve.

Codigos de salida:
    - 0: Mutante muerto (las pruebas fallaron como se esperaba).
    - 1: Mutante sobrevivio (las pruebas pasaron a pesar de la mutacion) o error I/O.
    - 2: Target ausente (0 ocurrencias) o ambiguo (>1 ocurrencias), u otra mutacion en curso; no toca el archivo.
    - 3: Sin veredicto: las pruebas no pasan sin mutar, o su salida no permite saber si fallo un test.

Biblioteca estandar de Python exclusivamente.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from locks import FileLock, LockBusyError, atomic_write_text  # noqa: E402
from verificar_dod import contar_tests  # noqa: E402

RESPALDO_REL = Path(".project-suite") / "mutacion"
LOCK_MUTACION = "mutacion"


def find_target_lines(content: str, target: str) -> list[int]:
    """Localiza los numeros de linea (base 1) de todas las ocurrencias de `target`."""
    if not target:
        return []
    lines: list[int] = []
    start = 0
    while True:
        idx = content.find(target, start)
        if idx == -1:
            break
        lines.append(content[:idx].count("\n") + 1)
        start = idx + len(target)
    return lines


def restaurar_pendiente(root: Path) -> str:
    """Devuelve el archivo que dejo mutado una corrida interrumpida; '' si no habia nada.

    Si el archivo ya no es el mutado, alguien lo edito despues: no lo pisa y dice donde esta el original.
    """
    root = Path(root).resolve()
    if not (root / RESPALDO_REL / "estado.json").is_file():
        return ""
    try:
        with FileLock(root, LOCK_MUTACION, timeout_s=0, owner="mutar", cmd="restaurar"):
            return _restaurar(root)
    except LockBusyError:
        return "hay una mutacion en curso: el codigo esta mutado y un test rojo puede venir de ahi."


def _restaurar(root: Path) -> str:
    carpeta = root / RESPALDO_REL
    estado, original = carpeta / "estado.json", carpeta / "original.bin"
    try:
        datos = json.loads(estado.read_text(encoding="utf-8"))
        archivo = Path(datos["archivo"])
        contenido = original.read_bytes()
        actual = archivo.read_bytes() if archivo.is_file() else b""
    except (OSError, ValueError, KeyError) as exc:
        return f"quedo una mutacion a medias y no se pudo leer su respaldo en {carpeta}: {exc}"
    if actual != contenido:
        if hashlib.sha256(actual).hexdigest() != datos.get("sha256_mutado"):
            return f"{archivo} cambio despues de una mutacion interrumpida; el original esta en {original}. Compara y borra {carpeta}."
        archivo.write_bytes(contenido)
    estado.unlink()
    original.unlink(missing_ok=True)
    return "" if actual == contenido else f"{archivo} seguia mutado por una corrida interrumpida; se restauro."


def _correr(test_cmd: str, root: Path) -> tuple[int, str]:
    # Sin .pyc: Python los valida por segundo y tamano, y `a - b` escrito en el mismo segundo que `a + b` usaria el viejo.
    proc = subprocess.run(
        test_cmd, shell=True, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def run_mutation_check(
    root: Path,
    file_path: Path,
    target: str,
    replacement: str,
    test_cmd: str,
) -> tuple[int, dict[str, Any]]:
    """Ejecuta una mutacion puntual controlada y restaura el archivo original siempre."""
    resolved_root = Path(root).resolve()
    try:
        with FileLock(resolved_root, LOCK_MUTACION, timeout_s=0, owner="mutar", cmd=test_cmd):
            if (resolved_root / RESPALDO_REL / "estado.json").is_file():
                aviso = _restaurar(resolved_root)
                if (resolved_root / RESPALDO_REL / "estado.json").is_file():
                    return 1, {"status": "ERROR", "killed": False, "message": aviso}
                print(f"AVISO: {aviso}", file=sys.stderr)
            return _mutar(resolved_root, file_path, target, replacement, test_cmd)
    except LockBusyError as exc:
        return 2, {"status": "ERROR", "killed": False, "message": f"Otra mutacion en curso: {exc}"}


def _mutar(
    resolved_root: Path,
    file_path: Path,
    target: str,
    replacement: str,
    test_cmd: str,
) -> tuple[int, dict[str, Any]]:
    candidate = Path(file_path)
    resolved_file = candidate.resolve() if candidate.is_absolute() else (resolved_root / candidate).resolve()

    if not resolved_file.is_file():
        return 1, {
            "status": "ERROR",
            "killed": False,
            "file": str(resolved_file),
            "message": f"Archivo no encontrado: {resolved_file}",
        }

    original_bytes = resolved_file.read_bytes()
    original_text = original_bytes.decode("utf-8")
    occurrence_lines = find_target_lines(original_text, target)

    if len(occurrence_lines) != 1:
        reason = "no se encontro" if len(occurrence_lines) == 0 else f"es ambiguo ({len(occurrence_lines)} ocurrencias)"
        return 2, {
            "status": "INVALID_TARGET",
            "killed": False,
            "file": str(resolved_file),
            "occurrences": len(occurrence_lines),
            "lines": occurrence_lines,
            "message": (
                f"Target {reason} en {resolved_file}; "
                f"lineas encontradas: {occurrence_lines}. No se modifico el archivo."
            ),
        }

    def sin_veredicto(motivo: str, codigo: int, salida: str) -> tuple[int, dict[str, Any]]:
        return 3, {
            "status": "INCONCLUSO",
            "killed": False,
            "file": str(resolved_file),
            "test_cmd": test_cmd,
            "test_returncode": codigo,
            "output_summary": salida[-500:].strip(),
            "message": f"SIN VEREDICTO: {motivo}\n{salida[-500:].strip()}",
        }

    mutated_bytes = original_text.replace(target, replacement, 1).encode("utf-8")
    if resolved_file.suffix == ".py":
        try:
            compile(mutated_bytes, str(resolved_file), "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as exc:
            return sin_veredicto(f"el reemplazo no compila ({exc}): cualquier test caeria.", 1, "")

    returncode, combined = _correr(test_cmd, resolved_root)
    if returncode != 0:
        return sin_veredicto(f"las pruebas ya fallan sin mutar (codigo {returncode}); corrige el comando o el test.", returncode, combined)

    carpeta = resolved_root / RESPALDO_REL
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / ".gitignore").write_text("*\n", encoding="utf-8")
    (carpeta / "original.bin").write_bytes(original_bytes)
    atomic_write_text(carpeta / "estado.json", json.dumps(
        {"archivo": str(resolved_file), "sha256_mutado": hashlib.sha256(mutated_bytes).hexdigest()}, ensure_ascii=False,
    ))
    try:
        resolved_file.write_bytes(mutated_bytes)
        returncode, combined = _correr(test_cmd, resolved_root)
    finally:
        resolved_file.write_bytes(original_bytes)
        (carpeta / "estado.json").unlink(missing_ok=True)
        (carpeta / "original.bin").unlink(missing_ok=True)

    summary = combined[-500:].strip()
    killed = returncode != 0
    conteo = contar_tests(combined)
    if killed and not (conteo and conteo["fallidos"]):
        return sin_veredicto(f"el comando fallo con la mutacion (codigo {returncode}), pero no se reconoce ningun test fallido.", returncode, combined)
    return (0 if killed else 1), {
        "status": "PASS" if killed else "FAIL",
        "killed": killed,
        "file": str(resolved_file),
        "line": occurrence_lines[0],
        "test_cmd": test_cmd,
        "test_returncode": returncode,
        "output_summary": summary,
        "message": (
            f"Mutante MUERTO en linea {occurrence_lines[0]} (tests fallaron con codigo {returncode})."
            if killed
            else f"Mutante SOBREVIVIO en linea {occurrence_lines[0]} (tests pasaron con codigo 0)."
        ),
    }


def build_cli_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para scripts/mutar.py."""
    parser = argparse.ArgumentParser(
        description="Prueba de mutacion puntual determinista con restauracion garantizada."
    )
    parser.add_argument("--file", required=True, help="Ruta al archivo objetivo (relativa a --root o absoluta).")
    parser.add_argument("--target", required=True, help="Fragmento exacto unico a mutar.")
    parser.add_argument("--replacement", required=True, help="Reemplazo mutado a inyectar temporalmente.")
    parser.add_argument("--test-cmd", required=True, help="Comando de pruebas que debe detectar la mutacion.")
    parser.add_argument("--root", default=".", help="Raiz del proyecto (por defecto: directorio actual).")
    parser.add_argument("--json", action="store_true", help="Emite el resultado en formato JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de scripts/mutar.py."""
    parser = build_cli_parser()
    args = parser.parse_args(argv)

    exit_code, payload = run_mutation_check(
        root=Path(args.root),
        file_path=Path(args.file),
        target=args.target,
        replacement=args.replacement,
        test_cmd=args.test_cmd,
    )
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        stream = sys.stdout if exit_code == 0 else sys.stderr
        print(payload["message"], file=stream)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
