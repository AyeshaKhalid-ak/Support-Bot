"""
services/slack_poller.py — local live ingestion by scheduled, READ-ONLY polling (S6-11).

Chosen on 2026-10-05 instead of Slack Events (no public URL, no AWS needed locally).
Every SLACK_POLL_SECONDS it reads new messages from each monitored channel
(conversations.history + conversations.replies for threads with new replies),
then runs them through the V2 pipeline (lambda/pipeline, mounted at /app/pipeline).

Safety:
  * Slack is only READ here. Replies are drafted and logged to `replies`, but
    pipeline/sender.py posts nothing unless SLACK_SEND_ENABLED=true.
  * LLM budget: messages are paced SLACK_POLL_PACE_SECONDS apart (free tier is
    5 requests/min) and a cycle stops early if the AI degrades. At most SLACK_POLL_MAX_PER_CYCLE messages per cycle and
    SLACK_POLL_DAILY_CAP per UTC day go through the pipeline. Anything over the
    cap stays in Slack and is picked up next cycle (the watermark only advances
    past messages that were actually handled).
  * Bot switch: a tenant whose Bot Control toggle is OFF is skipped.

State lives in entity_profiles:
  ('system', 'slack_poll:<tid>:<channel>') -> {last_ts}
  ('system', 'slack_poll:<tid>')           -> run status shown via /api/slack/poll/status
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import requests

import db_pg

SLACK = "https://slack.com/api/"
INTERVAL = int(os.environ.get("SLACK_POLL_SECONDS", "300"))
MAX_PER_CYCLE = int(os.environ.get("SLACK_POLL_MAX_PER_CYCLE", "8"))
# Gemini free tier allows 5 requests/min per model; a message costs up to 2 calls.
PACE_SECONDS = float(os.environ.get("SLACK_POLL_PACE_SECONDS", "30"))
BACKOFF_MIN = int(os.environ.get("SLACK_POLL_BACKOFF_MINUTES", "60"))
# How far back a channel with no watermark starts. 1 day until production (Umair, 5 Oct);
# older history is not processed. Independent of the Channels page history_days.
START_DAYS = float(os.environ.get("SLACK_POLL_START_DAYS", "1"))
DAILY_CAP = int(os.environ.get("SLACK_POLL_DAILY_CAP", "120"))
MAX_THREAD_FETCH = int(os.environ.get("SLACK_POLL_MAX_THREADS_PER_CYCLE", "5"))
TENANTS = [t.strip() for t in os.environ.get("SLACK_POLL_TENANTS", "asaar-medical").split(",") if t.strip()]


class RateLimited(Exception):
    pass


# ── state helpers ────────────────────────────────────────────────────────────
def _get_state(key: str) -> dict:
    row = db_pg.query_one(
        "SELECT profile FROM entity_profiles WHERE entity_type='system' AND entity_id=%s", (key,))
    return dict((row or {}).get("profile") or {})


def _put_state(key: str, patch: dict) -> dict:
    state = _get_state(key)
    state.update(patch)
    db_pg.execute("""
        INSERT INTO entity_profiles (entity_type, entity_id, profile)
        VALUES ('system', %s, %s::jsonb)
        ON CONFLICT (entity_type, entity_id)
        DO UPDATE SET profile = EXCLUDED.profile, updated_at = NOW()
    """, (key, json.dumps(state, default=str)))
    return state


# ── tenant config ────────────────────────────────────────────────────────────
def _tenant_config(tid: str):
    from db import get_table, get_tenant, get_secret
    tenant = get_tenant(tid)
    if not tenant:
        return None, None, [], 30
    try:
        bot = get_table().get_item(Key={"pk": f"bot#{tid}", "sk": "enabled"}).get("Item")
        if bot is not None and not bool(bot.get("value", True)):
            return tenant, None, [], 30          # Bot Control is OFF
    except Exception:
        pass
    cfg = {}
    try:
        cfg = get_table().get_item(
            Key={"pk": f"plat#tenant#{tid}", "sk": "channels#config"}
        ).get("Item", {}).get("slack_input", {}) or {}
    except Exception:
        pass
    token = (get_secret(tenant["slack_secret_name"]) or {}).get("bot_token", "")
    channels = cfg.get("monitored_channels") or tenant.get("monitored_channels", []) or []
    ids = [c.get("id") if isinstance(c, dict) else c for c in channels]
    return tenant, token, [c for c in ids if c], int(cfg.get("history_days", 30))


# ── Slack (read-only) ────────────────────────────────────────────────────────
def _slack_get(method: str, token: str, params: dict) -> dict:
    resp = requests.get(SLACK + method, headers={"Authorization": f"Bearer {token}"},
                        params=params, timeout=20)
    if resp.status_code == 429:
        raise RateLimited(resp.headers.get("Retry-After", "60"))
    data = resp.json()
    if not data.get("ok"):
        if data.get("error") == "ratelimited":
            raise RateLimited(resp.headers.get("Retry-After", "60"))
        raise RuntimeError(f"{method}: {data.get('error')}")
    return data


def _is_human(msg: dict) -> bool:
    if msg.get("bot_id") or not msg.get("ts"):
        return False
    if msg.get("subtype") not in (None, "thread_broadcast"):
        return False
    return len((msg.get("text") or "").strip()) >= 2


def _fetch_new(token: str, channel: str, oldest: str) -> list[dict]:
    """New human messages (roots + thread replies) with ts > oldest, oldest first."""
    found: dict[str, dict] = {}
    cursor, pages, threads = None, 0, []
    while pages < 5:
        params = {"channel": channel, "oldest": oldest, "limit": 200, "inclusive": "false"}
        if cursor:
            params["cursor"] = cursor
        data = _slack_get("conversations.history", token, params)
        for m in data.get("messages", []):
            if _is_human(m):
                found[m["ts"]] = m
            if m.get("reply_count") and m.get("latest_reply", "0") > oldest:
                threads.append(m["ts"])
        cursor = (data.get("response_metadata") or {}).get("next_cursor")
        pages += 1
        if not cursor:
            break
    # Replies to older roots are not returned by history; Slack only exposes them
    # via conversations.replies. Roots with new activity inside the window are covered.
    for root in threads[:MAX_THREAD_FETCH]:
        data = _slack_get("conversations.replies", token,
                          {"channel": channel, "ts": root, "oldest": oldest, "limit": 200})
        for m in data.get("messages", []):
            if m.get("ts") != root and m.get("ts", "0") > oldest and _is_human(m):
                found[m["ts"]] = m
    return [found[k] for k in sorted(found, key=float)]


# ── one cycle ────────────────────────────────────────────────────────────────
def run_once() -> dict:
    from pipeline import process as pipeline_process

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    report = {}
    for tid in TENANTS:
        status_key = f"slack_poll:{tid}"
        st = _get_state(status_key)
        used = st.get("processed_today", 0) if st.get("day") == today else 0
        paused = st.get("paused_until")
        if paused and paused > datetime.now(timezone.utc).isoformat():
            report[tid] = f"paused until {paused}"
            continue
        tenant, token, channels, history_days = _tenant_config(tid)
        if not tenant or not token:
            _put_state(status_key, {"last_run": datetime.now(timezone.utc).isoformat(),
                                    "skipped": "bot off or no token", "day": today,
                                    "processed_today": used})
            report[tid] = "skipped"
            continue

        processed, backlog, errors = 0, 0, []
        for ch in channels:
            ckey = f"slack_poll:{tid}:{ch}"
            floor = "%.6f" % (time.time() - START_DAYS * 86400)
            last_ts = max(_get_state(ckey).get("last_ts") or floor, floor, key=float)
            try:
                new = _fetch_new(token, ch, last_ts)
            except RateLimited as rl:
                errors.append(f"{ch}: rate limited ({rl}s)")
                continue
            except Exception as exc:
                errors.append(f"{ch}: {exc}"[:200])
                continue
            for m in new:
                if processed >= MAX_PER_CYCLE or used >= DAILY_CAP:
                    backlog += 1
                    continue
                msg_id = f"{ch}:{m['ts']}"
                # Done = clustered or noise. Ingested-but-unclassified messages are retried.
                exists = db_pg.query_one(
                    "SELECT 1 FROM messages WHERE message_id=%s AND (cluster_id IS NOT NULL OR is_noise)",
                    (msg_id,))
                if not exists:
                    try:
                        thread_ts = m.get("thread_ts") if m.get("thread_ts") != m["ts"] else None
                        summary = pipeline_process.process(
                            message_id=msg_id, text=m.get("text", "").strip(),
                            channel_id=ch, user_id=m.get("user", ""),
                            slack_ts=m["ts"], thread_ts=thread_ts, require_llm=True)
                        db_pg.execute(
                            "UPDATE messages SET created_at = to_timestamp(%s) WHERE message_id = %s",
                            (float(m["ts"]), msg_id))
                        processed += 1
                        used += 1
                        cls = summary.get("classification") or {}
                        if summary.get("branch") != "noise":
                            if summary.get("model") == "template-fallback":
                                errors.append("Draft model rate-limited; reply drafted from template, stopped this cycle")
                                last_ts = m["ts"]
                                _put_state(ckey, {"last_ts": last_ts})
                                backlog += 1
                                break
                            time.sleep(PACE_SECONDS)
                    except pipeline_process.LLMUnavailable:
                        errors.append(f"AI models unavailable (quota or key); pausing {BACKOFF_MIN} min")
                        pause = datetime.fromtimestamp(time.time() + BACKOFF_MIN * 60, timezone.utc)
                        _put_state(status_key, {"paused_until": pause.isoformat()})
                        backlog += 1
                        break          # keep the watermark here; retry after the pause
                    except Exception as exc:
                        errors.append(f"{msg_id}: {exc}"[:200])
                        backlog += 1
                        break          # keep the watermark here; retry next cycle
                last_ts = m["ts"]
                _put_state(ckey, {"last_ts": last_ts})
            if backlog:
                break                  # budget spent; stop pulling more channels
        _put_state(status_key, {
            "last_run": datetime.now(timezone.utc).isoformat(), "day": today,
            "processed_today": used, "processed_last_run": processed,
            "backlog_seen": backlog, "errors": errors[-5:], "skipped": None,
            "daily_cap": DAILY_CAP, "interval_s": INTERVAL,
            **({} if any("pausing" in e for e in errors) else {"paused_until": None}),
        })
        report[tid] = {"processed": processed, "backlog": backlog, "errors": len(errors)}
    return report


def loop() -> None:
    time.sleep(30)
    while True:
        try:
            r = run_once()
            print(f"[slack_poller] {r}")
        except Exception as exc:
            print(f"[slack_poller] error: {exc}")
        time.sleep(INTERVAL)
