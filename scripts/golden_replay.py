#!/usr/bin/env python3
"""
golden_replay.py — P2 acceptance: replay historical messages through the
V2 pipeline in dry-run mode (no Slack sends, no DB writes).

Reports: branch distribution, match actions, escalation rate, source-link
coverage, latency p50/p95. Usage:
  python golden_replay.py [--n 50] [--draft-limit 10]
--draft-limit caps how many messages run the full draft step (LLM call 2);
all messages run classify+match+route.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

_here = Path(__file__).resolve()
for p in (_here.parent, _here.parents[1] / "lambda"):
    sys.path.insert(0, str(p))

from pipeline import process as pp
from pipeline import classify as classify_mod, matcher, noise, retrieve as retrieve_mod, router, drafter, pg


def replay(n: int, draft_limit: int) -> dict:
    msgs = pg.query(
        """
        SELECT message_id, text, channel_id, user_id, slack_ts, thread_ts
        FROM messages
        WHERE is_noise = FALSE AND text IS NOT NULL AND LENGTH(text) > 15
        ORDER BY slack_ts DESC NULLS LAST
        LIMIT %s
        """,
        (n,),
    )
    print(f"replaying {len(msgs)} historical messages (draft on first {draft_limit})...")
    results, latencies = [], []
    drafted = 0
    for i, m in enumerate(msgs):
        t0 = time.time()
        try:
            if drafted < draft_limit:
                s = pp.process(
                    message_id="replay-" + m["message_id"], text=m["text"],
                    channel_id=m["channel_id"] or "C", user_id=m["user_id"] or "U",
                    slack_ts=m["slack_ts"] or "0", thread_ts=m["thread_ts"],
                    dry_run=True,
                )
                if s.get("branch") not in ("noise",):
                    drafted += 1
            else:
                # classify+match+route only (no draft LLM call)
                if noise.is_noise(m["text"]):
                    s = {"branch": "noise"}
                else:
                    cls = classify_mod.classify(m["text"], m["user_id"] or "")
                    if cls["intent"] == "noise":
                        s = {"branch": "noise", "classification": cls}
                    else:
                        emb = matcher.embed(m["text"])
                        cluster = matcher.find_match(emb, cls["intent"])
                        is_repeat = cluster is not None
                        retrieval = retrieve_mod.retrieve(emb, m["text"], cluster)
                        d = router.route(cls["intent"], is_repeat,
                                         retrieval["confidence"], retrieval["task"],
                                         bool(cluster and cluster.get("documented")))
                        s = {"branch": d.branch, "classification": cls,
                             "escalate": d.escalate,
                             "match": "attached" if is_repeat else "created",
                             "confidence": retrieval["confidence"],
                             "source_link": retrieval["best_link"]}
        except Exception as exc:
            s = {"branch": "ERROR", "error": str(exc)[:200]}
        ms = round((time.time() - t0) * 1000)
        time.sleep(float(__import__("os").environ.get("REPLAY_PACE_SECONDS", "0")))
        latencies.append(ms)
        s["ms"] = ms
        s["text"] = m["text"][:80]
        results.append(s)
        print(f"  [{i+1:02d}] {ms:5d}ms {s.get('branch','?'):16s} "
              f"{(s.get('classification') or {}).get('intent','-'):15s} {m['text'][:60]!r}")

    branches, intents, matches = {}, {}, {}
    link_needed = link_present = errors = escalations = 0
    for r in results:
        branches[r.get("branch", "?")] = branches.get(r.get("branch", "?"), 0) + 1
        c = r.get("classification") or {}
        if c:
            intents[c.get("intent", "?")] = intents.get(c.get("intent", "?"), 0) + 1
        if r.get("match"):
            matches[r["match"]] = matches.get(r["match"], 0) + 1
        if r.get("branch") == "ERROR":
            errors += 1
        if r.get("escalate"):
            escalations += 1
        if r.get("branch") not in ("noise", "ERROR", "escalate", None):
            link_needed += 1
            if r.get("source_link"):
                link_present += 1
    lat_sorted = sorted(latencies)
    report = {
        "total": len(results),
        "branches": branches,
        "intents": intents,
        "match_actions": matches,
        "errors": errors,
        "escalations": escalations,
        "source_link_coverage": f"{link_present}/{link_needed}",
        "latency_ms": {
            "p50": lat_sorted[len(lat_sorted)//2] if lat_sorted else 0,
            "p95": lat_sorted[int(len(lat_sorted)*0.95)-1] if len(lat_sorted) >= 2 else (lat_sorted[0] if lat_sorted else 0),
            "mean": round(statistics.mean(latencies)) if latencies else 0,
        },
    }
    print(json.dumps(report, indent=2))
    Path("/tmp/golden_replay_report.json").write_text(json.dumps({"report": report, "results": results}, indent=2))
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--draft-limit", type=int, default=10)
    a = ap.parse_args()
    replay(a.n, a.draft_limit)
