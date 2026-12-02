"""
pipeline/router.py — the decision tree as pure, unit-testable Python.

route() takes everything already known (classification, match result,
retrieval, task state) and returns a RouteDecision. It performs NO I/O
and calls NO LLM — every branch is inspectable and testable.

Tree (Asaar_V2_Spec.docx §5.1):
  noise            → NOISE (stop)
  repeated + documented context → REPEAT_ANSWER (reply from docs/history)
  issue: task completed        → TASK_COMPLETED (explain fix, queue suggestion)
  issue: task open             → TASK_STATUS (status reply)
  issue: no task               → NEW_ISSUE (reply + task draft; suggestion later)
  request_change               → FEATURE_REQUEST (task + acknowledgement)
  ask_question                 → QUESTION (answer from guides/history/tasks)
  status_check                 → STATUS_UPDATE (ClickUp status reply)
Weak retrieval + nothing verifiable → ESCALATE instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

CONFIDENCE_FLOOR = 0.45          # below this, guide context is not trusted
CLOSED_STATUSES = {"closed", "complete", "completed", "done", "closed/implemented", "resolved"}


@dataclass
class RouteDecision:
    branch: str                          # see constants below
    needs_reply: bool = True
    needs_task_draft: bool = False
    queue_suggestion: bool = False       # guide suggestion AFTER resolution only
    escalate: bool = False
    reason: str = ""
    context_hint: str = ""               # steering line for the drafter prompt


NOISE = "noise"
REPEAT_ANSWER = "repeat_answer"
TASK_COMPLETED = "task_completed"
TASK_STATUS = "task_status"
NEW_ISSUE = "new_issue"
FEATURE_REQUEST = "feature_request"
QUESTION = "question"
STATUS_UPDATE = "status_update"
ESCALATE = "escalate"


def _task_is_closed(task: Optional[dict]) -> bool:
    if not task:
        return False
    if task.get("date_closed"):
        return True
    return str(task.get("status", "")).lower() in CLOSED_STATUSES


def route(intent: str,
          is_repeat: bool,
          confidence: float,
          task: Optional[dict],
          documented: bool = False) -> RouteDecision:
    """Pure decision function. All inputs already computed upstream."""

    if intent == "noise":
        return RouteDecision(NOISE, needs_reply=False, reason="noise gate/classifier")

    has_docs = confidence >= CONFIDENCE_FLOOR

    # ── Issues (and repeats of issues) ────────────────────────────────────────
    if intent == "report_issue":
        if is_repeat and has_docs:
            return RouteDecision(
                REPEAT_ANSWER,
                reason="repeated issue with documented resolution",
                context_hint="This exact issue has occurred before. Answer from the documented resolution.",
            )
        # no usable documentation → decide off the ClickUp task state
        if _task_is_closed(task):
            return RouteDecision(
                TASK_COMPLETED,
                queue_suggestion=not documented,
                reason="linked task completed; explain fix" + ("" if documented else " + queue guide suggestion"),
                context_hint="The linked task was completed. Explain how it was resolved / how it works now.",
            )
        if task:  # open task
            return RouteDecision(
                TASK_STATUS,
                reason="linked task open; report status",
                context_hint="A task for this issue is already open. Report its current status and assignee.",
            )
        return RouteDecision(
            NEW_ISSUE,
            needs_task_draft=True,
            reason="new issue; acknowledge + draft task (guide suggestion only after resolution)",
            context_hint="This is a newly reported issue with no existing task. Acknowledge it, state that a ticket is being created, and give any safe immediate next steps.",
        )

    # ── Feature / change requests ────────────────────────────────────────────
    if intent == "request_change":
        if task:
            return RouteDecision(
                TASK_STATUS,
                reason="change request already tracked; report status",
                context_hint="This request is already tracked. Report the task's current status.",
            )
        return RouteDecision(
            FEATURE_REQUEST,
            needs_task_draft=True,
            reason="new feature request; task + acknowledgement",
            context_hint="This is a feature/process-change request. Acknowledge it and state that it has been logged for review.",
        )

    # ── Status checks ────────────────────────────────────────────────────────
    if intent == "status_check":
        if task:
            return RouteDecision(
                STATUS_UPDATE,
                reason="status check with linked task",
                context_hint="The user is asking for a status update. Report the task's status, assignee and last activity plainly.",
            )
        if is_repeat or has_docs:
            return RouteDecision(
                STATUS_UPDATE,
                reason="status check; answer from cluster/guide history",
                context_hint="No tracked task found. Summarise what is known about this topic's current state from history.",
            )
        return RouteDecision(
            ESCALATE, escalate=True,
            reason="status check with nothing to report against",
        )

    # ── Questions (default) ──────────────────────────────────────────────────
    if has_docs or is_repeat or task:
        return RouteDecision(
            QUESTION,
            reason="question with usable sources",
            context_hint="Answer the question directly from the provided guide/history context. Cite the source.",
        )
    return RouteDecision(
        ESCALATE, escalate=True,
        reason="question with no verifiable source — escalate instead of guessing",
    )
