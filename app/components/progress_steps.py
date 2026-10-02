"""Friendly 5-step progress for the prospect: progress bar + stepper. Never shows agent names or verdicts."""
import streamlit as st

from components.ui import esc

STEPS = ["Reading your request", "Understanding your needs", "Designing on AWS", "Estimating cost", "Expert review"]

STAGE_TO_STEP = {
    "plan": 0, "intake": 0, "guardrails": 0,
    "requirements": 1, "clarify": 1,
    "architecture": 2,
    "cost": 3, "critic": 3, "offers": 3, "brief": 3,
    "review": 4, "send": 4,
}
DEV_STOPS = {"INTAKE_DONE": 1, "REQUIREMENTS_DONE": 2, "ARCHITECTURE_DONE": 3, "COST_DONE": 3,
             "CRITIC_APPROVED": 3, "CRITIC_OPEN_ISSUES": 3, "OFFERS_DONE": 3}


def current_step(events: list[dict], status: str) -> int:
    """-1 = not started. 5 = all done."""
    if status in ("BRIEF_SENT", "APPROVED", "SEND_FAILED"):
        return 5
    if status == "WAITING_FOR_REVIEW":
        return 4
    if status in DEV_STOPS:
        return DEV_STOPS[status]
    stages = [STAGE_TO_STEP.get(e.get("stage"), -1) for e in events]
    return max(stages) if stages else -1


def render_progress(events: list[dict], status: str) -> None:
    if status == "FAILED":
        st.error("Something went wrong on our side. We've been notified and will email you.")
        return
    step = current_step(events, status)
    st.progress(max(0, min(step, 5)) / 5, text="Starting shortly…" if step < 0 else f"Step {min(step + 1, 5)} of 5")
    rows = []
    for i, label in enumerate(STEPS):
        state = "done" if i < step else "active" if i == step else "todo"
        mark = "✓" if state == "done" else str(i + 1)
        rows.append(f'<div class="sa-step {state}"><span class="d">{mark}</span>{esc(label)}{"…" if state == "active" else ""}</div>')
    st.markdown(f'<div class="sa-steps">{"".join(rows)}</div>', unsafe_allow_html=True)
    if status == "WAITING_FOR_REVIEW":
        st.info("Your estimate is ready and is being checked by one of our solutions architects.")
    if status in ("APPROVED", "SEND_FAILED"):
        st.success("Your estimate has been approved by our solutions architect and will be emailed to you shortly.")
