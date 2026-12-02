"""
Connector Sentinel (V2 Phase 5) — proactive SOP monitoring.

Declarative rules ("when X happens in tool A, expect Y in tool B within N
hours") are evaluated by pure code against read-only connector fetches.
Failures alert the rule owner in Slack. Zero LLM tokens at evaluation time.
"""
