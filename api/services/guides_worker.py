"""
guides_worker.py — the "guides agent" as a plain worker (V2 spec §7.2).

Trigger 1 (run_once, every 15 min):
    Clusters that became RESOLVED and are UNDOCUMENTED and have no pending
    suggestion → draft a guide suggestion from:
      - the cluster's actual messages (full thread, not just the summary)
      - the resolution note (how it was actually fixed)
      - the CONTENT of the 3 most relevant existing guide sections
    One LLM call per cluster (rare — this is the quality-critical path).

Trigger 2 (gap_scan, daily):
    Pure SQL recurrence scan — active clusters with message_count >= 5 and
    distinct_users >= 3 that are undocumented get gap_severity bumped so
    they surface in the Operations Hub. Zero tokens.

Suggestions land in guide_suggestions as 'pending'; humans accept/dismiss
in the Guides tab (accept sets clusters.documented = TRUE — wired in P1).
"""

from __future__ import annotations

import json
import logging
import uuid

import db_pg
from services.llm_utils import call_llm

logger = logging.getLogger(__name__)

BATCH_LIMIT = 5  # max suggestions drafted per run (cost guard)


def _relevant_guide_content(cluster: dict) -> str:
    """Top guide chunks by embedding similarity to the cluster (actual content)."""
    try:
        rows = db_pg.query(
            """
            SELECT source_doc, section, chunk_text,
                   1 - (d.embedding <=> c.embedding) AS score
            FROM document_chunks d, clusters c
            WHERE c.cluster_id = %s AND d.embedding IS NOT NULL AND c.embedding IS NOT NULL
            ORDER BY d.embedding <=> c.embedding
            LIMIT 3
            """,
            (cluster["cluster_id"],),
        )
    except Exception as exc:
        logger.warning("guide content lookup failed: %s", exc)
        rows = []
    if not rows:
        return "(no closely related guide content found)"
    return "\n\n".join(
        f"[{r['source_doc']}{' — ' + r['section'] if r.get('section') else ''}]\n{r['chunk_text'][:600]}"
        for r in rows
    )


def _thread_text(cluster_id: str) -> str:
    msgs = db_pg.query(
        """
        SELECT COALESCE(user_name, user_id, 'user') AS who, text
        FROM messages
        WHERE cluster_id = %s AND is_noise = FALSE AND text IS NOT NULL
        ORDER BY slack_ts ASC
        LIMIT 12
        """,
        (cluster_id,),
    )
    return "\n".join(f"- {m['who']}: {m['text'][:300]}" for m in msgs) or "(no messages)"


def draft_suggestion(cluster: dict) -> bool:
    """One LLM call: write the missing documentation from what actually happened."""
    guide_names = [
        r["source_doc"] for r in
        db_pg.query("SELECT DISTINCT source_doc FROM document_chunks ORDER BY source_doc")
    ]
    prompt = f"""You are a documentation writer for Asaar Medical's internal support guides.

A support issue was just RESOLVED but is not covered by any existing guide.
Write the missing documentation so staff can self-serve next time.

Issue title: {cluster['title']}
What was reported (Slack thread):
{_thread_text(cluster['cluster_id'])}

How it was resolved: {cluster.get('resolution_note') or '(see thread)'}

Most related existing guide content (for style and to pick where this belongs):
{_relevant_guide_content(cluster)}

Existing guide files: {', '.join(guide_names) if guide_names else '(none yet)'}

Return ONLY a JSON object with exactly these keys:
{{
  "guide_name": "<existing guide filename to extend, or a new descriptive .md filename>",
  "section_title": "<short heading for the new section>",
  "suggested_text": "<2-5 paragraphs: symptom, cause if known, step-by-step resolution>",
  "summary": "<one sentence: what gap this fills>"
}}"""

    raw = call_llm(prompt)
    if not raw:
        logger.warning("suggestion LLM failed for %s — will retry next run", cluster["cluster_id"])
        return False
    try:
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            s, e = text.find("{"), text.rfind("}")
            data = json.loads(text[s:e + 1])
    except Exception as exc:
        logger.warning("suggestion JSON parse failed for %s: %s", cluster["cluster_id"], exc)
        return False

    db_pg.execute(
        """
        INSERT INTO guide_suggestions
            (suggestion_id, cluster_id, guide_name, section_title,
             suggested_text, summary, source_type, state)
        VALUES (%s, %s, %s, %s, %s, %s, 'resolution', 'pending')
        """,
        (str(uuid.uuid4()), cluster["cluster_id"],
         data.get("guide_name", "general-guide.md"),
         data.get("section_title", cluster["title"]),
         data.get("suggested_text", ""),
         data.get("summary", cluster["title"])),
    )
    logger.info("suggestion drafted for %s → %s", cluster["cluster_id"], data.get("guide_name"))
    return True


def run_once() -> dict:
    """Trigger 1: post-resolution suggestions for undocumented clusters."""
    candidates = db_pg.query(
        """
        SELECT c.cluster_id, c.title, c.summary, c.resolution_note
        FROM clusters c
        WHERE c.state = 'resolved'
          AND c.documented = FALSE
          AND c.resolved_at > NOW() - INTERVAL '7 days'
          AND NOT EXISTS (
              SELECT 1 FROM guide_suggestions g
              WHERE g.cluster_id = c.cluster_id
                AND g.state IN ('pending','active','accepted')
          )
        ORDER BY c.resolved_at DESC
        LIMIT %s
        """,
        (BATCH_LIMIT,),
    )
    drafted = sum(1 for c in candidates if draft_suggestion(c))
    result = {"candidates": len(candidates), "drafted": drafted}
    logger.info("guides_worker run: %s", result)
    return result


def gap_scan() -> dict:
    """Trigger 2 (daily): recurrence-based gap flagging. Pure SQL, no LLM."""
    bumped = db_pg.execute(
        """
        UPDATE clusters
        SET gap_severity = LEAST(1.0, GREATEST(COALESCE(gap_severity, 0.5), 0.75)),
            updated_at = updated_at
        WHERE state = 'active'
          AND documented = FALSE
          AND message_count >= 5
          AND distinct_users >= 3
          AND gap_severity < 0.75
        """
    )
    flagged = db_pg.query_one(
        """
        SELECT COUNT(*) AS n FROM clusters
        WHERE state = 'active' AND documented = FALSE AND gap_severity >= 0.75
        """
    )["n"]
    return {"newly_bumped": bumped, "total_flagged_gaps": flagged}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(run_once())
    print(gap_scan())
