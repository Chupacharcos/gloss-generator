"""config.py — Configuración central del Generador de Glosarios Contextuales.

Constantes, rutas y carga de la GROQ_API_KEY. Mismo patrón que el resto de
demos del portfolio: la key se intenta leer del entorno y, si no está, de
/var/www/neuralops/.env (fichero compartido por todos los servicios).
"""
from __future__ import annotations

import os
from pathlib import Path

# ── Rutas ───────────────────────────────────────────────────────────────────
ROOT = Path(__file__).parent
ARTIFACTS = ROOT / "artifacts"
UPLOAD_DIR = ARTIFACTS / "uploads"
EXPORT_DIR = ARTIFACTS / "exports"
DB_PATH = ARTIFACTS / "gloss.db"

for _d in (ARTIFACTS, UPLOAD_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ── Groq ──────────────────────────────────────────────────────────────────--
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# 2026-09-01: Groq retiró la familia Llama (404 model_not_found). Modelos
# DISTINTOS a los de los agentes de NeuralOps (openai/gpt-oss-*): el límite de
# tokens/minuto es por modelo, así que separarlos evita que una tarea de fondo
# deje sin cuota a un visitante. qwen3.8 primero (mejor extracción
# terminológica), compound-mini como fallback si 429.
# 2026-09-22: el segundo eslabón era `groq/compound-mini`, que NO existe en
# el catálogo de la cuenta (404 model_not_found). Desde el barrido del
# 2026-09-01 —cuando Groq retiró la familia Llama— esta cadena no tenía
# respaldo real: al primer 429 del primario, la petición fallaba igual.
# gpt-oss-20b sí existe y es el modelo del chatbot del portfolio: otra demo,
# no un agente de fondo, así que en el peor caso dos demos comparten un
# minuto. Lo vigila neuralops/tests/test_llm_aislamiento.py.
GROQ_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]


def _load_groq_key() -> str:
    key = os.getenv("GROQ_API_KEY", "")
    if key:
        return key
    env_path = Path("/var/www/neuralops/.env")
    if env_path.exists():
        try:
            for line in env_path.read_text().splitlines():
                if line.startswith("GROQ_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


GROQ_API_KEY = _load_groq_key()

# ── Redis (cola de tareas) ────────────────────────────────────────────────--
# Usamos una DB dedicada (4) y prefijo de clave para no colisionar con otros
# usos de Redis en el servidor (cache Laravel / NeuralOps).
REDIS_URL = os.getenv("GLOSS_REDIS_URL", "redis://127.0.0.1:6379/4")
QUEUE_KEY = "gloss:queue"

# ── Límites de la demo ───────────────────────────────────────────────────--
MAX_SIZE_MB = 10            # tamaño máximo de archivo subido
CHUNK_WORDS = 1800          # palabras por fragmento (margen bajo la ventana del LLM)
MAX_CHUNKS = 25             # tope de fragmentos procesados en la demo
MAP_CONCURRENCY = 2         # llamadas Groq simultáneas (respeta rate limits)
ALLOWED_EXT = {".pdf", ".docx"}

# ── Idiomas ──────────────────────────────────────────────────────────────--
SOURCE_LANG = "en"
SOURCE_LANG_NAME = "inglés"
TARGET_LANGS = {
    "es": "español",
    "fr": "francés",
    "de": "alemán",
    "it": "italiano",
    "pt": "portugués",
}
# Códigos BCP-47 para el export TBX (xml:lang)
TBX_LANG_CODES = {
    "en": "en", "es": "es", "fr": "fr", "de": "de", "it": "it", "pt": "pt",
}
