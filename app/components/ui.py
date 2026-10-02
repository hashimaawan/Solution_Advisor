"""Shared look & feel: CSS, hero banners, status pills, sections that can be expanders or tab content."""
import html
from contextlib import contextmanager

import streamlit as st

TABS_MODE = {"on": False}  # the console turns this on so panels render inside tabs instead of expanders

CSS = """
<style>
.block-container {padding-top: 2rem; padding-bottom: 3rem;}
[data-testid="stMetric"] {background:#FFFFFF; border:1px solid #E2E2DE; border-radius:8px; padding:12px 16px;}
[data-testid="stMetricLabel"] p {color:#64748B; font-weight:600; font-size:.78rem; letter-spacing:.02em;}
[data-testid="stForm"] {background:#FFFFFF;}
div[data-testid="stExpander"] details {background:#FFFFFF;}
.sa-hero {border-left:4px solid #0F766E; padding:4px 0 4px 18px; margin:4px 0 22px 0;}
.sa-hero h1 {color:#1E293B; margin:0 0 6px 0; font-size:1.75rem; font-weight:650;}
.sa-hero p {color:#475569; margin:0; font-size:1.02rem; max-width:760px;}
.sa-card {background:#FFFFFF; border:1px solid #E2E2DE; border-radius:8px; padding:16px 18px; min-height:150px;}
.sa-card h4 {margin:8px 0 4px 0; font-size:.98rem; color:#1E293B;}
.sa-card p {margin:0; color:#64748B; font-size:.9rem;}
.sa-num {display:inline-flex; width:24px; height:24px; border-radius:4px; border:1px solid #CBD5E1; color:#0F766E;
         font-weight:700; font-size:.85rem; align-items:center; justify-content:center;}
.sa-pill {display:inline-block; padding:1px 8px; border-radius:4px; font-size:.75rem; font-weight:600; white-space:nowrap;
          border:1px solid transparent; vertical-align:middle;}
.sa-gray {background:#F1F5F9; color:#475569; border-color:#E2E8F0;} .sa-blue {background:#F0F9FF; color:#075985; border-color:#BAE6FD;}
.sa-amber {background:#FFFBEB; color:#92400E; border-color:#FDE68A;} .sa-green {background:#F0FDF4; color:#166534; border-color:#BBF7D0;}
.sa-red {background:#FEF2F2; color:#991B1B; border-color:#FECACA;} .sa-violet {background:#F8FAFC; color:#334155; border-color:#CBD5E1;}
.sa-leadhead {background:#FFFFFF; border:1px solid #E2E2DE; border-radius:8px; padding:14px 18px; margin-bottom:10px;}
.sa-leadhead .t {font-size:1.15rem; font-weight:650; color:#1E293B;}
.sa-leadhead .s {color:#64748B; font-size:.85rem; margin-top:4px;}
.sa-steps {display:flex; flex-direction:column; gap:10px; margin-top:10px;}
.sa-step {display:flex; align-items:center; gap:12px; font-size:.98rem; color:#1E293B;}
.sa-step .d {width:22px; height:22px; border-radius:50%; display:inline-flex; align-items:center; justify-content:center;
             font-size:.72rem; font-weight:700; border:1.5px solid #CBD5E1; color:#94A3B8; background:#FFFFFF;}
.sa-step.done .d {background:#0F766E; border-color:#0F766E; color:#fff;}
.sa-step.active .d {border-color:#0F766E; color:#0F766E;} .sa-step.active {font-weight:650;}
.sa-step.todo {color:#94A3B8;}
.sa-ev {display:flex; gap:10px; padding:7px 0; border-bottom:1px solid #F1F1EE; font-size:.85rem; line-height:1.4; color:#334155;}
.sa-ev .dot {flex:0 0 6px; height:6px; border-radius:50%; margin-top:7px;}
.sa-ev .tm {flex:0 0 58px; color:#94A3B8; font-family:ui-monospace,Consolas,monospace; font-size:.76rem; padding-top:1px;}
.sa-ev .ag {font-weight:650; color:#1E293B;}
.sa-ev.warn .msg {color:#92400E;} .sa-ev.error .msg {color:#991B1B;}
/* ---- tabs that look like tabs: pill buttons, active one filled teal (Streamlit 1.64 DOM) ---- */
[data-testid="stTabs"] [role="tablist"] {gap:6px !important; flex-wrap:wrap; background:#EEF4F2; padding:5px;
    border-radius:8px; border:1px solid #DCE7E4 !important; box-shadow:none !important;}
[data-testid="stTabs"] [role="tablist"]::after, [data-testid="stTabs"] [role="tablist"]::before {display:none !important;}
[data-testid="stTab"] {height:auto !important; padding:6px 14px !important; border-radius:6px; background:transparent;
    border:1px solid transparent !important; color:#334155; transition:background .15s, color .15s; margin:0 !important;}
[data-testid="stTab"] p {font-size:.88rem !important; font-weight:600 !important; color:inherit !important;}
[data-testid="stTab"]:hover {background:#FFFFFF; border-color:#CFE2DE !important; color:#0F766E;}
[data-testid="stTab"][aria-selected="true"] {background:#0F766E !important; border-color:#0F766E !important; color:#FFFFFF !important;
    box-shadow:0 1px 2px rgba(15,118,110,.25);}
[data-testid="stTab"][aria-selected="true"]::after, [data-testid="stTab"]::after {display:none !important;}
[data-testid="stTabs"] [role="tabpanel"] {padding-top:14px;}
/* nested tabs (inside a stage) are lighter: outlined instead of filled */
[data-testid="stTabs"] [data-testid="stTabs"] [role="tablist"] {background:#F6F9F8;}
[data-testid="stTabs"] [data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"] {background:#FFFFFF !important;
    color:#0F766E !important; border-color:#0F766E !important; box-shadow:none;}
</style>
"""

TONES = {
    "WAITING_FOR_REVIEW": "amber", "WAITING_FOR_PROSPECT": "blue", "BRIEF_SENT": "green", "APPROVED": "green",
    "FAILED": "red", "SEND_FAILED": "red", "PROCESSING": "violet", "RECEIVED": "gray",
    "HOT": "red", "WARM": "amber", "COLD": "gray",
}


def esc(text) -> str:
    """HTML-safe text ($ escaped too, so Streamlit never treats it as maths)."""
    return html.escape(str(text or "")).replace("$", "&#36;")


def inject_css() -> None:
    st.html(CSS)


# Cell colours for st.dataframe (pandas Styler): same palette as the pills
CELL = {"red": "background-color:#FEF2F2;color:#991B1B;font-weight:600",
        "amber": "background-color:#FFFBEB;color:#92400E;font-weight:600",
        "green": "background-color:#ECFDF5;color:#065F46;font-weight:600",
        "blue": "background-color:#F0F9FF;color:#075985;font-weight:600",
        "teal": "background-color:#E7F3F1;color:#0F766E;font-weight:600",
        "gray": "color:#475569"}
STATUS_CELL = {"Waiting for review": "amber", "Waiting for prospect": "blue", "Brief sent": "green", "Approved": "green",
               "Failed": "red", "Send failed": "red", "Processing": "teal"}


def status_cell(value: str) -> str:
    return CELL.get(STATUS_CELL.get(str(value), "gray"), "")


def rating_cell(value: str) -> str:
    v = str(value)
    return CELL["red"] if v.startswith("Hot") else CELL["amber"] if v.startswith("Warm") else (
        "background-color:#F1F5F9;color:#334155;font-weight:600" if v.startswith("Cold") else "color:#94A3B8")


def pill(text: str, tone: str = "gray") -> str:
    return f'<span class="sa-pill sa-{tone}">{esc(text)}</span>'


def status_pill(status: str) -> str:
    return f'<span class="sa-pill sa-{TONES.get(status, "gray")}">{esc(status.replace("_", " ").capitalize())}</span>'


def rating_pill(rating: str | None, score=None) -> str:
    if not rating:
        return '<span class="sa-pill sa-gray">Not scored</span>'
    return f'<span class="sa-pill sa-{TONES.get(rating, "gray")}">{rating.capitalize()}{f" · {score}" if score is not None else ""}</span>'


def hero(title: str, subtitle: str) -> None:
    st.markdown(f'<div class="sa-hero"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>', unsafe_allow_html=True)


def card(number: int, title: str, text: str) -> str:
    return f'<div class="sa-card"><span class="sa-num">{number}</span><h4>{esc(title)}</h4><p>{esc(text)}</p></div>'


@contextmanager
def section(label: str, expanded: bool = False):
    """Expander normally; plain container when the console shows panels inside tabs."""
    if TABS_MODE["on"]:
        with st.container():
            yield
    else:
        with st.expander(label, expanded=expanded):
            yield
