"""api.py — Servicio FastAPI del Generador de Glosarios Contextuales (puerto 8008).

Arranca el consumidor de la cola Redis como tarea asyncio dentro del propio
proceso (sin daemon externo → compatible con el sistema lazy-start/auto-stop del
portfolio) y re-encola las tareas que quedaran a medias tras un reinicio.
"""
from __future__ import annotations

import asyncio
import contextlib

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import store
import worker
from router import router

app = FastAPI(
    title="Generador de Glosarios Contextuales",
    description="Procesamiento asíncrono de documentos (PDF/DOCX) para traductores: "
    "extracción de terminología crítica con Groq y export a CSV/TBX.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)

_consumer_task: asyncio.Task | None = None


@app.on_event("startup")
async def _startup() -> None:
    global _consumer_task
    store.init_db()
    await worker.requeue_unfinished()
    _consumer_task = asyncio.create_task(worker.consumer_loop())


@app.on_event("shutdown")
async def _shutdown() -> None:
    if _consumer_task:
        _consumer_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _consumer_task


@app.get("/health")
def health():
    return {"status": "ok", "service": "gloss-generator", "port": 8008}
