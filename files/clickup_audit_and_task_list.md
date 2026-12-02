# Asaar Medical — ClickUp Audit & Pending Task List
**Status:** ClickUp workspace not yet read (pending audit)  
**Pre-populated:** From Slack channel analysis  
**Compiled:** June 2026

---

## ClickUp Workspace Details

- **Workspace Name:** ASAAR Medical
- **Default Assignee:** Muhammad Arham
- **Audit Status:** 🔴 Not yet pulled — to be completed in next session

---

## Proposed ClickUp Space Structure (Recommended)

```
Space: Asaar Medical
  └── Folder: Support Issues
        ├── List: HubSpot & CRM
        ├── List: Aloware & Dialer
        ├── List: Automations (AWS / Zapier)
        ├── List: Fax & Forms (Humblefax / MS Forms / Power Automate)
        └── List: Uncategorized
  └── Folder: Documentation
        ├── List: Guides to Update
        └── List: Guides to Create
```

---

## Pre-Identified Tasks from Slack (Pending Cross-Check Against ClickUp)

These tasks need to be verified against the ClickUp workspace — each may already exist (open/closed/stale) or may need to be newly created.

### 🔴 P0 — Critical

| # | Task Title | Description | List | Assigned To |
|---|---|---|---|---|
| 1 | Contract Automation Error Recovery SOP | Automation currently disabled since May 22 incident (Dr. Boun). Need error recovery process, wrong-name prevention, and how to safely stop/void a DocuSign send. | Automations (AWS/Zapier) | Muhammad Arham |
| 2 | Contract Automation — Root Cause Investigation | Investigate why provider name "Singh" populated incorrectly in welcome email and why contracts triggered for wrong providers. | Automations (AWS/Zapier) | Muhammad Arham |

---

### 🟠 P1 — High Priority

| # | Task Title | Description | List | Assigned To |
|---|---|---|---|---|
| 3 | Aloware Call Logging Failure — Fix & SOP | Calls not appearing in HubSpot activity. Investigate sync delay, identify root cause, document fix and SOP. | Aloware & Dialer | Muhammad Arham |
| 4 | Aloware Spam Number — Prevention Protocol | Numbers showing as "Spam Likely". Need internal SOP for requesting replacement numbers and long-term prevention strategy. | Aloware & Dialer | Muhammad Arham |
| 5 | Power Automate License Monitoring & Renewal SOP | Wateen's Premium license expired March 25, breaking MS Forms flow. Need license monitoring process and renewal checklist. | Fax & Forms | Muhammad Arham |
| 6 | Post-Import Data QA Checklist | Wakely numbers disappearing, TD mismatches, phone numbers corrupted after imports. Need formal pre/post import verification steps. | HubSpot & CRM | Muhammad Arham |
| 7 | DQ'd Lead Exclusion from Import Filter | Disqualified leads (negative TIN scores) surfacing in setter pipelines. Need import filter logic documented and enforced. | HubSpot & CRM | Muhammad Arham |

---

### 🟡 P2 — Medium Priority

| # | Task Title | Description | List | Assigned To |
|---|---|---|---|---|
| 8 | HubSpot Email Send Failure — Root Cause | Deals unable to send outbound email even when previously functional. Need investigation and fix. | HubSpot & CRM | Muhammad Arham |
| 9 | Contact Disposition Red X Bug — Workaround & Fix | Intermittent red X on disposition field post-call. No workaround documented. | HubSpot & CRM | Muhammad Arham |
| 10 | Aloware Direct-to-Disposition Bug | Calls jumping straight to disposition without ringing or going to voicemail. Recorded as abandoned calls. | Aloware & Dialer | Muhammad Arham |
| 11 | Zapier Admin Approval Email Protocol | Formal process needed so admin/OAuth approval emails never reach Dr. Patel or client principals. | Automations (AWS/Zapier) | Muhammad Arham |
| 12 | TD Mobile Validation Field Not Saving — Bug | Field does not persist after marking. Defeats the wrong-number automation. | HubSpot & CRM | Muhammad Arham |
| 13 | Failed Fax Auto-Retry Setup (Zapier) | Mentioned in Sales Flow V2 but never confirmed as built. Verify and document. | Fax & Forms | Muhammad Arham |
| 14 | Dashboard Homepage Setup Guide (Missing Screenshots) | User guides reference screenshots that are not included. Need completed setup guide. | Guides to Update | Muhammad Arham |
| 15 | HubSpot Timezone Fix (MI/OH showing as CST) | Michigan and Ohio incorrectly mapped as CST. Should be EST. | HubSpot & CRM | Muhammad Arham |
| 16 | Lead Score Criteria — Complete the Guide Section | User Guide has a section header for Lead Score Criteria but no content. | Guides to Create | Muhammad Arham |

---

### 🔵 P3 — Low Priority / Feature Requests

| # | Task Title | Description | List | Assigned To |
|---|---|---|---|---|
| 17 | Zoom: Alternate Host Setup for 5 Team Members | JJ requested alternate host access for 5 members. | Uncategorized | Muhammad Arham |
| 18 | Zoom: SMS Activation | JJ requested SMS activation on Zoom. | Uncategorized | Muhammad Arham |
| 19 | Zoom: Post-Call Transcript Automation | Capture call transcripts post-Zoom call. | Uncategorized | Muhammad Arham |
| 20 | Closer Pipeline Sheet: No Show/Reschedule Tab Fix | "No Show/Reschedule" incorrectly populating in "Close Lost" tab of Closer Pipeline Google Sheet. | HubSpot & CRM | Muhammad Arham |
| 21 | Re-engagement List: Soft-DQ Leads from 2025 | Export soft-disqualified leads from 2025 for remarketing campaign. | HubSpot & CRM | Muhammad Arham |
| 22 | Dashboard: 2027 Data Addition | Add 2027 data to the executive dashboard. | HubSpot & CRM | Muhammad Arham |
| 23 | Dashboard: LEAD-X2 Field Rename | Rename field from "Lead Program" to "Lead Type" (or vice versa — clarify with JJ). | HubSpot & CRM | Muhammad Arham |
| 24 | Booked Meetings Disappearing from HubSpot | Reported intermittently — may be a deal stage issue. Needs investigation. | HubSpot & CRM | Muhammad Arham |
| 25 | HubSpot Email Already Linked to Another Record Error | Error when trying to associate email to a new record. | HubSpot & CRM | Muhammad Arham |

---

## Guides That Need to Be Created (Documentation Folder Tasks)

| # | Guide Title | Priority | Based On |
|---|---|---|---|
| G1 | Contract Automation Error Recovery Guide | P0 | Issue #4 |
| G2 | Aloware Call Logging Troubleshooting Guide | P1 | Issue #1 |
| G3 | Aloware Spam Number — How to Request Replacement | P1 | Issue #2 |
| G4 | Post-Import Data Verification Checklist | P1 | Issue #5 |
| G5 | Power Automate License Renewal SOP | P1 | Issue #9 |
| G6 | DQ'd Lead Import Filter — How It Works | P1 | Issue #6 |
| G7 | Zapier Admin Approval Email Protocol | P2 | Issue #11 |
| G8 | HubSpot Email Send Failure — Troubleshooting | P2 | Issue #3 |
| G9 | Contact Disposition Error (Red X) — Workaround | P2 | Issue #7 |
| G10 | Lead Score Criteria Explainer | P2 | Missing from User Guide |
| G11 | Activity Score — Practical Guide for Setters | P3 | Partial in guides |
| G12 | Nurture Reassignment 24hr Rule — What to Expect | P3 | Sales Flow V2 |

---

## Notes

- ClickUp workspace pull is the next step. Once pulled, each task above will be:
  - Marked ✅ Already exists (open or closed)
  - Marked ⚠️ Exists but stale
  - Marked 🆕 Does not exist — needs creation
- This document will be updated after ClickUp audit is complete.
