"""
main.py -- FastAPI application factory.

Local dev:
  cd api && uvicorn main:app --reload --port 8000

Production (Lambda + Mangum):
  Entry point = handler.handler
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from routes.auth_routes     import router as auth_router
from routes.slack_routes    import router as slack_router
from routes.clickup_routes  import router as clickup_router
from routes.bot_routes      import router as bot_router
from routes.admin_routes    import router as admin_router
from routes.channels_routes import router as channels_router
from routes.tools_routes    import router as tools_router
from routes.guides_routes   import router as guides_router
from routes.operations_routes import router as operations_router
from routes.ws_routes       import router as ws_router
from routes.sentinel_routes import router as sentinel_router

# V2: Neo4j removed — Postgres (db_pg) is the single store
from db import ensure_table
import asyncio
import os
import threading

settings = get_settings()

app = FastAPI(
    title="Asaar Platform API",
    description="Multi-tenant AI support bot management for CBS clients",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(auth_router,     prefix="/api/auth",     tags=["auth"])
app.include_router(slack_router,    prefix="/api/slack",    tags=["slack"])
app.include_router(clickup_router,  prefix="/api/clickup",  tags=["clickup"])
app.include_router(bot_router,      prefix="/api/bot",      tags=["bot"])
app.include_router(admin_router,    prefix="/api/admin",    tags=["admin"])
app.include_router(channels_router, prefix="/api/channels", tags=["channels"])
app.include_router(tools_router,    prefix="/api/tools",    tags=["tools"])
app.include_router(guides_router,   prefix="/api/guides",   tags=["guides"])
app.include_router(operations_router, prefix="/api/operations", tags=["operations"])
app.include_router(ws_router,         prefix="/api/ws",         tags=["websocket"])
app.include_router(sentinel_router,   prefix="/api/sentinel",   tags=["sentinel"])

@app.on_event("startup")
async def startup_event():
    # Ensure DynamoDB table exists (auto-recreates if in-memory DynamoDB restarted)
    try:
        ensure_table()
    except Exception as e:
        print(f"DynamoDB table init warning: {e}")

    # V2: apply Postgres schema (idempotent — safe to re-run)
    try:
        import db_pg
        from pathlib import Path
        schema = Path(__file__).resolve().parents[1] / "docker" / "init" / "02_v2_schema.sql"
        if schema.exists():
            with db_pg.get_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(schema.read_text(encoding="utf-8"))
            print("V2 Postgres schema ensured.")
    except Exception as e:
        print(f"V2 schema init warning (may retry on next start): {e}")

    # V2 workers: ClickUp sync + guides worker on a 15-min cadence,
    # nightly cleanup + daily gap scan. Toggle with WORKERS_ENABLED=false.
    if os.environ.get("WORKERS_ENABLED", "true").lower() not in ("false", "0", "no"):
        t = threading.Thread(target=_run_workers_loop, daemon=True, name="v2-workers")
        t.start()
        print("V2 workers loop started (15-min cadence).")

    # S6-11: local live ingestion by read-only Slack polling. Toggle SLACK_POLL_ENABLED.
    if os.environ.get("SLACK_POLL_ENABLED", "false").lower() in ("true", "1", "yes"):
        from services import slack_poller
        threading.Thread(target=slack_poller.loop, daemon=True, name="slack-poller").start()
        print(f"Slack poller started (every {slack_poller.INTERVAL}s, read-only).")


def _run_workers_loop():
    import time as _time
    from services import clickup_sync, guides_worker, nightly_cleanup

    interval = int(os.environ.get("WORKERS_INTERVAL_SECONDS", "900"))
    runs = 0
    _time.sleep(20)  # let the app finish booting
    while True:
        runs += 1
        try:
            clickup_sync.run_once()
        except Exception as e:
            print(f"[workers] clickup_sync error: {e}")
        try:
            guides_worker.run_once()
        except Exception as e:
            print(f"[workers] guides_worker error: {e}")
        try:
            from services.sentinel import poller as sentinel_poller
            sentinel_poller.run_once()
        except Exception as e:
            print(f"[workers] sentinel error: {e}")
        if runs % 96 == 1:  # ~daily at 15-min cadence
            try:
                guides_worker.gap_scan()
                nightly_cleanup.main()
            except Exception as e:
                print(f"[workers] daily jobs error: {e}")
        _time.sleep(interval)


@app.get("/api/health", tags=["health"])
def health():
    return {"status": "ok", "service": "asaar-platform-api", "version": "v2"}
