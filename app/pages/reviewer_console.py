"""Reviewer console — lead list, stage panels, live activity log.

Only the small 'live' part (status + activity log) auto-refreshes. The stage panels are drawn once
and redrawn only when something changes (a stage finishes / status changes) — so the page doesn't
dim and flash every few seconds.
"""
import streamlit as st

from components.activity_log import render_log
from components.brief_panel import render_brief
from components.cost_panel import render_cost
from components.critic_panel import render_critic
from components.offers_panel import rating_badge, render_offers
from components.design_panel import render_design
from components.event_feed import fetch_events
from components.intake_panel import render_intake
from components.requirements_panel import render_answers, render_requirements
from services.aws import REVIEWER_PASSWORD
from services.leads_repo import get_lead, list_leads

REFRESH_SECONDS = 3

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

top = st.columns([3, 1, 1])
top[0].caption("Feature 9: leads sorted by score · live activity log · 8 stage panels · reviewer actions.")
live = top[1].toggle("Live updates", value=True, help=f"Refresh status and activity every {REFRESH_SECONDS} s")
if top[2].button("Refresh all"):
    st.cache_data.clear()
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

# Most promising prospects first: by lead score (unscored leads last), then newest
leads = sorted(leads, key=lambda l: l.get("created", ""), reverse=True)            # newest first…
leads = sorted(leads, key=lambda l: (l.get("lead_score") is None, -(l.get("lead_score") or 0)))  # …then by score (stable)
leads = sorted(leads, key=lambda l: l.get("status") != "WAITING_FOR_REVIEW")                  # …waiting for review on top
rows = [{
    "Lead": l["lead_id"],
    "Score": rating_badge(l.get("lead_rating"), l.get("lead_score")),
    "Company": l.get("company", ""),
    "Industry": l.get("industry", ""),
    "Status": l.get("status", ""),
    "Inputs": ", ".join(sorted(l.get("inputs", {}).keys())),
    "Received": l.get("created", ""),
} for l in leads]
st.dataframe(rows, width="stretch", hide_index=True, height=min(38 * (len(rows) + 1) + 2, 260))

# Stable dropdown: labels never include the (changing) status, and the choice is remembered
# in session_state and the page address (?lead=...), so live status changes can't reset it.
ids = [l["lead_id"] for l in leads]
companies = {l["lead_id"]: l.get("company", "") for l in leads}
if st.session_state.get("selected_lead") not in ids:
    wanted = st.query_params.get("lead")
    st.session_state["selected_lead"] = wanted if wanted in ids else ids[0]
selected = st.selectbox("Open a lead", ids, key="selected_lead", format_func=lambda k: f"{k} · {companies.get(k, '')}")
if st.query_params.get("lead") != selected:
    st.query_params["lead"] = selected

left, right = st.columns([3, 2], gap="large")

# ---- stage panels: drawn once per page run (not every few seconds) ----
lead = get_lead(selected) or {}
with left:
    st.subheader("Lead")
    for panel, args in ((render_intake, ()), (render_requirements, ()), (render_answers, (lead.get("status", ""),)),
                        (render_design, ()), (render_cost, ()), (render_critic, ()), (render_offers, ()),
                        (render_brief, (lead.get("status", ""),))):
        try:
            panel(selected, *args)
        except Exception as ex:  # noqa: BLE001  one broken file must not break the whole console
            st.error(f"Could not show {panel.__name__.replace('render_', '')} panel: {type(ex).__name__}: {ex}")


# ---- live part: status + activity log only ----
def live_panel() -> None:
    lead_id = st.session_state.get("selected_lead")  # always the CURRENT choice, never a stale argument
    if not lead_id:
        return
    current = get_lead(lead_id) or {}
    events = fetch_events(lead_id)
    status = current.get("status", "—")

    # If the status changed or a stage saved a new file, redraw the whole page once so panels update.
    key = f"seen_{lead_id}"
    marker = (status, sum(1 for e in events if e.get("artifact")))
    if st.session_state.get(key) not in (None, marker):
        st.session_state[key] = marker
        st.cache_data.clear()
        st.rerun(scope="app")
    st.session_state[key] = marker

    c = st.columns([3, 1])
    c[0].metric("Status", status.replace("_", " "))
    c[1].metric("Events", len(events))
    st.subheader("Agent activity")
    with st.container(height=520, border=True):
        render_log(events)


with right:
    if live:
        st.fragment(run_every=REFRESH_SECONDS)(live_panel)()
    else:
        live_panel()
        st.caption("Live updates are off — click 'Refresh all' to update.")
