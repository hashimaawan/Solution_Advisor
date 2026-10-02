"""Activity timeline for the reviewer console."""
import streamlit as st

from components.ui import esc

from datetime import datetime

DOT = {"info": "#CBD5E1", "success": "#0F766E", "warn": "#D97706", "error": "#DC2626"}
KIND_LABEL = {"pause": "Paused · ", "resume": "Resumed · ", "human": "", "start": ""}


def _clock(ms: int) -> str:
    """Time of day on this machine (events of one lead can span days, so elapsed minutes get confusing)."""
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S")


def render_log(events: list[dict]) -> None:
    if not events:
        st.caption("No activity yet for this lead.")
        return
    rows = []
    for e in events:
        level = e.get("level", "info")
        color = "#475569" if e.get("kind") in ("human", "pause") and level == "info" else DOT.get(level, "#CBD5E1")
        rows.append(
            f'<div class="sa-ev {esc(level)}"><span class="dot" style="background:{color}"></span>'
            f'<span class="tm">{_clock(e.get("ms", 0))}</span>'
            f'<span><span class="ag">{KIND_LABEL.get(e.get("kind"), "")}{esc(e.get("agent", ""))}</span> '
            f'<span class="msg">— {esc(e.get("message", ""))}</span></span></div>')
    st.markdown("".join(rows), unsafe_allow_html=True)
