"""
error_handler.py — Graceful degradation for all external calls.

Every external dependency (Claude API, Voyage AI, ClickUp, pgvector, Slack)
has a failure mode. This module wraps them all so the bot degrades gracefully
instead of crashing or timing out silently.

Degradation hierarchy:
  RAG fails         → escalate to Arham (don't guess)
  ClickUp fails     → log the failure, skip task creation, tell user
  Voyage AI fails   → fall back to keyword search in qa_pairs table
  Claude API fails  → return a canned "I'm having trouble, please contact Arham" message
  Slack post fails  → log to DynamoDB only (can't reply)
"""

import functools
import logging
import time
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

# ── Sentinel for "this call failed" ──────────────────────────────────────────

class ServiceUnavailable(Exception):
    """Raised when a downstream service is unavailable after retries."""
    def __init__(self, service: str, original: Exception):
        self.service = service
        self.original = original
        super().__init__(f"{service} unavailable: {original}")


# ── Retry decorator ───────────────────────────────────────────────────────────

def with_retry(max_attempts: int = 3, backoff_seconds: float = 1.0, exceptions: tuple = (Exception,)):
    """
    Retry a function up to max_attempts times with exponential backoff.
    Only retries on the specified exception types.
    """
    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_attempts):
                try:
                    return fn(*args, **kwargs)
                except exceptions as e:
                    last_exc = e
                    if attempt < max_attempts - 1:
                        wait = backoff_seconds * (2 ** attempt)
                        logger.warning(f"{fn.__name__} attempt {attempt+1} failed: {e}. Retrying in {wait}s")
                        time.sleep(wait)
                    else:
                        logger.error(f"{fn.__name__} failed after {max_attempts} attempts: {e}")
            raise last_exc
        return wrapper  # type: ignore
    return decorator


# ── Service-specific wrappers ─────────────────────────────────────────────────

def safe_rag_search(rag_fn: Callable, query: str, fallback_fn: Optional[Callable] = None) -> dict:
    """
    Call rag_fn(query). On failure:
      - Try fallback_fn(query) if provided (e.g., keyword search).
      - If both fail, return a sentinel that triggers escalation.
    """
    try:
        return rag_fn(query)
    except Exception as e:
        logger.error(f"RAG search failed: {e}")
        if fallback_fn:
            try:
                logger.info("RAG failed — attempting keyword fallback")
                return fallback_fn(query)
            except Exception as fallback_e:
                logger.error(f"RAG keyword fallback also failed: {fallback_e}")
        return {"results": [], "failed": True, "reason": str(e)}


def safe_clickup_call(clickup_fn: Callable, *args, **kwargs) -> dict:
    """
    Call a ClickUp API function. On failure, return a sentinel dict
    so the bot can continue and inform the user instead of crashing.
    """
    try:
        return clickup_fn(*args, **kwargs)
    except Exception as e:
        logger.error(f"ClickUp API call failed ({clickup_fn.__name__}): {e}")
        return {"failed": True, "reason": str(e)}


def safe_claude_call(claude_fn: Callable, *args, **kwargs) -> dict:
    """
    Call Claude API. On failure, return a canned fallback response
    so the user gets a reply even if Claude is down.
    """
    try:
        return claude_fn(*args, **kwargs)
    except Exception as e:
        logger.error(f"Claude API call failed: {e}")
        return {
            "failed": True,
            "fallback_message": (
                "I'm having trouble processing your request right now. "
                "Please contact <@muhammad.arham> directly or try again in a moment."
            ),
            "reason": str(e)
        }


def safe_slack_post(slack_fn: Callable, *args, **kwargs) -> bool:
    """
    Post to Slack. Returns True on success, False on failure.
    Failure is logged but does not raise — the interaction is
    already recorded in DynamoDB audit_log.
    """
    try:
        slack_fn(*args, **kwargs)
        return True
    except Exception as e:
        logger.error(f"Slack post failed: {e}")
        return False


def safe_db_write(db_fn: Callable, *args, **kwargs) -> bool:
    """
    Write to DynamoDB. Never raises — audit failures should not
    affect the user-facing response.
    """
    try:
        db_fn(*args, **kwargs)
        return True
    except Exception as e:
        logger.error(f"DynamoDB write failed: {e}")
        return False


# ── Aurora cold-start guard ───────────────────────────────────────────────────

def with_aurora_timeout(pg_fn: Callable, timeout_seconds: int = 25, *args, **kwargs):
    """
    Aurora Serverless v2 can take 10–30s to resume from auto-pause.
    This wrapper gives it a generous timeout and falls back to escalation
    rather than returning a Lambda timeout error.

    NOTE: Use keepalive Lambda (scheduled every 4min during business hours)
    to prevent cold starts in practice. This is the last-resort fallback.
    """
    import signal

    def _timeout_handler(signum, frame):
        raise TimeoutError("Aurora did not respond within timeout window")

    signal.signal(signal.SIGALRM, _timeout_handler)
    signal.alarm(timeout_seconds)
    try:
        result = pg_fn(*args, **kwargs)
        signal.alarm(0)
        return result
    except TimeoutError as e:
        logger.error(f"Aurora cold-start timeout after {timeout_seconds}s")
        return {"results": [], "failed": True, "reason": "Database cold start — try again in 30 seconds"}
    finally:
        signal.alarm(0)


# ── Degradation response strings ──────────────────────────────────────────────

DEGRADATION_MESSAGES = {
    "rag_unavailable": (
        "My knowledge base is temporarily unavailable. "
        "I'm flagging this to <@muhammad.arham> who can help directly."
    ),
    "clickup_unavailable": (
        "I wasn't able to create a ClickUp task right now (API issue). "
        "I've logged this — please create the task manually or try again shortly."
    ),
    "claude_unavailable": (
        "I'm having trouble generating a response right now. "
        "Please contact <@muhammad.arham> directly."
    ),
    "aurora_cold_start": (
        "My knowledge base is waking up from sleep (takes ~20 seconds). "
        "Please ask again in a moment."
    ),
    "generic": (
        "Something went wrong on my end. "
        "I've logged the error — <@muhammad.arham> will be notified."
    ),
}
