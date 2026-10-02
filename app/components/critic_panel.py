"""Console stage panel 6 — Critic (reads critic_r*.json, cost_v*.json)."""
import streamlit as st

from components.ui import section

from components.text import md
from services import artifacts
from services.aws import OUTPUTS_BUCKET

SEV = {"blocker": "🟥 blocker", "major": "🟧 major", "minor": "🟨 minor"}
BY = {"critic": "🧠 Critic", "rule": "⚙️ rule"}


@st.cache_data(ttl=5, show_spinner=False)
def _rounds(lead_id: str) -> list[dict]:
    keys = sorted(k for k in artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/critic_r") if k.endswith(".json"))
    rounds = [artifacts.get_json(OUTPUTS_BUCKET, k) for k in keys]
    return sorted([r for r in rounds if r], key=lambda r: r.get("round", 0))


def render_critic(lead_id: str) -> None:
    rounds = _rounds(lead_id)
    with section("6 · Critic", expanded=bool(rounds)):
        if not rounds:
            st.caption("Not reviewed yet.")
            return
        st.markdown("**Rounds**")
        st.dataframe([{"Review": r["round"], "Design": f"v{r.get('design_version')}",
                       "High / month": r.get("cost_totals", {}).get("high"), "Budget": r.get("budget_usd"),
                       "Verdict": ("✅ " if r["verdict"] == "APPROVE" else "↩️ ") + r["verdict"],
                       "Blocker": r["counts"]["blocker"], "Major": r["counts"]["major"], "Minor": r["counts"]["minor"]}
                      for r in rounds], hide_index=True, width="stretch",
                     column_config={"High / month": st.column_config.NumberColumn(format="$%.2f"),
                                    "Budget": st.column_config.NumberColumn(format="$%.0f")})
        tabs = st.tabs([f"Review {r['round']} · {r['verdict']}" for r in rounds])
        for tab, r in zip(tabs, rounds):
            with tab:
                u = r.get("usage", {})
                st.caption(f"Design v{r.get('design_version')} · {u.get('model_id', '')} · "
                           f"{u.get('inputTokens', 0)} input / {u.get('outputTokens', 0)} output tokens")
                (st.success if r["verdict"] == "APPROVE" else st.warning)(md(r.get("summary", "")))
                if r["findings"]:
                    st.dataframe([{"ID": f["id"], "Severity": SEV[f["severity"]], "By": BY.get(f.get("by"), ""),
                                   "About": f["ref"], "Issue": f["issue"], "Fix": f["fix"]} for f in r["findings"]],
                                 hide_index=True, width="stretch")
                else:
                    st.caption("No findings.")
                if r.get("satisfied"):
                    st.caption("Satisfied: " + ", ".join(r["satisfied"]))
                if r.get("risks"):
                    st.markdown("**Risks for the human reviewer**")
                    for x in r["risks"]:
                        st.markdown(f"- {md(x)}")
