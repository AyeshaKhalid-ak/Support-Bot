"""
models.py — Pydantic request/response schemas for the platform API.
"""

from typing import List, Optional
from pydantic import BaseModel


# ── Auth ──────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


# ── Tenants ───────────────────────────────────────────────────────────────────

class ChannelConfig(BaseModel):
    id: str    # Slack channel ID, e.g. C095S3QUDM1
    name: str  # Human name, e.g. cbs-team


class CreateTenantRequest(BaseModel):
    tenant_id: str              # URL-safe slug, e.g. asaar-medical
    name: str                   # Display name, e.g. Asaar Medical LLC
    slack_secret_name: str      # AWS Secrets Manager key, e.g. asaar/prod/slack
    clickup_secret_name: str    # AWS Secrets Manager key, e.g. asaar/prod/clickup
    clickup_space_id: str       # ClickUp space ID, e.g. 90182186617
    monitored_channels: List[ChannelConfig]


class TenantSummary(BaseModel):
    tenant_id: str
    name: str
    bot_enabled: bool
    created_at: Optional[str] = None


# ── Bot ───────────────────────────────────────────────────────────────────────

class BotToggleRequest(BaseModel):
    enabled: bool


# ── Cluster / Operations ───────────────────────────────────────────────────

class ClusterResolveRequest(BaseModel):
    reason: Optional[str] = None


class PresenceHeartbeat(BaseModel):
    cluster_id: str


# ── Slack Triage ───────────────────────────────────────────────────────────

class TagPatchRequest(BaseModel):
    tag: str  # issue | update_request | process_blocker | question | noise


class DraftReplyRequest(BaseModel):
    cluster_id: str
    message_id: Optional[str] = None


class SendReplyRequest(BaseModel):
    channel_id: str
    thread_ts: str
    text: str
    cluster_id: str


# ── ClickUp Drafts ─────────────────────────────────────────────────────────

class CreateDraftTaskRequest(BaseModel):
    title: str
    description: str
    priority: str = "normal"
    cluster_id: str
    source_slack_ids: List[str] = []


class UpdateDraftTaskRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    assignee: Optional[str] = None


# ── Guides ─────────────────────────────────────────────────────────────────

class GuideUpdateRequest(BaseModel):
    content: str


class SuggestionActionRequest(BaseModel):
    action: str  # "add" | "dismiss"
    cluster_id: Optional[str] = None
