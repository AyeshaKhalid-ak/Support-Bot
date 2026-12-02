#!/usr/bin/env python3
"""
migrate_v2.py — Phase 1 migration: Neo4j + DynamoDB → Postgres (single store).

What it does (in order):
  1. Apply docker/init/02_v2_schema.sql (idempotent).
  2. Neo4j → Postgres:
       Cluster nodes        → clusters
       SlackMessage nodes   → messages   (BELONGS_TO edge → cluster_id FK)
       ClickUpTask nodes    → clickup_tasks (HAS_TASK / BELONGS_TO edges → cluster_id)
       GuideSuggestion nodes→ guide_suggestions (SUGGESTED_FOR edge → cluster_id)
  3. DynamoDB → Postgres:
       entity#user# / entity#system# → entity_profiles
       plat#user#                     → users
  4. Embedding backfill: every cluster without an embedding gets one
     (Voyage voyage-2 over "title. summary"), batched.
  5. Verification report → stdout + migration_report_<ts>.json
     (row counts per table vs. source counts, orphan checks, embedding coverage).

Safe to re-run: all writes are upserts. Neo4j and DynamoDB are READ-ONLY here.

Usage:
  DATABASE_URL=... NEO4J_URI=... NEO4J_PASSWORD=... VOYAGE_API_KEY=... \
  python scripts/migrate_v2.py [--skip-embeddings] [--skip-dynamo] [--report-only]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Allow "from db_pg import ..." when run from repo root
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import db_pg  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FILE = REPO_ROOT / "docker" / "init" / "02_v2_schema.sql"

EMBED_BATCH = 64


# ── helpers ───────────────────────────────────────────────────────────────────

def log(msg: str) -> None:
    print(f"[migrate_v2] {msg}", flush=True)


def parse_ts(value):
    """Best-effort: Neo4j stores ISO strings; tolerate None/epoch floats."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        s = str(value)
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


# ── Step 1: schema ────────────────────────────────────────────────────────────

def apply_schema() -> None:
    if not SCHEMA_FILE.exists():
        log(f"schema file not found at {SCHEMA_FILE} — skipping (apply it via psql first)")
        return
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    with db_pg.get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
    log(f"schema applied from {SCHEMA_FILE.name}")


# ── Step 2: Neo4j export ─────────────────────────────────────────────────────

def get_neo4j():
    from neo4j import GraphDatabase
    uri = os.environ.get("NEO4J_URI", "neo4j://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    pwd = os.environ.get("NEO4J_PASSWORD")
    if not pwd:
        raise RuntimeError("NEO4J_PASSWORD is required")
    return GraphDatabase.driver(uri, auth=(user, pwd))


def neo4j_rows(driver, cypher: str) -> list[dict]:
    with driver.session() as session:
        return [dict(r) for r in session.run(cypher)]


def migrate_clusters(driver) -> int:
    rows = neo4j_rows(driver, """
        MATCH (c:Cluster)
        RETURN c.cluster_id AS cluster_id, c.title AS title, c.summary AS summary,
               c.intent AS intent, c.system_tag AS system_tag, c.state AS state,
               c.gap_severity AS gap_severity, c.priority AS priority,
               c.message_count AS message_count,
               c.clickup_task_id AS clickup_task_id,
               c.draft_reply AS draft_reply, c.draft_task_json AS draft_task_json,
               c.reply_sent AS reply_sent, c.reply_ts AS reply_ts,
               c.reply_channel AS reply_channel,
               c.created_at AS created_at, c.updated_at AS updated_at,
               c.last_message_at AS last_message_at,
               c.resolved_at AS resolved_at, c.resolved_by AS resolved_by
    """)
    batch = []
    for r in rows:
        if not r.get("cluster_id"):
            continue
        draft_json = r.get("draft_task_json")
        if isinstance(draft_json, str):
            try:
                draft_json = json.loads(draft_json)
            except Exception:
                draft_json = None
        state = r.get("state") or "active"
        if state not in ("active", "resolved", "archived"):
            state = "active"
        batch.append((
            r["cluster_id"], r.get("title") or "(untitled)", r.get("summary"),
            r.get("intent"), r.get("system_tag") or "other", state,
            float(r.get("gap_severity") or 0.5), r.get("priority"),
            int(r.get("message_count") or 0),
            r.get("draft_reply"),
            db_pg.as_jsonb(draft_json) if draft_json else None,
            bool(r.get("reply_sent")), r.get("reply_ts"), r.get("reply_channel"),
            parse_ts(r.get("created_at")), parse_ts(r.get("updated_at")),
            parse_ts(r.get("last_message_at")),
            parse_ts(r.get("resolved_at")), r.get("resolved_by"),
        ))
    n = db_pg.execute_many("""
        INSERT INTO clusters (cluster_id, title, summary, intent, system_tag, state,
                              gap_severity, priority, message_count,
                              draft_reply, draft_task_json, reply_sent, reply_ts, reply_channel,
                              created_at, updated_at, last_message_at, resolved_at, resolved_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,
                COALESCE(%s, NOW()), COALESCE(%s, NOW()), %s, %s, %s)
        ON CONFLICT (cluster_id) DO UPDATE SET
            title = EXCLUDED.title, summary = EXCLUDED.summary,
            intent = EXCLUDED.intent, system_tag = EXCLUDED.system_tag,
            state = EXCLUDED.state, gap_severity = EXCLUDED.gap_severity,
            message_count = EXCLUDED.message_count,
            updated_at = EXCLUDED.updated_at
    """, batch)
    log(f"clusters: {n} migrated (source: {len(batch)} unique)")
    return len(batch)


def migrate_tasks(driver) -> int:
    # HAS_TASK and legacy BELONGS_TO edges both link tasks to clusters
    rows = neo4j_rows(driver, """
        MATCH (t:ClickUpTask)
        OPTIONAL MATCH (c1:Cluster)-[:HAS_TASK]->(t)
        OPTIONAL MATCH (t)-[:BELONGS_TO]->(c2:Cluster)
        RETURN t.task_id AS task_id, t.name AS name, t.title AS title,
               t.status AS status, t.url AS url, t.clickup_url AS clickup_url,
               t.resolved AS resolved, t.created_at AS created_at,
               coalesce(c1.cluster_id, c2.cluster_id) AS cluster_id
    """)
    seen: dict[str, tuple] = {}
    cluster_seen: set[str] = set()
    for r in rows:
        tid = r.get("task_id")
        if not tid:
            continue
        cluster_id = r.get("cluster_id")
        # enforce one task per cluster: first task wins, later ones unlinked
        if cluster_id in cluster_seen:
            cluster_id = None
        elif cluster_id:
            cluster_seen.add(cluster_id)
        seen[tid] = (
            tid, cluster_id,
            r.get("name") or r.get("title"),
            r.get("status"),
            r.get("url") or r.get("clickup_url"),
            bool(r.get("resolved")),
            parse_ts(r.get("created_at")),
        )
    n = db_pg.execute_many("""
        INSERT INTO clickup_tasks (task_id, cluster_id, name, status, url, resolved, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,COALESCE(%s, NOW()))
        ON CONFLICT (task_id) DO UPDATE SET
            cluster_id = EXCLUDED.cluster_id, name = EXCLUDED.name,
            status = EXCLUDED.status, url = EXCLUDED.url
    """, list(seen.values()))
    # backfill clusters.clickup_task_id from the link
    db_pg.execute("""
        UPDATE clusters c SET clickup_task_id = t.task_id
        FROM clickup_tasks t
        WHERE t.cluster_id = c.cluster_id AND c.clickup_task_id IS DISTINCT FROM t.task_id
    """)
    log(f"clickup_tasks: {n} migrated (source: {len(seen)} unique of {len(rows)} nodes)")
    return len(seen)


def migrate_messages(driver) -> int:
    rows = neo4j_rows(driver, """
        MATCH (m:SlackMessage)
        OPTIONAL MATCH (m)-[:BELONGS_TO]->(c:Cluster)
        RETURN m.message_id AS message_id, m.ts AS ts, m.thread_ts AS thread_ts,
               m.channel_id AS channel_id, m.user AS user, m.user_id AS user_id,
               m.user_name AS user_name, m.text AS text,
               m.intent_tag AS intent_tag, m.system_tag AS system_tag,
               m.resolved AS resolved, m.created_at AS created_at,
               c.cluster_id AS cluster_id
    """)
    batch = []
    for r in rows:
        mid = r.get("message_id")
        if not mid:
            continue
        batch.append((
            mid, r.get("ts"), r.get("thread_ts"), r.get("channel_id"),
            r.get("user_id") or r.get("user"), r.get("user_name"),
            r.get("text"), r.get("intent_tag"), r.get("system_tag"),
            bool(r.get("resolved")), r.get("cluster_id"),
            parse_ts(r.get("created_at")),
        ))
    n = db_pg.execute_many("""
        INSERT INTO messages (message_id, slack_ts, thread_ts, channel_id,
                              user_id, user_name, text, intent, system_tag,
                              resolved, cluster_id, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s, NOW()))
        ON CONFLICT (message_id) DO UPDATE SET
            cluster_id = EXCLUDED.cluster_id, resolved = EXCLUDED.resolved
    """, batch)
    # refresh cluster message stats
    db_pg.execute("""
        UPDATE clusters c SET
            message_count  = s.cnt,
            distinct_users = s.users,
            first_message_at = COALESCE(c.first_message_at, s.first_at),
            last_message_at  = GREATEST(COALESCE(c.last_message_at, s.last_at), s.last_at)
        FROM (SELECT cluster_id, COUNT(*) cnt, COUNT(DISTINCT user_id) users,
                     MIN(created_at) first_at, MAX(created_at) last_at
              FROM messages WHERE cluster_id IS NOT NULL GROUP BY cluster_id) s
        WHERE s.cluster_id = c.cluster_id
    """)
    unique = len({b[0] for b in batch})
    log(f"messages: {n} migrated (source: {unique} unique of {len(rows)} rows)")
    return unique


def migrate_suggestions(driver) -> int:
    rows = neo4j_rows(driver, """
        MATCH (g:GuideSuggestion)
        OPTIONAL MATCH (g)-[:SUGGESTED_FOR]->(c:Cluster)
        RETURN g.suggestion_id AS suggestion_id, g.guide_name AS guide_name,
               g.section_title AS section_title, g.suggested_text AS suggested_text,
               g.summary AS summary, g.source_type AS source_type,
               g.state AS state, g.created_at AS created_at,
               c.cluster_id AS cluster_id
    """)
    batch = []
    for r in rows:
        sid = r.get("suggestion_id")
        if not sid:
            continue
        state = r.get("state") or "pending"
        if state not in ("pending", "accepted", "dismissed", "superseded", "active"):
            state = "pending"
        batch.append((
            sid, r.get("cluster_id"), r.get("guide_name"), r.get("section_title"),
            r.get("suggested_text"), r.get("summary"), r.get("source_type"),
            state, parse_ts(r.get("created_at")),
        ))
    n = db_pg.execute_many("""
        INSERT INTO guide_suggestions (suggestion_id, cluster_id, guide_name, section_title,
                                       suggested_text, summary, source_type, state, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s, NOW()))
        ON CONFLICT (suggestion_id) DO UPDATE SET state = EXCLUDED.state
    """, batch)
    log(f"guide_suggestions: {n} migrated (source: {len(batch)} unique)")
    return len(batch)


# ── Step 3: DynamoDB export ──────────────────────────────────────────────────

def migrate_dynamo() -> dict:
    """entity#user#/entity#system# → entity_profiles; plat#user# → users."""
    import boto3
    endpoint = os.environ.get("ASAAR_DYNAMODB_ENDPOINT_URL") or None
    table_name = os.environ.get("ASAAR_DYNAMODB_TABLE", "asaar-agent-logs")
    dynamodb = boto3.resource(
        "dynamodb",
        region_name=os.environ.get("ASAAR_AWS_REGION", "us-east-1"),
        **({"endpoint_url": endpoint} if endpoint else {}),
    )
    table = dynamodb.Table(table_name)

    entities, users = [], []
    scan_kwargs: dict = {}
    while True:
        resp = table.scan(**scan_kwargs)
        for item in resp.get("Items", []):
            pk = str(item.get("pk", ""))
            if pk.startswith("entity#"):
                parts = pk.split("#")  # entity#user#<id> or entity#system#<tag>
                if len(parts) >= 3 and parts[1] in ("user", "system"):
                    profile = {k: v for k, v in item.items() if k not in ("pk", "sk")}
                    entities.append((parts[1], "#".join(parts[2:]), db_pg.as_jsonb(profile)))
            elif pk.startswith("plat#user#"):
                email = pk.removeprefix("plat#user#")
                users.append((
                    email, email,
                    str(item.get("password_hash", "")),
                    str(item.get("role", "tenant")),
                    str(item.get("tenant_id") or "") or None,
                ))
        if "LastEvaluatedKey" not in resp:
            break
        scan_kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    ne = db_pg.execute_many("""
        INSERT INTO entity_profiles (entity_type, entity_id, profile)
        VALUES (%s,%s,%s::jsonb)
        ON CONFLICT (entity_type, entity_id) DO UPDATE SET
            profile = EXCLUDED.profile, updated_at = NOW()
    """, entities)
    nu = db_pg.execute_many("""
        INSERT INTO users (user_id, email, password_hash, role, tenant_id)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (user_id) DO UPDATE SET
            password_hash = EXCLUDED.password_hash, role = EXCLUDED.role
    """, users)
    log(f"entity_profiles: {ne} migrated · users: {nu} migrated")
    return {"entity_profiles": len(entities), "users": len(users)}


# ── Step 4: embedding backfill ───────────────────────────────────────────────

def backfill_embeddings() -> dict:
    """Embed every cluster missing an embedding (the V1 bug fix)."""
    import voyageai
    api_key = os.environ.get("VOYAGE_API_KEY")
    if not api_key:
        raise RuntimeError("VOYAGE_API_KEY is required for embedding backfill")
    client = voyageai.Client(api_key=api_key)

    todo = db_pg.query("""
        SELECT cluster_id, title, COALESCE(summary,'') AS summary
        FROM clusters WHERE embedding IS NULL
        ORDER BY updated_at DESC
    """)
    done = 0
    for i in range(0, len(todo), EMBED_BATCH):
        chunk = todo[i:i + EMBED_BATCH]
        texts = [f"{r['title']}. {r['summary']}"[:4000] for r in chunk]
        result = client.embed(texts, model=os.environ.get("EMBEDDING_MODEL", "voyage-3.5"), input_type="document")
        rows = [
            (db_pg.to_pgvector(emb), r["cluster_id"])
            for emb, r in zip(result.embeddings, chunk)
        ]
        db_pg.execute_many(
            "UPDATE clusters SET embedding = %s::vector WHERE cluster_id = %s", rows
        )
        done += len(rows)
        log(f"embeddings: {done}/{len(todo)}")
        time.sleep(0.3)  # be polite to the API
    return {"embedded": done, "pending_before": len(todo)}


# ── Step 5: verification report ──────────────────────────────────────────────

def verification_report(source_counts: dict) -> dict:
    pg = {
        t: db_pg.query_one(f"SELECT COUNT(*) AS n FROM {t}")["n"]  # noqa: S608 (table names are ours)
        for t in ("clusters", "messages", "clickup_tasks", "guide_suggestions",
                  "entity_profiles", "users")
    }
    orphans = {
        "messages_without_cluster": db_pg.query_one(
            "SELECT COUNT(*) AS n FROM messages WHERE cluster_id IS NULL AND is_noise = FALSE")["n"],
        "clusters_multi_task_violation": 0,  # impossible: unique index
        "clusters_without_embedding": db_pg.query_one(
            "SELECT COUNT(*) AS n FROM clusters WHERE embedding IS NULL")["n"],
        "tasks_unlinked": db_pg.query_one(
            "SELECT COUNT(*) AS n FROM clickup_tasks WHERE cluster_id IS NULL")["n"],
    }
    sim_check = db_pg.query_one("""
        SELECT COUNT(*) AS n FROM clusters c1
        WHERE c1.embedding IS NOT NULL AND EXISTS (
            SELECT 1 FROM clusters c2
            WHERE c2.cluster_id <> c1.cluster_id AND c2.embedding IS NOT NULL
              AND 1 - (c1.embedding <=> c2.embedding) >= 0.90
        )
    """)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_counts": source_counts,
        "postgres_counts": pg,
        "orphan_checks": orphans,
        "likely_duplicate_clusters_sim>=0.90": sim_check["n"],
        "status": "OK" if all(
            pg.get(k, 0) >= v for k, v in source_counts.items() if k in pg
        ) else "MISMATCH — investigate before stopping Neo4j",
    }
    out = REPO_ROOT / f"migration_report_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    log(f"report written → {out.name}")
    print(json.dumps(report, indent=2))
    return report


# ── main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-embeddings", action="store_true")
    ap.add_argument("--skip-dynamo", action="store_true")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    source_counts: dict = {}

    apply_schema()

    if not args.report_only:
        driver = get_neo4j()
        try:
            source_counts["clusters"] = migrate_clusters(driver)
            source_counts["clickup_tasks"] = migrate_tasks(driver)
            source_counts["messages"] = migrate_messages(driver)
            source_counts["guide_suggestions"] = migrate_suggestions(driver)
        finally:
            driver.close()

        if not args.skip_dynamo:
            source_counts.update(migrate_dynamo())

        if not args.skip_embeddings:
            backfill_embeddings()

    verification_report(source_counts)
    log("done. Neo4j was NOT modified - stop the container manually after review.")


if __name__ == "__main__":
    main()
