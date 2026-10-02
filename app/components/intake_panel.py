"""Console stage panel 1 — Request & intake (reads outputs/<lead_id>/intake.json)."""
import streamlit as st

from components.ui import section

from services import artifacts
from components.text import md
from services.aws import OUTPUTS_BUCKET


@st.cache_data(ttl=5, show_spinner=False)
def load_intake(lead_id: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, f"{lead_id}/intake.json")


@st.cache_data(ttl=300, show_spinner=False)
def load_audio(uri: str) -> bytes:
    return artifacts.get_bytes(*artifacts.split_uri(uri))


def render_intake(lead_id: str) -> None:
    data = load_intake(lead_id)
    with section("1 · Request & intake", expanded=data is not None):
        if data is None:
            st.caption("Not processed yet.")
            return
        pii = data.get("pii_masked", {})
        c = st.columns(3)
        c[0].metric("Voice note", f"{data['voice_note'].get('duration_sec') or '?'} s" if "voice_note" in data else "—")
        c[1].metric("RFP pages", data["rfp"].get("pages", "?") if "rfp" in data else "—")
        c[2].metric("Personal details masked", sum(pii.values()))
        if pii:
            st.caption("Masked: " + ", ".join(f"{v} × {k}" for k, v in pii.items()))

        tabs = st.tabs(["Voice note", "Typed description", "RFP text", "RFP tables"])
        with tabs[0]:
            if "voice_note" in data:
                try:
                    st.audio(load_audio(data["voice_note"].get("source", "")))
                except Exception:  # noqa: BLE001
                    st.caption("Audio file not available.")
                st.markdown("**Transcript (masked)**")
                st.markdown(md(data["voice_note"]["text"]))
            else:
                st.caption("No voice note.")
        with tabs[1]:
            if "description" in data:
                st.markdown(md(data["description"]["text"]))
            else:
                st.caption("No typed description.")
        with tabs[2]:
            if "rfp" in data:
                for page, text in data["rfp"]["text_by_page"].items():
                    st.markdown(f"**Page {page}**")
                    st.text(text)
            else:
                st.caption("No RFP.")
        with tabs[3]:
            if "rfp" in data and data["rfp"]["tables"]:
                for i, t in enumerate(data["rfp"]["tables"], 1):
                    rows = t["rows"]
                    st.markdown(f"**Table {i}** (page {t['page']})")
                    header, body = rows[0], rows[1:]
                    st.dataframe([dict(zip(header, r)) for r in body], hide_index=True, width="stretch")
            else:
                st.caption("No tables found.")
