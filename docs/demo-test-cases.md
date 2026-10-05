# Demo test cases — AWS Solution Advisor

Three fictional prospects that look like typical AWS-partner clients. Company names, people and contact details are invented; the problems, volumes and AWS services are realistic.

| # | Company (fictional) | Problem in one line | Inputs | What it shows | Expected lead |
|---|---|---|---|---|---|
| **A** | **Harborline Insurance Brokers** (Manchester, UK) | Claims handlers retype details from ~1,500 claim emails a month | Voice note + 2-page RFP | **Main demo**: masking, a budget conflict question, KB-grounded design, Critic, offers, reviewer, email | **Hot** |
| B | GreenLeaf Community Pharmacies (Texas, US) | 38 store servers, reports in Excel, stockouts | Typed text + 1-page IT overview | A *non-GenAI* migration + analytics case → different recommendation | Warm |
| C | Pixel & Thread Studio (Lahore) | "We should use AI somehow" | Typed text only | A vague request → honest "start with a workshop" | Cold |

**Use A in the live demo.** Run B and C beforehand so the lead list shows Hot / Warm / Cold side by side.

All prices below are **approximate** — the real numbers come from the AWS Price List API at run time, and AI wording varies a little between runs.

---

## Before the demo (once)

```
aws sso login --profile advisor
python scripts\make_voicenote.py --scenario harborline      # ~2 cents, British voice "Amy"
```
Files you need in `testdata\`:
- `harborline_voicenote.mp3` (created above, ~65 seconds)
- `Harborline_RFP_Claims_Intake.pdf` (2 pages)
- `GreenLeaf_IT_Overview.pdf` (1 page)

Use **your SES-verified email** in the form for case A so the final email really arrives.

---

## Case A — Harborline Insurance Brokers (main demo)

### A.1 Enter on the prospect page

| Field | Value |
|---|---|
| Company | `Harborline Insurance Brokers` |
| Your name | `Sarah Mitchell` |
| Email | your SES-verified email |
| Your role | `Claims Operations Manager` |
| Country | `United Kingdom` |
| Industry | `Finance` |
| Voice note tab → upload | `testdata\harborline_voicenote.mp3` |
| Requirements document | `testdata\Harborline_RFP_Claims_Intake.pdf` |

*No time for audio?* Use the **Type it** tab instead and paste:
```
We're an insurance broker in Manchester. Our 12 claims handlers process about 1,500 claims a month. Each claim arrives by email with a claim form, repair invoices and photos, and handlers spend about 15 minutes per claim retyping details into our claims system. We want AI to extract the key details (policy number, incident date, claim amount), flag missing documents and write a short summary, but a handler must approve everything before it is saved. Our claims system already runs on AWS in London and all customer data must stay in the UK. Budget for running costs is about $600 a month, and we'd like a pilot within 10 weeks.
```

### A.2 What's in the inputs (what you can say)

**Voice note (~65 s):** Sarah (Claims Operations Manager) — 12 handlers, ~1,500 claims/month, claim form + invoices + photos per claim, 15 minutes retyping each; wants extraction, missing-document check and a summary; **a handler must approve**; claims system **already on AWS in London**; **data must stay in the UK**; **about $600/month**; pilot in **10 weeks**; says her **email and phone number** out loud.

**RFP (2 pages):** the document-mix table (1,500 claim forms, 2,200 invoices, 2,300 photos, 300 police reports per month) and four things *only* in the RFP:
- §3.4 write approved claims to **ClaimsDesk via its REST API** (on Amazon RDS PostgreSQL, eu-west-2)
- §4.2 **audit trail** of who approved each claim
- §4.3 **retain documents for 7 years**
- §6 budget **"must not exceed USD 800"** ← conflicts with "$600" in the voice note

**Planted traps the system should catch**

| # | Trap | Caught by |
|---|---|---|
| H1 | $600 (voice) vs $800 (RFP) | Requirements Analyst → question to the prospect |
| H2 | 7-year retention (RFP only) | Requirements Analyst |
| H3 | Audit trail (RFP only) | Requirements Analyst |
| H4 | UK data residency | Requirements Analyst → Architect picks **eu-west-2** |
| H5 | Human approval before saving | Requirements Analyst → Architect (no auto-save) |
| H6 | Name, email, phone in the audio | Guardrails masking |
| H7 | Expensive document processing (Textract "forms" on every page) | Cost Estimator + Critic |

### A.3 Expected output, stage by stage

**① Submit** — prospect page: "Thanks, Sarah — we're on it." Progress: *Reading your request…*

**② Intake (≈ 40–70 s)** — console log:
```
Intake — Transcribing voice note (Amazon Transcribe)…
Intake — Voice note transcribed · ~65 s · ~180 words
Intake — Reading RFP PDF (Amazon Textract · tables + layout)…
Intake — RFP read · 2 pages · 1 table(s) found
Guardrails — Masked 3–4 personal detail(s) · 1 name, 1–2 email, 1 phone
Intake — Intake complete · saved intake.json
```
**Intake tab:** transcript shows `{NAME}`, `{EMAIL}`, `{PHONE}` instead of Sarah's details; **RFP tables** shows the 4-row document-mix table.

**③ Requirements (≈ 15 s)** — log: `~9–12 requirements · ~5 constraints · 1 conflict(s) · 1–3 unknown(s)` and `Conflict K1: voice note: about $600/month vs RFP §6: up to $800/month`.
**Requirements tab** — expect items like:
- Requirements: extract policy number / claimant / incident date / type / amount / repairer (RFP §3.1) · flag missing documents (§3.2) · plain-English summary (§3.3) · write approved claims to ClaimsDesk via REST API (§3.4) · audit trail (§4.2) · retain documents 7 years (§4.3) · ready within 5 minutes (§4.6)
- Constraints: human approval before saving · UK data residency · Entra ID sign-in · pilot within 10 weeks · budget (conflict)

**④ Questions on the prospect page** — 2–3 tappable questions, typically:
- *"You mentioned about $600 a month, and your RFP says up to $800. Which should we plan around?"* → **answer $600**
- possibly *"Are most claim forms typed PDFs or scanned/handwritten?"* → **answer "Some are scanned"** (or closest)
- possibly *"Does ClaimsDesk's API accept new claims?"* → **answer Yes**

After **Continue**: *Designing on AWS…*

**⑤ Design (≈ 1–3 min)** — log shows 🔎 searches such as "human review of generative AI output", "data residency UK", "document processing pipeline" with top sources from the Generative AI Lens, Security pillar and Serverless Lens.
**Design tab:** region **eu-west-2 (London)**; components typically include: email intake (Microsoft Graph → API Gateway / Lambda), **S3** for documents with a **lifecycle rule to Glacier for 7-year retention**, **Textract** (forms for claim forms, AnalyzeExpense for invoices), **Bedrock (Claude Haiku)** for extraction mapping and summaries, **DynamoDB** for extraction records + audit trail, a **review UI with Cognito federated to Entra ID**, a **Lambda that calls the ClaimsDesk API only after approval**. Diagram: top-to-bottom flow; no VPN (ClaimsDesk is already on AWS).

**⑥ Cost (≈ 30–60 s)** — expected monthly range roughly **$150–$450**. Biggest lines are usually **Textract** and **Bedrock tokens**. Check one line by hand, e.g. AnalyzeExpense: 2,200 invoice pages × $0.01 ≈ $22.
*If v1 applies Textract "forms" to every page (≈ 6,300 pages × ~$0.05 ≈ $315), the total may approach or pass $600 — that's trap H7.*

**⑦ Critic (≈ 30 s per round)** — two possible paths, both correct:
- **Approve in round 1** with a few minor findings, or
- **REVISE** (e.g. "use AnalyzeExpense for invoices instead of Forms", "photos don't need Textract", "add S3 lifecycle for 7-year retention") → design v2 → cost v2 → **APPROVE**.

**⑧ Offers (≈ 10 s)** — **1. Free Discovery Workshop → 2. GenAI Proof of Concept** (Production Build "not yet" or third). Migration Assessment, Managed Ops and Cost Review: **no** (already on AWS, nothing live). **Lead: Hot, ~80–90** (confirmed budget, 10-week pilot, specific problem, manager-level contact).

**⑨ Brief** — status **Waiting for review**. Brief preview: "Your AWS Solution Estimate — Harborline Insurance Brokers", what you told us, what we'd build, diagram, **"$1xx – $4xx per month … within your $600 budget"**, what we'd confirm (scanned-form quality, ClaimsDesk API), next steps (Workshop → PoC). **No personal names or emails in the brief.**

**⑩ Reviewer (live in the demo)** — optional: **Request changes** → *"Don't recommend the Production Build yet, and mention that extraction accuracy on scanned forms will be tested in the proof of concept."* → log: `Restart from 'offers'` → only Offers + Brief re-run (~20 s). Then **Approve & send**.

**⑪ Email** — log: `Brief emailed to s***@…`; inbox: "Your AWS solution estimate — Harborline Insurance Brokers", "Hi Sarah,". Prospect page: "Your estimate is on its way" + the full brief with diagram.

**Cost of one full Case A run:** ~$0.60–1.00 (Transcribe ~$0.03, Textract 2 pages, Claude tokens, a few KB searches).

---

## Case B — GreenLeaf Community Pharmacies (Warm)

| Field | Value |
|---|---|
| Company | `GreenLeaf Community Pharmacies` |
| Your name | `Daniel Ortiz` |
| Email | your email |
| Your role | `Director of IT` |
| Country | `United States` |
| Industry | `Healthcare` |
| Type it | *(text below)* |
| Requirements document | `testdata\GreenLeaf_IT_Overview.pdf` |

```
We run 38 community pharmacies across Texas. Each store has an old Windows server with its own point-of-sale and inventory database, and every night the stores email CSV exports to head office, where two people combine them in Excel. Reports take most of Monday, two store servers failed last year, and we often run out of popular items because nobody can see stock across the chain. We want all store data in one place in the cloud, weekly sales and stock dashboards for managers, and later demand forecasting. Patient prescription records must not go into the analytics. We'd like this live within six months but haven't set a budget yet.
```

**Expected:**
- **Questions:** about the budget (answer "Not sure yet / show options"), possibly whether prescription data is in the same database (answer "exclude it"), possibly how often data must update (answer "daily").
- **Requirements:** central store data in the cloud, weekly dashboards, demand forecasting later; **constraint: prescription data excluded from analytics**; live within 6 months.
- **Design:** a **US region** (us-east-1 or us-east-2); nightly extract from each store (e.g. DMS or a scheduled upload to S3), S3 data lake + Glue/Athena, dashboards (QuickSight or similar), forecasting as a later phase.
- **Cost:** no budget → the Budget tile shows "—".
- **Offers:** **Cloud Migration Assessment in the top 2** (with the Workshop). **Lead: Warm, ~55–70** (clear problem and director-level contact, but no budget and a 6-month horizon).

---

## Case C — Pixel & Thread Studio (Cold)

| Field | Value |
|---|---|
| Company | `Pixel & Thread Studio` |
| Your name | `Hira Qureshi` |
| Email | your email |
| Your role | `Co-founder` |
| Country | `Pakistan` |
| Industry | `Other` |
| Type it | *(text below)* |

```
We are a five-person design studio in Lahore. Everyone is talking about AI and we feel we should use it too, maybe a chatbot on our website or something to help us write proposals faster, but we are honestly not sure what would be worth it. We have not set a budget or a timeline.
```

**Expected:**
- **Questions:** which idea matters most / budget / timeline → answer **"Not sure"**.
- **Design:** small and cheap (a simple Bedrock-based assistant), low cost range.
- **Offers:** **Free Discovery Workshop only**. **Lead: Cold, below 50.**

---

## Automatic check (optional)

After the three are set up you can let the evaluator run them end to end and score them (it answers the questions itself and never emails):
```
python scripts\run_eval.py --run demo
```
It checks the traps above (H1–H7, G1–G4, P1), the recommendations and the lead ratings, and writes a report to `eval\results\`.

---

## Demo talking points for Case A (2 minutes)

1. "Sarah sent a voice note and her RFP — she said her own phone number and email; watch the Intake tab: they're masked before any AI sees them."
2. "Her voice note says **$600**, her RFP says **$800** — the system noticed and **asked her**, instead of guessing."
3. "The RFP quietly adds **7-year retention** and an **audit trail** — both became requirements, with the section number as the source."
4. "The Architect chose **London** because of UK data rules, and every decision shows which AWS guide supports it."
5. "Prices come from the **AWS Price List API**; code does the maths; the Critic checks the design against the budget and every requirement."
6. "The Offering Matcher recommends a **workshop and a proof of concept**, not a big build — and rates the lead **Hot**."
7. "I'm the reviewer: I can ask for a change and only the affected agents redo their work. Then I approve — and Sarah gets the email."
