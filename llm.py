"""llm.py — Cliente Groq asíncrono + parseo robusto de JSON.

groq_chat() itera por GROQ_MODELS y reintenta con backoff exponencial ante 429
(rate limit) — el respeto a los rate limits es el núcleo de la arquitectura
asíncrona del proyecto. extract_json_array() repara las salidas más comunes del
LLM (fences markdown, texto introductorio) antes de json.loads.
"""
from __future__ import annotations

import asyncio
import json
import re

import httpx

from config import GROQ_API_KEY, GROQ_MODELS, GROQ_URL


class GroqError(Exception):
    pass


async def groq_chat(
    system: str,
    user: str,
    *,
    max_tokens: int = 1500,
    temperature: float = 0.1,
    max_retries: int = 4,
) -> str:
    """Devuelve el contenido de la respuesta. Cae al siguiente modelo en 429 y
    reintenta con backoff. Lanza GroqError si ningún modelo responde."""
    if not GROQ_API_KEY:
        raise GroqError("GROQ_API_KEY no configurada en el servidor")

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    last_err = ""
    async with httpx.AsyncClient(timeout=60) as client:
        for model in GROQ_MODELS:
            backoff = 2.0
            for attempt in range(max_retries):
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                try:
                    r = await client.post(GROQ_URL, json=payload, headers=headers)
                    if r.status_code == 429:
                        last_err = f"{model} rate-limited"
                        await asyncio.sleep(backoff)
                        backoff *= 2
                        continue
                    r.raise_for_status()
                    return r.json()["choices"][0]["message"]["content"].strip()
                except httpx.HTTPStatusError as e:
                    last_err = f"{model}: HTTP {e.response.status_code}"
                    break  # error no recuperable con este modelo → siguiente
                except Exception as e:  # noqa: BLE001
                    last_err = f"{model}: {type(e).__name__}"
                    await asyncio.sleep(backoff)
                    backoff *= 2
    raise GroqError(f"Groq sin cuota / no disponible. Último: {last_err}")


def extract_json_array(text: str) -> list[dict]:
    """Extrae un array JSON de la respuesta del LLM tolerando ruido."""
    if not text:
        return []
    # Quitar fences ```json ... ```
    cleaned = re.sub(r"```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    cleaned = cleaned.replace("```", "").strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        # Recortar al primer '[' y último ']'
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return []
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for item in data:
        if isinstance(item, dict) and item.get("termino"):
            out.append(
                {
                    "termino": str(item.get("termino", "")).strip(),
                    "contexto": str(item.get("contexto", "")).strip(),
                    "traduccion": str(item.get("traduccion", "")).strip(),
                    "justificacion": str(item.get("justificacion", "")).strip(),
                }
            )
    return out
