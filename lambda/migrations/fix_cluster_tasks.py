"""
lambda/migrations/fix_cluster_tasks.py
───────────────────────────────────────
Phase A migration: enforce the 1:1 cluster-task invariant.

For every Cluster node in Neo4j:
  • 0 tasks  → logged as 'unlinked'; no HAS_TASK created
  • 1 task   → MERGE (Cluster)-[:HAS_TASK]->(ClickUpTask); set c.clickup_task_id
  • N tasks  → keep task with lowest task_id (lexicographic), detach extras from
               BELONGS_TO, then MERGE HAS_TASK for the kept task

After this script, every Cluster has at most one HAS_TASK edge.
Run add_cluster_task_constraint() in graph.py to enforce this at the schema level.

Usage
─────
    # Dry run — shows what would change, writes nothing
    python fix_cluster_tasks.py --dry-run

    # Live run — writes changes, saves report to local file
    python fix_cluster_tasks.py --out /tmp/migration_report.json

    # Live run — writes changes, uploads report to S3
    python fix_cluster_tasks.py --s3-bucket asaar-logs --s3-prefix migrations/

    # Staging (custom Neo4j URI)
    NEO4J_URI=neo4j://staging-host:7687 python fix_cluster_tasks.py --dry-run

Environment variables
─────────────────────
    NEO4J_URI       neo4j://localhost:7687
    NEO4J_USER      neo4j
    NEO4J_PASSWORD  (required)
    AWS_REGION      us-east-1  (only needed for --s3-bucket)
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Optional

from neo4j import GraphDatabase

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Neo4j connection ──────────────────────────────────────────────────────────

def _get_driver():
    uri  = os.environ.get("NEO4J_URI", "neo4j://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    pwd  = os.environ.get("NEO4J_PASSWORD")
    if not pwd:
        log.error("NEO4J_PASSWORD environment variable is required")
        sys.exit(1)
    driver = GraphDatabase.driver(uri, auth=(user, pwd))
    driver.verify_connectivity()
    log.info(f"Connected to Neo4j at {uri}")
    return driver


def _run(driver, cypher: str, params: dict = None) -> list:
    with driver.session() as session:
        result = session.run(cypher, params or {})
        return [dict(r) for r in result]


# ── Audit query ───────────────────────────────────────────────────────────────

_AUDIT_CYPHER = """
MATCH (c:Cluster)
OPTIONAL MATCH (t:ClickUpTask)-[:BELONGS_TO]->(c)
WITH c, collect(t) AS tasks
RETURN
  c.cluster_id       AS cluster_id,
  c.title            AS title,
  c.state            AS state,
  c.clickup_task_id  AS prop_task_id,
  [x IN tasks WHERE x IS NOT NULL | x.task_id] AS linked_task_ids
ORDER BY size([x IN tasks WHERE x IS NOT NULL]) DESC, c.cluster_id
"""


def audit(driver) -> dict:
    """
    Classify every Cluster into one of three buckets.

    Returns:
        {
          "zero_task":   [{cluster_id, title, state, prop_task_id}],
          "one_task":    [{cluster_id, title, state, prop_task_id, task_id}],
          "multi_task":  [{cluster_id, title, state, prop_task_id, task_ids: [...]}],
        }
    """
    rows = _run(driver, _AUDIT_CYPHER)
    result = {"zero_task": [], "one_task": [], "multi_task": []}

    for row in rows:
        ids = row["linked_task_ids"] or []
        base = {
            "cluster_id":    row["cluster_id"],
            "title":         row["title"],
            "state":         row["state"],
            "prop_task_id":  row["prop_task_id"],
        }
        if len(ids) == 0:
            result["zero_task"].append(base)
        elif len(ids) == 1:
            result["one_task"].append({**base, "task_id": ids[0]})
        else:
            # Sort for determinism — keep lowest task_id
            sorted_ids = sorted(ids)
            result["multi_task"].append({
                **base,
                "keep_task_id":  sorted_ids[0],
                "extra_task_ids": sorted_ids[1:],
                "task_ids":      sorted_ids,
            })

    log.info(
        f"Audit complete — zero: {len(result['zero_task'])}, "
        f"one: {len(result['one_task'])}, multi: {len(result['multi_task'])}"
    )
    return result


# ── Fixup operations ──────────────────────────────────────────────────────────

def _create_has_task(driver, cluster_id: str, task_id: str) -> bool:
    """
    MERGE (Cluster)-[:HAS_TASK]->(ClickUpTask) and set clickup_task_id.
    Returns True on success.
    """
    try:
        _run(
            driver,
            """
            MATCH (c:Cluster {cluster_id: $cluster_id})
            MATCH (t:ClickUpTask {task_id: $task_id})
            MERGE (c)-[:HAS_TASK]->(t)
            SET c.clickup_task_id = $task_id
            """,
            {"cluster_id": cluster_id, "task_id": task_id},
        )
        return True
    except Exception as e:
        log.error(f"  create_has_task failed [{cluster_id} → {task_id}]: {e}")
        return False


def _detach_belongs_to(driver, cluster_id: str, extra_task_id: str) -> bool:
    """
    Delete the (ClickUpTask)-[:BELONGS_TO]->(Cluster) edge for the given
    extra task. The ClickUpTask node itself is preserved.
    Returns True on success.
    """
    try:
        _run(
            driver,
            """
            MATCH (t:ClickUpTask {task_id: $task_id})-[r:BELONGS_TO]->(c:Cluster {cluster_id: $cluster_id})
            DELETE r
            """,
            {"task_id": extra_task_id, "cluster_id": cluster_id},
        )
        return True
    except Exception as e:
        log.error(f"  detach_belongs_to failed [{extra_task_id} from {cluster_id}]: {e}")
        return False


# ── Main migration ────────────────────────────────────────────────────────────

def run_migration(driver, audit_result: dict, dry_run: bool) -> dict:
    """
    Apply fixes based on audit results.

    Returns a detailed report dict.
    """
    report = {
        "run_at":       datetime.now(timezone.utc).isoformat(),
        "dry_run":      dry_run,
        "summary":      {},
        "zero_task":    {"clusters": audit_result["zero_task"], "action": "skipped — no task to link"},
        "one_task":     {"clusters": [], "action": "HAS_TASK created"},
        "multi_task":   {"clusters": [], "action": "kept lowest task_id, detached extras"},
        "errors":       [],
    }

    # ── One-task clusters: create HAS_TASK ───────────────────────────────────
    one_ok = 0
    for entry in audit_result["one_task"]:
        cid = entry["cluster_id"]
        tid = entry["task_id"]
        log.info(f"  [1-task] {cid} → {tid}{' (dry-run)' if dry_run else ''}")
        success = True
        if not dry_run:
            success = _create_has_task(driver, cid, tid)
        report["one_task"]["clusters"].append({**entry, "ok": success})
        if success:
            one_ok += 1
        else:
            report["errors"].append(f"HAS_TASK failed: {cid} → {tid}")

    # ── Multi-task clusters: keep first, detach rest, create HAS_TASK ────────
    multi_ok = 0
    total_detached = 0
    for entry in audit_result["multi_task"]:
        cid       = entry["cluster_id"]
        keep_id   = entry["keep_task_id"]
        extra_ids = entry["extra_task_ids"]

        log.info(
            f"  [multi] {cid} — keep {keep_id}, detach {extra_ids}"
            f"{' (dry-run)' if dry_run else ''}"
        )

        entry_report = {**entry, "detached": [], "has_task_ok": False}

        if not dry_run:
            # 1. Detach extras first
            for extra_id in extra_ids:
                ok = _detach_belongs_to(driver, cid, extra_id)
                entry_report["detached"].append({"task_id": extra_id, "detached": ok})
                if ok:
                    total_detached += 1
                else:
                    report["errors"].append(f"detach failed: {extra_id} from {cid}")

            # 2. Create HAS_TASK for the kept task
            has_ok = _create_has_task(driver, cid, keep_id)
            entry_report["has_task_ok"] = has_ok
            if has_ok:
                multi_ok += 1
            else:
                report["errors"].append(f"HAS_TASK failed: {cid} → {keep_id}")
        else:
            # Dry-run: count what WOULD happen (consistent with one_task dry-run behaviour)
            entry_report["has_task_ok"] = True
            multi_ok += 1
            total_detached += len(extra_ids)

        report["multi_task"]["clusters"].append(entry_report)

    # ── Summary ───────────────────────────────────────────────────────────────
    report["summary"] = {
        "total_clusters":     (
            len(audit_result["zero_task"])
            + len(audit_result["one_task"])
            + len(audit_result["multi_task"])
        ),
        "zero_task_skipped":  len(audit_result["zero_task"]),
        "one_task_fixed":     one_ok,
        "multi_task_fixed":   multi_ok,
        "extras_detached":    total_detached,
        "errors":             len(report["errors"]),
        "dry_run":            dry_run,
    }

    log.info(
        f"Migration {'(dry-run) ' if dry_run else ''}complete — "
        f"fixed {one_ok + multi_ok} clusters, detached {total_detached} extra edges, "
        f"{len(report['errors'])} errors"
    )
    return report


# ── Report output ─────────────────────────────────────────────────────────────

def _save_local(report: dict, path: str) -> None:
    with open(path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    log.info(f"Report saved: {path}")


def _upload_s3(report: dict, bucket: str, prefix: str) -> None:
    import boto3
    key = f"{prefix.rstrip('/')}/{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_migration_report.json"
    body = json.dumps(report, indent=2, default=str).encode()
    client = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
    log.info(f"Report uploaded: s3://{bucket}/{key}")


# ── CLI entry point ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Fix cluster-task invariant in Neo4j")
    parser.add_argument("--dry-run",    action="store_true", help="Audit only — no writes")
    parser.add_argument("--out",        help="Save JSON report to this local file path")
    parser.add_argument("--s3-bucket",  help="S3 bucket for report upload")
    parser.add_argument("--s3-prefix",  default="migrations/", help="S3 key prefix (default: migrations/)")
    args = parser.parse_args()

    if args.dry_run:
        log.info("=== DRY-RUN MODE — no changes will be written ===")

    driver = _get_driver()

    try:
        audit_result = audit(driver)
        report = run_migration(driver, audit_result, dry_run=args.dry_run)
    finally:
        driver.close()

    # Print summary to stdout
    print("\n── Migration Summary ──────────────────────────────────────────")
    for k, v in report["summary"].items():
        print(f"  {k:<25} {v}")
    if report["errors"]:
        print("\n── Errors ─────────────────────────────────────────────────────")
        for err in report["errors"]:
            print(f"  ✗ {err}")
    print()

    # Save/upload report
    if args.out:
        _save_local(report, args.out)
    if args.s3_bucket:
        _upload_s3(report, args.s3_bucket, args.s3_prefix)

    # Exit 1 if there were errors (useful for CI gates)
    sys.exit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
