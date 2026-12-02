"""
clickup_routes.py — ClickUp data proxy and draft task lifecycle.

Proxies task reads to the ClickUp REST API using per-tenant credentials.
Also manages draft tasks (create → review → approve → ClickUp push).
"""

from typing import Optional
import os
import requests as http
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from auth import get_current_user, resolve_tenant_id
from db import get_tenant, get_secret, create_draft_task, get_draft_tasks, update_draft_task, log_action

router = APIRouter()


def _get_cu_token(tenant: dict) -> str:
    secret = get_secret(tenant["clickup_secret_name"])
    token = secret.get("api_key", "")
    if not token:
        raise HTTPException(502, "ClickUp API key not configured for this tenant")
    return token


@router.get("/tasks")
def get_tasks(
    tenant_id: Optional[str] = Query(None),
    order_by: str = Query("updated"),
    page: int = Query(0, ge=0),
    status_filter: Optional[str] = Query(None, alias="status"),
    user: dict = Depends(get_current_user),
):
    """
    Fetch tasks from the tenant's ClickUp space.
    Supports optional status filter and pagination.
    """
    tid = resolve_tenant_id(user, tenant_id)
    try:
        tenant = get_tenant(tid)
    except Exception as e:
        print(f"get_tasks DynamoDB error: {e}")
        raise HTTPException(503, "Database temporarily unavailable")
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    token = _get_cu_token(tenant)
    space_id = tenant.get("clickup_space_id", "")
    if not space_id:
        raise HTTPException(400, "ClickUp space_id not configured for this tenant")

    params: dict = {
        "order_by": order_by,
        "reverse":  "true",
        "page":     page,
        "subtasks": "true",
        "space_ids[]": space_id,
    }
    if status_filter:
        params["statuses[]"] = status_filter

    # Fetch team ID first
    team_resp = http.get("https://api.clickup.com/api/v2/team", headers={"Authorization": token}, timeout=10)
    if not team_resp.ok:
        raise HTTPException(502, f"ClickUp API error fetching teams: {team_resp.text[:200]}")
    teams = team_resp.json().get("teams", [])
    if not teams:
        raise HTTPException(502, "ClickUp token has no teams/workspaces")
    team_id = teams[0]["id"]

    resp = http.get(
        f"https://api.clickup.com/api/v2/team/{team_id}/task",
        headers={"Authorization": token},
        params=params,
        timeout=15,
    )

    if resp.status_code == 401:
        raise HTTPException(502, "ClickUp authentication failed — check API key in Secrets Manager")
    if not resp.ok:
        raise HTTPException(502, f"ClickUp API error {resp.status_code}: {resp.text[:200]}")

    raw = resp.json().get("tasks", [])
    tasks = [
        {
            "id":        t.get("id"),
            "name":      t.get("name"),
            "status":    (t.get("status") or {}).get("status", ""),
            "url":       t.get("url"),
            "priority":  (t.get("priority") or {}).get("priority"),
            "assignees": [
                {"id": a["id"], "username": a.get("username", "")}
                for a in t.get("assignees", [])
            ],
            "list": {
                "id":   (t.get("list") or {}).get("id"),
                "name": (t.get("list") or {}).get("name", ""),
            },
            "due_date":  t.get("due_date"),
        }
        for t in raw
    ]

    return {"tasks": tasks, "count": len(tasks)}


# ── Draft task lifecycle ────────────────────────────────────────────────────

class CreateDraftRequest(BaseModel):
    title: str
    description: str
    priority: str = "normal"
    cluster_id: str
    source_slack_ids: list = []


class UpdateDraftRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    assignee: Optional[str] = None


@router.get("/drafts")
def list_drafts(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    try:
        drafts = get_draft_tasks(tid)
    except Exception as e:
        print(f"list_drafts DynamoDB error (returning empty): {e}")
        drafts = []
    return {"drafts": drafts, "total": len(drafts)}


@router.post("/drafts")
def create_draft(
    body: CreateDraftRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    draft = create_draft_task(
        tenant_id=tid,
        title=body.title,
        description=body.description,
        priority=body.priority,
        cluster_id=body.cluster_id,
        source_slack_ids=body.source_slack_ids,
        created_by=user.get("sub", "")
    )
    return {"draft": draft}


@router.put("/drafts/{draft_id}")
def update_draft(
    draft_id: str,
    body: UpdateDraftRequest,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    update_draft_task(tid, draft_id, updates)
    return {"status": "updated", "draft_id": draft_id}


@router.post("/drafts/{draft_id}/approve")
def approve_draft(
    draft_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Create the task in ClickUp and mark draft as approved."""
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    # Fetch the draft
    from boto3.dynamodb.conditions import Key
    from db import get_table
    resp = get_table().get_item(Key={"pk": f"draft#{tid}", "sk": f"task#{draft_id}"})
    draft = resp.get("Item")
    if not draft:
        raise HTTPException(404, "Draft not found")

    token = _get_cu_token(tenant)
    space_id = tenant.get("clickup_space_id", "")

    # Get first list in space
    lists_resp = http.get(
        f"https://api.clickup.com/api/v2/space/{space_id}/list",
        headers={"Authorization": token}, timeout=10
    )
    if not lists_resp.ok or not lists_resp.json().get("lists"):
        raise HTTPException(502, "Could not fetch ClickUp lists")
    list_id = lists_resp.json()["lists"][0]["id"]

    priority_map = {"urgent": 1, "high": 2, "normal": 3, "low": 4}
    prio = priority_map.get(draft.get("priority", "normal"), 3)

    create_resp = http.post(
        f"https://api.clickup.com/api/v2/list/{list_id}/task",
        headers={"Authorization": token, "Content-Type": "application/json"},
        json={"name": draft["title"], "description": draft["description"], "priority": prio},
        timeout=10
    )
    if not create_resp.ok:
        raise HTTPException(502, f"ClickUp task creation failed: {create_resp.text[:200]}")

    cu_task = create_resp.json()
    update_draft_task(tid, draft_id, {
        "state": "approved",
        "clickup_task_id": cu_task.get("id"),
        "clickup_url": cu_task.get("url"),
    })

    # Link task → cluster in Postgres (V2 single store)
    try:
        import db_pg
        cluster_id = draft.get("cluster_id") or None
        db_pg.execute(
            """
            INSERT INTO clickup_tasks (task_id, cluster_id, name, status, url, last_synced_at)
            VALUES (%s, %s, %s, 'open', %s, NOW())
            ON CONFLICT (task_id) DO UPDATE
               SET cluster_id = COALESCE(EXCLUDED.cluster_id, clickup_tasks.cluster_id),
                   name = EXCLUDED.name, url = EXCLUDED.url, last_synced_at = NOW()
            """,
            (cu_task.get("id"), cluster_id, draft["title"], cu_task.get("url", "")),
        )
        if cluster_id:
            db_pg.execute(
                "UPDATE clusters SET clickup_task_id = %s, updated_at = NOW() WHERE cluster_id = %s",
                (cu_task.get("id"), cluster_id),
            )
    except Exception as e:
        print(f"[approve-draft] Postgres link failed: {e}")

    log_action(tid, user.get("sub", ""), "clickup_task_created", draft_id,
               {"clickup_task_id": cu_task.get("id"), "cluster_id": draft.get("cluster_id")})

    return {"status": "approved", "clickup_task_id": cu_task.get("id"), "url": cu_task.get("url")}


@router.delete("/drafts/{draft_id}")
def delete_draft(
    draft_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    tid = resolve_tenant_id(user, tenant_id)
    update_draft_task(tid, draft_id, {"state": "deleted"})
    log_action(tid, user.get("sub", ""), "draft_deleted", draft_id, {})
    return {"status": "deleted", "draft_id": draft_id}


@router.post("/tasks/{task_id}/resolve")
def resolve_task(
    task_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Mark a ClickUp task as resolved (removes from dashboard view)."""
    import db_pg
    db_pg.execute(
        "UPDATE clickup_tasks SET resolved = TRUE WHERE task_id = %s", (task_id,)
    )
    log_action(
        resolve_tenant_id(user, tenant_id),
        user.get("sub", ""), "task_resolved", task_id, {}
    )
    return {"status": "resolved", "task_id": task_id}


@router.get("/lists")
def get_lists(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Fetch all ClickUp lists in the tenant's space.
    Returns [{id, name, folder, task_count}] for use in UI dropdowns.
    """
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    token = _get_cu_token(tenant)
    space_id = tenant.get("clickup_space_id", os.environ.get("CLICKUP_ASAAR_SPACE_ID", ""))
    if not space_id:
        raise HTTPException(400, "ClickUp space_id not configured for this tenant")

    lists = []

    # Space-level lists (not in a folder)
    try:
        resp = http.get(
            f"https://api.clickup.com/api/v2/space/{space_id}/list",
            headers={"Authorization": token}, timeout=10
        )
        if resp.ok:
            for lst in resp.json().get("lists", []):
                lists.append({
                    "id":         lst.get("id"),
                    "name":       lst.get("name", ""),
                    "folder":     None,
                    "task_count": lst.get("task_count", 0),
                })
    except Exception as e:
        print(f"[get_lists] Space-level list fetch error: {e}")

    # Folder-level lists
    try:
        folders_resp = http.get(
            f"https://api.clickup.com/api/v2/space/{space_id}/folder",
            headers={"Authorization": token}, timeout=10
        )
        if folders_resp.ok:
            for folder in folders_resp.json().get("folders", []):
                folder_name = folder.get("name", "")
                for lst in folder.get("lists", []):
                    lists.append({
                        "id":         lst.get("id"),
                        "name":       lst.get("name", ""),
                        "folder":     folder_name,
                        "task_count": lst.get("task_count", 0),
                    })
    except Exception as e:
        print(f"[get_lists] Folder list fetch error: {e}")

    # Sort: folders first, then alphabetically within folder
    lists.sort(key=lambda x: (x["folder"] or "", x["name"]))
    return {"lists": lists, "total": len(lists)}


@router.get("/members")
def get_members(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Fetch workspace members for the assignee dropdown.
    Returns [{id, username, email, avatar}].
    """
    tid = resolve_tenant_id(user, tenant_id)
    tenant = get_tenant(tid)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    token = _get_cu_token(tenant)

    # Get team ID first
    team_resp = http.get(
        "https://api.clickup.com/api/v2/team",
        headers={"Authorization": token}, timeout=10
    )
    if not team_resp.ok:
        raise HTTPException(502, f"ClickUp API error: {team_resp.text[:200]}")
    teams = team_resp.json().get("teams", [])
    if not teams:
        raise HTTPException(502, "No ClickUp workspaces found for this API key")
    team_id = teams[0]["id"]

    member_resp = http.get(
        f"https://api.clickup.com/api/v2/team/{team_id}/member",
        headers={"Authorization": token}, timeout=10
    )
    if not member_resp.ok:
        raise HTTPException(502, f"ClickUp members fetch failed: {member_resp.text[:200]}")

    members = [
        {
            "id":       str(m.get("user", {}).get("id", "")),
            "username": m.get("user", {}).get("username", ""),
            "email":    m.get("user", {}).get("email", ""),
            "avatar":   m.get("user", {}).get("profilePicture", None),
        }
        for m in member_resp.json().get("members", [])
        if m.get("user")
    ]
    members.sort(key=lambda x: x["username"].lower())
    return {"members": members, "team_id": team_id}


_ASAAR_LIST_IDS = [
    "901804671074",  # HubSpot Support ASAAR
    "901809839737",  # Data Support ASAAR
    "901805535471",  # Provider Relations
    "901816109511",  # Data Hub
    "901816793900",  # Designing and Editing
]

_OPEN_STATUSES_EXCLUDE = frozenset({
    "closed", "done", "complete", "cancelled", "canceled", "rejected"
})


@router.get("/open-tasks")
def get_open_tasks(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """
    Fetch open ClickUp tasks.

    Primary source: Postgres clickup_tasks mirror, kept fresh by the
    services/clickup_sync.py worker (every 15 min).
    Live fallback: directly hit all ASAAR list IDs via ClickUp API when
    the mirror has no synced tasks yet (e.g. right after a container restart).
    """
    import time
    import db_pg

    # ── 1. Read the Postgres mirror kept fresh by services/clickup_sync.py ───
    try:
        rows = db_pg.query(
            """
            SELECT t.task_id, t.name, t.status, t.url, t.list_id,
                   EXTRACT(EPOCH FROM COALESCE(t.last_synced_at, t.created_at)) * 1000 AS date_updated,
                   COALESCE(
                     json_agg(json_build_object('cluster_id', c.cluster_id,
                                                'title', c.title,
                                                'severity', c.gap_severity))
                       FILTER (WHERE c.cluster_id IS NOT NULL),
                     '[]'::json) AS linked_clusters
              FROM clickup_tasks t
              LEFT JOIN clusters c
                ON (c.cluster_id = t.cluster_id OR c.clickup_task_id = t.task_id)
               AND c.state = 'active'
             WHERE COALESCE(t.resolved, FALSE) = FALSE
               AND t.status IS NOT NULL
               AND LOWER(t.status) !~ '(closed|done|complete|cancel|reject|deleted|not required)'
             GROUP BY t.task_id
             ORDER BY date_updated DESC NULLS LAST
             LIMIT 200
            """
        )
        if rows:
            stale_ms = int(time.time() * 1000) - (5 * 24 * 60 * 60 * 1000)
            tasks = []
            for r in rows:
                date_updated = int(r.get("date_updated") or 0)
                tasks.append({
                    "task_id":         r.get("task_id"),
                    "name":            r.get("name") or "",
                    "status":          r.get("status") or "",
                    "priority":        None,
                    "url":             r.get("url") or "",
                    "date_updated":    date_updated,
                    "is_stale":        bool(date_updated and date_updated < stale_ms),
                    "list":            {"name": r.get("list_id") or ""},
                    "linked_clusters": r.get("linked_clusters") or [],
                })
            tasks.sort(key=lambda t: (not t["is_stale"], -t["date_updated"]))
            return {"tasks": tasks, "total": len(tasks), "source": "postgres"}
    except Exception as e:
        print(f"[open-tasks] Postgres read failed: {e}")

    # ── 2. Live fallback: hit ASAAR lists directly ───────────────────────────
    # Runs on first request before the background sync has populated Postgres.
    try:
        tid = resolve_tenant_id(user, tenant_id)
        try:
            tenant = get_tenant(tid)
        except Exception as e:
            print(f"[open-tasks] DynamoDB error: {e}")
            return {"tasks": [], "total": 0}
        if not tenant:
            return {"tasks": [], "total": 0}

        token = _get_cu_token(tenant)
        stale_threshold = int(time.time() * 1000) - (5 * 24 * 60 * 60 * 1000)

        # Also try folder-based discovery for any lists not in the hardcoded set
        list_ids = list(_ASAAR_LIST_IDS)
        space_id = os.environ.get("CLICKUP_ASAAR_SPACE_ID", "")
        if space_id:
            try:
                folders_resp = http.get(
                    f"https://api.clickup.com/api/v2/space/{space_id}/folder",
                    headers={"Authorization": token}, timeout=10
                )
                if folders_resp.ok:
                    for folder in folders_resp.json().get("folders", []):
                        for lst in folder.get("lists", []):
                            lid = lst.get("id", "")
                            if lid and lid not in list_ids:
                                list_ids.append(lid)
            except Exception:
                pass

        all_tasks = []
        for list_id in list_ids:
            try:
                t_resp = http.get(
                    f"https://api.clickup.com/api/v2/list/{list_id}/task",
                    headers={"Authorization": token},
                    params={"include_closed": "false", "limit": 100},
                    timeout=10
                )
                if t_resp.ok:
                    list_name = ""
                    for t in t_resp.json().get("tasks", []):
                        status = (t.get("status") or {}).get("status", "").lower()
                        if status in _OPEN_STATUSES_EXCLUDE:
                            continue
                        if not list_name:
                            list_name = (t.get("list") or {}).get("name", "")
                        date_updated = int(t.get("date_updated", 0) or 0)
                        is_stale = date_updated > 0 and date_updated < stale_threshold
                        all_tasks.append({
                            "task_id":      t.get("id"),
                            "name":         t.get("name") or "",
                            "status":       status,
                            "priority":     (t.get("priority") or {}).get("priority"),
                            "url":          t.get("url") or "",
                            "date_updated": date_updated,
                            "is_stale":     is_stale,
                            "list":         {"name": list_name},
                        })
            except Exception as e:
                print(f"[open-tasks] Live fetch error for list {list_id}: {e}")

        return {"tasks": all_tasks, "total": len(all_tasks), "source": "live"}

    except Exception as e:
        print(f"[open-tasks] Live fallback failed: {e}")
        return {"tasks": [], "total": 0, "error": str(e)}
