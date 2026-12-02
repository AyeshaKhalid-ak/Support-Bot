"""
tools_routes.py — Per-tenant tool configuration for the bot pipeline.

Each tool has:
  - enabled: bool
  - config: dict (API keys, space IDs, endpoints, etc.)

Tools in the pipeline:
  1. rag           — Knowledge Base (pgvector + MinIO guides)
  2. clickup       — ClickUp task lookup + creation
  3. slack_history — Search past Slack messages
  4. hubspot       — HubSpot CRM (read-only, future)
  5. aloware       — Aloware CRM (read-only, future)
  6. humblefax     — Humblefax (read-only, future)

DynamoDB key:
  pk = plat#tenant#{tenant_id}
  sk = tools#config
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from auth import get_current_user, resolve_tenant_id
from db import get_table, get_tenant

router = APIRouter()


# ── Models ─────────────────────────────────────────────────────────────────────

class ToolConfig(BaseModel):
    enabled: bool = False
    config: Dict[str, Any] = {}


class ToolsConfig(BaseModel):
    rag:           Optional[ToolConfig] = None
    clickup:       Optional[ToolConfig] = None
    slack_history: Optional[ToolConfig] = None
    hubspot:       Optional[ToolConfig] = None
    aloware:       Optional[ToolConfig] = None
    humblefax:     Optional[ToolConfig] = None


# ── Defaults (what a new tenant starts with) ──────────────────────────────────

DEFAULT_TOOLS = {
    "rag": {
        "enabled": True,
        "config": {
            "confidence_threshold": 0.80,
            "max_results": 5,
            "bucket_name": "asaar-guides",
            "embedding_model": "voyage-3.5",
        },
    },
    "clickup": {
        "enabled": True,
        "config": {
            "space_id": "90182186617",   # ASAAR Medical space
            "api_key": "",
            "create_tasks_enabled": False,
            "escalation_assignee_id": "",
            # list_routing: maps intent → ClickUp list ID.
            # Configured via the dashboard Tools → ClickUp → List Routing.
            # Falls back to env vars (CU_LIST_*) if empty.
            "list_routing": {
                "new_issue":       "",   # Default list for new bug/support issues
                "upgrade_request": "",   # List for feature requests
                "question":        "",   # List for Q&A escalations (optional)
            },
        },
    },
    "slack_history": {
        "enabled": True,
        "config": {
            "lookback_days": 90,
            "max_results": 10,
        },
    },
    "hubspot": {
        "enabled": False,
        "config": {
            "api_key": "",
            "portal_id": "",
        },
    },
    "aloware": {
        "enabled": False,
        "config": {
            "api_key": "",
            "subdomain": "",
        },
    },
    "humblefax": {
        "enabled": False,
        "config": {
            "api_key": "",
        },
    },
}

SECRET_FIELDS = {"api_key", "signing_secret", "bot_token"}


# ── Helpers ────────────────────────────────────────────────────────────────────

def _tools_key(tenant_id: str) -> dict:
    return {"pk": f"plat#tenant#{tenant_id}", "sk": "tools#config"}


def _mask(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    if len(value) <= 8:
        return "••••••••"
    return value[:4] + "••••" + value[-4:]


def _mask_config(config: dict) -> dict:
    return {
        k: _mask(v) if k in SECRET_FIELDS else v
        for k, v in config.items()
    }


def _resolve_secret(new_val: Any, existing_val: Any) -> Any:
    if isinstance(new_val, str) and new_val and "••••" not in new_val:
        return new_val
    return existing_val


def _merge_config(new_config: dict, existing_config: dict) -> dict:
    merged = dict(existing_config)
    for k, v in new_config.items():
        if k in SECRET_FIELDS:
            merged[k] = _resolve_secret(v, existing_config.get(k))
        else:
            merged[k] = v
    return merged


def _to_dynamo(value: Any) -> Any:
    """boto3 rejects Python floats — DynamoDB numbers must be Decimal."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamo(v) for v in value]
    return value


def _get_tools(tenant_id: str) -> dict:
    resp = get_table().get_item(Key=_tools_key(tenant_id))
    return resp.get("Item", {})


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("")
def get_tools(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Return tools config with secrets masked."""
    tid = resolve_tenant_id(user, tenant_id)
    if not get_tenant(tid):
        raise HTTPException(404, "Tenant not found")

    item = _get_tools(tid)

    # Merge stored config over defaults so all tool keys always present
    result = {}
    for tool_key, defaults in DEFAULT_TOOLS.items():
        stored = item.get(tool_key, {})
        merged_config = {**defaults["config"], **stored.get("config", {})}
        result[tool_key] = {
            "enabled": stored.get("enabled", defaults["enabled"]),
            "config":  _mask_config(merged_config),
        }

    return {"tenant_id": tid, "tools": result}


@router.put("")
def update_tools(
    body: ToolsConfig,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Partially update tools config. Only fields included in the body are touched."""
    tid = resolve_tenant_id(user, tenant_id)
    if not get_tenant(tid):
        raise HTTPException(404, "Tenant not found")

    existing = _get_tools(tid)
    updates = body.model_dump(exclude_none=True)

    new_item: dict = {
        **_tools_key(tid),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": user.get("sub", ""),
    }

    # Carry forward all existing tool configs
    for tool_key in DEFAULT_TOOLS:
        new_item[tool_key] = existing.get(tool_key, {
            "enabled": DEFAULT_TOOLS[tool_key]["enabled"],
            "config":  DEFAULT_TOOLS[tool_key]["config"].copy(),
        })

    # Apply updates from body
    for tool_key, tool_data in updates.items():
        if tool_key not in DEFAULT_TOOLS:
            continue
        existing_tool = new_item.get(tool_key, {})
        new_item[tool_key] = {
            "enabled": tool_data.get("enabled", existing_tool.get("enabled", False)),
            "config": _merge_config(
                tool_data.get("config", {}),
                existing_tool.get("config", {}),
            ),
        }

    get_table().put_item(Item=_to_dynamo(new_item))
    return {"tenant_id": tid, "status": "updated"}
