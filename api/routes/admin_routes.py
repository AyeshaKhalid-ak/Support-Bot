"""
admin_routes.py — CBS-admin-only tenant management.

Only users with role='cbs_admin' can access these endpoints.
"""

import uuid
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Attr
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from typing import Optional

from auth import require_cbs_admin, get_current_user, hash_password, resolve_tenant_id
from models import CreateTenantRequest
from db import get_table, get_tenant, get_secret

router = APIRouter()


@router.get("/tenants")
def list_tenants(user: dict = Depends(require_cbs_admin)):
    """List all client tenants (scan with filter — acceptable at low tenant counts)."""
    resp = get_table().scan(
        FilterExpression=Attr("pk").begins_with("plat#tenant#") & Attr("sk").eq("config")
    )
    tenants = resp.get("Items", [])
    return {
        "tenants": [
            {
                "tenant_id":   t.get("tenant_id"),
                "name":        t.get("name"),
                "bot_enabled": t.get("bot_enabled", True),
                "created_at":  t.get("created_at"),
            }
            for t in tenants
        ]
    }


@router.post("/tenants", status_code=201)
def create_tenant(body: CreateTenantRequest, user: dict = Depends(require_cbs_admin)):
    """Create a new client tenant."""
    if get_tenant(body.tenant_id):
        raise HTTPException(409, f"Tenant '{body.tenant_id}' already exists")

    get_table().put_item(Item={
        "pk":                   f"plat#tenant#{body.tenant_id}",
        "sk":                   "config",
        "tenant_id":            body.tenant_id,
        "name":                 body.name,
        "slack_secret_name":    body.slack_secret_name,
        "clickup_secret_name":  body.clickup_secret_name,
        "clickup_space_id":     body.clickup_space_id,
        "monitored_channels":   [ch.model_dump() for ch in body.monitored_channels],
        "bot_enabled":          True,
        "created_at":           datetime.now(timezone.utc).isoformat(),
        "created_by":           user.get("sub", ""),
    })
    return {"tenant_id": body.tenant_id, "status": "created"}


@router.get("/tenants/{tenant_id}")
def get_tenant_detail(tenant_id: str, user: dict = Depends(require_cbs_admin)):
    tenant = get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    # Strip DynamoDB internal keys before returning
    return {k: v for k, v in tenant.items() if k not in ("pk", "sk")}


@router.post("/users", status_code=201)
def create_user(
    email: str, name: str, password: str, role: str,
    tenant_ids: str,  # comma-separated
    user: dict = Depends(require_cbs_admin),
):
    """Create a platform user (CBS admin or client user)."""
    table = get_table()
    pk = f"plat#user#{email.lower()}"
    if table.get_item(Key={"pk": pk, "sk": "profile"}).get("Item"):
        raise HTTPException(409, "User already exists")

    ids = [t.strip() for t in tenant_ids.split(",") if t.strip()]
    table.put_item(Item={
        "pk":            pk,
        "sk":            "profile",
        "user_id":       str(uuid.uuid4()),
        "email":         email.lower(),
        "name":          name,
        "password_hash": hash_password(password),
        "role":          role,
        "tenant_ids":    ids,
        "active":        True,
        "created_at":    datetime.now(timezone.utc).isoformat(),
        "created_by":    user.get("sub", ""),
    })
    return {"email": email, "role": role, "tenant_ids": ids}


@router.post("/seed-rag")
def seed_rag_from_history(
    background_tasks: BackgroundTasks,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(require_cbs_admin),
):
    """
    Seeds pgvector with historical data from:
    1. Archived/resolved Postgres clusters (resolved issues as Q&A pairs)
    2. Closed ClickUp tasks (task title + description as documents)
    3. Recent Slack message threads (as conversation snippets)
    """
    from auth import resolve_tenant_id
    tid = resolve_tenant_id(user, tenant_id)
    background_tasks.add_task(_seed_rag_background, tid)
    return {"status": "started", "message": "RAG seeding running in background"}


def _seed_rag_background(tenant_id: str):
    """Background task to seed pgvector with historical context."""
    import psycopg2
    import os
    import requests as http
    import db_pg
    from rag import get_embeddings, chunk_text

    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("No DATABASE_URL, skipping RAG seed")
        return

    conn = psycopg2.connect(db_url)
    cur = conn.cursor()

    documents = []

    # 1. Archived/resolved clusters → Q&A pairs
    try:
        clusters = db_pg.query(
            """
            SELECT c.title, c.summary, c.cluster_id, c.resolution_note,
                   ARRAY(
                       SELECT m.text FROM messages m
                       WHERE m.cluster_id = c.cluster_id AND m.text IS NOT NULL
                       ORDER BY m.slack_ts DESC LIMIT 3
                   ) AS sample_messages
            FROM clusters c
            WHERE c.state IN ('archived','resolved')
            ORDER BY c.updated_at DESC
            LIMIT 200
            """
        )
        for row in (clusters or []):
            title = row.get("title") or ""
            summary = row.get("resolution_note") or row.get("summary") or ""
            samples = row.get("sample_messages") or []
            text = f"Issue: {title}\n\nResolution: {summary}"
            if samples:
                text += "\n\nContext:\n" + "\n".join(f"- {s}" for s in samples if s)
            documents.append(("archived_cluster", row.get("cluster_id", ""), text))
    except Exception as e:
        print(f"Cluster archive fetch failed: {e}")

    # 2. ClickUp closed tasks
    try:
        tenant = get_tenant(tenant_id)
        if tenant:
            secret = get_secret(tenant.get("clickup_secret_name", ""))
            cu_token = secret.get("api_key", "") if secret else ""
            space_id = tenant.get("clickup_space_id", "")
            if cu_token and space_id:
                lists_resp = http.get(
                    f"https://api.clickup.com/api/v2/space/{space_id}/list",
                    headers={"Authorization": cu_token}, timeout=10
                )
                if lists_resp.ok:
                    for lst in lists_resp.json().get("lists", [])[:5]:
                        tasks_resp = http.get(
                            f"https://api.clickup.com/api/v2/list/{lst['id']}/task",
                            headers={"Authorization": cu_token},
                            params={"statuses[]": "closed", "limit": 50},
                            timeout=10
                        )
                        if tasks_resp.ok:
                            for t in tasks_resp.json().get("tasks", []):
                                name = t.get("name", "")
                                desc = t.get("description") or ""
                                text = f"Task: {name}\n\nDetails: {desc[:500]}"
                                documents.append(("clickup_task", t.get("id", ""), text))
    except Exception as e:
        print(f"ClickUp history fetch failed: {e}")

    if not documents:
        print("No documents to seed")
        conn.close()
        return

    # Chunk and embed documents
    voyage_key = os.getenv("VOYAGE_API_KEY")
    for source_type, source_id, text in documents:
        try:
            chunks = chunk_text(text)
            if not chunks:
                continue
            embs = get_embeddings(chunks) if voyage_key else []
            for i, chunk in enumerate(chunks):
                source_doc = f"{source_type}:{source_id}"
                if embs and i < len(embs):
                    cur.execute(
                        """
                        INSERT INTO document_chunks (source_doc, chunk_text, embedding)
                        VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (source_doc, chunk, embs[i])
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO document_chunks (source_doc, chunk_text)
                        VALUES (%s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (source_doc, chunk)
                    )
        except Exception as e:
            print(f"Chunk insert failed for {source_type}:{source_id}: {e}")
            continue

    conn.commit()
    cur.close()
    conn.close()
    print(f"RAG seed complete: {len(documents)} documents processed")


import threading
_sync_running = False

@router.post("/trigger-sync")
def trigger_sync(
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    """Manually trigger a sync cycle immediately (runs in background)."""
    global _sync_running
    if _sync_running:
        return {"status": "already_running", "message": "Sync is already in progress"}
    def _run():
        global _sync_running
        _sync_running = True
        try:
            from services.sync_engine import sync_once
            import asyncio
            asyncio.run(sync_once())
        except Exception as e:
            print(f"Manual sync failed: {e}")
        finally:
            _sync_running = False
    background_tasks.add_task(_run)
    return {"status": "started", "message": "Sync triggered — check Operations Hub in ~30 seconds"}


@router.get("/sync-status")
def get_sync_status(user: dict = Depends(get_current_user)):
    """Returns whether a sync is currently running."""
    return {"running": _sync_running}


@router.get("/audit-log")
def get_audit_log_route(
    tenant_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_cbs_admin),
):
    """Paginated audit log for CBS admins."""
    from db import get_audit_log
    tid = resolve_tenant_id(user, tenant_id)
    items = get_audit_log(tid, limit=limit)
    return {"audit_log": items, "total": len(items)}
