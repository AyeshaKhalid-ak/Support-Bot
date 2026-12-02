"""
Asaar V2 message pipeline — deterministic, two LLM calls per message.

  ingest → noise → classify → match → route → retrieve → draft → send

Replaces the V1 triage + response agent loops (Asaar_V2_Spec.docx §5/§7).
"""
