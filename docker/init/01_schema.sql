-- ─────────────────────────────────────────────────────────────
-- Asaar Medical AI Bot — Postgres + pgvector Schema
-- Mirrors: AWS Aurora Serverless v2 schema
-- Run automatically on first docker compose up
-- ─────────────────────────────────────────────────────────────

-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─────────────────────────────────────────────────────────────
-- Table: document_chunks
-- Stores embedded chunks from guides and SOPs
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS document_chunks (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_doc      TEXT NOT NULL,          -- e.g. 'ASAAR Medical — User Guide 1.0'
    section         TEXT,                   -- e.g. 'Call Dispositions'
    chunk_index     INTEGER NOT NULL,       -- position within document
    chunk_text      TEXT NOT NULL,          -- raw text content
    embedding       vector(1024),           -- Voyage AI dim=1024; change to 1536 for OpenAI
    char_count      INTEGER,
    token_estimate  INTEGER,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Unique constraint enables upsert (ON CONFLICT) for cluster embeddings
ALTER TABLE document_chunks
    ADD CONSTRAINT IF NOT EXISTS document_chunks_source_chunk_uniq
    UNIQUE (source_doc, chunk_index);

-- Vector similarity index (cosine distance)
CREATE INDEX IF NOT EXISTS document_chunks_embedding_idx
    ON document_chunks
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 50);

-- ─────────────────────────────────────────────────────────────
-- Table: qa_pairs
-- Curated Q&A pairs — seed dataset for RAG
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS qa_pairs (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    section             TEXT NOT NULL,          -- e.g. 'Process', 'Contracts', 'Escalate'
    question            TEXT NOT NULL,
    answer              TEXT NOT NULL,
    source_docs         TEXT[],                 -- array of source document names
    embedding           vector(1024),           -- embedded question for similarity search
    confidence_floor    FLOAT DEFAULT 0.75,     -- min similarity to return this pair
    escalate            BOOLEAN DEFAULT FALSE,  -- true = always escalate, never answer
    active              BOOLEAN DEFAULT TRUE,
    feedback_positive   INTEGER DEFAULT 0,
    feedback_negative   INTEGER DEFAULT 0,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Index for vector similarity on Q&A
CREATE INDEX IF NOT EXISTS qa_pairs_embedding_idx
    ON qa_pairs
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 10);

-- ─────────────────────────────────────────────────────────────
-- Table: audit_log
-- Immutable record of every bot interaction
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS audit_log (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    timestamp           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    slack_user_id       TEXT NOT NULL,
    slack_channel_id    TEXT NOT NULL,
    user_team           TEXT NOT NULL CHECK (user_team IN ('cbs', 'asaar', 'unknown')),
    raw_message         TEXT NOT NULL,          -- original Slack message
    intent_classified   TEXT,                   -- question/status_check/new_issue/noise
    tools_called        TEXT[],                 -- e.g. ['rag_search', 'clickup_lookup']
    rag_match_score     FLOAT,                  -- top similarity score returned
    response_summary    TEXT,                   -- first 500 chars of bot response
    escalated           BOOLEAN DEFAULT FALSE,
    clickup_task_created TEXT,                  -- task ID if created
    latency_ms          INTEGER,
    error               TEXT                    -- null if successful
);

-- Index for querying by user or channel
CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log (slack_user_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS audit_log_channel_idx ON audit_log (slack_channel_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS audit_log_escalated_idx ON audit_log (escalated) WHERE escalated = TRUE;

-- ─────────────────────────────────────────────────────────────
-- Table: feedback_log
-- Thumbs up/down reactions mapped to audit log entries
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS feedback_log (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    audit_log_id    UUID REFERENCES audit_log(id) ON DELETE CASCADE,
    slack_user_id   TEXT NOT NULL,
    reaction        TEXT NOT NULL CHECK (reaction IN ('thumbsup', 'thumbsdown')),
    notes           TEXT,
    reviewed        BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- Table: session_state
-- Short-lived multi-turn conversation context (TTL via cleanup job)
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS session_state (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slack_user_id   TEXT NOT NULL,
    slack_channel_id TEXT NOT NULL,
    context_json    JSONB NOT NULL DEFAULT '[]',  -- last N turns
    expires_at      TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '24 hours'),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (slack_user_id, slack_channel_id)
);

-- Index for cleanup
CREATE INDEX IF NOT EXISTS session_state_expires_idx ON session_state (expires_at);

-- ─────────────────────────────────────────────────────────────
-- Function: auto-update updated_at timestamps
-- ─────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER update_document_chunks_updated_at
    BEFORE UPDATE ON document_chunks
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE OR REPLACE TRIGGER update_qa_pairs_updated_at
    BEFORE UPDATE ON qa_pairs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ─────────────────────────────────────────────────────────────
-- Seed: insert the 30 Q&A pairs (without embeddings — run embed script after)
-- ─────────────────────────────────────────────────────────────
INSERT INTO qa_pairs (section, question, answer, source_docs, escalate) VALUES

-- Process
('Process', 'What is the end-to-end sales process for Asaar Medical?',
 'Raw provider data from Wakely/PowerBI is cleaned by Bhuvana and imported into HubSpot as contacts. Two AWS automations run: first associates contacts to companies via TIN, second selects the Target Doctor. Deals are created in the Setter Pipeline. VAs handle office-number deals via PSF playbook and Humblefax. Setters call cell-number deals via Aloware and book appointments via HubSpot Scheduler. Appointment booked → setter deal closes → new deal created in Closer Pipeline. Closer submits MS Form, verifies data, sets "Send Contract" = Yes to trigger DocuSign. Provider signs → welcome emails auto-sent. Dr. Patel signs → contract completed.',
 ARRAY['Process Overview', 'Sales Flow V2', 'HubSpot CRM Guide'], FALSE),

('Process', 'How are new deals created and what are the Wakely thresholds?',
 'A deal is created when a company meets either: Option A (≥50 patients, Risk Score ≥1.1, Shared Savings ≥$80,000) or Option B (≥100 patients, Shared Savings ≥$50,000, any risk score). "Create deal in Setter Pipeline" must be Yes and company must have zero open deals. All new deals land in Unassigned New Leads stage.',
 ARRAY['Sales Flow V2'], FALSE),

('Process', 'Can a company have more than one active deal at a time?',
 'No. Each company can only have one open deal in the Setter Pipeline at a time. Duplicate prevention is automatic — a new deal will not be created if an open deal already exists.',
 ARRAY['Sales Flow V2'], FALSE),

('Process', 'How is the Target Doctor selected?',
 'AWS automation selects the Target Doctor by priority: (1) one contact has a mobile → they become TD; (2) multiple mobiles → highest Potential Shared Savings; (3) tie → highest patient count; (4) no mobile → office phone + highest Shared Savings. Manual TD override marks all other contacts in the company as "Other Doctor" (takes up to 5 minutes).',
 ARRAY['Sales Flow V2', 'HubSpot CRM Guide'], FALSE),

('Process', 'What happens when a deal is moved to Closed Won in the Setter Pipeline?',
 'Moving a Setter deal to Closed Won automatically creates a new deal in the "0a. Closer - ACO REACH" Closer Pipeline and assigns it to a Closer for contract management.',
 ARRAY['HubSpot CRM Guide'], FALSE),

-- Stages
('Stages', 'What is the correct deal tab order in HubSpot?',
 'High Priority (2.0) → Hot Leads (2.0) → Call Back (2.0) → Send Email (2.0) → PSF Complete - Hot (2.0) → PSF Complete - All (2.0) → Medium Priority (2.0) → Warm Leads (2.0) → Low Priority (2.0) → New Cellphones (2.0) → New Office (2.0) → Cold Leads (2.0) → ACO Member (2.0) → All Deals (2.0). Old users must manually add these tabs in this exact order.',
 ARRAY['User Guide 1.0', 'HubSpot CRM Guide'], FALSE),

('Stages', 'Which pipeline should setters use and which should closers use?',
 'Setters use "1a General - ACO REACH". Closers use "0a. Closer - ACO REACH". Make sure the correct pipeline is selected at the top-left of the Deals window.',
 ARRAY['User Guide (Original)'], FALSE),

('Stages', 'What does the Nurture - Reassign stage do?',
 'Moving a deal to Nurture - Reassign automatically resets its Activity Score to zero. The deal can then be reassigned to a new Setter. Managers are notified of the reassignment.',
 ARRAY['Sales Flow V2', 'User Guide 1.0'], FALSE),

-- Dispositions
('Dispositions', 'What call disposition should I use when nobody answered?',
 'Use "No Answer". Applies when: line rang out, mailbox is full, mailbox not set up, or straight to voicemail. Activity score impact: 0 points.',
 ARRAY['User Guide 1.0', 'HubSpot CRM Guide'], FALSE),

('Dispositions', 'What is the difference between Left Voicemail and Left a Live Message?',
 '"Left Voicemail" = left a message on the doctor''s voicemail system (+100 pts). "Left a Live Message" = spoke to a real person (receptionist or office assistant) and left a message with them (+100 pts).',
 ARRAY['User Guide 1.0'], FALSE),

('Dispositions', 'What disposition do I use when I reach the doctor and they are interested?',
 'Use "Connected Interested". Maps from: Connected, v2v-Interested, v2v-Send More Info. Activity score: +500 pts (Call) + 50 pts (Contact).',
 ARRAY['HubSpot CRM Guide', 'User Guide 1.0'], FALSE),

('Dispositions', 'What is the DNC disposition and what is its score impact?',
 'DNC (Do Not Call) is used when the doctor requests to be placed on the do-not-call list. Activity score: -150 pts (Contact). This is the highest negative impact disposition.',
 ARRAY['HubSpot CRM Guide'], FALSE),

('Dispositions', 'Should I update the contact disposition from the Deal Stage Tracker?',
 'No. Do not update contact disposition from the Deal Stage Tracker. It auto-syncs from your last call and is used to calculate the activity score. Only update it from the Aloware calling popup box after a call.',
 ARRAY['User Guide (Original)'], FALSE),

-- Scoring
('Scoring', 'How is Deal Value (High/Medium/Low) determined?',
 'Based on Potential Shared Savings: >$250,000 = High Value; $100,000–$250,000 = Medium Value; <$100,000 = Low Value.',
 ARRAY['User Guide (Original)'], FALSE),

('Scoring', 'How is the Activity Score calculated?',
 'Sum of points from Call Disposition + Contact Disposition after every call. Key values: Connected = +500 (Call); Appointment Scheduled = +100 (Contact); DNC = -150 (Contact); Not Interested Final = -100 (Contact). Resets to zero when deal moves to Nurture - Reassign.',
 ARRAY['User Guide (Original)'], FALSE),

-- Roles
('Roles', 'What is the difference between Deal Owner and Data Intake Specialist?',
 'Deal Owner = Setter or Closer responsible for the deal. Data Intake Specialist (DIS) = VA support role for PSF and office-number deals. DIS should never be set as Deal Owner. Early-stage notifications go to DIS, not Deal Owner. Changing either field auto-updates the associated Company and Contact.',
 ARRAY['Sales Flow V2', 'User Guide 1.0'], FALSE),

('Roles', 'What does a Manager see vs. what a Setter sees?',
 'Setters see only their own assigned deals. Managers see all deals across all setters, and receive alerts when deals are stalled 7+ or 14+ days, and for stage mismatches.',
 ARRAY['Sales Flow V2'], FALSE),

-- Mobile Validation
('Mobile Validation', 'What do I do if I call a number and it is wrong or disconnected?',
 'Update "TD: Mobile Validation" on the deal card. Select: Wrong Number, Disconnected, or Family Member. A popup appears asking which number is wrong: TD Cell, Office Numbers, or Fax Number. Select it. System clears the number, moves it to z_old_numbers, resets the validation field.',
 ARRAY['User Guide 1.0', 'HubSpot CRM Guide'], FALSE),

('Mobile Validation', 'What happens after I mark a number as Wrong Number in Aloware?',
 'The call disposition triggers the wrong number validation path in HubSpot. You must also update the "TD: Mobile Validation" field manually on the deal card to clear the number from the system.',
 ARRAY['HubSpot CRM Guide'], FALSE),

-- Disqualified
('Disqualified', 'What happens when I move a deal to Disqualified?',
 'A mandatory popup appears requiring a disposition (lost reason). You cannot save without selecting one. Options: Retired/Retiring, Sold Practice, DNC, Deceased, Low Patient Count, Low Shared Savings, Post-Acute Care Patients Only, ACO Dissolution, NI - New ACO Enrollee, NI - Possible Interest Next Cycle, NI - At the Moment Call Back, Employed, Contract WON - PY2026, 2024 Deals Lost, Member of ASAAR Medical, Not Qualified (Reach), Other.',
 ARRAY['User Guide 1.0', 'HubSpot CRM Guide'], FALSE),

-- Contracts
('Contracts', 'How do I send a contract to a provider?',
 'Step 1: Closer selects correct MS Form for the contract/lead type and submits. Step 2: HubSpot Contract tab updates, Slack notification sent to #bot-contract-updates. Step 3: Closer verifies data in Contract tab vs. HubSpot Note. Step 4: Set "Send Contract" = Yes on deal card. DocuSign sends automatically.',
 ARRAY['Contract Automations', 'HubSpot CRM Guide'], FALSE),

('Contracts', 'Can I send a contract directly from DocuSign or outside HubSpot?',
 'No. Never send contracts manually from outside HubSpot or directly from DocuSign. Doing so bypasses validation scripts, skips the Google Sheet tracking log, and prevents onboarding automations. To resend: contact Bhuvana or CBS to void the old contract and clear HubSpot fields first.',
 ARRAY['HubSpot CRM Guide', 'Contract Automations'], FALSE),

('Contracts', 'Which MS Form do I use for which contract type?',
 'Automated MS Forms (sync): ASAAR PY27 LEAD, ASAAR PY27 MSSP, PPIPA PY27 LEAD, MSMP PY27 LEAD, TARGET HEALTH PY27 LEAD, SIGMD PY27 LEAD. Manual Attach File: CCNC PY27 LEAD, TARGET HEALTH PY27 MSSP, SIGMD PY27 MSSP, ATLAS PY27 MSSP, CCNC PY27 MSSP.',
 ARRAY['HubSpot CRM Guide'], FALSE),

('Contracts', 'What Slack channel do contract notifications go to?',
 'All contract notifications (form submitted, contract sent, signed, completed) go to #bot-contract-updates with a direct HubSpot deal link.',
 ARRAY['Contract Automations', 'HubSpot CRM Guide'], FALSE),

('Contracts', 'What happens after the provider signs the contract?',
 'DocuSign syncs to HubSpot → deal stage = "Contract Signed". 2025 SET BOARD Google Sheet updated. Slack alert sent requesting Dr. Patel countersignature. Zapier sends 3 welcome emails from Willie, Jackie, Tushar via Outlook.',
 ARRAY['HubSpot CRM Guide'], FALSE),

('Contracts', 'What happens after Dr. Patel signs the contract?',
 'Fully executed PDF downloaded from DocuSign, attached to HubSpot Deal and Company. Final completion note logged. Company lifecycle status → active contracted partner. Slack + email confirmation sent.',
 ARRAY['HubSpot CRM Guide'], FALSE),

-- Escalate (known unresolved issues)
('Escalate', 'Aloware calls are not logging in HubSpot. What do I do?',
 'This is a known recurring issue with no documented fix. Escalate to Muhammad Arham immediately and flag in #hubspot-issues with: deal name, setter name, time of call.',
 ARRAY['Slack audit'], TRUE),

('Escalate', 'My Aloware number is showing as Spam to recipients. What do I do?',
 'Known recurring issue. Request a new number from Muhammad Arham via Slack. No internal SOP exists yet — Arham handles the Aloware admin task.',
 ARRAY['Slack audit'], TRUE),

('Escalate', 'I cannot select a contact disposition after a call — there is a red X.',
 'Known intermittent bug with no documented fix. Escalate to Muhammad Arham. Note the deal name, time, and the disposition you were trying to select.',
 ARRAY['Slack audit'], TRUE),

('Escalate', 'The contract sent the wrong name or went to the wrong provider. What do I do?',
 'CRITICAL — Do NOT send another contract. Contact JJ Gilmore and Muhammad Arham immediately. As of June 2026, the contract automation is under manual processing mode due to this exact issue.',
 ARRAY['Slack audit'], TRUE)

ON CONFLICT DO NOTHING;

-- Done
SELECT 'Schema initialized. ' || COUNT(*) || ' Q&A pairs seeded.' AS status FROM qa_pairs;
