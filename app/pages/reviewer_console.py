"""Reviewer console — Feature 1: password + basic lead list."""
import streamlit as st

from services.aws import REVIEWER_PASSWORD
from services.leads_repo import list_leads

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
top[0].caption("Feature 1: lead list only. Stage panels, activity log and actions come in later features.")
if top[1].button("Refresh"):
    st.rerun()

try:
    leads = list_leads()
except Exception as ex:
    st.error("Could not read the leads table.")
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
