"""
pipeline/classify.py — LLM call #1: structured classification.

One small Gemini Flash call returning strict JSON:
  {intent, system_tag, entities}

Replaces both the keyword heuristics (decompose_message) and the
triage agent's classification reasoning.
"""

from __future__ import annotations

import logging

from . import llm

logger = logging.getLogger(__name__)

INTENTS = ("report_issue", "ask_question", "status_check", "request_change", "noise")
SYSTEMS = ("hubspot", "aloware", "humblefax", "docusign", "zapier", "aws", "other")

PROMPT = """You classify internal support messages for Asaar Medical, a company using
HubSpot (CRM), Aloware (dialer/SMS), HumbleFax (fax), DocuSign (contracts), Zapier and AWS.

Message from {user}:
\"\"\"{text}\"\"\"

Return ONLY a JSON object with exactly these keys:
- "intent": one of "report_issue" (something is broken/not working),
            "ask_question" (how-to or informational),
            "status_check" (asking about progress of a known issue/task),
            "request_change" (new feature or process-change request),
            "noise" (greeting/thanks/off-topic)
- "system_tag": one of "hubspot","aloware","humblefax","docusign","zapier","aws","other"
- "entities": array of up to 5 short lowercase noun phrases naming the concrete things
  involved (e.g. "contact import", "deal stage", "fax queue")"""


def classify(text: str, user_id: str = "") -> dict:
    """Returns {intent, system_tag, entities, model}. Never raises."""
    data, model = llm.generate_json(
        PROMPT.format(user=user_id or "a staff member", text=text[:2000]),
        required_keys=("intent", "system_tag", "entities"),
    )
    if not data:
        # both providers failed — degrade to a safe default, flag for escalation
        return {"intent": "ask_question", "system_tag": "other",
                "entities": [], "model": "none", "degraded": True}

    intent = str(data.get("intent", "")).lower()
    if intent not in INTENTS:
        intent = "ask_question"
    system_tag = str(data.get("system_tag", "")).lower()
    if system_tag not in SYSTEMS:
        system_tag = "other"
    entities = [str(e)[:60] for e in (data.get("entities") or [])[:5]]

    return {"intent": intent, "system_tag": system_tag,
            "entities": entities, "model": model, "degraded": False}
