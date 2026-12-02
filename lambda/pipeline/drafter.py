"""
pipeline/drafter.py — LLM call #2: draft the reply (+ task JSON when needed).

One generation call. The source link is appended BY CODE from retrieval —
never left to the model. If the branch requires verifiable context and none
exists, the router already escalated before we get here.
"""

from __future__ import annotations

import logging
from typing import Optional

from . import llm, pg
from .router import RouteDecision, ESCALATE, NOISE

logger = logging.getLogger(__name__)

ESCALATION_TARGET = "@muhammad.arham"

REPLY_PROMPT = """You are the Asaar Medical support assistant replying in Slack.
{context_hint}

Rules:
- 2-5 sentences, plain text, no markdown headers, no placeholders.
- Be direct and action-oriented; support staff are busy.
- Only state facts present in the context below. Never invent steps.
- Do NOT include any links — a source link is appended automatically.

Message from {user}:
\"\"\"{text}\"\"\"

{task_block}Context (guides / past resolutions):
{context}

Reply:"""

TASK_PROMPT_SUFFIX = """

ALSO return the reply and a ClickUp task draft together as one JSON object with keys:
- "reply": the Slack reply text (rules above)
- "task": {"name": "<short task title>", "description": "<detailed description with context>", "priority": 2 or 3, "tags": ["<tag>"]}
Return ONLY the JSON object."""


def _context_text(snippets: list[dict]) -> str:
    if not snippets:
        return "(no documentation found)"
    return "\n".join(f"- [{s['source']}] {s['text']}" for s in snippets)


def _task_block(task: Optional[dict]) -> str:
    if not task:
        return ""
    closed = "closed" if task.get("date_closed") else str(task.get("status", "unknown"))
    return (f"Linked ClickUp task: \"{task.get('name','')}\" — status: {closed}"
            f"{', assignee: ' + task['assignee'] if task.get('assignee') else ''}\n\n")


def draft(decision: RouteDecision, text: str, user_id: str,
          retrieval: dict, cluster_id: Optional[str]) -> dict:
    """
    Returns {reply, task_draft, source_link, model, escalated}.
    Persists draft_reply / draft_task_json on the cluster row.
    """
    if decision.branch in (NOISE,):
        return {"reply": None, "task_draft": None, "source_link": None,
                "model": "none", "escalated": False}

    if decision.branch == ESCALATE:
        reply = (f"I couldn't find a verified answer for this in our guides or history, "
                 f"so I'm flagging it to {ESCALATION_TARGET} to make sure you get the right information.")
        _persist(cluster_id, reply, None)
        return {"reply": reply, "task_draft": None, "source_link": None,
                "model": "template", "escalated": True}

    prompt = REPLY_PROMPT.format(
        context_hint=decision.context_hint,
        user=user_id or "a staff member",
        text=text[:1500],
        task_block=_task_block(retrieval.get("task")),
        context=_context_text(retrieval.get("snippets", [])),
    )

    task_draft = None
    if decision.needs_task_draft:
        data, model = llm.generate_json(prompt + TASK_PROMPT_SUFFIX,
                                        required_keys=("reply", "task"))
        if data:
            reply = str(data.get("reply", "")).strip()
            task_draft = data.get("task")
        else:
            reply, model = None, "none"
    else:
        reply, model = llm.generate_text(prompt)

    if not reply:
        reply = (f"Thanks for the report — I've logged this and flagged it to "
                 f"{ESCALATION_TARGET} for a proper answer.")
        model = "template-fallback"

    source_link = retrieval.get("best_link")
    if source_link:
        reply = f"{reply}\n\n🔗 Source: {source_link}"

    _persist(cluster_id, reply, task_draft)
    return {"reply": reply, "task_draft": task_draft,
            "source_link": source_link, "model": model, "escalated": False}


def _persist(cluster_id: Optional[str], reply: Optional[str], task_draft) -> None:
    if not cluster_id:
        return
    try:
        pg.execute(
            """
            UPDATE clusters
            SET draft_reply = COALESCE(%s, draft_reply),
                draft_task_json = COALESCE(%s::jsonb, draft_task_json),
                updated_at = NOW()
            WHERE cluster_id = %s
            """,
            (reply, pg.as_jsonb(task_draft) if task_draft else None, cluster_id),
        )
    except Exception as exc:
        logger.warning("draft persist failed for %s: %s", cluster_id, exc)
