"""
pipeline/matcher.py — the repeated-issue primitive (deterministic).

embed(text)                 — Voyage embedding (model from EMBEDDING_MODEL env)
match_or_create(...)        — pgvector cosine match, intent-scoped:
                                similarity >= MATCH_THRESHOLD → attach
                                otherwise                     → create cluster

Cluster embeddings refresh every REFRESH_EVERY attaches (running centroid),
so a cluster's meaning tracks its conversation. No LLM involved.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from . import pg

logger = logging.getLogger(__name__)

MATCH_THRESHOLD = float(os.environ.get("CLUSTER_MATCH_THRESHOLD", "0.80"))
REFRESH_EVERY = 5
EMBED_MODEL = os.environ.get("EMBEDDING_MODEL", "voyage-3.5")

_voyage_client = None


def _client():
    global _voyage_client
    if _voyage_client is None:
        import voyageai
        api_key = os.environ.get("VOYAGE_API_KEY")
        if not api_key:
            raise RuntimeError("VOYAGE_API_KEY not set")
        _voyage_client = voyageai.Client(api_key=api_key)
    return _voyage_client


def embed(text: str, input_type: str = "query") -> list[float]:
    return _client().embed([text[:4000]], model=EMBED_MODEL, input_type=input_type).embeddings[0]


def find_match(embedding: list[float], intent: str) -> Optional[dict]:
    """Best active cluster above threshold for this intent, else None."""
    vec = pg.to_pgvector(embedding)
    row = pg.query_one(
        """
        SELECT cluster_id, title, summary, state, documented, clickup_task_id,
               message_count, 1 - (embedding <=> %s::vector) AS similarity
        FROM clusters
        WHERE embedding IS NOT NULL AND state = 'active' AND intent = %s
        ORDER BY embedding <=> %s::vector
        LIMIT 1
        """,
        (vec, intent, vec),
    )
    if row and float(row["similarity"]) >= MATCH_THRESHOLD:
        return row
    return None


def find_recent_resolved_match(embedding: list[float], intent: str,
                               days: int = 30) -> Optional[dict]:
    """Recurrence signal: same issue resolved recently → candidate reopen."""
    vec = pg.to_pgvector(embedding)
    row = pg.query_one(
        """
        SELECT cluster_id, title, resolution_note, documented,
               1 - (embedding <=> %s::vector) AS similarity
        FROM clusters
        WHERE embedding IS NOT NULL AND state = 'resolved' AND intent = %s
          AND resolved_at > NOW() - (%s || ' days')::interval
        ORDER BY embedding <=> %s::vector
        LIMIT 1
        """,
        (vec, intent, str(days), vec),
    )
    if row and float(row["similarity"]) >= MATCH_THRESHOLD:
        return row
    return None


def attach(cluster_id: str, message_id: str, embedding: list[float]) -> dict:
    """Link message to cluster, refresh stats, refresh centroid every Nth."""
    pg.execute(
        "UPDATE messages SET cluster_id = %s WHERE message_id = %s",
        (cluster_id, message_id),
    )
    pg.execute(
        """
        UPDATE clusters c SET
            message_count  = s.cnt,
            distinct_users = s.users,
            last_message_at = NOW(),
            updated_at = NOW()
        FROM (SELECT COUNT(*) cnt, COUNT(DISTINCT user_id) users
              FROM messages WHERE cluster_id = %s) s
        WHERE c.cluster_id = %s
        """,
        (cluster_id, cluster_id),
    )
    row = pg.query_one(
        "SELECT message_count FROM clusters WHERE cluster_id = %s", (cluster_id,)
    )
    if row and row["message_count"] % REFRESH_EVERY == 0:
        # running centroid: avg of current embedding and this message's
        vec = pg.to_pgvector(embedding)
        pg.execute(
            """
            UPDATE clusters
            SET embedding = (
                SELECT ((embedding::vector + %s::vector) / 2.0)::vector
                FROM clusters WHERE cluster_id = %s
            )
            WHERE cluster_id = %s
            """,
            (vec, cluster_id, cluster_id),
        )
    return {"action": "attached", "cluster_id": cluster_id}


def create_cluster(message_id: str, text: str, embedding: list[float],
                   intent: str, system_tag: str, entities: list[str]) -> dict:
    cluster_id = f"clus-{uuid.uuid4().hex[:12]}"
    title = (text.strip().splitlines()[0])[:120] or "(untitled)"
    summary = text.strip()[:500]
    pg.execute(
        """
        INSERT INTO clusters (cluster_id, title, summary, intent, system_tag,
                              state, embedding, message_count, distinct_users,
                              first_message_at, last_message_at)
        VALUES (%s, %s, %s, %s, %s, 'active', %s::vector, 1, 1, NOW(), NOW())
        """,
        (cluster_id, title, summary, intent, system_tag, pg.to_pgvector(embedding)),
    )
    pg.execute(
        "UPDATE messages SET cluster_id = %s WHERE message_id = %s",
        (cluster_id, message_id),
    )
    return {"action": "created", "cluster_id": cluster_id}


def reopen(cluster_id: str, message_id: str) -> dict:
    """Recurrence: a recently resolved cluster gets a new matching message."""
    pg.execute(
        """
        UPDATE clusters
        SET state = 'active',
            gap_severity = LEAST(1.0, COALESCE(gap_severity, 0.5) + 0.2),
            last_message_at = NOW(), updated_at = NOW()
        WHERE cluster_id = %s
        """,
        (cluster_id,),
    )
    pg.execute(
        "UPDATE messages SET cluster_id = %s WHERE message_id = %s",
        (cluster_id, message_id),
    )
    return {"action": "reopened", "cluster_id": cluster_id}
