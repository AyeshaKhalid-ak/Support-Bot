"""
handler.py — SQS-triggered message processor (V2 deterministic pipeline).

Triggered by SQS events enqueued by dispatcher.py. Each SQS record contains
a Slack event body. The V1 agent loops (triage + response) are gone — every
message runs pipeline.process():

  ingest → noise gate → classify (Gemini) → embed+match (pgvector)
        → route (Python tree) → retrieve → draft (Gemini) → send (test-mode)

Environment variables:
  DATABASE_URL            — Postgres (single store)
  GEMINI_API_KEY          — primary LLM
  ANTHROPIC_API_KEY       — fallback LLM
  VOYAGE_API_KEY          — embeddings (EMBEDDING_MODEL, default voyage-3.5)
  SLACK_BOT_TOKEN         — posting (or Secrets Manager asaar/prod/slack)
  SLACK_REPLY_MODE        — 'test' (default) | 'thread' (production)
  SLACK_OUTPUT_CHANNEL    — test-mode target channel
  MONITORED_CHANNELS      — comma-separated channel IDs (empty = all)
  DYNAMODB_TABLE          — kill-switch flag location (legacy, still honoured)
  TENANT_ID               — asaar-medical
"""

import json
import logging
import os
import time

import boto3

import audit_logger
from pipeline import process as pipeline_process

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MONITORED_CHANNELS = set(
    c.strip() for c in os.environ.get("MONITORED_CHANNELS", "").split(",") if c.strip()
)
DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "asaar-agent-logs")

_bot_enabled_cache: dict = {"value": True, "expires_at": 0.0}


def _ensure_slack_token() -> None:
    """Populate SLACK_BOT_TOKEN from Secrets Manager if not already in env."""
    if os.environ.get("SLACK_BOT_TOKEN"):
        return
    try:
        client = boto3.client("secretsmanager",
                              region_name=os.environ.get("AWS_REGION", "us-east-1"))
        secret = client.get_secret_value(SecretId="asaar/prod/slack")
        os.environ["SLACK_BOT_TOKEN"] = json.loads(secret["SecretString"])["bot_token"]
    except Exception as exc:
        logger.warning(f"Could not load Slack token from Secrets Manager: {exc}")


def _is_bot_enabled() -> bool:
    """DynamoDB kill-switch: pk='bot#{TENANT_ID}', sk='enabled'. Fail-open."""
    now = time.time()
    if now < _bot_enabled_cache["expires_at"]:
        return bool(_bot_enabled_cache["value"])
    try:
        ddb = boto3.resource("dynamodb",
                             region_name=os.environ.get("AWS_REGION", "us-east-1"))
        table = ddb.Table(DYNAMODB_TABLE)
        tenant_id = os.environ.get("TENANT_ID", "asaar-medical")
        resp = table.get_item(Key={"pk": f"bot#{tenant_id}", "sk": "enabled"})
        item = resp.get("Item")
        if item is None:
            resp = table.get_item(Key={"pk": "config", "sk": "bot_enabled"})
            item = resp.get("Item")
        enabled = bool(item.get("value", True)) if item else True
        _bot_enabled_cache["value"] = enabled
        _bot_enabled_cache["expires_at"] = now + 30.0
        return enabled
    except Exception as e:
        logger.warning(f"Could not read bot_enabled flag ({e}) — defaulting to enabled")
        return True


def _process_slack_event(slack_body: dict) -> None:
    event_data = slack_body.get("event", {})
    if event_data.get("type", "") != "message":
        return
    if event_data.get("bot_id") or event_data.get("subtype"):
        return

    channel_id = event_data.get("channel", "")
    user_id = event_data.get("user", "")
    message_text = event_data.get("text", "").strip()
    message_ts = event_data.get("ts", "")
    thread_ts = event_data.get("thread_ts")  # None for root messages

    if MONITORED_CHANNELS and channel_id not in MONITORED_CHANNELS:
        return
    if not message_text or len(message_text) < 2:
        return

    logger.info(f"Processing: user={user_id} channel={channel_id} "
                f"text={message_text[:80]!r}")
    _ensure_slack_token()

    message_id = f"{channel_id}:{message_ts}"
    summary = pipeline_process.process(
        message_id=message_id,
        text=message_text,
        channel_id=channel_id,
        user_id=user_id,
        slack_ts=message_ts,
        thread_ts=thread_ts,
    )
    logger.info(
        f"[pipeline] branch={summary.get('branch')} match={summary.get('match')} "
        f"cluster={summary.get('cluster_id')} model={summary.get('model')} "
        f"send={summary.get('send', {}).get('status') if summary.get('send') else 'none'} "
        f"ms={summary.get('steps', {}).get('total')}"
    )

    # Audit (DynamoDB interaction log — unchanged consumer: dashboard FAQ etc.)
    try:
        cls = summary.get("classification", {}) or {}
        audit_logger.log_interaction(
            channel_id=channel_id,
            thread_ts=thread_ts or message_ts,
            user_id=user_id,
            message=message_text,
            intent=cls.get("intent", summary.get("branch", "unknown")),
            intent_confidence=1.0 if not cls.get("degraded") else 0.0,
            tools_called=[summary.get("branch", "")],
            rag_confidence=summary.get("confidence"),
            response_preview=summary.get("reply_preview", ""),
            escalated=bool(summary.get("escalate")),
        )
    except Exception as exc:
        logger.warning(f"audit log failed: {exc}")


def lambda_handler(event: dict, context) -> dict:
    """SQS entry point with partial batch failure reporting."""
    failures = []
    records = event.get("Records", [])

    if not _is_bot_enabled():
        logger.info("Bot disabled via kill-switch — dropping batch silently")
        return {"batchItemFailures": []}

    for record in records:
        try:
            body = json.loads(record.get("body", "{}"))
            slack_event = body.get("slack_event") or body
            _process_slack_event(slack_event)
        except Exception as exc:
            logger.exception(f"Record failed: {exc}")
            failures.append({"itemIdentifier": record.get("messageId", "")})

    return {"batchItemFailures": failures}
