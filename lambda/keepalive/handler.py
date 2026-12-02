"""
keepalive/handler.py — Aurora Serverless v2 warm-up ping.

Aurora Serverless v2 auto-pauses after 5 minutes of inactivity.
Cold start after pause: 10–30 seconds — unacceptable for a Slack bot.

This Lambda runs every 4 minutes during business hours (9am–6pm ET, Mon–Fri)
via EventBridge (CloudWatch Events). It makes a trivial pgvector query to
keep Aurora warm.

Schedule (cron, US Eastern):
  cron(0/4 13-22 ? * MON-FRI *)    — 9am–6pm ET (UTC-4 in summer, UTC-5 in winter)
  Adjust the UTC offset seasonally if needed.

Cost: ~720 invocations/month — free tier covers this entirely.
"""

import json
import logging
import os
import time

import boto3
import psycopg2

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

_secrets_cache = {}
_pg_conn = None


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
            sslmode="require", connect_timeout=35,  # Allow extra time for cold start
        )
    return _pg_conn


def lambda_handler(event: dict, context) -> dict:
    """
    Ping Aurora with a trivial query to prevent auto-pause.
    Logs the round-trip time so we can monitor cold start frequency in CloudWatch.
    """
    start = time.time()
    status = "warm"

    try:
        conn = _get_pg_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()

        elapsed = time.time() - start

        # If it took more than 5 seconds, Aurora was resuming from pause
        if elapsed > 5:
            status = "cold_start"
            logger.warning(f"Aurora cold start detected — resume took {elapsed:.1f}s")
        else:
            logger.info(f"Aurora warm ping OK — {elapsed:.2f}s")

        return {
            "status": status,
            "latency_seconds": round(elapsed, 2),
            "timestamp": int(time.time()),
        }

    except Exception as e:
        elapsed = time.time() - start
        logger.error(f"Keepalive ping failed after {elapsed:.1f}s: {e}")
        # Reset connection on failure
        _pg_conn = None
        return {
            "status": "error",
            "error": str(e),
            "latency_seconds": round(elapsed, 2),
        }
