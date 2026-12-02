"""
upload_files.py
───────────────
Uploads all Asaar knowledge files from the local project folder
into the MinIO (local S3) buckets.

Usage:
    cd docker
    pip install boto3 python-dotenv
    python scripts/upload_files.py

Run this after:
    docker compose up -d        (starts MinIO)
    docker compose up minio-init (creates buckets)
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Load .env from docker/ directory
load_dotenv(Path(__file__).parent.parent / ".env")

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:
    print("ERROR: boto3 not installed. Run: pip install boto3 python-dotenv")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT_LOCAL", "localhost:9000")
MINIO_USER     = os.getenv("MINIO_ROOT_USER", "asaar_admin")
MINIO_PASS     = os.getenv("MINIO_ROOT_PASSWORD")
PROJECT_ROOT   = Path(__file__).parent.parent.parent  # → Asaar/

if not MINIO_PASS:
    print("ERROR: MINIO_ROOT_PASSWORD not set in .env")
    sys.exit(1)

# ── S3 client pointing at MinIO ───────────────────────────────
s3 = boto3.client(
    "s3",
    endpoint_url=f"http://{MINIO_ENDPOINT}",
    aws_access_key_id=MINIO_USER,
    aws_secret_access_key=MINIO_PASS,
    region_name="us-east-1",  # MinIO ignores this but boto3 requires it
)

# ── Files to upload ───────────────────────────────────────────
UPLOADS = [
    # (local path relative to PROJECT_ROOT, bucket, object key)

    # Guides — original source docs
    ("ASAAR Process Overview.docx",                             "asaar-guides", "source-docs/ASAAR Process Overview.docx"),
    ("ASAAR Medical — Sales Flow V2.docx",                      "asaar-guides", "source-docs/ASAAR Medical — Sales Flow V2.docx"),
    ("ASAAR Medical — User Guide 1.0.docx",                     "asaar-guides", "source-docs/ASAAR Medical — User Guide 1.0.docx"),
    ("ASAAR Medical — User Guide.docx",                         "asaar-guides", "source-docs/ASAAR Medical — User Guide.docx"),
    ("Contract Automations.docx",                               "asaar-guides", "source-docs/Contract Automations.docx"),
    ("Copy of ASAAR Medical — Sales Flow.docx",                 "asaar-guides", "source-docs/ASAAR Medical — Sales Flow V1.docx"),
    ("ASSAR Medical - Guide to HubSpot CRM and Contract Updates.docx", "asaar-guides", "source-docs/HubSpot CRM Guide.docx"),

    # Processed knowledge files (from files/ subfolder)
    ("files/guides_knowledge_base.md",   "asaar-guides",      "processed/guides_knowledge_base.md"),
    ("files/rag_dataset_qa_pairs.md",    "asaar-rag-dataset", "qa_pairs/rag_dataset_qa_pairs.md"),
    ("files/slack_audit_summary.md",     "asaar-slack",       "audits/slack_audit_summary.md"),
    ("files/clickup_audit_and_task_list.md", "asaar-clickup", "audits/clickup_audit_and_task_list.md"),
]

# ── Upload ────────────────────────────────────────────────────
def upload_file(local_path: Path, bucket: str, key: str) -> bool:
    if not local_path.exists():
        print(f"  ⚠  SKIP (not found): {local_path.name}")
        return False
    try:
        s3.upload_file(
            str(local_path),
            bucket,
            key,
            ExtraArgs={"ServerSideEncryption": "AES256"},
        )
        print(f"  ✅ {local_path.name} → s3://{bucket}/{key}")
        return True
    except ClientError as e:
        print(f"  ❌ FAILED: {local_path.name} — {e}")
        return False

def main():
    print("\n🚀 Asaar Medical — Uploading files to MinIO\n")
    print(f"   Endpoint : http://{MINIO_ENDPOINT}")
    print(f"   Project  : {PROJECT_ROOT}\n")

    # Verify MinIO is reachable
    try:
        s3.list_buckets()
        print("✅ MinIO connection OK\n")
    except Exception as e:
        print(f"❌ Cannot reach MinIO at {MINIO_ENDPOINT}")
        print(f"   Make sure docker compose is running: docker compose up -d")
        print(f"   Error: {e}")
        sys.exit(1)

    success = 0
    failed = 0
    skipped = 0

    for relative_path, bucket, key in UPLOADS:
        local_path = PROJECT_ROOT / relative_path
        result = upload_file(local_path, bucket, key)
        if result is True:
            success += 1
        elif result is False and not local_path.exists():
            skipped += 1
        else:
            failed += 1

    print(f"\n{'─'*50}")
    print(f"  Uploaded : {success}")
    print(f"  Skipped  : {skipped} (file not found locally)")
    print(f"  Failed   : {failed}")
    print(f"{'─'*50}")

    if success > 0:
        print(f"\n🎉 Files are now in MinIO.")
        print(f"   View them at: http://localhost:9001")
        print(f"   Login with credentials from your .env file\n")

if __name__ == "__main__":
    main()
