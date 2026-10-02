"""Console stage panel 8 — Brief & review: preview, downloads, audit trail and the reviewer's actions."""
import re

import streamlit as st

from components.ui import section

from backend.runner import load, load_text, review_decision
from services import runtime_client
from components.mermaid_view import render_mermaid
from components.text import md
from services import artifacts
from services.aws import OUTPUTS_BUCKET
from services.leads_repo import get_lead, update_status

MERMAID = re.compile(r"```mermaid\s*\n(.*?)```", re.S)


def preview(markdown: str) -> None:
    """Markdown with the Mermaid block drawn as a diagram (and $ signs escaped). Headings shown two sizes smaller."""
    markdown = re.sub(r"^(#{1,3}) ", lambda m: "#" * (len(m.group(1)) + 2) + " ", markdown, flags=re.M)
    pos = 0
    for m in MERMAID.finditer(markdown):
        st.markdown(md(markdown[pos:m.start()]))
        render_mermaid(m.group(1), height=420)
        pos = m.end()
    st.markdown(md(markdown[pos:]))


@st.dialog("Edit the brief", width="large")
def edit_dialog(lead_id: str, current: str, reviewer: str) -> None:
    st.caption("Edit the Markdown directly. No agents re-run; the edit is recorded in the audit trail.")
    text = st.text_area("Brief (Markdown)", current, height=420)
    if st.button("Save edit", type="primary"):
        review_decision(lead_id, "edit", reviewer, edited_md=text)
        st.cache_data.clear()
        st.rerun()


def render_brief(lead_id: str, status: str) -> None:
    brief = load_text(lead_id, "solution-brief.md")
    with section("8 · Brief & review", expanded=brief is not None):
        if brief is None:
            st.caption("No brief yet.")
            return
        versions = sorted(int(k.rsplit("_v", 1)[1].split(".")[0]) for k in
                          artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/brief_v") if k.endswith(".json"))
        latest = load(lead_id, f"brief_v{versions[-1]}.json") if versions else None
        if latest:
            st.caption(f"Brief v{latest['version']} · {latest.get('source', '')}")

        tabs = st.tabs(["Preview (what the prospect will see)", "Downloads", "Audit trail"])
        with tabs[0]:
            with st.container(border=True):
                preview(brief)
        with tabs[1]:
            for name, label, mime in (("solution-brief.md", "Solution brief (Markdown)", "text/markdown"),
                                      ("lead-summary.md", "Lead summary for sales (Markdown)", "text/markdown"),
                                      ("cost-range.csv", "Cost lines (CSV)", "text/csv"),
                                      ("architecture.mmd", "Architecture diagram (Mermaid)", "text/plain")):
                content = load_text(lead_id, name)
                if content:
                    st.download_button(label, content, file_name=f"{lead_id}-{name}", mime=mime, key=f"dl_{lead_id}_{name}")
            summary = load_text(lead_id, "lead-summary.md")
            if summary:
                with st.popover("Lead summary"):
                    st.markdown(md(summary))
        with tabs[2]:
            trail = (load(lead_id, "audit.json") or {}).get("entries", [])
            if trail:
                st.dataframe([{"When": e["at"], "Step": e["step"], "By": e["by"], "Action": e["action"],
                               "Details": str(e.get("details", ""))} for e in trail], hide_index=True, width="stretch")
            else:
                st.caption("No human actions yet.")

        st.divider()
        if status in ("BRIEF_SENT", "SEND_FAILED", "APPROVED"):
            lead = get_lead(lead_id) or {}
            if status == "BRIEF_SENT":
                st.success(f"✉️ Emailed on {lead.get('sent_at', '?')} · SES message {lead.get('ses_message_id', '?')}")
            elif status == "SEND_FAILED":
                st.error("Approved, but the email could not be sent — see the red line in the activity log.")
            else:
                st.info("Approved, not emailed yet.")
            label = {"BRIEF_SENT": "🔁 Resend email", "SEND_FAILED": "🔁 Retry send", "APPROVED": "📧 Send email"}[status]
            if st.button(label, key=f"resend_{lead_id}"):
                review_decision(lead_id, "resend", st.session_state.get("reviewer_name", "reviewer"))
                st.cache_data.clear()
                st.rerun()
            return
        if status != "WAITING_FOR_REVIEW":
            st.caption(f"Reviewer actions are available when the status is WAITING FOR REVIEW (now: {status.replace('_', ' ')}).")
            return

        st.markdown("**Your review**")
        reviewer = st.text_input("Reviewer", value=st.session_state.get("reviewer_name", "reviewer@provider.example"),
                                 key="reviewer_name")
        a, b, c = st.columns(3)
        if a.button("✅ Approve & send", type="primary", width="stretch", key=f"approve_{lead_id}"):
            with st.spinner("Approving and emailing the brief…"):
                review_decision(lead_id, "approve", reviewer)
            st.cache_data.clear()
            st.rerun()
        if b.button("✏️ Edit", width="stretch", key=f"edit_{lead_id}"):
            edit_dialog(lead_id, brief, reviewer)
        with c.popover("↩️ Request changes", width="stretch"):
            fb = st.text_area("What should change?", key=f"fb_{lead_id}",
                              placeholder="e.g. Don't recommend the Production Build yet, and mention that Urdu quality "
                                          "will be tested in the proof of concept.")
            if st.button("Send to the agents", key=f"send_{lead_id}"):
                if len(fb.strip()) < 10:
                    st.error("Please describe the change (at least 10 characters).")
                else:
                    update_status(lead_id, "PROCESSING")  # stops a second click while agents work
                    runtime_client.request_changes(lead_id, reviewer, fb.strip())
                    st.cache_data.clear()
                    st.rerun()
