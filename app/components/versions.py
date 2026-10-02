"""Design/cost versions (v1, v2 …): list them, pick one, and summarise what changed between two versions."""
import re

import streamlit as st

from components.text import md
from services import artifacts
from services.aws import OUTPUTS_BUCKET


@st.cache_data(ttl=5, show_spinner=False)
def load_json(key: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, key)


@st.cache_data(ttl=5, show_spinner=False)
def list_versions(lead_id: str, prefix: str) -> list[int]:
    keys = artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/{prefix}_v")
    return sorted(int(m.group(1)) for k in keys if (m := re.search(rf"{prefix}_v(\d+)\.json$", k)))


@st.cache_data(ttl=5, show_spinner=False)
def reviews_by_version(lead_id: str) -> dict[int, dict]:
    """design version -> the LAST Critic review of that version."""
    out = {}
    for k in sorted(artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/critic_r"),
                    key=lambda k: int(re.search(r"critic_r(\d+)", k).group(1)) if re.search(r"critic_r(\d+)", k) else 0):
        r = artifacts.get_json(OUTPUTS_BUCKET, k)
        if r and r.get("design_version") is not None:
            out[int(r["design_version"])] = r
    return out


def in_use_version(lead_id: str) -> int | None:
    a = load_json(f"{lead_id}/architecture.json")
    return int(a["version"]) if a and a.get("version") is not None else None


def pick(lead_id: str, versions: list[int], in_use: int | None, panel: str) -> int:
    """Segmented control 'v1 · v2 (in use)'. Defaults to the version in use."""
    if len(versions) <= 1:
        return versions[0] if versions else (in_use or 1)
    default = in_use if in_use in versions else versions[-1]
    choice = st.segmented_control(
        "Version", versions, default=default, key=f"ver_{panel}_{lead_id}",
        format_func=lambda v: f"v{v} · in use" if v == in_use else f"v{v}", label_visibility="collapsed")
    return choice if choice is not None else default


def verdict_text(review: dict | None) -> str:
    if not review:
        return "not reviewed"
    c = review.get("counts", {})
    return f"{review['verdict']} ({c.get('blocker', 0)} blocker · {c.get('major', 0)} major · {c.get('minor', 0)} minor)"


def what_changed(lead_id: str, old: int, new: int) -> list[str]:
    """Plain-language differences between design vOld and vNew (components, region, BOM, cost, Critic)."""
    a0, a1 = load_json(f"{lead_id}/architecture_v{old}.json") or {}, load_json(f"{lead_id}/architecture_v{new}.json") or {}
    c0, c1 = load_json(f"{lead_id}/cost_v{old}.json") or {}, load_json(f"{lead_id}/cost_v{new}.json") or {}
    revs = reviews_by_version(lead_id)
    lines = []
    name = lambda c: f"{c.get('name', '')} ({c.get('aws_service', '')})"  # noqa: E731
    n0, n1 = {name(c) for c in a0.get("components", [])}, {name(c) for c in a1.get("components", [])}
    added, removed = sorted(n1 - n0), sorted(n0 - n1)
    if added:
        lines.append("**Added:** " + " · ".join(added))
    if removed:
        lines.append("**Removed:** " + " · ".join(removed))
    if not added and not removed:
        lines.append("**Components:** same set")
    if a0.get("region") != a1.get("region"):
        lines.append(f"**Region:** {a0.get('region')} → {a1.get('region')}")
    b0, b1 = len(a0.get("bill_of_materials", [])), len(a1.get("bill_of_materials", []))
    if b0 != b1:
        lines.append(f"**Billable lines:** {b0} → {b1}")
    h0, h1 = (c0.get("totals") or {}).get("high"), (c1.get("totals") or {}).get("high")
    if h0 is not None and h1 is not None:
        d = h1 - h0
        lines.append(f"**Cost (high / month):** ${h0:,.0f} → ${h1:,.0f} ({'+' if d >= 0 else '−'}${abs(d):,.0f})")
    lines.append(f"**Critic:** v{old} {verdict_text(revs.get(old))} → v{new} {verdict_text(revs.get(new))}")
    return [md(x) for x in lines]


def banner(lead_id: str, shown: int, in_use: int | None) -> None:
    """Explains which version is in use, and warns when looking at another one."""
    a = load_json(f"{lead_id}/architecture.json") or {}
    reason = (a.get("in_use") or {}).get("reason")
    if in_use is not None and shown != in_use:
        st.info(f"You're viewing **v{shown}**. The offers and brief use **v{in_use}**.")
    elif reason and in_use is not None and in_use != max(list_versions(lead_id, "architecture") or [in_use]):
        st.warning(md(f"**v{in_use} is in use** — {reason}."))
    elif reason:
        st.caption(md(f"v{in_use} in use — {reason}."))
