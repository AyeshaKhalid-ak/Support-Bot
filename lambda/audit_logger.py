"""
audit_logger.py — Immutable audit trail for every bot interaction.

Every message the bot processes — whether it answers, escalates, creates a
task, or is classified as noise — gets a record in DynamoDB audit_log.

DynamoDB key structure:
  pk: "audit#<channel_id>#<date>"   (partition key — enables date-range queries)
  sk: "<timestamp>#<thread_ts>"     (sort key — unique per interaction)

Querying by channel + date range:
  pk = "audit#C123ABC#2026-06"    → all interactions in channel C123ABC in June 2026
  pk = "audit#C123ABC#2026-06-09" → all interactions on a specific day
"""

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

TABLE_NAME = os.environ.get("DYNAMODB_TABLE", "asaar-agent-logs")
AUDIT_LOG_RETENTION_DAYS = 365

_dynamodb = None


def _get_table():
    global _dynamodb
    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    return _dynamodb.Table(TABLE_NAME)


def log_interaction(
    channel_id: str,
    thread_ts: str,
    user_id: str,
    message: str,
    intent: str,
    intent_confidence: float,
    tools_called: list,
    rag_confidence: Optional[float],
    response_preview: str,
    escalated: bool,
    session_id: Optional[str] = None,
    clickup_task_id: Optional[str] = None,
    error: Optional[str] = None,
    feedback: Optional[str] = None,     # "thumbsup" | "thumbsdown" | None
) -> str:
    """
    Write one interaction record to DynamoDB audit_log.
    Returns the interaction_id for use in feedback tracking.
    Never raises — audit failures must not affect the user-facing response.
    """
    now = datetime.now(timezone.utc)
    date_str = now.strftime("%Y-%m-%d")
    timestamp = str(int(now.timestamp() * 1000))  # ms precision
    interaction_id = str(uuid.uuid4())

    item = {
        # Keys
        "pk": f"audit#{channel_id}#{date_str}",
        "sk": f"{timestamp}#{thread_ts}",
        "interaction_id": interaction_id,

        # Identity
        "channel_id": channel_id,
        "thread_ts": thread_ts,
        "user_id": user_id,
        "session_id": session_id or thread_ts,

        # Message
        "message_preview": message[:200],           # First 200 chars — not storing full raw message
        "message_length": len(message),

        # Classification
        "intent": intent,
        "intent_confidence": str(round(intent_confidence, 4)),

        # Processing
        "tools_called": tools_called,
        "rag_confidence": str(round(rag_confidence, 4)) if rag_confidence is not None else None,
        "escalated": escalated,

        # Output
        "response_preview": response_preview[:300] if response_preview else None,
        "clickup_task_id": clickup_task_id,
        "error": error,
        "feedback": feedback,

        # Timestamps
        "timestamp_iso": now.isoformat(),
        "ttl": int(time.time()) + (AUDIT_LOG_RETENTION_DAYS * 86400),
    }

    # Remove None values (DynamoDB doesn't accept None)
    item = {k: v for k, v in item.items() if v is not None}

    try:
        table = _get_table()
        table.put_item(Item=item)
        logger.info(f"Audit logged: {interaction_id} intent={intent} escalated={escalated}")
        return interaction_id
    except ClientError as e:
        logger.error(f"Audit log write failed: {e}")
        return interaction_id  # Return ID anyway so feedback tracking still has a reference


def update_feedback(interaction_id: str, channel_id: str, date_str: str, feedback: str) -> bool:
    """
    Update an existing audit record with 👍/👎 feedback.
    Called by the feedback Lambda when a reaction is added to a bot message.

    feedback: "thumbsup" | "thumbsdown"
    """
    try:
        table = _get_table()
        # We need to find the item by interaction_id — use a GSI in production,
        # or accept a slight inefficiency by querying by channel+date and scanning.
        # For now: caller must pass channel_id + date_str to make the pk.
        response = table.query(
            KeyConditionExpression="pk = :pk",
            FilterExpression="interaction_id = :iid",
            ExpressionAttributeValues={
                ":pk": f"audit#{channel_id}#{date_str}",
                ":iid": interaction_id,
            }
        )
        items = response.get("Items", [])
        if not items:
            logger.warning(f"No audit record found for interaction_id {interaction_id}")
            return False

        item = items[0]
        table.update_item(
            Key={"pk": item["pk"], "sk": item["sk"]},
            UpdateExpression="SET feedback = :feedback, feedback_at = :ts",
            ExpressionAttributeValues={
                ":feedback": feedback,
                ":ts": datetime.now(timezone.utc).isoformat(),
            }
        )
        logger.info(f"Feedback updated: {interaction_id} → {feedback}")
        return True

    except ClientError as e:
        logger.error(f"Failed to update feedback for {interaction_id}: {e}")
        return False


def log_error(channel_id: str, thread_ts: str, error: str, context: Optional[dict] = None) -> None:
    """
    Log a standalone error (no user-facing interaction — e.g., ingestion failures).
    """
    now = datetime.now(timezone.utc)
    item = {
        "pk": f"error#{channel_id}#{now.strftime('%Y-%m-%d')}",
        "sk": f"{int(now.timestamp() * 1000)}#{thread_ts}",
        "error": error,
        "context": json.dumps(context) if context else None,
        "timestamp_iso": now.isoformat(),
        "ttl": int(time.time()) + (30 * 86400),  # Errors kept 30 days
    }
    item = {k: v for k, v in item.items() if v is not None}
    try:
        _get_table().put_item(Item=item)
    except ClientError as e:
        logger.error(f"Error log write failed: {e}")
