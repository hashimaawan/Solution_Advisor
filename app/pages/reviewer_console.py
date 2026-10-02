"""Reviewer console — KPIs, lead list, a lead's stage tabs, and a live activity timeline.

Only the small live part (status + activity) auto-refreshes; the tabs are redrawn only when something changes.
"""
import pandas as pd
import streamlit as st

from components import ui
from components.activity_log import render_log
from components.brief_panel import render_brief
from components.cost_panel import render_cost
from components.critic_panel import render_critic
from components.design_panel import render_design
from components.event_feed import fetch_events
from components.intake_panel import render_intake
from components.offers_panel import render_offers
from components.pipeline_view import render_pipeline
from components.requirements_panel import render_answers, render_requirements
from services import artifacts
from services.aws import BACKEND_MODE, OUTPUTS_BUCKET, REVIEWER_PASSWORD
from services.leads_repo import get_lead, list_leads

REFRESH_SECONDS = 3

# ---------------- sign in ----------------
if not st.session_state.get("reviewer_authed"):
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        ui.hero("Reviewer console", "Sign in to review estimates before they reach prospects.")
        with st.container(border=True):
            pw = st.text_input("Reviewer password", type="password")
            if st.button("Sign in", type="primary", width="stretch"):
                if REVIEWER_PASSWORD and pw == REVIEWER_PASSWORD:
                    st.session_state["reviewer_authed"] = True
                    st.rerun()
                else:
                    st.error("Wrong password (check REVIEWER_PASSWORD in .env).")
    st.stop()

# ---------------- header + KPIs ----------------
head, ctl1, ctl2 = st.columns([6, 1.4, 1.2], vertical_alignment="bottom")
with head:
    st.markdown("## Reviewer console")
    where = "AgentCore Runtime" if BACKEND_MODE == "agentcore" else "this laptop (local)"
    st.caption(f"Agents run on **{where}**")
live = ctl1.toggle("Live updates", value=True, help=f"Refresh status and activity every {REFRESH_SECONDS} s")
if ctl2.button("↻ Refresh", width="stretch"):
    st.cache_data.clear()
    st.rerun()

try:
    leads = list_leads()
except Exception as ex:  # noqa: BLE001
    st.error("Could not read the leads.")
    st.exception(ex)
    st.stop()

k = st.columns(4)
k[0].metric("Leads", len(leads))
k[1].metric("Waiting for review", sum(l.get("status") == "WAITING_FOR_REVIEW" for l in leads))
k[2].metric("Hot leads", sum(l.get("lead_rating") == "HOT" for l in leads))
k[3].metric("Estimates sent", sum(l.get("status") == "BRIEF_SENT" for l in leads))

if not leads:
    st.info("No leads yet. Submit one from the 'Get an estimate' page.")
    st.stop()

# Waiting for review first, then by lead score, then newest
leads = sorted(leads, key=lambda l: l.get("created", ""), reverse=True)
leads = sorted(leads, key=lambda l: (l.get("lead_score") is None, -(l.get("lead_score") or 0)))
leads = sorted(leads, key=lambda l: l.get("status") != "WAITING_FOR_REVIEW")

RATING = {"HOT": "Hot", "WARM": "Warm", "COLD": "Cold"}
with st.container(border=True):
    st.markdown("**Leads**")
    table = pd.DataFrame([{
        "Lead": l["lead_id"], "Company": l.get("company", ""), "Industry": l.get("industry", ""),
        "Rating": f"{RATING.get(l.get('lead_rating'), '—')} {l.get('lead_score', '') if l.get('lead_score') is not None else ''}".strip(),
        "Status": l.get("status", "").replace("_", " ").capitalize(), "Received": l.get("created", "")[:16].replace("T", " "),
    } for l in leads])
    styled = (table.style.map(ui.status_cell, subset=["Status"]).map(ui.rating_cell, subset=["Rating"])
              .map(lambda _: "color:#0F766E;font-weight:600", subset=["Lead"]))
    st.dataframe(styled, width="stretch", hide_index=True, height=min(36 * (len(leads) + 1) + 4, 290))

# Stable selection (never reset by live status changes), remembered in the address bar
ids = [l["lead_id"] for l in leads]
companies = {l["lead_id"]: l.get("company", "") for l in leads}
if st.session_state.get("selected_lead") not in ids:
    wanted = st.query_params.get("lead")
    st.session_state["selected_lead"] = wanted if wanted in ids else ids[0]
selected = st.selectbox("Open a lead", ids, key="selected_lead", format_func=lambda x: f"{x} · {companies.get(x, '')}")
if st.query_params.get("lead") != selected:
    st.query_params["lead"] = selected

# ---------------- live pipeline diagram (which agent is working now) ----------------
def live_pipeline() -> None:
    lead_id = st.session_state.get("selected_lead")
    if lead_id:
        render_pipeline(fetch_events(lead_id), (get_lead(lead_id) or {}).get("status", ""))


if live:
    st.fragment(run_every=REFRESH_SECONDS)(live_pipeline)()
else:
    live_pipeline()

left, right = st.columns([3, 2], gap="large")
lead = get_lead(selected) or {}
status = lead.get("status", "")

# ---------------- selected lead: header card + tabs ----------------
with left:
    st.markdown(
        f'<div class="sa-leadhead"><div class="t">{ui.esc(lead.get("company", selected))} '
        f'{ui.rating_pill(lead.get("lead_rating"), lead.get("lead_score"))} {ui.status_pill(status)}</div>'
        f'<div class="s">{ui.esc(selected)} · {ui.esc(lead.get("industry", ""))} · {ui.esc(lead.get("country", ""))} · '
        f'contact role: {ui.esc(lead.get("role", "—"))} · received {ui.esc(lead.get("created", "")[:16].replace("T", " "))}</div></div>',
        unsafe_allow_html=True)

    have = {k.rsplit("/", 1)[1] for k in artifacts.list_keys(OUTPUTS_BUCKET, f"{selected}/")}
    stages = [
        ("Intake", "intake.json", render_intake, ()),
        ("Requirements", "requirements.json", None, ()),
        ("Design", "architecture.json", render_design, ()),
        ("Cost", "cost.json", render_cost, ()),
        ("Critic", "critic.json", render_critic, ()),
        ("Offers", "offers.json", render_offers, ()),
        ("Brief & review", "solution-brief.md", render_brief, (status,)),
    ]
    labels = [f"{name}{'' if f in have else ' ·  pending'}" for name, f, _, _ in stages]
    ui.TABS_MODE["on"] = True
    try:
        tabs = st.tabs(labels)
        for tab, (name, _, panel, args) in zip(tabs, stages):
            with tab:
                try:
                    if name == "Requirements":
                        render_requirements(selected)
                        st.markdown("##### Prospect answers")
                        render_answers(selected, status)
                    else:
                        panel(selected, *args)
                except Exception as ex:  # noqa: BLE001  one broken file must not break the console
                    st.error(f"Could not show {name}: {type(ex).__name__}: {ex}")
    finally:
        ui.TABS_MODE["on"] = False


# ---------------- live part: status + activity timeline ----------------
def live_panel() -> None:
    lead_id = st.session_state.get("selected_lead")
    if not lead_id:
        return
    current = get_lead(lead_id) or {}
    events = fetch_events(lead_id)
    cur_status = current.get("status", "—")
    key = f"seen_{lead_id}"
    marker = (cur_status, sum(1 for e in events if e.get("artifact")))
    if st.session_state.get(key) not in (None, marker):   # a stage finished: redraw the tabs once
        st.session_state[key] = marker
        st.cache_data.clear()
        st.rerun(scope="app")
    st.session_state[key] = marker
    with st.container(border=True):
        c = st.columns([3, 1], vertical_alignment="center")
        c[0].markdown(f"**Activity** &nbsp; {ui.status_pill(cur_status)}", unsafe_allow_html=True)
        c[1].caption(f"{len(events)} events")
        with st.container(height=560, border=False):
            render_log(events)


with right:
    if live:
        st.fragment(run_every=REFRESH_SECONDS)(live_panel)()
    else:
        live_panel()
        st.caption("Live updates are off — click ↻ Refresh to update.")
