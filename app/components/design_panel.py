"""Console stage panel 4 — Design (reads outputs/<lead_id>/architecture.json)."""
import streamlit as st

from components.mermaid_view import render_mermaid
from components.text import md
from services import artifacts
from services.aws import OUTPUTS_BUCKET

BADGE = {"strong": "🟢 strong", "partial": "🟡 partial", "none": "🔴 none — verify", "n/a": "⚪ n/a"}


@st.cache_data(ttl=5, show_spinner=False)
def _load(lead_id: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, f"{lead_id}/architecture.json")


def render_design(lead_id: str) -> None:
    a = _load(lead_id)
    with st.expander("4 · Design", expanded=a is not None):
        if a is None:
            st.caption("Not designed yet.")
            return
        u = a.get("usage", {})
        g = [d.get("grounding") for d in a.get("decisions", [])]
        c = st.columns(4)
        c[0].metric("Version", f"v{a.get('version', 1)}")
        c[1].metric("Components", len(a["components"]))
        c[2].metric("KB searches", len(a.get("searches", [])))
        c[3].metric("Grounding", f"{g.count('strong')}🟢 {g.count('partial')}🟡 {g.count('none')}🔴")
        st.caption(f"Region: **{a.get('region', '?')}** · {u.get('model_id', 'Claude Sonnet')} · {u.get('inputTokens', 0)} input / "
                   f"{u.get('outputTokens', 0)} output tokens")
        st.markdown(md(a.get("summary", "")))
        for w in a.get("warnings", []):
            st.warning(md(w))

        tabs = st.tabs(["Diagram", "Decisions", "Components", "Assumptions", "Bill of materials", "Risks"])
        with tabs[0]:
            render_mermaid(a.get("mermaid", ""))
            with st.popover("Mermaid source"):
                st.code(a.get("mermaid", ""), language="text")
        with tabs[1]:
            st.dataframe([{"Ref": d["ref"], "Type": d["type"], "Grounding": BADGE.get(d.get("grounding"), ""),
                           "Decision": d["decision"], "Evidence": ", ".join(d.get("evidence_ids", []))}
                          for d in a["decisions"]], hide_index=True, width="stretch")
            st.markdown("**Evidence behind each decision**")
            for d in a["decisions"]:
                if d.get("evidence"):
                    with st.popover(f"{d['ref']} · {BADGE.get(d['grounding'], '')}"):
                        st.markdown(f"**Q:** {md(d.get('design_question', ''))}")
                        for e in d["evidence"]:
                            st.markdown(f"**[{e['id']}]** `{e['file']}` · score {e['score']:.2f} · query *{md(e['query'])}*")
                            st.caption(md(e["text"][:700]))
        with tabs[2]:
            st.dataframe([{"Component": x["name"], "AWS service": x["aws_service"], "Purpose": x["purpose"],
                           "Serves": ", ".join(x["serves"])} for x in a["components"]], hide_index=True, width="stretch")
        with tabs[3]:
            st.dataframe([{"ID": x["id"], "Assumption": x["text"], "Low": x["low"], "Expected": x["expected"],
                           "High": x["high"], "Unit": x["unit"], "Basis": x["basis"], "Source": x["source"]}
                          for x in a["sizing_assumptions"]], hide_index=True, width="stretch")
        with tabs[4]:
            st.caption("Quantities are formulas over the assumptions. Feature 6 prices each line.")
            st.dataframe([{"#": x["line"], "AWS service": x["aws_service"], "Billable item": x["item"],
                           "Unit": x["unit"], "Quantity formula": x["qty_formula"], "Component": x["component"]}
                          for x in a["bill_of_materials"]], hide_index=True, width="stretch")
        with tabs[5]:
            for r in a.get("risks", []):
                st.markdown(f"- {md(r)}")
