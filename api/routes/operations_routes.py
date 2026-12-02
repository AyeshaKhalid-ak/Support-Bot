"""
operations_routes.py — Operations Hub (V2, Postgres single-store).

Neo4j is gone: clusters, messages, tasks, suggestions and presence all read
from Postgres via db_pg. Draft/send endpoints persist to Postgres and log
every reply to the replies table. Endpoint paths are unchanged so the
frontend keeps working.
"""

from datetime import datetime, timezone
from typing import Optional
import json
import math
import os
import uuid

import requests as http
from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel

import db_pg
from auth import get_current_user, resolve_tenant_id
from db import get_table, log_action

router = APIRouter()


class ResolveRequest(BaseModel):
    reason: Optional[str] = None
    resolution_note: Optional[str] = None


class PresenceRequest(BaseModel):
    cluster_id: str


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fetch_cluster(cluster_id: str) -> dict:
    row = db_pg.query_one(
        "SELECT * FROM clusters WHERE cluster_id = %s", (cluster_id,)
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found")
    return row


def _extract_json(text: str) -> dict:
    """Parse a JSON object out of LLM text (handles ```json fences)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        inner = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])
        stripped = inner.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    start, end = stripped.find("{"), stripped.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(stripped[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError(f"No valid JSON found in LLM response: {text[:200]}")


def _score_sql() -> str:
    """
    Ranking: frequency × gap × recency-decay (3-day half-life).
    Deterministic and recomputed on every read — no stored stale scores.
    """
    return """
        GREATEST(c.message_count, 1)
        * COALESCE(c.gap_severity, 0.5)
        * EXP(
            -GREATEST(EXTRACT(EPOCH FROM (NOW() - COALESCE(c.last_message_at, c.updated_at, c.created_at))), 0)
            / 259200.0
          )
    """


# ── Ranked cluster hub ──────────────────────────────────────────────────────

@router.get("/hub")
def get_operations_hub(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Active clusters ranked by frequency × gap × recency, with linked items."""
    clusters = db_pg.query(f"""
        SELECT c.cluster_id, c.title, c.summary, c.priority, c.state, c.intent,
               c.system_tag, c.gap_severity, c.message_count, c.distinct_users,
               c.documented, c.created_at, c.updated_at, c.last_message_at,
               c.draft_reply, c.draft_task_json, c.clickup_task_id, c.reply_sent,
               {_score_sql()} AS score
        FROM clusters c
        WHERE c.state = 'active'
        ORDER BY score DESC
        LIMIT 50
    """)
    if not clusters:
        return {"clusters": [], "total": 0}

    ids = tuple(c["cluster_id"] for c in clusters)

    messages = db_pg.query("""
        SELECT message_id, text, user_id AS "user", user_name, intent AS intent_tag,
               channel_id, slack_ts AS ts, thread_ts, cluster_id
        FROM messages
        WHERE cluster_id IN %s AND resolved = FALSE AND is_noise = FALSE
        ORDER BY slack_ts DESC
    """, (ids,))

    tasks = db_pg.query("""
        SELECT task_id, name AS title, status, url AS clickup_url, cluster_id
        FROM clickup_tasks
        WHERE cluster_id IN %s AND resolved = FALSE
    """, (ids,))

    suggestions = db_pg.query("""
        SELECT suggestion_id, summary, source_type, guide_name, cluster_id
        FROM guide_suggestions
        WHERE cluster_id IN %s AND state IN ('pending','active')
    """, (ids,))

    presence = db_pg.query("""
        SELECT cluster_id, ARRAY_AGG(COALESCE(NULLIF(user_name,''), user_id)) AS users
        FROM presence
        WHERE expires_at > NOW() AND cluster_id IN %s
        GROUP BY cluster_id
    """, (ids,))
    presence_map = {p["cluster_id"]: p["users"] for p in presence}

    def group(rows):
        out: dict[str, list] = {}
        for r in rows:
            out.setdefault(r.pop("cluster_id"), []).append(r)
        return out

    msg_map, task_map, sugg_map = group(messages), group(tasks), group(suggestions)

    for c in clusters:
        cid = c["cluster_id"]
        c["messages"] = msg_map.get(cid, [])
        c["tasks"] = task_map.get(cid, [])
        c["suggestions"] = sugg_map.get(cid, [])
        c["active_users"] = presence_map.get(cid, [])
        c["score"] = float(c["score"]) if c["score"] is not None else 0.0
        if isinstance(c.get("draft_task_json"), dict):
            c["draft_task_json"] = json.dumps(c["draft_task_json"])

    return {"clusters": clusters, "total": len(clusters)}


# ── Resolve ─────────────────────────────────────────────────────────────────

@router.post("/clusters/{cluster_id}/resolve")
def resolve_cluster(
    cluster_id: str,
    body: ResolveRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    note = body.resolution_note or body.reason
    n = db_pg.execute("""
        UPDATE clusters
        SET state = 'resolved', resolved_at = NOW(), resolved_by = %s,
            resolution_note = COALESCE(%s, resolution_note), updated_at = NOW()
        WHERE cluster_id = %s
    """, (user.get("sub", ""), note, cluster_id))
    if n == 0:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found")
    db_pg.execute(
        "UPDATE messages SET resolved = TRUE WHERE cluster_id = %s", (cluster_id,)
    )
    log_action(
        tenant_id=resolve_tenant_id(user, tenant_id),
        user_id=user.get("sub", ""),
        action_type="cluster_resolved",
        item_id=cluster_id,
        details={"reason": note},
    )
    return {"status": "resolved", "cluster_id": cluster_id}


# ── FAQ rail (unchanged source: audit log) ──────────────────────────────────

@router.get("/faq")
def get_faq(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Top RAG queries from the last 100 audit entries with source guide."""
    from boto3.dynamodb.conditions import Key, Attr
    from collections import Counter
    tid = resolve_tenant_id(user, tenant_id)
    resp = get_table().query(
        KeyConditionExpression=Key("pk").eq(f"audit#{tid}"),
        FilterExpression=Attr("action_type").eq("rag_query"),
        ScanIndexForward=False,
        Limit=100,
    )
    items = resp.get("Items", [])
    query_counts: Counter = Counter()
    query_sources: dict = {}
    for item in items:
        q = item.get("details", {}).get("query", "")
        if q:
            query_counts[q] += 1
            query_sources.setdefault(q, item.get("details", {}).get("source_guide", ""))
    top = query_counts.most_common(5)
    return {"faq": [
        {"query": q, "count": cnt, "source_guide": query_sources.get(q, "")}
        for q, cnt in top
    ]}


# ── Presence (now Postgres, TTL 90s) ─────────────────────────────────────────

@router.post("/presence")
def set_presence(
    body: PresenceRequest,
    user: dict = Depends(get_current_user),
):
    db_pg.execute("""
        INSERT INTO presence (cluster_id, user_id, user_name, expires_at)
        VALUES (%s, %s, %s, NOW() + INTERVAL '90 seconds')
        ON CONFLICT (cluster_id, user_id)
        DO UPDATE SET expires_at = NOW() + INTERVAL '90 seconds',
                      user_name = EXCLUDED.user_name
    """, (body.cluster_id, user.get("sub", "unknown"), user.get("name", "")))
    # opportunistic cleanup — cheap, keeps table tiny without a cron dependency
    db_pg.execute("DELETE FROM presence WHERE expires_at < NOW() - INTERVAL '10 minutes'")
    return {"status": "ok"}


@router.get("/presence/{cluster_id}")
def get_presence(
    cluster_id: str,
    user: dict = Depends(get_current_user),
):
    rows = db_pg.query("""
        SELECT user_id, COALESCE(user_name, '') AS user_name
        FROM presence
        WHERE cluster_id = %s AND expires_at > NOW() AND user_id <> %s
    """, (cluster_id, user.get("sub", "")))
    return {"cluster_id": cluster_id, "active_users": rows}


# ── GET /clusters ─────────────────────────────────────────────────────────────

@router.get("/clusters")
def list_clusters(user: dict = Depends(get_current_user)):
    clusters = db_pg.query("""
        SELECT c.*,
               COALESCE(m.cnt, 0) AS message_count_live
        FROM clusters c
        LEFT JOIN (SELECT cluster_id, COUNT(*) AS cnt FROM messages WHERE is_noise = FALSE GROUP BY cluster_id) m
               ON m.cluster_id = c.cluster_id
        ORDER BY c.updated_at DESC
    """)
    for c in clusters:
        c.pop("embedding", None)  # never ship vectors to the browser
        c["message_count"] = c.pop("message_count_live", c.get("message_count", 0))
        c.setdefault("draft_task_pending", bool(c.get("draft_task_json")))
        if isinstance(c.get("draft_task_json"), dict):
            c["draft_task_json"] = json.dumps(c["draft_task_json"])
    return {"clusters": clusters, "total": len(clusters)}


# ── POST /clusters/{cluster_id}/draft-task ────────────────────────────────────

@router.post("/clusters/{cluster_id}/draft-task")
def draft_task(cluster_id: str, user: dict = Depends(get_current_user)):
    """Generate a ClickUp task draft (RAG + LLM) and store it on the cluster row."""
    from rag import retrieve_context
    from services.llm_utils import call_llm

    cluster = _fetch_cluster(cluster_id)
    title, summary = cluster.get("title", ""), cluster.get("summary", "")

    context_chunks = retrieve_context(f"{title} {summary}", top_k=5)
    context_text = "\n".join(f"- {c}" for c in context_chunks) or "No additional context available."

    prompt = f"""You are an operations assistant for Asaar Medical.
A support cluster has been detected. Based on the details below, generate a ClickUp task.

Cluster title: {title}
Cluster summary: {summary}
Intent: {cluster.get('intent', 'unknown')}

Related context from past issues and guides:
{context_text}

Return ONLY a valid JSON object (no markdown, no explanation) with these exact keys:
{{
  "name": "<short task title>",
  "description": "<detailed task description with context and suggested steps>",
  "priority": <1=urgent | 2=high | 3=normal | 4=low>,
  "tags": ["<tag1>", "<tag2>"]
}}"""

    raw = call_llm(prompt)
    if not raw:
        raise HTTPException(status_code=500, detail="LLM returned no response for draft task")
    try:
        task_dict = _extract_json(raw)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=f"Could not parse LLM response as JSON: {exc}")

    db_pg.execute(
        "UPDATE clusters SET draft_task_json = %s::jsonb, updated_at = NOW() WHERE cluster_id = %s",
        (db_pg.as_jsonb(task_dict), cluster_id),
    )
    return {"cluster_id": cluster_id, "draft_task": task_dict}


# ── POST /clusters/{cluster_id}/approve-task ──────────────────────────────────

@router.post("/clusters/{cluster_id}/approve-task")
def approve_task(cluster_id: str, user: dict = Depends(get_current_user)):
    """Push the pending draft task to ClickUp and record the link (one per cluster)."""
    cluster = _fetch_cluster(cluster_id)

    if cluster.get("clickup_task_id"):
        raise HTTPException(status_code=409, detail="Cluster already has a ClickUp task")

    draft = cluster.get("draft_task_json")
    if isinstance(draft, str):
        try:
            draft = json.loads(draft)
        except json.JSONDecodeError:
            raise HTTPException(status_code=500, detail="Stored draft_task_json is not valid JSON")
    if not draft:
        raise HTTPException(status_code=400, detail="No draft task found. Call /draft-task first.")

    clickup_key = os.environ.get("CLICKUP_API_KEY", "")
    if not clickup_key:
        raise HTTPException(status_code=500, detail="CLICKUP_API_KEY environment variable is not set")

    list_id = os.environ.get("CLICKUP_LIST_ID", "90182186617")
    payload = {
        "name": draft.get("name") or cluster.get("title") or f"Cluster {cluster_id}",
        "description": draft.get("description", ""),
        "priority": draft.get("priority", 3),
        "tags": draft.get("tags", []),
    }
    try:
        resp = http.post(
            f"https://api.clickup.com/api/v2/list/{list_id}/task",
            headers={"Authorization": clickup_key, "Content-Type": "application/json"},
            json=payload, timeout=15,
        )
        resp.raise_for_status()
    except http.exceptions.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"ClickUp API error: {exc}")

    task_data = resp.json()
    task_id = task_data.get("id", "")
    task_url = task_data.get("url", f"https://app.clickup.com/t/{task_id}")

    db_pg.execute("""
        INSERT INTO clickup_tasks (task_id, cluster_id, name, status, list_id, url, last_synced_at)
        VALUES (%s, %s, %s, 'open', %s, %s, NOW())
        ON CONFLICT (task_id) DO UPDATE SET cluster_id = EXCLUDED.cluster_id
    """, (task_id, cluster_id, payload["name"], list_id, task_url))
    db_pg.execute(
        "UPDATE clusters SET clickup_task_id = %s, updated_at = NOW() WHERE cluster_id = %s",
        (task_id, cluster_id),
    )
    return {"clickup_task_id": task_id, "url": task_url}


# ── POST /clusters/{cluster_id}/gap-suggest ───────────────────────────────────

@router.post("/clusters/{cluster_id}/gap-suggest")
def trigger_gap_suggest(cluster_id: str, user: dict = Depends(get_current_user)):
    """Manually trigger a fresh guide suggestion for a cluster."""
    cluster = _fetch_cluster(cluster_id)

    db_pg.execute("""
        UPDATE guide_suggestions SET state = 'superseded'
        WHERE cluster_id = %s AND state IN ('pending','active')
    """, (cluster_id,))

    from services.llm_utils import generate_gap_suggestion
    generate_gap_suggestion(cluster, cluster_id, force=True)

    row = db_pg.query_one("""
        SELECT suggestion_id, guide_name, summary, section_title
        FROM guide_suggestions
        WHERE cluster_id = %s AND state IN ('pending','active')
        ORDER BY created_at DESC LIMIT 1
    """, (cluster_id,))
    if not row:
        raise HTTPException(status_code=500, detail="LLM returned no suggestion — check logs")
    return {"cluster_id": cluster_id, "suggestion": row}


# ── POST /clusters/{cluster_id}/draft-reply ───────────────────────────────────

@router.post("/clusters/{cluster_id}/draft-reply")
def draft_reply(cluster_id: str, user: dict = Depends(get_current_user)):
    """Draft a Slack reply from cluster context; store it for review/send."""
    from rag import retrieve_context
    from services.llm_utils import call_llm

    cluster = _fetch_cluster(cluster_id)
    title, summary = cluster.get("title", ""), cluster.get("summary", "")

    # V2: include the cluster's actual messages, not just title+summary
    msgs = db_pg.query("""
        SELECT user_name, text FROM messages
        WHERE cluster_id = %s AND is_noise = FALSE
        ORDER BY slack_ts DESC LIMIT 6
    """, (cluster_id,))
    thread_text = "\n".join(
        f"- {m.get('user_name') or 'user'}: {(m.get('text') or '')[:280]}" for m in msgs
    ) or "(no messages linked)"

    context_chunks = retrieve_context(f"{title} {summary}", top_k=5)
    context_text = "\n".join(f"- {c}" for c in context_chunks) or "No additional context available."

    prompt = f"""You are an operations assistant for Asaar Medical.
Write a professional 2-4 sentence Slack reply to acknowledge the following issue and provide clear next steps.
Be empathetic, direct, and action-oriented. Do not use placeholder text.

Cluster title: {title}
Cluster summary: {summary}
Intent: {cluster.get('intent', 'unknown')}

Recent messages in this cluster:
{thread_text}

Related context (past resolutions / guides):
{context_text}

Reply (plain text only, no JSON, no markdown headers):"""

    raw = call_llm(prompt)
    if not raw:
        raise HTTPException(status_code=500, detail="LLM returned no response for draft reply")

    reply_text = raw.strip()
    db_pg.execute(
        "UPDATE clusters SET draft_reply = %s, updated_at = NOW() WHERE cluster_id = %s",
        (reply_text, cluster_id),
    )
    return {"draft_reply": reply_text}


# ── POST /clusters/{cluster_id}/send-reply ────────────────────────────────────

@router.post("/clusters/{cluster_id}/send-reply")
def send_reply(cluster_id: str, user: dict = Depends(get_current_user)):
    """
    Post the cluster's draft_reply to Slack.
    SLACK_REPLY_MODE=test   → always to the test output channel (default)
    SLACK_REPLY_MODE=thread → thread reply in the source channel (production)
    Every send is logged to the replies table.
    """
    cluster = _fetch_cluster(cluster_id)
    draft_reply_text = cluster.get("draft_reply")
    if not draft_reply_text:
        raise HTTPException(status_code=400, detail="No draft reply found. Call /draft-reply first.")

    slack_token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not slack_token:
        raise HTTPException(status_code=500, detail="SLACK_BOT_TOKEN environment variable is not set")

    thread_row = db_pg.query_one("""
        SELECT channel_id, COALESCE(thread_ts, slack_ts) AS ts
        FROM messages
        WHERE cluster_id = %s AND channel_id IS NOT NULL AND slack_ts IS NOT NULL
        ORDER BY slack_ts DESC LIMIT 1
    """, (cluster_id,))

    fallback_channel = os.environ.get("SLACK_OUTPUT_CHANNEL", "C095S3QUDM1")
    reply_mode = os.environ.get("SLACK_REPLY_MODE", "test").lower()

    if reply_mode == "thread" and thread_row:
        target_channel = thread_row["channel_id"] or fallback_channel
        thread_ts = thread_row["ts"]
    else:
        target_channel, thread_ts = fallback_channel, None

    message_text = draft_reply_text + "\n\n_[AI-generated reply — Asaar Medical Support Bot]_"
    payload: dict = {"channel": target_channel, "text": message_text}
    if thread_ts:
        payload["thread_ts"] = thread_ts

    try:
        resp = http.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {slack_token}", "Content-Type": "application/json"},
            json=payload, timeout=15,
        )
        resp.raise_for_status()
    except http.exceptions.RequestException as exc:
        db_pg.execute("""
            INSERT INTO replies (cluster_id, draft_text, mode, status, model_used)
            VALUES (%s, %s, %s, 'failed', 'hub-draft')
        """, (cluster_id, draft_reply_text, "production" if reply_mode == "thread" else "test"))
        raise HTTPException(status_code=502, detail=f"Slack API error: {exc}")

    data = resp.json()
    if not data.get("ok"):
        raise HTTPException(status_code=502, detail=f"Slack API returned error: {data.get('error', 'unknown')}")

    reply_ts = data.get("ts", "")
    mode = "production" if reply_mode == "thread" else "test"

    db_pg.execute("""
        UPDATE clusters
        SET reply_sent = TRUE, reply_ts = %s, reply_channel = %s, updated_at = NOW()
        WHERE cluster_id = %s
    """, (reply_ts, target_channel, cluster_id))
    db_pg.execute("""
        INSERT INTO replies (cluster_id, draft_text, mode, status, slack_ts_sent, channel_sent, model_used)
        VALUES (%s, %s, %s, 'sent', %s, %s, 'hub-draft')
    """, (cluster_id, draft_reply_text, mode, reply_ts, target_channel))

    return {
        "ok": True,
        "ts": reply_ts,
        "channel": target_channel,
        "thread_ts": thread_ts,
        "posted_as_thread": thread_ts is not None,
        "mode": mode,
    }
