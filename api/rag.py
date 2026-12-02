import os
import time
from typing import List

DB_URL = os.getenv("DATABASE_URL")
EMBED_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "voyage").lower()
VOYAGE_API_KEY = os.getenv("VOYAGE_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

def get_embeddings(texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    if EMBED_PROVIDER == "voyage":
        import voyageai
        client = voyageai.Client(api_key=VOYAGE_API_KEY)
        result = client.embed(texts, model=os.getenv("EMBEDDING_MODEL", "voyage-3.5"), input_type="document")
        return result.embeddings
    elif EMBED_PROVIDER == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.embeddings.create(input=texts, model="text-embedding-3-small")
        return [item.embedding for item in response.data]
    elif EMBED_PROVIDER == "none":
        # Local dev / offline mode: return empty embeddings.
        # Keyword (ILIKE) matching is used instead of vector similarity.
        print("EMBEDDING_PROVIDER=none — skipping vector embedding (local dev mode)")
        return [[] for _ in texts]
    else:
        raise ValueError(f"Unknown EMBEDDING_PROVIDER: {EMBED_PROVIDER}")

def extract_text(filename: str, file_bytes: bytes) -> str:
    ext = filename.lower().split('.')[-1]
    if ext in ['txt', 'md']:
        return file_bytes.decode('utf-8', errors='ignore')
    elif ext == 'pdf':
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(file_bytes))
        text = ""
        for page in reader.pages:
            text += page.extract_text() + "\n"
        return text
    elif ext in ['doc', 'docx']:
        import io
        import docx
        doc = docx.Document(io.BytesIO(file_bytes))
        return "\n".join([p.text for p in doc.paragraphs])
    else:
        # Fallback to pure decode
        return file_bytes.decode('utf-8', errors='ignore')

def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 200) -> List[str]:
    chunks = []
    start = 0
    text_len = len(text)
    while start < text_len:
        end = start + chunk_size
        chunks.append(text[start:end])
        start += (chunk_size - overlap)
    return chunks

def sync_document_to_db(filename: str, file_bytes: bytes):
    if not DB_URL:
        print("DATABASE_URL not set, skipping RAG sync.")
        return
        
    try:
        import psycopg2
    except ImportError:
        print("psycopg2-binary not installed, skipping RAG sync.")
        return

    text = extract_text(filename, file_bytes)
    if not text.strip():
        print(f"No text extracted from {filename}")
        return

    chunks = chunk_text(text)
    if not chunks:
        return

    # To avoid huge batches, let's embed in chunks of 10
    batch_size = 10
    all_embeddings = []
    try:
        for i in range(0, len(chunks), batch_size):
            batch = chunks[i:i+batch_size]
            all_embeddings.extend(get_embeddings(batch))
            time.sleep(0.5)
    except Exception as e:
        print(f"Embedding failed: {e}")
        return

    # Skip DB write when embeddings are empty (EMBEDDING_PROVIDER=none)
    if all_embeddings and all(len(e) == 0 for e in all_embeddings):
        print(f"Skipping Postgres write for {filename} — no embeddings (EMBEDDING_PROVIDER=none)")
        return

    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    try:
        # First remove old chunks for this document
        cur.execute("DELETE FROM document_chunks WHERE source_doc = %s", (filename,))
        
        # Insert new chunks
        for idx, (piece, embedding) in enumerate(zip(chunks, all_embeddings)):
            char_count = len(piece)
            token_estimate = char_count // 4
            cur.execute(
                """
                INSERT INTO document_chunks 
                (source_doc, chunk_index, chunk_text, embedding, char_count, token_estimate)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (filename, idx, piece, embedding, char_count, token_estimate)
            )
        conn.commit()
        print(f"Successfully synced {len(chunks)} chunks for {filename} to Postgres")
    except Exception as e:
        conn.rollback()
        print(f"Error syncing {filename} to Postgres: {e}")
    finally:
        cur.close()
        conn.close()

def retrieve_context(question: str, tenant_id: str = "asaar", top_k: int = 5) -> list[str]:
    """
    Core RAG retrieval (Postgres only — Neo4j removed in V2). Combines:
      1. Postgres — past/resolved clusters + recent Slack messages by keyword
      2. pgvector — cosine similarity on document_chunks (if embeddings available)
    Returns a ranked list of context strings for injection into Gemini prompts.
    """
    context_items: list[dict] = []
    keywords = [w for w in question.lower().split() if len(w) > 3][:5]

    # ── 1. Postgres: past clusters (resolutions are the best context) ────────
    try:
        import db_pg
        for kw in keywords[:3]:
            results = db_pg.query(
                """
                SELECT title, summary, state, resolved_by, resolution_note
                FROM clusters
                WHERE title ILIKE %s OR summary ILIKE %s
                ORDER BY updated_at DESC
                LIMIT 4
                """,
                (f"%{kw}%", f"%{kw}%"),
            )
            for r in (results or []):
                snippet = f"[Cluster | {r.get('state','?')}] {r.get('title','')} — {r.get('summary','')}"
                if r.get("resolution_note"):
                    snippet += f" (resolution: {r['resolution_note'][:200]})"
                elif r.get("resolved_by"):
                    snippet += f" (resolved by: {r['resolved_by']})"
                context_items.append({"text": snippet, "score": 1.0, "source": "pg_cluster"})
    except Exception as e:
        print(f"[RAG] Postgres cluster query failed: {e}")

    # ── 2. Postgres: recent Slack messages ───────────────────────────────────
    try:
        import db_pg
        for kw in keywords[:2]:
            results = db_pg.query(
                """
                SELECT text, COALESCE(user_name, user_id) AS "user", slack_ts AS ts
                FROM messages
                WHERE text ILIKE %s AND is_noise = FALSE
                ORDER BY slack_ts DESC
                LIMIT 3
                """,
                (f"%{kw}%",),
            )
            for r in (results or []):
                snippet = f"[Slack | {r.get('user','unknown')}] {(r.get('text') or '')[:300]}"
                context_items.append({"text": snippet, "score": 0.8, "source": "pg_slack"})
    except Exception as e:
        print(f"[RAG] Postgres Slack query failed: {e}")

    # ── 3. pgvector: cosine similarity on document_chunks ────────────────────
    if DB_URL and EMBED_PROVIDER != "none":
        try:
            import psycopg2
            q_embedding = get_embeddings([question])
            if q_embedding and q_embedding[0]:
                vec = q_embedding[0]
                conn = psycopg2.connect(DB_URL)
                cur = conn.cursor()
                try:
                    cur.execute(
                        """
                        SELECT chunk_text, source_doc,
                               1 - (embedding <=> %s::vector) AS similarity
                        FROM document_chunks
                        WHERE embedding IS NOT NULL
                        ORDER BY embedding <=> %s::vector
                        LIMIT %s
                        """,
                        (vec, vec, top_k)
                    )
                    for row in cur.fetchall():
                        chunk_text, source_doc, similarity = row
                        snippet = f"[Guide: {source_doc}] {chunk_text[:400]}"
                        context_items.append({"text": snippet, "score": float(similarity), "source": "pgvector"})
                finally:
                    cur.close()
                    conn.close()
        except Exception as e:
            print(f"[RAG] pgvector query failed: {e}")

    # ── Deduplicate + rank + return top_k ─────────────────────────────────────
    seen: set[str] = set()
    unique: list[dict] = []
    for item in sorted(context_items, key=lambda x: x["score"], reverse=True):
        key = item["text"][:80]
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return [item["text"] for item in unique[:top_k]]


# Backwards-compatible name (pre-V2 "Graph RAG"). Prefer retrieve_context().
graph_rag_query = retrieve_context

def get_archived_cluster_context(query_text: str, limit: int = 3) -> list:
    """
    Search archived/resolved clusters in Postgres as additional RAG context.
    Returns list of {title, summary, resolution_source} dicts.
    """
    try:
        import db_pg
        kw = f"%{query_text[:60]}%"
        results = db_pg.query(
            """
            SELECT title, summary, resolved_by, resolved_at
            FROM clusters
            WHERE state IN ('archived','resolved')
              AND (title ILIKE %s OR summary ILIKE %s)
            ORDER BY updated_at DESC
            LIMIT %s
            """,
            (kw, kw, limit),
        )
        return results if results else []
    except Exception as e:
        print(f"Archived cluster lookup failed: {e}")
        return []


def remove_document_from_db(filename: str):
    if not DB_URL:
        return
        
    try:
        import psycopg2
    except ImportError:
        return

    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM document_chunks WHERE source_doc = %s", (filename,))
        conn.commit()
        print(f"Removed document {filename} from Postgres")
    except Exception as e:
        conn.rollback()
        print(f"Error removing {filename} from Postgres: {e}")
    finally:
        cur.close()
        conn.close()
