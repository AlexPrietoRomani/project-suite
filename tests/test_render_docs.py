"""El visor único no pierde nada del Markdown y se queda igual que él. Ejemplos inventados."""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import render_docs  # noqa: E402

ARQUITECTURA = r"""---
author: Equipo Demo
---
# Arquitectura — Biblioteca

> Nota con `código` y [enlace](../db/diseno_db.md#mapa).
sigue la nota sin marca

Título subrayado
================

## 1. Flujos de datos — mapa maestro

```mermaid
flowchart LR
  F1["1 · Carga"] -->|"libros"| F2["2 · Consulta"]
```

| # | Flujo | Entrada | Proceso | Salida |
|---|---|---|---|---|
| 1 | Carga | CSV | limpia | `libro` |
| 2 | Consulta | texto | busca | lista | celda sobrante |

## 2. Flujo 1 — Carga
**Entrada → Proceso → Salida:** CSV → limpia → tabla
Scripts: `src/{leer,guardar}.py`. Ver §3 y ADR-1.

1. Uno
   - Anidado con 3 espacios

     Párrafo dentro del punto

   ```python
   # no es título
   x = "a|b"
   ```
2. Dos
  * dos espacios
- [x] hecha
- [ ] pendiente

```texto en una línea```

Después del bloque, `C\d{4}` y C:\nueva\1 y a < b & c, 2 * 3 * 4, snake_case_largo.

~~~
cuerpo de tildes
~~~

## 3. Flujo 2 — Consulta

Texto <script>alert(1)</script> y <br> salto. Cierre </script> suelto. [malo](javascript:alert(1))

::: cosa rara que nadie reconoce {.x}
| tabla | rota
fin

## 4. Decisiones (ADRs)

| Decisión | Alternativa | Razón |
|---|---|---|
| **ADR-1:** Carga en lote | En vivo | Toca `libro` |

```sql
SELECT 1 -- bloque sin cerrar
"""

DATOS = """# Diseño de datos — Biblioteca

## Mapa

```mermaid
erDiagram
    libro ||--o{ prestamo : "libro_id"
    libro {
        INTEGER libro_id PK
        VARCHAR titulo "en español"
    }
```

| Tabla | Quién escribe | Lector |
|---|---|---|
| `libro` | `src/guardar.py` | `src/buscar.py` |

### Diccionario — `libro`

| Columna | Notas |
|---|---|
| `titulo` | con \\| barra |
"""


BR = re.compile(r"</?(?:br|sub|sup|kbd|details|summary|u|b|i)\s*/?>", re.I)


def letras(texto: str) -> str:
    """Solo letras y cifras, seguidas: los espacios y signos cambian de forma al convertir; las letras no."""
    return "".join(re.findall(r"[^\W_]+", BR.sub(" ", html.unescape(BR.sub(" ", texto)))))


def letras_md(texto: str) -> str:
    """Un .md leído sin el conversor: solo se quita lo que GitHub tampoco enseña."""
    texto = re.sub(r"<!--.*?-->", " ", texto.lstrip("\ufeff"), flags=re.S)
    texto = re.sub(r"^(\s*(?:[-*+>]\s*|\d+[.)]\s+)*)(`{3,}|~{3,})[^`\n]*$", " ", texto, flags=re.M)  # vallas
    texto = re.sub(r"^((?:\s*>)*\s*(?:[-*+]\s+)*)\d+[.)](?=\s)", r"\1", texto, flags=re.M)  # número de lista
    texto = re.sub(r"^((?:\s*>)*\s*(?:[-*+]\s+)*)\[[ xX]\]", r"\1", texto, flags=re.M)
    texto = re.sub(r"\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)", "] ", texto)  # destino de un enlace
    return letras(texto)


class _Texto(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.docs: dict[str, list[str]] = {}
        self.actual: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "article":
            self.actual = a["data-doc"]
            self.docs[self.actual] = []
        elif self.actual and tag == "img":
            self.docs[self.actual].append(a.get("alt") or "")
        elif self.actual and tag not in ("a", "code", "strong", "em", "del"):
            self.docs[self.actual].append(" ")

    def handle_endtag(self, tag):
        if tag == "article":
            self.actual = None

    def handle_data(self, data):
        if self.actual:
            self.docs[self.actual].append(data)


def etiquetas(pagina: str) -> list[tuple[str, list]]:
    vistas: list[tuple[str, list]] = []
    p = HTMLParser()
    p.handle_starttag = lambda tag, attrs: vistas.append((tag, attrs))
    p.feed(pagina)
    return vistas


def letras_html(pagina: str) -> dict[str, str]:
    p = _Texto()
    p.feed(pagina)
    return {k: letras("".join(v)) for k, v in p.docs.items()}


class TestVisor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for ruta, texto in (("architecture/architecture.md", ARQUITECTURA), ("db/diseno_db.md", DATOS)):
            (self.root / "docs" / ruta).parent.mkdir(parents=True, exist_ok=True)
            (self.root / "docs" / ruta).write_text(texto, encoding="utf-8")
        self.salida = self.root / "docs" / "index.html"
        self.assertEqual(render_docs.main(["--root", str(self.root)]), 0)
        self.pagina = self.salida.read_text(encoding="utf-8")
        self.datos = json.loads(re.search(r'id="datos">(.*?)</script>', self.pagina, re.S).group(1))

    def test_no_falta_ni_una_letra_y_van_en_orden(self) -> None:
        paginas = letras_html(self.pagina)
        self.assertEqual(paginas["architecture"], letras_md(ARQUITECTURA))
        self.assertEqual(paginas["diseno_db"], letras_md(DATOS))

    def test_estructura(self) -> None:
        art = self.pagina.split('data-doc="architecture"')[1].split("</article>")[0]
        self.assertEqual(len(re.findall(r"<h[1-6]\b", art)), 6)  # `# no es título` va dentro de un bloque
        self.assertEqual((art.count("<table>"), art.count('class="dia"')), (2, 1))
        self.assertIn("celda sobrante", art)
        self.assertNotIn("<script>alert", art)
        self.assertNotIn("javascript:", art)
        self.assertIn('href="#/doc/diseno_db/mapa"', art)
        self.assertIn("C\\d{4}", html.unescape(art))

    def test_modelo_para_navegar(self) -> None:
        d = self.datos
        self.assertEqual([(f["id"], f["eps"][0]) for f in d["flujos"]], [("1", "CSV"), ("2", "texto")])
        self.assertEqual(d["flujos"][0]["escribe"], ["libro"])
        self.assertEqual(d["tablas"]["libro"]["lee"], ["src/buscar.py"])
        self.assertEqual([c["c"] for c in d["tablas"]["libro"]["cols"]], ["libro_id", "titulo"])
        self.assertEqual(d["tablas"]["libro"]["dicc"][0]["sec"], "diccionario--libro")
        self.assertEqual((d["decisiones"][0]["id"], d["decisiones"][0]["flujos"]), ("ADR-1", ["1"]))
        self.assertIn("flowchart LR", d["resumen"]["mapa"]["codigo"])

    def test_check_avisa_cuando_cambia_el_md(self) -> None:
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 0)
        with (self.root / "docs/db/diseno_db.md").open("a", encoding="utf-8") as f:
            f.write("\nalgo nuevo\n")
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 1)

    def test_check_avisa_cuando_tabla_doc_se_nombra_en_py(self) -> None:
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 0)
        self.pon("app.py", 'def leer(con):\n    return con.execute(\'SELECT * FROM "prestamo"\')\n')
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 1)

    def test_git_no_abre_ventanas(self) -> None:
        real, usados = subprocess.run, []
        def espia(*a, **k):
            usados.append(k.get("creationflags"))
            return real(*a, **k)
        with mock.patch.object(subprocess, "run", espia):
            render_docs.firma(self.root, render_docs.buscar_docs(self.root))
            render_docs.comparar(self.root)
        self.assertGreater(len(usados), 2)
        self.assertEqual(set(usados), {getattr(subprocess, "CREATE_NO_WINDOW", 0)})

    def test_firma_cambia_al_pasar_de_lectura_a_creacion(self) -> None:
        archivos = [self.root / "docs/db/diseno_db.md"]
        self.pon("carga.R", 'dbReadTable(con, "prestamo")\n')
        f_lectura = render_docs.firma(self.root, archivos)
        self.pon("carga.R", 'dbWriteTable(con, "prestamo", datos)\n')
        f_creacion = render_docs.firma(self.root, archivos)
        self.assertNotEqual(f_lectura, f_creacion)

    def compila(self, *mas: str) -> dict:
        self.assertEqual(render_docs.main(["--root", str(self.root), *mas]), 0)
        self.pagina = self.salida.read_text(encoding="utf-8")
        return json.loads(re.search(r'id="datos">(.*?)</script>', self.pagina, re.S).group(1))

    def pon(self, ruta: str, texto: str | bytes) -> None:
        p = self.root / ruta
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(texto if isinstance(texto, bytes) else texto.encode("utf-8"))

    def test_entra_cualquier_md_de_docs_y_la_portada_dice_que_no_reconocio(self) -> None:
        self.pon("docs/architecture/architecture.md", "# Taller\n\n## 4. Flujo de un préstamo\n\nTexto libre.\n")
        self.pon("docs/db/diseno_db.md", "# Datos\n\n## Contrato `ficha`\n\n| Campo | Nota |\n|---|---|\n| `a` | b |\n")
        self.pon("docs/notas/2026/README.md", "# Nota suelta\n\nPárrafo único.\n")
        self.pon("docs/README.md", "# Portada\n")
        self.pon("docs/notas/vieja.md", "# Año viejo\n".encode("cp1252"))
        d = self.compila()
        self.assertEqual({x["ruta"] for x in d["docs"]}, {
            "docs/architecture/architecture.md", "docs/db/diseno_db.md", "docs/notas/2026/README.md", "docs/README.md",
            "docs/notas/vieja.md"})
        self.assertIn("Párrafo único.", self.pagina)
        self.assertIn("Año viejo", self.pagina)
        avisos = {a["t"].split(":")[0].split(" y ")[0]: [r["t"] for r in a["refs"]] for a in d["resumen"]["avisos"]}
        self.assertEqual(avisos["No se reconoció ningún flujo"], ["4. Flujo de un préstamo"])
        self.assertEqual(avisos["No se reconoció ninguna tabla"], ["Contrato ficha"])
        self.assertEqual(avisos["No están en UTF-8"], ["vieja.md"])
        self.assertTrue(any(a["t"].startswith("2 documentos de otras carpetas") for a in d["resumen"]["avisos"]))

    def test_lo_que_git_ignora_no_entra_y_se_dice(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.pon(".gitignore", "docs/task/\n")
        self.pon("docs/task/plan.md", "# Plan privado\n")
        d = self.compila()
        self.assertNotIn("Plan privado", self.pagina)
        self.assertTrue(any(a["t"].startswith("1 .md de docs/ no se muestran") for a in d["resumen"]["avisos"]))

    def test_portada_no_dice_que_coincide_si_no_comparo(self) -> None:
        c = self.datos["coherencia"]
        self.assertEqual((c["difiere"], c["si"]), ([], []))
        self.assertIn("no se leyó ninguna tabla", c["no"][0])
        self.assertNotIn("coinciden con el código", self.pagina)

    def test_diferencias_en_los_dos_sentidos(self) -> None:
        self.pon("esquema.sql", "CREATE TABLE libro (libro_id INTEGER, titulo VARCHAR);\nCREATE TABLE multa (id INTEGER);\n")
        c = self.compila()["coherencia"]
        self.assertEqual(len(c["difiere"]), 2, c["difiere"])
        self.assertTrue(any("'multa' presente en código" in x for x in c["difiere"]))
        self.assertTrue(any("'prestamo' documentada" in x and "ausente" in x for x in c["difiere"]))
        self.assertIn("2 tablas de diseno_db.md con las 2", c["si"][0])

    def test_check_avisa_cuando_cambia_un_sql(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.compila()
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 0)
        self.pon("esquema.sql", "CREATE TABLE multa (id INTEGER);\n")
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 1)

    def test_fondo_actualiza_y_va_de_a_uno(self) -> None:
        hechas = []
        real = render_docs.generar

        def generar(*a):
            hechas.append(1)
            kb = real(*a)
            if len(hechas) == 1:  # llega otra edición antes de terminar: el segundo proceso se va y este la recoge
                self.pon("docs/nueva.md", "# Llegó tarde\n")
                self.assertEqual(render_docs.main(["--root", str(self.root), "--fondo"]), 0)
                self.assertEqual(len(hechas), 1)
            return kb

        render_docs.generar = generar
        self.addCleanup(setattr, render_docs, "generar", real)
        self.pon("docs/otra.md", "# Otra\n")
        self.compila("--fondo")
        self.assertEqual(len(hechas), 2)
        self.assertIn("Llegó tarde", self.pagina)
        self.compila("--fondo")
        self.assertEqual(len(hechas), 2)  # nada cambió
        self.assertEqual([p.name for p in self.salida.parent.glob(".*")], [])

    def test_no_pisa_un_index_ajeno(self) -> None:
        self.salida.write_text("<h1>página del equipo</h1>", encoding="utf-8")
        self.assertEqual(render_docs.main(["--root", str(self.root)]), 1)
        self.assertEqual(self.salida.read_text(encoding="utf-8"), "<h1>página del equipo</h1>")

    def test_un_nombre_largo_se_corta_en_sus_separadores(self) -> None:
        self.assertEqual(render_docs.Conversor("").linea("`src/carga/leer_libros.py`"),
                         "<code>src/<wbr>carga/<wbr>leer_<wbr>libros.py</code>")
        self.assertNotIn("overflow-wrap:anywhere", render_docs.PLANTILLA.read_text(encoding="utf-8"))

    def test_la_portada_empieza_con_una_sola_frase(self) -> None:
        frase = render_docs.primera_frase
        self.assertEqual(frase("Presta libros a los vecinos del barrio. Nunca cobra multas."),
                         "Presta libros a los vecinos del barrio.")
        for entera in ("Usa la v. 2.5 del catálogo y nada más", "Un texto con **negrita larga. Que sigue** hasta el final"):
            self.assertEqual(frase(entera), entera)

    def test_una_edicion_durante_la_compilacion_no_queda_al_dia(self) -> None:
        real = render_docs.comparar
        self.addCleanup(setattr, render_docs, "comparar", real)
        render_docs.modelo_real = render_docs.modelo
        self.addCleanup(setattr, render_docs, "modelo", render_docs.modelo_real)

        def modelo(docs):  # los .md ya se leyeron; el autor guarda otra vez
            self.pon("docs/otra.md", "# Texto nuevo\n")
            return render_docs.modelo_real(docs)

        self.pon("docs/otra.md", "# Texto viejo\n")
        render_docs.modelo = modelo
        self.compila()
        self.assertIn("Texto viejo", self.pagina)
        self.assertEqual(render_docs.main(["--root", str(self.root), "--check"]), 1)

    def test_un_md_hostil_no_mete_atributos_ni_scripts(self) -> None:
        malos = ['![a" onerror="alert(1)](x.png)', '![a `"onerror=alert(1) b` c](x.png)', '<https://a"onmouseover=alert(1)//>',
                 'https://a.test/"onmouseover=alert(1)', "[x](./javascript:alert(1))", "[x](\x01javascript:alert(1))",
                 "[x](java&#115;cript:alert(1))", "[x](<javascript:alert(1)>)", "![x](javascript:alert(1))"]
        filas = "".join(f"| {m} | {m} |\n" for m in malos)
        self.pon("docs/malo.md", "# Malo\n\n" + "\n\n".join(malos) + "\n\n<!-- <script> en un comentario\n")
        self.pon("docs/architecture/architecture.md", f"# A\n\n## Resumen\n\n{malos[4]} y un texto largo para la portada.\n\n"
                                                      f"## Decisiones\n\n| D | R |\n|---|---|\n{filas}\n## <!-- <script> título\n")
        d = self.compila()
        trozos = [self.pagina.split('id="articulos">')[1].split('<script type="application/json"')[0]]
        trozos += [c for x in d["decisiones"] for c in x["fila"]] + [f["v"] for f in d["resumen"]["frases"]]
        self.assertGreater(len(trozos), 18)
        for t in trozos:
            for tag, attrs in etiquetas(t):
                self.assertNotEqual(tag, "script")
                for k, v in attrs:
                    self.assertFalse(k.startswith("on"), (k, v))
                    self.assertIsNone(re.match(r"[\x00-\x20]*javascript:", v or "", re.I), (k, v))
        self.assertNotIn("<", self.pagina.split('id="datos">')[1].split("</script>")[0])

    def test_una_imagen_de_internet_queda_como_enlace(self) -> None:
        linea = render_docs.Conversor("").linea
        self.assertEqual(linea("![foto](https://a.test/p.png)"), '<a href="https://a.test/p.png">foto</a>')
        self.assertNotIn("<img", linea("![foto](//a.test/p.png)"))
        self.assertIn('<img src="p.png"', linea("![foto](p.png)"))
        self.assertIn("default-src 'none'", self.pagina)

    def test_etiqueta_suelta_y_entidad_son_texto(self) -> None:
        linea = render_docs.Conversor("").linea
        self.assertEqual(linea("archivo_<i>.csv"), "archivo_&lt;i&gt;.csv")
        self.assertEqual(linea("&lt;b&gt; H<sub>2</sub>O<br>fin"), "&lt;b&gt; H<sub>2</sub>O<br>fin")

    def test_un_arbol_con_sangria_conserva_su_forma(self) -> None:
        self.pon("docs/arbol.md", "# Árbol\n\n    src/\n      *.py\n\n    docs/*.md\n\nfin\n")
        self.compila()
        self.assertIn('<pre class="cod"><code>src/\n  *.py\n\ndocs/*.md</code></pre>', self.pagina)

    def test_un_titulo_comentado_no_es_un_flujo(self) -> None:
        self.pon("docs/architecture/architecture.md", ARQUITECTURA.replace("## 4. ", "<!--\n## 9. Flujo 9 — Viejo\n-->\n\n## 4. "))
        self.assertEqual([f["id"] for f in self.compila()["flujos"]], ["1", "2"])

    def test_texto_raro_no_cuelga_ni_rompe(self) -> None:
        self.pon("docs/raro.md", "# a" + " " * 20000 + "b\n\n" + ">" * 1200 + " hondo\n\n## C#\n")
        inicio = time.monotonic()
        self.compila()
        linea = render_docs.Conversor("").documento
        for t in ("`a` *.py " * 6000, "<https://a" * 6000, "a" + " " * 30000 + "b\nc", "<!-- a\n" * 6000, "9" * 5000 + ". x"):
            self.assertTrue(linea(t))
        self.assertLess(time.monotonic() - inicio, 20)
        self.assertIn("hondo", self.pagina)
        self.assertIn("C#</h2>", self.pagina)

    def test_enlaces(self) -> None:
        self.pon("docs/mi doc.md", "# Mío\n")
        self.pon("docs/a.md", "# A\n\n[z](mi%20doc.md) [p](#100%) <https://a.test/?x=1&y=2> https://b.test/<br>fin\n")
        self.compila()
        self.assertIn('href="#/doc/mi-doc"', self.pagina)
        self.assertIn('href="#/doc/a/100%25"', self.pagina)
        self.assertIn('<a href="https://a.test/?x=1&amp;y=2">https://a.test/?x=1&amp;y=2</a>', self.pagina)
        self.assertIn('<a href="https://b.test/">https://b.test/</a><br>fin', self.pagina)

    def test_la_firma_sigue_a_los_scripts_y_a_la_base(self) -> None:
        self.pon("docs/architecture/architecture.md", "# A\n\n`scripts/propio.py` y `scripts/render_docs.py`\n")
        self.pon("scripts/propio.py", "")
        base = self.root / "datos.sqlite"

        def sql(orden: str) -> None:
            c = sqlite3.connect(base)
            c.execute(orden)
            c.commit()
            c.close()

        sql("CREATE TABLE uno (id INTEGER)")
        d = self.compila()
        self.assertIn("los 1 scripts", " ".join(d["coherencia"]["si"]))  # el que trae el plugin no se cuenta
        revisa = ["--root", str(self.root), "--check"]
        sql("INSERT INTO uno VALUES (1)")
        self.assertEqual(render_docs.main(revisa), 0)
        sql("CREATE TABLE dos (id INTEGER)")
        self.assertEqual(render_docs.main(revisa), 1)
        self.compila()
        base.unlink()
        sql("CREATE TABLE cinco (id INTEGER)")
        sql("CREATE TABLE seis (id INTEGER)")  # recreada: mismo número de cambios, otras tablas
        self.assertEqual(render_docs.main(revisa), 1)
        self.compila()
        (self.root / "scripts/propio.py").unlink()
        self.assertEqual(render_docs.main(revisa), 1)

    def test_mirar_una_base_en_wal_no_deja_archivos(self) -> None:
        c = sqlite3.connect(self.root / "w.sqlite")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE uno (id INTEGER)")
        c.close()
        render_docs.firma(self.root, [])
        self.assertEqual([p.name for p in self.root.glob("w.sqlite*")], ["w.sqlite"])

    def test_la_portada_no_toma_el_subrayado_por_texto(self) -> None:
        self.pon("docs/description_proyecto.md", "Resumen del proyecto\n" + "=" * 45 + "\n\nEste sistema presta libros a los socios de la biblioteca.\n")
        self.assertIn("presta libros", self.compila()["resumen"]["frases"][0]["corta"])

    def test_un_comentario_dentro_de_un_parrafo_no_abre_un_bloque(self) -> None:
        self.assertNotIn("<pre", render_docs.Conversor("").documento("a\n    <!-- x -->\nb"))

    def test_una_base_ilegible_no_cuenta_como_comparada(self) -> None:
        self.pon("rota.sqlite", "esto no es una base")
        self.assertIn("No se leyó ninguna tabla en rota.sqlite.", self.compila()["coherencia"]["no"])

    def test_una_entidad_sin_punto_y_coma_es_texto(self) -> None:
        linea = render_docs.Conversor("").linea
        url = "https://a.test/?id=1&amp;region=cl&amp;copy=2"
        self.assertEqual(linea("https://a.test/?id=1&region=cl&copy=2 &notify &copy;"), f'<a href="{url}">{url}</a> &amp;notify ©')

    def test_la_consulta_de_una_ruta_local_no_es_parte_del_nombre(self) -> None:
        self.pon("docs/a.md", "# A\n\n![l](img/a%20b.png?raw=true)\n")
        self.compila()
        self.assertIn('src="img/a%20b.png?raw=true"', self.pagina)

    def test_un_enlace_no_lleva_otro_dentro(self) -> None:
        linea = render_docs.Conversor("", lambda t: "#/tabla/t").linea
        self.assertEqual(linea("[https://a.test](x.md)"), '<a href="x.md">https://a.test</a>')
        self.assertEqual(linea("[`t`](x.md)"), '<a href="x.md"><code>t</code></a>')
        self.assertEqual(linea("[![b](i.png)](x.md)"), '<a href="x.md"><img src="i.png" alt="b"></a>')

    def test_los_titulos_del_modelo_son_los_que_se_dibujan(self) -> None:
        texto = ("---\n# nota\n---\n# Uno\n\n```text\n```python\n# no\n```\n\n## Dos\n\nTres\n====\n\n"
                 "    <!-- barra -->\n    <nav>\n\n- <!--\n  ## no\n  -->\n\n## Cuatro\n\n1. ```bash\n   npm i\n   ```\n\n## Cinco\n\n    x\n===\n")
        conv = render_docs.Conversor("x")
        pagina = conv.documento(texto)
        self.assertEqual([t["t"] for t in conv.titulos], ["Uno", "Dos", "Tres", "Cuatro", "Cinco"])
        self.assertEqual([s["id"] for s in render_docs.secciones(texto)], [t["id"] for t in conv.titulos])
        self.assertIn("&lt;!-- barra --&gt;\n&lt;nav&gt;", pagina)

    def test_un_details_repartido_no_llega_abierto_a_la_portada(self) -> None:
        self.pon("docs/description_proyecto.md", "# P\n\n## Resumen\n\nTexto largo que abre <details> y sigue con algo más.\n\nfin</details>\n")
        for f in self.compila()["resumen"]["frases"]:
            self.assertNotIn("<details>", f["v"] + f.get("corta", ""))

    def test_espera_si_alguien_lee_la_pagina(self) -> None:
        real, veces = os.replace, []

        def replace(a, b):
            veces.append(1)
            if len(veces) < 3:
                raise PermissionError(5, "ocupado")
            real(a, b)

        with mock.patch.object(render_docs.os, "replace", replace):
            self.compila()
        self.assertEqual(len(veces), 3)

    def test_si_git_ignora_todos_se_dice(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.pon(".gitignore", "docs/\n")
        self.assertTrue(any("git ignora todos" in a["t"] for a in self.compila()["resumen"]["avisos"]))

    def test_el_cierre_no_da_por_bueno_un_visor_viejo(self) -> None:
        import verificar_dod
        self.pon("docs/architecture/architecture.md", "# A\n")
        self.compila()
        self.pon("docs/nueva.md", "# Recién llegada\n")
        clave = render_docs.hashlib.sha256(os.path.normcase(str(self.salida.resolve())).encode()).hexdigest()[:16]
        turno = Path(tempfile.gettempdir()) / f"project-suite-visor-{clave}.lock"
        turno.write_text("")  # otro proceso trabaja, o murió hace poco
        self.addCleanup(turno.unlink, missing_ok=True)
        self.assertEqual(verificar_dod.check_docs_sync(self.root)["checks"]["visor"], "PASS")
        self.assertIn("Recién llegada", self.salida.read_text(encoding="utf-8"))

    def test_un_index_que_cambia_de_dueno_a_media_compilacion_se_respeta(self) -> None:
        real = render_docs.modelo
        self.addCleanup(setattr, render_docs, "modelo", real)
        for final in ("<h1>De otro</h1>", None):  # alguien pone el suyo, o quita el visor
            self.compila()
            self.pon("docs/otra.md", f"# Cambio {final}\n")

            def modelo(docs, final=final):
                self.salida.unlink() if final is None else self.pon("docs/index.html", final)
                return real(docs)

            render_docs.modelo = modelo
            render_docs.main(["--root", str(self.root), "--fondo"])
            render_docs.modelo = real
            self.assertEqual(self.salida.read_text(encoding="utf-8") if self.salida.exists() else None, final)
            self.salida.unlink(missing_ok=True)

    def test_un_index_ajeno_que_llega_al_comprobar_se_respeta(self) -> None:
        real, veces = render_docs.al_dia, []

        def al_dia(*a):
            veces.append(1)
            if len(veces) == 1:
                self.pon("docs/index.html", "<h1>De otro</h1>")
            return real(*a)

        with mock.patch.object(render_docs, "al_dia", al_dia):
            render_docs.main(["--root", str(self.root), "--fondo"])
        self.assertEqual(self.salida.read_text(encoding="utf-8"), "<h1>De otro</h1>")

    def test_la_flecha_de_un_diagrama_no_cierra_un_comentario(self) -> None:
        dibujo = "```mermaid\nflowchart LR\n  A --> B\n```\n"
        abierto = f"<!-- nota sin cerrar\n\nTexto importante.\n\n## Dos\n\n{dibujo}"
        conv = render_docs.Conversor("x")
        pagina = conv.documento(abierto)
        self.assertIn("Texto importante.", pagina)
        self.assertIn("A --&gt; B", pagina)
        self.assertEqual([s["id"] for s in render_docs.secciones(abierto)], [t["id"] for t in conv.titulos])
        self.assertEqual(render_docs.Conversor("x").documento(f"<!-- viejo\n{dibujo}-->\nfin"), "<p>fin</p>")

    def test_un_comentario_abierto_en_una_vineta_acaba_con_ella(self) -> None:
        for texto, ids in (("- <!-- nota\n## Titulo\n-->\n", ["titulo"]), ("1. <!-- nota\n## Titulo\n-->\n", ["titulo"]),
                           ("- <!-- nota\n  ## No\n  -->\n\n## Si\n", ["si"]),
                           ("- <!-- nota\n  ## Uno\n<!-- z -->\n", ["uno"]),
                           ("  - <!-- nota\n  ## Si\n-->\n", ["si"]),
                           ("- padre\n  - <!-- nota\n  ## Si\n-->\n", ["si"]),
                           ("- <!-- nota\n---\n  ## Si\n-->\n", ["si"]),
                           ("- <!-- nota\n\n## Uno\n\n<!--\n## No\n-->\n## Dos\n", ["uno", "dos"]),
                           ("<!-- nota\n- ```mermaid\n  A --> B\n  ```\n## Oculto\n-->\n## Fin\n", ["fin"])):
            conv = render_docs.Conversor("x")
            conv.documento(texto)
            self.assertEqual([t["id"] for t in conv.titulos], ids, texto)
            self.assertEqual([s["id"] for s in render_docs.secciones(texto)], ids, texto)

    def test_una_base_que_no_es_wal_no_se_lee_como_inmutable(self) -> None:
        import auditar_coherencia
        base = self.root / "viva.sqlite"
        c = sqlite3.connect(base)
        c.execute("CREATE TABLE uno (id INTEGER)")
        c.commit()
        vistas = []
        real = sqlite3.connect
        with mock.patch.object(auditar_coherencia.sqlite3, "connect", lambda u, **k: vistas.append(u) or real(u, **k)):
            self.assertIn("uno", auditar_coherencia.inspect_sqlite_schema(base))
            c.execute("PRAGMA journal_mode=WAL")
            c.close()
            self.assertIn("uno", auditar_coherencia.inspect_sqlite_schema(base))
        self.assertEqual(["immutable" in u for u in vistas], [False, True])

    def test_una_base_en_red_se_abre_solo_para_leer(self) -> None:
        import auditar_coherencia
        from pathlib import PurePosixPath, PureWindowsPath
        uri = auditar_coherencia.uri_solo_lectura
        self.assertEqual(uri(PureWindowsPath(r"\\servidor\recurso\a#b.sqlite")), "file:////servidor/recurso/a%23b.sqlite?mode=ro")
        self.assertEqual(uri(PureWindowsPath(r"C:\x\a.sqlite")), "file:///C:/x/a.sqlite?mode=ro")
        self.assertEqual(uri(PurePosixPath("/x/a.sqlite")), "file:///x/a.sqlite?mode=ro")

    def test_un_visor_borrado_al_mirarlo_no_es_un_error(self) -> None:
        self.compila()
        with mock.patch.object(Path, "is_file", lambda _: True):
            self.assertFalse(render_docs.es_visor(self.root / "docs/no_esta.html"))
            self.assertFalse(render_docs.al_dia(self.root, self.root / "docs/no_esta.html", []))
        self.assertFalse(render_docs.es_visor(self.root / "docs"))  # una carpeta con ese nombre tampoco
        self.assertFalse(render_docs.al_dia(self.root, self.root / "docs", []))

    def test_compilar_a_mano_respeta_un_index_ajeno_que_llega_mientras(self) -> None:
        self.compila()
        real = render_docs.modelo

        def modelo(docs):
            self.pon("docs/index.html", "<h1>De otro</h1>")
            return real(docs)

        with mock.patch.object(render_docs, "modelo", modelo):
            self.assertEqual(render_docs.main(["--root", str(self.root)]), 1)
        self.assertEqual(self.salida.read_text(encoding="utf-8"), "<h1>De otro</h1>")

    def test_una_base_con_almohadilla_en_la_ruta_se_lee(self) -> None:
        import auditar_coherencia
        base = self.root / "a#b%20.sqlite"
        c = sqlite3.connect(base)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE uno (id INTEGER)")
        c.close()
        self.assertIn("uno", auditar_coherencia.inspect_sqlite_schema(base))
        self.assertEqual([p.name for p in self.root.glob("a#b*")], [base.name])

    def test_un_index_ajeno_no_se_toca_ni_estorba(self) -> None:
        import suite
        self.pon("docs/index.html", "<h1>De otro</h1>")
        self.assertEqual(suite.run_html_subcommand([], self.root), 0)
        self.assertEqual(self.salida.read_text(encoding="utf-8"), "<h1>De otro</h1>")

    def test_un_recuadro_no_es_una_decision(self) -> None:
        with (self.root / "docs/db/diseno_db.md").open("a", encoding="utf-8") as f:
            f.write("\n## Los tres recuadros\n\n| Recuadro | Celdas |\n|---|---|\n| `K-1` | 3 |\n")
        self.assertEqual(render_docs.main(["--root", str(self.root)]), 0)
        datos = json.loads(re.search(r'id="datos">(.*?)</script>', self.salida.read_text(encoding="utf-8"), re.S).group(1))
        self.assertEqual([d["id"] for d in datos["decisiones"]], ["ADR-1"])

    def test_el_mapa_no_abre_cortado_por_los_dos_lados(self) -> None:
        self.assertNotIn("(r.w*esc-ancho)/2", render_docs.PLANTILLA.read_text(encoding="utf-8"))

    def test_no_pide_nada_a_internet(self) -> None:
        plantilla = render_docs.PLANTILLA.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"""(?:src|href)=["']https?:|@import|url\(\s*["']?https?:""", plantilla))

    def test_titulos_en_citas_y_listas_coinciden_con_la_pagina(self) -> None:
        texto = (
            "# Inicio\n\n"
            "> ## Aviso\n\n"
            "> > ## Anidado\n\n"
            "> ```python\n> # comentario\n> ```\n\n"
            "- x\n    ## V\n\n"
            "- x\n      ## W\n\n"
            "  - x\n      ## Z\n\n"
            "> # comentario\n"
        )
        conv = render_docs.Conversor("doc")
        conv.documento(texto)
        self.assertEqual([t["t"] for t in conv.titulos], ["Inicio", "Aviso", "Anidado", "V", "Z", "comentario"])
        self.assertEqual([t["crudo"] for t in conv.titulos], ["Inicio", "Aviso", "Anidado", "V", "Z", "comentario"])
        self.assertEqual([s["id"] for s in render_docs.secciones(texto)], [t["id"] for t in conv.titulos])
        self.assertEqual([t["id"] for t in conv.titulos], ["inicio", "aviso", "anidado", "v", "z", "comentario"])

    def test_no_comprobables_van_en_dudas_y_no_en_diferencias(self) -> None:
        informe = {
            "findings": [],
            "comparado": {
                "documento": True,
                "tablas_doc": 2,
                "tablas_codigo": 2,
                "scripts": 1,
                "no_comprobables": [{"tabla": "archivo_externo", "motivo": "motor no soportado"}],
            },
        }
        est = render_docs.estado(informe)
        self.assertEqual(est["difiere"], [])
        self.assertEqual(est["dudas"], ["archivo_externo: motor no soportado"])
        self.assertIn("1 tabla de diseno_db.md", est["si"][0])  # la dudosa no cuenta como comparada
        viejo = {"findings": [], "comparado": {"documento": True, "tablas_doc": 1, "tablas_codigo": 1, "scripts": 0}}
        self.assertEqual(render_docs.estado(viejo)["dudas"], [])
        plantilla = render_docs.PLANTILLA.read_text(encoding="utf-8")
        self.assertIn("No se pudo comprobar (${dudas.length})", plantilla)
        self.assertIn(".estado details.dudas summary{color:var(--tinta)}", plantilla)

    def test_lista_de_archivos_plegada_en_celular_y_er_grande(self) -> None:
        plantilla = render_docs.PLANTILLA.read_text(encoding="utf-8")
        self.assertIn('<details class="otros"${abierto?" open":""}><summary>Archivos (${D.docs.length})', plantilla)
        self.assertIn("const abierto=!id||innerWidth>1000;", plantilla)
        self.assertIn(".toc details summary{min-height:44px;padding:10px 8px;cursor:pointer}", plantilla)
        self.assertIn("Ajustado al ancho; toca Ampliar para leerlo", plantilla)
        self.assertIn("if(cabeER){fig._entero=r;fig._leer=min;", plantilla)
        self.assertIn("if(f._leer>Z)", plantilla)  # Ampliar lo abre legible
        self.assertIn("cabeER?ancho/r.w:", plantilla)


if __name__ == "__main__":
    unittest.main()
