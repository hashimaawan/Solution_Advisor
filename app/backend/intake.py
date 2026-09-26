"""Feature 3 — Intake: voice note -> text (Transcribe), RFP -> text + tables (Textract),
personal details masked (Bedrock Guardrails). Writes outputs/<lead_id>/intake.json.

Only MASKED text is saved. Transcribe's raw output (unmasked) is deleted right after reading.
"""
import time

from services import artifacts
from services.aws import GUARDRAIL_ID, GUARDRAIL_VERSION, OUTPUTS_BUCKET, client

POLL_SECONDS = 3
TIMEOUT_SECONDS = 600
AUDIO_FORMATS = {"mp3": "mp3", "wav": "wav", "m4a": "mp4", "mp4": "mp4", "flac": "flac", "ogg": "ogg", "webm": "webm"}
GUARDRAIL_CHUNK = 20000  # characters per ApplyGuardrail call


# ---------------- Transcribe ----------------
def transcribe_audio(lead_id: str, audio_uri: str) -> dict:
    tc = client("transcribe")
    job = f"advisor-{lead_id}-{int(time.time())}"
    out_key = f"{lead_id}/transcribe-raw/{job}.json"
    ext = audio_uri.rsplit(".", 1)[-1].lower()
    tc.start_transcription_job(
        TranscriptionJobName=job,
        Media={"MediaFileUri": audio_uri},
        MediaFormat=AUDIO_FORMATS.get(ext, "wav"),
        LanguageCode="en-US",
        OutputBucketName=OUTPUTS_BUCKET,
        OutputKey=out_key,
    )
    deadline = time.time() + TIMEOUT_SECONDS
    while True:
        j = tc.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]
        status = j["TranscriptionJobStatus"]
        if status == "COMPLETED":
            break
        if status == "FAILED":
            raise RuntimeError(f"Transcribe failed: {j.get('FailureReason')}")
        if time.time() > deadline:
            raise TimeoutError("Transcribe took longer than 10 minutes")
        time.sleep(POLL_SECONDS)

    raw = artifacts.get_json(OUTPUTS_BUCKET, out_key) or {}
    results = raw.get("results", {})
    text = " ".join(t.get("transcript", "") for t in results.get("transcripts", []))
    ends = [float(i["end_time"]) for i in results.get("items", []) if i.get("end_time")]
    artifacts.delete_keys(OUTPUTS_BUCKET, [out_key])  # raw transcript contains unmasked personal details
    return {"job": job, "text": text, "duration_sec": round(max(ends), 1) if ends else None}


# ---------------- Textract ----------------
def parse_textract_blocks(blocks: list[dict]) -> dict:
    """Turn Textract blocks into page text + tables (list of rows)."""
    by_id = {b["Id"]: b for b in blocks}

    def child_ids(block, rel_type="CHILD"):
        return [i for r in block.get("Relationships", []) if r["Type"] == rel_type for i in r["Ids"]]

    def cell_text(cell):
        words = []
        for cid in child_ids(cell):
            c = by_id.get(cid, {})
            if c.get("BlockType") == "WORD":
                words.append(c.get("Text", ""))
        return " ".join(words)

    pages: dict[int, list[str]] = {}
    tables = []
    for b in blocks:
        page = b.get("Page", 1)
        if b["BlockType"] == "LINE":
            pages.setdefault(page, []).append(b.get("Text", ""))
        elif b["BlockType"] == "TABLE":
            cells = [by_id[c] for c in child_ids(b) if by_id.get(c, {}).get("BlockType") == "CELL"]
            if not cells:
                continue
            n_rows = max(c["RowIndex"] for c in cells)
            n_cols = max(c["ColumnIndex"] for c in cells)
            grid = [["" for _ in range(n_cols)] for _ in range(n_rows)]
            for c in cells:
                grid[c["RowIndex"] - 1][c["ColumnIndex"] - 1] = cell_text(c)
            tables.append({"page": page, "rows": grid})

    n_pages = sum(1 for b in blocks if b["BlockType"] == "PAGE") or (max(pages) if pages else 0)
    return {
        "pages": n_pages,
        "text_by_page": {str(p): "\n".join(lines) for p, lines in sorted(pages.items())},
        "tables": tables,
    }


def analyze_pdf(pdf_uri: str) -> dict:
    tx = client("textract")
    bucket, key = artifacts.split_uri(pdf_uri)
    job_id = tx.start_document_analysis(
        DocumentLocation={"S3Object": {"Bucket": bucket, "Name": key}},
        FeatureTypes=["TABLES", "LAYOUT"],
    )["JobId"]

    deadline = time.time() + TIMEOUT_SECONDS
    while True:
        resp = tx.get_document_analysis(JobId=job_id)
        status = resp["JobStatus"]
        if status in ("SUCCEEDED", "PARTIAL_SUCCESS"):
            break
        if status == "FAILED":
            raise RuntimeError(f"Textract failed: {resp.get('StatusMessage')}")
        if time.time() > deadline:
            raise TimeoutError("Textract took longer than 10 minutes")
        time.sleep(POLL_SECONDS)

    blocks = resp.get("Blocks", [])
    token = resp.get("NextToken")
    while token:
        page = tx.get_document_analysis(JobId=job_id, NextToken=token)
        blocks += page.get("Blocks", [])
        token = page.get("NextToken")
    return {"job": job_id, **parse_textract_blocks(blocks)}


# ---------------- Guardrails ----------------
def mask_pii(text: str) -> tuple[str, dict]:
    """Returns (masked_text, {type: count}). Needs a guardrail whose PII action is MASK/ANONYMIZE."""
    if not text.strip():
        return text, {}
    if not GUARDRAIL_ID or GUARDRAIL_ID == "REPLACE_ME":
        raise RuntimeError("GUARDRAIL_ID is not set in .env — create the guardrail first (Feature 3, step 3.2)")
    br = client("bedrock-runtime")
    masked_parts, counts = [], {}
    for i in range(0, len(text), GUARDRAIL_CHUNK):
        chunk = text[i:i + GUARDRAIL_CHUNK]
        r = br.apply_guardrail(
            guardrailIdentifier=GUARDRAIL_ID,
            guardrailVersion=GUARDRAIL_VERSION,
            source="INPUT",
            content=[{"text": {"text": chunk}}],
        )
        outputs = r.get("outputs") or []
        masked_parts.append(outputs[0]["text"] if r.get("action") == "GUARDRAIL_INTERVENED" and outputs else chunk)
        for a in r.get("assessments", []):
            for e in a.get("sensitiveInformationPolicy", {}).get("piiEntities", []):
                counts[e["type"]] = counts.get(e["type"], 0) + 1
    return "".join(masked_parts), counts


def _merge(total: dict, part: dict) -> None:
    for k, v in part.items():
        total[k] = total.get(k, 0) + v
