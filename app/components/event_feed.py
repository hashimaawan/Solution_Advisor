"""Keeps each page's copy of a lead's events in session_state and fetches only new ones."""
import streamlit as st

from services.events_repo import list_events_after


def fetch_events(lead_id: str) -> list[dict]:
    cache = st.session_state.setdefault("events_cache", {}).setdefault(lead_id, {"events": [], "last_key": None})
    new, last_key = list_events_after(lead_id, cache["last_key"])
    cache["events"].extend(new)
    cache["last_key"] = last_key
    return cache["events"]
