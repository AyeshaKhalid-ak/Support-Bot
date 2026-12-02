"""
seed_users.py — Bootstrap initial platform users and tenant config.

Run ONCE after the DynamoDB table exists and AWS credentials are set:
  cd api && python seed_users.py

To change a user's password afterwards:
  cd api && python seed_users.py change_password <email> <new_password>

To add a new user:
  cd api && python seed_users.py add_user <email> <name> <password> <role> <tenant_ids_csv>
  Example:
    python seed_users.py add_user arham@craftbentsolutions.com "Muhammad Arham" pass123 cbs_admin asaar-medical
"""

import os
import sys
import uuid
import boto3
from datetime import datetime, timezone
from passlib.context import CryptContext

TABLE    = os.environ.get("ASAAR_DYNAMODB_TABLE", "asaar-agent-logs")
REGION   = os.environ.get("ASAAR_AWS_REGION", "us-east-1")
ENDPOINT = os.environ.get("ASAAR_DYNAMODB_ENDPOINT_URL", "")   # empty → real AWS

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

_kwargs = {"region_name": REGION}
if ENDPOINT:
    _kwargs["endpoint_url"] = ENDPOINT
    print(f"ℹ️  Using DynamoDB Local at {ENDPOINT}")

ddb = boto3.resource("dynamodb", **_kwargs).Table(TABLE)


def seed():
    # ── CBS Admin ──────────────────────────────────────────────────────────────
    email = "umair@craftbentsolutions.com"
    ddb.put_item(Item={
        "pk":            f"plat#user#{email}",
        "sk":            "profile",
        "user_id":       str(uuid.uuid4()),
        "email":         email,
        "name":          "Umair Habib",
        "password_hash": pwd.hash("Asaar2024!"),   # ← change on first login
        "role":          "cbs_admin",
        "tenant_ids":    ["asaar-medical"],
        "active":        True,
        "created_at":    datetime.now(timezone.utc).isoformat(),
    })
    print(f"✅ CBS admin: {email}  (password: Asaar2024! — change immediately)")

    # ── Asaar Medical tenant ───────────────────────────────────────────────────
    ddb.put_item(Item={
        "pk":                   "plat#tenant#asaar-medical",
        "sk":                   "config",
        "tenant_id":            "asaar-medical",
        "name":                 "Asaar Medical LLC",
        "slack_secret_name":    "asaar/prod/slack",
        "clickup_secret_name":  "asaar/prod/clickup",
        "clickup_space_id":     "90182186617",
        "monitored_channels":   [
            {"id": "C095S3QUDM1", "name": "cbs-team"},
            {"id": "C07U56CGA4W", "name": "hubspot-issues"},
        ],
        "bot_enabled":          True,
        "created_at":           datetime.now(timezone.utc).isoformat(),
    })
    print("✅ Tenant: Asaar Medical LLC (asaar-medical)")

    print("\n⚠️  Change the default password before sharing with anyone.")
    print("   python seed_users.py change_password umair@craftbentsolutions.com <new_password>")


def change_password(email: str, new_password: str):
    ddb.update_item(
        Key={"pk": f"plat#user#{email}", "sk": "profile"},
        UpdateExpression="SET password_hash = :h",
        ExpressionAttributeValues={":h": pwd.hash(new_password)},
    )
    print(f"✅ Password updated for {email}")


def add_user(email: str, name: str, password: str, role: str, tenant_ids_csv: str):
    ids = [t.strip() for t in tenant_ids_csv.split(",") if t.strip()]
    ddb.put_item(Item={
        "pk":            f"plat#user#{email}",
        "sk":            "profile",
        "user_id":       str(uuid.uuid4()),
        "email":         email,
        "name":          name,
        "password_hash": pwd.hash(password),
        "role":          role,
        "tenant_ids":    ids,
        "active":        True,
        "created_at":    datetime.now(timezone.utc).isoformat(),
    })
    print(f"✅ User created: {email} ({role}) → tenants: {ids}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        seed()
    elif args[0] == "change_password" and len(args) == 3:
        change_password(args[1], args[2])
    elif args[0] == "add_user" and len(args) == 6:
        add_user(args[1], args[2], args[3], args[4], args[5])
    else:
        print(__doc__)
