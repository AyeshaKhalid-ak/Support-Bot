#!/usr/bin/env bash
# scripts/rclone_sync.sh
# ─────────────────────────────────────────────────────────────────────────────
# One-way sync: local Obsidian vault → S3 (asaar-obsidian-vault bucket)
#
# What it does:
#   • Uses rclone to sync only .md files from your Obsidian vault to S3
#   • Each sync triggers S3 ObjectCreated events → obsidian_ingestion Lambda
#   • Only changed/new files are uploaded (rclone's size+modtime check)
#   • Deletions are NOT propagated to S3 by default (safe for re-runs)
#
# Usage:
#   ./scripts/rclone_sync.sh [OPTIONS]
#
# Options:
#   --vault PATH      Override OBSIDIAN_VAULT_PATH env var
#   --bucket NAME     Override S3 bucket name (default: asaar-obsidian-vault)
#   --dry-run         Show what would be synced without uploading
#   --delete          Also delete S3 files removed from local vault
#   --verbose         Show each file being transferred
#
# Setup:
#   1. Install rclone: https://rclone.org/install/
#   2. Copy scripts/rclone.conf.example to ~/.config/rclone/rclone.conf
#   3. Fill in AWS credentials in the config (or use IAM role / env vars)
#   4. Set OBSIDIAN_VAULT_PATH env var or pass --vault flag
#   5. Run once manually to verify, then add to cron
#
# Cron (runs every 5 minutes):
#   */5 * * * * /path/to/Asaar/scripts/rclone_sync.sh >> /var/log/asaar_rclone.log 2>&1
#
# Required env vars:
#   OBSIDIAN_VAULT_PATH   — absolute path to Obsidian vault folder
#   AWS_REGION            — default us-east-1
#   (AWS creds via ~/.aws/credentials, env vars, or IAM role)
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── Defaults ──────────────────────────────────────────────────────────────────
VAULT_PATH="${OBSIDIAN_VAULT_PATH:-}"
BUCKET="${OBSIDIAN_S3_BUCKET:-asaar-obsidian-vault}"
AWS_REGION="${AWS_REGION:-us-east-1}"
DRY_RUN=false
DELETE_REMOVED=false
VERBOSE=false

# ── Argument parsing ──────────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
    case "$1" in
        --vault)    VAULT_PATH="$2"; shift 2 ;;
        --bucket)   BUCKET="$2";     shift 2 ;;
        --dry-run)  DRY_RUN=true;    shift   ;;
        --delete)   DELETE_REMOVED=true; shift ;;
        --verbose)  VERBOSE=true;    shift   ;;
        *) echo "Unknown option: $1"; exit 1  ;;
    esac
done

# ── Validation ────────────────────────────────────────────────────────────────
if [[ -z "$VAULT_PATH" ]]; then
    echo "ERROR: OBSIDIAN_VAULT_PATH not set. Use --vault or set the env var." >&2
    exit 1
fi

if [[ ! -d "$VAULT_PATH" ]]; then
    echo "ERROR: Vault path does not exist: $VAULT_PATH" >&2
    exit 1
fi

if ! command -v rclone &> /dev/null; then
    echo "ERROR: rclone not found. Install from https://rclone.org/install/" >&2
    exit 1
fi

# ── Build rclone command ──────────────────────────────────────────────────────
RCLONE_CMD=(
    rclone sync
    "$VAULT_PATH"
    "s3-asaar:${BUCKET}/notes/"
    --include "*.md"
    --exclude ".obsidian/**"
    --exclude ".trash/**"
    --exclude "**/.DS_Store"
    --s3-region "$AWS_REGION"
    --transfers 8
    --checkers 16
    --retries 3
    --log-level INFO
)

if $DRY_RUN;        then RCLONE_CMD+=(--dry-run);     fi
if $DELETE_REMOVED; then RCLONE_CMD+=(--delete-during); fi
if $VERBOSE;        then RCLONE_CMD+=(--progress);    fi

# ── Run ───────────────────────────────────────────────────────────────────────
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
echo "[${TIMESTAMP}] Starting Obsidian vault sync"
echo "  Vault:  $VAULT_PATH"
echo "  Bucket: s3://${BUCKET}/notes/"
echo "  Dry run: $DRY_RUN  Delete: $DELETE_REMOVED"

"${RCLONE_CMD[@]}"
STATUS=$?

TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
if [[ $STATUS -eq 0 ]]; then
    echo "[${TIMESTAMP}] ✅ Sync complete"
else
    echo "[${TIMESTAMP}] ❌ Sync failed (exit code $STATUS)" >&2
fi

exit $STATUS
