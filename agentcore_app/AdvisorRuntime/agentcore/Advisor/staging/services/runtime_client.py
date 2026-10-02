"""Starts agent work either locally (background thread) or on AgentCore Runtime — the pages don't care which.

BACKEND_MODE=local      -> backend.runner functions in a thread on this machine (Features 3-10)
BACKEND_MODE=agentcore  -> bedrock-agentcore InvokeAgentRuntime; the runtime replies 'started' and works in the background
"""
import json
import uuid

from services.aws import AGENT_RUNTIME_ARN, BACKEND_MODE, client


def _invoke_runtime(payload: dict) -> dict:
    if not AGENT_RUNTIME_ARN or AGENT_RUNTIME_ARN == "REPLACE_ME":
        raise RuntimeError("AGENT_RUNTIME_ARN is not set in .env (see Feature 11, step 11.6)")
    resp = client("bedrock-agentcore").invoke_agent_runtime(
        agentRuntimeArn=AGENT_RUNTIME_ARN,
        runtimeSessionId=f"{payload.get('lead_id', 'x')}-{uuid.uuid4()}",  # new session per job (>= 33 chars)
        payload=json.dumps(payload).encode(),
        qualifier="DEFAULT",
    )
    body = resp.get("response")
    raw = body.read() if hasattr(body, "read") else b"".join(body or [])
    try:
        return json.loads(raw.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return {"raw": raw.decode("utf-8", "replace")}


def start(lead_id: str) -> dict:
    if BACKEND_MODE == "agentcore":
        return _invoke_runtime({"action": "start", "lead_id": lead_id})
    from backend.runner import start_in_background
    start_in_background(lead_id)
    return {"status": "started", "where": "local"}


def resume_answers(lead_id: str, answers: dict) -> dict:
    if BACKEND_MODE == "agentcore":
        return _invoke_runtime({"action": "resume_answers", "lead_id": lead_id, "answers": answers})
    from backend.runner import resume_in_background
    resume_in_background(lead_id, answers)
    return {"status": "started", "where": "local"}


def request_changes(lead_id: str, reviewer: str, feedback: str) -> dict:
    if BACKEND_MODE == "agentcore":
        return _invoke_runtime({"action": "review", "lead_id": lead_id, "decision": "request_changes",
                                "reviewer": reviewer, "feedback": feedback})
    from backend.runner import review_in_background
    review_in_background(lead_id, "request_changes", reviewer, feedback)
    return {"status": "started", "where": "local"}


def from_stage(lead_id: str, stage: str) -> dict:
    return _invoke_runtime({"action": "from_stage", "lead_id": lead_id, "stage": stage})


def ping() -> dict:
    return _invoke_runtime({"action": "ping"})
