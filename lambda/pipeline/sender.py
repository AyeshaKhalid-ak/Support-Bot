"""
pipeline/sender.py — test-mode-gated auto-send + full reply audit.

SLACK_REPLY_MODE=test    → EVERY reply goes to SLACK_OUTPUT_CHANNEL (flat),
                           prefixed with routing info for review. (default)
SLACK_REPLY_MODE=thread  → production: reply in the original thread.
SLACK_SEND_ENABLED       → must be "true" for anything to be posted (default false:
                           drafts are only logged to `replies` with status draft).

Every attempt (sent or failed) is logged to the replies table.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

import requests

from . import pg

logger = logging.getLogger(__name__)

FOOTER = "\n\n_[AI-generated reply — Asaar Medical Support Bot]_"


def _mode() -> str:
    return "production" if os.environ.get("SLACK_REPLY_MODE", "test").lower() == "thread" else "test"


def send(reply: str, source_link: Optional[str], cluster_id: Optional[str],
         message_id: Optional[str], channel_id: str, thread_ts: Optional[str],
         model_used: str, branch: str, dry_run: bool = False) -> dict:
    mode = _mode()
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    test_channel = os.environ.get("SLACK_OUTPUT_CHANNEL", "C095S3QUDM1")

    if mode == "test":
        target_channel = test_channel
        target_thread = None
        text = f"[{branch}] (would post to <#{channel_id}>)\n{reply}{FOOTER}"
    else:
        target_channel = channel_id
        target_thread = thread_ts
        text = f"{reply}{FOOTER}"

    if dry_run:
        return {"status": "dry_run", "mode": mode, "channel": target_channel}

    # Hard kill switch (S6, read-only phase): nothing is posted to Slack unless
    # SLACK_SEND_ENABLED=true. The draft is still logged to `replies` as 'draft'.
    if os.environ.get("SLACK_SEND_ENABLED", "false").lower() not in ("true", "1", "yes"):
        try:
            pg.execute(
                """
                INSERT INTO replies (cluster_id, message_id, draft_text, source_link,
                                     mode, status, channel_sent, model_used)
                VALUES (%s,%s,%s,%s,%s,'draft',%s,%s)
                """,
                (cluster_id, message_id, reply, source_link, mode, target_channel, model_used),
            )
        except Exception as exc:
            logger.warning("reply audit insert failed: %s", exc)
        return {"status": "held", "mode": mode, "channel": target_channel}

    status, ts_sent = "failed", None
    try:
        if not token:
            raise RuntimeError("SLACK_BOT_TOKEN not set")
        payload: dict = {"channel": target_channel, "text": text}
        if target_thread:
            payload["thread_ts"] = target_thread
        resp = requests.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"},
            json=payload, timeout=15,
        )
        data = resp.json()
        if data.get("ok"):
            status, ts_sent = "sent", data.get("ts")
        else:
            logger.error("slack send failed: %s", data.get("error"))
    except Exception as exc:
        logger.error("slack send exception: %s", exc)

    try:
        pg.execute(
            """
            INSERT INTO replies (cluster_id, message_id, draft_text, source_link,
                                 mode, status, slack_ts_sent, channel_sent, model_used)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (cluster_id, message_id, reply, source_link, mode, status,
             ts_sent, target_channel, model_used),
        )
        if status == "sent" and cluster_id:
            pg.execute(
                """
                UPDATE clusters SET reply_sent = TRUE, reply_ts = %s,
                       reply_channel = %s, updated_at = NOW()
                WHERE cluster_id = %s
                """,
                (ts_sent, target_channel, cluster_id),
            )
    except Exception as exc:
        logger.warning("reply audit insert failed: %s", exc)

    return {"status": status, "mode": mode, "channel": target_channel, "ts": ts_sent}
