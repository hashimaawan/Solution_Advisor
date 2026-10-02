"""Console stage panel 7 — Offerings & lead score (reads outputs/<lead_id>/offers.json)."""
import streamlit as st

from components.ui import section

from components.text import md
from services import artifacts
from services.aws import OUTPUTS_BUCKET

RATING = {"HOT": "🔴 HOT", "WARM": "🟠 WARM", "COLD": "⚪ COLD"}
DECISION = {"recommend": "✅ recommend", "not_yet": "⏸ not yet", "no": "✗ no"}


def rating_badge(rating: str | None, score=None) -> str:
    if not rating:
        return "—"
    return f"{RATING.get(rating, rating)} {score if score is not None else ''}".strip()


@st.cache_data(ttl=5, show_spinner=False)
def _load(lead_id: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, f"{lead_id}/offers.json")


def render_offers(lead_id: str) -> None:
    o = _load(lead_id)
    with section("7 · Offerings & lead score", expanded=o is not None):
        if o is None:
            st.caption("Not matched yet.")
            return
        ls = o["lead_score"]
        c = st.columns([1, 3])
        c[0].metric("Lead", rating_badge(ls["rating"]), f"{ls['total']}/100", delta_color="off")
        with c[1]:
            st.markdown("**Recommended next steps**")
            for r in o.get("recommended_offerings", []):
                st.markdown(f"{r['rank']}. **{md(r['offering'])}** — {md(r['why'])}")
            if o.get("held_back"):
                for h in o["held_back"]:
                    st.caption(f"Held back by reviewer: {h['id']} — {md(h.get('reason', ''))}")
            if o.get("next_step"):
                st.caption(f"Next step: {md(o['next_step'])}")

        u = o.get("usage", {})
        st.caption(f"Design v{o.get('design_version')} · after Critic status {o.get('critic_status')} · "
                   f"{u.get('model_id', '')} · {u.get('inputTokens', 0)} input / {u.get('outputTokens', 0)} output tokens")

        st.markdown("**Lead score** (each 0–25; code adds up; 75+ HOT · 50–74 WARM · below 50 COLD)")
        reasons = ls.get("reasons", []) + [""] * 4
        st.dataframe([{"Criterion": name, "Score": ls[key], "Reason": reasons[i]}
                      for i, (name, key) in enumerate((("Budget clarity", "budget"), ("Timeline", "timeline"),
                                                       ("Use-case clarity", "use_case"), ("Role / authority", "authority")))],
                     hide_index=True, width="stretch")

        st.markdown("**All offerings** (each criterion 0–5; 12+ of 20 = recommended)")
        st.dataframe([{"Offering": f"{x['id']} {x['offering']}", "Decision": DECISION.get(x["decision"], x["decision"]),
                       "Total /20": x["total"], "Problem": x["problem"], "Readiness": x["readiness"],
                       "Budget": x["budget"], "Timeline": x["timeline"], "Why": x["why"]}
                      for x in o["offering_scores"]], hide_index=True, width="stretch")
