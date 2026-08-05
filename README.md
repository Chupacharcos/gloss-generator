# Generador de Glosarios Contextuales

Herramienta de automatización para traductores profesionales. Sube documentos
técnicos o legales (PDF/DOCX), procesa el texto de forma **asíncrona** y genera
un glosario de terminología crítica exportable en **CSV** y **TBX** (ISO 30042).

- **Puerto:** 8008 — `gloss-generator.service`
- **Demo:** https://adrianmoreno-dev.com/demo/gloss-generator
- **Idiomas:** origen inglés → destino seleccionable (es, fr, de, it, pt)

## Arquitectura

```
[Sube PDF/DOCX] → [FastAPI /upload] → [Guarda archivo + job PENDING en SQLite]
                                              │  RPUSH job_id
                                              ▼
                                     [Cola Redis  gloss:queue]
                                              │  BLPOP
                                              ▼
            [Consumidor asyncio  (mismo proceso FastAPI)]
                                              │
            MAP  → extracción JSON por fragmento (Groq llama-3.3-70b)
            REDUCE → deduplicado por término normalizado
            REFLECT → agente de reflexión: poda falsos positivos + fusiona variantes
                                              │
                                  [Glosario consolidado en SQLite]
                                              ▼
[Frontend polling /status] → COMPLETED → [Descarga CSV / TBX]
```

El consumidor de la cola corre como `asyncio.create_task` **dentro del propio
servicio** (no hay worker daemon aparte), de modo que el servicio es compatible
con el sistema *lazy-start / auto-stop* del portfolio y no consume RAM 24/7.

## Pipeline de IA

No es un único prompt: es un pipeline **map-reduce + agente de reflexión**.

1. **Map** — cada fragmento (~1800 palabras) se envía a Groq con un prompt
   especializado en localización (L10n), few-shot, salida JSON estricta.
2. **Reduce** — deduplicado por término normalizado entre todos los fragmentos.
3. **Reflect** — un segundo paso agéntico revisa el glosario consolidado:
   elimina falsos positivos, fusiona variantes del mismo concepto aparecidas en
   páginas distintas y unifica traducciones inconsistentes.

Respeto de *rate limits*: concurrencia acotada (`MAP_CONCURRENCY=2`) + backoff
exponencial ante 429 + fallback de modelo (70b → 8b).

## Endpoints

| Método | Ruta | Descripción |
|--------|------|-------------|
| GET  | `/health` | healthcheck |
| GET  | `/demo/gloss-generator/info` | idiomas soportados + límites |
| POST | `/demo/gloss-generator/upload` | `file` (multipart) + `target_lang` → `job_id` |
| GET  | `/demo/gloss-generator/status/{job_id}` | estado + progreso (polling) |
| GET  | `/demo/gloss-generator/result/{job_id}` | glosario en JSON |
| GET  | `/demo/gloss-generator/download/{job_id}/{csv\|tbx}` | descarga del fichero |

## Estructura

```
api.py        FastAPI app + arranque del consumidor + /health
router.py     Endpoints HTTP
worker.py     Consumidor Redis + pipeline map/reduce/reflect
extract.py    Extracción de texto (PyMuPDF / python-docx) + chunking
llm.py        Cliente Groq asíncrono + parseo robusto de JSON
prompts.py    Prompt de extracción (map) + prompt de reflexión (agente)
exporters.py  CSV + TBX-Basic
store.py      Persistencia SQLite (jobs, terms)
config.py     Constantes, rutas, carga de GROQ_API_KEY
```

## Ejecutar en local

```bash
cd /var/www/gloss-generator
/var/www/chatbot/venv/bin/uvicorn api:app --host 127.0.0.1 --port 8008
```

Requiere Redis activo (`redis-server`) y `GROQ_API_KEY` en el entorno o en
`/var/www/neuralops/.env`.


## Formatos de exportación

| Formato | Endpoint | Para qué |
|---|---|---|
| **CSV** | `/download/{job}/csv` | Universal: Excel, Google Sheets, importable por casi cualquier CAT |
| **TBX-Basic** (ISO 30042) | `/download/{job}/tbx` | Estándar de intercambio de **bases terminológicas**: Trados, memoQ |
| **XLIFF 2.0** (OASIS) | `/download/{job}/xliff` | Estándar de intercambio de **traducción**: cada término llega con su traducción propuesta ya rellena como `<target>`, lista para revisar en Trados, memoQ, OmegaT, Phrase o Smartcat |

La diferencia entre TBX y XLIFF importa en el flujo real de una agencia: TBX
alimenta el glosario del proyecto, XLIFF entra directo en la cola de trabajo del
traductor. Los segmentos XLIFF se marcan `state="translated"` y **no**
`"final"`: la traducción la propone un modelo y necesita revisión humana.
