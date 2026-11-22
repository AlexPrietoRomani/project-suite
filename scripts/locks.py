#!/usr/bin/env python3
"""Mecanismo de locks atomicos por archivo y escritura segura para project-suite.

Provee locks cooperativos basados en `os.open(..., os.O_CREAT | os.O_EXCL)` bajo
`<root>/.project-suite/locks/<name>.lock` con deteccion de PIDs muertos multiplataforma
(Windows API via ctypes y POSIX os.kill), limpieza automatica de locks huerfanos y
escritura atomica con archivo temporal + os.replace.

Biblioteca estandar de Python exclusivamente (cero dependencias externas).
"""

from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

STILL_ACTIVE = 259
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ERROR_ACCESS_DENIED = 5
LOCKS_REL_DIR = Path(".project-suite") / "locks"


class LockBusyError(RuntimeError):
    """Error lanzado cuando un lock esta ocupado y no puede adquirirse a tiempo."""


class ConcurrentModificationError(RuntimeError):
    """Error lanzado cuando un archivo cambio en disco frente al hash esperado."""


def is_pid_alive(pid: int) -> bool:
    """Determina si un proceso con el PID indicado sigue activo en el sistema."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False

    if pid_int <= 0:
        return False

    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
        if not handle:
            last_err = ctypes.get_last_error()
            return last_err == ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid_int, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _sanitize_lock_name(name: str) -> str:
    """Normaliza el nombre del lock a un identificador seguro para nombre de archivo."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip())
    return cleaned or "default"


def atomic_write_text(
    path: Path | str,
    text: str,
    encoding: str = "utf-8",
    expected_sha256: str | None = None,
    retries: int = 5,
    retry_delay_s: float = 0.05,
) -> Path:
    """Escribe texto de forma atomica via archivo temporal + os.replace con retry en Windows."""
    import hashlib

    target = Path(path)
    if expected_sha256 is not None:
        if target.exists():
            current_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        else:
            current_hash = ""
        if current_hash != expected_sha256:
            raise ConcurrentModificationError(
                f"Modificacion concurrente detectada en {target}: hash actual difiere del esperado."
            )

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())

        last_exc: OSError | None = None
        for attempt in range(max(1, retries)):
            try:
                os.replace(tmp_path, target)
                return target
            except PermissionError as exc:
                last_exc = exc
                time.sleep(retry_delay_s * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return target


class FileLock:
    """Context manager de lock cooperativo atomico sobre disco."""

    def __init__(
        self,
        root: Path | str,
        name: str,
        timeout_s: float = 60.0,
        poll_s: float = 0.1,
        owner: str = "",
        cmd: str = "",
    ) -> None:
        self.root = Path(root)
        self.name = name
        self.timeout_s = float(timeout_s)
        self.poll_s = max(0.01, float(poll_s))
        self.owner = owner or f"pid-{os.getpid()}"
        self.cmd = cmd
        self.locks_dir = self.root / LOCKS_REL_DIR
        self.lock_path = self.locks_dir / f"{_sanitize_lock_name(name)}.lock"
        self._acquired = False

    def _read_lock_info(self) -> dict[str, Any]:
        """Lee el contenido JSON del lock existente de forma tolerante."""
        try:
            raw = self.lock_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _try_cleanup_orphan(self) -> bool:
        """Limpia el lock si su PID dueno esta muerto o si el lock esta corrupto y viejo."""
        info = self._read_lock_info()
        pid = info.get("pid")
        if pid is not None:
            if not is_pid_alive(pid):
                try:
                    self.lock_path.unlink(missing_ok=True)
                    return True
                except OSError:
                    return False
            return False

        # Lock sin JSON valido (posible corte abrupto); esperar breve margen antes de limpiar
        try:
            age_s = time.time() - self.lock_path.stat().st_mtime
            if age_s >= 1.0:
                self.lock_path.unlink(missing_ok=True)
                return True
        except OSError:
            return True
        return False

    def acquire(self) -> "FileLock":
        """Adquiere el lock respetando timeout_s (0 = --no-wait) y limpiando huerfanos."""
        self.locks_dir.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, self.timeout_s)
        payload = json.dumps(
            {
                "pid": os.getpid(),
                "owner": self.owner,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
                "cmd": self.cmd,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        while True:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                if self._try_cleanup_orphan():
                    continue
                info = self._read_lock_info()
                holder_pid = info.get("pid", "desconocido")
                holder_owner = info.get("owner", "desconocido")
                if self.timeout_s <= 0:
                    raise LockBusyError(
                        f"Lock '{self.name}' ocupado por PID {holder_pid} (owner={holder_owner})."
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LockBusyError(
                        f"Timeout ({self.timeout_s}s) esperando lock '{self.name}' "
                        f"(ocupado por PID {holder_pid}, owner={holder_owner})."
                    )
                time.sleep(min(self.poll_s, remaining))
                continue

            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
            self._acquired = True
            return self

    def release(self) -> None:
        """Libera el lock unicamente si pertenece al proceso actual."""
        if not self._acquired:
            return
        try:
            info = self._read_lock_info()
            if not info or info.get("pid") == os.getpid():
                self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass
        finally:
            self._acquired = False

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()


def build_cli_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para scripts/locks.py."""
    parser = argparse.ArgumentParser(
        description="Ejecuta comandos bajo un lock cooperativo atomico de project-suite."
    )
    parser.add_argument("--name", required=True, help="Nombre logico del lock (ej. test-runner, board).")
    parser.add_argument("--root", default=".", help="Raiz del proyecto (por defecto: directorio actual).")
    wait_group = parser.add_mutually_exclusive_group()
    wait_group.add_argument("--timeout", type=float, default=60.0, help="Segundos maximos de espera (default: 60).")
    wait_group.add_argument("--no-wait", action="store_true", help="Falla inmediatamente con codigo 2 si esta ocupado.")
    parser.add_argument("--owner", default="", help="Identificador opcional del propietario del lock.")
    parser.add_argument("--run", required=True, help="Comando a ejecutar mientras se mantiene el lock.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de scripts/locks.py."""
    parser = build_cli_parser()
    args = parser.parse_args(argv)

    root_path = Path(args.root).resolve()
    timeout_s = 0.0 if args.no_wait else args.timeout
    try:
        with FileLock(
            root=root_path,
            name=args.name,
            timeout_s=timeout_s,
            owner=args.owner,
            cmd=args.run,
        ):
            proc = subprocess.run(args.run, shell=True, cwd=str(root_path))
            return proc.returncode
    except LockBusyError as exc:
        print(f"LOCK OCUPADO: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
