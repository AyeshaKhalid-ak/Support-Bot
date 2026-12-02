"""
feedback/handler.py — Slack reaction listener for 👎 feedback.

Triggered by Slack reaction_added events (separate Lambda from main handler).

When a team member reacts with 👎 (thumbsdown) to a bot reply:
  1. Look up the original interaction in DynamoDB audit_log
  2. Create a ClickUp task: "Bot gave incorrect answer: <question preview>"
  3. Reply in the thread: "Thanks — I've created a task to fix this"
  4. Update the audit record with feedback = "thumbsdown"

For 👍 (thumbsup):
  - Just update the audit record with feedback = "thumbsup" (no ClickUp task)

Requires Slack Events API subscription to:
  - reaction_added

Bot must be in the channel to receive reaction events.
"""

import json
import logging
import os
import urllib.request
from datetime import datetime, timezone

import boto3
import requests

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "asaar-agent-logs")
CLICKUP_WORKSPACE_ID = os.environ.get("CLICKUP_WORKSPACE_ID", "90182186617")
FEEDBACK_LIST_ID = os.environ.get("CU_LIST_FEEDBACK", "")  # ClickUp list for bot feedback tasks
ARHAM_CLICKUP_USER_ID = os.environ.get("ARHAM_CLICKUP_USER_ID", "")

# Reaction names that map to feedback
THUMBSDOWN_REACTIONS = {"thumbsdown", "-1", "thumbs_down"}
THUMBSUP_REACTIONS = {"thumbsup", "+1", "thumbs_up"}

# Only process reactions to the bot's own messages
BOT_USER_ID = os.environ.get("SLACK_BOT_USER_ID", "")

_secrets_cache = {}
_dynamodb = None


def _get_secret(secret_id: str) -> dict:
    if secret_id in _secrets_cache:
        return _secrets_cache[secret_id]
    client = boto3.client("secretsmanager", region_name=AWS_REGION)
    secret = client.get_secret_value(SecretId=secret_id)
    value = json.loads(secret["SecretString"])
    _secrets_cache[secret_id] = value
    return value


def _get_table():
    global _dynamodb
    if _dynamodb is None:
        _dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
    return _dynamodb.Table(DYNAMODB_TABLE)


def _find_interaction(channel_id: str, message_ts: str) -> dict | None:
    """
    Find the audit log record for a specific bot message by scanning
    today's and yesterday's audit records for the channel.
    """
    table = _get_table()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for date_str in [today]:  # Extend to yesterday if needed
        response = table.query(
            KeyConditionExpression="pk = :pk AND begins_with(sk, :ts)",
            ExpressionAttributeValues={
                ":pk": f"audit#{channel_id}#{date_str}",
                ":ts": message_ts.replace(".", ""),  # DynamoDB sk prefix
            },
            Limit=5,
        )
        items = response.get("Items", [])
        if items:
            return items[0]

    # Fallback: scan by thread_ts
    response = table.query(
        KeyConditionExpression="pk = :pk",
        FilterExpression="thread_ts = :ts OR contains(sk, :ts2)",
        ExpressionAttributeValues={
            ":pk": f"audit#{channel_id}#{today}",
            ":ts": message_ts,
            ":ts2": message_ts.split(".")[0],
        },
        Limit=10,
    )
    items = response.get("Items", [])
    return items[0] if items else None


def _create_feedback_task(original_question: str, bot_answer: str, channel_id: str, thread_ts: str) -> dict:
    """Create a ClickUp task for a thumbsdown feedback."""
    headers = {
        "Authorization": _get_secret("asaar/prod/clickup")["api_key"],
        "Content-Type": "application/json",
    }
    question_preview = original_question[:80] + ("..." if len(original_question) > 80 else "")
    list_id = FEEDBACK_LIST_ID or os.environ.get("CU_LIST_UNCATEGORIZED", "")

    payload = {
        "name": f"[Bot Feedback] Incorrect answer: {question_preview}",
        "description": (
            f"**Bot gave an incorrect or unhelpful answer**\n\n"
            f"**Original question:**\n{original_question}\n\n"
            f"**Bot's answer:**\n{bot_answer}\n\n"
            f"**Channel:** <#{channel_id}>\n"
            f"**Thread:** https://craftbentsolutions.slack.com/archives/{channel_id}/p{thread_ts.replace('.', '')}\n\n"
            f"**Action needed:** Review the bot's answer and either:\n"
            f"- Update the relevant guide in S3 to correct the information\n"
            f"- Add a new Q&A pair to the RAG dataset\n"
            f"- Mark as escalation case if guide doesn't cover this"
        ),
        "priority": 2,  # High
        "assignees": [int(ARHAM_CLICKUP_USER_ID)] if ARHAM_CLICKUP_USER_ID else [],
        "tags": ["bot-feedback", "rag-improvement"],
    }

    response = requests.post(
        f"https://api.clickup.com/api/v2/list/{list_id}/task",
        headers=headers, json=payload, timeout=10,
    )
    response.raise_for_status()
    return response.json()


def _post_slack_reply(channel_id: str, thread_ts: str, text: str) -> None:
    """Post a reply in the Slack thread."""
    token = _get_secret("asaar/prod/slack")["bot_token"]
    payload = json.dumps({
        "channel": channel_id, "thread_ts": thread_ts,
        "text": text, "mrkdwn": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=payload,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8):
        pass


def lambda_handler(event: dict, context) -> dict:
    """Process Slack reaction_added events."""
    try:
        body = json.loads(event.get("body", "{}") or "{}")

        # URL verification challenge
        if body.get("type") == "url_verification":
            return {"statusCode": 200, "body": json.dumps({"challenge": body.get("challenge")})}

        slack_event = body.get("event", {})

        if slack_event.get("type") != "reaction_added":
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        reaction = slack_event.get("reaction", "")
        item = slack_event.get("item", {})
        channel_id = item.get("channel", "")
        message_ts = item.get("ts", "")
        reacted_user_id = slack_event.get("user", "")

        # Only process reactions to the bot's messages
        item_user = slack_event.get("item_user", "")
        if BOT_USER_ID and item_user != BOT_USER_ID:
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        logger.info(f"Reaction '{reaction}' from {reacted_user_id} on {channel_id}/{message_ts}")

        # Find the original interaction record
        interaction = _find_interaction(channel_id, message_ts)

        # ── Thumbsdown: create ClickUp task ──────────────────────────────────
        if reaction in THUMBSDOWN_REACTIONS:
            original_question = interaction.get("message_preview", "Unknown question") if interaction else "Unknown question"
            bot_answer = interaction.get("response_preview", "Unknown response") if interaction else "Unknown response"
            thread_ts = interaction.get("thread_ts", message_ts) if interaction else message_ts

            try:
                task = _create_feedback_task(original_question, bot_answer, channel_id, thread_ts)
                task_url = task.get("url", "")
                task_name = task.get("name", "Feedback task")

                _post_slack_reply(
                    channel_id, thread_ts,
                    f"Thanks for the feedback — I've created a task to review and improve this answer:\n"
                    f"<{task_url}|{task_name}>"
                )
                logger.info(f"Created feedback task: {task.get('id')}")
            except Exception as e:
                logger.error(f"Failed to create feedback task: {e}")

            # Update audit record
            if interaction:
                table = _get_table()
                try:
                    table.update_item(
                        Key={"pk": interaction["pk"], "sk": interaction["sk"]},
                        UpdateExpression="SET feedback = :f, feedback_at = :t",
                        ExpressionAttributeValues={
                            ":f": "thumbsdown",
                            ":t": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                except Exception as e:
                    logger.error(f"Failed to update audit record: {e}")

        # ── Thumbsup: just log it ─────────────────────────────────────────────
        elif reaction in THUMBSUP_REACTIONS:
            if interaction:
                table = _get_table()
                try:
                    table.update_item(
                        Key={"pk": interaction["pk"], "sk": interaction["sk"]},
                        UpdateExpression="SET feedback = :f, feedback_at = :t",
                        ExpressionAttributeValues={
                            ":f": "thumbsup",
                            ":t": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    logger.info(f"Logged thumbsup feedback for {message_ts}")
                except Exception as e:
                    logger.error(f"Failed to log thumbsup: {e}")

        return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Unhandled error in feedback handler: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({"ok": True})}
