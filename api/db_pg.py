"""
db_pg.py — V2 single-store Postgres access layer.

Replaces graph.py (Neo4j) and the DynamoDB entity/presence/user helpers.
Everything (API routes, migration script, workers) goes through here so
connection handling and row conversion live in exactly one place.

Env:
  DATABASE_URL — postgresql://user:pass@host:5432/dbname
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator, Optional

import psycopg2
import psycopg2.extras
import psycopg2.pool

logger = logging.getLogger(__name__)

_pool: Optional[psycopg2.pool.SimpleConnectionPool] = None


def _get_pool() -> psycopg2.pool.SimpleConnectionPool:
    global _pool
    if _pool is None:
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise RuntimeError("DATABASE_URL is not set")
        _pool = psycopg2.pool.SimpleConnectionPool(minconn=1, maxconn=8, dsn=dsn)
    return _pool


@contextmanager
def get_conn() -> Iterator[Any]:
    """Checkout a pooled connection; commits on success, rolls back on error."""
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def query(sql: str, params: tuple | dict = ()) -> list[dict]:
    """SELECT → list of dicts."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]


def query_one(sql: str, params: tuple | dict = ()) -> Optional[dict]:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple | dict = ()) -> int:
    """INSERT/UPDATE/DELETE → affected row count."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount


def execute_many(sql: str, rows: list[tuple]) -> int:
    if not rows:
        return 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, sql, rows, page_size=200)
            return len(rows)


# ── Vector helpers ────────────────────────────────────────────────────────────

def to_pgvector(embedding: list[float]) -> str:
    """Format a python list as a pgvector literal."""
    return "[" + ",".join(f"{x:.6f}" for x in embedding) + "]"


def cluster_similarity_search(
    embedding: list[float],
    intent: str = "",
    state: str = "active",
    top_k: int = 5,
) -> list[dict]:
    """
    The V2 repeated-issue primitive: cosine similarity over cluster embeddings,
    intent-scoped. Returns [{cluster_id, title, summary, state, similarity}].
    """
    vec = to_pgvector(embedding)
    return query(
        """
        SELECT cluster_id, title, summary, state, intent, system_tag,
               1 - (embedding <=> %s::vector) AS similarity
        FROM clusters
        WHERE embedding IS NOT NULL
          AND (%s = '' OR state = %s)
          AND (%s = '' OR intent = %s)
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """,
        (vec, state or "", state or "", intent or "", intent or "", vec, top_k),
    )


# ── JSON convenience ─────────────────────────────────────────────────────────

def as_jsonb(value: Any) -> str:
    return json.dumps(value, default=str)
