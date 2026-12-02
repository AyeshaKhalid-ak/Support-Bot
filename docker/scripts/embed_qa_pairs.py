"""
embed_qa_pairs.py
─────────────────
Phase 1: Reads Q&A pairs from Postgres (seeded by 01_schema.sql), generates
         embeddings, and writes them back.

Phase 2: Pulls archived Cluster summaries from Neo4j and upserts them into
         the document_chunks table so the RAG pipeline can retrieve them via
         pgvector similarity search (in addition to the direct Neo4j lookup in
         rag.py:get_archived_cluster_context).

Usage:
    pip install psycopg2-binary voyageai openai python-dotenv neo4j
    python scripts/embed_qa_pairs.py

Run after:
    docker compose up -d        (starts Postgres + Neo4j)
    upload_files.py             (optional — schema already seeded)
"""

import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

try:
    import psycopg2
    from psycopg2.extras import execute_values
except ImportError:
    print("ERROR: psycopg2-binary not installed. Run: pip install psycopg2-binary")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────
DB_URL            = os.getenv("DATABASE_URL")
EMBED_PROVIDER    = os.getenv("EMBEDDING_PROVIDER", "voyage").lower()
VOYAGE_API_KEY    = os.getenv("VOYAGE_API_KEY")
OPENAI_API_KEY    = os.getenv("OPENAI_API_KEY")
NEO4J_URI         = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
NEO4J_USER        = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD    = os.getenv("NEO4J_PASSWORD", "")

if not DB_URL:
    print("ERROR: DATABASE_URL not set in .env")
    sys.exit(1)

# ── Embedding function ────────────────────────────────────────
def get_embeddings(texts: list[str]) -> list[list[float]]:
    if EMBED_PROVIDER == "voyage":
        try:
            import voyageai
        except ImportError:
            print("ERROR: voyageai not installed. Run: pip install voyageai")
            sys.exit(1)
        client = voyageai.Client(api_key=VOYAGE_API_KEY)
        result = client.embed(texts, model="voyage-2", input_type="document")
        return result.embeddings

    elif EMBED_PROVIDER == "openai":
        try:
            from openai import OpenAI
        except ImportError:
            print("ERROR: openai not installed. Run: pip install openai")
            sys.exit(1)
        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.embeddings.create(input=texts, model="text-embedding-3-small")
        return [item.embedding for item in response.data]

    else:
        raise ValueError(f"Unknown EMBEDDING_PROVIDER: {EMBED_PROVIDER}")

# ── Helpers ───────────────────────────────────────────────────
def _embed_in_batches(texts: list[str], batch_size: int = 10) -> list[list[float]]:
    """Embed a list of texts in batches, with a courtesy pause between batches."""
    all_embeddings: list[list[float]] = []
    total_batches = (len(texts) - 1) // batch_size + 1
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        batch_num = i // batch_size + 1
        print(f"  Embedding batch {batch_num}/{total_batches} ({len(batch)} items)...")
        all_embeddings.extend(get_embeddings(batch))
        time.sleep(0.5)
    return all_embeddings


# ── Phase 1: Q&A pairs ────────────────────────────────────────
def embed_qa_pairs(cur, conn) -> int:
    """Embed any Q&A pairs that don't yet have embeddings. Returns count embedded."""
    cur.execute("SELECT id, question FROM qa_pairs WHERE embedding IS NULL")
    rows = cur.fetchall()
    if not rows:
        print("  ✅ All Q&A pairs already have embeddings — skipping.\n")
        return 0

    print(f"  Found {len(rows)} Q&A pairs without embeddings.\n")
    ids       = [r[0] for r in rows]
    questions = [r[1] for r in rows]
    embeddings = _embed_in_batches(questions)

    print("\n  Writing embeddings to Postgres...")
    for qa_id, emb in zip(ids, embeddings):
        cur.execute("UPDATE qa_pairs SET embedding = %s WHERE id = %s", (emb, qa_id))
    conn.commit()
    return len(ids)


# ── Phase 2: Archived cluster summaries ───────────────────────
def embed_archived_clusters(cur, conn) -> int:
    """
    Pull archived Cluster nodes from Neo4j, embed their summaries, and upsert
    into document_chunks so the RAG pgvector search can retrieve them.

    Idempotent: clusters already present in document_chunks (matched by
    source_doc = 'cluster:<cluster_id>') are skipped unless the summary changed.
    """
    if not NEO4J_PASSWORD:
        print("  ⚠ NEO4J_PASSWORD not set — skipping archived cluster embedding.\n")
        return 0

    try:
        from neo4j import GraphDatabase
    except ImportError:
        print("  ⚠ neo4j driver not installed (pip install neo4j) — skipping.\n")
        return 0

    driver = None
    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        driver.verify_connectivity()
    except Exception as e:
        print(f"  ⚠ Cannot connect to Neo4j ({e}) — skipping archived cluster embedding.\n")
        if driver:
            driver.close()
        return 0

    # Fetch archived clusters that have a summary
    cypher = """
        MATCH (c:Cluster {state: 'archived'})
        WHERE c.summary IS NOT NULL AND c.summary <> ''
        RETURN c.cluster_id AS cluster_id,
               c.title      AS title,
               c.summary    AS summary,
               c.archived_at AS archived_at
        ORDER BY c.archived_at DESC
        LIMIT 500
    """
    with driver.session() as session:
        records = session.run(cypher).data()
    driver.close()

    if not records:
        print("  ✅ No archived clusters with summaries found — nothing to embed.\n")
        return 0

    print(f"  Found {len(records)} archived clusters to embed.\n")

    # Determine which are new / changed by comparing against document_chunks
    source_docs = [f"cluster:{r['cluster_id']}" for r in records]
    cur.execute(
        "SELECT source_doc, chunk_text FROM document_chunks WHERE source_doc = ANY(%s)",
        (source_docs,)
    )
    existing: dict[str, str] = {row[0]: row[1] for row in cur.fetchall()}

    to_embed = [
        r for r in records
        if existing.get(f"cluster:{r['cluster_id']}") != r["summary"]
    ]

    if not to_embed:
        print("  ✅ All archived cluster embeddings are up to date — skipping.\n")
        return 0

    print(f"  {len(to_embed)} clusters need (re-)embedding.\n")

    # Embed summaries
    summaries  = [r["summary"] for r in to_embed]
    embeddings = _embed_in_batches(summaries)

    # Upsert into document_chunks
    print("\n  Upserting into document_chunks...")
    for record, emb in zip(to_embed, embeddings):
        source_doc = f"cluster:{record['cluster_id']}"
        cur.execute(
            """
            INSERT INTO document_chunks
                (source_doc, section, chunk_index, chunk_text, embedding,
                 char_count, token_estimate)
            VALUES (%s, %s, 0, %s, %s, %s, %s)
            ON CONFLICT (source_doc, chunk_index)
            DO UPDATE SET
                chunk_text     = EXCLUDED.chunk_text,
                embedding      = EXCLUDED.embedding,
                char_count     = EXCLUDED.char_count,
                token_estimate = EXCLUDED.token_estimate,
                updated_at     = NOW()
            """,
            (
                source_doc,
                record.get("title") or "Archived Cluster",
                record["summary"],
                emb,
                len(record["summary"]),
                len(record["summary"]) // 4,  # rough token estimate
            )
        )
    conn.commit()
    return len(to_embed)


# ── Main ──────────────────────────────────────────────────────
def main():
    print(f"\n🔢 Asaar Medical — Embedding Pipeline")
    print(f"   Provider : {EMBED_PROVIDER}")
    print(f"   Database : {DB_URL.split('@')[-1]}")   # hide credentials
    print(f"   Neo4j    : {NEO4J_URI}\n")

    conn = psycopg2.connect(DB_URL)
    cur  = conn.cursor()

    # ── Phase 1: Q&A pairs ────────────────────────────────────
    print("── Phase 1: Q&A pairs ──────────────────────────────────")
    qa_count = embed_qa_pairs(cur, conn)

    # ── Phase 2: Archived cluster summaries ───────────────────
    print("── Phase 2: Archived cluster summaries ─────────────────")
    cluster_count = embed_archived_clusters(cur, conn)

    # ── Summary ────────────────────────────────────────────────
    cur.execute("SELECT COUNT(*) FROM qa_pairs WHERE embedding IS NOT NULL")
    qa_embedded = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM qa_pairs")
    qa_total = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM document_chunks WHERE source_doc LIKE 'cluster:%'")
    cluster_chunks = cur.fetchone()[0]

    cur.close()
    conn.close()

    print("\n── Summary ──────────────────────────────────────────────")
    print(f"   Q&A pairs embedded this run : {qa_count}")
    print(f"   Q&A pairs total             : {qa_embedded}/{qa_total}")
    print(f"   Cluster chunks newly written: {cluster_count}")
    print(f"   Cluster chunks in pgvector  : {cluster_chunks}")
    print("\n✅ Embedding pipeline complete.\n")


if __name__ == "__main__":
    main()
