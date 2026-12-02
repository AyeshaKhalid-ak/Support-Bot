"""
bot_routes.py — Bot on/off toggle.

The Lambda agent reads the same DynamoDB key on every invocation
(with a 30-second TTL cache) to decide whether to process messages.

Key format: pk='bot#{tenant_id}', sk='enabled'
This keeps per-tenant bot state cleanly separated.

The Lambda handler.py checks:
  pk = f"bot#{TENANT_ID}"  (where TENANT_ID is a Lambda env var)
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from auth import get_current_user, resolve_tenant_id
from models import BotToggleRequest
from db import get_table

router = APIRouter()


def _bot_key(tenant_id: str) -> dict:
    return {"pk": f"bot#{tenant_id}", "sk": "enabled"}


@router.get("/status")
def bot_status(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    try:
        resp = get_table().get_item(Key=_bot_key(tid))
        item = resp.get("Item")
        # Default to enabled if no flag exists yet
        enabled = bool(item.get("value", True)) if item else True
    except Exception as e:
        print(f"bot_status DynamoDB error (defaulting to enabled): {e}")
        enabled = True
    return {"tenant_id": tid, "enabled": enabled, **_ingestion_health()}


STALE_AFTER_HOURS = 24


def _ingestion_health() -> dict:
    """Is anything actually arriving? 'enabled' alone says nothing about that."""
    try:
        import db_pg
        row = db_pg.query_one(
            """
            SELECT MAX(created_at) AS last_at,
                   EXTRACT(EPOCH FROM (NOW() - MAX(created_at))) / 3600 AS hours
            FROM messages
            """
        ) or {}
        last_at, hours = row.get("last_at"), row.get("hours")
        return {
            "last_message_at": last_at.isoformat() if last_at else None,
            "hours_since_last_message": round(float(hours), 1) if hours is not None else None,
            "ingestion_stale": hours is None or float(hours) > STALE_AFTER_HOURS,
        }
    except Exception as e:
        print(f"bot_status ingestion check failed: {e}")
        return {"last_message_at": None, "hours_since_last_message": None,
                "ingestion_stale": None}


@router.put("/toggle")
def toggle_bot(
    body: BotToggleRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    try:
        get_table().put_item(Item={
            **_bot_key(tid),
            "value":      body.enabled,
            "updated_by": user.get("sub", ""),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as e:
        print(f"toggle_bot DynamoDB error: {e}")
        raise HTTPException(503, "DynamoDB unavailable — toggle could not be saved")
    return {"tenant_id": tid, "enabled": body.enabled, "status": "updated"}
