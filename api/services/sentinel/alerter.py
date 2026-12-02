"""
sentinel/alerter.py — Slack alerts for failing checks.

Respects BOTH gates:
  - rule.mode: 'observe' → dashboard only, never posts (first week default)
  - SLACK_REPLY_MODE: 'test' → alert goes to SLACK_OUTPUT_CHANNEL instead of
    DMing the owner (production: DM/mention the owner in the output channel)
"""

from __future__ import annotations

import logging
import os

import requests as http

logger = logging.getLogger(__name__)


def send_alert(rule: dict, failures: list[dict]) -> dict:
    if rule.get("mode") != "alert":
        return {"status": "skipped", "reason": "rule in observe mode"}

    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not token:
        return {"status": "skipped", "reason": "SLACK_BOT_TOKEN not set"}

    test_mode = os.environ.get("SLACK_REPLY_MODE", "test").lower() != "thread"
    channel = os.environ.get("SLACK_OUTPUT_CHANNEL", "C095S3QUDM1")
    owner = rule.get("owner_slack_id") or ""
    mention = f"<@{owner}> " if owner and not test_mode else ""
    prefix = "[SENTINEL TEST MODE] " if test_mode else ""

    lines = "\n".join(
        f"• {f.get('subject_ref', '(no ref)')} — expected: {rule.get('expect_tool')} "
        f"within {rule.get('window_hours')}h" for f in failures[:5]
    )
    more = f"\n…and {len(failures) - 5} more" if len(failures) > 5 else ""
    text = (
        f"{prefix}🚨 {mention}SOP check failed: *{rule.get('name')}*\n"
        f"{rule.get('description') or ''}\n{lines}{more}\n"
        f"_[Connector Sentinel — Asaar Medical Support Bot]_"
    )
    try:
        resp = http.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"},
            json={"channel": channel, "text": text},
            timeout=15,
        )
        data = resp.json()
        if data.get("ok"):
            return {"status": "sent", "channel": channel, "ts": data.get("ts")}
        return {"status": "failed", "reason": data.get("error", "unknown")}
    except Exception as exc:
        logger.error("sentinel alert failed: %s", exc)
        return {"status": "failed", "reason": str(exc)}
