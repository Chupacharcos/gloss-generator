"""router.py — Endpoints del Generador de Glosarios Contextuales.

Rutas (consumidas vía proxy por GlossGeneratorController de Laravel):
  GET  /demo/gloss-generator/info                 → idiomas + límites
  POST /demo/gloss-generator/upload               → sube archivo, encola tarea
  GET  /demo/gloss-generator/status/{job_id}      → estado + progreso (polling)
  GET  /demo/gloss-generator/result/{job_id}      → glosario en JSON
  GET  /demo/gloss-generator/download/{job_id}/{fmt}  → descarga csv | tbx
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

import store
import worker
from config import (
    ALLOWED_EXT,
    MAX_CHUNKS,
    MAX_SIZE_MB,
    SOURCE_LANG_NAME,
    TARGET_LANGS,
)
from exporters import to_csv, to_tbx, to_xliff

router = APIRouter()

_SLUG_TITLE_RE = re.compile(r"[^A-Za-z0-9._-]+")


@router.get("/demo/gloss-generator/info")
def info():
    return {
        "source_lang": "en",
        "source_lang_name": SOURCE_LANG_NAME,
        "target_langs": [{"code": c, "name": n} for c, n in TARGET_LANGS.items()],
        "limits": {
            "max_size_mb": MAX_SIZE_MB,
            "max_chunks": MAX_CHUNKS,
            "allowed_ext": sorted(ALLOWED_EXT),
        },
    }


@router.post("/demo/gloss-generator/upload")
async def upload(file: UploadFile = File(...), target_lang: str = Form("es")):
    if target_lang not in TARGET_LANGS:
        raise HTTPException(400, f"Idioma destino no soportado: {target_lang}")

    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"Formato no soportado: {ext or '?'}. Usa PDF o DOCX.")

    content = await file.read()
    if len(content) > MAX_SIZE_MB * 1024 * 1024:
        raise HTTPException(413, f"El archivo supera {MAX_SIZE_MB} MB.")
    if not content:
        raise HTTPException(400, "Archivo vacío.")

    job_id = str(uuid.uuid4())
    dest = (Path(store.DB_PATH).parent / "uploads" / f"{job_id}{ext}")
    dest.write_bytes(content)

    safe_name = _SLUG_TITLE_RE.sub("_", file.filename or f"documento{ext}")
    store.create_job(job_id, safe_name, ext, target_lang)
    await worker.enqueue(job_id)

    return {"job_id": job_id, "status": "PENDING", "filename": safe_name}


@router.get("/demo/gloss-generator/status/{job_id}")
def status(job_id: str):
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Tarea no encontrada.")
    return {
        "job_id": job_id,
        "status": job["status"],
        "progress": job["progress"],
        "total_chunks": job["total_chunks"],
        "term_count": job["term_count"],
        "truncated": bool(job["truncated"]),
        "error": job["error"],
        "filename": job["filename"],
        "target_lang": job["target_lang"],
    }


@router.get("/demo/gloss-generator/result/{job_id}")
def result(job_id: str):
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Tarea no encontrada.")
    if job["status"] != "COMPLETED":
        raise HTTPException(409, f"Tarea no completada (estado: {job['status']}).")
    return {
        "job_id": job_id,
        "filename": job["filename"],
        "target_lang": job["target_lang"],
        "term_count": job["term_count"],
        "truncated": bool(job["truncated"]),
        "terms": store.get_terms(job_id),
    }


@router.get("/demo/gloss-generator/download/{job_id}/{fmt}")
def download(job_id: str, fmt: str):
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Tarea no encontrada.")
    if job["status"] != "COMPLETED":
        raise HTTPException(409, "Tarea no completada.")

    terms = store.get_terms(job_id)
    base = Path(job["filename"]).stem or "glosario"

    if fmt == "csv":
        data = to_csv(terms)
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base}_glosario.csv"'},
        )
    if fmt == "tbx":
        data = to_tbx(terms, job["target_lang"], doc_title=f"Glosario — {base}")
        return Response(
            content=data,
            media_type="application/xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base}_glosario.tbx"'},
        )
    if fmt == "xliff":
        data = to_xliff(terms, job["target_lang"], doc_title=f"Glosario — {base}")
        return Response(
            content=data,
            media_type="application/xliff+xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base}_glosario.xlf"'},
        )
    raise HTTPException(400, "Formato no soportado. Usa 'csv', 'tbx' o 'xliff'.")
