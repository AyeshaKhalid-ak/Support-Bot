"""
channels_routes.py — Per-tenant input/output channel configuration.

Input channels:  where the bot listens (Slack workspaces + specific channels).
Output channels: where the bot replies (Slack threads, DMs, etc.).

DynamoDB key:
  pk = plat#tenant#{tenant_id}
  sk = channels#config
"""

from datetime import datetime, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from auth import get_current_user, require_cbs_admin, resolve_tenant_id
from db import get_table, get_tenant

router = APIRouter()


# ── Models ─────────────────────────────────────────────────────────────────────

class SlackChannel(BaseModel):
    id: str
    name: str
    purpose: Optional[str] = None


class SlackInputConfig(BaseModel):
    bot_token: Optional[str] = None        # stored masked after first save
    signing_secret: Optional[str] = None   # stored masked after first save
    workspace_name: Optional[str] = None
    team_id: Optional[str] = None
    monitored_channels: List[SlackChannel] = []
    reply_in_thread: bool = True
    history_days: int = 30          # how far back to ingest Slack history (backfill window)


class SlackOutputConfig(BaseModel):
    enabled: bool = False           # must be manually turned on — safe default
    mode: str = "thread"           # "thread" | "channel" | "dm"
    fallback_channel_id: Optional[str] = None
    review_mode: bool = True        # test mode on by default — DM reviewer instead of posting
    reviewer_user_id: Optional[str] = None  # Slack user ID to DM drafts to (e.g. U08XXXXXX)


class ChannelsConfig(BaseModel):
    slack_input: Optional[SlackInputConfig] = None
    slack_output: Optional[SlackOutputConfig] = None
    # Future: email_output, sms_output, teams_input, etc.


# ── Helpers ────────────────────────────────────────────────────────────────────

def _channels_key(tenant_id: str) -> dict:
    return {"pk": f"plat#tenant#{tenant_id}", "sk": "channels#config"}


def _mask(value: Optional[str]) -> Optional[str]:
    """Return a masked version for display — never expose full secrets via API."""
    if not value:
        return None
    if len(value) <= 8:
        return "••••••••"
    return value[:4] + "••••" + value[-4:]


def _get_channels(tenant_id: str) -> dict:
    resp = get_table().get_item(Key=_channels_key(tenant_id))
    return resp.get("Item", {})


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("")
def get_channels(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Return current channels config (secrets masked)."""
    tid = resolve_tenant_id(user, tenant_id)
    if not get_tenant(tid):
        raise HTTPException(404, "Tenant not found")

    item = _get_channels(tid)

    # Pull monitored_channels from top-level tenant config as fallback
    tenant = get_tenant(tid) or {}
    fallback_channels = tenant.get("monitored_channels", [])

    slack_input = item.get("slack_input", {})
    slack_output = item.get("slack_output", {})

    return {
        "tenant_id": tid,
        "slack_input": {
            "bot_token":           _mask(slack_input.get("bot_token")),
            "bot_token_set":       bool(slack_input.get("bot_token")),
            "signing_secret":      _mask(slack_input.get("signing_secret")),
            "signing_secret_set":  bool(slack_input.get("signing_secret")),
            "workspace_name":      slack_input.get("workspace_name"),
            "team_id":             slack_input.get("team_id"),
            "monitored_channels":  slack_input.get("monitored_channels", fallback_channels),
            "reply_in_thread":     slack_input.get("reply_in_thread", True),
            "history_days":        int(slack_input.get("history_days", 30)),
        },
        "slack_output": {
            "enabled":             slack_output.get("enabled", False),
            "mode":                slack_output.get("mode", "thread"),
            "fallback_channel_id": slack_output.get("fallback_channel_id"),
            "review_mode":         slack_output.get("review_mode", True),
            "reviewer_user_id":    slack_output.get("reviewer_user_id"),
        },
    }


@router.put("")
def update_channels(
    body: ChannelsConfig,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Save channels config. Secrets: if caller sends a non-masked value, store it; otherwise preserve existing."""
    tid = resolve_tenant_id(user, tenant_id)
    if not get_tenant(tid):
        raise HTTPException(404, "Tenant not found")

    existing = _get_channels(tid)

    new_item: dict = {
        **_channels_key(tid),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": user.get("sub", ""),
    }

    def _strip_none(d: dict) -> dict:
        """Recursively remove keys with None values — DynamoDB rejects None."""
        result = {}
        for k, v in d.items():
            if v is None:
                continue
            if isinstance(v, dict):
                result[k] = _strip_none(v)
            elif isinstance(v, list):
                result[k] = [_strip_none(i) if isinstance(i, dict) else i for i in v]
            else:
                result[k] = v
        return result

    if body.slack_input is not None:
        si = body.slack_input.model_dump()
        existing_si = existing.get("slack_input", {})

        # Only overwrite secrets if caller sent a real (unmasked) value
        def _resolve_secret(new_val: Optional[str], existing_val: Optional[str]) -> Optional[str]:
            if new_val and "••••" not in new_val:
                return new_val
            return existing_val

        si["bot_token"]      = _resolve_secret(si.get("bot_token"), existing_si.get("bot_token"))
        si["signing_secret"] = _resolve_secret(si.get("signing_secret"), existing_si.get("signing_secret"))
        new_item["slack_input"] = _strip_none(si)

    if body.slack_output is not None:
        new_item["slack_output"] = _strip_none(body.slack_output.model_dump())

    get_table().put_item(Item=new_item)

    return {"tenant_id": tid, "status": "updated"}


@router.post("/channels")
def add_channel(
    channel: SlackChannel,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Add a single Slack channel to the monitored list."""
    tid = resolve_tenant_id(user, tenant_id)
    existing = _get_channels(tid)
    si = existing.get("slack_input", {})
    channels = si.get("monitored_channels", [])

    # Deduplicate by channel id
    if any(ch.get("id") == channel.id for ch in channels):
        raise HTTPException(409, f"Channel {channel.id} already monitored")

    channels.append(channel.model_dump())
    si["monitored_channels"] = channels
    existing["slack_input"] = si
    existing.update(_channels_key(tid))
    existing["updated_at"] = datetime.now(timezone.utc).isoformat()

    get_table().put_item(Item=existing)
    return {"status": "added", "channel": channel.model_dump()}


@router.delete("/channels/{channel_id}")
def remove_channel(
    channel_id: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Remove a Slack channel from the monitored list."""
    tid = resolve_tenant_id(user, tenant_id)
    existing = _get_channels(tid)
    si = existing.get("slack_input", {})
    channels = si.get("monitored_channels", [])
    before = len(channels)
    channels = [ch for ch in channels if ch.get("id") != channel_id]

    if len(channels) == before:
        raise HTTPException(404, f"Channel {channel_id} not found")

    si["monitored_channels"] = channels
    existing["slack_input"] = si
    existing.update(_channels_key(tid))
    existing["updated_at"] = datetime.now(timezone.utc).isoformat()

    get_table().put_item(Item=existing)
    return {"status": "removed", "channel_id": channel_id}
