# Asaar Support Intelligence Platform — PRD
**Version:** 1.0  
**Date:** 2026-06-11  
**Author:** Umair Habib / CBS  
**Status:** Draft

---

## Problem Statement

The Asaar Medical support team currently operates across three disconnected systems — Slack, ClickUp, and Drive-hosted guides — with no unified view of what's happening, what's been missed, or what needs action. Support questions get answered in Slack and never documented. ClickUp tasks reference issues that have no corresponding guide. Guides go stale because no one knows they're outdated. The result is repeated effort, missed issues, and tribal knowledge that never gets captured.

The current dashboard mirrors data the team already sees in those tools. It adds no intelligence — just an extra screen to check. The cost of not solving this is compounding: as Asaar Medical grows, more issues fall through the cracks, more time is spent on repeat questions, and onboarding new CBS team members becomes increasingly dependent on undocumented knowledge.

---

## Goals

1. **Reduce repeated support effort by 60%** — issues already resolved and documented should surface their resolution automatically, without a human answering the same question twice.
2. **Zero missed issues** — every Slack message flagged as an issue, blocker, or update request has a corresponding cluster that reaches a resolved state within the working day.
3. **Guide coverage grows passively** — at least 50% of guide update suggestions (surfaced from Slack/ClickUp) are acted on within one week, without requiring a dedicated documentation effort.
4. **Single workspace** — all support actions (reply in Slack, create ClickUp task, update a guide) are completed from the dashboard without switching to external tools.
5. **GraphRAG accuracy improves over time** — every resolved cluster is archived and indexed, so the bot's RAG answers improve with each resolved issue without manual curation.

---

## Non-Goals

1. **Not a Slack replacement** — end users (Asaar Medical staff) continue using Slack as normal. The dashboard is for CBS support staff only.
2. **Not an autonomous bot** — the bot never sends a Slack message, creates a ClickUp task, or modifies a guide without explicit human approval. No autonomous actions in v1.
3. **Not a CRM** — HubSpot, Aloware, and Humblefax data is available as read-only query-time context for the RAG pipeline only. No CRM data is stored, displayed, or managed from this dashboard.
4. **Not multi-client in v1** — the platform is built for Asaar Medical as the single tenant. Multi-tenant architecture exists in the backend; the dashboard UI does not expose tenant-switching in this version.
5. **Not a real-time chat interface** — the dashboard is a triage and action queue, not a live chat window. Response latency of minutes is acceptable.

---

## User Stories

### CBS Support Team Member (primary user)

- As a CBS support team member, I want to see all unresolved Slack issues, update requests, and blockers in one prioritized list, so I can start my day knowing exactly what needs attention without scrolling through Slack.
- As a CBS support team member, I want to review and edit a bot-drafted Slack reply before it's sent, so I can ensure accuracy and tone before anything reaches the client.
- As a CBS support team member, I want to approve, edit, or delete a bot-drafted ClickUp task before it's created, so no incomplete or inaccurate tasks enter the client's ClickUp workspace.
- As a CBS support team member, I want to see which guides are likely outdated based on recent Slack activity, so I can update documentation proactively rather than reactively.
- As a CBS support team member, I want to edit a guide inline from the dashboard and save changes that propagate to MinIO and the RAG vector store, so I don't need to go to Drive to maintain documentation.
- As a CBS support team member, I want to mark a cluster as resolved with a single action, so it disappears from my active queue and gets archived to the knowledge graph automatically.
- As a CBS support team member, I want to see when a colleague is already working on a cluster, so we don't duplicate effort.

### CBS Admin (secondary user)

- As a CBS admin, I want to see all active clusters across all team members, so I can monitor support load and identify bottlenecks.
- As a CBS admin, I want to configure which Slack channels the bot monitors and what ClickUp space it references, so I can adjust the bot's scope without touching code.
- As a CBS admin, I want to toggle the bot on or off per tenant, so I can disable it during client-sensitive periods without a deployment.

---

## Requirements

### P0 — Must Have (v1 cannot ship without these)

#### Cluster Model
- [ ] Every Slack message that the bot classifies as non-noise creates or joins a Cluster in Neo4j
- [ ] Every ClickUp draft task is associated with a Cluster
- [ ] Every guide update suggestion is associated with a Cluster
- [ ] Clusters have states: `active`, `resolved`, `archived`
- [ ] Resolving a Cluster (by any action or manual dismiss) moves it to `resolved`, then `archived` within 24h
- [ ] Archived clusters are invisible in the frontend but fully queryable by GraphRAG
- [ ] A Cluster displays: AI-generated title, summary, linked Slack messages, linked ClickUp tasks, linked guide sections, suggested actions

#### Operations Hub
- [ ] Default landing view shows all active clusters ranked by `recency × frequency × gap_severity`
- [ ] Each cluster card shows: cluster title, summary, source count (X Slack, Y ClickUp, Z guide gaps), top suggested action
- [ ] Expanding a cluster card shows all linked items and full suggested actions
- [ ] FAQ rail: top 5 RAG queries from the last 7 days with source guide cited
- [ ] Gap indicators: clusters with Slack activity but no linked ClickUp task and no guide coverage are visually flagged
- [ ] "In progress" indicator shows when another team member has the cluster open (presence signal)

#### Slack Triage Queue
- [ ] Displays only messages the intent classifier flagged as: `issue`, `update_request`, `process_blocker`, `question`
- [ ] Each message shows: sender, channel, timestamp, AI-assigned intent tag, confidence score
- [ ] Intent tag is editable (user can change it; change is saved and feeds classifier improvement)
- [ ] "Draft Reply" action opens a side panel with bot-generated reply and RAG source cited
- [ ] Reply is editable before sending; "Send" posts to Slack thread and resolves the cluster item
- [ ] Messages tagged `noise` are hidden from the queue; accessible via a "Show hidden" toggle
- [ ] Unclustered messages (arrived but not yet grouped) appear in an "Unclustered inbox" section

#### ClickUp Task Lifecycle
- [ ] Bot-drafted tasks from Slack clusters appear in a "Drafts" section with status `draft`
- [ ] Each draft shows: AI-generated title, description, suggested priority, source Slack message(s)
- [ ] Draft is fully editable (title, description, priority, assignee) before approval
- [ ] "Approve" creates the task in ClickUp via API and moves it to `active` in the dashboard
- [ ] "Delete" removes the draft and resolves the cluster item (with a reason: "not a task")
- [ ] Live ClickUp tasks that are open or stale (no activity > 5 days) appear in an "Open Tasks" section
- [ ] Open tasks can be viewed but not edited from the dashboard (ClickUp is source of truth for live tasks)
- [ ] Closed ClickUp tasks are archived and indexed in GraphRAG automatically

#### Guides Tab
- [ ] All guides stored in MinIO are listed and fully readable from the dashboard
- [ ] Each guide is inline-editable as formatted text; saving triggers a MinIO update and a pgvector re-embed in the background
- [ ] Each guide has a "Suggestions" panel showing: undocumented patterns from Slack/ClickUp referencing topics this guide covers
- [ ] Each suggestion shows: source (Slack thread or ClickUp task), summary, suggested addition
- [ ] "Add to Guide" appends the suggestion as a new section (editable before saving)
- [ ] "Dismiss" archives the suggestion and marks the cluster item resolved

#### Human-in-the-Loop (all tabs)
- [ ] The bot NEVER sends a Slack message, creates a ClickUp task, or modifies a guide without an explicit user action
- [ ] Every action that touches an external system (Slack, ClickUp) shows a confirmation state before executing
- [ ] All actions are logged with: user, action type, timestamp, item ID

---

### P1 — Nice to Have (fast follow after v1)

- [ ] Slack reply drafts support multi-turn: user can ask the bot to revise the draft before sending
- [ ] Cluster merging: manually merge two clusters the bot created separately
- [ ] Guide version history: see what changed and who changed it, with the ability to revert
- [ ] Bulk resolve: select multiple clusters and resolve them in one action
- [ ] Notification badge on the dashboard tab for new unresolved clusters since last visit
- [ ] Search across all clusters (active + archived) by keyword
- [ ] Cluster assignment: explicitly assign a cluster to a team member
- [ ] ClickUp task creation from the dashboard for issues with no Slack origin (manually created drafts)

---

### P2 — Future Considerations (design to support, don't build now)

- [ ] Multi-tenant UI: tenant switcher so a CBS admin can view multiple client dashboards in one session
- [ ] CRM context in cluster view: read-only HubSpot/Aloware data shown alongside a cluster for context
- [ ] Escalation routing: auto-suggest which CBS team member should handle a cluster based on past activity
- [ ] SLA tracking: time-to-resolve per cluster type, with alerts for clusters approaching SLA breach
- [ ] Mobile-responsive view for on-call support
- [ ] Webhook-based real-time cluster updates (replace 5-minute polling)

---

## Data Model Changes Required

### Neo4j (current → target)

**Current:** `Issue` nodes with flat properties, linked to `SlackMessage` and `ClickUpTask`

**Target:** `Cluster` nodes replacing `Issue`, with:
```
Cluster {
  cluster_id: string       // CLUSTER-{uuid}
  title: string
  summary: string
  state: enum              // active | resolved | archived
  priority: enum           // P0 | P1 | P2
  gap_severity: float      // 0-1, computed: no guide + no task = high
  recency_score: float     // decay function on last activity timestamp
  frequency_score: int     // count of linked items
  created_at: datetime
  resolved_at: datetime?
  archived_at: datetime?
  resolved_by: string?     // user who resolved
}

Relationships:
  (SlackMessage)-[:BELONGS_TO]->(Cluster)
  (ClickUpTask)-[:BELONGS_TO]->(Cluster)     // draft or live
  (GuideSection)-[:COVERS]->(Cluster)        // guide has doc for this
  (GuideSuggestion)-[:SUGGESTED_FOR]->(Cluster)
```

### DynamoDB

New item type for cluster resolution events:
```
pk = cluster#{cluster_id}
sk = event#{timestamp}
fields: action_type, user_id, tenant_id, details
```

New item type for ClickUp draft tasks:
```
pk = draft#{tenant_id}
sk = task#{draft_id}
fields: title, description, priority, assignee, source_cluster_id, source_slack_ids, state, created_at
```

---

## Success Metrics

### Leading Indicators (measure at 2 weeks post-launch)
| Metric | Target | Measurement |
|--------|--------|-------------|
| Cluster resolution rate | >80% of active clusters resolved within same business day | Neo4j query: resolved_at - created_at |
| Triage queue clearance | Queue empty or <3 items at end of each working day | DynamoDB event log |
| Draft task approval rate | >70% of bot-drafted tasks approved (vs deleted) | DynamoDB draft state log |
| Guide suggestion uptake | >50% of suggestions acted on within 7 days | GuideSection suggestion state |

### Lagging Indicators (measure at 6 weeks)
| Metric | Target | Measurement |
|--------|--------|-------------|
| Repeat issue reduction | 40% fewer clusters for issues the RAG has already resolved | Cluster similarity scoring in Neo4j |
| RAG confidence improvement | Avg RAG confidence score increases from baseline | pgvector query logs |
| Support time per issue | 30% reduction in time from cluster creation to resolution | DynamoDB timestamps |

---

## Open Questions

| # | Question | Owner | Blocking? |
|---|----------|-------|-----------|
| 1 | Should "Send Reply" in Slack post as the bot user or as a human user via a connected Slack account? | Umair (product) | Yes — affects Slack app permissions |
| 2 | What is the exact intent classification threshold for surfacing vs hiding a Slack message? Currently 0.75 for RAG; needs a separate threshold for triage queue. | Engineering | No — can start with 0.6 and tune |
| 3 | When a ClickUp task is approved from a draft, should the linked Slack thread receive an automated acknowledgment? | Umair (product) | No |
| 4 | For guide inline editing, should changes go through a review state before publishing to RAG, or publish immediately? | Umair (product) | No — start with immediate publish |
| 5 | How should the system handle a Slack message that belongs to multiple clusters (e.g., cross-cutting issue)? | Engineering | No — default to most recent cluster, allow manual re-assign in P1 |

---

## Timeline Considerations

### Dependencies
- API keys (ANTHROPIC_API_KEY, VOYAGE_API_KEY) must be filled before any AI features work
- Slack Events API webhook must be configured before live Slack data flows in
- All work builds on the existing Docker stack (no infrastructure changes required for local dev)

### Suggested Phasing

**Phase 1 — Brain (Sprint 1):** Neo4j schema migration, sync engine update to produce Clusters, cluster ranking algorithm, resolution + archival logic

**Phase 2 — Operations Hub (Sprint 2):** Hub UI with cluster cards, FAQ rail, gap indicators, presence signal

**Phase 3 — Triage Tabs (Sprint 3):** Slack triage queue with intent retag + reply drafting; ClickUp draft lifecycle; guide inline editor + suggestions

**Phase 4 — Polish + Deploy (Sprint 4):** Action logging, confirmation states, CI/CD to AWS, Slack Events API webhook wiring, end-to-end testing

---

## Acceptance Criteria (top-level)

- Given a Slack message arrives in a monitored channel that the classifier tags as `issue`, when the sync engine next runs, then a Cluster appears in the Operations Hub within 5 minutes.
- Given a CBS team member edits a bot-drafted Slack reply and clicks Send, when the action is confirmed, then the message appears in the Slack thread and the cluster item is marked resolved.
- Given a CBS team member approves a draft ClickUp task, when approval is confirmed, then the task exists in ClickUp with the correct fields and the draft disappears from the dashboard.
- Given a guide is edited and saved inline, when save is confirmed, then the MinIO file is updated and the pgvector embeddings are re-generated within 60 seconds.
- Given a cluster is resolved, when the resolution is confirmed, then it is invisible in all active views and queryable via the GraphRAG bot with full context.
- Given two CBS team members are logged in simultaneously, when one opens a cluster, then the other sees an "in progress" indicator on that cluster card.
