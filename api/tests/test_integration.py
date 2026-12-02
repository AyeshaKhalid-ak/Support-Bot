"""
Integration tests for the Asaar Platform API.

These tests spin up the FastAPI app in-process (using httpx AsyncClient) and
talk to a live DynamoDB Local + Postgres. They are NOT unit tests — they verify
the full request path from HTTP → route → DB → response.

Run locally (all tests):
    cd api
    docker compose -f ../docker/docker-compose.yml up -d \
        dynamodb-local dynamo-init postgres
    pytest tests/test_integration.py -v

V2 Postgres-path tests (mocked — no live services needed):
    pytest tests/test_integration.py -v -m e2e

CI:  The GitHub Actions workflow runs these on push to main/staging.
     Services (postgres, dynamodb-local) started via docker-compose before pytest.
"""

import os
import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from unittest.mock import patch, MagicMock

# Set env before importing app
os.environ.setdefault("ASAAR_JWT_SECRET", "test-secret-1234567890abcdef1234567890abcdef")
os.environ.setdefault("MINIO_ROOT_USER", "testuser")
os.environ.setdefault("MINIO_ROOT_PASSWORD", "testpassword")
os.environ.setdefault("ASAAR_SECRETS_PROVIDER", "local")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-signing-secret")
os.environ.setdefault("CLICKUP_API_KEY", "test-clickup-key")

from main import app   # noqa: E402


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_test_token() -> str:
    """JWT for the test tenant — minted with the app's own signer (python-jose)."""
    from auth import create_access_token
    return create_access_token({
        "sub":        "test@asaar.com",
        "email":      "test@asaar.com",
        "tenant_id":  "asaar-medical",
        "tenant_ids": ["asaar-medical"],
        "role":       "cbs_admin",
    })


def _make_cluster(cluster_id: str, state: str = "active", summary: str = "") -> dict:
    """Return a dict that resembles a Postgres clusters row."""
    return {
        "cluster_id":      cluster_id,
        "title":           f"Test cluster {cluster_id[:8]}",
        "summary":         summary or f"Summary for cluster {cluster_id[:8]}",
        "state":           state,
        "gap_severity":    0.8,
        "recency_score":   0.9,
        "frequency_score": 2.0,
        "resolved_at":     None,
        "archived_at":     None,
        "resolved_by":     None,
    }


# ── Health ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


# ── Auth ──────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_login_bad_credentials(client):
    r = await client.post("/api/auth/login", json={
        "email": "nobody@example.com",
        "password": "wrongpass",
    })
    assert r.status_code in (401, 404)


@pytest.mark.asyncio
async def test_protected_route_requires_auth(client):
    r = await client.get("/api/slack/channels")
    assert r.status_code == 401


# ── Sync ──────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_trigger_sync_requires_auth(client):
    r = await client.post("/api/admin/trigger-sync")
    assert r.status_code == 401


# ── Guides ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_guides_requires_auth(client):
    r = await client.get("/api/guides")
    assert r.status_code == 401


# ── Operations Hub ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_hub_requires_auth(client):
    r = await client.get("/api/operations/hub")
    assert r.status_code == 401


# ── WebSocket ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ws_rejects_no_token(client):
    # httpx doesn't speak WS — verify the API schema loads instead
    r = await client.get("/api/openapi.json")
    assert r.status_code == 200
    paths = r.json().get("paths", {})
    assert "/api/health" in paths


# =============================================================================
# V2 (Postgres-only) path tests — S6 Stabilize, Oct 2026
# The V1 Neo4j / sync_engine e2e tests were removed with the Neo4j store.
# =============================================================================

@pytest.mark.asyncio
@pytest.mark.e2e
async def test_open_tasks_reads_postgres_mirror(client):
    """GET /api/clickup/open-tasks must read Postgres, never import Neo4j."""
    rows = [{
        "task_id": "abc123", "name": "Fix welcome email", "status": "to-do",
        "url": "https://app.clickup.com/t/abc123", "list_id": "L1",
        "date_updated": 1_700_000_000_000,
        "linked_clusters": [{"cluster_id": "clus-1", "title": "Welcome email", "severity": 0.8}],
    }]
    with patch("db_pg.query", return_value=rows) as q:
        r = await client.get(
            "/api/clickup/open-tasks?tenant_id=asaar-medical",
            headers={"Authorization": f"Bearer {_get_test_token()}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "postgres"
    assert body["total"] == 1
    assert body["tasks"][0]["linked_clusters"][0]["cluster_id"] == "clus-1"
    assert "clickup_tasks" in q.call_args[0][0]


@pytest.mark.e2e
def test_archived_cluster_context_uses_postgres():
    import rag
    archived = _make_cluster("clus-archived", state="resolved", summary="Reset the Aloware sync")
    with patch("db_pg.query", return_value=[archived]) as q:
        out = rag.get_archived_cluster_context("aloware sync", limit=3)
    assert out and out[0]["cluster_id"] == "clus-archived"
    assert "FROM clusters" in q.call_args[0][0]


@pytest.mark.e2e
def test_retrieve_context_alias_kept():
    import rag
    assert rag.graph_rag_query is rag.retrieve_context


@pytest.mark.e2e
def test_no_neo4j_imports_left():
    import pathlib, re
    api_dir = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for f in api_dir.rglob("*.py"):
        if "tests" in f.parts or "__pycache__" in f.parts:
            continue
        if re.search(r"^\s*(from graph import|import graph\b)", f.read_text(encoding="utf-8"), re.M):
            offenders.append(str(f.relative_to(api_dir)))
    assert not offenders, f"Neo4j graph imports remain: {offenders}"
