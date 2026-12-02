"""
ingestion/obsidian_ingestion.py — Obsidian vault → S3 → pgvector ingestion Lambda.

Triggered by S3 ObjectCreated events on the asaar-obsidian-vault bucket.
Only processes .md files; ignores everything else.

Obsidian-specific handling:
  • YAML frontmatter  — extract tags, aliases, title before chunking
  • Wikilinks         — [[Note Name]] → "Note Name"; [[file|label]] → "label"
  • Callouts          — > [!NOTE] ... → stripped
  • Dataview blocks   — ```dataview ... ``` → stripped
  • Internal tags     — #tag → stripped from body (stored in metadata)
  • Embed links       — ![[image.png]] → stripped

Flow:
  1. S3 ObjectCreated fires for a .md file in asaar-obsidian-vault
  2. Download the file
  3. Parse YAML frontmatter → tags, aliases, title
  4. Clean Obsidian syntax from body text
  5. Chunk with chunker.chunk_document()
  6. Embed with Voyage AI (voyage-2, 1024 dims)
  7. Upsert into Aurora pgvector document_chunks with enriched metadata
  8. Log to DynamoDB

Required env vars:
  AWS_REGION, OBSIDIAN_VAULT_BUCKET (default: asaar-obsidian-vault)

Required secrets (Secrets Manager):
  asaar/prod/db        — { host, port, dbname, user, password }
  asaar/prod/voyage    — { api_key }
"""

import json
import logging
import os
import re
import tempfile
from typing import Optional

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AWS_REGION            = os.environ.get("AWS_REGION", "us-east-1")
OBSIDIAN_VAULT_BUCKET = os.environ.get("OBSIDIAN_VAULT_BUCKET", "asaar-obsidian-vault")
VOYAGE_BATCH_SIZE     = 10

_secrets_cache: dict   = {}
_pg_conn               = None
_voyage_client         = None


# ── Secrets / connections ─────────────────────────────────────────────────────

def _get_secret(secret_id: str) -> dict:
    if secret_id in _secrets_cache:
        return _secrets_cache[secret_id]
    client = boto3.client("secretsmanager", region_name=AWS_REGION)
    value  = json.loads(client.get_secret_value(SecretId=secret_id)["SecretString"])
    _secrets_cache[secret_id] = value
    return value


def _get_pg_conn():
    global _pg_conn
    if _pg_conn is None or _pg_conn.closed:
        import psycopg2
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
        import voyageai
        api_key      = _get_secret("asaar/prod/voyage")["api_key"]
        _voyage_client = voyageai.Client(api_key=api_key)
    return _voyage_client


# ── Obsidian markdown parsing ─────────────────────────────────────────────────

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_WIKILINK_RE    = re.compile(r"!\[\[([^\]]+)\]\]|\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_CALLOUT_RE     = re.compile(r"^>\s*\[!.*?\].*\n(^>.*\n)*", re.MULTILINE)
_DATAVIEW_RE    = re.compile(r"```dataview.*?```", re.DOTALL | re.IGNORECASE)
_INLINE_TAG_RE  = re.compile(r"(?<!\w)#[a-zA-Z][a-zA-Z0-9_/-]*")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")


def parse_frontmatter(raw: str) -> tuple[dict, str]:
    """
    Extract YAML frontmatter from an Obsidian note.

    Returns (metadata_dict, body_without_frontmatter).
    If no frontmatter is found returns ({}, raw).

    Handles the minimal YAML subset Obsidian uses:
      tags: [tag1, tag2]   or   tags:\n  - tag1
      aliases: [name1]
      title: "My Note"
      status: active
    """
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        return {}, raw

    fm_text = match.group(1)
    body    = raw[match.end():]
    meta    = {}

    for line in fm_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key   = key.strip().lower()
        value = value.strip()

        # List values: [tag1, tag2] or - tag1
        if value.startswith("[") and value.endswith("]"):
            items = [v.strip().strip('"').strip("'")
                     for v in value[1:-1].split(",") if v.strip()]
            meta[key] = items
        elif value.startswith("- "):
            meta[key] = [value[2:].strip()]
        elif value:
            meta[key] = value.strip('"').strip("'")

    # Collect multi-line list values (- item under a key:)
    current_key = None
    list_buf: list = []
    for line in fm_text.splitlines():
        stripped = line.strip()
        if ":" in stripped and not stripped.startswith("-"):
            if current_key and list_buf:
                meta[current_key] = list_buf
            current_key = stripped.split(":")[0].strip().lower()
            list_buf    = []
        elif stripped.startswith("- ") and current_key:
            list_buf.append(stripped[2:].strip())
    if current_key and list_buf and current_key not in meta:
        meta[current_key] = list_buf

    return meta, body


def clean_obsidian_markdown(text: str) -> str:
    """
    Remove Obsidian-specific syntax so the text is plain prose.

    Order matters:
      1. Dataview code blocks first (longest match first)
      2. Callouts (> [!TYPE] blocks)
      3. Embed links ![[file]] → ''
      4. Wikilinks [[file|label]] → label, [[file]] → file
      5. Inline tags #tag → ''
      6. Collapse multiple blank lines
    """
    # 1. Dataview blocks
    text = _DATAVIEW_RE.sub("", text)
    # 2. Callouts
    text = _CALLOUT_RE.sub("", text)
    # 3 & 4. Wikilinks + embeds
    def _replace_wikilink(m: re.Match) -> str:
        if m.group(1):            # embed ![[file]]
            return ""
        label = m.group(3)        # [[file|label]] → label
        note  = m.group(2)        # [[file]]       → file
        return (label or note).replace("-", " ").replace("_", " ")
    text = _WIKILINK_RE.sub(_replace_wikilink, text)
    # 5. Inline tags
    text = _INLINE_TAG_RE.sub("", text)
    # 6. Tidy whitespace
    text = _MULTI_BLANK_RE.sub("\n\n", text)
    return text.strip()


def extract_inline_tags(text: str) -> list:
    """Return all #tag values found in the note body (before cleaning)."""
    return [m.lstrip("#") for m in _INLINE_TAG_RE.findall(text)]


# ── Embedding ─────────────────────────────────────────────────────────────────

def embed_chunks(chunks: list) -> list:
    """Add 'embedding' field to each chunk dict. Returns enriched list."""
    client = _get_voyage_client()
    texts  = [c["text"] for c in chunks]
    result_chunks = []

    for i in range(0, len(texts), VOYAGE_BATCH_SIZE):
        batch = texts[i:i + VOYAGE_BATCH_SIZE]
        resp  = client.embed(batch, model="voyage-2", input_type="document")
        for j, embedding in enumerate(resp.embeddings):
            c = chunks[i + j].copy()
            c["embedding"] = embedding
            result_chunks.append(c)
        logger.info(f"Embedded Obsidian batch {i // VOYAGE_BATCH_SIZE + 1}: {len(batch)} chunks")

    return result_chunks


# ── pgvector upsert ───────────────────────────────────────────────────────────

def upsert_chunks(chunks: list, vault_path: str, tags: list) -> int:
    """
    Delete-then-insert chunks for this vault_path into document_chunks.
    Stores tags as a pipe-delimited string in the section field prefix.
    Returns chunk count.
    """
    if not chunks:
        return 0

    import psycopg2
    source_doc = chunks[0]["source_doc"]
    conn       = _get_pg_conn()
    tags_str   = "|".join(tags) if tags else ""

    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM document_chunks WHERE source_doc = %s", (source_doc,))
            logger.info(f"Cleared {cur.rowcount} stale chunks for {source_doc}")

            for chunk in chunks:
                embedding_str = "[" + ",".join(str(x) for x in chunk["embedding"]) + "]"
                # Encode tags into section field: "tags:hubspot|crm > Section Title"
                section = chunk["section"]
                if tags_str:
                    section = f"tags:{tags_str} > {section}"

                cur.execute(
                    """
                    INSERT INTO document_chunks
                        (chunk_text, embedding, source_doc, section, chunk_index)
                    VALUES (%s, %s::vector, %s, %s, %s)
                    """,
                    (chunk["text"], embedding_str, source_doc, section, chunk["chunk_index"]),
                )

        conn.commit()
        logger.info(f"Inserted {len(chunks)} chunks for {source_doc} (vault: {vault_path})")
        return len(chunks)

    except Exception as e:
        conn.rollback()
        logger.error(f"upsert_chunks failed for {source_doc}: {e}")
        raise


# ── Core processing ───────────────────────────────────────────────────────────

def process_obsidian_file(
    raw_text: str,
    vault_path: str,
) -> dict:
    """
    Full Obsidian processing pipeline (pure logic — no I/O).
    Returns dict with metadata, cleaned_text, chunks (without embeddings).
    """
    from chunker import chunk_document

    # 1. Parse frontmatter
    meta, body = parse_frontmatter(raw_text)

    # 2. Collect tags from frontmatter + inline body tags
    fm_tags     = meta.get("tags", [])
    if isinstance(fm_tags, str):
        fm_tags = [fm_tags]
    body_tags   = extract_inline_tags(body)
    all_tags    = list(dict.fromkeys(fm_tags + body_tags))   # dedup, preserve order

    # 3. Clean Obsidian syntax
    clean_text = clean_obsidian_markdown(body)

    # 4. Build source_doc name from vault path (strip prefix + extension)
    #    e.g. "notes/HubSpot Guide.md" → "HubSpot Guide"
    filename   = vault_path.split("/")[-1]
    source_doc = filename.rsplit(".", 1)[0] if "." in filename else filename

    # Prepend frontmatter title to body if different from filename
    title = meta.get("title", "")
    if title and title.lower() != source_doc.lower():
        clean_text = f"# {title}\n\n{clean_text}"

    # 5. Chunk
    chunks = chunk_document(clean_text, source_doc)

    return {
        "source_doc": source_doc,
        "vault_path": vault_path,
        "tags":       all_tags,
        "aliases":    meta.get("aliases", []),
        "title":      title or source_doc,
        "chunks":     chunks,
        "meta":       meta,
    }


# ── Lambda handler ────────────────────────────────────────────────────────────

def lambda_handler(event: dict, context) -> dict:
    """
    S3 ObjectCreated trigger. Processes one .md file per record.
    Non-.md files are skipped silently.
    """
    s3_client = boto3.client("s3", region_name=AWS_REGION)
    processed = []
    errors    = []

    for record in event.get("Records", []):
        bucket    = record["s3"]["bucket"]["name"]
        vault_path = record["s3"]["object"]["key"]

        # Only Obsidian markdown files
        if not vault_path.lower().endswith(".md"):
            logger.info(f"Skipping non-.md file: {vault_path}")
            continue

        logger.info(f"Processing Obsidian note: s3://{bucket}/{vault_path}")

        tmp_path: Optional[str] = None
        try:
            # Download
            with tempfile.NamedTemporaryFile(
                suffix=".md", delete=False
            ) as tmp:
                s3_client.download_fileobj(bucket, vault_path, tmp)
                tmp_path = tmp.name

            with open(tmp_path, "r", encoding="utf-8", errors="replace") as f:
                raw_text = f.read()

            if not raw_text.strip():
                logger.warning(f"Empty file: {vault_path}")
                continue

            # Process
            result = process_obsidian_file(raw_text, vault_path)

            if not result["chunks"]:
                logger.warning(f"No chunks produced for {vault_path}")
                continue

            # Embed
            chunks_with_embeddings = embed_chunks(result["chunks"])

            # Upsert
            count = upsert_chunks(
                chunks_with_embeddings,
                vault_path=vault_path,
                tags=result["tags"],
            )

            processed.append({
                "vault_path": vault_path,
                "source_doc": result["source_doc"],
                "tags":       result["tags"],
                "chunks":     count,
            })
            logger.info(
                f"✅ {vault_path} → {count} chunks "
                f"(tags: {result['tags']})"
            )

        except Exception as e:
            logger.error(f"Failed {vault_path}: {e}", exc_info=True)
            errors.append({"vault_path": vault_path, "error": str(e)})

        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    return {
        "processed":       processed,
        "errors":          errors,
        "total_processed": len(processed),
        "total_errors":    len(errors),
    }
