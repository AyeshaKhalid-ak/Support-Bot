"""
services/llm_utils.py
─────────────────────
Shared LLM helper extracted from the retired sync_engine.
Used by operations_routes.py (draft-task, draft-reply, gap-suggest).

Call chain: Gemini Flash → Anthropic Claude Haiku → Ollama (local docker fallback, Oct 2026)
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

import requests as http


# ── LLM call chain ────────────────────────────────────────────────────────────

def call_llm(prompt: str) -> str | None:
    """
    Try each provider in order; return the first non-empty response text.

    Providers (in order, V2 locked chain):
      1. Gemini Flash        (env: GEMINI_API_KEY)
      2. Claude Haiku        (env: ANTHROPIC_API_KEY)

    Returns None if every provider fails.
    """
    # ── 1. Gemini ──────────────────────────────────────────────────────────────
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        for model_name in (os.environ.get("GEMINI_MODEL", "gemini-flash-latest"),):
            try:
                import google.generativeai as genai
                genai.configure(api_key=gemini_key)
                model = genai.GenerativeModel(model_name)
                response = model.generate_content(prompt)
                result = response.text.strip() if response.text else None
                if result:
                    print(f"[LLM] Gemini ({model_name}) OK")
                    return result
            except Exception as exc:
                print(f"[LLM] Gemini ({model_name}) failed: {exc}")

    # ── 2. Anthropic Claude Haiku ──────────────────────────────────────────────
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if (
        anthropic_key
        and "placeholder" not in anthropic_key.lower()
        and "REPLACE" not in anthropic_key
    ):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=anthropic_key)
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )
            text = resp.content[0].text.strip()
            print("[LLM] Anthropic Haiku OK")
            return text
        except Exception as exc:
            print(f"[LLM] Anthropic failed: {exc}")

    # ── 3. Ollama (local fallback, only when OLLAMA_HOST is set) ───────────────
    ollama_host = os.environ.get("OLLAMA_HOST", "").rstrip("/")
    if ollama_host:
        try:
            import requests
            model = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b-instruct")
            r = requests.post(f"{ollama_host}/api/generate",
                              json={"model": model, "prompt": prompt, "stream": False,
                                    "options": {"temperature": 0.2, "num_ctx": 8192}},
                              timeout=int(os.environ.get("OLLAMA_TIMEOUT", "240")))
            r.raise_for_status()
            text = (r.json().get("response") or "").strip()
            if text:
                print(f"[LLM] Ollama ({model}) OK")
                return text
        except Exception as exc:
            print(f"[LLM] Ollama failed: {exc}")

    print("[LLM] All providers failed.")
    return None


# ── Gap suggestion generator ──────────────────────────────────────────────────

def generate_gap_suggestion(cluster: dict, cluster_id: str, force: bool = False) -> None:
    """
    For clusters with gap_severity > 0.7, write a guide_suggestions row (Postgres).

    Args:
        cluster:    Plain-dict representation of the Cluster node.
        cluster_id: The cluster's unique ID string.
        force:      If True, skip gap_severity threshold + existing-suggestion guard.
                    Used by the manual /gap-suggest endpoint.

    Side effects:
        Inserts a row into guide_suggestions (Postgres). Logs progress to stdout.
    """
    import db_pg

    try:
        gap = float(cluster.get("gap_severity", 0.0))

        if not force and gap <= 0.7:
            print(f"[GapDetect] Skipping {cluster_id} — gap_severity={gap:.2f} ≤ 0.7")
            return

        if not force:
            existing = db_pg.query_one(
                """
                SELECT suggestion_id FROM guide_suggestions
                WHERE cluster_id = %s AND state IN ('pending','active')
                LIMIT 1
                """,
                (cluster_id,),
            )
            if existing:
                print(f"[GapDetect] Skipping {cluster_id} — active suggestion already exists")
                return

        title   = cluster.get("title", "")
        summary = cluster.get("summary", "")

        # List current guides so the LLM can suggest the right file to update
        guide_list_str = "No guides uploaded yet."
        try:
            import storage
            raw = storage.list_guides("asaar-medical")
            names = [f["filename"] if isinstance(f, dict) else f for f in raw]
            if names:
                guide_list_str = ", ".join(names)
        except Exception:
            pass

        prompt = (
            "You are a documentation assistant for Asaar Medical, a medical practice "
            "management software company.\n\n"
            "A support cluster has been detected that does NOT have existing guide coverage. "
            "Write the missing documentation so staff can handle this issue in the future.\n\n"
            f"Cluster title: {title}\n"
            f"Cluster summary: {summary}\n"
            f"Gap severity: {gap:.2f} (1.0 = completely undocumented)\n\n"
            f"Existing guides: {guide_list_str}\n\n"
            "Return ONLY a valid JSON object with these exact keys:\n"
            "{\n"
            '  "guide_name": "<existing guide to update, or new filename e.g. zoom-troubleshooting.md>",\n'
            '  "section_title": "<short heading for this new section>",\n'
            '  "suggested_text": "<2-5 paragraphs of guide content>",\n'
            '  "summary": "<one sentence describing what gap this fills>"\n'
            "}"
        )

        raw_response = call_llm(prompt)
        if not raw_response:
            return

        # Strip optional markdown fences
        text = raw_response.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()

        # Parse JSON
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start != -1 and end > start:
                try:
                    data = json.loads(text[start : end + 1])
                except Exception:
                    print(f"[GapDetect] Could not parse LLM JSON for {cluster_id}")
                    return
            else:
                return

        suggestion_id = str(uuid.uuid4())

        db_pg.execute(
            """
            INSERT INTO guide_suggestions
                (suggestion_id, cluster_id, guide_name, section_title,
                 suggested_text, summary, source_type, state)
            VALUES (%s, %s, %s, %s, %s, %s, 'slack', 'pending')
            ON CONFLICT (suggestion_id) DO NOTHING
            """,
            (
                suggestion_id,
                cluster_id,
                data.get("guide_name", "general-guide.md"),
                data.get("section_title", title),
                data.get("suggested_text", ""),
                data.get("summary", title),
            ),
        )
        print(
            f"[GapDetect] Created GuideSuggestion {suggestion_id} "
            f"for cluster {cluster_id} → {data.get('guide_name')}"
        )
    except Exception as exc:
        print(f"[GapDetect] Error for {cluster_id}: {exc}")
