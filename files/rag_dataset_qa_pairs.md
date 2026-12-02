# Asaar Medical — RAG Dataset (Q&A Pairs)
**Status:** Ready for embedding  
**Source:** All 7 guides + Slack channel history  
**Compiled:** June 2026

Format: Each entry = one embeddable chunk with question, answer, and source tag.

---

## SECTION 1: Process & Pipeline

**Q: What is the end-to-end sales process for Asaar Medical?**  
A: Raw provider data is received from Wakely/PowerBI, cleaned by Bhuvana, and imported into HubSpot as contacts. Two AWS automations run: the first associates contacts with companies via TIN, the second selects the Target Doctor. Deals are created in the Setter Pipeline. VAs handle office-number deals via the PSF playbook and Humblefax. Setters call cell-number deals via Aloware and book appointments using the HubSpot Scheduler. When an appointment is booked, the setter deal closes and a new deal is created in the Closer Pipeline. The Closer submits an MS Form, verifies data in HubSpot, sets "Send Contract" = Yes to trigger DocuSign. Provider signs → welcome emails auto-sent. Dr. Patel signs → contract completed, HubSpot and Google Sheet updated.  
*Source: Process Overview, Sales Flow V2, HubSpot CRM Guide*

---

**Q: How are new deals created and what are the Wakely thresholds?**  
A: A deal is created when a company meets either: (Option A) ≥50 patients, Risk Score ≥1.1, Shared Savings ≥$80,000 — or — (Option B) ≥100 patients, Shared Savings ≥$50,000 (any risk score). The field "Create deal in Setter's Pipeline" must be Yes and the company must have zero open deals. All new deals land in the "Unassigned New Leads" stage.  
*Source: Sales Flow V2*

---

**Q: Can a company have more than one active deal at a time?**  
A: No. Each company can only have one open deal in the Setter Pipeline at a time. Duplicate prevention is automatic — a new deal will not be created if an open deal already exists for that company.  
*Source: Sales Flow V2*

---

**Q: How is the Target Doctor selected?**  
A: The AWS automation selects the Target Doctor using this priority order: (1) If one contact has a mobile phone, they become TD. (2) If multiple contacts have mobiles, the one with highest Potential Shared Savings is chosen. (3) If still tied, the one with the highest number of patients. (4) If no mobile exists, the contact with an office phone and highest Shared Savings is chosen. Manually overriding TD marks all other contacts in that company as "Other Doctor" automatically (takes up to 5 minutes).  
*Source: Sales Flow V2, HubSpot CRM Guide*

---

**Q: What happens when a deal is moved to Closed Won in the Setter Pipeline?**  
A: Moving a Setter deal to Closed Won automatically creates a new deal in the "0a. Closer - ACO REACH" Closer Pipeline and assigns it to a Closer for contract management.  
*Source: HubSpot CRM Guide*

---

## SECTION 2: Deal Stages & Tabs

**Q: What is the correct deal tab order in HubSpot for both Setter and Closer pipelines?**  
A: High Priority (2.0) → Hot Leads (2.0) → Call Back (2.0) → Send Email (2.0) → PSF Complete - Hot (2.0) → PSF Complete - All (2.0) → Medium Priority (2.0) → Warm Leads (2.0) → Low Priority (2.0) → New Cellphones (2.0) → New Office (2.0) → Cold Leads (2.0) → ACO Member (2.0) → All Deals (2.0). Old users must manually add these tabs in this exact order.  
*Source: User Guide 1.0, HubSpot CRM Guide*

---

**Q: Which pipeline should setters use and which should closers use?**  
A: Setters use "1a General - ACO REACH". Closers use "0a. Closer - ACO REACH". Make sure the correct pipeline is selected at the top-left of the Deals window — otherwise your deals will not be visible.  
*Source: User Guide (Original)*

---

**Q: What is the PSF Complete stage and how does a deal get there?**  
A: PSF Complete means the Pre-Set Form has been sent and confirmed. The deal moves to this stage automatically after the PSF is sent via the playbook. It does not require manual movement.  
*Source: Sales Flow V2*

---

**Q: What does the Nurture - Reassign stage do?**  
A: When a deal is moved to Nurture - Reassign, its Activity Score is automatically reset to zero. The deal can then be reassigned to a new Setter. Managers are notified of the reassignment.  
*Source: Sales Flow V2, User Guide 1.0*

---

**Q: How do I add the HubSpot deal tabs if I am an existing user and don't see them?**  
A: Old/existing users must manually add the new deal tabs. Go to the Deals window, use the tab settings to add each tab in the correct order. New users will see the tabs automatically. The tabs must be added in this exact sequence: High Priority (2.0), Hot Leads (2.0), Call Back (2.0), Send Email (2.0), PSF Complete - Hot (2.0), PSF Complete - All (2.0), Medium Priority (2.0), Warm Leads (2.0), Low Priority (2.0), New Cellphones (2.0), New Office (2.0), Cold Leads (2.0), ACO Member (2.0), All Deals (2.0).  
*Source: User Guide (Original)*

---

## SECTION 3: Call & Contact Dispositions

**Q: What call disposition should I use when the line rang but nobody answered?**  
A: Use "No Answer". This applies when the line rang out, mailbox is full, mailbox not set up, or straight to voicemail. Activity score impact: 0 points.  
*Source: User Guide 1.0, HubSpot CRM Guide*

---

**Q: What is the difference between Left Voicemail and Left a Live Message?**  
A: "Left Voicemail" is used when you left a message on the doctor's voicemail system (+100 points). "Left a Live Message" (also called "Left Message with Receptionist") is used when you spoke to a real person such as a receptionist or office assistant and left a message with them (+100 points).  
*Source: User Guide 1.0*

---

**Q: What disposition do I use when I reach the doctor and they are interested?**  
A: Use "Connected Interested". This maps from old dispositions: Connected, v2v-Interested, v2v-Send More Info. Activity score: +500 points (Call) + 50 points (Contact).  
*Source: HubSpot CRM Guide, User Guide 1.0*

---

**Q: What happens to a deal's activity score when it is moved to Nurture - Reassign?**  
A: The activity score is automatically reset to zero when a deal is moved to the Nurture - Reassign stage, so the new owner starts with a clean score.  
*Source: User Guide 1.0*

---

**Q: What is the DNC disposition and what is its score impact?**  
A: DNC (Do Not Call) is used when the doctor requests to be placed on the do-not-call list. It maps from: DNC, v2v-DNC, DNC (Do Not Call). Activity score impact: -150 points (Contact). This is the highest negative impact disposition.  
*Source: HubSpot CRM Guide*

---

**Q: Should I update the contact disposition from the Deal Stage Tracker?**  
A: No. Do not update contact disposition from the Deal Stage Tracker. It is auto-synced from your last call and is used to calculate the activity score. Only update it from the Aloware calling popup box after a call.  
*Source: User Guide (Original)*

---

## SECTION 4: Deal Value & Lead Scoring

**Q: How is Deal Value (High/Medium/Low) determined?**  
A: Based on Potential Shared Savings: Greater than $250,000 = High Value. Between $100,000 and $250,000 = Medium Value. Less than $100,000 = Low Value. This determines which deal tab a deal appears in (High Priority, Medium Priority, Low Priority).  
*Source: User Guide (Original)*

---

**Q: How is the Activity Score calculated?**  
A: The Activity Score is the sum of points from both Call Disposition and Contact Disposition after every call. Key high-impact values: Connected = +500 (Call); Appointment Scheduled = +100 (Contact); DNC = -150 (Contact); Not Interested Final = -100 (Contact). Score resets to zero when deal moves to Nurture - Reassign.  
*Source: User Guide (Original)*

---

## SECTION 5: Roles & Permissions

**Q: What is the difference between Deal Owner and Data Intake Specialist in HubSpot?**  
A: Deal Owner is the Setter or Closer responsible for the deal. Data Intake Specialist (DIS) is a support role for VAs managing PSF and office-number deals. DIS should never be set as Deal Owner. Early-stage notifications (New Lead, PSF stages) go to the DIS, not the Deal Owner. Faxes sent are assigned to DIS, not Deal Owner. Changing either field on the deal card auto-updates the associated Company and Contact.  
*Source: Sales Flow V2, User Guide 1.0*

---

**Q: What does a Manager see vs. what a Setter sees in HubSpot?**  
A: Setters see only their own assigned deals. Managers see all deals across all setters. Managers also receive alerts when deals are stalled for 7+ or 14+ days, and when there are stage mismatches (e.g., Appointment Booked without a logged meeting).  
*Source: Sales Flow V2*

---

## SECTION 6: Mobile Validation & Wrong Numbers

**Q: What do I do if I call a number and it's wrong or disconnected?**  
A: Update the "TD: Mobile Validation" field on the deal card. Select: Wrong Number, Disconnected, or Family Member. A popup will appear asking which number is wrong: TD Cell, Office Numbers, or Fax Number. Select the correct one. The system will automatically clear the number, move it to z_old_numbers, and reset the validation field so it is never dialed again.  
*Source: User Guide 1.0, HubSpot CRM Guide*

---

**Q: What happens after I mark a number as Wrong Number in Aloware dispositions?**  
A: The call disposition triggers the wrong number validation path in HubSpot. You must also update the "TD: Mobile Validation" field manually on the deal card to clear the number from the system.  
*Source: HubSpot CRM Guide*

---

## SECTION 7: Disqualified Deals

**Q: What happens when I move a deal to the Disqualified stage?**  
A: A mandatory popup appears requiring you to select a disposition (lost reason). You cannot save the stage change without selecting one. Available dispositions include: Retired/Retiring, Sold Practice, DNC, Deceased, Low Patient Count, Low Shared Savings, Post-Acute Care Patients Only, ACO Dissolution, NI - New ACO Enrollee, NI - Possible Interest Next Cycle, NI - At the Moment Call Back, Employed, Contract WON - PY2026, 2024 Deals Lost, Member of ASAAR Medical, Not Qualified (Reach), Other.  
*Source: User Guide 1.0, HubSpot CRM Guide*

---

## SECTION 8: Contract Automation

**Q: How do I send a contract to a provider?**  
A: Step 1 — Closer selects the correct MS Form based on the contract/lead type and submits it. Step 2 — HubSpot Contract tab is auto-updated and a Slack notification is sent to #bot-contract-updates. Step 3 — Closer clicks the deal link in Slack, verifies data in the Contract tab against the HubSpot Note. Step 4 — Closer sets "Send Contract" = Yes on the deal card. The contract is sent via DocuSign automatically.  
*Source: Contract Automations, HubSpot CRM Guide*

---

**Q: Can I send a contract directly from DocuSign or manually from outside HubSpot?**  
A: No. Never send contracts manually from outside HubSpot or directly from DocuSign. Doing so bypasses the validation scripts, skips the Google Sheet tracking log (2025 SET BOARD), and prevents onboarding automations from triggering. To resend a contract, contact Bhuvana or the CBS team to void the old contract and clear HubSpot fields first.  
*Source: HubSpot CRM Guide, Contract Automations*

---

**Q: Which MS Form do I use for which contract type?**  
A: ASAAR PY27 LEAD, ASAAR PY27 MSSP, PPIPA PY27 LEAD, MSMP PY27 LEAD, TARGET HEALTH PY27 LEAD, and SIGMD PY27 LEAD all use automated MS Forms with sync. CCNC PY27 LEAD, TARGET HEALTH PY27 MSSP, SIGMD PY27 MSSP, ATLAS PY27 MSSP, and CCNC PY27 MSSP use the manual Attach File workflow.  
*Source: HubSpot CRM Guide*

---

**Q: What Slack channel do contract notifications go to?**  
A: All contract notifications (form submitted, contract sent, contract signed, contract completed) are sent to #bot-contract-updates. Each notification includes a direct link to the HubSpot deal.  
*Source: Contract Automations, HubSpot CRM Guide*

---

**Q: What happens after the provider signs the contract?**  
A: DocuSign syncs the signature to HubSpot, updating the deal stage to "Contract Signed". The 2025 SET BOARD Google Sheet row is updated. A Slack alert is sent requesting Dr. Patel's countersignature. A Zapier automation sends three welcome emails from Willie, Jackie, and Tushar to the provider via Microsoft Outlook.  
*Source: HubSpot CRM Guide*

---

**Q: What happens after Dr. Patel signs the contract?**  
A: The fully executed PDF is downloaded from DocuSign and attached to both the HubSpot Deal and Company cards. A final completion note is logged in the deal timeline. The Company lifecycle status updates to active contracted partner. Slack and email notifications are sent to the team confirming full execution.  
*Source: HubSpot CRM Guide*

---

## SECTION 9: Known Issues (Escalate to Human — No RAG Answer)

**Q: Aloware calls are not logging in HubSpot. What do I do?**  
A: ⚠️ This is a known recurring issue with no documented fix. Please escalate to Muhammad Arham immediately and flag in #hubspot-issues with the deal name, setter name, and time of call.  
*Source: Slack audit — Issue #1, undocumented*

---

**Q: My Aloware number is showing as Spam to recipients. What do I do?**  
A: ⚠️ This is a known recurring issue. Request a new number from Muhammad Arham via Slack. There is no internal SOP yet — Arham will handle the Aloware admin task. Escalate immediately as it affects all your outbound calls.  
*Source: Slack audit — Issue #2, undocumented*

---

**Q: I can't select a contact disposition after a call — there's a red X. What do I do?**  
A: ⚠️ Known intermittent bug with no documented fix. Escalate to Muhammad Arham. Note the deal name, time, and what disposition you were trying to select.  
*Source: Slack audit — Issue #7, undocumented*

---

**Q: The contract automation sent the wrong name in the welcome email / sent to the wrong provider. What do I do?**  
A: ⚠️ CRITICAL — Do not send another contract manually. Contact JJ Gilmore and Muhammad Arham immediately. As of June 2026, the contract automation is under manual processing mode due to this exact issue. A formal error recovery SOP is being created.  
*Source: Slack audit — Issue #4, undocumented*
