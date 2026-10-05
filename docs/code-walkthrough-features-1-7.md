# Code walkthrough — Features 1 to 7

How the AWS Solution Advisor works inside, file by file, with a **dry run** of one lead (Harborline Insurance Brokers, lead `ha-7c21`) showing what each piece of code receives, does, and produces.

> Read Part 0 first — it's the map. Then each feature section has: **what it does → files → the code explained → what it stores → dry run → how it connects to the next feature.**
> Code snippets are shortened (`…`) to the lines that matter; open the real file side by side.

---

## Part 0 — The map

### 0.1 The four layers

```
┌───────────────────────────── FRONTEND (what people see) ─────────────────────────────┐
│ app/streamlit_app.py          starts the app, sidebar, theme                          │
│ app/pages/prospect.py         page 1: the prospect's form, questions, progress        │
│ app/pages/reviewer_console.py page 2: the reviewer's console                          │
│ app/components/*.py           reusable screen pieces (progress, log, stage panels)    │
└──────────────────────────────────────┬───────────────────────────────────────────────┘
                                       │ calls
┌──────────────────────────── BACKEND (the agents & pipeline) ─────────────────────────┐
│ app/backend/runner.py         the "conductor": runs each stage in order, saves results │
│ app/backend/intake.py         Feature 3: Transcribe, Textract, Guardrails             │
│ app/backend/llm.py            shared helper: run a Strands agent → typed result       │
│ app/backend/requirements_analyst.py   Feature 4 agent                                 │
│ app/backend/kb.py + solutions_architect.py   Feature 5 (KB search + Architect agent)  │
│ app/backend/calc.py + pricing.py + cost_estimator.py   Feature 6                      │
│ app/backend/critic.py         Feature 7 agent + rule checks                           │
└──────────────────────────────────────┬───────────────────────────────────────────────┘
                                       │ uses
┌──────────────────────────── SERVICES (talking to AWS) ───────────────────────────────┐
│ app/services/aws.py           settings from .env + one shared AWS connection          │
│ app/services/artifacts.py     read/write files in S3                                  │
│ app/services/leads_repo.py    the leads table (DynamoDB)                              │
│ app/services/events_repo.py   the live-events table (DynamoDB)                        │
│ app/services/_ddb.py          converts DynamoDB numbers back to normal numbers        │
│ app/services/runtime_client.py  start work locally or on AgentCore (Feature 11)       │
└──────────────────────────────────────┬───────────────────────────────────────────────┘
                                       ▼
                     AWS: S3 · DynamoDB · Transcribe · Textract · Guardrails ·
                          Bedrock (Claude) · Knowledge Base · Price List API
```

**The one rule that holds everything together:** *agents never talk to the screens directly.* Every stage **writes its result to S3** and **writes progress events to DynamoDB**; the screens only **read** those. That's why the backend could later move to AgentCore without touching the pages.

### 0.2 Where the data lives (for one lead `ha-7c21`)

| Store | Key / file | Written by | Contains |
|---|---|---|---|
| DynamoDB `advisor_leads` | `lead_id = ha-7c21` | F1 form, every stage (`status`) | company, contact name+email, role, country, industry, `status`, `inputs`, later `lead_score` |
| DynamoDB `advisor_events` | `lead_id = ha-7c21`, `sk = <time>#<rand>` | every stage via `emit_event()` | one row per progress message |
| S3 `advisor-inputs` | `leads/ha-7c21/voicenote.mp3`, `rfp.pdf`, `description.txt` | F1 form | what the prospect uploaded |
| S3 `advisor-outputs` | `ha-7c21/intake.json` | F3 | masked text + RFP tables |
| | `ha-7c21/requirements.json` → `answers.json` → `requirements_final.json` | F4 | needs, limits, questions, answers |
| | `ha-7c21/architecture_v1.json` (+ `architecture.json` = latest) | F5 | the design |
| | `ha-7c21/cost_v1.json` (+ `cost.json`) | F6 | priced bill of materials |
| | `ha-7c21/critic_r1.json` (+ `critic.json`) | F7 | review verdict + findings |

### 0.3 The status "state machine" (field `status` on the lead)

```
RECEIVED ─► PROCESSING ─► INTAKE_DONE ─► PROCESSING ─► WAITING_FOR_PROSPECT ─(answers)─► PROCESSING
   ─► REQUIREMENTS_DONE ─► PROCESSING ─► ARCHITECTURE_DONE ─► PROCESSING ─► COST_DONE
   ─► PROCESSING ─► CRITIC_APPROVED  or  CRITIC_OPEN_ISSUES   ─► (F8–F10: OFFERS_DONE, WAITING_FOR_REVIEW, …)
any stage error ─► FAILED
```
Each stage sets `PROCESSING` when it starts and its own `…_DONE` when it finishes. The prospect page turns the status into the 5 friendly steps; the console shows it as a pill.

### 0.4 How one click becomes a pipeline run

```
Prospect clicks "Get my estimate"
  pages/prospect.py  save_submission()  → S3 files + DynamoDB lead (status RECEIVED)
                     runtime_client.start(lead_id)
                        └─ local mode: backend/runner.start_in_background() → new thread
                              runner.run_pipeline(lead_id)
                                 run_intake()        F3 → intake.json
                                 run_requirements()  F4 → requirements.json → PAUSE (WAITING_FOR_PROSPECT)
Prospect answers questions
  pages/prospect.py  questions_view()  → runtime_client.resume_answers(lead_id, answers)
                        └─ thread: runner.resume_after_answers()
                              finish_requirements()        → requirements_final.json
                              continue_after_requirements()
                                 run_architecture()  F5 → architecture_v1.json
                                 run_cost()          F6 → cost_v1.json
                                 run_review_loop()   F7 → critic_r1.json (→ maybe v2 …)
                                 run_offers() / run_brief()   (F8, F9)
Meanwhile both pages poll DynamoDB every 2–3 s and redraw.
```

### 0.5 Why a thread?
A full run takes minutes. If the page waited, it would freeze. So `start_in_background()` starts a Python **thread** (a second worker inside the same program) and returns immediately; the page keeps polling. `_safe()` wraps every thread so an error becomes a red event + `FAILED` status instead of a silent crash.

---

## Feature 1 — The prospect submits a request

**What it does:** shows the form, checks it, saves the files to S3 and the lead to DynamoDB, and lists leads in the console.

| File | Role |
|---|---|
| `app/services/aws.py` | reads `.env`; gives every other file the same AWS connection |
| `app/services/artifacts.py` | S3 helpers (upload, read, list, delete) |
| `app/services/leads_repo.py` | create / read / update / list leads in DynamoDB |
| `app/services/_ddb.py` | turns DynamoDB `Decimal` numbers into normal ints/floats |
| `app/pages/prospect.py` | the form: `validate()`, `save_submission()` |
| `app/pages/reviewer_console.py` | password + lead list |
| `app/streamlit_app.py` | starts the app with two pages |

### 1.1 `services/aws.py` — settings + one connection

```python
load_dotenv()                                   # reads .env into environment variables
REGION = os.getenv("AWS_REGION", "us-east-1")
PROFILE = os.getenv("AWS_PROFILE") or None      # 'advisor' on your laptop; None on AgentCore (uses its role)
INPUTS_BUCKET = os.getenv("INPUTS_BUCKET", "")
LEADS_TABLE = os.getenv("LEADS_TABLE", "advisor_leads")
…
@lru_cache(maxsize=1)
def session() -> boto3.Session:                 # created once, reused everywhere
    return boto3.Session(profile_name=PROFILE, region_name=REGION)

@lru_cache(maxsize=None)
def client(name: str):                          # client("s3"), client("textract") … one per service
    return session().client(name)

@lru_cache(maxsize=None)
def table(name: str):                           # DynamoDB table object (plain Python dicts in/out)
    return session().resource("dynamodb").Table(name)
```
**Why `lru_cache`:** creating AWS connections is slow; the cache makes `client("s3")` return the *same* object every time.
**Why settings are read once at import:** that's why **you must restart Streamlit after editing `.env`**.

### 1.2 `services/artifacts.py` — S3 files

```python
def upload_bytes(bucket, key, data, content_type) -> str:
    client("s3").put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
    return f"s3://{bucket}/{key}"                 # returns an "S3 URI" we store as a pointer

def put_json(bucket, key, data) -> str:          # every stage saves its result with this
    return upload_bytes(bucket, key, json.dumps(data, indent=2).encode("utf-8"), "application/json")

def get_json(bucket, key) -> dict | None:        # returns None if the file doesn't exist yet
    try: body = client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"): return None
        raise
    return json.loads(body)

def split_uri("s3://bucket/a/b.txt") -> ("bucket", "a/b.txt")
def list_keys(bucket, prefix, start_after=None)  # all file names under a folder, sorted
```
**Why return `None` instead of an error:** panels ask "is there an `architecture.json` yet?" all the time; "not yet" is normal, not an error.

### 1.3 `services/leads_repo.py` — the leads register

```python
CONTACT_FIELDS = ("contact_name", "contact_email")

def new_lead_id(company):                        # "Harborline Insurance" → "ha-7c21"
    prefix = re.sub(r"[^a-z]", "", company.lower())[:2] or "ld"
    return f"{prefix}-{uuid.uuid4().hex[:4]}"

def create_lead(item):
    item = {**item, "created": now_iso(), "updated": now_iso()}
    table(LEADS_TABLE).put_item(Item=item, ConditionExpression="attribute_not_exists(lead_id)")
                                                 # ↑ refuses to overwrite an existing id

def get_lead(lead_id, include_contact=False):
    item = table(LEADS_TABLE).get_item(Key={"lead_id": lead_id}).get("Item")
    if item is None: return None
    item = plain(item)                           # Decimal → int/float
    return item if include_contact else _strip_contact(item)   # ← privacy by default

def update_status(lead_id, status):              # the state machine moves with this
    table(LEADS_TABLE).update_item(Key={"lead_id": lead_id},
        UpdateExpression="SET #s = :s, updated = :u", …)

def list_leads():                                # Scan (fine for tens of leads); never returns contact details
```
**Privacy design:** name and email are stored, but `get_lead()` **hides them unless you explicitly ask** (`include_contact=True`). Only the thank-you message and the email sender (F10) ask. Agents never do.

### 1.4 `pages/prospect.py` — the form

```python
def validate(company, name, email, audio, text, pdf) -> list[str]:
    errors = []
    if not company.strip(): errors.append("Please enter your company name.")
    if not EMAIL_RE.match(email.strip()): errors.append("Please enter a valid email address.")
    if audio is None and len(text.strip()) < 50:
        errors.append("Please record/upload a voice note, or type at least 50 characters…")
    if pdf is not None and pdf.size > 10 * 1024 * 1024: errors.append("The PDF must be under 10 MB.")
    return errors

def save_submission(company, name, email, role, country, industry, audio, text, pdf) -> str:
    lead_id = new_lead_id(company)
    prefix = f"leads/{lead_id}"
    inputs = {}
    if audio is not None:
        inputs["audio"] = upload_bytes(INPUTS_BUCKET, f"{prefix}/voicenote.{ext}", audio.getvalue(), audio.type)
    if text.strip():
        inputs["description"] = upload_text(INPUTS_BUCKET, f"{prefix}/description.txt", text.strip())
    if pdf is not None:
        inputs["rfp"] = upload_bytes(INPUTS_BUCKET, f"{prefix}/rfp.pdf", pdf.getvalue(), "application/pdf")
    create_lead({"lead_id": lead_id, "company": company.strip(), "contact_name": name.strip(),
                 "contact_email": email.strip(), "role": role.strip(), "country": country,
                 "industry": industry, "status": "RECEIVED", "inputs": inputs})
    return lead_id
```
And at the bottom of the page:
```python
if submitted:
    errors = validate(...)
    if errors: show them
    else:
        lead_id = save_submission(...)
        st.session_state["lead_id"] = lead_id      # remember it in this browser tab
        st.query_params["lead"] = lead_id          # …and in the address bar (survives refresh)
        if AUTO_RUN: runtime_client.start(lead_id) # ← hands over to the backend (Feature 3+)
        st.rerun()                                 # redraw → the page now shows progress instead of the form
```
**How Streamlit works (important for everything):** the whole page script **runs top to bottom on every click**. `st.session_state` is how it remembers things between runs. After `st.rerun()`, the `if "lead_id" in st.session_state:` branch at the top shows the progress view instead of the form.

### 1.5 Dry run

**You enter:** Harborline, Sarah Mitchell, your email, voice note + RFP → **Get my estimate**.

1. `validate()` → `[]` (no errors).
2. `new_lead_id("Harborline Insurance Brokers")` → `"ha-7c21"`.
3. Uploads:
   ```
   s3://advisor-inputs/leads/ha-7c21/voicenote.mp3
   s3://advisor-inputs/leads/ha-7c21/rfp.pdf
   ```
4. DynamoDB item written:
   ```json
   {"lead_id": "ha-7c21", "company": "Harborline Insurance Brokers", "contact_name": "Sarah Mitchell",
    "contact_email": "you@…", "role": "Claims Operations Manager", "country": "United Kingdom",
    "industry": "Finance", "status": "RECEIVED",
    "inputs": {"audio": "s3://advisor-inputs/leads/ha-7c21/voicenote.mp3",
               "rfp": "s3://advisor-inputs/leads/ha-7c21/rfp.pdf"},
    "created": "2026-10-02T09:14:03Z", "updated": "2026-10-02T09:14:03Z"}
   ```
5. Console → `list_leads()` → the row appears **without** name/email columns.

**Connects to Feature 2:** from now on every stage writes **events** so both screens can show progress.

---

## Feature 2 — Live progress and activity log

**What it does:** a "scoreboard" — every stage writes short progress messages; both pages refresh every few seconds and show them.

| File | Role |
|---|---|
| `app/services/events_repo.py` | `emit_event()` writes one event; `list_events_after()` reads new ones |
| `app/components/event_feed.py` | keeps each page's copy of the events; fetches only new ones |
| `app/components/progress_steps.py` | prospect view: status + events → 5 friendly steps |
| `app/components/activity_log.py` | console view: coloured timeline |
| `scripts/simulate_run.py` | fake events, for testing without agents |

### 2.1 `services/events_repo.py`

```python
def emit_event(lead_id, agent, stage, message, kind="result", level="info", artifact=None) -> dict:
    ms = time.time_ns() // 1_000_000                          # now, in milliseconds
    event = {"lead_id": lead_id,
             "sk": f"{ms:013d}#{uuid.uuid4().hex[:4]}",         # sort key: time first → sorted by time
             "ts": "2026-10-02T09:14:05.221Z", "ms": ms,
             "agent": agent, "stage": stage, "kind": kind, "level": level, "message": message}
    if artifact: event["artifact"] = artifact                 # link to the file this step saved
    table(EVENTS_TABLE).put_item(Item=event)
    return event

def list_events_after(lead_id, after_key=None):
    cond = Key("lead_id").eq(lead_id)
    if after_key: cond = cond & Key("sk").gt(after_key)       # only events NEWER than what I've seen
    … query (paginated) …
    return events, newest_sk
```
**Why the sort key starts with the time:** DynamoDB returns rows sorted by `sk`, so the query gives events **in time order**, and "give me everything after X" is one cheap Query.
**The fields:** `stage` (which feature: intake, requirements, architecture, cost, critic…), `kind` (start / result / pause / resume / human / error), `level` (info / success / warn / error — decides the colour).

### 2.2 `components/event_feed.py`

```python
def fetch_events(lead_id):
    cache = st.session_state.setdefault("events_cache", {}).setdefault(lead_id, {"events": [], "last_key": None})
    new, last_key = list_events_after(lead_id, cache["last_key"])
    cache["events"].extend(new)
    cache["last_key"] = last_key
    return cache["events"]
```
**Why:** each refresh only downloads the *new* events, not all of them again.

### 2.3 `components/progress_steps.py` (prospect)

```python
STEPS = ["Reading your request", "Understanding your needs", "Designing on AWS", "Estimating cost", "Expert review"]
STAGE_TO_STEP = {"intake": 0, "guardrails": 0, "requirements": 1, "clarify": 1,
                 "architecture": 2, "cost": 3, "critic": 3, "offers": 3, "brief": 3, "review": 4}

def current_step(events, status):
    if status in ("BRIEF_SENT", "APPROVED"): return 5
    if status == "WAITING_FOR_REVIEW": return 4
    stages = [STAGE_TO_STEP.get(e["stage"], -1) for e in events]
    return max(stages) if stages else -1       # the furthest stage seen so far
```
**Why it maps internal stages to 5 plain steps:** the prospect should see "Estimating cost…", never "Critic: REVISE".

### 2.4 How the pages refresh — `st.fragment`

In `pages/prospect.py`:
```python
@st.fragment(run_every=2)                      # re-runs THIS function every 2 s, not the whole page
def live_progress(lead_id):
    lead = get_lead(lead_id) or {}
    if lead.get("status") == "WAITING_FOR_PROSPECT":
        st.rerun()                             # full page redraw → the questions view appears
    events = fetch_events(lead_id)
    render_progress(events, lead.get("status", "RECEIVED"))
```
The console does the same for the right-hand activity column only (Feature 12C change: the stage tabs redraw only when a new file appears, to avoid flicker).

### 2.5 Dry run

Intake (F3) starts and calls:
```python
emit_event("ha-7c21", "Intake", "intake", "Transcribing voice note (Amazon Transcribe)…", kind="start")
```
DynamoDB row: `{"lead_id":"ha-7c21","sk":"1790932445221#a3f9","agent":"Intake","stage":"intake","kind":"start","level":"info","message":"Transcribing…"}`

Two seconds later:
- **Prospect page:** `current_step` → stage `intake` → step 0 → "**Reading your request…**" active.
- **Console:** timeline line `09:14:05 · Intake — Transcribing voice note (Amazon Transcribe)…`

**Connects to Feature 3:** the real agents now call `emit_event()` exactly like the simulator did.

---

## Feature 3 — Intake (Transcribe, Textract, Guardrails)

**What it does:** turns the voice note and PDF into clean, **masked** text + tables in one file, `intake.json`.

| File | Role |
|---|---|
| `app/backend/intake.py` | the AWS calls: `transcribe_audio`, `analyze_pdf` (+ `parse_textract_blocks`), `mask_pii` |
| `app/backend/runner.py` | `run_intake()` — calls them in order, emits events, saves `intake.json` |
| `app/services/runtime_client.py` | `start()` — local thread or AgentCore |
| `app/components/intake_panel.py` | console tab "Intake" |

### 3.1 `backend/intake.py`

**Transcribe (voice → text):**
```python
def transcribe_audio(lead_id, audio_uri):
    tc = client("transcribe")
    job = f"advisor-{lead_id}-{int(time.time())}"
    out_key = f"{lead_id}/transcribe-raw/{job}.json"
    tc.start_transcription_job(TranscriptionJobName=job, Media={"MediaFileUri": audio_uri},
                               MediaFormat="mp3", LanguageCode="en-US",
                               OutputBucketName=OUTPUTS_BUCKET, OutputKey=out_key)
    while True:                                          # Transcribe is asynchronous → poll every 3 s
        status = tc.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]["TranscriptionJobStatus"]
        if status == "COMPLETED": break
        if status == "FAILED": raise RuntimeError(...)
        time.sleep(3)
    raw = artifacts.get_json(OUTPUTS_BUCKET, out_key)
    text = " ".join(t["transcript"] for t in raw["results"]["transcripts"])
    artifacts.delete_keys(OUTPUTS_BUCKET, [out_key])     # ← raw output has UNMASKED personal data: delete it
    return {"job": job, "text": text, "duration_sec": …}
```

**Textract (PDF → text + tables):**
```python
def analyze_pdf(pdf_uri):
    job_id = tx.start_document_analysis(DocumentLocation={"S3Object": {...}},
                                        FeatureTypes=["TABLES", "LAYOUT"])["JobId"]
    … poll until SUCCEEDED … collect all pages of Blocks (NextToken) …
    return {"job": job_id, **parse_textract_blocks(blocks)}
```
`parse_textract_blocks()` rebuilds tables: Textract returns a flat list of **blocks** — `PAGE`, `LINE`, `WORD`, `TABLE`, `CELL` — linked by IDs. The function:
1. groups `LINE` blocks by page → `text_by_page`,
2. for each `TABLE`, finds its `CELL` children, reads each cell's `RowIndex`/`ColumnIndex` and the `WORD`s inside → a grid of rows.

**Guardrails (hide personal details):**
```python
def mask_pii(text):
    r = client("bedrock-runtime").apply_guardrail(guardrailIdentifier=GUARDRAIL_ID,
            guardrailVersion=GUARDRAIL_VERSION, source="INPUT", content=[{"text": {"text": chunk}}])
    masked = r["outputs"][0]["text"] if r["action"] == "GUARDRAIL_INTERVENED" else chunk
    counts = {e["type"]: … for e in r["assessments"][…]["sensitiveInformationPolicy"]["piiEntities"]}
    return masked, counts
```

### 3.2 `backend/runner.py → run_intake()`

```python
def run_intake(lead_id):
    lead = get_lead(lead_id)                               # no contact details
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "plan", "Run started · …", kind="start")
    result = {"lead_id": lead_id, "form": {company, industry, country, role}}
    if "audio" in inputs:        tr = intake.transcribe_audio(...); masked = intake.mask_pii(tr["text"])
    if "description" in inputs:  raw = get_text(...);               masked = intake.mask_pii(raw)
    if "rfp" in inputs:          rfp = intake.analyze_pdf(...);     each page → mask_pii
    emit_event(… "Masked 4 personal detail(s) · …")
    save(lead_id, "intake.json", result)
    update_status(lead_id, "INTAKE_DONE")
```
**Why only masked text is saved:** every later agent reads `intake.json`, so personal data never reaches a model, a trace or an S3 output file.

### 3.3 Dry run — `intake.json` for `ha-7c21`

```json
{"lead_id": "ha-7c21",
 "form": {"company": "Harborline Insurance Brokers", "industry": "Finance", "country": "United Kingdom",
          "role": "Claims Operations Manager"},
 "voice_note": {"duration_sec": 64.8,
   "text": "Hi, this is {NAME}, Claims Operations Manager at Harborline Insurance Brokers in Manchester. My team of twelve claims handlers processes about fifteen hundred claims a month… For running costs we're thinking about six hundred dollars a month… You can reach me at {EMAIL}, or on {PHONE}.",
   "source": "s3://advisor-inputs/leads/ha-7c21/voicenote.mp3"},
 "rfp": {"pages": 2,
   "text_by_page": {"1": "Request for Proposal\nAI-assisted claims intake\n…§3.4 Integration. Approved claims are written to our claims system, ClaimsDesk…",
                    "2": "§4 Requirements\n§4.1 Human approval…\n§4.3 Retention. Claim documents must be retained for 7 years.\n…§6 Budget… must not exceed USD 800."},
   "tables": [{"page": 1, "rows": [["Document type", "Documents per month"],
                                   ["Claim forms (PDF, some scanned)", "1,500"],
                                   ["Repair invoices and quotes (PDF)", "2,200"],
                                   ["Damage photos (JPEG)", "2,300"],
                                   ["Police or incident reports (PDF)", "300"]]}]},
 "pii_masked": {"NAME": 1, "EMAIL": 1, "PHONE": 1}}
```
Events: `Transcribing…` → `Voice note transcribed · 64.8 s · 181 words` → `Reading RFP PDF…` → `RFP read · 2 pages · 1 table(s) found` → `Masked 3 personal detail(s) · 1 name, 1 email, 1 phone` → `Intake complete`.

**Connects to Feature 4:** the Requirements Analyst reads **only** `intake.json`.

---

## Feature 4 — Requirements Analyst + prospect questions

**What it does:** the first AI agent turns the masked text into a structured needs list, spots conflicts and gaps, **pauses** to ask the prospect, then **resumes** with the answers.

| File | Role |
|---|---|
| `app/backend/llm.py` | `run_structured()` — runs any Strands agent and forces a typed answer |
| `app/backend/requirements_analyst.py` | the agent: output shape, instructions, prompt builder, `tidy`, `apply_answers` |
| `app/backend/runner.py` | `run_requirements`, `resume_after_answers`, `finish_requirements` |
| `app/pages/prospect.py` | `questions_view()` — the tap-to-answer screen |
| `app/components/requirements_panel.py` | console "Requirements" tab |

### 4.1 `backend/llm.py` — how every agent is run

```python
def run_structured(system_prompt, prompt, output_model, model_id, max_tokens=4000, temperature=0.0, tools=None):
    from strands import Agent
    from strands.models import BedrockModel
    agent = Agent(model=BedrockModel(boto_session=session(), model_id=model_id, max_tokens=max_tokens, temperature=temperature),
                  system_prompt=system_prompt, tools=tools or [], callback_handler=None)
    result = agent(prompt, structured_output_model=output_model)   # ← Strands forces this Pydantic shape
    usage = result.metrics.accumulated_usage                       # tokens used
    return result.structured_output, {"inputTokens": …, "outputTokens": …, "model_id": model_id}
```
- **system_prompt** = the agent's job description and rules.
- **prompt** = this lead's data.
- **output_model** = a Pydantic class; Strands makes the model return exactly that shape (no text parsing).
- **tools** = Python functions the agent may call (used from Feature 5 on).
- If a model rejects `temperature`, it retries once without it.

### 4.2 `backend/requirements_analyst.py`

**The output shape (Pydantic):**
```python
class Requirement(BaseModel):  id: str; text: str; source: str          # R1… "voice note + RFP §3.1"
class Constraint(BaseModel):   id: str; text: str; severity: Literal["hard","soft"]; source: str
class Conflict(BaseModel):     id: str; ref: str; summary: str; source_a: str; source_b: str
class Unknown(BaseModel):      id: str; text: str; why: str
class ProspectQuestion(BaseModel): id: str; ref: str; text: str; options: list[str]
class RequirementsResult(BaseModel):
    summary: str; requirements: list[Requirement]; constraints: list[Constraint]
    conflicts: list[Conflict]; unknowns: list[Unknown]; questions_for_prospect: list[ProspectQuestion]
```
`Field(description=…)` on each attribute is sent to the model as instructions for that field.

**`build_prompt(intake)`** turns `intake.json` into sections: `## Form fields`, `## Voice note transcript`, `## RFP document text [Page 1]…`, `## RFP table 1 (page 1) Document type | Documents per month …`.

**`tidy()`** enforces limits in code: max 3 questions, 2–4 unique options each (adds "Not sure" if only one).

**`apply_answers(requirements, answers)`** — no AI; attaches each answer to the conflict/unknown it resolves (`resolution` / `answer` fields) and lists `prospect_answers`.

### 4.3 `runner.py` — pause and resume

```python
def run_requirements(lead_id):
    data = load(lead_id, "intake.json")
    reqs, usage = requirements_analyst.analyse(data)       # Claude Haiku 4.5
    save(lead_id, "requirements.json", reqs)
    for k in reqs["conflicts"]: emit_event(… f"Conflict {k['id']}: …", level="warn")
    if reqs["questions_for_prospect"]:
        emit_event(… "Waiting for prospect to answer 3 question(s)…", kind="pause")
        update_status(lead_id, "WAITING_FOR_PROSPECT")      # ← the thread simply ENDS here
    else:
        finish_requirements(...); continue_after_requirements(lead_id)

def resume_after_answers(lead_id, answers):                # a NEW thread, started by the prospect page
    reqs = load(lead_id, "requirements.json")
    save(lead_id, "answers.json", {...})
    emit_event(… "Answered — PQ1: $600 · …", kind="human")
    finish_requirements(lead_id, reqs, answers)             # → requirements_final.json, REQUIREMENTS_DONE
    continue_after_requirements(lead_id)                    # → Architect → Cost → Critic → …
```
**Why "pause" = end the thread:** nothing waits or costs money while Sarah decides; the state is in S3 + DynamoDB, so a fresh thread can pick up later (and on AgentCore a fresh invocation can).

**Prospect side (`questions_view`)**: reads `requirements.json`, shows each question as `st.pills` (tap buttons) in a form; on **Continue** checks all are answered, sets `PROCESSING`, calls `runtime_client.resume_answers(lead_id, answers)`.

### 4.4 Dry run

**Model returns → `requirements.json` (shortened):**
```json
{"summary": "Harborline, a UK insurance broker, wants AI to extract claim details, check completeness and summarise ~1,500 claims/month, with handler approval.",
 "requirements": [
  {"id": "R1", "text": "Extract policy number, claimant, incident date, type, amount and repairer", "source": "voice note + RFP §3.1"},
  {"id": "R2", "text": "Flag claims with missing documents", "source": "voice note + RFP §3.2"},
  {"id": "R3", "text": "Write a short plain-English summary per claim", "source": "voice note + RFP §3.3"},
  {"id": "R4", "text": "Write approved claims to ClaimsDesk via its REST API", "source": "RFP §3.4"},
  {"id": "R5", "text": "Record who approved each claim and when (audit trail)", "source": "RFP §4.2"},
  {"id": "R6", "text": "Retain claim documents for 7 years", "source": "RFP §4.3"},
  {"id": "R7", "text": "Extraction ready within 5 minutes of the email", "source": "RFP §4.6"}],
 "constraints": [
  {"id": "C1", "text": "A handler approves every extraction before saving", "severity": "hard", "source": "voice note + RFP §4.1"},
  {"id": "C2", "text": "Customer data processed and stored in the UK", "severity": "hard", "source": "voice note + RFP §4.4"},
  {"id": "C3", "text": "Sign-in with Microsoft Entra ID", "severity": "hard", "source": "RFP §4.5"},
  {"id": "C4", "text": "Monthly AWS running-cost ceiling", "severity": "hard", "source": "voice note + RFP §6"},
  {"id": "C5", "text": "Pilot within 10 weeks", "severity": "hard", "source": "voice note + RFP §5"}],
 "conflicts": [{"id": "K1", "ref": "C4", "summary": "Two different budgets",
                "source_a": "voice note: about $600/month", "source_b": "RFP §6: up to $800/month"}],
 "unknowns": [{"id": "U1", "text": "What share of claim forms are scanned or handwritten?", "why": "affects extraction method and accuracy"}],
 "questions_for_prospect": [
  {"id": "PQ1", "ref": "K1", "text": "You mentioned about $600 a month, and your RFP says up to $800. Which should we plan around?", "options": ["$600", "$800", "Show both"]},
  {"id": "PQ2", "ref": "U1", "text": "Roughly how many claim forms are scanned or handwritten?", "options": ["Very few", "Some", "Most", "Not sure"]}],
 "usage": {"inputTokens": 3120, "outputTokens": 1480, "model_id": "us.anthropic.claude-haiku-4-5-…"}}
```
Status → `WAITING_FOR_PROSPECT`; the prospect page's fragment sees it → full redraw → questions appear.

**Sarah answers** `PQ1 = $600`, `PQ2 = Some` → `requirements_final.json` adds:
```json
"conflicts": [{"id": "K1", …, "resolution": "$600"}],
"unknowns":  [{"id": "U1", …, "answer": "Some"}],
"prospect_answers": [{"id": "PQ1", "ref": "K1", "question": "You mentioned…", "answer": "$600"}, …]
```

**Connects to Feature 5:** the Architect reads `requirements_final.json` (answers override the documents).

---

## Feature 5 — Knowledge Base + Solutions Architect

**What it does:** the Architect (Claude Sonnet) designs the AWS solution, **searching AWS best-practice guides as a tool**, and outputs decisions, components, a diagram, sizing assumptions and a bill of materials.

| File | Role |
|---|---|
| `app/backend/kb.py` | `retrieve(query)` — searches the Knowledge Base (managed or self-managed) |
| `app/backend/solutions_architect.py` | the agent: output shape, instructions, search tool, grounding + code checks |
| `app/backend/runner.py` | `run_architecture()` — versions v1, v2…, events |
| `app/components/design_panel.py`, `mermaid_view.py` | console "Design" tab + diagram |

### 5.1 `backend/kb.py`

```python
def retrieve(query, n=5):
    rt = client("bedrock-agent-runtime")
    for mode in (["managed", "vector"] if unknown else [known]):
        try:
            resp = rt.retrieve(knowledgeBaseId=KB_ID, retrievalQuery={"text": query},
                               retrievalConfiguration={"managedSearchConfiguration": {"numberOfResults": n}}  # or vectorSearch…
                               )
            break
        except ClientError as e: if ValidationException: try the other form
    return [{"score": 0.64, "file": "security-pillar.pdf", "source": "s3://…", "text": "…passage…"}, …]
```
**Why two forms:** Managed KBs require `managedSearchConfiguration`; self-managed ones `vectorSearchConfiguration`. It tries one, falls back once, then remembers.

### 5.2 `backend/solutions_architect.py`

**Output shape:** `Decision` (ref, type design/configuration/planning, design_question, decision, components, evidence_ids), `Component`, `Assumption` (low/expected/high + basis), `BomLine` (aws_service, item, unit, **qty_formula**), `ArchitectureResult` (+ `mermaid`, `region`, `risks`).

**The search tool (an agent calling Python):**
```python
def make_search_tool(evidence, searches, on_search=None):
    def search_aws_guidance(query: str) -> str:
        """Search the AWS Well-Architected guides… Args: query: The design topic to look up."""
        if len(searches) >= MAX_SEARCHES: return "Search limit reached…"
        results = kb.retrieve(query, n=4)
        for r in results:
            eid = f"E{len(evidence) + 1}"                       # every passage gets a number
            evidence[eid] = {"query": query, "score": r["score"], "file": r["file"], "text": r["text"]}
        on_search(query, results)                             # → "🔎 …" event in the log
        return "[E1] score=0.64 source=security-pillar.pdf\n…passage…\n\n[E2] …"
    return search_aws_guidance
```
Strands reads the **docstring and type hints** to tell Claude what the tool is and how to call it. Claude decides when to search; the `evidence` dict records every passage it saw.

**Code checks after the model answers (`check()`):**
- removes cited IDs that don't exist (the model can't invent evidence),
- `grounding(decision)` → `strong` if best cited score ≥ 0.55, `partial` ≥ 0.42, else `none`,
- lists requirements with no decision/component (`unmapped`),
- validates each BOM formula uses only known assumption IDs and `+ - * / ( )`,
- checks the diagram starts with `flowchart`.

**`revision_prompt()`** (used by Feature 7): appends the previous design and the Critic's findings to the prompt.

### 5.3 `runner.py → run_architecture()`

```python
reqs = load(lead_id, "requirements_final.json"); form = load(lead_id, "intake.json")["form"]
version = _next_version(lead_id, "architecture")          # counts architecture_v*.json → 1, 2, …
arch, usage, searches = solutions_architect.design(reqs, form, on_search=…, previous=…, feedback=…)
save(lead_id, f"architecture_v{version}.json", arch); save(lead_id, "architecture.json", arch)   # latest
emit_event(… "Design v1 · 11 components · 14 BOM lines · grounding 6 strong / 2 partial / 1 none · 9 searches …")
update_status(lead_id, "ARCHITECTURE_DONE")
```

### 5.4 Dry run

Log while it works:
```
Architect — Designing v1 (Claude Sonnet + AWS guidance search)…
Architect — 🔎 human review of generative AI extraction before saving — top: generative-ai-lens.pdf (0.61)
Architect — 🔎 data residency UK region — top: security-pillar.pdf (0.66)
Architect — 🔎 document processing pipeline serverless — top: serverless-applications-lens.pdf (0.57)
Architect — 🔎 long-term retention S3 lifecycle archive — top: cost-optimization-pillar.pdf (0.52)
Architect — Design v1 · 11 components · 13 BOM lines · grounding 5 strong / 3 partial / 1 none · 8 searches · 36000/9000 tokens
```
`architecture_v1.json` (shortened):
```json
{"version": 1, "region": "eu-west-2",
 "decisions": [{"ref": "C1", "type": "design", "design_question": "How to hold AI extractions for human approval?",
                "decision": "Store extractions as PENDING_REVIEW in DynamoDB; only an approve action calls the ClaimsDesk API.",
                "components": ["Extraction records", "Review UI", "ClaimsDesk writer"], "evidence_ids": ["E1", "E3"],
                "grounding": "strong"},
               {"ref": "R6", "type": "design", "decision": "S3 lifecycle to Glacier Deep Archive after 90 days, delete after 7 years",
                "evidence_ids": ["E12"], "grounding": "partial"}, …],
 "components": [{"name": "Document store", "aws_service": "Amazon S3", "purpose": "claim documents, 7-year retention", "serves": ["R6"]}, …],
 "sizing_assumptions": [{"id": "A1", "text": "Claims per month", "unit": "claims", "low": 1500, "expected": 1500, "high": 1500, "basis": "stated", "source": "voice note + RFP §2"},
                        {"id": "A2", "text": "Pages per claim form", "low": 1, "expected": 2, "high": 3, "basis": "estimate", …},
                        {"id": "A3", "text": "Invoice pages per month", "low": 2200, "expected": 2200, "high": 2600, "basis": "stated", …}, …],
 "bill_of_materials": [{"line": 1, "aws_service": "Amazon Textract", "item": "AnalyzeDocument Forms pages", "unit": "pages/month", "qty_formula": "A1 * A2"},
                       {"line": 2, "aws_service": "Amazon Textract", "item": "AnalyzeExpense pages", "unit": "pages/month", "qty_formula": "A3"},
                       {"line": 3, "aws_service": "Amazon Bedrock", "item": "Claude Haiku 4.5 input tokens", "unit": "tokens/month", "qty_formula": "A1 * A5"}, …],
 "mermaid": "flowchart LR\n  subgraph M365[\"Harborline Microsoft 365\"] …",
 "warnings": [], "unmapped": [], "usage": {…}}
```

**Connects to Feature 6:** the Cost Estimator prices **only** `bill_of_materials` using `sizing_assumptions`.

---

## Feature 6 — Cost Estimator

**What it does:** finds a real price for every BOM line (AI + tools), then **code** calculates low/expected/high totals and compares with the budget.

| File | Role |
|---|---|
| `app/backend/calc.py` | safe formula calculator (`A1 * A2 / 1000`) |
| `app/backend/pricing.py` | AWS Price List API client, 7-day cache, manual rate card, `PriceBook.search()` |
| `pricing/manual_prices.json` | Claude tokens, managed KB, CloudFront/data transfer, QuickSight |
| `app/backend/cost_estimator.py` | the agent (Haiku) + `compute()` |
| `app/backend/runner.py` | `run_cost()` |
| `app/components/cost_panel.py` | console "Cost" tab |

### 6.1 `backend/calc.py` — never `eval()`

```python
def evaluate(formula, values):
    def walk(node):
        if Constant number → value
        if Name (A1) → values["A1"]
        if BinOp + - * / → apply
        if -x → negate
        else → raise ValueError("not allowed")
    return walk(ast.parse(formula, mode="eval"))
```
Python's `ast` turns the text into a tree; only numbers, assumption names and arithmetic are allowed — anything else (like `__import__`) is refused. **Why:** the formula text comes from an AI; `eval()` would run any code.

### 6.2 `backend/pricing.py`

```python
def products(service_code, region, filters=None):
    if cached (≤ 7 days): return json.load(cache file)
    pages = 0
    while pages < MAX_PAGES:                                   # max 30 pages × 100 = 3,000 entries
        resp = pricing.get_products(ServiceCode=service_code, Filters=[regionCode=region, …filters])
        for each product: take its first PAID on-demand price → {"description","unit","price_usd","usagetype",…}
    save cache; return items

class PriceBook:
    def search(self, service_code, keywords):
        if service_code == "manual": search manual_prices.json → M1, M2 …
        if NEEDS_FILTER (EC2, RDS…) and no "field=value" → refuse with a hint
        for p in products(...): if all keywords appear → candidate
        give each candidate an ID P1, P2 … and remember it in self.candidates
```
**Why IDs:** the AI answers "line 5 → P7"; code looks up P7's real price — the AI never types a price.

### 6.3 `backend/cost_estimator.py`

- **Tools:** `find_service_code("textract")` → `AmazonTextract`; `search_prices("AmazonTextract", "expense")` → `[P3] $0.01 per Pages — AnalyzeExpense…`.
- **Output shape:** `CostMapping(budget_usd, budget_source, lines=[LinePrice(line, price_id, units_per_price_unit, note)])`.
- **`compute()` (pure code):**
```python
for each BOM line:
    qty = {s: evaluate(line["qty_formula"], assumptions[s]) for s in ("low","expected","high")}
    price = book.candidates[mapping.price_id]
    cost[s] = qty[s] / units_per_price_unit * price["price_usd"]
totals = sums; within_budget = totals["high"] <= budget_usd
unpriced lines and unit warnings are listed, never hidden
```
- **`_unit_warning()`** reads the price **unit**: "1M tokens" must use ÷1,000,000, "10K requests" ÷10,000, "Pages"/"Hrs" ÷1, "64K-Chunks" = one per event.

### 6.4 Dry run (one line fully)

BOM line 2: `Amazon Textract · AnalyzeExpense pages · qty_formula "A3"`, A3 = 2,200 / 2,200 / 2,600.
1. Agent: `search_prices("AmazonTextract", "expense")` → `[P3] $0.01 per Pages — …AnalyzeExpense…`
2. Agent's answer: `{"line": 2, "price_id": "P3", "units_per_price_unit": 1, "note": "AnalyzeExpense per page"}`
3. Code: qty = 2,200 / 2,200 / 2,600 → cost = **$22.00 / $22.00 / $26.00**.

`cost_v1.json` (shortened):
```json
{"region": "eu-west-2", "architecture_version": 1,
 "lines": [{"line": 2, "aws_service": "Amazon Textract", "item": "AnalyzeExpense pages",
            "qty": {"low": 2200, "expected": 2200, "high": 2600}, "unit_price_usd": 0.01, "price_unit": "Pages",
            "cost": {"low": 22.0, "expected": 22.0, "high": 26.0},
            "price_source": "AWS Price List API (2026-10-02)", "price_id": "P3", "units_per_price_unit": 1}, …],
 "unpriced": [], "warnings": [],
 "totals": {"low": 168.4, "expected": 251.9, "high": 392.7},
 "budget_usd": 600, "budget_source": "C4 resolved by prospect: $600", "within_budget": true, "complete": true}
```
Log: `v1 range $168.40 / $251.90 / $392.70 per month · budget $600 → within budget · 13 priced, 0 unpriced · 24 searches`.

**Connects to Feature 7:** the Critic reads requirements + design + cost together.

---

## Feature 7 — Critic + revise loop

**What it does:** a senior reviewer (Claude Sonnet) plus **code rules** check the design and cost; if needed the Architect revises, the cost is recalculated and the Critic reviews again — **at most 2 reviews per run**.

| File | Role |
|---|---|
| `app/backend/critic.py` | the agent, `rule_findings()`, `review()` (final verdict), `feedback_text()` |
| `app/backend/runner.py` | `run_critic()`, `run_review_loop()` |
| `app/components/critic_panel.py` | console "Critic" tab |

### 7.1 `backend/critic.py`

```python
def rule_findings(reqs, arch, cost):                 # code — the AI can't overrule these
    if cost["totals"]["high"] > cost["budget_usd"]:  → blocker "over budget"
    for each unpriced line:                          → blocker
    for each unmapped requirement:                   → blocker
    for each unit warning:                           → major
    decisions with grounding "none":                 → minor "reviewer should verify"

def review(reqs, arch, cost, round_no):
    out = run_structured(SYSTEM_PROMPT, build_prompt(reqs, arch, cost), CriticResult, SONNET_MODEL_ID)
    findings = critic findings (by "critic") + rule_findings (by "rule"); sort blocker → major → minor; number F1…
    verdict = "REVISE" if any blocker or major else "APPROVE"      # ← decided by code
    return {"round", "design_version", "verdict", "counts", "summary", "findings", "satisfied", "risks", "cost_totals"}

def feedback_text(critic) -> "Critic round 1 verdict: REVISE… - F1 [major] (BOM line 1): … FIX: …"
```

### 7.2 `runner.py → run_review_loop()`

```python
done_before = number of critic_r*.json already saved        # re-runs continue the numbering
for round_no in (done_before + 1, done_before + 2):          # at most 2 reviews
    result = run_critic(lead_id, round_no)                    # → critic_r{n}.json
    if result["verdict"] == "APPROVE": status CRITIC_APPROVED; return
    if last round: break
    run_architecture(lead_id, previous=arch, feedback=critic.feedback_text(result))   # → v2
    run_cost(lead_id)                                                                  # → cost_v2
status CRITIC_OPEN_ISSUES          # open findings go to the human reviewer (Feature 9)
```
**Why the cap:** without it, agents could argue forever (and spend money). Each extra round costs ~30–35 cents.

### 7.3 Dry run (a REVISE → APPROVE path)

**Review 1** (`critic_r1.json`):
```json
{"round": 1, "design_version": 1, "verdict": "REVISE", "counts": {"blocker": 0, "major": 1, "minor": 2},
 "summary": "Solid design; document processing is over-engineered for photos.",
 "findings": [{"id": "F1", "severity": "major", "by": "critic", "ref": "BOM line 4",
               "issue": "Textract Forms is applied to 2,300 damage photos, which contain no form fields.",
               "fix": "Don't run Textract on photos; use Claude's image understanding only when a summary needs it."},
              {"id": "F2", "severity": "minor", "by": "critic", "ref": "R6", "issue": "Lifecycle to Deep Archive may slow audit retrieval.", "fix": "Use Glacier Flexible Retrieval."},
              {"id": "F3", "severity": "minor", "by": "rule", "ref": "C3", "issue": "No AWS guidance was found for these decisions.", "fix": "Reviewer should verify them…"}],
 "satisfied": ["R1", "R2", "R3", "R4", "R5", "C1", "C2"], "risks": ["Accuracy on scanned forms unproven"],
 "cost_totals": {"high": 392.7}, "budget_usd": 600}
```
Log: `Round 1: REVISE · 0 blocker · 1 major · 2 minor` → `F1 major (BOM line 4, critic): Textract Forms is applied to…` → `Architect — Revising → v2 using the Critic's findings…` → `Cost Estimator — v2 range $150 / $230 / $340 …` (fast — prices cached) → `Round 2: APPROVE` → `Design v2 approved by the Critic`.

Files now: `architecture_v1.json`, `architecture_v2.json`, `architecture.json` (= v2), `cost_v1/v2.json`, `critic_r1/r2.json`, `critic.json`; status `CRITIC_APPROVED`.

**Connects to Feature 8:** the Offering Matcher reads requirements, the approved design, cost and the Critic's risks.

---

## Appendix — handy scripts for exploring

| Command | What it lets you see |
|---|---|
| `python scripts\run_from.py --lead ha-7c21 --from architecture` | re-run F5 → F9 on saved files |
| `python scripts\run_from.py --lead ha-7c21 --from cost` | re-price only |
| `python scripts\run_from.py --lead ha-7c21 --from critic` | review only (may revise once) |
| `python scripts\kb_query.py "your question"` | what the Knowledge Base returns |
| `python scripts\price_search.py AmazonTextract "expense" --region eu-west-2` | what the price tool returns |
| S3 console → `advisor-outputs/ha-7c21/` | open any JSON above for a real lead |
| DynamoDB → `advisor_events` → query `lead_id = ha-7c21` | the raw event rows |

**Suggested way to study:** open `backend/runner.py` and follow one lead from `run_pipeline()` down; each time it calls another module, open that file and match it to the section above; then open the saved JSON in S3 for a real lead and compare.
