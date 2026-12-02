# Asaar Medical — Guides & Documentation Knowledge Base
**Sources:** 6 documents uploaded from Google Drive  
**Compiled:** June 2026

---

## Document Inventory

| # | Document | Version | Quality | Coverage |
|---|---|---|---|---|
| 1 | ASAAR Process Overview | V1 | ⚠️ Brief | High-level happy path only |
| 2 | ASAAR Medical — Sales Flow (Original) | V1 | ✅ Good | Deal creation, roles, dispositions |
| 3 | ASAAR Medical — Sales Flow V2 | V2 | ✅ Solid | Most detailed — pipeline, stages, automations |
| 4 | ASAAR Medical — User Guide (Original) | V1 | ✅ Good | HubSpot UI, deal tabs, call flow |
| 5 | ASAAR Medical — User Guide 1.0 | V1.0 | ✅ Best UG | Updated disposition tables, mobile validation |
| 6 | Contract Automations | V1 | ⚠️ Partial | Happy path only, no error handling |
| 7 | Guide to HubSpot CRM & Contract Updates | Latest | ✅ Most Complete | Full end-to-end with DocuSign field mapping |

---

## What Is Documented — RAG-Ready Knowledge

### A. End-to-End Sales Process

**Stage 1 — Lead Import & Identification**
- Bhuvana receives Wakely/PowerBI Excel files, cleans and imports as HubSpot contacts
- AWS Script 1: Matches contacts to companies via TIN — creates new company if TIN not found
- AWS Script 2: Flags primary Target Doctor (TD) based on mobile phone presence → highest Potential Shared Savings → highest patient count
- Manual TD override: Changing a contact to TD auto-marks all others in same company as "Other Doctor" (takes up to 5 minutes)
- Deal Owner and Data Intake Specialist sync automatically to associated Company and Contact

**Stage 2 — Setter Outreach**
- Office number deals → routed to VAs (Data Intake Specialists) → PSF playbook → Humblefax if needed → PSF Complete
- Cell phone deals → routed to Setters → Aloware dialer → HubSpot Scheduler for appointment booking
- Meeting booked → deal moved to Closed Won → auto-creates deal in Closer Pipeline

**Stage 3 — Closer / Contract**
- Closer selects correct MS Form based on contract/lead type (6 types with automated sync, 5 manual attach)
- Form submission → HubSpot Contract tab updated → Slack #bot-contract-updates notification
- Closer verifies data in Contract tab vs. HubSpot Note
- Set "Send Contract" = Yes → triggers DocuSign send (DO NOT send manually or directly from DocuSign)
- Contract sent → HubSpot stage updates to "Contract Sent" → row written to 2025 SET BOARD Google Sheet → Slack + email alerts

**Stage 4 — Signing & Completion**
- Provider signs → HubSpot stage → "Contract Signed" → Zapier triggers 3 welcome emails (Willie, Jackie, Tushar via Outlook)
- Dr. Patel signs → PDF downloaded from DocuSign → attached to HubSpot Deal and Company → lifecycle status updated → Slack + email confirmation

---

### B. Deal Creation Rules

- One active deal per company at a time in Setter Pipeline
- Deal created only when: "Create deal in Setter's Pipeline" = Yes AND company has zero open deals
- Wakely thresholds (either condition):
  - Option A: ≥50 patients, Risk Score ≥1.1, Shared Savings ≥$80,000
  - Option B: ≥100 patients, Shared Savings ≥$50,000 (any risk score)
- All new deals land in "Unassigned New Leads" stage
- Company data (phones, fax, email, address, IDs) auto-copied into deal on creation

---

### C. Pipeline Stages — Setter Pipeline

| Stage | How Deal Gets There |
|---|---|
| Unassigned New Leads | Auto on deal creation |
| New Leads (Cellphone) | Automation (currently OFF) |
| New Leads (Office) | Automation (currently OFF) |
| PSF Attempt | Manual by deal owner |
| PSF Complete | Auto after PSF sent |
| Direct Attempt (Cellphone/Office) | Manual |
| Direct Complete (Cellphone/Office) | Manual |
| Appointment Booked | Auto when meeting logged (type: "Appointment with Doctor") |
| Disqualified | Manual — triggers mandatory disposition popup |
| Nurture / Nurture-Reassign | Manual — resets Activity Score to zero |

---

### D. Call Disposition Reference (Standardized)

| Old Outcome | New Standardized Outcome | Activity Score Impact |
|---|---|---|
| No Answer / Mailbox not set up / Office closed | No Answer | 0 pts (Call) |
| Left Voicemail | Left Voicemail | +100 pts (Call) |
| Left Live Message / Message with Receptionist | Left a Live Message | +100 pts (Call) |
| Busy / Fast Busy | Busy / Fast Busy Signal | +100 pts (Call) |
| Automated Office Message / Office Closed | Automated Office Message | 0 pts (Call) |
| Wrong Number | Wrong Number | 0 pts (Call) |
| Disconnected | Disconnected | 0 pts (Call) |
| Connected / v2v-Interested / v2v-Send More Info | Connected Interested | +500 pts (Call) + 50 pts (Contact) |
| v2v-Send More Info | Connected Interested, Send More Info | +500 pts (Call) + 95 pts (Contact) |
| v2v-Needs Decision-Maker | Connected Needs to Talk to Decision-Maker | +500 pts (Call) + 40 pts (Contact) |
| Not Interested, Call Back Later | Connected Not Interested (Call Back Later) | +500 pts (Call) - 30 pts (Contact) |
| Not Interested | Connected Not Interested (Final) | +500 pts (Call) - 100 pts (Contact) |
| Appointment Booked | Appointment Scheduled | +500 pts (Call) + 100 pts (Contact) |
| DNC | Do Not Call (DNC) | -150 pts (Contact) |
| Call Back / OM Busy | Call Back Later | +40 pts (Contact) |
| PSF Sent - Confirmed | PSF Sent - Confirmed | +30 pts (Contact) |
| Multiple Missed / No Response 5 Calls | Appointment Missed / No Show | +30 pts (Contact) |
| Retired / Sold Practice / Deceased | No Longer Practicing | -100 pts (Contact) |
| Low Patient Count / Low Savings / PAC Only | Not Qualified | -100 pts (Contact) |

---

### E. Deal Value Criteria

| Potential Shared Savings | Deal Value |
|---|---|
| > $250,000 | High Value |
| $100,000 – $250,000 | Medium Value |
| < $100,000 | Low Value |

---

### F. Disqualified Deal Dispositions (Mandatory)

Retired/Retiring | Sold Practice | Never Interested - DNC | Deceased | Low Patient Count | Low Shared Savings | Post-Acute Care Patients Only | ACO Dissolution | NI - New ACO Enrollee | NI - Possible Interest Next Cycle | NI - At the Moment Call Back | Employed | Contract WON - PY2026 | 2024 Deals Lost (Qualified for 2026) | Member of ASAAR Medical | Not Qualified (Reach) | Other

---

### G. Mobile Validation / Wrong Number Path

1. Mark "TD: Mobile Validation" as: Wrong Number / Disconnected / Family Member
2. Popup appears — select which number is wrong: TD Cell / Office Numbers / Fax Number
3. System clears the number, moves it to z_old_numbers field, resets validation field
4. Note: If field fails to save, this automation does not trigger (known bug — no fix documented)

---

### H. Contract Types & MS Forms

| Contract / Lead Type | Workflow |
|---|---|
| ASAAR PY27 LEAD | Automated Sync (MS Form) |
| ASAAR PY27 MSSP | Automated Sync (MS Form) |
| PPIPA PY27 LEAD | Automated Sync (MS Form) |
| MSMP PY27 LEAD | Automated Sync (MS Form) |
| TARGET HEALTH PY27 LEAD | Automated Sync (MS Form) |
| SIGMD PY27 LEAD | Automated Sync (MS Form) |
| CCNC PY27 LEAD | Manual Attach File |
| TARGET HEALTH PY27 MSSP | Manual Attach File |
| SIGMD PY27 MSSP | Manual Attach File |
| ATLAS PY27 MSSP | Manual Attach File |
| CCNC PY27 MSSP | Manual Attach File |

**CRITICAL:** Never send contracts manually outside HubSpot or directly from DocuSign. This bypasses validation, skips Google Sheet tracking, and breaks onboarding automations. To resend: contact Bhuvana/CBS to void old contract and clear HubSpot fields first.

---

### I. Lifecycle Stage → Deal Stage Mapping

| Deal Stage | Lifecycle Stage |
|---|---|
| Unassigned New Leads | Pending Outreach |
| New Lead (Cellphone/Office) | Pending Outreach |
| PSF Attempt | Pre-Set Form Attempting |
| PSF Complete | Pre-Set Form Complete |
| Direct Attempt (Cellphone/Office) | Direct Call Attempting |
| Direct Complete (Cellphone/Office) | Direct Call Complete |
| Appointment Booked | Appointment Booked |
| Disqualified | Disqualified |
| Nurture - Reassign | Nurture |

---

### J. HubSpot Deal Tab Order (Mandatory — Both Setter and Closer Pipelines)

High Priority (2.0) → Hot Leads (2.0) → Call Back (2.0) → Send Email (2.0) → PSF Complete - Hot (2.0) → PSF Complete - All (2.0) → Medium Priority (2.0) → Warm Leads (2.0) → Low Priority (2.0) → New Cellphones (2.0) → New Office (2.0) → Cold Leads (2.0) → ACO Member (2.0) → All Deals (2.0)

---

### K. Roles Summary

| Role | Assigned As | Sees | Notifications |
|---|---|---|---|
| Setter | Deal Owner (Setter Pipeline) | Own deals only | Reminders for calls, outcomes, stages |
| Closer | Deal Owner (Closer Pipeline) | Own deals only | Contract stage alerts |
| Data Intake Specialist | DIS field (not Deal Owner) | Own assigned deals | New leads, PSF stage alerts |
| Manager | N/A | All deals | Stalled deals (7+ days), stage mismatches |

---

## What Is NOT Documented — Gap List

| # | Missing Topic | Priority |
|---|---|---|
| 1 | Aloware call logging failure SOP | P1 |
| 2 | Aloware spam number — how to request new number + prevention | P1 |
| 3 | HubSpot email send failure — root cause + fix | P2 |
| 4 | Contract automation error recovery (wrong name, wrong send, how to stop DocuSign) | P0 |
| 5 | Post-import data QA checklist | P1 |
| 6 | DQ'd lead exclusion from import filter | P1 |
| 7 | Contact disposition red X error — workaround | P2 |
| 8 | Aloware direct-to-disposition bug — workaround | P2 |
| 9 | Power Automate license monitoring + renewal SOP | P1 |
| 10 | Zapier admin approval email routing protocol | P2 |
| 11 | Lead Score criteria (section header exists in User Guide — content is blank) | P2 |
| 12 | Failed fax auto-retry setup guide (Zapier — mentioned but not documented) | P2 |
| 13 | Nurture reassignment 24hr rule — what team members see/experience | P3 |
| 14 | Dashboard homepage setup (screenshots referenced in guides are missing) | P2 |
| 15 | Activity score impact on deal routing — practical guide | P3 |
