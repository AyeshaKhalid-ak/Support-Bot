"""
slack_routes.py — Slack data proxy.

The frontend never touches Slack directly; all calls go through here.
Credentials are fetched from Secrets Manager at request time, keyed
to the tenant so each client uses their own Slack workspace.
"""

from typing import Optional, List
import requests as http
from pydantic import BaseModel
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from auth import get_current_user, resolve_tenant_id
from db import get_tenant, get_secret
import os

class AnalyzeRequest(BaseModel):
    messages: List[dict]

router = APIRouter()

_slack_user_cache = {}


def _get_slack_token(tenant: dict) -> str:
    secret = get_secret(tenant["slack_secret_name"])
    token = secret.get("bot_token", "")
    if not token:
        raise HTTPException(502, "Slack bot token not configured for this tenant")
    return token


@router.get("/user-map")
def get_user_map(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Return a {user_id: display_name} map for all Slack workspace members.
    Cached in-process per tenant; cleared on next sync cycle.
    """
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    # Return cached map if available
    cached = _slack_user_cache.get(tid)
    if cached:
        return {"users": cached, "cached": True}

    token = _get_slack_token(tenant)
    try:
        resp = http.get(
            "https://slack.com/api/users.list",
            headers={"Authorization": f"Bearer {token}"},
            params={"limit": 500},
            timeout=15,
        )
        data = resp.json()
        if not data.get("ok"):
            # Return empty map gracefully — don't block the dashboard with 502.
            # The frontend falls back to shortened Slack IDs (e.g. U040…EF).
            # Fix: add users:read scope to the Slack app at api.slack.com
            err = data.get("error", "unknown")
            print(f"Slack users.list failed ({err}) — user names won't resolve. "
                  f"Add 'users:read' scope to your Slack app to fix this.")
            return {"users": {}, "cached": False, "warning": err}
        user_map = {}
        for m in data.get("members", []):
            if m.get("deleted") or m.get("is_bot"):
                continue
            display = (
                m.get("profile", {}).get("display_name_normalized")
                or m.get("profile", {}).get("display_name")
                or m.get("profile", {}).get("real_name_normalized")
                or m.get("real_name")
                or m.get("name")
                or m["id"]
            )
            if display:
                user_map[m["id"]] = display
        _slack_user_cache[tid] = user_map
        return {"users": user_map, "cached": False}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Failed to fetch Slack users: {e}")
        return {"users": {}, "cached": False, "warning": str(e)}


@router.get("/channels")
def list_channels(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Return the list of monitored channels for a tenant."""
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    return {"channels": tenant.get("monitored_channels", []), "tenant_id": tid}


@router.get("/channels/{channel_id}/messages")
def get_messages(
    channel_id: str,
    limit: int = Query(25, ge=1, le=100),
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Fetch recent messages from a Slack channel (read-only)."""
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    # Security: only allow channels explicitly configured for this tenant
    allowed = {ch["id"] for ch in tenant.get("monitored_channels", [])}
    if channel_id not in allowed:
        raise HTTPException(403, "Channel is not in this tenant's monitored list")

    token = _get_slack_token(tenant)
    resp = http.get(
        "https://slack.com/api/conversations.history",
        headers={"Authorization": f"Bearer {token}"},
        params={"channel": channel_id, "limit": limit},
        timeout=12,
    )
    resp.raise_for_status()
    data = resp.json()

    if not data.get("ok"):
        raise HTTPException(502, f"Slack API error: {data.get('error', 'unknown')}")

    # Fetch users to resolve names
    user_map = _slack_user_cache.get(tid)
    if not user_map:
        try:
            uresp = http.get("https://slack.com/api/users.list", headers={"Authorization": f"Bearer {token}"})
            if uresp.ok and uresp.json().get("ok"):
                user_map = {u["id"]: u.get("real_name") or u.get("name") for u in uresp.json().get("members", [])}
                _slack_user_cache[tid] = user_map
        except:
            pass
    if not user_map:
        user_map = {}

    import re
    messages = []
    for msg in data.get("messages", []):
        if msg.get("subtype") or msg.get("bot_id"):
            continue
            
        text = msg.get("text", "")
        # Replace <@USERID> with @Name
        def replace_mention(m):
            uid = m.group(1)
            return f"@{user_map.get(uid, uid)}"
        text = re.sub(r'<@([A-Z0-9]+)>', replace_mention, text)
        
        uid = msg.get("user", "")
        messages.append({
            "user_id":     uid,
            "user_name":   user_map.get(uid, uid),
            "text":        text,
            "ts":          msg.get("ts", ""),
            "thread_ts":   msg.get("thread_ts"),
            "reply_count": msg.get("reply_count", 0),
        })

    return {"messages": messages, "channel_id": channel_id, "count": len(messages)}
@router.post("/analyze")
def analyze_messages(
    req: AnalyzeRequest,
    user: dict = Depends(get_current_user),
):
    """Analyze a batch of messages for issues."""
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key or api_key == "REPLACE_WITH_YOUR_KEY":
            raise ValueError("ANTHROPIC_API_KEY is not set in .env")

        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        
        prompt = "You are a support bot. Analyze these Slack messages. If a message describes a known issue, estimate its Severity (e.g., Critical, High, Medium, Low) and Frequency/Occurrences (e.g., High, 8+, etc.). If it's just normal chat or not an issue, return 'None'. Output exactly one line per message in the format 'Severity: <val> | Occurrences: <val>'.\n\n"
        for idx, m in enumerate(req.messages):
            prompt += f"[{idx}] {m.get('text', '')}\n"
            
        resp = client.messages.create(
            model="claude-3-haiku-20240307",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}]
        )
        
        lines = resp.content[0].text.strip().split('\n')
        results = []
        for line in lines:
            if "Severity:" in line and "Occurrences:" in line:
                try:
                    parts = line.split('|')
                    sev = parts[0].split('Severity:')[1].strip()
                    occ = parts[1].split('Occurrences:')[1].strip()
                    results.append({"severity": sev, "occurrences": occ})
                except:
                    results.append({"severity": "Unknown", "occurrences": "Unknown"})
            else:
                results.append(None)
                
        # pad if mismatch
        while len(results) < len(req.messages):
            results.append(None)
            
        return {"results": results[:len(req.messages)]}
    except Exception as e:
        print(f"Error analyzing messages with Anthropic: {e}")
        raise HTTPException(502, detail=f"Failed to analyze with Claude: {e}")

@router.get("/audit-issues")
def get_audit_issues(user: dict = Depends(get_current_user)):
    import boto3
    import json
    s3 = boto3.client(
        's3',
        endpoint_url=os.environ.get("MINIO_ENDPOINT", "http://asaar-minio:9000"),
        aws_access_key_id=os.environ.get("MINIO_ROOT_USER", "admin"),
        aws_secret_access_key=os.environ.get("MINIO_ROOT_PASSWORD", "AsaarMinio2026!"),
        region_name="us-east-1"
    )
    try:
        obj = s3.get_object(Bucket='asaar-slack', Key='historical_audit_issues.json')
        data = json.loads(obj['Body'].read().decode('utf-8'))
        return {"issues": data}
    except Exception as e:
        return {"issues": []}


# ── Triage queue ────────────────────────────────────────────────────────────

@router.get("/triage")
def get_triage(
    tenant_id: Optional[str] = Query(None),
    include_noise: bool = Query(True),  # ignored — frontend filters by tab
    cluster_state: str = Query("active"),  # "active" | "archived"
    user: dict = Depends(get_current_user),
):
    """
    Returns Slack messages from Postgres filtered by cluster state.
    cluster_state=active  → live triage queue (All / Issues / Updates / Noise tabs)
    cluster_state=archived → resolved + archived messages
    """
    import db_pg
    rows = db_pg.query(
        """
        SELECT m.message_id, m.text, m.user_id AS "user", m.user_name,
               m.channel_id, m.slack_ts AS ts, m.thread_ts,
               m.intent AS intent_tag,
               c.cluster_id, c.title AS cluster_title, c.state AS cluster_state,
               c.priority AS cluster_priority,
               t.task_id AS t_id, t.name AS t_name, t.url AS t_url, t.status AS t_status
        FROM messages m
        JOIN clusters c ON c.cluster_id = m.cluster_id
        LEFT JOIN clickup_tasks t
               ON t.cluster_id = c.cluster_id AND t.resolved = FALSE
        WHERE c.state = %s
          AND m.intent IS NOT NULL
          AND m.resolved = FALSE
          AND m.is_noise = FALSE
          AND COALESCE(m.text, '') <> ''   -- S6-12: hide empty V1 placeholders
        ORDER BY m.slack_ts DESC
        LIMIT 200
        """,
        (cluster_state,),
    )
    messages = []
    for r in rows:
        task = None
        if r.get("t_id"):
            task = {"task_id": r["t_id"], "name": r["t_name"],
                    "url": r["t_url"], "status": r["t_status"]}
        messages.append({
            "message_id": r["message_id"], "text": r["text"], "user": r["user"],
            "user_name": r["user_name"], "channel_id": r["channel_id"],
            "channel_name": None, "ts": r["ts"], "thread_ts": r.get("thread_ts"),
            "intent_tag": r["intent_tag"], "confidence": None,
            "cluster_id": r["cluster_id"], "cluster_title": r["cluster_title"],
            "cluster_state": r["cluster_state"], "cluster_priority": r["cluster_priority"],
            "cluster_severity": None,
            "linked_tasks": [task] if task else [],
        })

    # Resolve user names and channel names using tenant config + Slack API
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)

    if tenant:
        # Channel id → name: read from channels#config DynamoDB item (authoritative),
        # with fallback to top-level tenant record (legacy location).
        from db import get_table
        try:
            ch_item = get_table().get_item(
                Key={"pk": f"plat#tenant#{tid}", "sk": "channels#config"}
            ).get("Item", {})
            monitored = ch_item.get("slack_input", {}).get("monitored_channels", [])
        except Exception:
            monitored = []
        if not monitored:
            monitored = tenant.get("monitored_channels", [])
        channel_map = {
            ch["id"]: ch.get("name", ch["id"])
            for ch in monitored
        }

        # Resolve user names: check if any still hold raw IDs
        needs_resolve = any(
            not m.get("user_name") or m.get("user_name") == m.get("user")
            for m in messages
        )
        user_map = _slack_user_cache.get(tid, {})
        if needs_resolve and not user_map:
            try:
                token = _get_slack_token(tenant)
                uresp = http.get(
                    "https://slack.com/api/users.list",
                    headers={"Authorization": f"Bearer {token}"},
                    params={"limit": 500},
                    timeout=12,
                )
                if uresp.ok and uresp.json().get("ok"):
                    user_map = {
                        m["id"]: (
                            m.get("profile", {}).get("display_name")
                            or m.get("real_name")
                            or m["id"]
                        )
                        for m in uresp.json().get("members", [])
                        if not m.get("deleted") and not m.get("is_bot")
                    }
                    _slack_user_cache[tid] = user_map
            except Exception as e:
                print(f"Failed to resolve user names for triage: {e}")

        import re
        for m in messages:
            uid = m.get("user", "")
            # Replace raw ID with display name if needed
            if uid and (not m.get("user_name") or m.get("user_name") == uid):
                m["user_name"] = user_map.get(uid, uid)
            # Attach channel name: prefer stored node value, fall back to config map
            if not m.get("channel_name") or m["channel_name"] == m.get("channel_id", ""):
                m["channel_name"] = channel_map.get(m.get("channel_id", ""), m.get("channel_id", ""))
            # Replace <@USERID> mention tokens in text
            if m.get("text") and user_map:
                m["text"] = re.sub(
                    r'<@([A-Z0-9]+)>',
                    lambda x: f"@{user_map.get(x.group(1), x.group(1))}",
                    m["text"],
                )

    return {"messages": messages, "total": len(messages)}


class TagPatchRequest(BaseModel):
    tag: str  # issue | update_request | process_blocker | question | noise


@router.patch("/messages/{message_id}/tag")
def patch_message_tag(
    message_id: str,
    body: TagPatchRequest,
    user: dict = Depends(get_current_user),
):
    """Update intent tag on a Slack message (feeds classifier tuning)."""
    import db_pg
    from db import log_action
    db_pg.execute(
        "UPDATE messages SET intent = %s WHERE message_id = %s",
        (body.tag, message_id),
    )
    log_action(
        tenant_id=user.get("tenant_id", (user.get("tenant_ids") or [""])[0]),
        user_id=user.get("sub", ""),
        action_type="tag_corrected",
        item_id=message_id,
        details={"new_tag": body.tag}
    )
    return {"status": "updated", "message_id": message_id, "tag": body.tag}


class PriorityPatchRequest(BaseModel):
    priority: str  # urgent | high | normal | low


@router.patch("/clusters/{cluster_id}/priority")
def set_cluster_priority(
    cluster_id: str,
    body: PriorityPatchRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Manually set priority on a cluster (urgent / high / normal / low). Legacy — prefer /severity."""
    import db_pg
    priority = body.priority
    db_pg.execute(
        "UPDATE clusters SET priority = %s, updated_at = NOW() WHERE cluster_id = %s",
        (priority, cluster_id),
    )
    return {"status": "updated", "cluster_id": cluster_id, "priority": priority}


class SeverityPatchRequest(BaseModel):
    severity: str  # urgent | high | normal | low


@router.patch("/clusters/{cluster_id}/severity")
def set_cluster_severity(
    cluster_id: str,
    body: SeverityPatchRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Set user-facing severity on a cluster (urgent / high / normal / low)."""
    import db_pg
    from db import log_action
    valid = {"urgent", "high", "normal", "low"}
    if body.severity not in valid:
        raise HTTPException(400, f"severity must be one of {sorted(valid)}")
    db_pg.execute(
        "UPDATE clusters SET priority = %s, updated_at = NOW() WHERE cluster_id = %s",
        (body.severity, cluster_id),
    )
    log_action(
        resolve_tenant_id(user, tenant_id),
        user.get("sub", ""), "severity_set", cluster_id, {"severity": body.severity}
    )
    return {"status": "updated", "cluster_id": cluster_id, "severity": body.severity}


@router.post("/clusters/{cluster_id}/resolve")
def resolve_cluster(
    cluster_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Resolve an entire cluster — marks all messages resolved and sets cluster state to resolved."""
    import db_pg
    from db import log_action
    db_pg.execute(
        """
        UPDATE clusters SET state = 'resolved', resolved_at = NOW(),
               resolved_by = %s, updated_at = NOW()
        WHERE cluster_id = %s
        """,
        (user.get("sub", ""), cluster_id),
    )
    db_pg.execute(
        "UPDATE messages SET resolved = TRUE WHERE cluster_id = %s", (cluster_id,)
    )
    log_action(
        resolve_tenant_id(user, tenant_id),
        user.get("sub", ""), "cluster_resolved", cluster_id, {}
    )
    return {"status": "resolved", "cluster_id": cluster_id}


@router.post("/messages/{message_id}/resolve")
def resolve_message(
    message_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Mark a single Slack message as resolved (removes from triage queue)."""
    import db_pg
    from db import log_action
    db_pg.execute(
        "UPDATE messages SET resolved = TRUE WHERE message_id = %s", (message_id,)
    )
    # auto-resolve the cluster once its last unresolved message is cleared
    db_pg.execute(
        """
        UPDATE clusters c SET state = 'resolved', resolved_at = NOW(),
               resolved_by = %s, updated_at = NOW()
        WHERE c.cluster_id = (SELECT cluster_id FROM messages WHERE message_id = %s)
          AND c.state = 'active'
          AND NOT EXISTS (
              SELECT 1 FROM messages m
              WHERE m.cluster_id = c.cluster_id AND m.resolved = FALSE
          )
        """,
        (user.get("sub", ""), message_id),
    )
    log_action(
        resolve_tenant_id(user, tenant_id),
        user.get("sub", ""), "message_resolved", message_id, {}
    )
    return {"status": "resolved", "message_id": message_id}


class DraftReplyRequest(BaseModel):
    cluster_id: str
    message_id: Optional[str] = None


@router.post("/draft-reply")
def draft_reply(
    body: DraftReplyRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Generate a draft reply for a Slack message/cluster using RAG + LLM.
    Returns draft text + source guide citation.
    """
    import db_pg
    import psycopg2
    from rag import get_embeddings

    # 1. Get cluster context
    cluster = db_pg.query_one(
        "SELECT * FROM clusters WHERE cluster_id = %s", (body.cluster_id,)
    ) or {}

    # 2. Search RAG for relevant guide chunks
    query_text = cluster.get("summary") or cluster.get("title") or body.cluster_id
    rag_context = ""
    source_guide = ""
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor()
            try:
                embeddings = get_embeddings([query_text])
                if embeddings:
                    cur.execute(
                        """
                        SELECT source_doc, chunk_text,
                               1 - (embedding <=> %s::vector) AS similarity
                        FROM document_chunks
                        ORDER BY embedding <=> %s::vector
                        LIMIT 3
                        """,
                        (embeddings[0], embeddings[0])
                    )
                    rows = cur.fetchall()
                    if rows:
                        rag_context = "\n\n".join(r[1] for r in rows)
                        source_guide = rows[0][0]
            except Exception:
                # Fallback: keyword search
                cur.execute(
                    "SELECT source_doc, chunk_text FROM document_chunks WHERE chunk_text ILIKE %s LIMIT 3",
                    (f"%{query_text[:50]}%",)
                )
                rows = cur.fetchall()
                rag_context = "\n\n".join(r[1] for r in rows) if rows else ""
                source_guide = rows[0][0] if rows else ""
            finally:
                cur.close()
                conn.close()
        except Exception as e:
            print(f"RAG lookup failed: {e}")

    # 3. Generate reply
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    draft = ""
    if api_key and "REPLACE" not in api_key:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        prompt = f"""You are a helpful support assistant for Asaar Medical.

Issue/Cluster: {cluster.get('title', '')}
Summary: {cluster.get('summary', '')}

Relevant guide content:
{rag_context or 'No guide content found.'}

Write a clear, concise support reply (2-4 sentences). If guide content is available, reference it. If not, acknowledge the issue and say the team will look into it."""
        resp = client.messages.create(
            model="claude-3-haiku-20240307",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}]
        )
        draft = resp.content[0].text.strip()
    else:
        # V2 chain (Gemini → Claude); Ollama removed from the stack in S6.
        try:
            from services.llm_utils import call_llm
            draft = (call_llm(
                f"Write a 2-3 sentence support reply for this issue: "
                f"{cluster.get('title', query_text)}. "
                f"Guide context: {rag_context[:500] if rag_context else 'none'}"
            ) or "").strip()
        except Exception as e:
            print(f"[draft] call_llm failed: {e}")
        if not draft:
            draft = f"Thank you for reporting this. We're looking into '{cluster.get('title', 'this issue')}' and will get back to you shortly."

    # Log the RAG query
    from db import log_action
    tid = resolve_tenant_id(user, tenant_id)
    log_action(tid, user.get("sub", ""), "rag_query", body.cluster_id,
               {"query": query_text, "source_guide": source_guide})

    return {"draft": draft, "source_guide": source_guide, "cluster_id": body.cluster_id}


class SendReplyRequest(BaseModel):
    channel_id: str
    thread_ts: str
    text: str
    cluster_id: str


@router.post("/reply")
def send_reply(
    body: SendReplyRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Post an approved reply to a Slack thread.

    In review_mode: DMs the draft + context to the reviewer instead of posting
    to the client channel. The reviewer can then paste/reply manually in Slack.
    """
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    # Check review mode from channels config
    from db import get_table
    channels_item = get_table().get_item(
        Key={"pk": f"plat#tenant#{tid}", "sk": "channels#config"}
    ).get("Item", {})
    slack_output = channels_item.get("slack_output", {})
    review_mode = slack_output.get("review_mode", False)
    reviewer_user_id = slack_output.get("reviewer_user_id", "")

    token = _get_slack_token(tenant)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    if review_mode and reviewer_user_id:
        # DM the reviewer with the draft + context instead of posting to channel
        dm_text = (
            f"🔔 *Draft Reply Ready for Review*\n\n"
            f"📍 *Channel:* <#{body.channel_id}>\n"
            f"🧵 *Thread link:* https://slack.com/app_redirect?channel={body.channel_id}&message_ts={body.thread_ts}\n\n"
            f"*Suggested reply:*\n```{body.text}```\n\n"
            f"_Copy the text above and reply in the client channel when ready._"
        )
        resp = http.post(
            "https://slack.com/api/chat.postMessage",
            headers=headers,
            json={"channel": reviewer_user_id, "text": dm_text, "mrkdwn": True},
            timeout=10
        )
        data = resp.json()
        if not data.get("ok"):
            raise HTTPException(502, f"Slack DM error: {data.get('error', 'unknown')}")

        from db import log_action
        log_action(tid, user.get("sub", ""), "slack_reply_dm_sent", body.cluster_id,
                   {"reviewer": reviewer_user_id, "original_channel": body.channel_id})
        return {"status": "dm_sent", "cluster_id": body.cluster_id, "reviewer": reviewer_user_id}

    # Normal mode: post directly to the client channel thread
    resp = http.post(
        "https://slack.com/api/chat.postMessage",
        headers=headers,
        json={"channel": body.channel_id, "thread_ts": body.thread_ts, "text": body.text},
        timeout=10
    )
    data = resp.json()
    if not data.get("ok"):
        raise HTTPException(502, f"Slack API error: {data.get('error', 'unknown')}")

    # Mark cluster as resolved
    import db_pg
    from db import log_action
    db_pg.execute(
        """
        UPDATE clusters SET state = 'resolved', resolved_at = NOW(),
               resolved_by = %s, updated_at = NOW()
        WHERE cluster_id = %s
        """,
        (user.get("sub", ""), body.cluster_id),
    )
    log_action(tid, user.get("sub", ""), "slack_reply_sent", body.cluster_id,
  
               {"channel_id": body.channel_id, "thread_ts": body.thread_ts})

    return {"status": "sent", "cluster_id": body.cluster_id}


# ── V2 Phase 4: thread-aware cluster view ─────────────────────────────────────

@router.get("/threads")
def get_thread_view(
    cluster_state: str = Query("active"),
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Collapsible cluster → thread → message hierarchy for the Slack tab.

    Returns:
      clusters: [{cluster_id, title, state, priority, intent, documented,
                  reply_sent, message_count, last_message_at,
                  task: {task_id, name, status, url} | null,
                  threads: [{thread_ts, messages: [...]}]   # root first
                 }]
    Messages sharing thread_ts form a thread; a root message's own ts is its
    thread key. Clusters ordered by last activity.
    """
    import db_pg

    clusters = db_pg.query(
        """
        SELECT c.cluster_id, c.title, c.state, c.priority, c.intent,
               c.documented, c.reply_sent, c.message_count, c.last_message_at,
               t.task_id, t.name AS task_name, t.status AS task_status, t.url AS task_url
        FROM clusters c
        LEFT JOIN clickup_tasks t ON t.cluster_id = c.cluster_id
        WHERE c.state = %s
        ORDER BY c.last_message_at DESC NULLS LAST
        LIMIT 60
        """,
        (cluster_state,),
    )
    if not clusters:
        return {"clusters": [], "total": 0}

    ids = tuple(c["cluster_id"] for c in clusters)
    messages = db_pg.query(
        """
        SELECT message_id, slack_ts, thread_ts, channel_id, user_id, user_name,
               text, intent, resolved, cluster_id
        FROM messages
        WHERE cluster_id IN %s AND is_noise = FALSE
        ORDER BY slack_ts ASC
        """,
        (ids,),
    )

    # group: cluster → thread_key → [messages]
    by_cluster: dict = {}
    for m in messages:
        thread_key = m["thread_ts"] or m["slack_ts"]
        by_cluster.setdefault(m["cluster_id"], {}).setdefault(thread_key, []).append(m)

    out = []
    for c in clusters:
        thread_map = by_cluster.get(c["cluster_id"], {})
        threads = []
        for tkey, msgs in thread_map.items():
            # root first (message whose own ts equals the key), then replies by ts
            msgs.sort(key=lambda m: (0 if m["slack_ts"] == tkey else 1, m["slack_ts"] or ""))
            threads.append({
                "thread_ts": tkey,
                "reply_count": max(len(msgs) - 1, 0),
                "channel_id": msgs[0]["channel_id"],
                "messages": msgs,
            })
        threads.sort(key=lambda t: t["messages"][-1]["slack_ts"] or "", reverse=True)
        task = None
        if c["task_id"]:
            task = {"task_id": c["task_id"], "name": c["task_name"],
                    "status": c["task_status"], "url": c["task_url"]}
        out.append({
            "cluster_id": c["cluster_id"], "title": c["title"],
            "state": c["state"], "priority": c["priority"], "intent": c["intent"],
            "documented": c["documented"], "reply_sent": c["reply_sent"],
            "message_count": c["message_count"],
            "last_message_at": c["last_message_at"].isoformat() if c["last_message_at"] else None,
            "task": task,
            "threads": threads,
        })

    return {"clusters": out, "total": len(out)}


# ── V2: historical backfill over a configurable window ───────────────────────

def _backfill_status_key(tid: str) -> tuple:
    return ("system", f"slack_backfill:{tid}")


def _set_backfill_status(tid: str, patch: dict) -> None:
    import db_pg
    etype, eid = _backfill_status_key(tid)
    existing = db_pg.query_one(
        "SELECT profile FROM entity_profiles WHERE entity_type=%s AND entity_id=%s",
        (etype, eid))
    profile = (existing or {}).get("profile") or {}
    profile.update(patch)
    db_pg.execute("""
        INSERT INTO entity_profiles (entity_type, entity_id, profile)
        VALUES (%s, %s, %s::jsonb)
        ON CONFLICT (entity_type, entity_id)
        DO UPDATE SET profile = EXCLUDED.profile, updated_at = NOW()
    """, (etype, eid, __import__("json").dumps(profile, default=str)))


# A backfill runs in a daemon thread; an API restart / uvicorn reload kills it
# silently and leaves status="running" forever. Treat "running" with no progress
# for BACKFILL_STALE_MINUTES as dead so the UI is honest and a new run can start.
BACKFILL_STALE_MINUTES = int(os.environ.get("BACKFILL_STALE_MINUTES", "120"))


def _expire_stale_backfill(tid: str) -> None:
    import db_pg
    row = db_pg.query_one(
        """
        SELECT profile, updated_at,
               updated_at < NOW() - make_interval(mins => %s) AS is_stale
        FROM entity_profiles WHERE entity_type=%s AND entity_id=%s
        """,
        (BACKFILL_STALE_MINUTES, *_backfill_status_key(tid)))
    if row and (row.get("profile") or {}).get("status") == "running" and row.get("is_stale"):
        _set_backfill_status(tid, {
            "status": "stale",
            "error": (f"No progress since {row['updated_at'].isoformat()} — the backfill "
                      f"thread stopped (usually an API restart). Start a new backfill."),
            "finished_at": datetime.now(timezone.utc).isoformat(),
        })


def _is_noise_light(text: str) -> bool:
    """Mirror of pipeline/noise.py for backfill tagging (kept minimal)."""
    clean = (text or "").strip().lower().rstrip("!.,?").strip()
    if not clean:
        return True
    greetings = ("good morning", "good afternoon", "good evening", "good night")
    if clean in {"ok", "okay", "thanks", "thank you", "ty", "thx", "hi", "hello",
                 "bye", "lol", "haha", "k", "np", "no problem", "got it", "noted",
                 "sure", "great", "awesome", "cool", "perfect", "nice", "wow"}:
        return True
    if any(clean.startswith(g) for g in greetings):
        return True
    action = ("?", "broken", "error", "fix", "help", "how", "why", "what", "when",
              "where", "issue", "problem", "not working", "failed", "add", "remove", "update")
    return len(clean.split()) <= 3 and not any(kw in clean for kw in action)


def _run_backfill(tid: str, token: str, channels: list, days: int) -> None:
    """Background worker: pull channel history + thread replies into Postgres.
    READ-ONLY against Slack; no LLM calls; no replies sent."""
    import time as _time
    import db_pg

    oldest = _time.time() - days * 86400
    total_msgs = total_threads = 0

    def _ingest(msg: dict, channel_id: str) -> int:
        if msg.get("subtype") or msg.get("bot_id") or not msg.get("ts"):
            return 0
        text = (msg.get("text") or "").strip()
        if len(text) < 2:
            return 0
        return db_pg.execute("""
            INSERT INTO messages (message_id, slack_ts, thread_ts, channel_id,
                                  user_id, text, is_noise, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, to_timestamp(%s))
            ON CONFLICT (message_id) DO NOTHING
        """, (f"{channel_id}:{msg['ts']}", msg["ts"],
              msg.get("thread_ts") if msg.get("thread_ts") != msg.get("ts") else None,
              channel_id, msg.get("user", ""), text,
              _is_noise_light(text), float(msg["ts"])))

    try:
        for ch in channels:
            channel_id = ch.get("id") if isinstance(ch, dict) else ch
            if not channel_id:
                continue
            cursor, pages = None, 0
            thread_roots: list[str] = []
            while pages < 40:  # safety cap ~8k messages/channel
                pages += 1
                params = {"channel": channel_id, "oldest": f"{oldest:.6f}", "limit": 200}
                if cursor:
                    params["cursor"] = cursor
                resp = http.get("https://slack.com/api/conversations.history",
                                headers={"Authorization": f"Bearer {token}"},
                                params=params, timeout=20)
                data = resp.json()
                if not data.get("ok"):
                    if data.get("error") == "ratelimited":
                        _time.sleep(int(resp.headers.get("Retry-After", 20)))
                        pages -= 1
                        continue
                    _set_backfill_status(tid, {"warning": f"{channel_id}: {data.get('error')}"})
                    break
                for msg in data.get("messages", []):
                    total_msgs += _ingest(msg, channel_id)
                    if msg.get("reply_count", 0) > 0 and len(thread_roots) < 200:
                        thread_roots.append(msg["ts"])
                _set_backfill_status(tid, {"messages_ingested": total_msgs,
                                           "current_channel": channel_id})
                cursor = (data.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
                _time.sleep(0.4)

            # thread replies
            for root_ts in thread_roots:
                resp = http.get("https://slack.com/api/conversations.replies",
                                headers={"Authorization": f"Bearer {token}"},
                                params={"channel": channel_id, "ts": root_ts, "limit": 200},
                                timeout=20)
                data = resp.json()
                if data.get("ok"):
                    total_threads += 1
                    for msg in data.get("messages", []):
                        total_msgs += _ingest(msg, channel_id)
                elif data.get("error") == "ratelimited":
                    _time.sleep(int(resp.headers.get("Retry-After", 20)))
                _time.sleep(0.25)
            _set_backfill_status(tid, {"messages_ingested": total_msgs,
                                       "threads_fetched": total_threads})

        _set_backfill_status(tid, {
            "status": "done", "messages_ingested": total_msgs,
            "threads_fetched": total_threads,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as exc:
        _set_backfill_status(tid, {"status": "error", "error": str(exc)[:300],
                                   "finished_at": datetime.now(timezone.utc).isoformat()})


@router.post("/backfill")
def start_backfill(
    days: Optional[int] = Query(None, ge=1, le=365),
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Ingest Slack history for all monitored channels over the configured window
    (Channels settings → history_days; override with ?days=N). Runs in the
    background: read-only, no LLM calls, no replies sent. Poll /backfill/status.
    """
    import threading
    import db_pg
    from db import get_table, log_action

    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    # window: query param > channels#config history_days > 30
    cfg = {}
    try:
        cfg = get_table().get_item(
            Key={"pk": f"plat#tenant#{tid}", "sk": "channels#config"}
        ).get("Item", {}).get("slack_input", {})
    except Exception:
        pass
    window = days or int(cfg.get("history_days", 30))

    channels = cfg.get("monitored_channels") or tenant.get("monitored_channels", [])
    if not channels:
        raise HTTPException(400, "No monitored channels configured")

    _expire_stale_backfill(tid)
    existing = db_pg.query_one(
        "SELECT profile FROM entity_profiles WHERE entity_type=%s AND entity_id=%s",
        _backfill_status_key(tid))
    if existing and (existing.get("profile") or {}).get("status") == "running":
        raise HTTPException(409, "A backfill is already running")

    token = _get_slack_token(tenant)
    _set_backfill_status(tid, {
        "status": "running", "days": window,
        "channels": len(channels), "messages_ingested": 0, "threads_fetched": 0,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": None, "error": None, "warning": None,
    })
    threading.Thread(target=_run_backfill, args=(tid, token, channels, window),
                     daemon=True, name=f"backfill-{tid}").start()
    log_action(tid, user.get("sub", ""), "slack_backfill_started", tid, {"days": window})
    return {"status": "started", "days": window, "channels": len(channels)}


@router.get("/backfill/status")
def backfill_status(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    import db_pg
    tid = resolve_tenant_id(user, tenant_id)
    _expire_stale_backfill(tid)
    row = db_pg.query_one(
        "SELECT profile, updated_at FROM entity_profiles WHERE entity_type=%s AND entity_id=%s",
        _backfill_status_key(tid))
    if not row:
        return {"status": "never_run"}
    return {**(row["profile"] or {}), "updated_at": row["updated_at"].isoformat()}


@router.get("/poll/status")
def poll_status(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Live-ingestion poller status (S6-11): last run, processed today, backlog, errors."""
    import db_pg
    tid = resolve_tenant_id(user, tenant_id)
    row = db_pg.query_one(
        "SELECT profile, updated_at FROM entity_profiles WHERE entity_type='system' AND entity_id=%s",
        (f"slack_poll:{tid}",))
    enabled = os.environ.get("SLACK_POLL_ENABLED", "false").lower() in ("true", "1", "yes")
    if not row:
        return {"enabled": enabled, "status": "never_run"}
    return {"enabled": enabled, **(row["profile"] or {}), "updated_at": row["updated_at"].isoformat()}
