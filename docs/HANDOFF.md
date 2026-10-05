# AWS Solution Advisor — Handoff Summary (for a new chat)

Paste this whole file into the new chat and say: *"Continue from this handoff. Next: <what you want>."*

---

## 1. Who / where

- **Developer:** Muhammad Hashim — AI Engineering intern at Cloudelligent (AWS Advanced Consulting Partner), manager Urwa. Windows + VS Code + PowerShell, Anaconda base + project `.venv`.
- **Repo:** `D:\Capstone\solution-advisor` → GitHub `hashimaawan/Solution_Advisor` (branch `main`).
- **AWS:** account `481719141347` (ce-sbx-ai-engineering, sandbox with SCPs), SSO profile `advisor`, region `us-east-1`, AdministratorAccess.
- **How I like help:** exhaustive step-by-step (every console click, file, command), "why this not that", plain-language analogy + technical depth, expected output for every step, new files with distinct names, don't drift into unrequested topics, don't assume prior knowledge.

## 2. What the project is

A **"get a free AWS solution estimate" web tool**. A prospect describes a business problem (voice note or typed text + optional RFP PDF). **Seven AI agents** process it → masked intake → requirements (+ clarifying questions to the prospect) → AWS design grounded in AWS Well-Architected guides → priced from the AWS Price List API as a low/expected/high range → reviewed by a Critic (revise loop ≤ 2) → matched to the provider's service catalog + lead score (HOT/WARM/COLD) → plain-language brief → **human SA reviewer** approves / edits / requests changes → emailed via SES.

Two Streamlit pages: **Get an estimate** (prospect) and **Reviewer console** (password-protected).

## 3. Architecture (as built)

```
Prospect ─► Streamlit (laptop) ─► S3 advisor-inputs + DynamoDB advisor_leads
                │  runtime_client.start()  (BACKEND_MODE=local → thread | agentcore → InvokeAgentRuntime)
                ▼
   runner.py pipeline (same code locally or on AgentCore Runtime):
   Intake (Transcribe + Textract + Guardrails PII masking)
   → Requirements Analyst (Haiku) → ⏸ WAITING_FOR_PROSPECT (questions) → resume
   → Solutions Architect (Sonnet; KB search tool) → Cost Estimator (Haiku; Price List tools; code does maths)
   → Critic (Sonnet + code rules; ≤2 reviews; Architect revises) → Offering Matcher (Haiku; code scores)
   → Brief Writer (Haiku; code inserts numbers) → ⏸ WAITING_FOR_REVIEW
   → Reviewer: Approve & send (SES) | Edit | Request changes (Supervisor picks restart stage)
   Every stage: result → S3 advisor-outputs/<lead>/…json ; progress → DynamoDB advisor_events
   Screens only READ S3 + DynamoDB (poll every 2–3 s).
```

## 4. Tech stack & key settings

- Python, **Strands Agents** (≥1.0, `structured_output_model`), Pydantic ≥2, Streamlit 1.64, boto3, python-dotenv, markdown.
- **Models:** Haiku `us.anthropic.claude-haiku-4-5-20251001-v1:0` (5 agents); Sonnet **`us.anthropic.claude-sonnet-4-5-20250929-v1:0`** (Architect + Critic). *Sonnet 5 = "not available for this account"; Sonnet 4.6 blocked (SSO role can't create AWS Marketplace subscriptions).*
- **Bedrock Managed Knowledge Base** `KB_ID=6JZAKT88SW` (5 AWS Well-Architected PDFs in `s3://advisor-kb/well-architected/`); Retrieve needs `managedSearchConfiguration` (kb.py auto-falls back). Grounding thresholds: strong ≥0.55, partial ≥0.42.
- **Guardrail** `xqqtd5slrid1` version 2 (NAME, EMAIL, PHONE; ADDRESS removed so countries/"EU" aren't masked).
- **DynamoDB:** `advisor_leads` (PK lead_id), `advisor_events` (PK lead_id, SK `<13-digit ms>#<4 hex>`).
- **S3:** `advisor-inputs`, `advisor-outputs`, `advisor-kb`.
- **SES:** sandbox; sender = verified `muhammadhashimawan390@gmail.com` (recipients must be verified too).

`.env` keys: `AWS_PROFILE=advisor, AWS_REGION=us-east-1, INPUTS_BUCKET, OUTPUTS_BUCKET, LEADS_TABLE, EVENTS_TABLE, HAIKU_MODEL_ID, SONNET_MODEL_ID, GUARDRAIL_ID=xqqtd5slrid1, GUARDRAIL_VERSION=2, AUTO_RUN=true, KB_BUCKET=advisor-kb, KB_ID=6JZAKT88SW, REVIEWER_PASSWORD, SES_SENDER=<verified email>, BOOKING_URL=#, BACKEND_MODE=local|agentcore, AGENT_RUNTIME_ARN=arn:aws:bedrock-agentcore:us-east-1:481719141347:runtime/AdvisorRuntime_Advisor-hXbGAUH05I`

## 5. Repository layout (current)

```
solution-advisor/
├── .env (never committed) · .env.example · .gitignore · requirements.txt
├── .streamlit/config.toml        light theme, teal #0F766E accent, flat style
├── app/
│   ├── streamlit_app.py          logo, CSS, 2 pages
│   ├── assets/logo.svg, icon.svg
│   ├── pages/prospect.py, reviewer_console.py
│   ├── components/ ui.py (CSS, pills, hero, section()), activity_log.py (timeline, clock time),
│   │   event_feed.py, progress_steps.py (progress bar + stepper), intake_panel.py, requirements_panel.py,
│   │   design_panel.py, mermaid_view.py (draw when visible, busy-guard, top-down, zoom − Fit +),
│   │   cost_panel.py, critic_panel.py, offers_panel.py, brief_panel.py, text.py ($ escaping)
│   ├── services/ aws.py, _ddb.py, artifacts.py, leads_repo.py (update_fields), events_repo.py, runtime_client.py
│   └── backend/ runner.py, intake.py, llm.py, requirements_analyst.py, kb.py, solutions_architect.py,
│       calc.py, pricing.py, cost_estimator.py, critic.py, offering_matcher.py, brief_writer.py,
│       supervisor.py, mailer.py
├── catalog/catalog.json          6 offerings OF1–OF6
├── pricing/manual_prices.json    M1–M11 (Claude tokens, Titan, managed KB, CloudFront, data transfer, QuickSight) — verify dates
├── runtime/main.py               AgentCore entrypoint (async task, replies "started")
├── infra/runtime-permissions.json inline policy for the runtime role (no bedrock:Converse — not an IAM action)
├── agentcore_app/AdvisorRuntime/ AgentCore CLI project (config + cdk source committed; generated files ignored)
├── scenarios/ northpeak, medicare, shoplane, harborline, greenleaf, pixelthread (.json)
├── eval/results/                 evaluation reports
├── docs/demo-test-cases.md       3 demo cases with expected output per stage
├── scripts/ run_from.py (--from intake|requirements|architecture|cost|critic|offers|brief|send, --remote),
│   run_eval.py (--score-lead, --run <name>|demo|all), make_voicenote.py (--scenario), build_runtime.py,
│   runtime_ping.py, price_search.py, kb_query.py, ses_check.py, check_permissions.py, smoke_bedrock.py, …
└── testdata/ NorthPeak_RFP_AI_Assistant.pdf, northpeak_voicenote.mp3, Harborline_RFP_Claims_Intake.pdf,
    GreenLeaf_IT_Overview.pdf, (harborline_voicenote.mp3 after make_voicenote)
```

## 6. Feature status

| # | Feature | Status |
|---|---|---|
| 1 | Prospect form → S3 + DynamoDB; console lead list | ✅ |
| 2 | Live progress (events) + activity log | ✅ |
| 3 | Intake: Transcribe, Textract (tables/layout), Guardrails masking | ✅ |
| 4 | Requirements Analyst + prospect questions (pause/resume) | ✅ |
| 5A/5B | Managed Knowledge Base / Solutions Architect (KB tool, grounding, Mermaid, BOM formulas) | ✅ |
| 6 | Cost Estimator (Price List API + cache + manual rate card; code calc; unit checks) | ✅ |
| 7 | Critic + code rules + revise loop (≤2 per run, numbering continues on re-run) | ✅ |
| 8 | Offering Matcher + lead score (code clamps/totals; ≥12/20 recommend; 75+ HOT, 50–74 WARM) | ✅ |
| 9 | Brief Writer + reviewer Approve/Edit/Request changes; Supervisor restart (low confidence → earlier); code-enforced hold-back; audit trail | ✅ |
| 10 | SES email (only step reading contact details; masked in logs), prospect "sent" view, resend/retry | ✅ |
| 11 | AgentCore Runtime deployed (CLI `@aws/agentcore`, CodeZip, CDK) — ping + remote run work | ✅ (Observability skipped) |
| 12A | Evaluation script + scenarios | ✅ built, **not yet run/understood by me** |
| 12B | Replay / demo-safety mode | ⬜ not built |
| 12C | Frontend polish (light flat theme, KPIs, tabs, timeline, diagram fixes) | ✅ |
| 12D | README, final architecture diagram, demo script | ⬜ next |

## 7. AgentCore deployment details (Feature 11)

- Stack `AgentCore-AdvisorRuntime-default`; runtime `AdvisorRuntime_Advisor-hXbGAUH05I` (READY); role `AgentCore-AdvisorRuntime--ApplicationAgentAdvisorRu-Td1op5bVzXLC` + my **separate inline policy `advisor-runtime-access`** (don't edit the CDK DefaultPolicy).
- `agentcore_app/AdvisorRuntime/agentcore/aws-targets.json` = `[{"name":"default","account":"481719141347","region":"us-east-1"}]`.
- After backend changes: `python scripts\build_runtime.py --agent-dir agentcore_app\AdvisorRuntime\app\Advisor` → `cd agentcore_app\AdvisorRuntime` → `agentcore deploy`.
- Approve/edit/send stay local; start/resume/request-changes go to the runtime when `BACKEND_MODE=agentcore`.
- Cleanup later: `agentcore remove all` then `agentcore deploy`.
- Observability: logs not found via CLI; **CloudWatch Transaction Search blocked by SCP** → skipped (mention honestly in README).
- Memory deliberately not used (state already in S3/DynamoDB); Gateway for price tool = optional stretch.

## 8. Environment fixes already done (remember)

- **DNS:** ZTE router DNS failed → set Windows DNS to 1.1.1.1 / 8.8.8.8 (+ IPv6 2606:4700:4700::1111 / 2001:4860:4860::8888).
- `setx AWS_PROFILE advisor` and `setx AWS_REGION us-east-1`; npm global prefix added to user PATH (so `agentcore` is found). Node v20 warning harmless (upgrade to 22 later).
- `.gitignore` covers kb_docs/, pricing_cache/, agentcore generated files (.venv, node_modules, cdk.out, cdk/dist, agentcore/Advisor/ staging, *.zip, copied backend/services/catalog/pricing/main.py/runtime.env).

## 9. Daily run checklist

```
cd D:\Capstone\solution-advisor
.venv\Scripts\Activate.ps1
aws sso login --profile advisor
aws sts get-caller-identity           # must show 481719141347 (else network/DNS)
streamlit run app\streamlit_app.py    # Terminal 1
# Terminal 2 for scripts; restart Streamlit after any .env change
# BACKEND_MODE=agentcore → python scripts\runtime_ping.py first
```
Common errors: `TokenRetrievalError` → SSO login + restart Streamlit; `getaddrinfo failed` → DNS/network.

## 10. Important design decisions (for manager Q&A)

- AI judges, **code calculates**: prices, totals, scores, verdicts, brief numbers are all code.
- Privacy: contact details stripped by default (`get_lead(include_contact=False)`); Transcribe raw output deleted; agents see masked text only; email masked in logs/audit.
- Critic verdict = APPROVE only if no blocker/major from Critic **or** code rules (over budget, unpriced, unmapped, unit warnings).
- Two human-in-the-loop pauses; each pause ends the thread (no cost while waiting).
- Reviewer "request changes" → Supervisor classifies restart stage; only that stage + later re-run.
- KB citations checked by code (invented IDs removed; grounding from real scores).
- Manual price file for items the Price List API can't provide with a region filter (Claude tokens, managed KB, CloudFront/data transfer, QuickSight).

## 11. Test leads & demo cases

- Existing leads: `no-7490` (NorthPeak, main dev lead, went through all features, BRIEF_SENT), `me-3ad7` (Medi-Care), others from testing.
- **Demo cases** (`docs/demo-test-cases.md`): **A Harborline Insurance Brokers** (UK, main demo, voice note via `make_voicenote.py --scenario harborline` + RFP; traps $600 vs $800, 7-year retention, audit trail, UK residency, eu-west-2; expect HOT, Workshop → PoC), **B GreenLeaf Community Pharmacies** (Texas, migration + analytics, WARM, OF5 top 2), **C Pixel & Thread Studio** (vague, COLD, OF1 only).

## 12. Documents produced

- `code-walkthrough-features-1-7.md` — file-by-file explanation + dry runs for Features 1–7 (Part 2 for 8–12 not written yet).
- `docs/demo-test-cases.md`, earlier: build instructions brief, NorthPeak worked example, architecture diagram v4 (`.png`/`.drawio`) — **diagram needs updating** to the as-built architecture (DynamoDB events, SES, AgentCore Runtime, no Gateway/Memory).

## 13. Next steps (suggested order)

1. Understand the code (walkthrough Part 1; ask for **Part 2: Features 8–12**).
2. Run the 3 demo cases once; optionally `python scripts\run_eval.py --run demo` and review the report.
3. **12D:** README (architecture ASCII, design-decision callouts, cost notes, limitations: SES sandbox, Transaction Search SCP, Sonnet 5 unavailable), final architecture diagram, dual-audience demo script (technical + plain-language), manager cross-examination prep with alternatives.
4. Optional: 12B replay mode for demo safety; Observability if SCP allows; AgentCore Gateway stretch.
5. Commit/push after each step (`git status` check that no `.env` or generated files are staged).
