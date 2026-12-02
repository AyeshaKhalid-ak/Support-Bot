"""
sentinel_routes.py — Connector Sentinel API (V2 Phase 5).

Rules CRUD, run history, pass/fail stats, manual run trigger, and the
HubSpot webhook receiver for near-instant evaluation of hubspot rules.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel

import db_pg
from auth import get_current_user
from db import log_action

router = APIRouter()

VALID_TOOLS = {"hubspot", "aloware", "docusign", "humblefax", "internal"}


class RuleBody(BaseModel):
    name: str
    description: Optional[str] = None
    source_tool: str
    trigger_cond: dict
    expect_tool: str
    expect_cond: dict
    window_hours: int = 24
    severity: str = "medium"
    owner_slack_id: Optional[str] = None
    mode: str = "observe"          # observe | alert
    enabled: bool = True


class RulePatch(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    owner_slack_id: Optional[str] = None
    window_hours: Optional[int] = None
    description: Optional[str] = None


# ── Rules CRUD ────────────────────────────────────────────────────────────────

@router.get("/rules")
def list_rules(user: dict = Depends(get_current_user)):
    rules = db_pg.query("""
        SELECT r.*,
               (SELECT status FROM sentinel_runs
                WHERE rule_id = r.id ORDER BY checked_at DESC LIMIT 1) AS last_status,
               (SELECT checked_at FROM sentinel_runs
                WHERE rule_id = r.id ORDER BY checked_at DESC LIMIT 1) AS last_checked_at,
               (SELECT COUNT(*) FROM sentinel_runs
                WHERE rule_id = r.id AND status = 'fail'
                  AND checked_at > NOW() - INTERVAL '7 days') AS fails_7d
        FROM sentinel_rules r
        ORDER BY (CASE WHEN (SELECT status FROM sentinel_runs
                             WHERE rule_id = r.id ORDER BY checked_at DESC LIMIT 1) = 'fail'
                       THEN 0 ELSE 1 END), r.created_at
    """)
    for r in rules:
        r["id"] = str(r["id"])
    return {"rules": rules, "total": len(rules)}


@router.post("/rules")
def create_rule(body: RuleBody, user: dict = Depends(get_current_user)):
    if body.source_tool not in VALID_TOOLS or body.expect_tool not in VALID_TOOLS:
        raise HTTPException(400, f"tools must be one of {sorted(VALID_TOOLS)}")
    if body.mode not in ("observe", "alert"):
        raise HTTPException(400, "mode must be 'observe' or 'alert'")
    row = db_pg.query_one("""
        INSERT INTO sentinel_rules
            (name, description, source_tool, trigger_cond, expect_tool, expect_cond,
             window_hours, severity, owner_slack_id, mode, enabled)
        VALUES (%s,%s,%s,%s::jsonb,%s,%s::jsonb,%s,%s,%s,%s,%s)
        RETURNING id
    """, (body.name, body.description, body.source_tool, db_pg.as_jsonb(body.trigger_cond),
          body.expect_tool, db_pg.as_jsonb(body.expect_cond), body.window_hours,
          body.severity, body.owner_slack_id, body.mode, body.enabled))
    log_action("asaar-medical", user.get("sub", ""), "sentinel_rule_created",
               str(row["id"]), {"name": body.name})
    return {"id": str(row["id"]), "status": "created"}


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: str, body: RulePatch, user: dict = Depends(get_current_user)):
    updates, params = [], []
    for field in ("enabled", "mode", "owner_slack_id", "window_hours", "description"):
        val = getattr(body, field)
        if val is not None:
            if field == "mode" and val not in ("observe", "alert"):
                raise HTTPException(400, "mode must be 'observe' or 'alert'")
            updates.append(f"{field} = %s")
            params.append(val)
    if not updates:
        raise HTTPException(400, "nothing to update")
    params.append(rule_id)
    n = db_pg.execute(
        f"UPDATE sentinel_rules SET {', '.join(updates)} WHERE id = %s", tuple(params))
    if n == 0:
        raise HTTPException(404, "rule not found")
    return {"status": "updated", "id": rule_id}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, user: dict = Depends(get_current_user)):
    n = db_pg.execute("DELETE FROM sentinel_rules WHERE id = %s", (rule_id,))
    if n == 0:
        raise HTTPException(404, "rule not found")
    return {"status": "deleted", "id": rule_id}


# ── Runs + stats ──────────────────────────────────────────────────────────────

@router.get("/runs")
def list_runs(
    rule_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    user: dict = Depends(get_current_user),
):
    runs = db_pg.query("""
        SELECT s.id, s.rule_id, r.name AS rule_name, s.status, s.subject_ref,
               s.details, s.checked_at
        FROM sentinel_runs s JOIN sentinel_rules r ON r.id = s.rule_id
        WHERE (%s::uuid IS NULL OR s.rule_id = %s::uuid)
          AND (%s::text IS NULL OR s.status = %s)
        ORDER BY s.checked_at DESC
        LIMIT %s
    """, (rule_id, rule_id, status, status, limit))
    for r in runs:
        r["id"], r["rule_id"] = str(r["id"]), str(r["rule_id"])
        r["checked_at"] = r["checked_at"].isoformat() if r["checked_at"] else None
    return {"runs": runs, "total": len(runs)}


@router.get("/stats")
def stats(user: dict = Depends(get_current_user)):
    row = db_pg.query_one("""
        SELECT
          (SELECT COUNT(*) FROM sentinel_rules WHERE enabled) AS enabled_rules,
          (SELECT COUNT(*) FROM sentinel_runs WHERE status='fail'
             AND checked_at > NOW() - INTERVAL '24 hours') AS fails_24h,
          (SELECT COUNT(*) FROM sentinel_runs WHERE status='pass'
             AND checked_at > NOW() - INTERVAL '24 hours') AS passes_24h,
          (SELECT COUNT(*) FROM sentinel_runs WHERE status='error'
             AND checked_at > NOW() - INTERVAL '24 hours') AS errors_24h
    """)
    return row


# ── Manual + webhook triggers ─────────────────────────────────────────────────

@router.post("/run")
def trigger_run(
    background_tasks: BackgroundTasks,
    source_tool: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Manual 'run checks now' from the dashboard (runs in background)."""
    from services.sentinel import poller
    background_tasks.add_task(poller.run_once, source_tool)
    return {"status": "started", "source_tool": source_tool or "all"}


@router.post("/webhook/hubspot")
async def hubspot_webhook(request: Request, background_tasks: BackgroundTasks):
    """
    HubSpot event webhook → immediate evaluation of hubspot-source rules.
    Unauthenticated endpoint by HubSpot design; we only use it as a TRIGGER
    (no payload data is trusted or stored) — evaluation re-fetches from the
    API with our own credentials.
    """
    try:
        payload = await request.json()
    except Exception:
        payload = []
    from services.sentinel import poller
    background_tasks.add_task(poller.run_once, "hubspot")
    return {"status": "accepted", "events": len(payload) if isinstance(payload, list) else 1}
