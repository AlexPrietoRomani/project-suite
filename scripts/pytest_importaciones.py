"""Complemento de pytest para verificar_dod.py: ¿todos los fallos son por no encontrar un módulo de la raíz?

Mira la excepción de cada prueba, no el texto de la salida: un registro o un `print` pueden nombrar un ImportError.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any


class Importaciones:
    """Escribe el motivo en `aviso` solo si cada fallo es de importación de algo que ya estaba en la raíz."""

    def __init__(self, aviso: str) -> None:
        self.aviso = Path(aviso)
        self.raiz = Path.cwd()
        self.modulos = {nombre.split(".")[0] for nombre in os.listdir()}  # antes de correr: una prueba puede crear otros
        self.fallos = 0
        self.motivos: list[str] = []

    def _falta_el_de_la_raiz(self, modulo: str) -> bool:
        """La raíz tenía ese módulo y no se cargó: o no se encontró o se cargó otro del mismo nombre."""
        nombre = modulo.split(".")[0]
        cargado = sys.modules.get(nombre)
        rutas = [getattr(cargado, "__file__", None), *getattr(cargado, "__path__", [])]
        propias = (self.raiz / nombre, self.raiz / f"{nombre}.py")
        return nombre in self.modulos and not any(r and (Path(r) in propias or Path(r).parent in propias) for r in rutas)

    def pytest_exception_interact(self, call: Any) -> None:
        error = call.excinfo.value
        if type(error).__name__ == "CollectError" and error.__cause__ is not None:
            error = error.__cause__
        modulo = None
        if isinstance(error, ImportError):
            modulo = error.name
        elif isinstance(error, AttributeError) and isinstance(getattr(error, "obj", None), ModuleType):
            modulo = error.obj.__name__  # se importó otro módulo del mismo nombre
        if modulo and self._falta_el_de_la_raiz(modulo):
            self.motivos.append(f"{type(error).__name__}: {error}".splitlines()[0])

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.fallos += report.failed

    def pytest_collectreport(self, report: Any) -> None:
        self.fallos += report.failed

    def pytest_sessionfinish(self) -> None:
        if self.motivos and len(self.motivos) == self.fallos:
            self.aviso.write_text(self.motivos[0], encoding="utf-8")
