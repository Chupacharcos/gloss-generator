"""store.py — Persistencia SQLite de tareas y términos del glosario.

Cada conexión se abre por operación (sqlite3 es ligero y la demo tiene poco
tráfico). WAL activado para permitir lecturas del endpoint /status mientras el
worker escribe el progreso.

Tablas:
  jobs(id, filename, ext, target_lang, status, progress, total_chunks,
       term_count, truncated, error, created_at, updated_at, completed_at)
  terms(id, job_id, termino, contexto, traduccion, justificacion)

Estados: PENDING → PROCESSING → COMPLETED | FAILED
"""
from __future__ import annotations

import sqlite3
import time
from typing import Any, Optional

from config import DB_PATH


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with _conn() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id           TEXT PRIMARY KEY,
                filename     TEXT NOT NULL,
                ext          TEXT NOT NULL,
                target_lang  TEXT NOT NULL,
                status       TEXT NOT NULL DEFAULT 'PENDING',
                progress     INTEGER NOT NULL DEFAULT 0,
                total_chunks INTEGER NOT NULL DEFAULT 0,
                term_count   INTEGER NOT NULL DEFAULT 0,
                truncated    INTEGER NOT NULL DEFAULT 0,
                error        TEXT,
                created_at   REAL NOT NULL,
                updated_at   REAL NOT NULL,
                completed_at REAL
            );
            CREATE TABLE IF NOT EXISTS terms (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id        TEXT NOT NULL,
                termino       TEXT NOT NULL,
                contexto      TEXT,
                traduccion    TEXT,
                justificacion TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_terms_job ON terms(job_id);
            """
        )


def create_job(job_id: str, filename: str, ext: str, target_lang: str) -> None:
    now = time.time()
    with _conn() as con:
        con.execute(
            "INSERT INTO jobs (id, filename, ext, target_lang, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
            (job_id, filename, ext, target_lang, now, now),
        )


def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = time.time()
    if fields.get("status") in ("COMPLETED", "FAILED"):
        fields.setdefault("completed_at", time.time())
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [job_id]
    with _conn() as con:
        con.execute(f"UPDATE jobs SET {cols} WHERE id = ?", vals)


def get_job(job_id: str) -> Optional[dict]:
    with _conn() as con:
        row = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def set_terms(job_id: str, terms: list[dict]) -> None:
    """Reemplaza la lista de términos del job (idempotente)."""
    with _conn() as con:
        con.execute("DELETE FROM terms WHERE job_id = ?", (job_id,))
        con.executemany(
            "INSERT INTO terms (job_id, termino, contexto, traduccion, justificacion) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (
                    job_id,
                    t.get("termino", ""),
                    t.get("contexto", ""),
                    t.get("traduccion", ""),
                    t.get("justificacion", ""),
                )
                for t in terms
            ],
        )


def get_terms(job_id: str) -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT termino, contexto, traduccion, justificacion FROM terms WHERE job_id = ? ORDER BY id",
            (job_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def unfinished_jobs() -> list[str]:
    """IDs de jobs que quedaron a medias (para re-encolar tras un reinicio)."""
    with _conn() as con:
        rows = con.execute(
            "SELECT id FROM jobs WHERE status IN ('PENDING', 'PROCESSING')"
        ).fetchall()
        return [r["id"] for r in rows]
