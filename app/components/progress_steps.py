"""Friendly 5-step progress list for the prospect. Never shows agent names or verdicts."""
import streamlit as st

STEPS = [
    "Reading your request",
    "Understanding your needs",
    "Designing on AWS",
    "Estimating cost",
    "Expert review",
]

# internal stage -> step index (0-based)
STAGE_TO_STEP = {
    "plan": 0, "intake": 0, "guardrails": 0,
    "requirements": 1, "clarify": 1,
    "architecture": 2,
    "cost": 3, "critic": 3, "offers": 3, "brief": 3,
    "review": 4, "send": 4,
}

# temporary end points while later features are being built
DEV_STOPS = {"INTAKE_DONE": (1, "intake"), "REQUIREMENTS_DONE": (2, "requirements"),
             "ARCHITECTURE_DONE": (3, "the design"),
             "COST_DONE": (3, "the cost estimate"),
             "CRITIC_APPROVED": (3, "the Critic's review"), "CRITIC_OPEN_ISSUES": (3, "the Critic's review"),
             "OFFERS_DONE": (3, "the recommendations")}


def current_step(events: list[dict], status: str) -> int:
    """-1 = not started. 5 = all done."""
    if status in ("BRIEF_SENT", "APPROVED"):
        return 5
    if status == "WAITING_FOR_REVIEW":
        return 4
    if status in DEV_STOPS:
        return DEV_STOPS[status][0]
    stages = [STAGE_TO_STEP.get(e.get("stage"), -1) for e in events]
    return max(stages) if stages else -1


def render_progress(events: list[dict], status: str) -> None:
    if status == "FAILED":
        st.error("Something went wrong on our side. We've been notified and will email you.")
        return
    step = current_step(events, status)
    if step < 0:
        st.write("⏳ Your request is in the queue — starting shortly…")
    for i, label in enumerate(STEPS):
        if i < step:
            st.markdown(f"✅ &nbsp;{label}")
        elif i == step:
            st.markdown(f"🔄 &nbsp;**{label}…**")
        else:
            st.markdown(f"<span style='opacity:0.45'>⬜ &nbsp;{label}</span>", unsafe_allow_html=True)
    if status in DEV_STOPS:
        st.caption(f"Developer note: the pipeline currently stops after {DEV_STOPS[status][1]}. "
                   "Later features continue from here.")
    if status == "WAITING_FOR_REVIEW":
        st.info("Your estimate is ready and is being checked by one of our solutions architects.")
    if status == "APPROVED":
        st.success("Your estimate has been approved by our solutions architect and will be emailed to you shortly.")
        st.caption("Developer note: sending by email arrives in Feature 10.")
