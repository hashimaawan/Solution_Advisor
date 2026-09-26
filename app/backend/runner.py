"""Runs the backend pipeline for a lead. Features 3-10: runs on your laptop in a background
thread. Feature 11: the same steps move to AgentCore Runtime.

Current pipeline: intake only (Feature 3).
"""
import threading
import traceback

from backend import intake
from services import artifacts
from services.aws import OUTPUTS_BUCKET
from services.events_repo import emit_event
from services.leads_repo import get_lead, update_status


def intake_key(lead_id: str) -> str:
    return f"{lead_id}/intake.json"


def run_intake(lead_id: str) -> dict:
    lead = get_lead(lead_id)  # contact details are NOT included
    if lead is None:
        raise ValueError(f"Lead {lead_id} not found")
    inputs = lead.get("inputs", {})
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "plan", "Run started · step 1: intake", kind="start")

    result = {"lead_id": lead_id, "form": {k: lead.get(k) for k in ("company", "industry", "country", "role")}}
    pii_total: dict = {}

    if "audio" in inputs:
        emit_event(lead_id, "Intake", "intake", "Transcribing voice note (Amazon Transcribe)…", kind="start")
        tr = intake.transcribe_audio(lead_id, inputs["audio"])
        masked, counts = intake.mask_pii(tr["text"])
        intake._merge(pii_total, counts)
        result["voice_note"] = {"duration_sec": tr["duration_sec"], "text": masked, "source": inputs["audio"]}
        emit_event(lead_id, "Intake", "intake",
                   f"Voice note transcribed · {tr['duration_sec'] or '?'} s · {len(tr['text'].split())} words", level="success")

    if "description" in inputs:
        raw = artifacts.get_text(*artifacts.split_uri(inputs["description"]))
        masked, counts = intake.mask_pii(raw)
        intake._merge(pii_total, counts)
        result["description"] = {"text": masked, "source": inputs["description"]}
        emit_event(lead_id, "Intake", "intake", f"Typed description read · {len(raw.split())} words")

    if "rfp" in inputs:
        emit_event(lead_id, "Intake", "intake", "Reading RFP PDF (Amazon Textract · tables + layout)…", kind="start")
        rfp = intake.analyze_pdf(inputs["rfp"])
        masked_pages = {}
        for page, text in rfp["text_by_page"].items():
            masked_pages[page], counts = intake.mask_pii(text)
            intake._merge(pii_total, counts)
        result["rfp"] = {"pages": rfp["pages"], "text_by_page": masked_pages, "tables": rfp["tables"], "source": inputs["rfp"]}
        emit_event(lead_id, "Intake", "intake",
                   f"RFP read · {rfp['pages']} pages · {len(rfp['tables'])} table(s) found", level="success")

    result["pii_masked"] = pii_total
    n = sum(pii_total.values())
    detail = ", ".join(f"{v} {k.lower()}" for k, v in pii_total.items()) or "none found"
    emit_event(lead_id, "Guardrails", "guardrails", f"Masked {n} personal detail(s) · {detail}",
               level="success" if n else "info")

    uri = artifacts.put_json(OUTPUTS_BUCKET, intake_key(lead_id), result)
    emit_event(lead_id, "Intake", "intake", "Intake complete · saved intake.json", level="success", artifact=uri)
    update_status(lead_id, "INTAKE_DONE")
    return result


def run_pipeline(lead_id: str) -> None:
    """Called in a background thread. Never raises; failures are reported as events."""
    try:
        run_intake(lead_id)
        # Features 4-10 will add the next steps here.
    except Exception as ex:  # noqa: BLE001
        traceback.print_exc()
        try:
            emit_event(lead_id, "Supervisor", "plan", f"Run failed: {type(ex).__name__}: {ex}", kind="error", level="error")
            update_status(lead_id, "FAILED")
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def start_in_background(lead_id: str) -> None:
    threading.Thread(target=run_pipeline, args=(lead_id,), daemon=True, name=f"pipeline-{lead_id}").start()
