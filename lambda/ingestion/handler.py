"""
ingestion/handler.py — S3 event → chunk → embed → pgvector.

Triggered by S3 ObjectCreated events on the asaar-guides bucket
(prefix: guides/).

Flow:
  1. S3 event fires when a guide is uploaded
  2. Download the file from S3
  3. Extract text (handles .txt, .md, .docx)
  4. Chunk into ~400-token segments with overlap
  5. Embed each chunk with Voyage AI (voyage-2, 1024 dims)
  6. Upsert into Aurora pgvector document_chunks table
  7. Log result to DynamoDB

To trigger manually (for initial load):
  python -c "
  import handler
  handler.lambda_handler({
    'Records': [{
      's3': {
        'bucket': {'name': 'asaar-medical-knowledge'},
        'object': {'key': 'guides/hubspot_guide.md'}
      }
    }]
  }, None)
  "
"""

import json
import logging
import os
import tempfile

import boto3
import psycopg2
import voyageai

from chunker import chunk_document

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
VOYAGE_BATCH_SIZE = 10  # Voyage AI recommended batch size

_secrets_cache = {}
_pg_conn = None
_voyage_client = None


# ── Secret loading ────────────────────────────────────────────────────────────

def _get_secret(secret_id: str) -> dict:
    if secret_id in _secrets_cache:
        return _secrets_cache[secret_id]
    client = boto3.client("secretsmanager", region_name=AWS_REGION)
    secret = client.get_secret_value(SecretId=secret_id)
    value = json.loads(secret["SecretString"])
    _secrets_cache[secret_id] = value
    return value


def _get_pg_conn():
    global _pg_conn
    if _pg_conn is None or _pg_conn.closed:
        db = _get_secret("asaar/prod/db")
        _pg_conn = psycopg2.connect(
            host=db["host"], port=db.get("port", 5432),
            dbname=db["dbname"], user=db["user"], password=db["password"],
            sslmode="require", connect_timeout=20,
        )
        _pg_conn.autocommit = False
    return _pg_conn


def _get_voyage_client():
    global _voyage_client
    if _voyage_client is None:
        api_key = _get_secret("asaar/prod/voyage")["api_key"]
        _voyage_client = voyageai.Client(api_key=api_key)
    return _voyage_client


# ── Text extraction ───────────────────────────────────────────────────────────

def _extract_text(file_path: str, filename: str) -> str:
    """Extract plain text from a file. Handles .md, .txt, .docx."""
    ext = filename.lower().rsplit(".", 1)[-1]

    if ext in ("md", "txt"):
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    if ext == "docx":
        try:
            import docx
            doc = docx.Document(file_path)
            return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except ImportError:
            logger.error("python-docx not installed — cannot extract .docx")
            raise

    raise ValueError(f"Unsupported file type: {ext}")


# ── Embedding ─────────────────────────────────────────────────────────────────

def _embed_chunks(chunks: list) -> list:
    """
    Embed all chunks using Voyage AI.
    Returns chunks with 'embedding' field added.
    """
    client = _get_voyage_client()
    texts = [c["text"] for c in chunks]

    embedded = []
    for i in range(0, len(texts), VOYAGE_BATCH_SIZE):
        batch_texts = texts[i:i + VOYAGE_BATCH_SIZE]
        result = client.embed(batch_texts, model="voyage-2", input_type="document")
        for j, embedding in enumerate(result.embeddings):
            chunk = chunks[i + j].copy()
            chunk["embedding"] = embedding
            embedded.append(chunk)
        logger.info(f"Embedded batch {i//VOYAGE_BATCH_SIZE + 1}: {len(batch_texts)} chunks")

    return embedded


# ── pgvector upsert ───────────────────────────────────────────────────────────

def _upsert_chunks(chunks_with_embeddings: list) -> int:
    """
    Upsert chunks into document_chunks table.
    Deletes existing chunks for this source_doc first, then inserts fresh ones.
    Returns the number of chunks inserted.
    """
    if not chunks_with_embeddings:
        return 0

    source_doc = chunks_with_embeddings[0]["source_doc"]
    conn = _get_pg_conn()

    try:
        with conn.cursor() as cur:
            # Remove stale chunks for this document
            cur.execute("DELETE FROM document_chunks WHERE source_doc = %s", (source_doc,))
            deleted = cur.rowcount
            logger.info(f"Deleted {deleted} stale chunks for {source_doc}")

            # Insert new chunks
            for chunk in chunks_with_embeddings:
                embedding_str = "[" + ",".join(str(x) for x in chunk["embedding"]) + "]"
                cur.execute(
                    """
                    INSERT INTO document_chunks (chunk_text, embedding, source_doc, section, chunk_index)
                    VALUES (%s, %s::vector, %s, %s, %s)
                    """,
                    (
                        chunk["text"],
                        embedding_str,
                        chunk["source_doc"],
                        chunk["section"],
                        chunk["chunk_index"],
                    )
                )

        conn.commit()
        logger.info(f"Inserted {len(chunks_with_embeddings)} chunks for {source_doc}")
        return len(chunks_with_embeddings)

    except Exception as e:
        conn.rollback()
        logger.error(f"pgvector upsert failed: {e}")
        raise


# ── Lambda handler ────────────────────────────────────────────────────────────

def lambda_handler(event: dict, context) -> dict:
    """
    Triggered by S3 ObjectCreated event.
    Processes one file per invocation.
    """
    s3_client = boto3.client("s3", region_name=AWS_REGION)
    processed = []
    errors = []

    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = record["s3"]["object"]["key"]
        filename = key.split("/")[-1]

        logger.info(f"Processing s3://{bucket}/{key}")

        try:
            # Download file to temp location
            with tempfile.NamedTemporaryFile(suffix=f"_{filename}", delete=False) as tmp:
                s3_client.download_fileobj(bucket, key, tmp)
                tmp_path = tmp.name

            # Extract text
            text = _extract_text(tmp_path, filename)
            if not text.strip():
                logger.warning(f"Empty text extracted from {key}")
                continue

            logger.info(f"Extracted {len(text)} chars from {filename}")

            # Chunk
            source_doc = filename.rsplit(".", 1)[0]  # Use filename without extension as source_doc
            chunks = chunk_document(text, source_doc)
            logger.info(f"Created {len(chunks)} chunks from {filename}")

            # Embed
            chunks_with_embeddings = _embed_chunks(chunks)

            # Upsert to pgvector
            count = _upsert_chunks(chunks_with_embeddings)

            processed.append({"key": key, "chunks": count})
            logger.info(f"✅ Done: {key} → {count} chunks embedded")

        except Exception as e:
            logger.error(f"Failed to process {key}: {e}", exc_info=True)
            errors.append({"key": key, "error": str(e)})

        finally:
            # Clean up temp file
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    return {
        "processed": processed,
        "errors": errors,
        "total_processed": len(processed),
        "total_errors": len(errors),
    }
