"""extract.py — Extracción de texto y segmentación en fragmentos (chunks).

PDF → PyMuPDF (fitz): rápido y ligero, sin dependencias pesadas.
DOCX → python-docx.

La segmentación agrupa párrafos hasta ~CHUNK_WORDS palabras respetando los
límites de párrafo (no parte una frase a la mitad), de modo que cada fragmento
quepa holgadamente en la ventana de contexto del LLM y se respeten los rate
limits enviando bloques de tamaño acotado.
"""
from __future__ import annotations

from pathlib import Path

from config import CHUNK_WORDS


class NoTextError(Exception):
    """El documento no contiene texto extraíble (p.ej. PDF escaneado sin OCR)."""


def extract_text(path: Path, ext: str) -> str:
    ext = ext.lower()
    if ext == ".pdf":
        text = _extract_pdf(path)
    elif ext == ".docx":
        text = _extract_docx(path)
    else:
        raise ValueError(f"Extensión no soportada: {ext}")

    if len(text.strip()) < 30:
        raise NoTextError(
            "No se pudo extraer texto del documento. Si es un PDF escaneado "
            "(imágenes), esta demo no aplica OCR. Sube un PDF/DOCX con texto seleccionable."
        )
    return text


def _extract_pdf(path: Path) -> str:
    import fitz  # PyMuPDF

    parts: list[str] = []
    with fitz.open(path) as doc:
        for page in doc:
            parts.append(page.get_text("text"))
    return "\n".join(parts)


def _extract_docx(path: Path) -> str:
    import docx  # python-docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    # Tablas: añadir el texto de las celdas (los manuales técnicos suelen usarlas)
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def chunk_text(text: str, max_words: int = CHUNK_WORDS) -> list[str]:
    """Agrupa párrafos en fragmentos de ~max_words palabras."""
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: list[str] = []
    buf: list[str] = []
    count = 0
    for para in paragraphs:
        words = len(para.split())
        # Un párrafo gigante por sí solo: trocearlo por palabras.
        if words > max_words:
            if buf:
                chunks.append("\n".join(buf))
                buf, count = [], 0
            tokens = para.split()
            for i in range(0, len(tokens), max_words):
                chunks.append(" ".join(tokens[i : i + max_words]))
            continue
        if count + words > max_words and buf:
            chunks.append("\n".join(buf))
            buf, count = [], 0
        buf.append(para)
        count += words
    if buf:
        chunks.append("\n".join(buf))
    return chunks
