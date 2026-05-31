"""worker.py — Consumidor de la cola Redis (in-process) + pipeline de extracción.

El bucle consumer_loop() corre como asyncio.create_task DENTRO del propio
servicio FastAPI (un solo proceso → compatible con lazy-start/auto-stop, sin
daemon extra). Hace BLPOP sobre la lista Redis QUEUE_KEY y procesa cada job_id.

Pipeline por tarea (process_job):
  MAP       → extracción JSON por fragmento (Groq), concurrencia acotada
  REDUCE    → deduplicado por término normalizado
  REFLECT   → agente de reflexión: poda falsos positivos + fusiona variantes
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import redis.asyncio as aioredis

import store
from config import (
    MAP_CONCURRENCY,
    MAX_CHUNKS,
    QUEUE_KEY,
    REDIS_URL,
    TARGET_LANGS,
    UPLOAD_DIR,
)
from extract import NoTextError, chunk_text, extract_text
from llm import GroqError, extract_json_array, groq_chat
from prompts import (
    EXTRACTION_SYSTEM,
    EXTRACTION_USER,
    REFLECTION_SYSTEM,
    REFLECTION_USER,
)

_redis: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    return _redis


async def enqueue(job_id: str) -> None:
    await get_redis().rpush(QUEUE_KEY, job_id)


async def requeue_unfinished() -> None:
    """Tras un reinicio del servicio, re-encola jobs que quedaron a medias."""
    for job_id in store.unfinished_jobs():
        await get_redis().rpush(QUEUE_KEY, job_id)


async def consumer_loop() -> None:
    r = get_redis()
    while True:
        try:
            item = await r.blpop(QUEUE_KEY, timeout=5)
            if item is None:
                continue
            _, job_id = item
            await process_job(job_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — el loop nunca debe morir
            print(f"[worker] error en consumer_loop: {e!r}", flush=True)
            await asyncio.sleep(2)


# ── Pipeline ──────────────────────────────────────────────────────────────--

def _normalize(term: str) -> str:
    return " ".join(term.lower().split())


def _dedup(terms: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for t in terms:
        key = _normalize(t.get("termino", ""))
        if not key:
            continue
        # Conserva la primera aparición; rellena traducción si faltaba.
        if key not in seen:
            seen[key] = t
        elif not seen[key].get("traduccion") and t.get("traduccion"):
            seen[key] = t
    return list(seen.values())


async def _extract_chunk(sem: asyncio.Semaphore, chunk: str, lang_name: str) -> list[dict]:
    async with sem:
        try:
            content = await groq_chat(
                EXTRACTION_SYSTEM.format(idioma_destino=lang_name),
                EXTRACTION_USER.format(texto_fragmento=chunk),
                max_tokens=1500,
            )
            return extract_json_array(content)
        except GroqError:
            return []


async def _reflect(terms: list[dict], lang_name: str) -> list[dict]:
    """Agente de reflexión. Si falla, devuelve la lista deduplicada sin tocar."""
    if not terms:
        return terms
    try:
        payload = json.dumps(terms, ensure_ascii=False)
        content = await groq_chat(
            REFLECTION_SYSTEM.format(idioma_destino=lang_name),
            REFLECTION_USER.format(glosario_json=payload),
            max_tokens=3000,
            temperature=0.0,
        )
        cleaned = extract_json_array(content)
        # Salvaguarda: la reflexión nunca debe vaciar un glosario que tenía
        # contenido (señal de respuesta corrupta) → conservar el deduplicado.
        return cleaned if cleaned else terms
    except GroqError:
        return terms


async def process_job(job_id: str) -> None:
    job = store.get_job(job_id)
    if not job:
        return
    if job["status"] in ("COMPLETED", "FAILED"):
        return  # ya procesado (re-encolado tras reinicio)

    lang_name = TARGET_LANGS.get(job["target_lang"], "español")
    store.update_job(job_id, status="PROCESSING", progress=0)

    try:
        path = UPLOAD_DIR / f"{job_id}{job['ext']}"
        if not path.exists():
            raise FileNotFoundError("El archivo subido ya no está disponible.")

        text = extract_text(path, job["ext"])
        chunks = chunk_text(text)
        truncated = len(chunks) > MAX_CHUNKS
        chunks = chunks[:MAX_CHUNKS]
        store.update_job(job_id, total_chunks=len(chunks), truncated=int(truncated))

        if not chunks:
            raise NoTextError("El documento no produjo fragmentos procesables.")

        # MAP — extracción por fragmento con concurrencia acotada
        sem = asyncio.Semaphore(MAP_CONCURRENCY)
        all_terms: list[dict] = []
        done = 0
        for fut in asyncio.as_completed(
            [_extract_chunk(sem, c, lang_name) for c in chunks]
        ):
            all_terms.extend(await fut)
            done += 1
            store.update_job(job_id, progress=done)

        # REDUCE — deduplicado
        deduped = _dedup(all_terms)

        # REFLECT — agente de reflexión (poda + fusión de variantes)
        final = await _reflect(deduped, lang_name)
        final = _dedup(final)  # por si la reflexión reintrodujo duplicados

        store.set_terms(job_id, final)
        store.update_job(job_id, status="COMPLETED", term_count=len(final))

    except (NoTextError, FileNotFoundError, ValueError) as e:
        store.update_job(job_id, status="FAILED", error=str(e))
    except Exception as e:  # noqa: BLE001
        store.update_job(job_id, status="FAILED", error=f"Error interno: {type(e).__name__}: {e}")
