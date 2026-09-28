"""Feature 9 — Supervisor: understands reviewer feedback and decides where to restart.

The AI classifies the feedback; CODE applies the fixed stage order and the 'low confidence -> restart earlier' rule.
"""
from typing import Literal

from pydantic import BaseModel, Field

from backend.llm import run_structured
from services.aws import HAIKU_MODEL_ID

STAGES = ["requirements", "architecture", "cost", "offers", "brief"]
MIN_CONFIDENCE = 0.6


class FeedbackPlan(BaseModel):
    restart_from: Literal["requirements", "architecture", "cost", "offers", "brief"] = Field(
        description="Earliest stage the feedback affects")
    confidence: float = Field(description="0-1, how sure you are about restart_from")
    reason: str = Field(description="One sentence explaining the choice")
    hold_back_offering_ids: list[str] = Field(description="Offering IDs the reviewer says NOT to recommend now, e.g. ['OF3']; [] if none")
    instructions: str = Field(description="The reviewer's feedback rewritten as a clear instruction for the agent(s) that will redo work")


SYSTEM_PROMPT = """You are the Supervisor of an AWS solution-estimate team. A human reviewer has given feedback on a
draft. Decide the EARLIEST stage that must be redone. Stages, in order:
- requirements: the customer's needs or limits were misunderstood, or a new need/limit is added (asks the customer again)
- architecture: the solution design must change (services, Region, components, sizing assumptions/volumes)
- cost: the design is right but a price or unit conversion is wrong
- offers: only which services we recommend, or their order, should change
- brief: only the wording, tone, length or structure of the customer brief should change
Pick the earliest stage affected; later stages always re-run automatically.
If the reviewer says not to recommend certain offerings now, list their IDs in hold_back_offering_ids."""


def plan(feedback: str, offers: dict | None) -> tuple[dict, dict]:
    catalog = "\n".join(f"- {o['id']} {o['offering']}" for o in (offers or {}).get("offering_scores", []))
    prompt = f"## Reviewer feedback\n{feedback}\n\n## Offerings (for IDs)\n{catalog}"
    out, usage = run_structured(SYSTEM_PROMPT, prompt, FeedbackPlan, HAIKU_MODEL_ID, max_tokens=800)
    p = out.model_dump()
    chosen = p["restart_from"]
    if p["confidence"] < MIN_CONFIDENCE and STAGES.index(chosen) > 0:
        p["restart_from"] = STAGES[STAGES.index(chosen) - 1]
        p["reason"] += f" (low confidence {p['confidence']:.2f}: restarting one stage earlier than '{chosen}')"
    p["rerun"] = STAGES[STAGES.index(p["restart_from"]):]
    return p, usage
