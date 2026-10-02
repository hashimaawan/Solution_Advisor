"""AgentCore Runtime entrypoint for the AWS Solution Advisor backend.

The runtime replies 'started' immediately and runs the pipeline in a background thread.
add_async_task / complete_async_task keep the session 'HealthyBusy' (alive) while it works.
Payload examples:
  {"action": "ping"}
  {"action": "start", "lead_id": "no-1234"}
  {"action": "resume_answers", "lead_id": "no-1234", "answers": {"PQ1": "$400"}}
  {"action": "review", "lead_id": "no-1234", "decision": "request_changes", "reviewer": "r@x", "feedback": "..."}
  {"action": "from_stage", "lead_id": "no-1234", "stage": "architecture"}
"""
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("ADVISOR_DATA_DIR", HERE)                    # catalog/ and pricing/ are next to this file
os.environ.setdefault("PRICING_CACHE_DIR", "/tmp/pricing_cache")   # only /tmp is writable in the runtime

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(HERE, "runtime.env"))                      # settings copied from .env by build_runtime.py

from bedrock_agentcore.runtime import BedrockAgentCoreApp  # noqa: E402

from backend import runner  # noqa: E402

app = BedrockAgentCoreApp()

STAGES = {
    "intake": runner.run_pipeline,
    "requirements": runner.run_requirements,
    "architecture": runner.continue_after_requirements,
    "cost": runner.run_cost,
    "critic": runner.run_review_loop,
    "offers": runner.run_offers,
    "brief": runner.run_brief,
}


def _job(payload: dict):
    action, lead = payload.get("action"), payload.get("lead_id")
    if action == "start":
        return runner.run_pipeline, (lead,)
    if action == "resume_answers":
        return runner.resume_after_answers, (lead, payload.get("answers") or {})
    if action == "review":
        return runner.review_decision, (lead, payload.get("decision"), payload.get("reviewer", "reviewer"),
                                        payload.get("feedback"))
    if action == "from_stage" and payload.get("stage") in STAGES:
        return STAGES[payload["stage"]], (lead,)
    return None, None


@app.entrypoint
def invoke(payload):
    # 'agentcore invoke --prompt "{...}"' sends {"prompt": "<json text>"}: accept that too.
    if isinstance(payload.get("prompt"), str) and payload["prompt"].strip().startswith("{"):
        payload = json.loads(payload["prompt"])
    if payload.get("action") == "ping":
        return {"status": "ok", "message": "Solution Advisor runtime is alive", "region": os.getenv("AWS_REGION")}
    fn, args = _job(payload)
    if fn is None or not payload.get("lead_id"):
        return {"status": "error", "message": f"unknown action or missing lead_id: {payload}"}

    task_id = app.add_async_task(f"{payload['action']}:{payload['lead_id']}")

    def work():
        try:
            runner._safe(fn, *args)          # failures become an error event + FAILED status, never a crash
        finally:
            app.complete_async_task(task_id)  # session goes back to 'Healthy' (idle)

    threading.Thread(target=work, daemon=True).start()
    return {"status": "started", "action": payload["action"], "lead_id": payload["lead_id"]}


if __name__ == "__main__":
    app.run()
