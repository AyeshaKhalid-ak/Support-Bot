# Asaar Support Intelligence Platform — Sprint Plan
**Version:** 1.0  
**Date:** 2026-06-11  
**Reference:** asaar_platform_prd.md  
**Team:** CBS Engineering (Umair + team)  
**Sprint length:** 1 week

---

## Assumptions

- 1 developer (Umair) + occasional support from the team
- ~30 hours of engineering capacity per sprint
- API keys (Anthropic, Voyage) are **not required to start Sprint 1** — schema, DynamoDB, and endpoint tasks (1.1, 1.2, 1.5–1.9) need no keys. For the AI/embedding tasks (1.3, 1.4, 1.10), use **Ollama locally** (`qwen2.5-coder:7b-instruct`) as a temporary drop-in until the Anthropic account is restored. If an OpenAI key is available, swap `EMBEDDING_PROVIDER=openai` in `.env` to unblock Voyage-dependent tasks. Real keys slot in without code changes when ready.
- Docker stack is running locally (DynamoDB, MinIO, Postgres/pgvector, Neo4j, FastAPI, React)
- Existing code is not deleted — it is refactored and extended

---

## Sprint 1 — The Brain
**Goal:** Replace the flat `Issue` model with `Cluster` nodes. Sync engine produces ranked, stateful clusters. Archival pipeline works end-to-end.

**Definition of Done:** A Slack message arrives → sync engine creates/updates a Cluster in Neo4j with correct state → resolving a cluster archives it and makes it queryable via pgvector.

### Tasks

| # | Task | Est. | Notes |
|---|------|------|-------|
| 1.1 | Migrate Neo4j schema: rename `Issue` → `Cluster`, add `state`, `gap_severity`, `recency_score`, `frequency_score`, `resolved_at`, `archived_at`, `resolved_by` fields | 3h | Write a migration script; don't wipe existing data |
| 1.2 | Add new Neo4j relationships: `GuideSuggestion` node + `SUGGESTED_FOR` → `Cluster` | 2h | New node type, no existing data to migrate |
| 1.3 | Update `sync_engine.py`: produce `Cluster` nodes instead of `Issue`, compute `gap_severity` (Slack activity with no task + no guide coverage = high) | 5h | Core logic change |
| 1.4 | Update `sync_engine.py`: check `document_chunks` (pgvector) to determine guide coverage for a cluster topic — if no chunks match, set `gap_severity` high | 3h | Requires Voyage API key to be active |
| 1.5 | Add cluster ranking query to `operations_routes.py`: `score = recency × frequency × gap_severity`, return ranked list | 3h | Replace existing flat `MATCH (i:Issue)` query |
| 1.6 | Add cluster resolution endpoint: `POST /api/clusters/{id}/resolve` — sets state to `resolved`, logs event to DynamoDB | 2h | New route in `operations_routes.py` |
| 1.7 | Add archival job: clusters in `resolved` state for >1h move to `archived` — run in the sync loop | 2h | Simple state machine in `sync_engine.py` |
| 1.8 | Add DynamoDB draft task schema: `pk=draft#{tenant_id}`, `sk=task#{draft_id}` | 2h | New item type, no route yet |
| 1.9 | Update `db.py` with helpers for draft task CRUD | 2h | |
| 1.10 | Update `embed_qa_pairs.py` and `rag.py` to query archived cluster summaries as additional RAG context | 3h | Archived clusters become RAG documents |
| 1.11 | Write integration test: Slack message → cluster created → cluster resolved → cluster archived → RAG finds it | 2h | End-to-end smoke test |

**Sprint 1 total: ~29h**

---

## Sprint 2 — Operations Hub
**Goal:** The Operations Hub shows live, ranked clusters with correct data. FAQ rail works. Gap indicators are visible. Presence signal works for multi-user.

**Definition of Done:** Two browser windows open simultaneously show the same cluster list; one person opens a cluster and the other sees the "in progress" indicator; FAQ rail shows real RAG queries.

### Tasks

| # | Task | Est. | Notes |
|---|------|------|-------|
| 2.1 | Rewrite `OperationsHub.jsx` component: fetch `/api/operations/hub`, render ranked cluster cards | 4h | Replace existing basic component |
| 2.2 | Cluster card component: title, summary, source count badges (Slack / ClickUp / Guide), gap flag, top suggested action | 3h | Expandable card with detail panel |
| 2.3 | Cluster detail panel: linked Slack messages, linked ClickUp tasks, linked guide sections, action buttons (Draft Reply / Draft Task / Suggest Guide Edit / Resolve) | 4h | Slide-in panel or accordion |
| 2.4 | FAQ rail component: `GET /api/operations/faq` → top 5 RAG queries + source guide name | 2h | Needs new API endpoint |
| 2.5 | Add `GET /api/operations/faq` endpoint: query DynamoDB audit log for top RAG hits in last 7 days, return with guide source | 2h | |
| 2.6 | Gap indicator: clusters with `gap_severity > 0.7` get a visual flag (red border / icon) on the card | 1h | Frontend only, data already exists |
| 2.7 | Presence signal: when user opens a cluster, write a short-TTL (60s) entry to DynamoDB; other users' hub polls `/api/operations/presence` and shows "in progress" | 3h | Simple TTL-based presence |
| 2.8 | Add `POST /api/operations/presence` and `GET /api/operations/presence` endpoints | 2h | |
| 2.9 | Resolve action on cluster card: calls `POST /api/clusters/{id}/resolve`, removes card from view immediately (optimistic update) | 2h | |
| 2.10 | Empty state: when no active clusters, show "All clear" message with last-resolved timestamp | 1h | |
| 2.11 | Auto-refresh: Operations Hub polls for new clusters every 60s without full page reload | 1h | `setInterval` + diff against existing list |

**Sprint 2 total: ~25h**

---

## Sprint 3 — Triage Tabs (Slack + ClickUp + Guides)
**Goal:** All three tabs are fully functional. Team can draft+send a Slack reply, approve/delete a ClickUp draft, and edit/update a guide — all without leaving the dashboard.

**Definition of Done:** A message arrives in Slack, appears in the triage queue with an editable tag, a reply draft is generated, the reply is edited, sent, and the cluster resolves.

### Tasks

**Slack Tab**

| # | Task | Est. | Notes |
|---|------|------|-------|
| 3.1 | Rewrite `SlackFeed.jsx`: show only non-noise messages from `/api/slack/triage`, grouped by cluster | 3h | |
| 3.2 | Add `GET /api/slack/triage` endpoint: returns messages with intent tags, confidence, cluster_id | 2h | Filter noise out server-side |
| 3.3 | Intent tag pill component: clickable, shows dropdown of all intent options, saving patches the tag via API | 2h | |
| 3.4 | Add `PATCH /api/slack/messages/{id}/tag` endpoint: update tag, log correction for classifier tuning | 1h | |
| 3.5 | Draft Reply panel: `POST /api/bot/draft-reply` with cluster context → Anthropic generates reply + cites RAG source | 3h | |
| 3.6 | Reply editor: editable textarea with source citation shown below; Send button calls `POST /api/slack/reply` | 2h | |
| 3.7 | Add `POST /api/slack/reply` endpoint: posts to Slack thread via API, marks cluster item resolved | 2h | Requires SLACK_BOT_TOKEN |
| 3.8 | "Show hidden" toggle: reveals noise-tagged messages in a collapsed section | 1h | |

**ClickUp Tab**

| # | Task | Est. | Notes |
|---|------|------|-------|
| 3.9 | Rewrite `ClickUpBoard.jsx`: two sections — "Drafts" (pending approval) and "Open Tasks" (live ClickUp) | 3h | |
| 3.10 | Draft task card: editable title, description, priority, assignee; Approve / Delete buttons | 3h | |
| 3.11 | Add `POST /api/clickup/drafts/{id}/approve` endpoint: creates task in ClickUp via API, updates DynamoDB draft state | 2h | Requires CLICKUP_API_KEY |
| 3.12 | Add `DELETE /api/clickup/drafts/{id}` endpoint: removes draft, resolves cluster item | 1h | |
| 3.13 | Open tasks section: fetch from ClickUp API, highlight stale tasks (no activity > 5 days) | 2h | Read-only display |

**Guides Tab**

| # | Task | Est. | Notes |
|---|------|------|-------|
| 3.14 | Rewrite `UserGuides.jsx`: list all guides from MinIO, select one to open in inline editor | 2h | |
| 3.15 | Inline guide editor: rich text or markdown editor; Save triggers `PUT /api/guides/{filename}` | 3h | Use a lightweight editor like CodeMirror or plain textarea with markdown preview |
| 3.16 | Update `PUT /api/guides/{filename}` endpoint: write to MinIO + trigger background re-embed | 1h | `guides_routes.py` already has upload; refactor to accept text body |
| 3.17 | Suggestions panel per guide: fetch `GET /api/guides/{filename}/suggestions` — returns GuideSuggestion nodes from Neo4j linked to this guide | 2h | |
| 3.18 | Add `GET /api/guides/{filename}/suggestions` endpoint: Neo4j query for `GuideSuggestion` nodes covering topics in this guide | 2h | |
| 3.19 | "Add to Guide" action: appends suggestion text to guide, saves, resolves cluster item | 2h | |
| 3.20 | "Dismiss" action: marks suggestion archived in Neo4j, resolves cluster item | 1h | |

**Sprint 3 total: ~38h — split across two weeks if needed, or pair on the heavier tasks**

---

## Sprint 4 — Polish, Logging & Deploy
**Goal:** All actions are logged. Confirmation states prevent accidental external actions. CI/CD deploys Lambda to AWS. Slack Events API webhook is live.

**Definition of Done:** The full pipeline runs in production — a Slack message arrives, a cluster is created, a reply is drafted and sent, and the cluster is archived.

### Tasks

| # | Task | Est. | Notes |
|---|------|------|-------|
| 4.1 | Action audit log: all external actions (Slack send, ClickUp create, Guide save) write to DynamoDB with user + timestamp | 2h | Extend `audit_logger.py` |
| 4.2 | Confirmation modal: any action that touches Slack or ClickUp shows a "Confirm?" step before executing | 2h | Reusable modal component |
| 4.3 | Add `GET /api/admin/audit-log` endpoint: paginated list of all actions for CBS admins | 2h | |
| 4.4 | Wire Slack Events API: configure Slack app to POST to Lambda API Gateway URL; validate signing secret | 2h | Lambda `handler.py` is already complete |
| 4.5 | GitHub Actions: add AWS credentials as repo secrets (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY); test deploy workflow | 3h | `deploy.yml` is already written |
| 4.6 | AWS Secrets Manager: populate `asaar/prod/slack` and `asaar/prod/clickup` with real keys | 1h | |
| 4.7 | End-to-end test in production: send a test Slack message → cluster created → reply drafted → reply sent → archived | 2h | |
| 4.8 | Upload Asaar guides to MinIO via `upload_files.py` | 1h | 11 .docx files already in repo root |
| 4.9 | Run `embed_qa_pairs.py` to seed pgvector with initial Q&A pairs | 1h | Requires VOYAGE_API_KEY |
| 4.10 | Performance check: Operations Hub load time <2s with 50 active clusters | 2h | Add Neo4j index if needed |
| 4.11 | Error states: handle Slack API failures, ClickUp API failures, and Neo4j downtime gracefully in the UI | 3h | Toast notifications + fallback states |
| 4.12 | Mobile-readable layout check (not full responsive, just not broken on narrow screens) | 1h | |

**Sprint 4 total: ~22h**

---

## Sprint Summary

| Sprint | Focus | Key Deliverable | Est. Hours |
|--------|-------|-----------------|------------|
| 1 | The Brain | Cluster model + sync engine + archival | 29h |
| 2 | Operations Hub | Ranked cluster view + FAQ + presence | 25h |
| 3 | Triage Tabs | Slack / ClickUp / Guides fully interactive | 38h |
| 4 | Deploy | Production live + audit log + polish | 22h |
| **Total** | | | **~114h** |

Sprint 3 is the heaviest. If capacity is tight, split it: Sprint 3a = Slack tab + ClickUp tab, Sprint 3b = Guides tab + suggestions pipeline.

---

## What to Do Before Sprint 1 Starts

1. Fill `docker/.env`: ANTHROPIC_API_KEY, VOYAGE_API_KEY (Slack + ClickUp keys are already set)
2. Run `docker compose up -d` and confirm all 9 services are healthy
3. Run `docker/scripts/upload_files.py` to populate MinIO with Asaar guides
4. Run `docker/scripts/embed_qa_pairs.py` to seed pgvector
5. Confirm Neo4j browser at http://localhost:7474 — run `MATCH (n) RETURN n LIMIT 10` to verify graph is accessible

---

## Parking Lot (good ideas, not in scope for these 4 sprints)

- Multi-tenant UI switcher (P2 in PRD)
- CRM context panel (HubSpot/Aloware) in cluster detail view (P2)
- Slack reply drafts with multi-turn revision ("revise the tone") (P1)
- Guide version history + revert (P1)
- SLA breach alerts (P2)
- Real-time WebSocket updates replacing 60s polling (P2)
