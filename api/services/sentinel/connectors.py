"""
sentinel/connectors.py — read-only record fetchers per tool.

Each connector implements:
  fetch_trigger_records(rule)              → list[dict]  (candidate events)
  fetch_expect_records(rule, trigger_rec)  → list[dict]  (correlated records)

Correlation: expect_cond may carry {"correlate": {"from": "<trigger field>",
"to": "<expect query param>"}} — e.g. match a HubSpot deal's contact email to
a DocuSign envelope recipient.

Missing credentials raise ConnectorNotConfigured → the run is recorded as
'error' (visible in the dashboard), never crashes the poller. All fetches are
READ-ONLY; no CRM data is persisted — records live only for the evaluation.
"""

from __future__ import annotations

import os
from typing import Optional

import requests as http

TIMEOUT = 12


class ConnectorNotConfigured(RuntimeError):
    pass


def _get_field(record: dict, field: str):
    cur = record
    for part in (field or "").split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _correlation_value(rule: dict, trigger_rec: dict) -> Optional[str]:
    corr = (rule.get("expect_cond") or {}).get("correlate") or {}
    if corr.get("from"):
        v = _get_field(trigger_rec, corr["from"])
        return str(v) if v is not None else None
    return None


# ── HubSpot ───────────────────────────────────────────────────────────────────

def _hubspot_headers():
    key = os.environ.get("HUBSPOT_API_KEY", "")
    if not key:
        raise ConnectorNotConfigured("HUBSPOT_API_KEY not set")
    return {"Authorization": f"Bearer {key}"}

def hubspot_trigger(rule: dict) -> list[dict]:
    """Recent deals (default) or contacts, window-scoped by hs_lastmodifieddate."""
    obj = (rule.get("trigger_cond") or {}).get("object", "deals")
    resp = http.get(
        f"https://api.hubapi.com/crm/v3/objects/{obj}",
        headers=_hubspot_headers(),
        params={"limit": 100, "sort": "-hs_lastmodifieddate",
                "properties": "dealstage,dealname,email,hs_lastmodifieddate,closedate"},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json().get("results", [])

def hubspot_expect(rule: dict, trigger_rec: dict) -> list[dict]:
    return hubspot_trigger(rule)


# ── DocuSign ──────────────────────────────────────────────────────────────────

def _docusign_base():
    token = os.environ.get("DOCUSIGN_ACCESS_TOKEN", "")
    account = os.environ.get("DOCUSIGN_ACCOUNT_ID", "")
    base = os.environ.get("DOCUSIGN_BASE_URL", "https://na4.docusign.net/restapi")
    if not token or not account:
        raise ConnectorNotConfigured("DOCUSIGN_ACCESS_TOKEN / DOCUSIGN_ACCOUNT_ID not set")
    return base, account, {"Authorization": f"Bearer {token}"}

def docusign_expect(rule: dict, trigger_rec: dict) -> list[dict]:
    """Envelopes in the rule window, optionally filtered by correlated email."""
    base, account, headers = _docusign_base()
    from datetime import datetime, timedelta, timezone
    from_date = (datetime.now(timezone.utc)
                 - timedelta(hours=int(rule.get("window_hours", 24)))).isoformat()
    params = {"from_date": from_date}
    email = _correlation_value(rule, trigger_rec)
    if email:
        params["search_text"] = email
    resp = http.get(f"{base}/v2.1/accounts/{account}/envelopes",
                    headers=headers, params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json().get("envelopes", [])

def docusign_trigger(rule: dict) -> list[dict]:
    return docusign_expect(rule, {})


# ── Aloware ───────────────────────────────────────────────────────────────────

def _aloware_headers():
    key = os.environ.get("ALOWARE_API_KEY", "")
    if not key:
        raise ConnectorNotConfigured("ALOWARE_API_KEY not set")
    return {"Authorization": f"Bearer {key}"}

def aloware_trigger(rule: dict) -> list[dict]:
    resp = http.get("https://app.aloware.com/api/v1/communications",
                    headers=_aloware_headers(), params={"per_page": 100}, timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", data if isinstance(data, list) else [])

def aloware_expect(rule: dict, trigger_rec: dict) -> list[dict]:
    return aloware_trigger(rule)


# ── HumbleFax ─────────────────────────────────────────────────────────────────

def _humblefax_auth():
    key = os.environ.get("HUMBLEFAX_ACCESS_KEY", "")
    secret = os.environ.get("HUMBLEFAX_SECRET_KEY", "")
    if not key or not secret:
        raise ConnectorNotConfigured("HUMBLEFAX_ACCESS_KEY / HUMBLEFAX_SECRET_KEY not set")
    return (key, secret)

def humblefax_trigger(rule: dict) -> list[dict]:
    resp = http.get("https://api.humblefax.com/sentFaxes",
                    auth=_humblefax_auth(), timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json().get("data", {})
    faxes = data.get("sentFaxes", data) if isinstance(data, dict) else data
    return faxes if isinstance(faxes, list) else []

def humblefax_expect(rule: dict, trigger_rec: dict) -> list[dict]:
    return humblefax_trigger(rule)


# ── Internal (our own Postgres — used for staging/acceptance rules) ──────────

_INTERNAL_QUERIES = {
    "active_issue_clusters_without_task": """
        SELECT cluster_id, title, intent, created_at
        FROM clusters
        WHERE state = 'active' AND intent = 'report_issue' AND clickup_task_id IS NULL
        LIMIT 100
    """,
    "failed_replies_24h": """
        SELECT id::text AS reply_id, cluster_id, status, created_at
        FROM replies
        WHERE status = 'failed' AND created_at > NOW() - INTERVAL '24 hours'
        LIMIT 100
    """,
    "none": "SELECT 1 AS one LIMIT 0",
}

def internal_trigger(rule: dict) -> list[dict]:
    import db_pg
    name = (rule.get("trigger_cond") or {}).get("query", "none")
    sql = _INTERNAL_QUERIES.get(name)
    if not sql:
        raise ConnectorNotConfigured(f"unknown internal query '{name}'")
    return db_pg.query(sql)

def internal_expect(rule: dict, trigger_rec: dict) -> list[dict]:
    return []


# ── registry ──────────────────────────────────────────────────────────────────

TRIGGER_FETCHERS = {
    "hubspot": hubspot_trigger, "docusign": docusign_trigger,
    "aloware": aloware_trigger, "humblefax": humblefax_trigger,
    "internal": internal_trigger,
}
EXPECT_FETCHERS = {
    "hubspot": hubspot_expect, "docusign": docusign_expect,
    "aloware": aloware_expect, "humblefax": humblefax_expect,
    "internal": internal_expect,
}
