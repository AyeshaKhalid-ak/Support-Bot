"""
sentinel/poller.py — evaluates enabled rules against live connectors.

run_once(source_filter=None):
  for each enabled rule (optionally one tool, e.g. webhook-triggered 'hubspot'):
    1. fetch + filter trigger records            (read-only)
    2. per record, fetch correlated expectation records and assert
    3. write ONE sentinel_runs row per rule run: pass | fail | error | skipped
       (skipped = connector creds missing; deduped to once per 24h)
       (fail rows include minimal subject refs — never CRM payloads)
    4. on fail: alerter.send_alert (observe-mode + test-mode gated)
"""

from __future__ import annotations

import logging

import db_pg
from services.sentinel import alerter, connectors, evaluator

logger = logging.getLogger(__name__)

MAX_TRIGGERS_PER_RULE = 25


def _subject_ref(rule: dict, rec: dict) -> str:
    for key in ("id", "cluster_id", "envelopeId", "dealname", "reply_id"):
        v = rec.get(key) or (rec.get("properties", {}) or {}).get(key)
        if v:
            return f"{rule['source_tool']}:{v}"
    return f"{rule['source_tool']}:record"


def run_rule(rule: dict) -> dict:
    window = int(rule.get("window_hours", 24))
    try:
        fetch_trigger = connectors.TRIGGER_FETCHERS[rule["source_tool"]]
        fetch_expect = connectors.EXPECT_FETCHERS[rule["expect_tool"]]
    except KeyError as exc:
        return _record(rule, "error", None, {"reason": f"unknown tool {exc}"})

    try:
        candidates = fetch_trigger(rule)
        triggered = evaluator.select_records(
            candidates, rule.get("trigger_cond") or {}, window)[:MAX_TRIGGERS_PER_RULE]
    except connectors.ConnectorNotConfigured as exc:
        return _record_skipped(rule, {"reason": str(exc)})
    except Exception as exc:
        return _record(rule, "error", None, {"reason": f"trigger fetch: {exc}"[:300]})

    if not triggered:
        return _record(rule, "pass", None, {"triggered": 0})

    failures = []
    for rec in triggered:
        try:
            expect_records = fetch_expect(rule, rec)
            ok = evaluator.expectation_met(expect_records, rule.get("expect_cond") or {}, window)
        except connectors.ConnectorNotConfigured as exc:
            return _record_skipped(rule, {"reason": str(exc), "triggered": len(triggered)})
        except Exception as exc:
            return _record(rule, "error", None, {"reason": f"expect fetch: {exc}"[:300]})
        if not ok:
            failures.append({"subject_ref": _subject_ref(rule, rec)})

    if failures:
        alert = alerter.send_alert(rule, failures)
        return _record(rule, "fail", failures[0]["subject_ref"],
                       {"triggered": len(triggered), "failed": len(failures),
                        "failures": failures[:10], "alert": alert})
    return _record(rule, "pass", None, {"triggered": len(triggered), "failed": 0})


def _record(rule: dict, status: str, subject_ref, details: dict) -> dict:
    db_pg.execute(
        """
        INSERT INTO sentinel_runs (rule_id, status, subject_ref, details)
        VALUES (%s, %s, %s, %s::jsonb)
        """,
        (str(rule["id"]), status, subject_ref, db_pg.as_jsonb(details)),
    )
    result = {"rule": rule.get("name"), "status": status, **details}
    logger.info("sentinel rule '%s': %s", rule.get("name"), status)
    return result


def _record_skipped(rule: dict, details: dict) -> dict:
    """Connector credentials missing → 'skipped', not 'error'.

    Written at most once per 24h per rule so an unconfigured connector does not
    flood sentinel_runs (and the dashboard) every poll cycle.
    """
    recent = db_pg.query_one(
        """
        SELECT 1 FROM sentinel_runs
        WHERE rule_id = %s AND status = 'skipped'
          AND checked_at > NOW() - INTERVAL '24 hours'
        LIMIT 1
        """,
        (str(rule["id"]),),
    )
    if recent:
        return {"rule": rule.get("name"), "status": "skipped", "deduped": True, **details}
    return _record(rule, "skipped", None, details)


def run_once(source_filter: str | None = None) -> dict:
    rules = db_pg.query(
        """
        SELECT id, name, description, source_tool, trigger_cond, expect_tool,
               expect_cond, window_hours, severity, owner_slack_id, mode
        FROM sentinel_rules
        WHERE enabled = TRUE AND (%s IS NULL OR source_tool = %s)
        ORDER BY created_at
        """,
        (source_filter, source_filter),
    )
    results = [run_rule(r) for r in rules]
    summary = {
        "rules": len(results),
        "pass": sum(1 for r in results if r["status"] == "pass"),
        "fail": sum(1 for r in results if r["status"] == "fail"),
        "error": sum(1 for r in results if r["status"] == "error"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
    }
    logger.info("sentinel run_once: %s", summary)
    return {"summary": summary, "results": results}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(run_once())
