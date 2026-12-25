#!/usr/bin/env python3
"""Registro único de mediciones del repo: docs/mediciones/registro.jsonl, versionado y solo de agregar.

Una línea por valor. Un valor sigue vigente hasta que otra línea lo nombra en `reemplaza`;
ninguna línea se edita, así que la historia de cada clave queda completa.

    python scripts/mediciones.py agregar --clave modelo.mae --valor 3.1 --unidad g --datos corte-2026-01 \\
        --fase F03 --comando "python evaluar.py"
    python scripts/mediciones.py consultar [--clave modelo] [--fase F03] [--historia] [--json]
    python scripts/mediciones.py verificar
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from locks import FileLock, LockBusyError, atomic_write_text  # noqa: E402
from tablero import _fuera_de_codigo  # noqa: E402

REGISTRO = Path("docs") / "mediciones" / "registro.jsonl"
TEXTOS = ("id", "clave", "unidad", "datos", "fase", "commit", "comando", "fecha")
PATRON_CLAVE = re.compile(r"[a-z0-9][a-z0-9_./:-]*")
PATRON_DECLARACION = re.compile(r"([ \t]*)([-*+][ \t]+)?\*\*Mediciones:\*\*(.*)")
PATRON_FIN = re.compile(r"\s*(?:[-*+]\s+)?\*\*[^*]+:\*\*|\s*#|\s*---")
SIN_MEDICIONES = ("ninguna", "no aplica", "-", "—")
MAX_LINEAS = 50


class ErrorDeRegistro(Exception):
    """El pedido no se puede cumplir; el mensaje dice qué hacer."""


def _git(raiz: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    except OSError:
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def reemplazados(fila: dict) -> list[str]:
    """Ids que esta línea deja sin vigencia: uno, varios (al unir ramas) o ninguno."""
    valor = fila.get("reemplaza") or []
    return [valor] if isinstance(valor, str) else valor


def normalizar_fase(texto: str) -> str:
    """`f3`, `F03` y `F3` son la misma Fase."""
    numero = re.fullmatch(r"[Ff]0*(\d+)", texto.strip())
    return f"F{int(numero.group(1)):02d}" if numero else texto.strip()


def _defecto(fila: object) -> str:
    """Qué le falta a una línea, o cadena vacía si está bien formada."""
    if not isinstance(fila, dict):
        return "no es un objeto JSON"
    for campo in TEXTOS:
        if not isinstance(fila.get(campo), str) or not fila[campo].strip():
            return f"falta '{campo}'"
    valor = fila.get("valor")
    if isinstance(valor, (dict, list)) or valor is None or valor == "":
        return "'valor' debe ser un número, un texto o verdadero/falso"
    if isinstance(valor, float) and not math.isfinite(valor):
        return "'valor' no es un número finito"
    if not PATRON_CLAVE.fullmatch(fila["clave"]):
        return f"clave no válida: {fila['clave']!r}"
    ids = fila.get("reemplaza")
    if ids and not (isinstance(ids, str) or isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
        return "'reemplaza' debe ser un id, una lista de ids o vacío"
    return ""


def leer(raiz: Path) -> tuple[list[dict], list[str]]:
    """Filas bien formadas, en orden, y los errores de las demás."""
    try:
        texto = (raiz / REGISTRO).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return [], []
    except UnicodeDecodeError as exc:
        return [], [f"el registro no es UTF-8: {exc}"]
    filas, errores = [], []
    for numero, linea in enumerate(texto.split("\n"), start=1):
        if not linea.strip():
            continue
        try:
            fila = json.loads(linea)
            defecto = _defecto(fila)
        except ValueError:
            defecto = "no es JSON"
        if defecto:
            errores.append(f"línea {numero}: {defecto}")
        else:
            filas.append(fila)
    return filas, errores


def vigentes(filas: list[dict]) -> list[dict]:
    fuera = {i for fila in filas for i in reemplazados(fila)}
    return [fila for fila in filas if fila["id"] not in fuera]


def _asegurar_union(raiz: Path) -> None:
    """Dos ramas que agregan líneas se unen sin conflicto de texto."""
    atributos = raiz / REGISTRO.parent / ".gitattributes"
    if not atributos.exists():
        atomic_write_text(atributos, f"{REGISTRO.name} text eol=lf merge=union\n")


def ignorado(raiz: Path) -> list[str]:
    """Aviso si git ignora el registro: se perdería con la worktree y no llegaría a nadie más."""
    if _git(raiz, "check-ignore", "-q", REGISTRO.as_posix()) is None:
        return []
    return [f"git ignora {REGISTRO.as_posix()}: añade una excepción en .gitignore para versionarlo"]


def agregar(raiz: Path, campos: dict, reemplaza: list[str]) -> tuple[dict, list[dict]]:
    """Agrega una línea. Devuelve la fila escrita y las que dejó sin vigencia."""
    commit = _git(raiz, "rev-parse", "--verify", "--quiet", f"{campos.get('commit') or 'HEAD'}^{{commit}}")
    if not commit:
        raise ErrorDeRegistro("no encuentro el commit: el valor debe apuntar al código que lo produjo")
    fila = {"id": f"m-{uuid.uuid4().hex[:12]}", **campos, "commit": commit,
            "fase": normalizar_fase(campos["fase"]), "fecha": datetime.date.today().isoformat(), "reemplaza": ""}
    if not fila.get("nota"):
        fila.pop("nota", None)
    if isinstance(fila["valor"], str) and re.fullmatch(r"[-+]?\d+,\d+", fila["valor"].strip()):
        raise ErrorDeRegistro(f"{fila['valor']} se guardaría como texto: usa punto decimal")
    if defecto := _defecto(fila):
        raise ErrorDeRegistro(defecto)

    with FileLock(raiz, "mediciones", timeout_s=15.0, owner="mediciones", cmd="agregar"):
        filas, errores = leer(raiz)
        if errores:
            raise ErrorDeRegistro("el registro tiene líneas dañadas; corrígelas antes: " + "; ".join(errores))
        actuales = {f["id"]: f for f in vigentes(filas) if f["clave"] == fila["clave"]}
        if ajenos := [i for i in reemplaza if i not in actuales]:
            raise ErrorDeRegistro(f"{', '.join(ajenos)} no es un valor vigente de {fila['clave']}")
        if len(actuales) == 1:
            reemplaza = list(actuales)
        if faltan := [i for i in actuales if i not in reemplaza]:
            raise ErrorDeRegistro(f"{fila['clave']} tiene {len(actuales)} valores vigentes: añade "
                                  f"--reemplaza {' '.join([*reemplaza, *faltan])}")
        fila["reemplaza"] = reemplaza[0] if len(reemplaza) == 1 else reemplaza or ""
        _asegurar_union(raiz)
        ruta = raiz / REGISTRO
        previo = ruta.read_bytes().decode("utf-8-sig").replace("\r\n", "\n") if ruta.is_file() else ""
        if previo and not previo.endswith("\n"):
            previo += "\n"
        atomic_write_text(ruta, previo + json.dumps(fila, ensure_ascii=False, allow_nan=False) + "\n")
    return fila, [actuales[i] for i in reemplaza]


def verificar(raiz: Path) -> tuple[list[str], list[str]]:
    """Errores y avisos del registro completo."""
    filas, errores = leer(raiz)
    por_id: dict[str, dict] = {}
    for fila in filas:
        if fila["id"] in por_id:
            errores.append(f"id repetido: {fila['id']}")
        por_id[fila["id"]] = fila
    for fila in filas:
        for anterior in reemplazados(fila):
            if anterior not in por_id:
                errores.append(f"{fila['id']} reemplaza a {anterior}, que no existe")
            elif por_id[anterior]["clave"] != fila["clave"]:
                errores.append(f"{fila['id']} ({fila['clave']}) reemplaza a otra clave: {por_id[anterior]['clave']}")

    por_clave: dict[str, list[dict]] = {fila["clave"]: [] for fila in filas}
    vivas = vigentes(filas)
    for fila in vivas:
        por_clave[fila["clave"]].append(fila)
    for clave, actuales in por_clave.items():
        if not actuales:
            errores.append(f"{clave} no tiene valor vigente: sus líneas se reemplazan entre sí")
        elif len(actuales) > 1:
            ids = " ".join(f["id"] for f in actuales)
            errores.append(f"{clave} tiene {len(actuales)} valores vigentes; agrega el correcto con --reemplaza {ids}")

    # Solo lo vigente: una línea ya reemplazada no se puede editar para arreglar su commit.
    avisos = ignorado(raiz)
    if _git(raiz, "rev-parse", "--is-shallow-repository") != "false":
        avisos.append("commits sin comprobar: no hay repositorio git o su historia está recortada")
    else:
        for commit in sorted({f["commit"] for f in vivas}):
            if _git(raiz, "cat-file", "-e", f"{commit}^{{commit}}") is None:
                ids = ", ".join(f["id"] for f in vivas if f["commit"] == commit)
                errores.append(f"el commit {commit[:12]} de {ids} no existe en este repo "
                               "(¿rama aplastada al fusionar?): agrega el valor otra vez desde un commit que exista")
    return errores, avisos


def claves_declaradas(texto: str) -> tuple[list[str], list[str]]:
    """Claves entre comillas invertidas de cada `**Mediciones:**` y su lista, y las declaraciones sin ninguna."""
    lineas = [linea for _, linea in _fuera_de_codigo(texto.splitlines())]
    claves, malas = [], []
    for i, linea in enumerate(lineas):
        if not (inicio := PATRON_DECLARACION.match(linea)):
            continue
        sangria, vineta, resto = inicio.groups()
        if resto.strip().rstrip(".").lower() in SIN_MEDICIONES:
            continue
        en_lista, tras_blanco = bool(vineta), False
        for sigue in lineas[i + 1:]:
            if not sigue.strip():
                tras_blanco = True
                continue
            item = re.match(r"\s*(?:[-*+]|\d+[.)])\s", sigue)
            hermana = vineta and item and len(sigue) - len(sigue.lstrip()) <= len(sangria)
            otro_parrafo = tras_blanco and resto.strip() and not (item and en_lista)
            if PATRON_FIN.match(sigue) or hermana or otro_parrafo:
                break
            en_lista, tras_blanco = en_lista or bool(item), False
            resto += " " + sigue
        halladas = re.findall(r"`([^`]+)`", resto)
        if not halladas and resto.strip().rstrip(".").lower() not in SIN_MEDICIONES:
            malas.append(resto.strip())
        claves.extend(halladas)
    return list(dict.fromkeys(claves)), malas


def comprobar_fase(raiz: Path, fase: str, texto_fase: str) -> dict:
    """Ítem del DoD al cerrar una Fase: lo que declaró medir está en el registro."""
    fase = normalizar_fase(fase)
    claves, malas = claves_declaradas(texto_fase)
    if not claves and not malas:
        return {"status": "SKIP", "message": f"{fase} no declaró mediciones"}
    if not claves and not any(malas):
        return {"status": "SKIP", "sin_comprobar": True,
                "message": f"{fase} tiene **Mediciones:** sin claves; escríbelas o pon «ninguna»"}
    if not (raiz / REGISTRO).is_file():
        return {"status": "SKIP", "sin_comprobar": True,
                "message": f"{fase} declaró mediciones y el repo no tiene {REGISTRO.as_posix()}"}
    errores, _ = verificar(raiz)
    medidas = {f["clave"] for f in leer(raiz)[0] if normalizar_fase(f["fase"]) == fase}
    errores += [f"{fase} declaró {clave} y no está en el registro" for clave in claves if clave not in medidas]
    errores += [f"clave sin comillas invertidas en '**Mediciones:** {mala}'" for mala in malas if mala]
    if errores:
        return {"status": "FAIL", "message": "; ".join(errores)}
    return {"status": "PASS", "message": f"{len(claves)} declaradas y registradas"}


def _linea(fila: dict, historia: bool, viva: bool) -> str:
    marca = "" if not historia else "vigente · " if viva else "reemplazado · "
    unidad = "" if fila["unidad"] == "-" else f" {fila['unidad']}"
    nota = f" · {fila['nota']}" if fila.get("nota") else ""
    return (f"{fila['clave']} = {fila['valor']}{unidad} · {marca}{fila['fase']} · {fila['fecha']} · "
            f"datos {fila['datos']} · {fila['id']}{nota}")


def _valor(texto: str) -> object:
    """Número o booleano si lo es; si no, el texto tal cual."""
    try:
        valor = json.loads(texto)
    except ValueError:
        return texto
    return valor if isinstance(valor, (int, float)) else texto


def _raiz_por_defecto() -> Path:
    return Path(_git(Path.cwd(), "rev-parse", "--show-toplevel") or Path.cwd())


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--root", type=Path, default=None, help="raíz del repo (por defecto, la del actual)")
    parser = argparse.ArgumentParser(description="Registro único de mediciones (docs/mediciones/registro.jsonl).")
    sub = parser.add_subparsers(dest="accion", required=True)

    p = sub.add_parser("agregar", parents=[comun], help="agrega un valor; nunca edita los anteriores")
    p.add_argument("--clave", required=True, help="qué se midió; estable entre Fases (ej. modelo.mae)")
    p.add_argument("--valor", required=True, help="con punto decimal; si es negativo, --valor=-1e-5")
    p.add_argument("--unidad", required=True, help="'-' si no tiene")
    p.add_argument("--datos", required=True, help="corte o huella de los datos")
    p.add_argument("--fase", required=True)
    p.add_argument("--comando", required=True, help="comando que reproduce el valor")
    p.add_argument("--commit", default="HEAD", help="código que lo produjo (por defecto, HEAD)")
    p.add_argument("--reemplaza", nargs="+", default=[], metavar="ID", help="solo hace falta si hay varios vigentes")
    p.add_argument("--nota", default="")

    p = sub.add_parser("consultar", parents=[comun], help="muestra lo vigente")
    p.add_argument("--clave", default="", help="texto que contiene la clave")
    p.add_argument("--fase", default="")
    p.add_argument("--historia", action="store_true", help="incluye los valores reemplazados")
    p.add_argument("--json", action="store_true")

    sub.add_parser("verificar", parents=[comun], help="revisa el registro completo")
    args = parser.parse_args(argv)
    raiz = (args.root or _raiz_por_defecto()).resolve()

    if args.accion == "agregar":
        campos = {"clave": args.clave.strip(), "valor": _valor(args.valor), "unidad": args.unidad, "datos": args.datos,
                  "fase": args.fase, "commit": args.commit, "comando": args.comando, "nota": args.nota}
        try:
            fila, anteriores = agregar(raiz, campos, args.reemplaza)
        except (ErrorDeRegistro, LockBusyError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"Agregado: {_linea(fila, False, True)}")
        for anterior in anteriores:
            print(f"Reemplaza a: {_linea(anterior, False, False)}")
        if args.commit == "HEAD" and _git(raiz, "status", "--porcelain", "--untracked-files=no", "--",
                                          ".", f":(exclude){REGISTRO.parent.as_posix()}"):
            print("AVISO: hay cambios sin commitear; si produjeron este valor, el commit anotado no los contiene.")
        for texto in ignorado(raiz):
            print(f"AVISO: {texto}")
        return 0

    if args.accion == "verificar":
        errores, avisos = verificar(raiz)
        for texto in avisos:
            print(f"AVISO: {texto}")
        for texto in errores:
            print(f"ERROR: {texto}")
        if not errores:
            print(f"OK: {len(vigentes(leer(raiz)[0]))} valores vigentes")
        return 1 if errores else 0

    todas, errores = leer(raiz)
    vivas = {f["id"] for f in vigentes(todas)}
    filas = [f for f in todas
             if args.clave.lower() in f["clave"]
             and (not args.fase or normalizar_fase(f["fase"]) == normalizar_fase(args.fase))
             and (args.historia or f["id"] in vivas)]
    filas.sort(key=lambda f: f["clave"])
    if args.json:
        print(json.dumps(filas, ensure_ascii=False, indent=1))
    else:
        for fila in filas[:MAX_LINEAS]:
            print(_linea(fila, args.historia, fila["id"] in vivas))
        if len(filas) > MAX_LINEAS:
            print(f"(y {len(filas) - MAX_LINEAS} más: filtra con --clave o --fase)")
        if not filas:
            print("Sin mediciones que coincidan.")
    if errores:
        print(f"AVISO: {len(errores)} líneas dañadas sin mostrar; corre 'mediciones.py verificar'.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
