#!/usr/bin/env bash
# bootstrap-secrets.sh — Create Secrets Manager entries for production.
# Run ONCE when setting up a new environment. Safe to re-run (update-secret is idempotent).
# Replace every <PLACEHOLDER> before running.
#
# Usage:
#   chmod +x bootstrap-secrets.sh
#   AWS_PROFILE=asaar ./bootstrap-secrets.sh

set -euo pipefail

REGION="us-east-1"

create_or_update() {
  local name="$1"
  local value="$2"
  if aws secretsmanager describe-secret --secret-id "$name" --region "$REGION" &>/dev/null; then
    echo "Updating $name"
    aws secretsmanager update-secret --secret-id "$name" --secret-string "$value" --region "$REGION"
  else
    echo "Creating $name"
    aws secretsmanager create-secret --name "$name" --secret-string "$value" --region "$REGION"
  fi
}

# ── Rotate all of these before running ───────────────────────────────────────

create_or_update "asaar/prod/jwt_secret"           "<GENERATE: python -c \"import secrets; print(secrets.token_hex(32))\">"
create_or_update "asaar/prod/slack_bot_token"      "xoxb-<ROTATE IN SLACK APP SETTINGS>"
create_or_update "asaar/prod/slack_signing_secret" "<ROTATE IN SLACK APP SETTINGS>"
create_or_update "asaar/prod/clickup_api_key"      "<ROTATE IN CLICKUP SETTINGS>"
create_or_update "asaar/prod/anthropic_api_key"    "sk-ant-<FROM ANTHROPIC CONSOLE>"
create_or_update "asaar/prod/voyage_api_key"       "<FROM VOYAGE AI CONSOLE>"
create_or_update "asaar/prod/neo4j_password"       "<STRONG RANDOM PASSWORD>"
create_or_update "asaar/prod/postgres_password"    "<STRONG RANDOM PASSWORD>"
create_or_update "asaar/prod/database_url"         "postgresql://asaar:<POSTGRES_PASSWORD>@<RDS_ENDPOINT>:5432/asaar_rag"

echo "All secrets created/updated in $REGION"
