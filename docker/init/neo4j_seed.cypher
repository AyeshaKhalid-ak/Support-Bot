// ──────────────────────────────────────────────────────────────────
// neo4j_seed.cypher — Seeds real audit clusters into Neo4j
// Source: Slack audit (Oct 2024 – Jun 2026), 11 confirmed issues
// Run with:
//   docker exec asaar-neo4j cypher-shell -u neo4j -p AsaarLocal2024! < neo4j_seed.cypher
// ──────────────────────────────────────────────────────────────────

// Ensure idempotent: only create if cluster_id not present
MERGE (c:Cluster {cluster_id: 'AUDIT-001'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Aloware Calls Not Logging in HubSpot',
    c.summary         = 'Calls made via Aloware dialer not appearing in HubSpot deal activity timeline after completion. 8+ separate incidents across both channels. No permanent fix or SOP confirmed.',
    c.priority        = 'P1',
    c.state           = 'active',
    c.gap_severity    = 0.9,
    c.frequency_score = 8,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-002'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Aloware Number Flagged as Spam',
    c.summary         = 'Dialer number showing as "Spam Likely" to recipients causing call rejection rates to spike. 6+ unique users affected. Workaround: request new number from Arham (manual Aloware admin task). No internal SOP.',
    c.priority        = 'P1',
    c.state           = 'active',
    c.gap_severity    = 0.8,
    c.frequency_score = 6,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-003'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'HubSpot Cannot Send Email from Deal Records',
    c.summary         = 'Outbound email fails from specific deal records even when previously functional. 5+ deal records reported. No error message consistently reported. No root cause identified, no fix documented.',
    c.priority        = 'P1',
    c.state           = 'active',
    c.gap_severity    = 0.7,
    c.frequency_score = 5,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-004'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'CONTRACT AUTOMATION CRITICAL FAILURE — Dr. Boun Incident',
    c.summary         = 'Three sub-problems: (1) Wrong name populated in welcome email — first name "Singh" used instead of correct first name. (2) Contracts sent to wrong providers. (3) Contract automation stopped entirely after May 22 2026 incident. Team reverted to manual processing. Near-loss of $7M provider.',
    c.priority        = 'P0',
    c.state           = 'active',
    c.gap_severity    = 1.0,
    c.frequency_score = 3,
    c.slack_channel   = 'cbs-team',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-005'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Power Automate License Expired — MS Forms Flow Broken',
    c.summary         = 'Wateen\'s Premium Power Automate license expired March 25, breaking the MS Forms automation flow. No license monitoring or renewal SOP exists. Forms submissions not flowing through.',
    c.priority        = 'P1',
    c.state           = 'active',
    c.gap_severity    = 0.85,
    c.frequency_score = 2,
    c.slack_channel   = 'cbs-team',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-006'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Post-Import Data Corruption — Wakely Numbers & Phone Fields',
    c.summary         = 'Wakely numbers disappearing after imports, TD mismatches, phone numbers corrupted. No formal pre/post import verification checklist. Disqualified leads with negative TIN scores appearing in setter pipelines.',
    c.priority        = 'P1',
    c.state           = 'active',
    c.gap_severity    = 0.75,
    c.frequency_score = 4,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-007'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Contact Disposition Red X Bug',
    c.summary         = 'Intermittent red X on disposition field post-call. No workaround documented. Affects call outcome recording.',
    c.priority        = 'P2',
    c.state           = 'active',
    c.gap_severity    = 0.6,
    c.frequency_score = 3,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-008'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Aloware Direct-to-Disposition Bug',
    c.summary         = 'Calls jumping straight to disposition without ringing or going to voicemail. Recorded as abandoned calls. Distorts call metrics and setter performance reports.',
    c.priority        = 'P2',
    c.state           = 'active',
    c.gap_severity    = 0.6,
    c.frequency_score = 3,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-009'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'Zapier Admin Approval Email Protocol Missing',
    c.summary         = 'No formal process to prevent admin/OAuth approval emails from reaching Dr. Patel or other client principals. Risk of unauthorized access or client confusion.',
    c.priority        = 'P2',
    c.state           = 'active',
    c.gap_severity    = 0.55,
    c.frequency_score = 2,
    c.slack_channel   = 'cbs-team',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-010'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'TD Mobile Validation Field Not Saving',
    c.summary         = 'TD Mobile Validation field does not persist after marking. Defeats the wrong-number automation that relies on this field to route contacts correctly.',
    c.priority        = 'P2',
    c.state           = 'active',
    c.gap_severity    = 0.6,
    c.frequency_score = 2,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

MERGE (c:Cluster {cluster_id: 'AUDIT-011'})
SET c.tenant_id       = 'asaar-medical',
    c.title           = 'HubSpot Timezone Mis-mapping (MI/OH showing as CST)',
    c.summary         = 'Michigan and Ohio contacts incorrectly mapped as CST timezone. Should be EST. Affects call scheduling and compliance with calling hour regulations.',
    c.priority        = 'P2',
    c.state           = 'active',
    c.gap_severity    = 0.5,
    c.frequency_score = 2,
    c.slack_channel   = 'hubspot-issues',
    c.created_at      = datetime(),
    c.updated_at      = datetime();

// One resolved cluster to test the archived state display
MERGE (c:Cluster {cluster_id: 'AUDIT-000'})
SET c.tenant_id        = 'asaar-medical',
    c.title            = 'DocuSign Integration Setup Guide Created',
    c.summary          = 'DocuSign integration guide was documented and published in the guides library. Setters can now follow the guide to connect contracts without admin involvement.',
    c.priority         = 'P3',
    c.state            = 'archived',
    c.gap_severity     = 0.3,
    c.frequency_score  = 1,
    c.slack_channel    = 'cbs-team',
    c.resolved_by      = 'Umair Habib',
    c.resolved_at      = '2026-05-15T12:00:00Z',
    c.resolution_source = 'guide',
    c.created_at       = datetime(),
    c.updated_at       = datetime();

RETURN 'Seed complete: 11 active clusters + 1 archived' AS status;
