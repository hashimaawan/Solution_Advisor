"""Runs the backend pipeline for a lead.

Features 3-10: runs on your laptop in a background thread.
Feature 11: the same steps move to AgentCore Runtime.

Pipeline so far:
  intake (F3) -> requirements (F4) -> [PAUSE: prospect answers] -> apply answers (F4) -> ... (F5+)
"""
import threading
import traceback

from backend import intake, requirements_analyst
from services import artifacts
from services.aws import OUTPUTS_BUCKET
from services.events_repo import emit_event
from services.leads_repo import get_lead, update_status


def key(lead_id: str, name: str) -> str:
    return f"{lead_id}/{name}"


def load(lead_id: str, name: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, key(lead_id, name))


def save(lead_id: str, name: str, data: dict) -> str:
    return artifacts.put_json(OUTPUTS_BUCKET, key(lead_id, name), data)


# ---------------- Feature 3: intake ----------------
def run_intake(lead_id: str) -> dict:
    lead = get_lead(lead_id)  # contact details are NOT included
    if lead is None:
        raise ValueError(f"Lead {lead_id} not found")
    inputs = lead.get("inputs", {})
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "plan", "Run started · intake → requirements → prospect questions", kind="start")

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

    uri = save(lead_id, "intake.json", result)
    emit_event(lead_id, "Intake", "intake", "Intake complete · saved intake.json", level="success", artifact=uri)
    update_status(lead_id, "INTAKE_DONE")
    return result


# ---------------- Feature 4: requirements + prospect questions ----------------
def run_requirements(lead_id: str) -> dict:
    data = load(lead_id, "intake.json")
    if data is None:
        raise RuntimeError("intake.json not found — run intake first")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Req. Analyst", "requirements", "Analysing needs (Claude Haiku 4.5)…", kind="start")
    reqs, usage = requirements_analyst.analyse(data)
    reqs["usage"] = usage
    uri = save(lead_id, "requirements.json", reqs)

    emit_event(lead_id, "Req. Analyst", "requirements",
               f"{len(reqs['requirements'])} requirements · {len(reqs['constraints'])} constraints · "
               f"{len(reqs['conflicts'])} conflict(s) · {len(reqs['unknowns'])} unknown(s) · "
               f"{usage['inputTokens']}/{usage['outputTokens']} tokens", level="success", artifact=uri)
    for k in reqs["conflicts"]:
        emit_event(lead_id, "Req. Analyst", "requirements", f"Conflict {k['id']}: {k['source_a']} vs {k['source_b']}", level="warn")

    if reqs["questions_for_prospect"]:
        emit_event(lead_id, "Supervisor", "clarify",
                   f"Waiting for prospect to answer {len(reqs['questions_for_prospect'])} question(s)…", kind="pause")
        update_status(lead_id, "WAITING_FOR_PROSPECT")
    else:
        finish_requirements(lead_id, reqs, {})
    return reqs


def finish_requirements(lead_id: str, reqs: dict, answers: dict) -> dict:
    final = requirements_analyst.apply_answers(reqs, answers)
    uri = save(lead_id, "requirements_final.json", final)
    emit_event(lead_id, "Req. Analyst", "requirements", "Requirements final · saved requirements_final.json",
               level="success", artifact=uri)
    update_status(lead_id, "REQUIREMENTS_DONE")
    return final


def resume_after_answers(lead_id: str, answers: dict) -> dict:
    reqs = load(lead_id, "requirements.json")
    if reqs is None:
        raise RuntimeError("requirements.json not found")
    save(lead_id, "answers.json", {"lead_id": lead_id, "answers": answers})
    summary = " · ".join(f"{k}: {v}" for k, v in answers.items())
    emit_event(lead_id, "Prospect", "clarify", f"Answered — {summary}", kind="human", level="success")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "clarify", "Resuming with the prospect's answers", kind="resume")
    return finish_requirements(lead_id, reqs, answers)
    # Feature 5 will continue here with the Architect.


# ---------------- background runners ----------------
def _safe(fn, lead_id: str, *args) -> None:
    """Runs a pipeline step; failures become an error event + FAILED status instead of a crash."""
    try:
        fn(lead_id, *args)
    except Exception as ex:  # noqa: BLE001
        traceback.print_exc()
        try:
            emit_event(lead_id, "Supervisor", "plan", f"Run failed: {type(ex).__name__}: {ex}", kind="error", level="error")
            update_status(lead_id, "FAILED")
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def run_pipeline(lead_id: str) -> None:
    run_intake(lead_id)
    run_requirements(lead_id)  # pauses here if there are questions


def start_in_background(lead_id: str) -> None:
    threading.Thread(target=_safe, args=(run_pipeline, lead_id), daemon=True, name=f"pipeline-{lead_id}").start()


def resume_in_background(lead_id: str, answers: dict) -> None:
    threading.Thread(target=_safe, args=(resume_after_answers, lead_id, answers), daemon=True,
                     name=f"resume-{lead_id}").start()
