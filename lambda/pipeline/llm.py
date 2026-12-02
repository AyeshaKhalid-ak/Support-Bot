"""
pipeline/llm.py — single LLM client: Gemini Flash primary, Claude Haiku fallback.

Exactly two entry points:
  generate_json(prompt, required_keys)  — strict-JSON call with schema check
  generate_text(prompt)                 — plain text call

Both return (result, model_used). On Gemini failure OR invalid JSON the call
is retried ONCE on Claude Haiku; both attempts are logged. No other providers.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")  # 2.5-flash closed to new users (Oct 2026)
CLAUDE_MODEL = os.environ.get("CLAUDE_FALLBACK_MODEL", "claude-haiku-4-5-20251001")
MAX_OUTPUT_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "4096"))  # gemini-2.5-flash thinks before answering
# Local fallback (Oct 2026): only used when OLLAMA_HOST is set (the local docker stack).
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b-instruct")
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "240"))

# Skip a provider for a while after quota/auth errors so each message doesn't
# pay for a failing round-trip (and burn rate limit) before reaching a fallback.
_COOLDOWN: dict[str, float] = {}
_COOLDOWN_SECONDS = int(os.environ.get("LLM_PROVIDER_COOLDOWN_SECONDS", "1800"))


def _cooling(name: str) -> bool:
    import time
    return _COOLDOWN.get(name, 0) > time.time()


def _note_failure(name: str, exc: Exception) -> None:
    import time
    msg = str(exc).lower()
    if any(k in msg for k in ("429", "quota", "401", "api key is invalid", "api_key_invalid", "authentication_error", "permission_denied", "no longer available")):
        _COOLDOWN[name] = time.time() + _COOLDOWN_SECONDS


def _extract_json(text: str) -> dict:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        inner = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])
        stripped = inner.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    start, end = stripped.find("{"), stripped.rfind("}")
    if start != -1 and end > start:
        return json.loads(stripped[start:end + 1])
    raise ValueError(f"no JSON object in response: {stripped[:150]}")


def _gemini(prompt: str, want_json: bool) -> str:
    import google.generativeai as genai
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    genai.configure(api_key=api_key)
    cfg = {"max_output_tokens": MAX_OUTPUT_TOKENS, "temperature": 0.2}
    if want_json:
        cfg["response_mime_type"] = "application/json"
    model = genai.GenerativeModel(GEMINI_MODEL, generation_config=cfg)
    resp = model.generate_content(prompt)
    if not resp.text:
        raise RuntimeError("Gemini returned empty response")
    return resp.text


def _claude(prompt: str) -> str:
    import anthropic
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    client = anthropic.Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=MAX_OUTPUT_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.content[0].text


def _ollama(prompt: str, want_json: bool) -> str:
    import requests
    body = {"model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 8192}}
    if want_json:
        body["format"] = "json"
    resp = requests.post(f"{OLLAMA_HOST}/api/generate", json=body, timeout=OLLAMA_TIMEOUT)
    resp.raise_for_status()
    text = (resp.json() or {}).get("response", "")
    if not text.strip():
        raise RuntimeError("Ollama returned empty response")
    return text


def _chain(prompt: str, want_json: bool):
    chain = [("gemini:" + GEMINI_MODEL, lambda: _gemini(prompt, want_json)),
             ("claude:" + CLAUDE_MODEL, lambda: _claude(prompt))]
    if OLLAMA_HOST:
        chain.append(("ollama:" + OLLAMA_MODEL, lambda: _ollama(prompt, want_json)))
    return [(name, fn) for name, fn in chain if not _cooling(name)] or chain[-1:]


def generate_json(prompt: str, required_keys: tuple[str, ...]) -> tuple[Optional[dict], str]:
    """Strict JSON: Gemini → Claude → Ollama (local only), each validated."""
    for provider, fn in _chain(prompt, True):
        try:
            raw = fn()
            data = _extract_json(raw)
            missing = [k for k in required_keys if k not in data]
            if missing:
                raise ValueError(f"missing keys {missing}")
            return data, provider
        except Exception as exc:
            _note_failure(provider, exc)
            logger.warning("llm generate_json failed on %s: %s", provider, str(exc)[:200])
    return None, "none"


def generate_text(prompt: str) -> tuple[Optional[str], str]:
    for provider, fn in _chain(prompt, False):
        try:
            raw = fn()
            if raw and raw.strip():
                return raw.strip(), provider
        except Exception as exc:
            _note_failure(provider, exc)
            logger.warning("llm generate_text failed on %s: %s", provider, str(exc)[:200])
    return None, "none"
