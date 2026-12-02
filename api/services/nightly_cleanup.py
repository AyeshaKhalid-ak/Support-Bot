"""
nightly_cleanup.py — V2 replacement for DynamoDB TTLs.

Postgres has no TTL, so expired ephemeral rows are swept here.
Run daily (cron / EventBridge), or invoke main() from any scheduler:

  python -m services.nightly_cleanup
"""

import logging

import db_pg

logger = logging.getLogger(__name__)

STATEMENTS = [
    ("presence", "DELETE FROM presence WHERE expires_at < NOW()"),
    ("session_state", "DELETE FROM session_state WHERE expires_at < NOW()"),
    ("sentinel_runs", "DELETE FROM sentinel_runs WHERE checked_at < NOW() - INTERVAL '90 days'"),
]


def main() -> dict:
    removed = {}
    for name, sql in STATEMENTS:
        try:
            removed[name] = db_pg.execute(sql)
        except Exception as exc:  # table may not exist yet — never crash the scheduler
            logger.warning("cleanup skipped for %s: %s", name, exc)
            removed[name] = -1
    logger.info("nightly cleanup: %s", removed)
    return removed


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(main())
