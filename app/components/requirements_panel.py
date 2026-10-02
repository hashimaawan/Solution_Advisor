"""Console stage panels 2 (Requirements) and 3 (Prospect answers)."""
import streamlit as st

from components.ui import section

from services import artifacts
from components.text import md
from services.aws import OUTPUTS_BUCKET


@st.cache_data(ttl=5, show_spinner=False)
def _load(lead_id: str, name: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, f"{lead_id}/{name}")


def render_requirements(lead_id: str) -> None:
    final = _load(lead_id, "requirements_final.json")
    data = final or _load(lead_id, "requirements.json")
    with section("2 · Requirements", expanded=data is not None and final is None):
        if data is None:
            st.caption("Not analysed yet.")
            return
        st.markdown(md(data.get("summary", "")))
        u = data.get("usage", {})
        st.caption(f"{u.get('model_id', 'Claude Haiku 4.5')} · {u.get('inputTokens', 0)} input / {u.get('outputTokens', 0)} output tokens")
        st.markdown("**Requirements** (what it must do)")
        st.dataframe([{"ID": r["id"], "Requirement": r["text"], "Source": r["source"]} for r in data.get("requirements", [])],
                     hide_index=True, width="stretch")
        st.markdown("**Constraints** (limits it must respect)")
        st.dataframe([{"ID": c["id"], "Constraint": c["text"], "Severity": c["severity"], "Source": c["source"]}
                      for c in data.get("constraints", [])], hide_index=True, width="stretch")
        for k in data.get("conflicts", []):
            res = f" → **resolved: {md(k['resolution'])}**" if k.get("resolution") else ""
            st.warning(f"**{k['id']} (affects {k['ref']})** — {md(k['summary'])}  \n"
                       f"{md(k['source_a'])}  vs  {md(k['source_b'])}{res}")
        if data.get("unknowns"):
            st.markdown("**Unknowns**")
            for x in data["unknowns"]:
                ans = f" → **{md(x['answer'])}**" if x.get("answer") else ""
                st.markdown(f"- **{x['id']}** {md(x['text'])} — *{md(x['why'])}*{ans}")


def render_answers(lead_id: str, status: str) -> None:
    reqs = _load(lead_id, "requirements.json")
    final = _load(lead_id, "requirements_final.json")
    with section("3 · Prospect answers", expanded=status == "WAITING_FOR_PROSPECT" or final is not None):
        if reqs is None:
            st.caption("No questions yet.")
            return
        qs = reqs.get("questions_for_prospect", [])
        if not qs:
            st.caption("No questions were needed.")
            return
        answered = {a["id"]: a["answer"] for a in (final or {}).get("prospect_answers", [])}
        if not answered:
            st.info("⏸ Waiting for the prospect to answer.")
        st.dataframe([{"Question": q["text"], "Options": " / ".join(q["options"]), "Answer": answered.get(q["id"], "—")}
                      for q in qs], hide_index=True, width="stretch")
