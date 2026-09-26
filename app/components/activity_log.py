"""Technical activity log for the reviewer console."""
import streamlit as st

ICONS = {"info": "•", "success": "✅", "warn": "⚠️", "error": "❌"}
KIND_ICONS = {"pause": "⏸", "resume": "▶", "human": "👤"}
COLORS = {"success": "green", "warn": "orange", "error": "red"}


def _elapsed(ms: int, start_ms: int) -> str:
    s = max(0, (ms - start_ms) // 1000)
    return f"{s // 60:02d}:{s % 60:02d}"


def render_log(events: list[dict]) -> None:
    if not events:
        st.caption("No activity yet for this lead.")
        return
    start = events[0].get("ms", 0)
    for e in events:
        icon = KIND_ICONS.get(e.get("kind")) or ICONS.get(e.get("level"), "•")
        msg = str(e.get("message", "")).replace("$", "\\$").replace("[", "(").replace("]", ")")  # $ would start LaTeX
        text = f"`{_elapsed(e.get('ms', start), start)}` {icon} **{e.get('agent', '')}** — {msg}"
        color = COLORS.get(e.get("level"))
        st.markdown(f":{color}[{text}]" if color else text)
