#!/usr/bin/env python3
"""Ejecutor determinista de prueba de mutacion puntual para project-suite.

Aplica una mutacion unica (target -> replacement) sobre un archivo, ejecuta una
suite de pruebas esperando que falle (mutante muerto = PASS), y restaura siempre
el contenido byte-a-byte original en un bloque try...finally.

Codigos de salida:
    - 0: Mutante muerto (las pruebas fallaron como se esperaba).
    - 1: Mutante sobrevivio (las pruebas pasaron a pesar de la mutacion) o error I/O.
    - 2: Target ausente (0 ocurrencias) o ambiguo (>1 ocurrencias); no toca el archivo.

Biblioteca estandar de Python exclusivamente.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any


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


def run_mutation_check(
    root: Path,
    file_path: Path,
    target: str,
    replacement: str,
    test_cmd: str,
) -> tuple[int, dict[str, Any]]:
    """Ejecuta una mutacion puntual controlada y restaura el archivo original siempre."""
    resolved_root = Path(root).resolve()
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

    mutated_text = original_text.replace(target, replacement, 1)
    try:
        resolved_file.write_bytes(mutated_text.encode("utf-8"))
        proc = subprocess.run(
            test_cmd,
            shell=True,
            cwd=str(resolved_root),
            capture_output=True,
            text=True,
        )
    finally:
        resolved_file.write_bytes(original_bytes)

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    summary = combined[-500:].strip() if len(combined) > 500 else combined
    killed = proc.returncode != 0
    return (0 if killed else 1), {
        "status": "PASS" if killed else "FAIL",
        "killed": killed,
        "file": str(resolved_file),
        "line": occurrence_lines[0],
        "test_cmd": test_cmd,
        "test_returncode": proc.returncode,
        "output_summary": summary,
        "message": (
            f"Mutante MUERTO en linea {occurrence_lines[0]} (tests fallaron con codigo {proc.returncode})."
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
