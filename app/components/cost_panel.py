"""Console stage panel 5 — Cost (reads outputs/<lead_id>/cost.json)."""
import streamlit as st

from components.ui import section

from components.text import md
from components import versions as V
from services import artifacts
from services.aws import OUTPUTS_BUCKET


@st.cache_data(ttl=5, show_spinner=False)
def _load(lead_id: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, f"{lead_id}/cost.json")


def _usd(x) -> str:
    return "—" if x is None else f"${x:,.2f}"


def render_cost(lead_id: str) -> None:
    c = _load(lead_id)
    with section("5 · Cost", expanded=c is not None):
        if c is None:
            st.caption("Not priced yet.")
            return
        in_use = V.in_use_version(lead_id) or c.get("architecture_version")
        vers = V.list_versions(lead_id, "cost") or [c.get("architecture_version")]
        shown = V.pick(lead_id, vers, in_use, "cost")
        if shown != c.get("architecture_version"):
            c = V.load_json(f"{lead_id}/cost_v{shown}.json") or c
        if in_use is not None and shown != in_use:
            st.info(f"You're viewing the cost of **v{shown}**. The brief uses **v{in_use}**.")
        t, budget = c["totals"], c.get("budget_usd")
        m = st.columns(4)
        m[0].metric("Low / month", _usd(t["low"]))
        m[1].metric("Expected / month", _usd(t["expected"]))
        m[2].metric("High / month", _usd(t["high"]))
        m[3].metric("Budget", _usd(budget),
                    delta=None if budget is None else (f"{_usd(budget - t['high'])} headroom" if c["within_budget"]
                                                       else f"{_usd(t['high'] - budget)} over"),
                    delta_color="normal" if c.get("within_budget") in (True, None) else "inverse")
        u = c.get("usage", {})
        st.caption(f"Design v{c.get('architecture_version')} · region **{c.get('region')}** · budget source: "
                   f"{md(c.get('budget_source', ''))} · {u.get('model_id', '')} · {len(c.get('searches', []))} price searches")
        if c.get("within_budget") is False:
            st.error("Even the high estimate is over the budget. The Critic (Feature 7) will send the design back.")
        if not c.get("complete"):
            st.warning(f"{len(c['unpriced'])} line(s) could not be priced — the total is incomplete.")
        for w in c.get("warnings", []):
            st.warning(md(w))

        rows = [{"#": x["line"], "Service": x["aws_service"], "Item": x["item"],
                 "Qty (expected)": f"{x['qty']['expected']:,.0f} {x['unit']}",
                 "Unit price": f"${x['unit_price_usd']:g} per {x['price_unit']}",
                 "Low": x["cost"]["low"], "Expected": x["cost"]["expected"], "High": x["cost"]["high"],
                 "Source": ("🟢 " if "Price List" in (x.get("price_source") or "") else "🟡 ") + (x.get("price_source") or "")}
                for x in c["lines"]]
        rows += [{"#": x["line"], "Service": x["aws_service"], "Item": x["item"],
                  "Qty (expected)": f"{x.get('qty', {}).get('expected', 0):,.0f} {x['unit']}", "Unit price": "—",
                  "Low": None, "Expected": None, "High": None, "Source": "🔴 unpriced: " + x["reason"]}
                 for x in c["unpriced"]]
        st.dataframe(sorted(rows, key=lambda r: r["#"]), hide_index=True, width="stretch",
                     column_config={k: st.column_config.NumberColumn(k, format="$%.2f") for k in ("Low", "Expected", "High")})

        by_service = {}
        for x in c["lines"]:
            by_service[x["aws_service"]] = by_service.get(x["aws_service"], 0) + x["cost"]["expected"]
        if by_service:
            st.markdown("**Expected monthly cost by service**")
            st.bar_chart({"USD / month": dict(sorted(by_service.items(), key=lambda kv: -kv[1]))}, horizontal=True)
        with st.popover("Why each price was chosen"):
            for x in c["lines"]:
                st.markdown(f"**{x['line']}. {md(x['item'])}** → [{x['price_id']}] {md(x['price_description'])}  \n"
                            f"÷ {x['units_per_price_unit']:g} · {md(x['note'])}")
