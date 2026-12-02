"""
sentinel/evaluator.py — pure-code condition evaluation. No I/O, no LLM.

Condition grammar (JSONB in sentinel_rules.trigger_cond / expect_cond):

  Leaf:   {"field": "dealstage", "op": "eq", "value": "closedwon"}
  Ops:    eq, neq, contains, gt, lt, gte, lte, in, exists (field present/non-empty),
          within_hours (field is a timestamp within rule window)
  Tree:   {"op": "and"|"or", "conds": [ ... ]}
  Assert: {"op": "record_exists"}  / {"op": "never"}   (expectation level)

Trigger conds SELECT records (which events matter).
Expect conds ASSERT per record (what must be true in the other tool).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


def _get_field(record: dict, field: str) -> Any:
    """Dot-path lookup: 'properties.dealstage' → record['properties']['dealstage']."""
    cur: Any = record
    for part in (field or "").split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _to_dt(value) -> datetime | None:
    if value is None:
        return None
    try:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
            v = float(value)
            if v > 1e12:  # ms epoch
                v /= 1000.0
            return datetime.fromtimestamp(v, tz=timezone.utc)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def matches(record: dict, cond: dict, window_hours: int = 24) -> bool:
    """Evaluate a condition tree against one record. Fail-closed on bad input."""
    if not cond:
        return True
    # connector-param objects (e.g. internal {"query": ...}) are not conditions
    if not any(k in cond for k in ("op", "field", "conds")):
        return True
    op = str(cond.get("op", "eq")).lower()

    if op in ("and", "or"):
        results = [matches(record, c, window_hours) for c in cond.get("conds", [])]
        return all(results) if op == "and" else any(results)

    if op == "record_exists":   # expectation-level assert, handled by caller
        return True
    if op == "never":           # test helper: always fails
        return False

    field = cond.get("field", "")
    actual = _get_field(record, field)
    expected = cond.get("value")

    if op == "exists":
        return actual not in (None, "", [], {})
    if op == "within_hours":
        dt = _to_dt(actual)
        if dt is None:
            return False
        hours = float(expected) if expected is not None else float(window_hours)
        return dt >= datetime.now(timezone.utc) - timedelta(hours=hours)

    if actual is None:
        return False
    try:
        if op == "eq":
            return str(actual).lower() == str(expected).lower()
        if op == "neq":
            return str(actual).lower() != str(expected).lower()
        if op == "contains":
            return str(expected).lower() in str(actual).lower()
        if op == "in":
            return str(actual).lower() in [str(v).lower() for v in (expected or [])]
        if op in ("gt", "lt", "gte", "lte"):
            a, b = float(actual), float(expected)
            return {"gt": a > b, "lt": a < b, "gte": a >= b, "lte": a <= b}[op]
    except (TypeError, ValueError):
        return False
    return False


def select_records(records: list[dict], trigger_cond: dict, window_hours: int) -> list[dict]:
    return [r for r in records if matches(r, trigger_cond, window_hours)]


def expectation_met(expect_records: list[dict], expect_cond: dict, window_hours: int) -> bool:
    """
    Expectation passes when at least one record in the expectation tool
    satisfies the condition tree ({"op": "record_exists"} = any record at all).
    """
    op = str((expect_cond or {}).get("op", "")).lower()
    if op == "never":
        return False
    if op == "record_exists" or not expect_cond:
        return len(expect_records) > 0
    return any(matches(r, expect_cond, window_hours) for r in expect_records)
