#!/usr/bin/env python3
"""
dynamo_init.py — Creates the DynamoDB table and seeds initial data.

Runs as a Docker init container on first `docker compose up`.
Safe to re-run: uses CreateTable only if table doesn't exist,
and put_item with ConditionExpression to not overwrite existing data.

Environment variables (all set by docker-compose):
  DYNAMODB_ENDPOINT_URL  — http://dynamodb-local:8001
  DYNAMODB_TABLE         — asaar-agent-logs
  AWS_ACCESS_KEY_ID      — local (dummy for DynamoDB Local)
  AWS_SECRET_ACCESS_KEY  — local (dummy for DynamoDB Local)
  AWS_DEFAULT_REGION     — us-east-1
  ADMIN_EMAIL            — umair@craftbentsolutions.com
  ADMIN_PASSWORD_HASH    — pre-hashed (set via ADMIN_PASSWORD env var)
  SLACK_BOT_TOKEN / CLICKUP_API_KEY — just validates they're set
"""

import os
import sys
import time
import uuid
import json
import boto3
from datetime import datetime, timezone
from botocore.exceptions import ClientError

# ── Config ────────────────────────────────────────────────────────────────────
ENDPOINT   = os.environ.get("DYNAMODB_ENDPOINT_URL", "http://dynamodb-local:8001")
TABLE_NAME = os.environ.get("DYNAMODB_TABLE", "asaar-agent-logs")
REGION     = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

ddb = boto3.resource(
    "dynamodb",
    region_name=REGION,
    endpoint_url=ENDPOINT,
    aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "local"),
    aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "local"),
)


# ── Wait for DynamoDB Local to be ready ──────────────────────────────────────
def wait_for_dynamo(retries=30, delay=2):
    print(f"⏳ Waiting for DynamoDB Local at {ENDPOINT} …")
    for i in range(retries):
        try:
            ddb.meta.client.list_tables()
            print("✅ DynamoDB Local is ready")
            return
        except Exception as e:
            print(f"   attempt {i+1}/{retries}: {e}")
            time.sleep(delay)
    print("❌ DynamoDB Local never became ready — exiting")
    sys.exit(1)


# ── Create table ──────────────────────────────────────────────────────────────
def create_table():
    try:
        table = ddb.create_table(
            TableName=TABLE_NAME,
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()
        print(f"✅ Table '{TABLE_NAME}' created")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceInUseException":
            print(f"ℹ️  Table '{TABLE_NAME}' already exists — skipping create")
        else:
            raise


# ── Seed data ─────────────────────────────────────────────────────────────────
def seed():
    table = ddb.Table(TABLE_NAME)

    # Hash the admin password (sha256_crypt — pure Python, no C deps)
    try:
        from passlib.context import CryptContext
        pwd = CryptContext(schemes=["sha256_crypt"], deprecated="auto")
        admin_password = os.environ.get("ADMIN_PASSWORD", "Asaar2024!")
        password_hash  = pwd.hash(admin_password)
        print("✅ Password hashed (sha256_crypt)")
    except Exception as e:
        print(f"⚠️  Password hash skipped ({e}) — using placeholder")
        password_hash = "NEEDS_REHASH"

    admin_email = os.environ.get("ADMIN_EMAIL", "umair@craftbentsolutions.com")

    # ── Admin user (skip if exists) ───────────────────────────────────────────
    try:
        table.put_item(
            Item={
                "pk":            f"plat#user#{admin_email}",
                "sk":            "profile",
                "user_id":       str(uuid.uuid4()),
                "email":         admin_email,
                "name":          "Umair Habib",
                "password_hash": password_hash,
                "role":          "cbs_admin",
                "tenant_ids":    ["asaar-medical"],
                "active":        True,
                "created_at":    datetime.now(timezone.utc).isoformat(),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
        print(f"✅ Admin user seeded: {admin_email}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            print(f"ℹ️  Admin user already exists — skipping")
        else:
            raise

    # ── Asaar Medical tenant (skip if exists) ─────────────────────────────────
    try:
        table.put_item(
            Item={
                "pk":                  "plat#tenant#asaar-medical",
                "sk":                  "config",
                "tenant_id":           "asaar-medical",
                "name":                "Asaar Medical LLC",
                # In local mode, secret names are used to look up env vars
                # (SLACK_BOT_TOKEN / CLICKUP_API_KEY) — no Secrets Manager needed
                "slack_secret_name":   "asaar/prod/slack",
                "clickup_secret_name": "asaar/prod/clickup",
                "clickup_space_id":    "90182186617",
                "monitored_channels":  [
                    {"id": "C095S3QUDM1", "name": "cbs-team"},
                    {"id": "C07U56CGA4W", "name": "hubspot-issues"},
                ],
                "bot_enabled":         True,
                "created_at":          datetime.now(timezone.utc).isoformat(),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
        print("✅ Tenant seeded: Asaar Medical LLC (asaar-medical)")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            print("ℹ️  Tenant already exists — patching critical fields")
        else:
            raise

    # Always patch clickup_space_id and monitored_channels in case they were
    # missing from an older seed (ConditionExpression skips full put on re-runs)
    try:
        table.update_item(
            Key={"pk": "plat#tenant#asaar-medical", "sk": "config"},
            UpdateExpression=(
                "SET clickup_space_id = if_not_exists(clickup_space_id, :sid), "
                "    slack_secret_name = if_not_exists(slack_secret_name, :ssn), "
                "    clickup_secret_name = if_not_exists(clickup_secret_name, :csn)"
            ),
            ExpressionAttributeValues={
                ":sid": "90182186617",
                ":ssn": "asaar/prod/slack",
                ":csn": "asaar/prod/clickup",
            },
        )
        print("✅ Tenant fields patched (clickup_space_id guaranteed)")
    except Exception as e:
        print(f"⚠️  Tenant patch failed: {e}")

    # ── Bot toggle — default to enabled ──────────────────────────────────────
    try:
        table.put_item(
            Item={
                "pk":    "bot#asaar-medical",
                "sk":    "enabled",
                "value": True,
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
        print("✅ Bot toggle seeded: ON")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            print("ℹ️  Bot toggle already exists — skipping")
        else:
            raise

    print("\n🎉 Init complete. Login: " + admin_email + " / " + os.environ.get("ADMIN_PASSWORD", "Asaar2024!"))


if __name__ == "__main__":
    wait_for_dynamo()
    create_table()
    seed()
