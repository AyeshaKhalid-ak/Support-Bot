"""
db.py — DynamoDB and Secrets Manager helpers.

All platform data lives under the 'plat#' key prefix in the existing
asaar-agent-logs table so it doesn't conflict with bot audit data.

Local dev mode (ASAAR_SECRETS_PROVIDER=local):
  - DynamoDB connects to DynamoDB Local via ASAAR_DYNAMODB_ENDPOINT_URL
  - get_secret() reads from env vars instead of AWS Secrets Manager
  - No AWS credentials needed beyond dummy values for DynamoDB Local

Production (ASAAR_SECRETS_PROVIDER=aws):
  - DynamoDB connects to real AWS
  - get_secret() calls AWS Secrets Manager
"""

import json
import os
import uuid
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError
from config import get_settings

_ddb_resource = None
_secrets_cache: dict = {}
_table_ensured: bool = False


def get_dynamodb():
    global _ddb_resource
    if _ddb_resource is None:
        s = get_settings()
        kwargs = {"region_name": s.aws_region}
        if s.dynamodb_endpoint_url:
            kwargs["endpoint_url"] = s.dynamodb_endpoint_url
        _ddb_resource = boto3.resource("dynamodb", **kwargs)
    return _ddb_resource


def get_table():
    return get_dynamodb().Table(get_settings().dynamodb_table)


# ── DynamoDB table auto-recovery ──────────────────────────────────────────────

def ensure_table():
    """
    Called once at startup.  When DynamoDB Local runs with -inMemory, all data
    is wiped on container restart.  This function re-creates the table and
    re-seeds the minimum required data (tenant config + bot toggle) if the table
    is missing, so the API never stays broken after a DynamoDB Local restart.

    Safe to call repeatedly — exits immediately if the table already exists.
    """
    global _table_ensured
    if _table_ensured:
        return

    table_name = get_settings().dynamodb_table
    client = get_dynamodb().meta.client

    try:
        client.describe_table(TableName=table_name)
        _table_ensured = True
        print(f"DynamoDB table '{table_name}' exists — skipping init.")
        return
    except ClientError as e:
        if e.response["Error"]["Code"] != "ResourceNotFoundException":
            print(f"DynamoDB describe_table error: {e}")
            return  # Some other error — don't crash startup

    # Table is gone (in-memory DynamoDB restart) — recreate and reseed
    print(f"DynamoDB table '{table_name}' missing — recreating…")
    try:
        _create_and_seed_table(table_name)
        _table_ensured = True
        print(f"DynamoDB table '{table_name}' recreated and seeded.")
    except Exception as ex:
        print(f"DynamoDB table recreation failed: {ex}")


def _create_and_seed_table(table_name: str):
    """Create the table schema and seed the critical tenant/bot rows."""
    ddb = get_dynamodb()
    table = ddb.create_table(
        TableName=table_name,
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

    now = datetime.now(timezone.utc).isoformat()

    # Tenant config
    table.put_item(Item={
        "pk":                  "plat#tenant#asaar-medical",
        "sk":                  "config",
        "tenant_id":           "asaar-medical",
        "name":                "Asaar Medical LLC",
        "slack_secret_name":   "asaar/prod/slack",
        "clickup_secret_name": "asaar/prod/clickup",
        "clickup_space_id":    "90182186617",
        "monitored_channels":  [
            {"id": "C095S3QUDM1", "name": "cbs-team"},
            {"id": "C07U56CGA4W", "name": "hubspot-issues"},
        ],
        "bot_enabled":  True,
        "created_at":   now,
    })

    # Bot toggle default
    table.put_item(Item={
        "pk":    "bot#asaar-medical",
        "sk":    "enabled",
        "value": True,
    })

    # Admin user (no password hash needed here — auth will fail gracefully without it)
    admin_email = os.environ.get("ADMIN_EMAIL", "umair@craftbentsolutions.com")
    table.put_item(Item={
        "pk":         f"plat#user#{admin_email}",
        "sk":         "profile",
        "user_id":    str(uuid.uuid4()),
        "email":      admin_email,
        "name":       "Umair Habib",
        "role":       "cbs_admin",
        "tenant_ids": ["asaar-medical"],
        "active":     True,
        "created_at": now,
        # Password hash is not seeded here — run dynamo_init.py to get proper auth
        "password_hash": "NEEDS_REHASH",
    })


# ── Secrets ───────────────────────────────────────────────────────────────────

def _get_local_secret(secret_name: str) -> dict:
    """
    Local dev: build credential dict from well-known env vars.
    No AWS Secrets Manager call needed.
    """
    name = secret_name.lower()
    if "slack" in name:
        return {
            "bot_token":      os.environ.get("SLACK_BOT_TOKEN", ""),
            "signing_secret": os.environ.get("SLACK_SIGNING_SECRET", ""),
        }
    if "clickup" in name:
        return {
            "api_key": os.environ.get("CLICKUP_API_KEY", ""),
        }
    # Generic fallback: SECRET_<NORMALIZED_NAME> env var containing JSON
    env_key = "SECRET_" + secret_name.upper().replace("/", "_").replace("-", "_")
    raw = os.environ.get(env_key, "{}")
    try:
        return json.loads(raw)
    except Exception:
        return {}


def get_secret(secret_name: str) -> dict:
    """Fetch and cache a secret. Uses env vars in local mode, Secrets Manager in prod."""
    if secret_name in _secrets_cache:
        return _secrets_cache[secret_name]

    if get_settings().secrets_provider == "local":
        value = _get_local_secret(secret_name)
        _secrets_cache[secret_name] = value
        return value

    # AWS Secrets Manager (production)
    client = boto3.client("secretsmanager", region_name=get_settings().aws_region)
    resp  = client.get_secret_value(SecretId=secret_name)
    value = json.loads(resp["SecretString"])
    _secrets_cache[secret_name] = value
    return value


# ── Tenant helpers ────────────────────────────────────────────────────────────

def get_tenant(tenant_id: str) -> dict | None:
    resp = get_table().get_item(
        Key={"pk": f"plat#tenant#{tenant_id}", "sk": "config"}
    )
    return resp.get("Item")


# ── User helpers ──────────────────────────────────────────────────────────────

def get_user_by_email(email: str) -> dict | None:
    resp = get_table().get_item(
        Key={"pk": f"plat#user#{email.lower()}", "sk": "profile"}
    )
    return resp.get("Item")


# ── Draft task CRUD ───────────────────────────────────────────────────────────

from boto3.dynamodb.conditions import Key, Attr


def create_draft_task(
    tenant_id: str,
    title: str,
    description: str,
    priority: str,
    cluster_id: str,
    source_slack_ids: list,
    created_by: str,
) -> dict:
    draft_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    item = {
        "pk": f"draft#{tenant_id}",
        "sk": f"task#{draft_id}",
        "draft_id": draft_id,
        "tenant_id": tenant_id,
        "title": title,
        "description": description,
        "priority": priority,
        "cluster_id": cluster_id,
        "source_slack_ids": source_slack_ids,
        "state": "draft",  # draft | approved | deleted
        "created_at": now,
        "created_by": created_by,
        "updated_at": now,
    }
    get_table().put_item(Item=item)
    return item


def get_draft_tasks(tenant_id: str) -> list:
    resp = get_table().query(
        KeyConditionExpression=Key("pk").eq(f"draft#{tenant_id}") & Key("sk").begins_with("task#"),
        FilterExpression=Attr("state").eq("draft"),
    )
    return resp.get("Items", [])


def update_draft_task(tenant_id: str, draft_id: str, updates: dict) -> bool:
    updates = dict(updates)
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    expr_parts = []
    values = {}
    names = {}
    for i, (k, v) in enumerate(updates.items()):
        placeholder = f":v{i}"
        name_placeholder = f"#n{i}"
        expr_parts.append(f"{name_placeholder} = {placeholder}")
        values[placeholder] = v
        names[name_placeholder] = k
    expr = "SET " + ", ".join(expr_parts)
    get_table().update_item(
        Key={"pk": f"draft#{tenant_id}", "sk": f"task#{draft_id}"},
        UpdateExpression=expr,
        ExpressionAttributeValues=values,
        ExpressionAttributeNames=names,
    )
    return True


def log_action(
    tenant_id: str,
    user_id: str,
    action_type: str,
    item_id: str,
    details: dict = None,
):
    now = datetime.now(timezone.utc)
    get_table().put_item(Item={
        "pk": f"audit#{tenant_id}",
        "sk": f"action#{now.isoformat()}#{str(uuid.uuid4())[:8]}",
        "tenant_id": tenant_id,
        "user_id": user_id,
        "action_type": action_type,
        "item_id": item_id,
        "details": details or {},
        "created_at": now.isoformat(),
    })


def get_audit_log(tenant_id: str, limit: int = 50) -> list:
    resp = get_table().query(
        KeyConditionExpression=Key("pk").eq(f"audit#{tenant_id}"),
        ScanIndexForward=False,
        Limit=limit,
    )
    return resp.get("Items", [])
