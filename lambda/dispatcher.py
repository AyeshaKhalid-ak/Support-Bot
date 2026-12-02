"""
dispatcher.py — Fast Slack Events API receiver.

This is the Lambda that API Gateway points to. Its only job is to:
  1. Validate the Slack signing secret (prevents spoofed events)
  2. Handle the one-time URL verification challenge
  3. Push the raw event onto SQS for async processing
  4. Return HTTP 200 to Slack within ~200ms

Why the split? Slack requires a response within 3 seconds or it retries.
The actual processing pipeline (embedding, Claude API, ClickUp, pgvector)
easily takes 5–15 seconds. Without this split, Slack retries flood the
queue and the bot double-processes every message.

The processor Lambda (handler.py) is triggered by SQS and has no time limit.

Environment variables required:
  SQS_QUEUE_URL         — URL of the asaar-events SQS queue
  AWS_REGION            — us-east-1
  SLACK_SIGNING_SECRET is loaded from Secrets Manager (asaar/prod/slack)
"""

import hashlib
import hmac
import json
import logging
import os
import time

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
SQS_QUEUE_URL = os.environ.get("SQS_QUEUE_URL", "")

_signing_secret: str | None = None


# ── Secrets ───────────────────────────────────────────────────────────────────

def _get_signing_secret() -> str:
    global _signing_secret
    if _signing_secret:
        return _signing_secret
    client = boto3.client("secretsmanager", region_name=AWS_REGION)
    secret = client.get_secret_value(SecretId="asaar/prod/slack")
    _signing_secret = json.loads(secret["SecretString"])["signing_secret"]
    return _signing_secret


# ── Slack signature verification ──────────────────────────────────────────────

def _verify_slack_signature(headers: dict, body: str) -> bool:
    """
    HMAC-SHA256 signature check per Slack docs.
    Rejects requests older than 5 minutes to prevent replay attacks.
    https://api.slack.com/authentication/verifying-requests-from-slack
    """
    try:
        signing_secret = _get_signing_secret()
        timestamp = headers.get("X-Slack-Request-Timestamp", "")
        slack_signature = headers.get("X-Slack-Signature", "")

        if not timestamp or not slack_signature:
            logger.warning("Missing Slack signature headers")
            return False

        if abs(time.time() - int(timestamp)) > 300:
            logger.warning("Slack request timestamp too old — possible replay attack")
            return False

        sig_basestring = f"v0:{timestamp}:{body}"
        computed = "v0=" + hmac.new(
            signing_secret.encode("utf-8"),
            sig_basestring.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        return hmac.compare_digest(computed, slack_signature)
    except Exception as e:
        logger.error(f"Signature verification error: {e}")
        return False


# ── SQS enqueue ───────────────────────────────────────────────────────────────

def _enqueue(slack_body: dict) -> bool:
    """Push the Slack event to SQS for async processing."""
    if not SQS_QUEUE_URL:
        logger.error("SQS_QUEUE_URL not set — cannot enqueue event")
        return False
    try:
        sqs = boto3.client("sqs", region_name=AWS_REGION)
        sqs.send_message(
            QueueUrl=SQS_QUEUE_URL,
            MessageBody=json.dumps({
                "slack_event": slack_body,
                "received_at": time.time(),
            }),
            # Use event type as deduplication group for FIFO queues
            # (ignored for standard queues, harmless to include)
            MessageAttributes={
                "event_type": {
                    "StringValue": slack_body.get("event", {}).get("type", "unknown"),
                    "DataType": "String",
                }
            },
        )
        return True
    except Exception as e:
        logger.error(f"SQS enqueue failed: {e}")
        return False


# ── Lambda handler ─────────────────────────────────────────────────────────────

def lambda_handler(event: dict, context) -> dict:
    """
    API Gateway → this Lambda → SQS → handler.py (processor).
    Must return within ~200ms. Does NO business logic.
    """
    body_str = event.get("body", "") or ""
    headers = {k: v for k, v in (event.get("headers") or {}).items()}

    # Parse body — needed for URL verification and SQS payload
    try:
        body = json.loads(body_str) if body_str else {}
    except json.JSONDecodeError:
        logger.warning("Received non-JSON body from Slack")
        return _response(400, {"error": "Invalid JSON"})

    # ── URL verification (one-time Slack app setup) ───────────────────────────
    # Slack sends this when you first configure the Events API webhook URL.
    # Must echo back the challenge value. Does NOT require signature check.
    if body.get("type") == "url_verification":
        logger.info("Responding to Slack URL verification challenge")
        return _response(200, {"challenge": body.get("challenge")})

    # ── Signature verification ────────────────────────────────────────────────
    if not _verify_slack_signature(headers, body_str):
        logger.warning("Invalid Slack signature — rejecting request")
        return _response(401, {"error": "Invalid signature"})

    # ── Skip non-event payloads (e.g. Slack retry headers) ───────────────────
    if body.get("type") != "event_callback":
        return _response(200, {"ok": True})

    # ── Enqueue to SQS ────────────────────────────────────────────────────────
    enqueued = _enqueue(body)
    if not enqueued:
        # Log but still return 200 — we don't want Slack to retry and flood us.
        # The message is effectively dropped; audit will show the gap.
        logger.error("Failed to enqueue Slack event — event dropped")

    # Always return 200 immediately. Processing happens asynchronously.
    return _response(200, {"ok": True})


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
