#!/usr/bin/env python3
"""Compila los .md de docs/ en un solo HTML navegable, sin internet.

Todo el Markdown se convierte entero: lo que no se reconoce sale como texto, nunca se descarta. Encima se deduce un
modelo (flujos, tablas, scripts, decisiones) que solo sirve para navegar; si un documento no sigue la plantilla, el
modelo queda más pobre, pero el documento sigue completo y la portada dice qué no se reconoció.

Uso:
    render_docs.py [--root .] [-o docs/index.html] [--check | --fondo] [--coherencia informe.json]
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import html
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote

RAIZ_PLUGIN = Path(__file__).resolve().parent.parent
PLANTILLA = RAIZ_PLUGIN / "templates" / "html" / "visor.html"
MERMAID = RAIZ_PLUGIN / "templates" / "html" / "vendor" / "mermaid-12.3.0.min.js.gz"

ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])(\s+|$)(.*)$")
VALLA = re.compile(r"^\s*(`{3,}|~{3,})\s*([^`]*)$")
TITULO = re.compile(r"^\s{0,3}(#{1,6})\s+(\S.*)$")
SEPARADOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
REGLA = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
RUTA = re.compile(r"^[\w./{},@-]+\.(?:py|tsx?|jsx?|mjs|sql|r|rmd|ya?ml|sh|ps1|astro|rs|go|java)$", re.I)
SUBRAYA = re.compile(r"^\s{0,3}=+\s*$")
VALLA_EN_ITEM = re.compile(r"^\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)+(`{3,}|~{3,})[^`]*$")
COMENTARIO = re.compile(r"^\s{0,3}(?:(?:[-*+]|\d{1,9}[.)])\s+)?<!--")
PREFIJO = re.compile(r"^(?:\s*(?:> ?|(?:[-*+]|\d{1,9}[.)])\s+))*\s*")
ENLACE = r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\(\s*(?:&lt;)?([^\s()]*(?:\([^\s()]*\)[^\s()]*)*?)(?:&gt;)?(?:\s+\"[^\"]*\")?\s*\)"
HTML_PERMITIDO = re.compile(r"<(/?)(br|sub|sup|kbd|details|summary|u|b|i)\s*/?>", re.I)
HONDO = 50  # citas o listas anidadas; más adentro el texto sale tal cual


def titulo(l: str) -> tuple[int, str] | None:
    m = TITULO.match(l.rstrip())
    return (len(m.group(1)), re.sub(r"(?:^|(?<=\s))#+$", "", m.group(2)).rstrip()) if m else None


def cabecera(lineas: list[str]) -> int:
    """Línea donde sigue el texto tras los datos `---` del principio; 0 si no los hay."""
    if lineas and lineas[0].strip() == "---":
        return next((i + 1 for i, x in enumerate(lineas[1:40], 1) if x.strip() == "---"), 0)
    return 0


def cierra(ls: list[str], i: int) -> int | None:
    """Línea donde acaba el comentario HTML que abre en `i`. La flecha `-->` de un diagrama no lo cierra.

    Si abre dentro de una viñeta, no pasa de ella."""
    valla, item = None, ITEM.match(ls[i])
    dentro = len(item.group(1)) + 2 if item else 0  # la sangría que mantiene una línea en la viñeta, como en `_lista`
    for k in range(i, len(ls)):
        s = ls[k].strip()
        if valla:
            valla = None if len(s) >= len(valla) and not s.strip(valla[0]) else valla
        elif item and k > i and s and len(ls[k]) - len(ls[k].lstrip()) < dentro and (
                titulo(ls[k]) or ITEM.match(ls[k]) or REGLA.match(ls[k]) or s.startswith(("<!--", ">")) or not ls[k - 1].strip()):
            return None
        elif "-->" in s:
            return k
        elif k > i and (v := VALLA.match(ls[k]) or VALLA_EN_ITEM.match(ls[k])):
            valla = v.group(1)
    return None


@lru_cache(maxsize=64)
def lineas_de_titulo(texto: str) -> dict[int, tuple[int, str]]:
    """Línea -> (nivel, texto) de cada título que enseña la página: se marca cada candidata y el Conversor dice cuáles lo son."""
    ls = texto.split("\n")
    marcadas = list(ls)
    for i, l in enumerate(ls):
        pre = PREFIJO.match(l).group()
        resto = l[len(pre):]
        if m := re.match(r"#{1,6}\s+(?=\S)", resto):
            pre, resto = pre + m.group(), resto[m.end():]
        elif REGLA.match(l) or REGLA.match(resto) or VALLA.match(resto) or "<!--" in l or (
                i and marcadas[i - 1] != ls[i - 1] and SUBRAYA.match(resto)):
            continue  # marcarlas cambiaría lo que son
        elif not (resto.strip() and i + 1 < len(ls) and SUBRAYA.match(PREFIJO.sub("", ls[i + 1]))):
            continue
        marcadas[i] = f"{pre}\ue000{i}\ue001{resto}"
    conv = Conversor("")
    conv.bloques(marcadas)
    hallados = [(t["n"], re.match("\ue000(\\d+)\ue001(.*)", t["crudo"], re.S)) for t in conv.titulos]
    return {int(m.group(1)): (n, m.group(2)) for n, m in hallados if m}


def titulares(lineas: list[str]):
    """Cada línea y su título, si lo es; se salta la cabecera y los comentarios HTML."""
    lineas = lineas[cabecera(lineas):]
    hallados = lineas_de_titulo("\n".join(lineas))
    valla, fin, abierto = None, -1, False
    for i, l in enumerate(lineas):
        t = hallados.get(i)
        if i <= fin and not t:  # dentro de un comentario
            continue
        if valla:
            s = l.strip()
            valla = None if len(s) >= len(valla) and not s.strip(valla[0]) else valla
        elif v := VALLA.match(l) or VALLA_EN_ITEM.match(l):
            valla = v.group(1)
        elif COMENTARIO.match(l) and not abierto:
            hallado = cierra(lineas, i)
            abierto = hallado is None and not ITEM.match(l)  # si este no cierra, los siguientes tampoco: no se buscan
            if hallado is not None:
                fin = hallado
                continue
        yield l, t


def equilibradas(texto: str) -> set[str]:
    """Etiquetas permitidas que abren y cierran bien; una suelta (`archivo_<i>.csv`) es texto, no formato."""
    abiertas: dict[str, int] = {}
    mal = set()
    for m in HTML_PERMITIDO.finditer(texto):
        n = m.group(2).lower()
        abiertas[n] = abiertas.get(n, 0) + (-1 if m.group(1) else 1)
        if abiertas[n] < 0:
            mal.add(n)
    return {"br"} | {n for n, k in abiertas.items() if not k} - mal


def url_segura(url: str) -> str:
    """Solo http, https, mailto y rutas; los caracteres de control que el navegador se salta no cuentan."""
    url = re.sub(r"[\x00-\x1f\x7f]", "", url).strip()
    return url if not re.match(r"[a-z][\w+.-]*:", url, re.I) or re.match(r"(https?|mailto):", url, re.I) else "#"


# ---------------------------------------------------------------- Markdown -> HTML

class Conversor:
    """Convierte un documento; `ligar` recibe el texto de un `código` y devuelve su destino interno o None."""

    def __init__(self, doc: str, ligar=lambda _: None, ligar_url=lambda u: u):
        self.doc, self.ligar, self.ligar_url = doc, ligar, ligar_url
        self.slugs: dict[str, int] = {}
        self.titulos: list[dict] = []  # nivel, texto, id, crudo
        self.numeros: dict[str, str] = {}
        self.plegables: set[str] = set()
        self.nivel = 0

    def slug(self, texto: str) -> str:
        base = re.sub(r"[^\w\- ]", "", texto.lower()).strip().replace(" ", "-") or "seccion"
        n = self.slugs.get(base, 0)
        self.slugs[base] = n + 1
        return base if not n else f"{base}-{n}"

    def linea(self, texto: str) -> str:
        guardado: list[str] = []

        def guarda(trozo: str) -> str:
            guardado.append(trozo)
            return f"\x00{len(guardado) - 1}\x00"

        def abre(t: str) -> str:  # un código puede ir dentro del texto de un enlace
            for _ in range(3):
                t = re.sub(r"\x00(\d+)\x00", lambda m: guardado[int(m.group(1))], t)
            return t

        def plano(t: str) -> str:
            return html.unescape(re.sub(r"<[^>]+>", "", abre(t)))

        def codigo(m: re.Match) -> str:
            dentro = m.group(2).strip() or m.group(2)
            destino = self.ligar(dentro)
            cuerpo = html.escape(dentro, quote=False)
            if len(dentro) > 20:  # un nombre largo se corta en sus separadores, nunca en mitad de una palabra
                cuerpo = re.sub(r"(?<=\w)(?:[_/\\-]|\.(?!\w{1,5}(?!\w)))(?=\w)|(?<=[a-z])(?=[A-Z])", r"\g<0><wbr>", cuerpo)
            cuerpo = f"<code>{cuerpo}</code>"
            return guarda(f'<a class="ent" href="{html.escape(destino)}">{cuerpo}</a>' if destino else cuerpo)

        def enlace(m: re.Match) -> str:
            url = url_segura(self.ligar_url(url_segura(plano(m.group(3)))))
            if m.group(1) and not re.match(r"(https?:|[\\/]{2})", url, re.I):
                return guarda(f'<img src="{html.escape(url)}" alt="{html.escape(plano(m.group(2)))}">')
            if m.group(1):  # una imagen de internet no se carga: queda su enlace
                return guarda(f'<a href="{html.escape(url)}">{html.escape(plano(m.group(2)) or url)}</a>')
            dentro = re.sub(r"https?:|mailto:|§", lambda x: guarda(x.group(0)), m.group(2))
            for k in re.findall(r"\x00(\d+)\x00", dentro):  # un enlace no lleva otro dentro
                guardado[int(k)] = re.sub(r"</?a\b[^>]*>", "", guardado[int(k)])
            return guarda(f'<a href="{html.escape(url)}">') + dentro + guarda("</a>")

        texto = re.sub(r"(?<!`)(`+)(?!`)(.{1,5000}?)(?<!`)\1(?!`)", codigo, texto.replace("\x00", ""), flags=re.S)
        texto = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>~])", lambda m: guarda(html.escape(m.group(1))), texto)
        validas = equilibradas(texto) - {"details", "summary"} | self.plegables
        texto = HTML_PERMITIDO.sub(lambda m: guarda(f"<{m.group(1)}{m.group(2).lower()}>") if m.group(2).lower() in validas else m.group(0), texto)
        texto = re.sub(r"&(?:#\d{1,7}|#x[0-9a-f]{1,6}|\w{1,31});", lambda m: html.unescape(m.group(0)), texto, flags=re.I)
        texto = html.escape(texto, quote=False)
        texto = re.sub("()" + ENLACE, enlace, re.sub("(!)" + ENLACE, enlace, texto))  # la imagen, antes que su enlace
        texto = re.sub(r"&lt;((?:https?://|mailto:)[^\s\x00]{1,2000}?)&gt;"
                       r"|(?<![\w\"/=])(https?://(?:(?!&[lg]t;)[^\s\"()\x00])*(?!&[lg]t;)[^\s\"().,;:\x00])",
                       lambda m: guarda('<a href="{}">{}</a>'.format(html.escape(html.unescape(m.group(1) or m.group(2))),
                                                                     m.group(1) or m.group(2))), texto)
        texto = re.sub(r"\*\*(?=\S)(.{1,2000}?)(?<=\S)\*\*", r"<strong>\1</strong>", texto, flags=re.S)
        texto = re.sub(r"(?<!\w)__(?=\S)(.{1,2000}?)(?<=\S)__(?!\w)", r"<strong>\1</strong>", texto, flags=re.S)
        texto = re.sub(r"(?<![\w*])\*(?=[^\s*])(.{1,2000}?)(?<=[^\s*])\*(?![\w*])", r"<em>\1</em>", texto, flags=re.S)
        texto = re.sub(r"(?<![\w_])_(?=[^\s_])(.{1,2000}?)(?<=[^\s_])_(?![\w_])", r"<em>\1</em>", texto, flags=re.S)
        texto = re.sub(r"~~(?=\S)(.{1,2000}?)(?<=\S)~~", r"<del>\1</del>", texto, flags=re.S)
        texto = re.sub(r"(?<!\w)§(\d+\w*(?:\.\d+\w*)*)", lambda m: (
            f'<a href="#/doc/{self.doc}/{self.numeros[m.group(1)]}">§{m.group(1)}</a>' if m.group(1) in self.numeros
            else m.group(0)), texto)
        return abre(texto)

    def documento(self, texto: str) -> str:
        texto = texto.lstrip("\ufeff")
        lineas = texto.expandtabs(4).splitlines()
        self.numeros = numeros_de_seccion(lineas)
        self.plegables = equilibradas(re.sub(r"(`{3,}|~{3,}).*?\1|`[^`\n]*`", "", texto, flags=re.S)) & {"details", "summary"}
        salida = ""
        if fin := cabecera(lineas):
            salida = f'<pre class="portada">{html.escape(chr(10).join(lineas[1:fin - 1]), quote=False)}</pre>\n'
            lineas = lineas[fin:]
        return salida + self.bloques(lineas)

    def bloques(self, ls: list[str]) -> str:
        if self.nivel >= HONDO:
            return f'<pre class="cod"><code>{html.escape(chr(10).join(ls), quote=False)}</code></pre>'
        self.nivel += 1
        try:
            return self._bloques(ls)
        finally:
            self.nivel -= 1

    def _bloques(self, ls: list[str]) -> str:
        out: list[str] = []
        i, abierto = 0, False
        while i < len(ls):
            l = ls[i]
            if not l.strip():
                i += 1
            elif m := VALLA.match(l):
                i = self._valla(ls, i, m, out)
            elif t := titulo(l):
                out.append(self._titulo(*t))
                i += 1
            elif l.lstrip().startswith("<!--") and not l.startswith("    "):
                fin = None if abierto else cierra(ls, i)
                if fin is None:
                    abierto = True  # si este no cierra, los siguientes tampoco: no se buscan
                    out.append(f"<p>{self.linea(l)}</p>")
                    i += 1
                else:
                    resto = ls[fin].split("-->", 1)[1]
                    i = fin + 1
                    if resto.strip():
                        out.append(f"<p>{self.linea(resto)}</p>")
            elif REGLA.match(l):
                out.append("<hr>")
                i += 1
            elif l.lstrip().startswith(">"):
                j = i
                while j < len(ls) and ls[j].strip() and (ls[j].lstrip().startswith(">") or not self._abre(ls, j)):
                    j += 1
                dentro = [re.sub(r"^\s*> ?", "", x) for x in ls[i:j]]
                clase = ""
                if dentro and (m := re.match(r"\s*\[!(\w+)\]\s*$", dentro[0])):
                    clase, dentro[0] = f' class="aviso {m.group(1).lower()}"', f"**{m.group(1)}**"
                out.append(f"<blockquote{clase}>{self.bloques(dentro)}</blockquote>")
                i = j
            elif ITEM.match(l):
                i = self._lista(ls, i, out)
            elif self._es_tabla(ls, i):
                i = self._tabla(ls, i, out)
            elif l.startswith("    "):  # código por sangría: un árbol de carpetas conserva su forma
                j = i
                while j < len(ls) and (ls[j].startswith("    ") or not ls[j].strip()):
                    j += 1
                cuerpo = "\n".join(x[4:] for x in ls[i:j]).rstrip()
                out.append(f'<pre class="cod"><code>{html.escape(cuerpo, quote=False)}</code></pre>')
                i = j
            else:
                j = i + 1
                while j < len(ls) and ls[j].strip() and not self._abre(ls, j) and not SUBRAYA.match(ls[j]):
                    j += 1
                if j < len(ls) and j == i + 1 and SUBRAYA.match(ls[j]):
                    out.append(self._titulo(1, l.strip()))
                    j += 1
                else:
                    parrafo = "\n".join([x.strip().removesuffix("\\") + "<br>" if x.endswith(("  ", "\\")) else x.strip()
                                         for x in ls[i:j - 1]] + [ls[j - 1].strip()])
                    out.append(f"<p>{self.linea(parrafo)}</p>")
                i = j
        return "\n".join(out)

    def _abre(self, ls: list[str], i: int) -> bool:
        l = ls[i]
        return bool(VALLA.match(l) or titulo(l) or REGLA.match(l) or ITEM.match(l) and ITEM.match(l).group(4)
                    or l.lstrip().startswith(">") or re.match(r"\s{0,3}<!--", l) or self._es_tabla(ls, i))

    @staticmethod
    def _es_tabla(ls: list[str], i: int) -> bool:
        return "|" in ls[i] and i + 1 < len(ls) and "-" in ls[i + 1] and "|" in ls[i + 1] and bool(SEPARADOR.match(ls[i + 1]))

    def _titulo(self, nivel: int, texto: str) -> str:
        cuerpo = self.linea(texto)
        plano = html.unescape(re.sub(r"<[^>]+>", "", cuerpo))
        ident = self.slug(plano)
        self.titulos.append({"n": nivel, "t": plano, "id": ident, "crudo": texto})
        return f'<h{nivel} id="{self.doc}--{ident}">{cuerpo}</h{nivel}>'

    @staticmethod
    def _valla(ls: list[str], i: int, m: re.Match, out: list[str]) -> int:
        marca, lang = m.group(1), m.group(2).strip()
        sangria = len(ls[i]) - len(ls[i].lstrip())
        j = i + 1
        while j < len(ls) and not re.match(rf"^\s*{re.escape(marca[0])}{{{len(marca)},}}\s*$", ls[j]):
            j += 1
        cuerpo = "\n".join(x[min(sangria, len(x) - len(x.lstrip())):] for x in ls[i + 1:j])
        cuerpo = html.escape(cuerpo, quote=False)
        if lang.split(" ")[0].lower() == "mermaid":
            out.append(f'<figure class="dia"><pre class="fuente">{cuerpo}</pre></figure>')
        else:
            out.append(f'<pre class="cod" data-lang="{html.escape(lang)}"><code>{cuerpo}</code></pre>')
        return j + 1

    def _lista(self, ls: list[str], i: int, out: list[str]) -> int:
        base, marca = len(ITEM.match(ls[i]).group(1)), ITEM.match(ls[i]).group(2)
        ordenada = marca[0].isdigit()
        items: list[str] = []
        while i < len(ls) and (m := ITEM.match(ls[i])) and not REGLA.match(ls[i]):
            if len(m.group(1)) < base or m.group(2)[0].isdigit() != ordenada:
                break
            contenido = len(m.group(1)) + len(m.group(2)) + min(max(len(m.group(3)), 1), 4)
            propio, j, valla = [m.group(4)], i + 1, None
            if v := VALLA.match(m.group(4)):
                valla = v.group(1)
            while j < len(ls):
                x = ls[j]
                sangria = len(x) - len(x.lstrip())
                if valla:
                    if re.match(rf"^\s*{re.escape(valla[0])}{{{len(valla)},}}\s*$", x):
                        valla = None
                elif not x.strip():
                    sig = next((k for k in range(j, len(ls)) if ls[k].strip()), None)
                    if sig is None or len(ls[sig]) - len(ls[sig].lstrip()) < min(contenido, base + 2):
                        break
                elif sangria < min(contenido, base + 2) and self._abre(ls, j):
                    break
                elif v := VALLA.match(x):
                    valla = v.group(1)
                propio.append(x[min(sangria, contenido):])
                j += 1
            suelto = any(not a.strip() and b.strip() and not ITEM.match(b) for a, b in zip(propio, propio[1:]))
            tarea = re.match(r"\[([ xX])\]\s+", propio[0])
            if tarea:
                propio[0] = propio[0][tarea.end():]
            cuerpo = self.bloques(propio)
            if not suelto:
                cuerpo = re.sub(r"^<p>(.*?)</p>", r"\1", cuerpo, count=1, flags=re.S)
            caja = f'<input type="checkbox" disabled{" checked" if tarea.group(1) in "xX" else ""}> ' if tarea else ""
            items.append(f"<li>{caja}{cuerpo}</li>")
            i = j
            while i < len(ls) and not ls[i].strip() and i + 1 < len(ls) and (
                    not ls[i + 1].strip() or (s := ITEM.match(ls[i + 1])) and len(s.group(1)) >= base
                    and s.group(2)[0].isdigit() == ordenada and not REGLA.match(ls[i + 1])):
                i += 1
        inicio = f' start="{int(marca[:-1])}"' if ordenada and marca[:-1] != "1" else ""
        etiqueta = "ol" if ordenada else "ul"
        out.append(f"<{etiqueta}{inicio}>{''.join(items)}</{etiqueta}>")
        return i

    def _tabla(self, ls: list[str], i: int, out: list[str]) -> int:
        cab, j, filas = celdas(ls[i]), i + 2, []
        while j < len(ls) and ls[j].strip() and "|" in ls[j]:
            filas.append(celdas(ls[j]))
            j += 1
        th = "".join(f"<th>{self.linea(c)}</th>" for c in cab)
        tr = "".join("<tr>" + "".join(f"<td>{self.linea(c)}</td>" for c in f) + "</tr>" for f in filas)
        out.append(f'<div class="tabla"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>')
        return j


def celdas(linea: str) -> list[str]:
    s = linea.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def numeros_de_seccion(lineas: list[str]) -> dict[str, str]:
    """`3.1` -> id de su título, para que «§3.1» lleve a esa sección."""
    prueba = Conversor("")
    for _, t in titulares(lineas):
        if t:
            prueba._titulo(*t)
    return {m.group(1): t["id"] for t in reversed(prueba.titulos)
            if (m := re.match(r"§?(\d+\w*(?:\.\d+\w*)*)\.?\s", t["t"]))}


# ---------------------------------------------------------------- modelo para navegar

def secciones(texto: str) -> list[dict]:
    """Títulos con su texto propio y el de sus hijas (`todo`), y las filas de sus tablas."""
    lineas = texto.lstrip("\ufeff").expandtabs(4).splitlines()
    conv, res = Conversor(""), []
    for l, t in titulares(lineas):
        if t:
            conv._titulo(*t)
            res.append({**conv.titulos[-1], "crudo": t[1], "lineas": []})
        elif res:
            res[-1]["lineas"].append(l)
    for i, s in enumerate(res):
        fin = next((j for j in range(i + 1, len(res)) if res[j]["n"] <= s["n"]), len(res))
        s["fin"], s["propio"] = fin, "\n".join(s["lineas"])
        s["todo"] = "\n".join(x for h in res[i:fin] for x in [h["crudo"], *h["lineas"]])
    return res


def tablas_md(lineas: list[str]) -> list[tuple[list[str], list[list[str]]]]:
    res, i = [], 0
    while i < len(lineas):
        if Conversor._es_tabla(lineas, i):
            cab, j, filas = celdas(lineas[i]), i + 2, []
            while j < len(lineas) and "|" in lineas[j]:
                filas.append(celdas(lineas[j]))
                j += 1
            res.append((cab, filas))
            i = j
        else:
            i += 1
    return res


def en_codigo(texto: str) -> set[str]:
    return {t.strip() for t in re.findall(r"(?<!`)`([^`\n]+)`(?!`)", texto)}


def rutas(texto: str) -> list[str]:
    """Scripts citados entre comillas invertidas, con las llaves expandidas: `etl/{a,b}.py` -> dos."""
    res: dict[str, None] = {}
    for t in re.findall(r"(?<!`)`([^`\n]+)`(?!`)", texto):
        t = t.strip().split("::")[0].replace("\\", "/")
        if not RUTA.match(t):
            continue
        m = re.match(r"^(.*)\{([^{}]+)\}(.*)$", t)
        for r in ([m.group(1) + x.strip() + m.group(3) for x in m.group(2).split(",")] if m else [t]):
            if not re.search(r"[{},]", r):
                res[r] = None
    return list(res)


def mismo(a: str, b: str) -> bool:
    """Una ruta citada corta (`etl/build.py`) es la misma que la larga que termina igual."""
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def sin_marcas(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\*\*|`|<br\s*/?>|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or (" " if m.group(0)[0] == "<" else ""), t)).strip()


def entidades_er(texto: str) -> tuple[dict[str, list[dict]], list[dict]]:
    tablas: dict[str, list[dict]] = {}
    relaciones: list[dict] = []
    for bloque in re.findall(r"^\s*```mermaid\s*\n\s*erDiagram(.*?)^\s*```", texto, re.M | re.S):
        actual = None
        for l in bloque.splitlines():
            l = l.strip()
            if m := re.match(r'^"?([\w.\-]+)"?\s+([|}o][|o{}]?(?:--|\.\.)[|o{}]+)\s+"?([\w.\-]+)"?\s*(?::\s*"?(.*?)"?)?$', l):
                relaciones.append({"a": m.group(1), "b": m.group(3), "tipo": m.group(2), "por": m.group(4) or ""})
                tablas.setdefault(m.group(1), [])
                tablas.setdefault(m.group(3), [])
            elif m := re.match(r'^"?([\w.\-]+)"?(?:\s*\[.*?\])?\s*\{$', l):
                actual = tablas.setdefault(m.group(1), [])
            elif l == "}":
                actual = None
            elif actual is not None and (m := re.match(r'^(\S+)\s+(\S+)\s*((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*)?\s*(?:"(.*)")?$', l)):
                if m.group(2) not in {c["c"] for c in actual}:
                    actual.append({"c": m.group(2), "tipo": m.group(1), "llave": m.group(3) or "", "nota": m.group(4) or ""})
    unicas = {json.dumps(r, sort_keys=True): r for r in relaciones}
    return tablas, list(unicas.values())


def palabras(t: str) -> set[str]:
    """Palabras que distinguen un tema; las genéricas no cuentan."""
    return set(re.findall(r"\w{4,}", sin_marcas(t).lower())) - {
        "html", "datos", "tabla", "tablas", "carga", "para", "desde", "entre", "flujo", "semanal", "mapa", "sobre", "como"}


def modelo(docs: list[dict]) -> dict:
    tablas: dict[str, dict] = {}
    relaciones: list[dict] = []
    for d in docs:
        ents, rels = entidades_er(d["md"])
        for nombre, cols in ents.items():
            t = tablas.setdefault(nombre, {"cols": [], "escribe": [], "lee": [], "dicc": [], "en": []})
            t["cols"] = t["cols"] if len(t["cols"]) >= len(cols) else cols
        relaciones += [r for r in rels if r not in relaciones]
        d["secs"] = secciones(d["md"])
    arq = [d for d in docs if d["grupo"] != "db"]
    flujos: list[dict] = []
    decisiones: list[dict] = []
    for d in docs:
        for s in d["secs"]:
            ref = {"doc": d["id"], "sec": s["id"], "t": s["t"]}
            for nombre in en_codigo(s["crudo"]) & tablas.keys():  # «Diccionario — `tabla`»
                tablas[nombre]["dicc"].append(ref)
            citadas = en_codigo(s["propio"]) & tablas.keys()
            for nombre in citadas:
                tablas[nombre]["en"].append(ref)
            for cab, filas in tablas_md(s["lineas"]):
                bajo = [sin_marcas(c).lower() for c in cab]
                if "tabla" in bajo[0] or "table" in bajo[0]:
                    for campo, patron in (("escribe", r"escrib|escritor|writer"), ("lee", r"\blee|lector|reader|consume")):
                        for k in [k for k, c in enumerate(bajo) if k and re.search(patron, c) and "pol" not in c]:
                            for f in filas:
                                for nombre in en_codigo(f[0]) & tablas.keys():
                                    for r in rutas(f[k]) if k < len(f) else []:
                                        if not any(mismo(r, x) for x in tablas[nombre][campo]):
                                            tablas[nombre][campo].append(r)
                if re.search(r"\badrs?\b|\bdecisiones", s["t"], re.I) and len(cab) >= 2:
                    for f in filas:
                        m = re.match(r"\**\s*(ADR[- ]?\w+)[^:*]*?\**\s*:?", sin_marcas(f[0]))
                        decisiones.append({"id": m.group(1) if m else f"D{len(decisiones) + 1}", "cab": cab, "fila": f, **ref})
    for d in arq:
        for i, s in enumerate(d["secs"]):
            m = re.match(r"(?:[\d.]+\w*\.?\s*)?(?:🔄\s*)?Flujo\s+([A-Z]{0,2}-?\d+\w*)\s*(?:\((.*?)\))?\s*[—–:\-]\s*(.+)$", s["t"])
            if not m or any(f["id"] == m.group(1) for f in flujos):
                continue
            eps = re.search(r"^\s*\*\*Entrada.*?\*\*\s*(.+)$", s["todo"], re.M)
            partes = [sin_marcas(x) for x in re.split(r"\s*→\s*", eps.group(1))] if eps else []
            flujos.append({"id": m.group(1), "nombre": sin_marcas(m.group(3)), "doc": d["id"], "sec": s["id"],
                           "eps": partes if len(partes) == 3 else [], "resumen": sin_marcas(eps.group(1)) if eps else "",
                           "scripts": rutas(s["todo"]), "texto": s["todo"]})
        for s in d["secs"]:  # la tabla «# | Flujo | Entrada | Proceso | Salida» del mapa maestro manda
            for cab, filas in tablas_md(s["lineas"]):
                bajo = [sin_marcas(c).lower() for c in cab]
                if {"entrada", "salida"} <= set(bajo):
                    for f in filas:
                        for fl in flujos:
                            if sin_marcas(f[0]).lstrip("F") == fl["id"].lstrip("F") and not fl.get("maestro") and len(f) >= len(cab):
                                fl["maestro"] = True
                                fl["eps"] = [sin_marcas(f[bajo.index(x)]) if x in bajo else "" for x in ("entrada", "proceso", "salida")]
    for fl in flujos:
        fl["escribe"] = [n for n, t in tablas.items() if any(mismo(a, b) for a in t["escribe"] for b in fl["scripts"])]
        fl["lee"] = [n for n, t in tablas.items() if any(mismo(a, b) for a in t["lee"] for b in fl["scripts"])]
        citadas = en_codigo(fl["texto"]) & tablas.keys()
        fl["cita"] = sorted(citadas - set(fl["escribe"]) - set(fl["lee"]))
    for x in decisiones:
        texto = " ".join(x["fila"])
        cod, rs = en_codigo(texto), rutas(texto)
        x["tablas"] = sorted(cod & tablas.keys())
        tema = palabras(x["fila"][0])
        x["tema"] = [fl["id"] for fl in flujos if tema & (palabras(fl["nombre"]) - set().union(
            *(palabras(o["nombre"]) for o in flujos if o is not fl)))]
        x["flujos"] = [fl["id"] for fl in flujos if re.search(rf"\b{re.escape(x['id'])}\b", fl["texto"])
                       or re.search(rf"\b(?:Flujo |F){re.escape(fl['id'].lstrip('F'))}\b", texto)
                       or any(mismo(a, b) for a in rs for b in fl["scripts"])]
        x["tema"] = [i for i in x["tema"] if i not in x["flujos"]]
    scripts: dict[str, dict] = {}
    for d in docs:
        for s in d["secs"]:
            for r in rutas(s["crudo"] + "\n" + s["propio"]):
                clave = next((k for k in scripts if mismo(k, r)), r)
                if len(r) > len(clave):
                    scripts[r] = scripts.pop(clave)
                    clave = r
                en = scripts.setdefault(clave, {"en": []})["en"]
                ref = {"doc": d["id"], "sec": s["id"], "t": s["t"]}
                if ref not in en:
                    en.append(ref)
    for fl in flujos:
        fl["scripts"] = list(dict.fromkeys(next((k for k in scripts if mismo(k, r)), r) for r in fl["scripts"]))
        del fl["texto"]
    for t in tablas.values():
        for campo in ("escribe", "lee"):
            t[campo] = list(dict.fromkeys(next((k for k in scripts if mismo(k, r)), r) for r in t[campo]))
    return {"tablas": tablas, "relaciones": relaciones, "flujos": flujos, "decisiones": decisiones, "scripts": scripts}


def resumen(docs: list[dict]) -> dict:
    """Nombre, frases de «qué es» y mapa principal. Todo sale del texto; si no está, queda vacío."""
    primero = {"description_proyecto": 0, "architecture": 1}
    orden = sorted(docs, key=lambda d: (primero.get(d["id"], 2), d["grupo"] == "db"))
    nombre, frases, mapa = "", [], None
    for d in orden:
        for s in d["secs"]:
            nombre = nombre or re.sub(r"^(?:Arquitectura|Dise[nñ]o de datos|Documento de[^—]*)\s*[—–-]\s*|\s*[—–-]\s*Descripci[oó]n.*$", "", s["t"])
            if d["id"] in primero and not frases and re.search(r"resumen|qu[eé] es|visi[oó]n|prop[oó]sito|overview", s["t"], re.I):
                puntos = re.findall(r"^- \*\*(.+?)\*\*[:.]?[ \t]*(.+)$", s["propio"], re.M)
                if puntos:
                    frases = [{"k": k.strip(" .:"), "v": v, "doc": d["id"]} for k, v in puntos if len(v) > 40][:3]
                elif p := re.search(r"^(?![#>|\-*`<=\s])(.{40,}(?:\n(?![#>|\-*`<\n]).+)*)", s["propio"], re.M):
                    frases = [{"k": "", "v": p.group(1), "doc": d["id"]}]
        if frases:
            break
    for patron in (r"mapa maestro|flujos de datos", r"."):
        for d in sorted(docs, key=lambda d: (d["grupo"] != "arquitectura")):
            for s in d["secs"]:
                if mapa is None and re.search(patron, s["t"], re.I) and (
                        m := re.search(r"^\s*```mermaid\s*\n(\s*(?:%%.*\n)*\s*(?:flowchart|graph)\b.*?)^\s*```", s["propio"], re.M | re.S)):
                    mapa = {"codigo": m.group(1), "doc": d["id"], "sec": s["id"], "t": s["t"]}
    return {"nombre": nombre, "frases": frases, "mapa": mapa}


def primera_frase(texto: str) -> str:
    """La primera frase para la portada; entera si es la única o si el corte partiría una marca de Markdown."""
    for m in re.finditer(r"[.!?](?=\s+[«¿¡\"*`(]*[A-ZÁÉÍÓÚÑ])", texto):
        corta = texto[:m.end()]
        if len(corta) > 30 and not corta.count("*") % 2 and not corta.count("`") % 2 and corta.count("(") == corta.count(")"):
            return corta
    return texto


def avisos(docs: list[dict], otros: list[dict], m: dict) -> list[dict]:
    """Lo que se enseña tal cual porque no sigue la plantilla: {t, refs}. La portada lo dice; nada se oculta."""
    res = []

    def pon(texto: str, refs: list = ()) -> None:
        res.append({"t": texto, "refs": list(refs)})

    def titulos(patron: str, grupos: tuple, vistos: set) -> list[dict]:
        return [{"doc": d["id"], "sec": s["id"], "t": s["t"]} for d in docs if d["grupo"] in grupos for s in d["secs"]
                if s["n"] in (2, 3) and re.search(patron, s["t"], re.I) and (d["id"], s["id"]) not in vistos]

    hechos = {(f["doc"], f["sec"]) for f in m["flujos"]}
    dentro = {(d["id"], h["id"]) for d in docs for i, s in enumerate(d["secs"]) if (d["id"], s["id"]) in hechos
              for h in d["secs"][i:s["fin"]]}
    parecen = titulos(r"\bflujo\b", ("arquitectura",), dentro)
    if not m["flujos"]:
        pon("No se reconoció ningún flujo: se buscan títulos como «Flujo 1 — Nombre».", parecen)
    elif parecen:
        pon("Hablan de un flujo, pero su título no tiene la forma «Flujo 1 — Nombre».", parecen)
    if sin := [f for f in m["flujos"] if not any(f["eps"])]:
        pon("Flujos sin entrada, proceso y salida.", [{"doc": f["doc"], "sec": f["sec"], "t": f["nombre"]} for f in sin])
    campos = [{"doc": d["id"], "sec": s["id"], "t": s["t"]} for d in docs if d["grupo"] == "db" for s in d["secs"]
              if not en_codigo(s["crudo"]) & m["tablas"].keys() and any(
                  re.match(r"(campo|columna|column|field)\b", sin_marcas(c[0]), re.I) for c, _ in tablas_md(s["lineas"]))]
    if not m["tablas"]:
        pon("No se reconoció ninguna tabla: se buscan en un diagrama erDiagram.", campos)
    elif campos:
        pon("Describen columnas de algo que no está en ningún diagrama erDiagram.", campos)
    if vacias := [n for n, t in m["tablas"].items() if not t["cols"]]:
        pon("Tablas nombradas en un diagrama sin sus columnas: " + ", ".join(vacias) + ".")
    if not m["decisiones"]:
        pon("No se reconoció ninguna decisión: se buscan tablas bajo un título con «Decisiones» o «ADR».",
            titulos(r"\badrs?\b|decisi[oó]n", ("arquitectura", "general"), set()))
    if raros := [d for d in [*docs, *otros] if d["raro"]]:
        pon("No están en UTF-8 y se leyeron como Windows-1252: revisa sus tildes.",
            [{"doc": d["id"], "sec": "", "t": d["ruta"].name} for d in raros])
    if otros:
        pon(f"{len(otros)} documentos de otras carpetas se leen completos y salen en la búsqueda, "
            "pero no alimentan flujos, tablas ni decisiones.")
    return res


def estado(informe: dict | None) -> dict | None:
    """Traduce el informe de auditar_coherencia a lo que dice la portada: qué difiere, qué se comparó y qué no."""
    if informe is None:
        return None
    if "error" in informe:
        return {"difiere": [], "si": [], "no": [f"No se pudo comparar con el código: {informe['error']}"], "dudas": []}
    c = informe.get("comparado")
    difiere = [x.get("message") or x.get("category", "") for x in informe.get("findings", [])
               if x.get("category") != "html_desactualizado"]
    if c is None:
        return {"difiere": difiere, "si": [], "no": ["El informe no dice qué comparó."], "dudas": []}
    si, no = [], []
    dudas = [f"{x['tabla']}: {x['motivo']}" for x in c.get("no_comprobables") or ()]
    tablas = c["tablas_doc"] - len(dudas)
    if tablas and c["tablas_codigo"]:
        si.append(f"{tablas} {'tabla' if tablas == 1 else 'tablas'} de diseno_db.md con las {c['tablas_codigo']} que se leyeron en los .sql y SQLite del repo")
    elif dudas and c["tablas_codigo"]:
        no.append("Ninguna tabla de diseno_db.md se pudo comparar.")
    elif not c["tablas_codigo"]:
        no.append("Las tablas no se compararon: no se leyó ninguna tabla en .sql ni en bases SQLite.")
    else:
        no.append("Las tablas no se compararon: " + ("no se leyó ninguna en un erDiagram de diseno_db.md."
                                                      if c["documento"] else "no existe docs/db/diseno_db.md."))
    if vacias := c.get("sin_leer"):
        no.append("No se leyó ninguna tabla en " + ", ".join(vacias[:5]) + (f" y {len(vacias) - 5} bases más" if len(vacias) > 5 else "") + ".")
    if c["scripts"]:
        si.append(f"que existan los {c['scripts']} scripts de scripts/ que cita architecture.md")
    else:
        no.append("architecture.md no cita archivos de scripts/ que se puedan buscar.")
    return {"difiere": difiere, "si": si, "no": no, "dudas": dudas}


def comparar(root: Path) -> dict:
    """La auditoría de siempre, sin que un fallo suyo deje al repo sin visor."""
    try:
        import auditar_coherencia
        with contextlib.redirect_stderr(io.StringIO()):
            return auditar_coherencia.run_coherence_audit(root)
    except Exception as e:  # noqa: BLE001 — la portada dice que no se pudo comparar
        return {"error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- armado

def de_git(root: Path, *patrones: str, ignorados: bool = False) -> list[Path] | None:
    """Archivos que git ve (o los que ignora); None si no hay git."""
    try:
        p = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-oi" if ignorados else "-co", "--exclude-standard",
                            "--", *patrones], capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # sin ventana en Windows
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode:
        return None
    return sorted({f for x in p.stdout.split(b"\0") if x and (f := root / os.fsdecode(x)).is_file()})


def buscar_docs(root: Path) -> list[Path]:
    """Todos los .md de docs/, menos los que git ignora (planes locales); si git los ignora todos, todos."""
    hallados = [p for p in de_git(root, "docs") or [] if p.suffix.lower() == ".md"]
    hallados = hallados or sorted(p for p in (root / "docs").rglob("*") if p.suffix.lower() == ".md" and p.is_file())
    primero = {"docs/description_proyecto.md": 0, "docs/architecture/architecture.md": 1, "docs/db/diseno_db.md": 2}

    def orden(p: Path) -> tuple:
        r = p.relative_to(root)
        return (primero.get(r.as_posix(), 9), {"docs": 0, "architecture": 1, "db": 2}.get(r.parts[-2] if len(r.parts) < 3 else r.parts[1], 3), r.as_posix())

    return sorted(hallados, key=orden)


def firma(root: Path, archivos: list[Path]) -> str:
    """Cambia con todo lo que sale en la página: los .md, lo que la portada compara con el código y el propio visor."""
    import auditar_coherencia as auditoria
    h = hashlib.sha256()
    propios = [PLANTILLA, Path(__file__), Path(__file__).with_name("auditar_coherencia.py")]
    for nombre, p in [*((p.name, p) for p in propios),
                      *((p.relative_to(root).as_posix(), p) for p in [*archivos, *sorted(auditoria._find_default_sql_files(root))] if p.is_file())]:
        h.update(nombre.encode("utf-8", "surrogateescape") + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    for p in sorted(auditoria._find_default_sqlite_files(root)):
        h.update((p.relative_to(root).as_posix() + repr(auditoria.inspect_sqlite_schema(p))).encode("utf-8", "surrogateescape"))
    with contextlib.suppress(OSError, ValueError):
        for s in auditoria.scripts_citados(root, root / "docs" / "architecture" / "architecture.md"):
            h.update(f"{s} {(root / s).exists()}\n".encode())
    db_md = root / "docs" / "db" / "diseno_db.md"
    if db_md.is_file():
        with contextlib.suppress(OSError, ValueError):
            # Cambia la firma cuando una tabla documentada pasa a nombrarse o crearse en código.
            tablas_doc = sorted(entidades_er(leer(db_md)[0])[0])
            en_cod = auditoria.tablas_en_codigo(root, tablas_doc)
            creadas = auditoria.tablas_en_codigo(root, tablas_doc, solo_creadas=True)
            h.update(repr((sorted(en_cod.items()), sorted(creadas.items()))).encode("utf-8", "surrogateescape"))
    return h.hexdigest()


def leer(p: Path) -> tuple[str, bool]:
    b = p.read_bytes()
    try:
        return b.decode("utf-8-sig").replace("\r\n", "\n"), False
    except UnicodeDecodeError:
        return b.decode("cp1252", "replace").replace("\r\n", "\n"), True


def identificador(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^\w.-]+", "-", plano).strip("-") or "doc"


def compilar(root: Path, salida: Path, coherencia: dict | None, archivos: list[Path], sello: str) -> str:
    docs, usados = [], set()
    for p in archivos:
        rel = p.relative_to(root / "docs")
        ident = identificador(rel.stem)
        if ident in usados:  # otro README: su carpeta lo distingue y el enlace no cambia si se añade uno más
            ident = identificador(rel.with_suffix("").as_posix())
        while ident in usados:
            ident += "_"
        usados.add(ident)
        carpeta = rel.parts[0] if len(rel.parts) > 1 else ""
        md, raro = leer(p)
        docs.append({"id": ident, "ruta": p, "md": md, "raro": raro,
                     "grupo": {"architecture": "arquitectura", "db": "db", "": "general"}.get(carpeta, "otro")})
    nucleo, otros = [d for d in docs if d["grupo"] != "otro"], [d for d in docs if d["grupo"] == "otro"]
    m = modelo(nucleo)
    por_ruta = {d["ruta"].resolve(): d["id"] for d in docs}

    def ligar(texto: str) -> str | None:
        if texto in m["tablas"]:
            return f"#/tabla/{texto}"
        if RUTA.match(texto) and (k := next((k for k in m["scripts"] if k == texto), None)):
            return f"#/script/{k}"
        return None

    articulos, indice, convs = [], [], {}
    for d in docs:
        def ligar_url(url: str, d: dict = d) -> str:
            if re.match(r"[a-z][\w+.-]*:|[\\/]{2}", url, re.I):
                return url
            ancla = quote(unquote(url.partition("#")[2]))
            consulta = re.search(r"\?[^#]*", url)  # `foto.png?raw=true`: no es parte del nombre
            ruta = unquote(re.split(r"[?#]", url)[0])
            if not ruta:
                return f"#/doc/{d['id']}/{ancla}"
            destino = Path(os.path.normpath(d["ruta"].resolve().parent / ruta))
            if destino in por_ruta:
                return f"#/doc/{por_ruta[destino]}" + (f"/{ancla}" if ancla else "")
            try:
                return quote(Path(os.path.relpath(destino, salida.resolve().parent)).as_posix()) + (consulta.group(0) if consulta else "")
            except ValueError:  # otra unidad de disco
                return url

        conv = convs[d["id"]] = Conversor(d["id"], ligar, ligar_url)
        articulos.append(f'<article data-doc="{d["id"]}" hidden>\n{conv.documento(d["md"])}\n</article>')
        conv.plegables = set()  # en la portada un <details> abierto en otro párrafo escondería lo que sigue
        indice.append({"id": d["id"], "ruta": d["ruta"].relative_to(root).as_posix(), "grupo": d["grupo"],
                       "titulo": conv.titulos[0]["t"] if conv.titulos else d["ruta"].stem, "indice": conv.titulos})
    r = resumen(nucleo)
    r["avisos"] = avisos(nucleo, otros, m)
    vistos = set(archivos)
    if de_git(root, "docs") is not None and not any(p.suffix.lower() == ".md" for p in de_git(root, "docs")):
        r["avisos"].append({"t": "git ignora todos los .md de docs/, así que se muestran todos.", "refs": []})
    if fuera := [p for p in de_git(root, "docs", ignorados=True) or [] if p.suffix.lower() == ".md" and p not in vistos]:
        r["avisos"].append({"t": f"{len(fuera)} .md de docs/ no se muestran porque git los ignora.", "refs": []})
    r["fecha"] = time.strftime("%d/%m/%Y %H:%M")
    crudas = [f["v"][:1].upper() + f["v"][1:] for f in r["frases"]]
    r["frases"] = [{"k": f["k"], "doc": f["doc"], "v": convs[f["doc"]].linea(f["v"][:1].upper() + re.sub(r"\s*[—–:]\s*$", "…", f["v"][1:]))} for f in r["frases"]]
    if frases := r["frases"]:
        frases[0]["corta"] = convs[frases[0]["doc"]].linea(primera_frase(crudas[0]))
    for x in m["decisiones"]:
        x["cab"], x["fila"] = [sin_marcas(c) for c in x["cab"]], [convs[x["doc"]].linea(c) for c in x["fila"]]
    est = estado(coherencia)
    c = (coherencia or {}).get("comparado") or {}
    if c.get("tablas_doc") and c.get("tablas_codigo") and (mas := [d["ruta"].name for d in nucleo if d["grupo"] == "db" and d["id"] != "diseno_db" and entidades_er(d["md"])[0]]):
        est["no"].append(f"Solo se compara diseno_db.md; también declaran tablas {', '.join(mas)}.")
    datos = json.dumps({**m, "resumen": r, "docs": indice, "coherencia": est}, ensure_ascii=False, separators=(",", ":"))
    piezas = {
        "FIRMA": sello,
        "NONCE": sello[:32],
        "TITULO": html.escape(r["nombre"] or root.name),
        "DOCUMENTOS": "\n".join(articulos),
        "DATOS": datos.replace("<", "\\u003c"),
        "MERMAID": base64.b64encode(MERMAID.read_bytes()).decode(),
    }
    return re.sub(r"\{\{(FIRMA|NONCE|TITULO|DOCUMENTOS|DATOS|MERMAID)\}\}", lambda x: piezas[x.group(1)], PLANTILLA.read_text(encoding="utf-8"))


def es_visor(p: Path) -> bool:
    if p.is_dir():
        return False
    try:
        with p.open(encoding="utf-8", errors="replace") as f:
            return "generado por render_docs.py" in f.read(400)
    except FileNotFoundError:
        return False


def al_dia(root: Path, salida: Path, archivos: list[Path]) -> bool:
    if salida.is_dir():
        return False
    try:
        with salida.open(encoding="utf-8", errors="replace") as f:
            return firma(root, archivos) in f.read(400)
    except FileNotFoundError:
        return False


def generar(root: Path, salida: Path, coherencia: dict | None = None, vale=lambda: True) -> int:
    """Escribe la página y devuelve sus KB; 0 si al ir a escribir `vale()` dice que ese archivo ya no es nuestro."""
    archivos = buscar_docs(root)
    sello = firma(root, archivos)  # antes de leer nada: si algo cambia mientras tanto, la página no queda «al día»
    texto = compilar(root, salida, comparar(root) if coherencia is None else coherencia, archivos, sello)
    temporal = salida.with_name(f".{salida.name}.{os.getpid()}.tmp")
    try:
        temporal.write_bytes(texto.encode("utf-8", "replace"))
        for intento in range(15):  # en Windows no se puede reemplazar mientras alguien lo lee
            if not vale():
                return 0
            try:
                os.replace(temporal, salida)
                break
            except PermissionError:
                if intento == 14:
                    raise
                time.sleep(0.2)
    finally:
        temporal.unlink(missing_ok=True)
    return len(texto) // 1024


def en_fondo(root: Path, salida: Path, caduca: int = 300, otra: bool = True) -> int:
    """Un solo proceso por visor: el que llega mientras otro trabaja se va, y el que trabaja mira otra vez al terminar."""
    clave = hashlib.sha256(os.path.normcase(str(salida.resolve())).encode("utf-8", "replace")).hexdigest()[:16]
    turno = Path(tempfile.gettempdir()) / f"project-suite-visor-{clave}.lock"
    with contextlib.suppress(OSError):
        if time.time() - turno.stat().st_mtime > caduca:  # quedó de un proceso que murió
            turno.unlink()
    try:
        os.close(os.open(turno, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return 0
    try:
        for _ in range(5):
            if not es_visor(salida) or al_dia(root, salida, buscar_docs(root)):
                break
            generar(root, salida, None, lambda: es_visor(salida))
    finally:
        turno.unlink(missing_ok=True)
    if otra and es_visor(salida) and not al_dia(root, salida, buscar_docs(root)):  # alguien guardó justo antes de soltar el turno
        return en_fondo(root, salida, caduca, False)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--check", action="store_true", help="no escribe: sale con 1 si el HTML no corresponde a los .md")
    ap.add_argument("--fondo", action="store_true", help="para los hooks: actualiza solo si hace falta y de a uno por repo")
    ap.add_argument("--coherencia", type=Path, help="JSON de auditar_coherencia.py --json; sin él se compara al compilar")
    a = ap.parse_args(argv)
    root = a.root.resolve()
    salida = a.output or root / "docs" / "index.html"
    archivos = buscar_docs(root)
    if not archivos:
        print(f"No hay .md en {root / 'docs'}", file=sys.stderr)
        return 1
    if salida.is_file() and not a.output and not es_visor(salida):
        print(f"{salida} no lo hizo render_docs.py: no se toca. Usa -o para escribir en otro sitio.", file=sys.stderr)
        return 1
    if a.fondo:
        return en_fondo(root, salida)
    if a.check:
        hecho = al_dia(root, salida, archivos)
        print("OK: el visor está al día" if hecho else f"{salida} no corresponde a los .md: corre render_docs.py")
        return 0 if hecho else 1
    kb = generar(root, salida, json.loads(a.coherencia.read_text(encoding="utf-8-sig")) if a.coherencia else None,
                 lambda: bool(a.output) or not salida.exists() or es_visor(salida))
    if not kb:
        print(f"{salida} cambió mientras se compilaba: no se toca.", file=sys.stderr)
        return 1
    print(f"OK: {salida} ({len(archivos)} documentos, {kb} KB)")
    return 0


if __name__ == "__main__":
    for canal in (sys.stdout, sys.stderr):
        canal.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
