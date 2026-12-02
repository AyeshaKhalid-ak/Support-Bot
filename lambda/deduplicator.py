"""
deduplicator.py — Prevent duplicate ClickUp task creation.

Before the bot creates a new task, it checks whether a sufficiently
similar task already exists in ClickUp. Uses two strategies:

  1. Keyword search via ClickUp API (fast, free)
  2. Token overlap similarity (no embedding cost)

If similarity >= DUPLICATE_THRESHOLD, the bot replies with the existing
task URL instead of creating a new one.

Threshold tuning:
  - 0.75+ = likely duplicate (same issue, different wording)
  - 0.50–0.74 = possible duplicate (surface to user to decide)
  - < 0.50 = new issue (create task)
"""

import logging
import os
import re
from typing import Optional

import requests

logger = logging.getLogger(__name__)

CLICKUP_API_KEY = None  # Loaded lazily from Secrets Manager
# IMPORTANT: CLICKUP_WORKSPACE_ID must be the TEAM ID (4636300), NOT the space ID.
# The /api/v2/team/{id}/task endpoint uses the team ID.
CLICKUP_WORKSPACE_ID = os.environ.get("CLICKUP_WORKSPACE_ID", "4636300")
DUPLICATE_THRESHOLD = 0.75
POSSIBLE_DUPLICATE_THRESHOLD = 0.50

# Support list IDs to scope deduplication search (comma-separated).
# Falls back to empty list → search across whole workspace (slower but complete).
_support_list_ids_raw = os.environ.get("CLICKUP_SUPPORT_LIST_IDS", "")
SUPPORT_LIST_IDS = [lid.strip() for lid in _support_list_ids_raw.split(",") if lid.strip()]


def _get_api_key() -> str:
    global CLICKUP_API_KEY
    if CLICKUP_API_KEY:
        return CLICKUP_API_KEY
    try:
        import boto3
        import json
        client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION", "us-east-1"))
        secret = client.get_secret_value(SecretId="asaar/prod/clickup")
        CLICKUP_API_KEY = json.loads(secret["SecretString"])["api_key"]
        return CLICKUP_API_KEY
    except Exception as e:
        logger.error(f"Failed to load ClickUp API key: {e}")
        raise


def _normalize(text: str) -> set:
    """Lowercase, strip punctuation, split into tokens."""
    text = text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    stopwords = {"the", "a", "an", "is", "it", "in", "on", "at", "to", "for",
                 "of", "and", "or", "but", "not", "with", "this", "that", "we",
                 "i", "my", "our", "can", "t", "s", "be", "are", "was", "were"}
    tokens = {w for w in text.split() if w not in stopwords and len(w) > 2}
    return tokens


def _token_overlap_similarity(a: str, b: str) -> float:
    """
    Jaccard similarity between token sets of two strings.
    Fast, no API calls, good enough for deduplication.
    """
    set_a = _normalize(a)
    set_b = _normalize(b)
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def _search_clickup(query: str) -> list:
    """
    Search ClickUp workspace for tasks matching the query.
    Returns list of {"id", "name", "status", "url"} dicts.
    """
    try:
        api_key = _get_api_key()
        headers = {"Authorization": api_key, "Content-Type": "application/json"}

        # Use ClickUp search endpoint
        url = f"https://api.clickup.com/api/v2/team/{CLICKUP_WORKSPACE_ID}/task"
        params = {
            "query": query[:100],  # ClickUp search query
            "subtasks": True,
            "include_closed": True,
            "page": 0,
        }
        response = requests.get(url, headers=headers, params=params, timeout=8)
        response.raise_for_status()

        tasks = response.json().get("tasks", [])
        return [
            {
                "id": t.get("id"),
                "name": t.get("name", ""),
                "status": t.get("status", {}).get("status", "unknown"),
                "url": t.get("url", ""),
            }
            for t in tasks[:20]  # cap at 20 results
        ]
    except Exception as e:
        logger.error(f"ClickUp search failed: {e}")
        return []


def check_duplicate(message: str) -> dict:
    """
    Check if a task similar to `message` already exists in ClickUp.

    Returns:
    {
        "is_duplicate": bool,
        "is_possible_duplicate": bool,
        "existing_task": {"id", "name", "status", "url"} | None,
        "similarity_score": float,
        "should_create": bool,   # False if duplicate, True if new
    }
    """
    # Extract first 100 chars as search query (ClickUp search works on keywords)
    search_query = message[:100]
    candidates = _search_clickup(search_query)

    if not candidates:
        return _new_issue_result()

    # Score all candidates
    best_match = None
    best_score = 0.0
    for task in candidates:
        score = _token_overlap_similarity(message, task["name"])
        if score > best_score:
            best_score = score
            best_match = task

    logger.info(f"Deduplication: best match '{best_match['name'] if best_match else None}' score={best_score:.2f}")

    if best_score >= DUPLICATE_THRESHOLD:
        return {
            "is_duplicate": True,
            "is_possible_duplicate": False,
            "existing_task": best_match,
            "similarity_score": best_score,
            "should_create": False,
        }
    elif best_score >= POSSIBLE_DUPLICATE_THRESHOLD:
        return {
            "is_duplicate": False,
            "is_possible_duplicate": True,
            "existing_task": best_match,
            "similarity_score": best_score,
            "should_create": False,  # Ask user to confirm
        }
    else:
        return _new_issue_result()


def format_duplicate_reply(result: dict) -> Optional[str]:
    """
    Build the Slack reply to send when a duplicate is found.
    Returns None if no duplicate.
    """
    if result["is_duplicate"]:
        task = result["existing_task"]
        status_emoji = "✅" if task["status"] in ("complete", "closed", "resolved") else "🔄"
        return (
            f"This looks like it's already tracked in ClickUp:\n"
            f"{status_emoji} *{task['name']}* — Status: `{task['status']}`\n"
            f"<{task['url']}|View task>"
        )
    if result["is_possible_duplicate"]:
        task = result["existing_task"]
        return (
            f"I found a similar existing task (similarity: {result['similarity_score']:.0%}):\n"
            f"• *{task['name']}* — Status: `{task['status']}`\n"
            f"<{task['url']}|View task>\n\n"
            f"Is this the same issue, or is it something new? Reply and I'll create a new task if needed."
        )
    return None


def _new_issue_result() -> dict:
    return {
        "is_duplicate": False,
        "is_possible_duplicate": False,
        "existing_task": None,
        "similarity_score": 0.0,
        "should_create": True,
    }
