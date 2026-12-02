"""
create_neo4j_indexes.py
───────────────────────
Creates Neo4j indexes required for the Operations Hub ranked cluster query
to run in under 2 seconds with 50+ clusters.

Run once after the Neo4j container starts:

    pip install neo4j python-dotenv
    python scripts/create_neo4j_indexes.py

Idempotent — safe to re-run.  Uses IF NOT EXISTS where supported (Neo4j 5+).

Indexes created
───────────────
  Cluster(state)          — hub query filters on state = 'active'
  Cluster(gap_severity)   — hub query orders by gap_severity DESC
  Cluster(recency_score)  — hub ranking score = recency × frequency × gap
  Cluster(frequency_score)
  Cluster(cluster_id)     — detail lookups, resolve, presence writes
  SlackMessage(ts)        — sync engine cluster-linking sorts by ts
  SlackMessage(cluster_id)
  ClickUpTask(task_id)    — resolve and detail panel lookups
  GuideSuggestion(guide_name) — suggestions panel per-guide query
"""

import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

NEO4J_URI      = os.getenv("NEO4J_URI",      "neo4j://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")

if not NEO4J_PASSWORD:
    print("ERROR: NEO4J_PASSWORD not set in .env")
    sys.exit(1)

try:
    from neo4j import GraphDatabase
except ImportError:
    print("ERROR: neo4j driver not installed. Run: pip install neo4j")
    sys.exit(1)


# Each tuple is (index_name, label, property)
INDEXES = [
    # ── Cluster indexes ────────────────────────────────────────
    ("idx_cluster_state",          "Cluster", "state"),
    ("idx_cluster_gap_severity",   "Cluster", "gap_severity"),
    ("idx_cluster_recency_score",  "Cluster", "recency_score"),
    ("idx_cluster_frequency_score","Cluster", "frequency_score"),
    ("idx_cluster_cluster_id",     "Cluster", "cluster_id"),
    ("idx_cluster_archived_at",    "Cluster", "archived_at"),
    # ── SlackMessage indexes ───────────────────────────────────
    ("idx_slack_ts",               "SlackMessage", "ts"),
    ("idx_slack_cluster_id",       "SlackMessage", "cluster_id"),
    ("idx_slack_channel_id",       "SlackMessage", "channel_id"),
    # ── ClickUpTask indexes ────────────────────────────────────
    ("idx_cu_task_id",             "ClickUpTask",  "task_id"),
    ("idx_cu_status",              "ClickUpTask",  "status"),
    # ── GuideSuggestion indexes ────────────────────────────────
    ("idx_gs_guide_name",          "GuideSuggestion", "guide_name"),
    ("idx_gs_cluster_id",          "GuideSuggestion", "cluster_id"),
    ("idx_gs_state",               "GuideSuggestion", "state"),
]


def create_indexes(driver) -> tuple[int, int]:
    """Create all missing indexes. Returns (created, skipped)."""
    created = 0
    skipped = 0
    with driver.session() as session:
        # Fetch existing index names
        result   = session.run("SHOW INDEXES YIELD name")
        existing = {row["name"] for row in result}

        for name, label, prop in INDEXES:
            if name in existing:
                print(f"  ✓ {name} — already exists")
                skipped += 1
                continue
            cypher = (
                f"CREATE INDEX {name} IF NOT EXISTS "
                f"FOR (n:{label}) ON (n.{prop})"
            )
            session.run(cypher)
            print(f"  + {name}  ({label}.{prop})")
            created += 1

    return created, skipped


def wait_for_indexes(driver, timeout: int = 30):
    """Wait until all indexes reach ONLINE state."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        with driver.session() as session:
            result  = session.run("SHOW INDEXES YIELD name, state")
            pending = [row["name"] for row in result if row["state"] != "ONLINE"]
        if not pending:
            return
        print(f"  Waiting for {len(pending)} index(es) to come online...")
        time.sleep(2)
    print("  ⚠ Some indexes did not reach ONLINE state within the timeout.")


def main():
    print(f"\n📐 Asaar Medical — Neo4j Index Setup")
    print(f"   URI  : {NEO4J_URI}")
    print(f"   User : {NEO4J_USER}\n")

    # Connect with retry
    driver = None
    for attempt in range(1, 6):
        try:
            driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
            driver.verify_connectivity()
            print(f"  Connected on attempt {attempt}\n")
            break
        except Exception as e:
            print(f"  Attempt {attempt}/5 failed: {e}")
            if attempt < 5:
                time.sleep(3)
            else:
                print("ERROR: Could not connect to Neo4j — aborting.")
                sys.exit(1)

    created, skipped = create_indexes(driver)

    if created:
        print(f"\n  Waiting for new indexes to come online...")
        wait_for_indexes(driver)

    driver.close()

    print(f"\n── Summary ──────────────────────────────────────────────")
    print(f"   Indexes created : {created}")
    print(f"   Indexes skipped : {skipped} (already existed)")
    print(f"\n✅ Neo4j index setup complete.\n")


if __name__ == "__main__":
    main()
