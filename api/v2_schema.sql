-- ─────────────────────────────────────────────────────────────
-- Asaar Medical AI Bot — V2 Schema (single store)
-- Postgres + pgvector replaces Neo4j and DynamoDB.
-- Spec: Asaar_V2_Spec.docx §6 (Jul 14 2026)
-- Idempotent: safe to run repeatedly.
-- ─────────────────────────────────────────────────────────────

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─────────────────────────────────────────────────────────────
-- clusters — one row per issue/question/request cluster
-- (was: Neo4j Cluster nodes)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS clusters (
    cluster_id       TEXT PRIMARY KEY,                 -- 'clus-<hex12>'
    title            TEXT NOT NULL,
    summary          TEXT,
    intent           TEXT,                             -- report_issue|ask_question|status_check|request_change
    system_tag       TEXT DEFAULT 'other',
    state            TEXT NOT NULL DEFAULT 'active'    -- active|resolved|archived
                     CHECK (state IN ('active','resolved','archived')),
    embedding        vector(1024),                     -- Voyage voyage-2; refreshed every 5th attach
    message_count    INTEGER DEFAULT 0,
    distinct_users   INTEGER DEFAULT 0,
    gap_severity     REAL DEFAULT 0.5,
    priority         TEXT,                             -- P0|P1|P2 (display)
    documented       BOOLEAN DEFAULT FALSE,            -- true once a guide covers it
    clickup_task_id  TEXT,                             -- FK added after clickup_tasks
    -- reply / draft state (was properties on Neo4j node)
    draft_reply      TEXT,
    draft_task_json  JSONB,
    reply_sent       BOOLEAN DEFAULT FALSE,
    reply_ts         TEXT,
    reply_channel    TEXT,
    -- lifecycle
    first_message_at TIMESTAMPTZ,
    last_message_at  TIMESTAMPTZ,
    resolved_at      TIMESTAMPTZ,
    resolved_by      TEXT,
    resolution_note  TEXT,
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS clusters_state_idx   ON clusters (state);
CREATE INDEX IF NOT EXISTS clusters_intent_idx  ON clusters (intent, state);
CREATE INDEX IF NOT EXISTS clusters_updated_idx ON clusters (updated_at DESC);
-- Vector index for repeated-issue matching (the V1 bug fix)
CREATE INDEX IF NOT EXISTS clusters_embedding_idx
    ON clusters USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);

-- ─────────────────────────────────────────────────────────────
-- clickup_tasks — read-only mirror, synced every 15 min
-- (was: Neo4j ClickUpTask nodes)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS clickup_tasks (
    task_id        TEXT PRIMARY KEY,
    cluster_id     TEXT REFERENCES clusters(cluster_id) ON DELETE SET NULL,
    name           TEXT,
    status         TEXT,
    list_id        TEXT,
    url            TEXT,
    assignee       TEXT,
    date_closed    TIMESTAMPTZ,
    resolved       BOOLEAN DEFAULT FALSE,              -- dashboard "resolve item" flag
    last_synced_at TIMESTAMPTZ,
    created_at     TIMESTAMPTZ DEFAULT NOW()
);

-- exactly one ClickUp task per cluster (enforced by DB, not prompts)
CREATE UNIQUE INDEX IF NOT EXISTS clickup_tasks_cluster_uniq
    ON clickup_tasks (cluster_id) WHERE cluster_id IS NOT NULL;

-- clusters.clickup_task_id → clickup_tasks (added late to avoid circular create)
DO $$ BEGIN
    ALTER TABLE clusters
        ADD CONSTRAINT clusters_clickup_task_fk
        FOREIGN KEY (clickup_task_id) REFERENCES clickup_tasks(task_id)
        ON DELETE SET NULL;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ─────────────────────────────────────────────────────────────
-- messages — every Slack message, thread-aware
-- (was: Neo4j SlackMessage nodes; thread_ts is now first-class)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS messages (
    message_id  TEXT PRIMARY KEY,                      -- '<channel>:<ts>' or Slack client_msg_id
    slack_ts    TEXT,
    thread_ts   TEXT,                                  -- NULL for root messages
    channel_id  TEXT,
    user_id     TEXT,
    user_name   TEXT,
    text        TEXT,
    intent      TEXT,
    system_tag  TEXT,
    is_noise    BOOLEAN DEFAULT FALSE,
    resolved    BOOLEAN DEFAULT FALSE,                 -- dashboard "resolve item" flag
    cluster_id  TEXT REFERENCES clusters(cluster_id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS messages_cluster_idx ON messages (cluster_id);
CREATE INDEX IF NOT EXISTS messages_thread_idx  ON messages (channel_id, thread_ts);
CREATE INDEX IF NOT EXISTS messages_ts_idx      ON messages (slack_ts DESC);

-- ─────────────────────────────────────────────────────────────
-- replies — every draft and send the bot produces (audit)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS replies (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    cluster_id    TEXT REFERENCES clusters(cluster_id) ON DELETE SET NULL,
    message_id    TEXT,                                -- triggering message
    draft_text    TEXT NOT NULL,
    source_link   TEXT,                                -- REQUIRED before send (code-enforced)
    mode          TEXT NOT NULL DEFAULT 'test'
                  CHECK (mode IN ('test','production')),
    status        TEXT NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft','sent','failed','escalated')),
    slack_ts_sent TEXT,
    channel_sent  TEXT,
    model_used    TEXT,                                -- gemini-2.5-flash | claude-haiku | human-edited
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS replies_cluster_idx ON replies (cluster_id, created_at DESC);

-- ─────────────────────────────────────────────────────────────
-- guide_suggestions — post-resolution documentation drafts
-- (was: Neo4j GuideSuggestion nodes)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS guide_suggestions (
    suggestion_id  TEXT PRIMARY KEY,
    cluster_id     TEXT REFERENCES clusters(cluster_id) ON DELETE CASCADE,
    guide_name     TEXT,
    section_title  TEXT,
    suggested_text TEXT,
    summary        TEXT,
    source_type    TEXT,
    state          TEXT NOT NULL DEFAULT 'pending'
                   CHECK (state IN ('pending','accepted','dismissed','superseded','active')),
    reviewed_by    TEXT,
    created_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS guide_suggestions_state_idx ON guide_suggestions (state);

-- ─────────────────────────────────────────────────────────────
-- entity_profiles — user/system memory
-- (was: DynamoDB entity#user# / entity#system# records)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS entity_profiles (
    entity_type TEXT NOT NULL CHECK (entity_type IN ('user','system')),
    entity_id   TEXT NOT NULL,
    profile     JSONB NOT NULL DEFAULT '{}',
    updated_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (entity_type, entity_id)
);

-- ─────────────────────────────────────────────────────────────
-- users — platform login accounts
-- (was: DynamoDB user records)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    user_id       TEXT PRIMARY KEY,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'tenant',      -- cbs_admin | tenant
    tenant_id     TEXT,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- presence — "who is viewing this cluster" heartbeats (TTL 90s)
-- (was: DynamoDB presence# records; cleaned by nightly/loop job)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS presence (
    cluster_id TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    user_name  TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (cluster_id, user_id)
);

CREATE INDEX IF NOT EXISTS presence_expires_idx ON presence (expires_at);

-- ─────────────────────────────────────────────────────────────
-- sentinel_rules / sentinel_runs — proactive SOP checks (Phase 5)
-- Schema created now so migrations stay single-pass.
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS sentinel_rules (
    id             UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name           TEXT NOT NULL,
    description    TEXT,
    source_tool    TEXT NOT NULL,                      -- hubspot|aloware|docusign|humblefax
    trigger_cond   JSONB NOT NULL,                     -- {field, op, value} tree
    expect_tool    TEXT NOT NULL,
    expect_cond    JSONB NOT NULL,
    window_hours   INTEGER NOT NULL DEFAULT 24,
    severity       TEXT DEFAULT 'medium',
    owner_slack_id TEXT,                               -- who gets the alert
    mode           TEXT NOT NULL DEFAULT 'observe'     -- observe|alert
                   CHECK (mode IN ('observe','alert')),
    enabled        BOOLEAN DEFAULT TRUE,
    created_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sentinel_runs (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    rule_id     UUID REFERENCES sentinel_rules(id) ON DELETE CASCADE,
    status      TEXT NOT NULL CHECK (status IN ('pass','fail','error','skipped')),
    subject_ref TEXT,                                  -- minimal pointer, never CRM data
    details     JSONB,
    checked_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS sentinel_runs_rule_idx ON sentinel_runs (rule_id, checked_at DESC);
CREATE INDEX IF NOT EXISTS sentinel_runs_fail_idx ON sentinel_runs (status, checked_at DESC)
    WHERE status = 'fail';

-- ─────────────────────────────────────────────────────────────
-- guide_chunks view — V2 name for document_chunks (compat)
-- ─────────────────────────────────────────────────────────────
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.views WHERE table_name = 'guide_chunks')
       AND NOT EXISTS (SELECT 1 FROM information_schema.tables
                       WHERE table_name = 'guide_chunks' AND table_type = 'BASE TABLE') THEN
        CREATE VIEW guide_chunks AS
            SELECT id, source_doc, section, chunk_index, chunk_text,
                   embedding, created_at, updated_at
            FROM document_chunks;
    END IF;
END $$;

-- ─────────────────────────────────────────────────────────────
-- Nightly cleanup (run by workers/nightly_cleanup.py):
--   DELETE FROM presence      WHERE expires_at < NOW();
--   DELETE FROM session_state WHERE expires_at < NOW();
--   DELETE FROM sentinel_runs WHERE checked_at < NOW() - INTERVAL '90 days';
-- ─────────────────────────────────────────────────────────────
