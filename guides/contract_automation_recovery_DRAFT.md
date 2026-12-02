# Contract Automation — Error Recovery Guide

> ⚠️ **DRAFT — CONTENT REQUIRED**
> This guide structure has been prepared but the specific steps below marked
> `[TODO: fill in]` need to be completed by the CBS team before this guide
> can be published or embedded into the bot's RAG knowledge base.
>
> **Owner:** Muhammad Arham / Umair Habib
> **Priority:** P0 — Bot will always escalate contract automation questions until this is complete
> **Status:** Disabled as of June 2026

---

## Overview

`[TODO: fill in — What does the contract automation do? Which systems does it connect?
Example: "The contract automation sends HubSpot deals through DocuSign for e-signature
and updates the deal stage when signed."]`

**Systems involved:** `[TODO: list the platforms — e.g., HubSpot, Zapier, DocuSign, AWS Lambda, etc.]`

**Who uses it:** `[TODO: who triggers or depends on this automation — Setters? Closers? JJ?]`

---

## Current Status

- **Status:** Disabled / not working as of `[TODO: date it stopped working]`
- **Root cause:** `[TODO: what caused it to break]`
- **Workaround in use:** `[TODO: what is the team doing manually right now while it's disabled]`

---

## Error Types & Recovery Steps

### Error 1: `[TODO: name of most common error]`

**What it looks like:**
`[TODO: describe the error message or symptom the user sees]`

**What causes it:**
`[TODO: root cause — e.g., "DocuSign token expired", "Zapier webhook URL changed", etc.]`

**Recovery steps:**
1. `[TODO: step 1]`
2. `[TODO: step 2]`
3. `[TODO: step 3]`

**Who can fix it:** `[TODO: Arham / Umair / Asaar team]`
**Time to fix:** `[TODO: estimated time — e.g., 5 minutes / requires deployment]`

---

### Error 2: `[TODO: second most common error]`

**What it looks like:**
`[TODO]`

**Recovery steps:**
1. `[TODO]`
2. `[TODO]`

---

### Error 3: `[TODO: add more as needed]`

---

## How to Verify the Automation is Working

`[TODO: what should a working run look like? What can someone check to confirm it's fixed?
Example: "Go to HubSpot > Automations > [name] and check that the last run shows 'Success'.
Then move a test deal to the 'Contract Sent' stage and verify the contract email is sent within 2 minutes."]`

---

## Re-enabling the Automation

`[TODO: step-by-step instructions for turning the automation back on when ready]`

1. `[TODO]`
2. `[TODO]`
3. `[TODO]`

**Test procedure after re-enabling:**
`[TODO: how to validate it works before pointing real deals through it]`

---

## Known Limitations

`[TODO: any known edge cases, deal types that don't work, manual overrides needed, etc.]`

---

## Escalation

If none of the above resolves the issue, contact:
- **Muhammad Arham** — technical troubleshooting
- **Umair Habib** — if infrastructure changes are needed

---

> **For the RAG bot:** Once this guide is complete, upload it to the MinIO/S3
> `guides/` bucket. The ingestion Lambda will automatically chunk and embed it,
> and the bot will begin answering contract automation questions instead of always escalating.
