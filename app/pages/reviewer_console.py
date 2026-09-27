"""Reviewer console — lead list (Feature 1) + live agent activity log (Feature 2)."""
import streamlit as st

from components.activity_log import render_log
from components.event_feed import fetch_events
from components.intake_panel import render_intake
from components.requirements_panel import render_answers, render_requirements
from services.aws import REVIEWER_PASSWORD
from services.leads_repo import get_lead, list_leads

st.title("Reviewer console")

if not st.session_state.get("reviewer_authed"):
    pw = st.text_input("Reviewer password", type="password")
    if st.button("Sign in"):
        if REVIEWER_PASSWORD and pw == REVIEWER_PASSWORD:
            st.session_state["reviewer_authed"] = True
            st.rerun()
        else:
            st.error("Wrong password (check REVIEWER_PASSWORD in .env).")
    st.stop()

top = st.columns([4, 1])
top[0].caption("Feature 4: lead list · live activity log · intake, requirements and answers panels.")
if top[1].button("Refresh list"):
    st.rerun()

try:
    leads = list_leads()
except Exception as ex:
    st.error("Could not read the leads.")
    st.exception(ex)
    st.stop()

if not leads:
    st.info("No leads yet. Submit one from the 'Get an estimate' page.")
    st.stop()

rows = [{
    "Lead": l["lead_id"],
    "Company": l.get("company", ""),
    "Industry": l.get("industry", ""),
    "Status": l.get("status", ""),
    "Inputs": ", ".join(sorted(l.get("inputs", {}).keys())),
    "Received": l.get("created", ""),
} for l in leads]
st.dataframe(rows, width="stretch", hide_index=True)

labels = {l["lead_id"]: f"{l['lead_id']} · {l.get('company', '')} · {l.get('status', '')}" for l in leads}
selected = st.selectbox("Open a lead", list(labels), format_func=lambda k: labels[k])

left, right = st.columns([3, 2], gap="large")

with left:
    st.subheader("Lead")
    st.caption("More stage panels (design, cost, …) arrive in Features 5–9.")


@st.fragment(run_every=2)
def live_panel(lead_id: str) -> None:
    lead = get_lead(lead_id) or {}
    events = fetch_events(lead_id)
    with left:
        c = st.columns([3, 1, 1])
        c[0].metric("Status", lead.get("status", "—").replace("_", " "))
        c[1].metric("Events", len(events))
        c[2].metric("Inputs", len(lead.get("inputs", {})))
        render_intake(lead_id)
        render_requirements(lead_id)
        render_answers(lead_id, lead.get("status", ""))
    with right:
        st.subheader("Agent activity")
        with st.container(height=460, border=True):
            render_log(events)


live_panel(selected)
