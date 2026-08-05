"""exporters.py — Generación de los ficheros de glosario: CSV y TBX.

CSV: formato universal (Excel, Google Sheets, importable por casi cualquier CAT).
TBX: TBX-Basic (ISO 30042), el estándar de intercambio de bases terminológicas
soportado por SDL Trados, memoQ, etc. Generamos el dialecto Basic — el subset
ampliamente interoperable — con un langSet por idioma (origen y destino).
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from config import SOURCE_LANG, TBX_LANG_CODES


def to_csv(terms: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(["termino_origen", "contexto", "traduccion", "justificacion"])
    for t in terms:
        writer.writerow(
            [
                t.get("termino", ""),
                t.get("contexto", ""),
                t.get("traduccion", ""),
                t.get("justificacion", ""),
            ]
        )
    return buf.getvalue()


def to_tbx(terms: list[dict], target_lang: str, doc_title: str = "Glosario") -> str:
    """Genera un documento TBX-Basic válido."""
    src = TBX_LANG_CODES.get(SOURCE_LANG, "en")
    tgt = TBX_LANG_CODES.get(target_lang, target_lang)
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    entries: list[str] = []
    for i, t in enumerate(terms, start=1):
        termino = escape(t.get("termino", ""))
        traduccion = escape(t.get("traduccion", ""))
        contexto = escape(t.get("contexto", ""))
        justif = escape(t.get("justificacion", ""))
        note_block = ""
        if justif:
            note_block = f'\n          <descrip type="definition">{justif}</descrip>'
        ctx_block = ""
        if contexto:
            ctx_block = f'\n          <descrip type="context">{contexto}</descrip>'
        entries.append(
            f"""      <termEntry id="c{i}">
        <langSet xml:lang="{src}">
          <tig>
            <term>{termino}</term>{ctx_block}
          </tig>
        </langSet>
        <langSet xml:lang="{tgt}">
          <tig>
            <term>{traduccion}</term>{note_block}
          </tig>
        </langSet>
      </termEntry>"""
        )
    body = "\n".join(entries)
    title = escape(doc_title)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE martif SYSTEM "TBXBasiccoreStructV02.dtd">
<martif type="TBX-Basic" xml:lang="{src}">
  <martifHeader>
    <fileDesc>
      <titleStmt>
        <title>{title}</title>
      </titleStmt>
      <sourceDesc>
        <p>Generado por el Generador de Glosarios Contextuales — {created}</p>
      </sourceDesc>
    </fileDesc>
    <encodingDesc>
      <p type="XCSURI">TBXBasicXCSV02.xcs</p>
    </encodingDesc>
  </martifHeader>
  <text>
    <body>
{body}
    </body>
  </text>
</martif>
"""


def to_xliff(terms: list[dict], target_lang: str, doc_title: str = "Glosario") -> str:
    """Genera un documento XLIFF 2.0 (OASIS) válido.

    TBX describe una base terminológica; XLIFF describe *contenido a traducir*.
    Es lo que espera el flujo de trabajo habitual de una agencia: se abre en
    Trados, memoQ, OmegaT, Phrase o Smartcat, y el traductor ve cada término con
    su traducción propuesta ya rellena como `<target>`, lista para revisar en
    vez de teclear.

    Se marca `state="translated"` (no "final") a propósito: la traducción la ha
    propuesto un modelo y necesita revisión humana antes de darse por buena.
    """
    src = TBX_LANG_CODES.get(SOURCE_LANG, "en")
    tgt = TBX_LANG_CODES.get(target_lang, target_lang)

    units: list[str] = []
    for i, t in enumerate(terms, start=1):
        termino = escape(t.get("termino", ""))
        traduccion = escape(t.get("traduccion", ""))
        if not termino:
            continue

        notes: list[str] = []
        if t.get("contexto"):
            notes.append(f'        <note category="context">{escape(t["contexto"])}</note>')
        if t.get("justificacion"):
            notes.append(f'        <note category="rationale">{escape(t["justificacion"])}</note>')
        notes_block = ""
        if notes:
            notes_block = "\n      <notes>\n" + "\n".join(notes) + "\n      </notes>"

        units.append(
            f"""    <unit id="u{i}">{notes_block}
      <segment state="translated">
        <source>{termino}</source>
        <target>{traduccion}</target>
      </segment>
    </unit>"""
        )

    body = "\n".join(units)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.0"
       srcLang="{src}" trgLang="{tgt}">
  <file id="f1" original="{escape(doc_title)}">
{body}
  </file>
</xliff>
"""
