"""
pipeline/process.py — the orchestrator: one message in, one decision out.

  ingest → noise → classify (LLM 1) → embed+match → route → retrieve
        → draft (LLM 2) → send (test-mode gated)

process() is the single entry point used by handler.py (live) and by
scripts/golden_replay.py (dry-run). Every step is timed; the returned
summary is what gets audited.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

from . import classify as classify_mod
from . import drafter, matcher, noise, pg, retrieve as retrieve_mod, router

logger = logging.getLogger(__name__)


class LLMUnavailable(RuntimeError):
    """No model could classify the message (quota, auth or outage)."""


def _ingest(message_id: str, text: str, channel_id: str, user_id: str,
            slack_ts: str, thread_ts: Optional[str], is_noise: bool) -> None:
    pg.execute(
        """
        INSERT INTO messages (message_id, slack_ts, thread_ts, channel_id,
                              user_id, text, is_noise)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (message_id) DO UPDATE SET is_noise = EXCLUDED.is_noise
        """,
        (message_id, slack_ts, thread_ts, channel_id, user_id, text, is_noise),
    )


def _thread_root_cluster(channel_id: str, thread_ts: Optional[str]) -> Optional[dict]:
    """A reply in a thread inherits its root message's cluster."""
    if not thread_ts:
        return None
    row = pg.query_one(
        """
        SELECT c.cluster_id, c.title, c.summary, c.state, c.documented,
               c.clickup_task_id, c.message_count, 1.0 AS similarity
        FROM messages m JOIN clusters c ON c.cluster_id = m.cluster_id
        WHERE m.channel_id = %s AND m.slack_ts = %s
        LIMIT 1
        """,
        (channel_id, thread_ts),
    )
    return row


def process(message_id: str, text: str, channel_id: str, user_id: str,
            slack_ts: str, thread_ts: Optional[str] = None,
            dry_run: bool = False, require_llm: bool = False) -> dict:
    t0 = time.time()
    summary: dict = {"message_id": message_id, "steps": {}}

    def mark(step):
        summary["steps"][step] = round((time.time() - t0) * 1000)

    # 1-2. ingest + noise gate
    gated = noise.is_noise(text)
    if not dry_run:
        _ingest(message_id, text, channel_id, user_id, slack_ts, thread_ts, gated)
    mark("ingest")
    if gated:
        summary.update(branch="noise", intent="noise", action="stored_only")
        return summary

    # 3. classify (LLM call 1)
    cls = classify_mod.classify(text, user_id)
    summary["classification"] = cls
    if require_llm and cls.get("degraded"):
        # Caller (local poller) prefers to retry later over clustering blind.
        raise LLMUnavailable("classification failed on every model")
    if not dry_run:
        pg.execute(
            "UPDATE messages SET intent = %s, system_tag = %s WHERE message_id = %s",
            (cls["intent"], cls["system_tag"], message_id),
        )
    mark("classify")
    if cls["intent"] == "noise":
        summary.update(branch="noise", intent="noise", action="classified_noise")
        return summary

    # 4. embed + match (deterministic)
    embedding = matcher.embed(text)
    cluster = _thread_root_cluster(channel_id, thread_ts)
    match_action = "thread_inherit" if cluster else None
    if cluster is None:
        cluster = matcher.find_match(embedding, cls["intent"])
        if cluster is not None:
            match_action = "attached"
            if not dry_run:
                matcher.attach(cluster["cluster_id"], message_id, embedding)
        else:
            resolved = matcher.find_recent_resolved_match(embedding, cls["intent"])
            if resolved is not None:
                match_action = "reopened"
                cluster = resolved
                if not dry_run:
                    matcher.reopen(resolved["cluster_id"], message_id)
            else:
                match_action = "created"
                if not dry_run:
                    created = matcher.create_cluster(
                        message_id, text, embedding,
                        cls["intent"], cls["system_tag"], cls["entities"])
                    cluster = pg.query_one(
                        "SELECT cluster_id, title, summary, state, documented, "
                        "clickup_task_id, message_count FROM clusters WHERE cluster_id = %s",
                        (created["cluster_id"],))
    elif not dry_run:
        matcher.attach(cluster["cluster_id"], message_id, embedding)
    is_repeat = match_action in ("attached", "reopened", "thread_inherit")
    summary.update(match=match_action,
                   cluster_id=cluster["cluster_id"] if cluster else None,
                   similarity=float(cluster["similarity"]) if cluster and cluster.get("similarity") is not None else None)
    mark("match")

    # 5-6. retrieve then route
    retrieval = retrieve_mod.retrieve(embedding, text, cluster)
    decision = router.route(
        intent=cls["intent"],
        is_repeat=is_repeat,
        confidence=retrieval["confidence"],
        task=retrieval["task"],
        documented=bool(cluster and cluster.get("documented")),
    )
    summary.update(branch=decision.branch, reason=decision.reason,
                   confidence=round(retrieval["confidence"], 3),
                   escalate=decision.escalate)
    mark("route")

    if not decision.needs_reply:
        summary["action"] = "no_reply"
        return summary

    # 7. draft (LLM call 2)
    d = drafter.draft(decision, text, user_id, retrieval,
                      None if dry_run else (cluster["cluster_id"] if cluster else None))
    summary["model"] = d["model"]
    summary["has_task_draft"] = bool(d["task_draft"])
    summary["source_link"] = d["source_link"]
    mark("draft")

    # 8. send (test-mode gated)
    if d["reply"]:
        from . import sender
        result = sender.send(
            d["reply"], d["source_link"],
            cluster["cluster_id"] if cluster else None,
            message_id, channel_id, thread_ts or slack_ts,
            d["model"], decision.branch, dry_run=dry_run,
        )
        summary["send"] = result
    mark("total")
    summary["reply_preview"] = (d["reply"] or "")[:200]
    return summary
