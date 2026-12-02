"""
pipeline/retrieve.py — retrieval with links, no LLM.

retrieve(query_embedding, query_text, cluster) returns:
  {
    "snippets":  [{text, source, link, score}],   # for the drafter prompt
    "best_link": str | None,                       # injected into the reply by code
    "confidence": float,                           # top guide-chunk similarity
    "task": {task_id, name, status, url} | None,   # linked ClickUp task state
  }

Sources searched:
  1. guide chunks (pgvector cosine; ILIKE fallback while old voyage-2
     vectors await re-embedding)
  2. resolved clusters' resolution notes (past fixes)
  3. the cluster's linked ClickUp task from the local mirror
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from . import pg

logger = logging.getLogger(__name__)

GUIDE_LINK_BASE = os.environ.get("GUIDE_LINK_BASE", "https://asaar-platform.vercel.app/guides")


def _guide_link(source_doc: str) -> str:
    from urllib.parse import quote
    return f"{GUIDE_LINK_BASE}?doc={quote(source_doc or '')}"


def _guide_chunks(embedding: list[float], query_text: str, top_k: int = 4) -> list[dict]:
    rows: list[dict] = []
    try:
        vec = pg.to_pgvector(embedding)
        rows = pg.query(
            """
            SELECT source_doc, section, chunk_text,
                   1 - (embedding <=> %s::vector) AS score
            FROM document_chunks
            WHERE embedding IS NOT NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (vec, vec, top_k),
        )
    except Exception as exc:
        logger.warning("guide vector search failed: %s", exc)
    if not rows:
        # keyword fallback (also covers the voyage-2→3.5 transition window)
        kw = "%" + " ".join(query_text.split()[:6])[:60] + "%"
        try:
            rows = pg.query(
                """
                SELECT source_doc, section, chunk_text, 0.30 AS score
                FROM document_chunks WHERE chunk_text ILIKE %s LIMIT %s
                """,
                (kw, top_k),
            )
        except Exception:
            rows = []
    return [
        {
            "text": (r["chunk_text"] or "")[:500],
            "source": f"Guide: {r['source_doc']}" + (f" — {r['section']}" if r.get("section") else ""),
            "link": _guide_link(r["source_doc"]),
            "score": float(r["score"]),
        }
        for r in rows
    ]


def _past_resolutions(embedding: list[float], top_k: int = 3) -> list[dict]:
    try:
        vec = pg.to_pgvector(embedding)
        rows = pg.query(
            """
            SELECT cluster_id, title, summary, resolution_note,
                   1 - (embedding <=> %s::vector) AS score
            FROM clusters
            WHERE state IN ('resolved','archived') AND embedding IS NOT NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (vec, vec, top_k),
        )
    except Exception as exc:
        logger.warning("resolution search failed: %s", exc)
        return []
    out = []
    for r in rows:
        if float(r["score"]) < 0.45:
            continue
        note = r.get("resolution_note") or r.get("summary") or ""
        out.append({
            "text": f"{r['title']}: {note[:400]}",
            "source": "Past resolution",
            "link": None,
            "score": float(r["score"]),
        })
    return out


def _linked_task(cluster: Optional[dict]) -> Optional[dict]:
    if not cluster:
        return None
    row = pg.query_one(
        """
        SELECT task_id, name, status, url, assignee, date_closed
        FROM clickup_tasks WHERE cluster_id = %s
        """,
        (cluster["cluster_id"],),
    )
    return row


def retrieve(embedding: list[float], query_text: str,
             cluster: Optional[dict] = None) -> dict:
    guides = _guide_chunks(embedding, query_text)
    resolutions = _past_resolutions(embedding)
    task = _linked_task(cluster)

    snippets = sorted(guides + resolutions, key=lambda s: s["score"], reverse=True)[:5]
    confidence = max((s["score"] for s in guides), default=0.0)

    best_link = None
    for s in snippets:
        if s["link"]:
            best_link = s["link"]
            break
    if not best_link and task and task.get("url"):
        best_link = task["url"]

    return {"snippets": snippets, "best_link": best_link,
            "confidence": confidence, "task": task}
