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
import uuid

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


def inicio_de_proceso(pid: int) -> str:
    """Marca de arranque del proceso; '' si no se puede saber. Distingue un PID que el sistema reutilizo."""
    try:
        if sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return ""
            try:
                tiempos = [ctypes.c_ulonglong() for _ in range(4)]
                ok = kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in tiempos))
                return str(tiempos[0].value) if ok else ""
            finally:
                kernel32.CloseHandle(handle)
        stat = Path(f"/proc/{int(pid)}/stat")
        if stat.exists():
            return stat.read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()[19]
        return subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}, timeout=5).stdout.strip()
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return ""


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


MAX_RESPALDOS = 20


def respaldar(raiz: Path | str, archivo: Path | str) -> Path | None:
    """Copia `archivo` a .project-suite/respaldos/ antes de reescribirlo.

    Plan y tablero suelen estar fuera de git, asi que esta es su unica historia. No repite
    una copia identica a la ultima y conserva las MAX_RESPALDOS mas recientes por archivo.
    El hook PreToolUse (hooks/project-suite-guardrails.js) usa el mismo esquema de nombres.
    """
    try:
        return _respaldar(Path(raiz).resolve(), Path(archivo).resolve())
    except (OSError, ValueError) as exc:  # un respaldo fallido nunca impide guardar
        print(f"AVISO: no se pudo respaldar {archivo}: {exc}", file=sys.stderr)
        return None


def _respaldar(raiz: Path, archivo: Path) -> Path | None:
    if not archivo.is_file():
        return None
    carpeta = raiz / ".project-suite" / "respaldos" / archivo.relative_to(raiz).as_posix().replace("/", "__")
    carpeta.mkdir(parents=True, exist_ok=True)
    ignorar = carpeta.parent / ".gitignore"  # hay repos que versionan .project-suite/
    if not ignorar.exists():
        ignorar.write_text("*\n", encoding="utf-8")
    previos = sorted(carpeta.glob("*.bak"))
    contenido = archivo.read_bytes()
    if previos and previos[-1].read_bytes() == contenido:
        return previos[-1]
    destino = carpeta / f"{time.time_ns() // 1_000_000}.bak"
    destino.write_bytes(contenido)
    for viejo in previos[: max(0, len(previos) + 1 - MAX_RESPALDOS)]:
        viejo.unlink(missing_ok=True)
    return destino


def dueno_vivo(info: dict[str, Any]) -> bool:
    """True si el proceso que tomo el lock sigue vivo y no es otro con el mismo PID."""
    if not is_pid_alive(info.get("pid")):
        return False
    esperado = info.get("inicio")
    actual = inicio_de_proceso(info["pid"]) if esperado else ""
    return not actual or actual == esperado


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
        self._token = ""

    def _read_lock_info(self) -> dict[str, Any]:
        """Lee el contenido JSON del lock existente de forma tolerante."""
        try:
            raw = self.lock_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _es_huerfano(self) -> bool:
        """True si el dueno ya no existe, o si el archivo quedo a medio escribir hace rato."""
        info = self._read_lock_info()
        if info.get("pid") is not None:
            return not dueno_vivo(info)
        try:
            self.lock_path.read_bytes()  # ilegible (otro proceso lo esta tocando) no es lo mismo que corrupto
            return time.time() - self.lock_path.stat().st_mtime >= 1.0
        except OSError:
            return False

    def _try_cleanup_orphan(self) -> bool:
        """Borra el lock huerfano. Solo un proceso limpia a la vez, para no borrar el lock que otro acaba de tomar."""
        if not self._es_huerfano():
            return False
        guardia = self.lock_path.with_name(self.lock_path.name + ".limpieza")
        try:
            os.close(os.open(str(guardia), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
        except OSError:
            try:
                if time.time() - guardia.stat().st_mtime > 10.0:  # el que limpiaba murio a medias
                    guardia.unlink(missing_ok=True)
            except OSError:
                pass
            return False
        try:
            if not self._es_huerfano():
                return False
            self.lock_path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
        finally:
            try:
                guardia.unlink(missing_ok=True)
            except OSError:
                pass

    def acquire(self) -> "FileLock":
        """Adquiere el lock respetando timeout_s (0 = --no-wait) y limpiando huerfanos."""
        self.locks_dir.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, self.timeout_s)
        self._token = uuid.uuid4().hex
        payload = json.dumps(
            {
                "pid": os.getpid(),
                "inicio": inicio_de_proceso(os.getpid()),
                "token": self._token,
                "owner": self.owner,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
                "cmd": self.cmd,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        while True:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except (FileExistsError, PermissionError) as exc:
                # En Windows, crear sobre un archivo que se esta borrando da PermissionError.
                if isinstance(exc, PermissionError) and sys.platform != "win32":
                    raise
                if self._try_cleanup_orphan() or (isinstance(exc, FileExistsError) and not self.lock_path.exists()):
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
        """Libera el lock unicamente si es el que tomo este objeto."""
        if not self._acquired:
            return
        self._acquired = False
        for _ in range(40):  # En Windows, un lector con el archivo abierto impide borrarlo un instante.
            if self._read_lock_info().get("token") not in (None, self._token):
                return
            try:
                self.lock_path.unlink(missing_ok=True)
                return
            except OSError as exc:
                error = exc
                time.sleep(0.05)
        print(f"AVISO: no se pudo liberar {self.lock_path}: {error}. Se libera solo al terminar este proceso.",
              file=sys.stderr)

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
    parser.add_argument(
        "--global",
        dest="machine",
        action="store_true",
        help="Lock comun a todos los repos de esta maquina (~/.project-suite/locks). El comando corre en --root.",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--run", help="Comando a ejecutar mientras se mantiene el lock.")
    action.add_argument("--status", action="store_true", help="Dice quien tiene el lock, sin tomarlo ni liberarlo.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de scripts/locks.py."""
    parser = build_cli_parser()
    args = parser.parse_args(argv)

    root_path = Path(args.root).resolve()
    timeout_s = 0.0 if args.no_wait else args.timeout
    lock_root = Path.home() if args.machine else root_path
    if args.status:
        info = FileLock(root=lock_root, name=args.name)._read_lock_info()
        if info and dueno_vivo(info):
            print(f"OCUPADO por {info.get('owner')} (PID {info.get('pid')}) desde {info.get('acquired_at')}: {info.get('cmd')}")
        else:
            print("LIBRE")
        return 0
    try:
        with FileLock(
            root=lock_root,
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
