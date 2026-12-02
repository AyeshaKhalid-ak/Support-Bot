"""
clickup_sync.py — the "ClickUp agent" as a plain worker (V2 spec §7.2).

run_once() every 15 min:
  1. Pull current status for every non-closed task in the local mirror
     (plus any cluster-linked task) — read-only against ClickUp.
  2. Detect transitions to closed → RESOLUTION EVENT:
       cluster.state = resolved, resolution captured, updated_at bumped.
       (guides_worker picks these up to draft a post-resolution suggestion.)
  3. Weekly-ish reconciliation (every RECONCILE_EVERY runs):
       unlink mirror rows whose cluster vanished; report orphans.

Never modifies ClickUp. Never creates tasks. Read + mirror only.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

import requests as http

import db_pg

logger = logging.getLogger(__name__)

CLOSED_STATUSES = {"closed", "complete", "completed", "done", "closed/implemented", "resolved"}
RECONCILE_EVERY = 96  # ~ once a day at 15-min cadence
_run_counter = {"n": 0}


def _api_key() -> str:
    key = os.environ.get("CLICKUP_API_KEY", "")
    if not key:
        raise RuntimeError("CLICKUP_API_KEY not set")
    return key


def _fetch_task(task_id: str) -> dict | None:
    try:
        resp = http.get(
            f"https://api.clickup.com/api/v2/task/{task_id}",
            headers={"Authorization": _api_key()},
            timeout=12,
        )
        if resp.status_code == 404:
            return {"_gone": True}
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        logger.warning("clickup fetch failed for %s: %s", task_id, exc)
        return None


def _is_closed(status: str, date_closed) -> bool:
    return bool(date_closed) or status.lower() in CLOSED_STATUSES


def sync_task_statuses() -> dict:
    """Refresh the mirror; emit resolution events on open→closed transitions."""
    rows = db_pg.query(
        """
        SELECT t.task_id, t.status AS old_status, t.date_closed AS old_closed,
               t.cluster_id, c.state AS cluster_state, c.documented
        FROM clickup_tasks t
        LEFT JOIN clusters c ON c.cluster_id = t.cluster_id
        WHERE t.date_closed IS NULL
        ORDER BY t.last_synced_at ASC NULLS FIRST
        LIMIT 60
        """
    )
    synced = resolved = gone = 0
    for r in rows:
        data = _fetch_task(r["task_id"])
        if data is None:
            continue
        if data.get("_gone"):
            db_pg.execute(
                "UPDATE clickup_tasks SET status = 'deleted', last_synced_at = NOW() WHERE task_id = %s",
                (r["task_id"],),
            )
            gone += 1
            continue

        status = (data.get("status") or {}).get("status", "") or ""
        raw_closed = data.get("date_closed")
        date_closed = (
            datetime.fromtimestamp(int(raw_closed) / 1000, tz=timezone.utc)
            if raw_closed else None
        )
        assignees = ", ".join(
            a.get("username") or a.get("email") or "" for a in data.get("assignees", [])
        ) or None
        db_pg.execute(
            """
            UPDATE clickup_tasks
            SET status = %s, date_closed = %s, assignee = %s,
                url = COALESCE(url, %s), name = COALESCE(%s, name),
                last_synced_at = NOW()
            WHERE task_id = %s
            """,
            (status, date_closed, assignees, data.get("url"),
             data.get("name"), r["task_id"]),
        )
        synced += 1

        # ── resolution event: open → closed with an active cluster ──────────
        was_closed = _is_closed(r["old_status"] or "", r["old_closed"])
        now_closed = _is_closed(status, date_closed)
        if now_closed and not was_closed and r["cluster_id"] and r["cluster_state"] == "active":
            note = f"Resolved via ClickUp task \"{data.get('name', r['task_id'])}\" (status: {status})"
            db_pg.execute(
                """
                UPDATE clusters
                SET state = 'resolved', resolved_at = COALESCE(%s, NOW()),
                    resolved_by = 'clickup_sync', resolution_note = COALESCE(resolution_note, %s),
                    updated_at = NOW()
                WHERE cluster_id = %s
                """,
                (date_closed, note, r["cluster_id"]),
            )
            resolved += 1
            logger.info("resolution event: cluster %s via task %s", r["cluster_id"], r["task_id"])

    return {"checked": len(rows), "synced": synced, "resolved_clusters": resolved, "gone": gone}


def reconcile() -> dict:
    """Orphan cleanup: mirror rows pointing at deleted clusters, and counts."""
    unlinked = db_pg.execute(
        """
        UPDATE clickup_tasks t SET cluster_id = NULL
        WHERE cluster_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM clusters c WHERE c.cluster_id = t.cluster_id)
        """
    )
    orphan_tasks = db_pg.query_one(
        "SELECT COUNT(*) AS n FROM clickup_tasks WHERE cluster_id IS NULL"
    )["n"]
    clusters_no_task = db_pg.query_one(
        """
        SELECT COUNT(*) AS n FROM clusters
        WHERE state = 'active' AND clickup_task_id IS NULL AND intent = 'report_issue'
        """
    )["n"]
    return {"unlinked": unlinked, "orphan_tasks": orphan_tasks,
            "active_issue_clusters_without_task": clusters_no_task}


def run_once() -> dict:
    result = {"sync": sync_task_statuses()}
    _run_counter["n"] += 1
    if _run_counter["n"] % RECONCILE_EVERY == 1:  # first run + daily thereafter
        result["reconcile"] = reconcile()
    logger.info("clickup_sync run: %s", result)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(run_once())
