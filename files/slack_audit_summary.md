# Asaar Medical — Slack Audit Summary
**Channels Audited:** #cbs-team | #hubspot-issues  
**Date Range:** October 2024 – June 2026  
**Compiled:** June 2026

---

## Channel Overview

| Channel | Type | Created | Creator |
|---|---|---|---|
| #cbs-team | Public | July 2025 | JJ Gilmore |
| #hubspot-issues | Private | October 2024 | JJ Gilmore |

---

## Issue Log — 11 Recurring Issues Identified

### Issue 1: Aloware Calls Not Logging in HubSpot
- **Frequency:** Very High (8+ separate incidents)
- **Who Reported:** Multiple setters
- **Description:** Calls made via Aloware dialer not appearing in HubSpot deal activity timeline after completion.
- **Current Workaround:** Arham advised waiting for Aloware sync delay (no defined timeframe given).
- **Resolution Status:** ❌ Unresolved — no permanent fix, no SOP, no ClickUp task confirmed.
- **RAG Answer Available:** No

---

### Issue 2: Aloware Number Flagged as Spam
- **Frequency:** High (6+ unique users affected)
- **Who Reported:** Multiple setters across both channels
- **Description:** Dialer number showing as "Spam Likely" to recipients, causing call rejection rates to spike.
- **Current Workaround:** Request new number from Arham (manual Aloware admin task). Steps copy-pasted from Aloware support — not an internal SOP.
- **Resolution Status:** ⚠️ Workaround only — no prevention protocol, no internal guide.
- **RAG Answer Available:** No

---

### Issue 3: HubSpot Cannot Send Email from Deal Records
- **Frequency:** Medium (5+ deal records reported)
- **Who Reported:** Setters and closers
- **Description:** Outbound email fails from specific deal records even when previously functional. No error message consistently reported.
- **Current Workaround:** None documented.
- **Resolution Status:** ❌ Unresolved — no root cause identified, no fix documented.
- **RAG Answer Available:** No

---

### Issue 4: Contract Automation Failure — Wrong Name / Wrong Provider
- **Frequency:** Critical (resulted in near-loss of $7M provider — Dr. Boun incident, May 22 2026)
- **Who Reported:** JJ Gilmore
- **Description:** Three sub-problems identified:
  1. Wrong name populated in welcome email (first name "Singh" used instead of correct first name)
  2. Contracts sent to wrong providers
  3. Contract automation stopped entirely after incident — team reverted to manual processing as of June 2026
- **Current Workaround:** Manual contract processing (bypasses all automation).
- **Resolution Status:** 🔴 CRITICAL — automation currently disabled. No error recovery SOP exists.
- **RAG Answer Available:** Partial (happy path only in Contract Automations doc)

---

### Issue 5: HubSpot Data Corruption / Disappearance After Imports
- **Frequency:** Medium-High (occurs after each import cycle)
- **Who Reported:** JJ Gilmore, Arham
- **Description:**
  - Wakely numbers disappearing from deal cards post-import
  - Target Doctor (TD) name mismatch — name at top of record doesn't match TD in body
  - Cell phone numbers changing or disappearing after bulk import
- **Current Workaround:** Manual review and correction by Arham post-import.
- **Resolution Status:** ❌ Unresolved — no import QA checklist, no post-import verification SOP.
- **RAG Answer Available:** No

---

### Issue 6: Disqualified Leads Appearing in Active Setter Pipelines
- **Frequency:** Medium-High (recurring after imports)
- **Who Reported:** JJ Gilmore (flagged as urgent — causes embarrassment on closer calls)
- **Description:** DQ'd leads (with negative TIN scores) surfacing in setter lists and being called by reps.
- **Current Workaround:** Manual removal by Arham when flagged.
- **Resolution Status:** ❌ Unresolved — import filter logic for DQ'd leads not documented.
- **RAG Answer Available:** No

---

### Issue 7: Contact Disposition Red X — Cannot Select
- **Frequency:** Intermittent
- **Who Reported:** Multiple setters
- **Description:** After a call, the contact disposition field shows a red X and cannot be selected. Blocks post-call logging.
- **Current Workaround:** None documented.
- **Resolution Status:** ❌ Unresolved — no bug report filed, no workaround.
- **RAG Answer Available:** No

---

### Issue 8: Aloware Call Goes Directly to Disposition (No Ring / No VM)
- **Frequency:** Recurring
- **Who Reported:** Multiple setters
- **Description:** Call neither rings nor goes to voicemail — jumps straight to disposition screen. Recorded as abandoned call on HubSpot record.
- **Current Workaround:** None documented.
- **Resolution Status:** ❌ Unresolved — no root cause or fix documented.
- **RAG Answer Available:** No

---

### Issue 9: Power Automate License Expiry — MS Forms Flow Broken
- **Frequency:** One confirmed incident (March 25, 2026)
- **Who Reported:** Arham
- **Description:** Wateen's Power Automate Premium license expired, breaking the MS Forms → HubSpot integration entirely.
- **Current Workaround:** Unknown — no confirmed resolution in Slack.
- **Resolution Status:** ⚠️ Status unknown — no follow-up confirmation in either channel.
- **RAG Answer Available:** No

---

### Issue 10: TD Mobile Validation Field Not Saving
- **Frequency:** Ongoing
- **Who Reported:** Multiple setters
- **Description:** Setters marking bad cell numbers under "TD: Mobile Validation" but the field does not persist. They resort to leaving manual notes instead, defeating the automation.
- **Current Workaround:** Manual notes on deal record.
- **Resolution Status:** ❌ Bug unresolved — field behavior documented in guides but the save failure is not.
- **RAG Answer Available:** Partial (guide covers correct usage, not the failure mode)

---

### Issue 11: Zapier/Outlook Admin Approval Emails Sent to Dr. Patel
- **Frequency:** One confirmed incident
- **Who Reported:** JJ Gilmore (escalated urgently)
- **Description:** Zapier OAuth approval emails for Outlook connection were routed to Dr. Patel (the client's principal) instead of the CBS team. Created significant trust concern.
- **Current Workaround:** Resolved manually in that instance.
- **Resolution Status:** ⚠️ Resolved once but no protocol established to prevent recurrence. Admin approval routing not documented.
- **RAG Answer Available:** No

---

## Feature / Process Requests Identified in Slack (Not Issues)

These were requested verbally and actioned but never formally documented:

| Request | Requested By | Status |
|---|---|---|
| Zoom: alternate host for 5 team members | JJ | Unknown |
| Zoom: SMS activation | JJ | Unknown |
| Zoom: post-call transcript automation | JJ | Unknown |
| Dashboard: 2027 data addition | JJ | Unknown |
| Dashboard: LEAD-X2 field rename | JJ | Unknown |
| Dashboard: UAT → live publish process | JJ | Unknown |
| Closer Pipeline Sheet: No Show/Reschedule in wrong tab | JJ | Flagged only |
| Re-engagement list: soft-DQ leads from 2025 | JJ | Flagged only |
| HubSpot timezone fix (MI/OH showing CST) | JJ | Flagged only |
| Humblefax: fax not going through (one record) | Setter | Flagged only |
| Booked meetings disappearing from HubSpot | Setter | Flagged only |
| HubSpot email already linked to another record error | Setter | Flagged only |

---

## Key People Identified in Channels

| Name | Role |
|---|---|
| JJ Gilmore | Team Lead / Operations Manager |
| Muhammad Arham | Technical Admin (HubSpot, Aloware, AWS, Zapier) |
| Wateen | Admin (MS Forms, Power Automate) |
| Bhuvana | Data Cleaning / Import Specialist |
| Willie, Jackie, Tushar | Closers (welcome email senders) |
| Dr. Patel | Client Principal |
